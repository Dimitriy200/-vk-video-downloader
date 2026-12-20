"""Оконный интерфейс VK Video Downloader."""
from __future__ import annotations

import os
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import core

APP_TITLE = "VK Video Downloader"
BROWSERS = ("не использовать", "firefox", "chrome", "edge", "opera", "vivaldi", "brave")


def fmt_speed(bps) -> str:
    if not bps:
        return "—"
    for unit in ("Б/с", "КБ/с", "МБ/с", "ГБ/с"):
        if bps < 1024:
            return f"{bps:.1f} {unit}"
        bps /= 1024
    return f"{bps:.1f} ТБ/с"


def fmt_eta(sec) -> str:
    if sec is None:
        return "—"
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self._queue: queue.Queue = queue.Queue()
        self._task: core.DownloadTask | None = None
        self._worker: threading.Thread | None = None
        self._adv_open = False      # блок «Дополнительно» по умолчанию скрыт
        self._unread = 0            # записи журнала, появившиеся при закрытом блоке
        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll)
        if not core.has_ffmpeg():
            self._log("ВНИМАНИЕ: ffmpeg не найден. HLS-потоки и MP3 могут не скачаться. "
                      "Положите ffmpeg.exe и ffprobe.exe в папку bin рядом с программой.")
        # стартовый размер и положение — по содержимому (блок скрыт)
        self.update_idletasks()
        w, h = 760, self.winfo_reqheight()
        x = (self.winfo_screenwidth() - w) // 2
        y = max((self.winfo_screenheight() - h) // 3, 40)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.minsize(680, 240)

    def _build_ui(self):
        pad = {"padx": 6, "pady": 4}
        main = ttk.Frame(self)
        main.pack(fill="both", expand=True, padx=10, pady=10)
        main.columnconfigure(1, weight=1)

        ttk.Label(main, text="Ссылка на видео:").grid(row=0, column=0, sticky="w", **pad)
        self.url_var = tk.StringVar()
        url_entry = ttk.Entry(main, textvariable=self.url_var)
        url_entry.grid(row=0, column=1, sticky="ew", **pad)
        url_entry.bind("<Return>", lambda _e: self._start())
        ttk.Button(main, text="Вставить", command=self._paste).grid(row=0, column=2, **pad)

        ttk.Label(main, text="Качество:").grid(row=1, column=0, sticky="w", **pad)
        self.quality_var = tk.StringVar(value=core.QUALITIES[0])
        ttk.Combobox(main, textvariable=self.quality_var, values=core.QUALITIES,
                     state="readonly", width=24).grid(row=1, column=1, sticky="w", **pad)

        ttk.Label(main, text="Папка сохранения:").grid(row=2, column=0, sticky="w", **pad)
        self.dir_var = tk.StringVar(value=str(Path.home() / "Downloads"))
        ttk.Entry(main, textvariable=self.dir_var).grid(row=2, column=1, sticky="ew", **pad)
        ttk.Button(main, text="Обзор…", command=self._choose_dir).grid(row=2, column=2, **pad)

        btns = ttk.Frame(main)
        btns.grid(row=3, column=0, columnspan=3, sticky="ew", **pad)
        self.download_btn = ttk.Button(btns, text="Скачать", command=self._start)
        self.download_btn.pack(side="left")
        self.cancel_btn = ttk.Button(btns, text="Отмена", command=self._cancel, state="disabled")
        self.cancel_btn.pack(side="left", padx=6)
        ttk.Button(btns, text="Открыть папку", command=self._open_dir).pack(side="left")

        self.progress = ttk.Progressbar(main, maximum=100)
        self.progress.grid(row=4, column=0, columnspan=3, sticky="ew", **pad)
        self.status_var = tk.StringVar(value="Готово к работе")
        ttk.Label(main, textvariable=self.status_var).grid(row=5, column=0, columnspan=3,
                                                           sticky="w", **pad)

        ttk.Separator(main, orient="horizontal").grid(row=6, column=0, columnspan=3,
                                                      sticky="ew", pady=(6, 2))

        self.adv_btn = ttk.Button(main, command=self._toggle_advanced)
        self.adv_btn.grid(row=7, column=0, columnspan=3, sticky="w", **pad)
        self._refresh_toggle()

        # --- скрытый блок: cookies + журнал ---
        self.adv_frame = ttk.Frame(main)
        self.adv_frame.grid(row=8, column=0, columnspan=3, sticky="nsew")
        self.adv_frame.columnconfigure(1, weight=1)
        self.adv_frame.rowconfigure(3, weight=1)
        main.rowconfigure(8, weight=1)

        ttk.Label(self.adv_frame,
                  text="Cookies нужны только для видео с ограниченным доступом.",
                  foreground="#6b7280").grid(row=0, column=0, columnspan=3,
                                             sticky="w", padx=6, pady=(2, 4))

        ttk.Label(self.adv_frame, text="Cookies (файл):").grid(row=1, column=0,
                                                               sticky="w", **pad)
        self.cookies_var = tk.StringVar()
        ttk.Entry(self.adv_frame, textvariable=self.cookies_var).grid(row=1, column=1,
                                                                      sticky="ew", **pad)
        ttk.Button(self.adv_frame, text="Обзор…",
                   command=self._choose_cookies).grid(row=1, column=2, **pad)

        ttk.Label(self.adv_frame, text="Cookies из браузера:").grid(row=2, column=0,
                                                                    sticky="w", **pad)
        self.browser_var = tk.StringVar(value=BROWSERS[0])
        ttk.Combobox(self.adv_frame, textvariable=self.browser_var, values=BROWSERS,
                     state="readonly", width=24).grid(row=2, column=1, sticky="w", **pad)

        log_frame = ttk.Frame(self.adv_frame)
        log_frame.grid(row=3, column=0, columnspan=3, sticky="nsew", padx=6, pady=(4, 6))
        log_frame.rowconfigure(0, weight=1)
        log_frame.columnconfigure(0, weight=1)
        self.log = tk.Text(log_frame, height=9, state="disabled", wrap="word",
                           relief="flat", background="#f4f5f7", foreground="#20242b",
                           font=("Consolas", 9), padx=8, pady=6)
        self.log.grid(row=0, column=0, sticky="nsew")
        log_sb = ttk.Scrollbar(log_frame, orient="vertical", command=self.log.yview)
        log_sb.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=log_sb.set)

        self.adv_frame.grid_remove()  # скрыт по умолчанию

    # --- сворачиваемый блок ---
    def _toggle_advanced(self):
        self._adv_open = not self._adv_open
        if self._adv_open:
            self.adv_frame.grid()
            self._unread = 0
        else:
            self.adv_frame.grid_remove()
        self._refresh_toggle()
        self._fit_window()

    def _refresh_toggle(self):
        arrow = "▾" if self._adv_open else "▸"
        badge = (f"   •  новых записей: {self._unread}"
                 if self._unread and not self._adv_open else "")
        self.adv_btn.configure(text=f"{arrow}  Дополнительно: cookies и журнал{badge}")

    def _fit_window(self):
        """Подгоняет высоту окна под видимое содержимое, сохраняя ширину и позицию."""
        self.update_idletasks()
        w = self.winfo_width()
        if w <= 1:
            w = 760
        self.geometry(f"{w}x{self.winfo_reqheight()}")

    # --- действия ---
    def _paste(self):
        try:
            self.url_var.set(self.clipboard_get().strip())
        except tk.TclError:
            pass

    def _choose_dir(self):
        path = filedialog.askdirectory(initialdir=self.dir_var.get() or str(Path.home()))
        if path:
            self.dir_var.set(path)

    def _choose_cookies(self):
        path = filedialog.askopenfilename(
            filetypes=[("Cookies (Netscape format)", "*.txt"), ("Все файлы", "*.*")])
        if path:
            self.cookies_var.set(path)

    def _open_dir(self):
        path = self.dir_var.get()
        if Path(path).is_dir() and hasattr(os, "startfile"):
            os.startfile(path)  # noqa: S606 — только Windows

    def _start(self):
        url = self.url_var.get().strip()
        if not core.is_vk_url(url):
            messagebox.showwarning(APP_TITLE,
                "Вставьте ссылку на видео VK, например:\n"
                "https://vkvideo.ru/video-123456_456239018\n\n"
                "Поддерживаются vk.com, vk.ru, vkvideo.ru, клипы и плейлисты.")
            return
        out_dir = self.dir_var.get().strip()
        try:
            Path(out_dir).mkdir(parents=True, exist_ok=True)
        except OSError as e:
            messagebox.showerror(APP_TITLE, f"Не могу создать папку:\n{e}")
            return
        browser = self.browser_var.get()
        self._task = core.DownloadTask(
            url=url, out_dir=out_dir, quality=self.quality_var.get(),
            cookies_file=self.cookies_var.get().strip(),
            cookies_browser="" if browser == BROWSERS[0] else browser,
        )
        self._set_running(True)
        self.progress.configure(mode="indeterminate")
        self.progress.start(12)
        self.status_var.set("Получаю информацию о видео…")
        self._log(f"▶ {url}")
        self._worker = threading.Thread(
            target=core.download, args=(self._task, self._queue.put), daemon=True)
        self._worker.start()

    def _cancel(self):
        if self._task:
            self._task.cancel.set()
            self.cancel_btn.configure(state="disabled")
            self.status_var.set("Отменяю…")

    def _on_close(self):
        if self._worker and self._worker.is_alive():
            if not messagebox.askyesno(APP_TITLE, "Идёт загрузка. Отменить и выйти?"):
                return
            self._task.cancel.set()
        self.destroy()

    # --- события из потока загрузки ---
    def _poll(self):
        try:
            while True:
                self._handle(self._queue.get_nowait())
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _handle(self, ev: dict):
        t = ev["type"]
        if t == "progress":
            pct, speed, eta = ev.get("percent"), ev.get("speed"), ev.get("eta")
            if pct is None:
                if str(self.progress.cget("mode")) != "indeterminate":
                    self.progress.configure(mode="indeterminate")
                    self.progress.start(12)
                self.status_var.set(f"Загрузка: {fmt_speed(speed)} (размер неизвестен)")
            else:
                if str(self.progress.cget("mode")) != "determinate":
                    self.progress.stop()
                    self.progress.configure(mode="determinate")
                self.progress["value"] = pct
                self.status_var.set(
                    f"Загрузка: {pct:.1f}%  •  {fmt_speed(speed)}  •  осталось {fmt_eta(eta)}")
        elif t == "stage":
            self.progress.stop()
            self.progress.configure(mode="indeterminate")
            self.progress.start(12)
            self.status_var.set(ev["text"])
        elif t == "done":
            self._finish(100)
            self.status_var.set("Готово ✔")
            self._log(f"✔ Сохранено: {ev['title']}")
            messagebox.showinfo(APP_TITLE, f"Скачано:\n{ev['title']}")
        elif t == "cancelled":
            self._finish(0)
            self.status_var.set("Отменено")
            self._log("⏹ Загрузка отменена")
        elif t == "error":
            self._finish(0)
            self.status_var.set("Ошибка")
            self._log(f"✖ {ev['text']}")
            messagebox.showerror(APP_TITLE, ev["text"])

    def _finish(self, value: float):
        self.progress.stop()
        self.progress.configure(mode="determinate")
        self.progress["value"] = value
        self._set_running(False)

    def _set_running(self, running: bool):
        self.download_btn.configure(state="disabled" if running else "normal")
        self.cancel_btn.configure(state="normal" if running else "disabled")

    def _log(self, text: str):
        self.log.configure(state="normal")
        self.log.insert("end", time.strftime("[%H:%M:%S] ") + text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")
        if not self._adv_open:
            self._unread += 1
            self._refresh_toggle()


def main():
    if sys.platform == "win32":  # чёткий интерфейс на экранах с масштабированием
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    App().mainloop()