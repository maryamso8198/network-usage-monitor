"""
capture.py
موتور اصلی ثبت مصرف اینترنت به تفکیک برنامه.

روش کار:
1) با استفاده از pydivert (بر پایه‌ی درایور WinDivert) تمام بسته‌های
   شبکه‌ی وارد/خارج از سیستم را می‌بینیم (بدون مسدود کردن آن‌ها - فقط
   می‌خوانیم و بلافاصله دوباره ارسال می‌کنیم).
2) برای هر بسته، بر اساس پروتکل (TCP/UDP) و پورت محلی، صاحب آن
   (Process ID) را با کمک psutil.net_connections() پیدا می‌کنیم.
3) حجم بسته را به کارنامه‌ی همان برنامه (بر اساس نام exe) اضافه می‌کنیم.

نکته‌ی مهم: این روش نیاز به اجرای برنامه با دسترسی Administrator دارد،
چون هم WinDivert و هم دیدن کانکشن‌های همه‌ی کاربران با psutil نیاز به
سطح دسترسی بالا دارند.
"""

import threading
import time
import psutil

try:
    import pydivert
except ImportError:  # روی غیر ویندوز (مثلا هنگام توسعه/تست) این ماژول وجود ندارد
    pydivert = None


class ConnectionResolver:
    """
    نگاشت (پروتکل, پورت محلی) -> نام برنامه را نگه می‌دارد و هر چند وقت
    یک‌بار آن را از psutil تازه‌سازی می‌کند. این کار پرهزینه است، پس در
    یک ترد جدا و با فاصله‌ی زمانی مشخص انجام می‌شود.
    """

    def __init__(self, refresh_interval: float = 1.0):
        self.refresh_interval = refresh_interval
        self._map = {}  # (proto:str, port:int) -> process_name:str
        self._pid_name_cache = {}
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop_event.set()

    def _run(self):
        while not self._stop_event.is_set():
            try:
                self._refresh()
            except Exception:
                # اگر لحظه‌ای psutil خطا داد (مثلا یک پردازش تمام شد)، نادیده می‌گیریم
                pass
            self._stop_event.wait(self.refresh_interval)

    def _refresh(self):
        new_map = {}
        for conn in psutil.net_connections(kind="inet"):
            if conn.pid is None or conn.laddr is None:
                continue
            proto = "tcp" if conn.type == 1 else "udp"  # SOCK_STREAM=1, SOCK_DGRAM=2
            port = conn.laddr.port
            name = self._resolve_process_name(conn.pid)
            new_map[(proto, port)] = name
        with self._lock:
            self._map = new_map

    def _resolve_process_name(self, pid: int) -> str:
        cached = self._pid_name_cache.get(pid)
        if cached:
            return cached
        try:
            name = psutil.Process(pid).name()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            name = f"pid-{pid}"
        self._pid_name_cache[pid] = name
        return name

    def lookup(self, proto: str, port: int) -> str:
        with self._lock:
            return self._map.get((proto, port), "Unknown / System")


class UsageAggregator:
    """
    شمارنده‌های مصرف زنده (از لحظه‌ی شروع برنامه) را نگه می‌دارد و
    امکان گرفتن «دلتا» (تغییرات از آخرین بار) را برای ذخیره در دیتابیس
    فراهم می‌کند.
    """

    def __init__(self):
        self._lock = threading.Lock()
        # process_name -> [sent_total, recv_total]
        self._totals = {}
        # process_name -> [sent_at_last_flush, recv_at_last_flush]
        self._last_flush = {}

    def add(self, process_name: str, sent: int, recv: int):
        with self._lock:
            entry = self._totals.setdefault(process_name, [0, 0])
            entry[0] += sent
            entry[1] += recv

    def snapshot(self) -> dict:
        """کپی از وضعیت فعلی برای نمایش در رابط کاربری."""
        with self._lock:
            return {name: tuple(vals) for name, vals in self._totals.items()}

    def pop_deltas(self) -> dict:
        """
        اختلاف مصرف از آخرین فراخوانی این متد را برمی‌گرداند و نقطه‌ی
        مرجع را به‌روز می‌کند. برای فلاش دوره‌ای به دیتابیس استفاده می‌شود.
        """
        with self._lock:
            deltas = {}
            for name, (sent, recv) in self._totals.items():
                last_sent, last_recv = self._last_flush.get(name, (0, 0))
                d_sent = sent - last_sent
                d_recv = recv - last_recv
                if d_sent or d_recv:
                    deltas[name] = (d_sent, d_recv)
                self._last_flush[name] = (sent, recv)
            return deltas


class PacketCaptureEngine:
    """
    حلقه‌ی اصلی گرفتن بسته‌ها با WinDivert. باید با دسترسی Administrator
    در ویندوز اجرا شود.
    """

    # فیلتر: تمام ترافیک IPv4 ورودی و خروجی (به جز خودِ لوپ‌بک که لازم نیست)
    FILTER = "ip and (tcp or udp)"

    def __init__(self, aggregator: UsageAggregator, resolver: ConnectionResolver):
        self.aggregator = aggregator
        self.resolver = resolver
        self._stop_event = threading.Event()
        self._thread = None
        self._handle = None

    def start(self):
        if pydivert is None:
            raise RuntimeError(
                "pydivert در دسترس نیست. این برنامه فقط روی ویندوز و با "
                "نصب بسته‌ی pydivert کار می‌کند."
            )
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        # برای بیدار کردن recv() که مسدودکننده (blocking) است، هندل را می‌بندیم
        if self._handle is not None:
            try:
                self._handle.close()
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2)

    def _run(self):
        with pydivert.WinDivert(self.FILTER) as w:
            self._handle = w
            while not self._stop_event.is_set():
                try:
                    packet = w.recv()
                except OSError:
                    # هندل بسته شده -> خروج تمیز از حلقه
                    break
                except Exception:
                    continue

                self._handle_packet(packet)

                try:
                    w.send(packet)
                except Exception:
                    # اگر ارسال مجدد شکست خورد، بسته را نادیده می‌گیریم
                    pass

    def _handle_packet(self, packet):
        size = len(packet.raw)

        if packet.tcp is not None:
            proto = "tcp"
        elif packet.udp is not None:
            proto = "udp"
        else:
            return

        if packet.is_outbound:
            local_port = packet.src_port
            sent, recv = size, 0
        else:
            local_port = packet.dst_port
            sent, recv = 0, size

        process_name = self.resolver.lookup(proto, local_port)
        self.aggregator.add(process_name, sent, recv)


class FlushScheduler:
    """هر چند ثانیه یک‌بار دلتای مصرف را از aggregator گرفته و در دیتابیس ذخیره می‌کند."""

    def __init__(self, aggregator: UsageAggregator, db, interval: float = 15.0):
        self.aggregator = aggregator
        self.db = db
        self.interval = interval
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self, final_flush: bool = True):
        self._stop_event.set()
        self._thread.join(timeout=2)
        if final_flush:
            self.flush_now()

    def flush_now(self):
        deltas = self.aggregator.pop_deltas()
        if deltas:
            self.db.add_usage_bulk(deltas)

    def _run(self):
        while not self._stop_event.wait(self.interval):
            self.flush_now()
