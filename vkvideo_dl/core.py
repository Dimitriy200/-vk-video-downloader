"""Обёртка над yt-dlp: скачивание видео VK с прогрессом и отменой."""
from __future__ import annotations

import re
import shutil
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import yt_dlp
from yt_dlp.utils import DownloadCancelled, DownloadError

QUALITIES = ("Лучшее", "1080p", "720p", "480p", "360p", "Только звук (MP3)")

_VK_URL_RE = re.compile(
    r"^https?://(?:[\w-]+\.)*(?:vk\.com|vk\.ru|vkvideo\.ru|daxab\.com)/\S+",
    re.IGNORECASE,
)


def is_vk_url(url: str) -> bool:
    return bool(_VK_URL_RE.match(url.strip()))


def ffmpeg_location() -> str | None:
    """Ищем ffmpeg: внутри exe (PyInstaller), рядом с exe, в ./bin проекта."""
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(getattr(sys, "_MEIPASS", "")) / "bin")
        candidates.append(Path(sys.executable).parent / "bin")
    candidates.append(Path(__file__).resolve().parent.parent / "bin")
    for folder in candidates:
        if (folder / "ffmpeg.exe").exists():
            return str(folder)
    return None


def has_ffmpeg() -> bool:
    return ffmpeg_location() is not None or shutil.which("ffmpeg") is not None


@dataclass
class DownloadTask:
    url: str
    out_dir: str
    quality: str = "Лучшее"
    cookies_file: str = ""
    cookies_browser: str = ""
    cancel: threading.Event = field(default_factory=threading.Event)


def _format_selector(quality: str) -> tuple[str, list]:
    if quality.startswith("Только звук"):
        return "bestaudio/best", [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }]
    if quality == "Лучшее":
        return "bestvideo*+bestaudio/best", []
    h = int(quality.rstrip("p"))
    return f"bestvideo*[height<=?{h}]+bestaudio/best[height<=?{h}]/best", []


def _friendly_error(msg: str) -> str:
    low = msg.lower()
    if any(s in low for s in ("registered users", "login required", "sign in", "log in")):
        return ("Видео требует входа в VK. Укажите cookies.txt или выберите браузер "
                "с авторизованным аккаунтом.\n\n" + msg)
    if "followers" in low:
        return ("Видео доступно только подписчикам автора. Нужны cookies аккаунта, "
                "подписанного на автора.\n\n" + msg)
    if "unsupported url" in low or "is not a valid url" in low:
        return "Ссылка не распознана. Пример: https://vkvideo.ru/video-123456_456239018"
    if "ffmpeg" in low and ("not found" in low or "not installed" in low):
        return "Не найден ffmpeg. Положите ffmpeg.exe и ffprobe.exe в папку bin рядом с программой."
    return msg


def download(task: DownloadTask, emit: Callable[[dict], None]) -> None:
    """Выполняется в рабочем потоке; события для GUI отправляются через emit."""
    fmt, postprocessors = _format_selector(task.quality)

    def progress_hook(d: dict) -> None:
        if task.cancel.is_set():
            raise DownloadCancelled("Отменено пользователем")
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            done = d.get("downloaded_bytes") or 0
            emit({"type": "progress",
                  "percent": done / total * 100 if total else None,
                  "speed": d.get("speed"),
                  "eta": d.get("eta")})
        elif d.get("status") == "finished":
            emit({"type": "stage", "text": "Файл скачан, идёт обработка…"})

    def pp_hook(d: dict) -> None:
        if d.get("status") == "started":
            emit({"type": "stage", "text": f"Обработка: {d.get('postprocessor', 'ffmpeg')}…"})

    opts: dict = {
        "format": fmt,
        "outtmpl": str(Path(task.out_dir) / "%(title).150B [%(id)s].%(ext)s"),
        "merge_output_format": "mp4",
        "postprocessors": postprocessors,
        "progress_hooks": [progress_hook],
        "postprocessor_hooks": [pp_hook],
        "noplaylist": True,          # ссылка с ?list= скачает только само видео
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "windowsfilenames": True,    # безопасные имена файлов для Windows
        "retries": 5,
        "fragment_retries": 5,
        "concurrent_fragment_downloads": 4,
        "socket_timeout": 30,
    }
    loc = ffmpeg_location()
    if loc:
        opts["ffmpeg_location"] = loc
    if task.cookies_file:
        opts["cookiefile"] = task.cookies_file
    elif task.cookies_browser:
        opts["cookiesfrombrowser"] = (task.cookies_browser,)

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(task.url, download=True)
        emit({"type": "done", "title": (info or {}).get("title") or task.url})
    except DownloadCancelled:
        emit({"type": "cancelled"})
    except DownloadError as e:
        if task.cancel.is_set():
            emit({"type": "cancelled"})
        else:
            emit({"type": "error", "text": _friendly_error(str(e))})
    except Exception as e:
        emit({"type": "error", "text": f"{type(e).__name__}: {e}"})