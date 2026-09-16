# -*- coding: utf-8 -*-
"""
gui.py
رابط کاربری برنامه با Tkinter:
- تب «زنده»: مصرف لحظه‌ای هر برنامه (آپلود/دانلود/مجموع)
- تب «گزارش‌ها»: گزارش تجمعی بین دو تاریخ + خروجی CSV
"""

import csv
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from datetime import date, timedelta


def format_bytes(n: int) -> str:
    """تبدیل بایت به واحد خوانا (KB/MB/GB)."""
    n = float(n)
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if n < 1024 or unit == "TB":
            return f"{n:,.1f} {unit}"
        n /= 1024
    return f"{n:,.1f} TB"


class App(tk.Tk):
    def __init__(self, aggregator, db, flush_scheduler):
        super().__init__()
        self.aggregator = aggregator
        self.db = db
        self.flush_scheduler = flush_scheduler

        self.title("مانیتور مصرف اینترنت")
        self.geometry("760x480")

        self._build_menu()

        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True)

        self.live_tab = ttk.Frame(notebook)
        self.report_tab = ttk.Frame(notebook)
        notebook.add(self.live_tab, text="زنده")
        notebook.add(self.report_tab, text="گزارش‌ها")

        self._build_live_tab()
        self._build_report_tab()

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self._refresh_live()

    # ------------------------------------------------------------------ منو
    def _build_menu(self):
        menubar = tk.Menu(self)

        view_menu = tk.Menu(menubar, tearoff=0)
        view_menu.add_command(
            label="نمایش کل ترافیک مصرفی...",
            command=self._show_total_traffic_dialog,
        )
        menubar.add_cascade(label="نمایش", menu=view_menu)

        self.config(menu=menubar)

    def _show_total_traffic_dialog(self):
        # قبل از محاسبه، آخرین آمار زنده را در دیتابیس ثبت می‌کنیم تا
        # عدد «کل تاریخچه» کاملاً به‌روز باشد.
        self.flush_scheduler.flush_now()

        # مجموع از لحظه‌ی اجرای برنامه (نشست فعلی)
        snapshot = self.aggregator.snapshot()
        session_sent = sum(v[0] for v in snapshot.values())
        session_recv = sum(v[1] for v in snapshot.values())

        # مجموع کل تاریخچه‌ی ذخیره‌شده در دیتابیس (از اولین باری که برنامه نصب/اجرا شده)
        total_sent, total_recv, first_date, last_date = self.db.get_all_time_total()

        win = tk.Toplevel(self)
        win.title("کل ترافیک مصرفی")
        win.resizable(False, False)
        win.grab_set()  # پنجره را مودال می‌کند

        pad = {"padx": 16, "pady": 6}

        ttk.Label(
            win, text="نشست فعلی (از زمان اجرای برنامه):", font=("", 10, "bold")
        ).grid(row=0, column=0, columnspan=2, sticky="e", **pad)

        ttk.Label(win, text="آپلود:").grid(row=1, column=1, sticky="e", **pad)
        ttk.Label(win, text=format_bytes(session_sent)).grid(
            row=1, column=0, sticky="w", **pad
        )

        ttk.Label(win, text="دانلود:").grid(row=2, column=1, sticky="e", **pad)
        ttk.Label(win, text=format_bytes(session_recv)).grid(
            row=2, column=0, sticky="w", **pad
        )

        ttk.Label(win, text="مجموع نشست:").grid(row=3, column=1, sticky="e", **pad)
        ttk.Label(
            win, text=format_bytes(session_sent + session_recv),
            font=("", 10, "bold"),
        ).grid(row=3, column=0, sticky="w", **pad)

        ttk.Separator(win, orient="horizontal").grid(
            row=4, column=0, columnspan=2, sticky="ew", padx=8, pady=8
        )

        date_range = ""
        if first_date and last_date:
            date_range = f"({first_date} تا {last_date})"

        ttk.Label(
            win, text=f"کل تاریخچه‌ی ثبت‌شده {date_range}:", font=("", 10, "bold")
        ).grid(row=5, column=0, columnspan=2, sticky="e", **pad)

        ttk.Label(win, text="آپلود:").grid(row=6, column=1, sticky="e", **pad)
        ttk.Label(win, text=format_bytes(total_sent)).grid(
            row=6, column=0, sticky="w", **pad
        )

        ttk.Label(win, text="دانلود:").grid(row=7, column=1, sticky="e", **pad)
        ttk.Label(win, text=format_bytes(total_recv)).grid(
            row=7, column=0, sticky="w", **pad
        )

        ttk.Label(win, text="مجموع کل:").grid(row=8, column=1, sticky="e", **pad)
        ttk.Label(
            win, text=format_bytes(total_sent + total_recv),
            font=("", 11, "bold"),
        ).grid(row=8, column=0, sticky="w", **pad)

        ttk.Button(win, text="بستن", command=win.destroy).grid(
            row=9, column=0, columnspan=2, pady=(4, 12)
        )

    # ---------------------------------------------------------------- زنده
    def _build_live_tab(self):
        info = ttk.Label(
            self.live_tab,
            text="مصرف از لحظه‌ی اجرای برنامه (به‌روزرسانی هر ۱ ثانیه)",
        )
        info.pack(anchor="w", padx=8, pady=(8, 0))

        columns = ("app", "sent", "recv", "total")
        self.live_tree = ttk.Treeview(
            self.live_tab, columns=columns, show="headings"
        )
        self.live_tree.heading("app", text="برنامه")
        self.live_tree.heading("sent", text="آپلود")
        self.live_tree.heading("recv", text="دانلود")
        self.live_tree.heading("total", text="مجموع")
        self.live_tree.column("app", width=260, anchor="w")
        self.live_tree.column("sent", width=140, anchor="center")
        self.live_tree.column("recv", width=140, anchor="center")
        self.live_tree.column("total", width=140, anchor="center")
        self.live_tree.pack(fill="both", expand=True, padx=8, pady=8)

    def _refresh_live(self):
        snapshot = self.aggregator.snapshot()
        # مرتب‌سازی نزولی بر اساس مجموع مصرف
        rows = sorted(
            snapshot.items(), key=lambda kv: kv[1][0] + kv[1][1], reverse=True
        )

        self.live_tree.delete(*self.live_tree.get_children())
        for name, (sent, recv) in rows:
            self.live_tree.insert(
                "",
                "end",
                values=(name, format_bytes(sent), format_bytes(recv),
                        format_bytes(sent + recv)),
            )

        self.after(1000, self._refresh_live)

    # -------------------------------------------------------------- گزارش
    def _build_report_tab(self):
        top = ttk.Frame(self.report_tab)
        top.pack(fill="x", padx=8, pady=8)

        ttk.Label(top, text="بازه‌ی سریع:").pack(side="right", padx=4)
        self.range_var = tk.StringVar(value="امروز")
        range_combo = ttk.Combobox(
            top,
            textvariable=self.range_var,
            values=["امروز", "۷ روز اخیر", "این ماه", "۳۰ روز اخیر"],
            state="readonly",
            width=14,
        )
        range_combo.pack(side="right", padx=4)
        range_combo.bind("<<ComboboxSelected>>", lambda e: self._apply_quick_range())

        ttk.Label(top, text="از تاریخ (YYYY-MM-DD):").pack(side="right", padx=4)
        self.start_var = tk.StringVar()
        ttk.Entry(top, textvariable=self.start_var, width=12).pack(side="right", padx=4)

        ttk.Label(top, text="تا تاریخ:").pack(side="right", padx=4)
        self.end_var = tk.StringVar()
        ttk.Entry(top, textvariable=self.end_var, width=12).pack(side="right", padx=4)

        ttk.Button(top, text="نمایش گزارش", command=self._show_report).pack(
            side="right", padx=8
        )
        ttk.Button(top, text="خروجی CSV", command=self._export_csv).pack(
            side="left", padx=4
        )

        columns = ("app", "sent", "recv", "total")
        self.report_tree = ttk.Treeview(
            self.report_tab, columns=columns, show="headings"
        )
        self.report_tree.heading("app", text="برنامه")
        self.report_tree.heading("sent", text="آپلود")
        self.report_tree.heading("recv", text="دانلود")
        self.report_tree.heading("total", text="مجموع")
        self.report_tree.column("app", width=260, anchor="w")
        self.report_tree.column("sent", width=140, anchor="center")
        self.report_tree.column("recv", width=140, anchor="center")
        self.report_tree.column("total", width=140, anchor="center")
        self.report_tree.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        self._last_report_rows = []
        self._apply_quick_range()

    def _apply_quick_range(self):
        today = date.today()
        choice = self.range_var.get()
        if choice == "امروز":
            start = today
        elif choice == "۷ روز اخیر":
            start = today - timedelta(days=6)
        elif choice == "۳۰ روز اخیر":
            start = today - timedelta(days=29)
        elif choice == "این ماه":
            start = today.replace(day=1)
        else:
            start = today

        self.start_var.set(start.isoformat())
        self.end_var.set(today.isoformat())
        self._show_report()

    def _show_report(self):
        # قبل از گزارش‌گیری، آخرین آمار زنده را هم در دیتابیس ثبت می‌کنیم
        self.flush_scheduler.flush_now()

        start = self.start_var.get().strip()
        end = self.end_var.get().strip()
        try:
            rows = self.db.get_report(start, end)
        except Exception as exc:
            messagebox.showerror("خطا", f"تاریخ نامعتبر یا خطای دیتابیس:\n{exc}")
            return

        self._last_report_rows = rows
        self.report_tree.delete(*self.report_tree.get_children())
        for name, sent, recv in rows:
            sent = sent or 0
            recv = recv or 0
            self.report_tree.insert(
                "",
                "end",
                values=(name, format_bytes(sent), format_bytes(recv),
                        format_bytes(sent + recv)),
            )

    def _export_csv(self):
        if not self._last_report_rows:
            messagebox.showinfo("خروجی CSV", "ابتدا یک گزارش را نمایش دهید.")
            return

        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
            initialfile=f"network-usage-{self.start_var.get()}_to_{self.end_var.get()}.csv",
        )
        if not path:
            return

        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["برنامه", "آپلود (بایت)", "دانلود (بایت)", "مجموع (بایت)"])
            for name, sent, recv in self._last_report_rows:
                sent = sent or 0
                recv = recv or 0
                writer.writerow([name, sent, recv, sent + recv])

        messagebox.showinfo("خروجی CSV", f"گزارش ذخیره شد:\n{path}")

    # ---------------------------------------------------------------------
    def on_close(self):
        self.destroy()
