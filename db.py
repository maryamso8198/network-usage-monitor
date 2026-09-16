"""
db.py
لایه ذخیره‌سازی آمار مصرف اینترنت هر برنامه در یک پایگاه داده SQLite.
داده‌ها به صورت روزانه و به ازای هر برنامه ذخیره می‌شوند تا امکان
تهیه‌ی گزارش روزانه/ماهانه فراهم باشد.
"""

import sqlite3
import threading
import os
from datetime import date, datetime

DB_FILENAME = "network_usage.db"


def get_db_path() -> str:
    """مسیر فایل دیتابیس را در پوشه‌ی کنار برنامه برمی‌گرداند."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_dir, DB_FILENAME)


class UsageDatabase:
    """
    یک wrapper نخ-امن (thread-safe) روی SQLite برای ثبت و خواندن
    مصرف اینترنت هر برنامه.
    """

    def __init__(self, db_path: str = None):
        self.db_path = db_path or get_db_path()
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._init_schema()

    def _init_schema(self):
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS usage (
                    usage_date TEXT NOT NULL,
                    process_name TEXT NOT NULL,
                    sent_bytes INTEGER NOT NULL DEFAULT 0,
                    recv_bytes INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (usage_date, process_name)
                )
                """
            )
            self._conn.commit()

    def add_usage(self, process_name: str, sent_delta: int, recv_delta: int,
                  when: date = None):
        """
        مقدار افزایشی (delta) مصرف یک برنامه را برای روز مشخص اضافه می‌کند.
        اگر رکورد آن روز/برنامه وجود نداشته باشد، ساخته می‌شود.
        """
        if sent_delta <= 0 and recv_delta <= 0:
            return
        usage_date = (when or date.today()).isoformat()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO usage (usage_date, process_name, sent_bytes, recv_bytes)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(usage_date, process_name)
                DO UPDATE SET
                    sent_bytes = sent_bytes + excluded.sent_bytes,
                    recv_bytes = recv_bytes + excluded.recv_bytes
                """,
                (usage_date, process_name, sent_delta, recv_delta),
            )
            self._conn.commit()

    def add_usage_bulk(self, deltas: dict, when: date = None):
        """
        deltas: { process_name: (sent_delta, recv_delta), ... }
        برای فلاش کردن یک‌جای چند برنامه (کارآمدتر از فراخوانی تکی).
        """
        usage_date = (when or date.today()).isoformat()
        rows = [
            (usage_date, name, sent, recv)
            for name, (sent, recv) in deltas.items()
            if sent > 0 or recv > 0
        ]
        if not rows:
            return
        with self._lock:
            self._conn.executemany(
                """
                INSERT INTO usage (usage_date, process_name, sent_bytes, recv_bytes)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(usage_date, process_name)
                DO UPDATE SET
                    sent_bytes = sent_bytes + excluded.sent_bytes,
                    recv_bytes = recv_bytes + excluded.recv_bytes
                """,
                rows,
            )
            self._conn.commit()

    def get_report(self, start_date: str, end_date: str):
        """
        گزارش تجمیعی مصرف هر برنامه بین دو تاریخ (شامل هر دو، فرمت YYYY-MM-DD).
        خروجی: لیستی از (process_name, total_sent, total_recv) مرتب‌شده نزولی
        بر اساس مجموع مصرف.
        """
        with self._lock:
            cur = self._conn.execute(
                """
                SELECT process_name,
                       SUM(sent_bytes) AS total_sent,
                       SUM(recv_bytes) AS total_recv
                FROM usage
                WHERE usage_date BETWEEN ? AND ?
                GROUP BY process_name
                ORDER BY (SUM(sent_bytes) + SUM(recv_bytes)) DESC
                """,
                (start_date, end_date),
            )
            return cur.fetchall()

    def get_all_time_total(self):
        """
        مجموع کل ترافیک ثبت‌شده در کل تاریخچه (همه‌ی روزها، همه‌ی برنامه‌ها).
        خروجی: (total_sent, total_recv, first_date, last_date)
        """
        with self._lock:
            cur = self._conn.execute(
                """
                SELECT COALESCE(SUM(sent_bytes), 0),
                       COALESCE(SUM(recv_bytes), 0),
                       MIN(usage_date),
                       MAX(usage_date)
                FROM usage
                """
            )
            return cur.fetchone()

    def get_daily_totals(self, start_date: str, end_date: str):
        """مجموع کل مصرف (همه‌ی برنامه‌ها) به تفکیک روز، برای نمودار/جدول روند."""
        with self._lock:
            cur = self._conn.execute(
                """
                SELECT usage_date,
                       SUM(sent_bytes) AS total_sent,
                       SUM(recv_bytes) AS total_recv
                FROM usage
                WHERE usage_date BETWEEN ? AND ?
                GROUP BY usage_date
                ORDER BY usage_date ASC
                """,
                (start_date, end_date),
            )
            return cur.fetchall()

    def close(self):
        with self._lock:
            self._conn.close()


if __name__ == "__main__":
    # تست ساده‌ی خودکار ماژول
    db = UsageDatabase(":memory:")
    db.add_usage("chrome.exe", 1000, 2000)
    db.add_usage("chrome.exe", 500, 500)
    db.add_usage("Discord.exe", 100, 100)
    today = date.today().isoformat()
    print(db.get_report(today, today))
