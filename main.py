# -*- coding: utf-8 -*-
"""
main.py
نقطه‌ی شروع برنامه‌ی «مانیتور مصرف اینترنت به تفکیک برنامه».

⚠️ این برنامه فقط روی ویندوز اجرا می‌شود و باید با دسترسی Administrator
   اجرا شود (چون از درایور WinDivert برای دیدن بسته‌های شبکه استفاده می‌کند).

نحوه‌ی اجرا:
    1) pip install -r requirements.txt
    2) روی ویندوز، Command Prompt یا PowerShell را با «Run as administrator» باز کنید
    3) python main.py
"""

import sys

from db import UsageDatabase
from capture import ConnectionResolver, UsageAggregator, PacketCaptureEngine, FlushScheduler
import gui


def check_platform():
    if not sys.platform.startswith("win"):
        print(
            "این برنامه فقط روی ویندوز کار می‌کند (به درایور WinDivert نیاز دارد)."
        )
        sys.exit(1)


def main():
    check_platform()

    db = UsageDatabase()
    aggregator = UsageAggregator()
    resolver = ConnectionResolver(refresh_interval=1.0)
    capture_engine = PacketCaptureEngine(aggregator, resolver)
    flush_scheduler = FlushScheduler(aggregator, db, interval=15.0)

    resolver.start()

    try:
        capture_engine.start()
    except RuntimeError as exc:
        print(str(exc))
        print(
            "نکته: مطمئن شوید pydivert نصب است و برنامه با دسترسی "
            "Administrator اجرا شده است."
        )
        sys.exit(1)

    flush_scheduler.start()

    app = gui.App(aggregator, db, flush_scheduler)

    def on_close():
        flush_scheduler.stop(final_flush=True)
        capture_engine.stop()
        resolver.stop()
        db.close()
        app.destroy()

    app.protocol("WM_DELETE_WINDOW", on_close)
    app.mainloop()


if __name__ == "__main__":
    main()
