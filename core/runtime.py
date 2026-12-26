"""Silent runtime helpers for the Step 8 main app."""

from __future__ import annotations

import ctypes
import sys
import traceback
from ctypes import wintypes
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TextIO

from core.config import PROJECT_ROOT, load_config

MUTEX_NAME = "Local\\ReaperAssistant"
ERROR_ALREADY_EXISTS = 183
INTERNET_REPLY = "Sir, commands ke liye internet chahiye."
MIC_REPLY = "Sir, microphone nahi mil raha."
START_FAIL_REPLY = "Sir, Reaper start nahi ho paya."

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
kernel32.ReleaseMutex.restype = wintypes.BOOL


def log_path(config: dict[str, Any] | None = None) -> Path:
    settings = config or {}
    try:
        if not settings:
            settings = load_config()
    except Exception:
        settings = {}
    name = str(settings.get("log_file") or "logs/reaper.log")
    path = Path(name)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def write_log(message: str, config: dict[str, Any] | None = None) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = f"{stamp} {message.rstrip()}\n"
    try:
        with log_path(config).open("a", encoding="utf-8") as handle:
            handle.write(line)
    except Exception:
        pass


class LogStream:
    """File-like stream so pythonw prints cannot crash the app."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._buffer = ""

    def write(self, text: str) -> int:
        if not text:
            return 0
        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            if line.strip():
                write_log(line)
        return len(text)

    def flush(self) -> None:
        if self._buffer.strip():
            write_log(self._buffer)
            self._buffer = ""

    def isatty(self) -> bool:
        return False

    def fileno(self) -> int:
        raise OSError("Reaper has no console.")


def attach_console_guard() -> None:
    """Send missing pythonw stdout and stderr to the log file."""
    path = log_path()
    stream: TextIO | LogStream
    if sys.stdout is None:
        stream = LogStream(path)
        sys.stdout = stream  # type: ignore[assignment]
    if sys.stderr is None:
        sys.stderr = sys.stdout if sys.stdout is not None else LogStream(path)


def install_crash_hook() -> None:
    def hook(exc_type, exc, tb) -> None:
        detail = "".join(traceback.format_exception(exc_type, exc, tb))
        write_log("crash " + detail.replace("\n", " | "))

    sys.excepthook = hook


class InstanceLock:
    """Allow only one Reaper process at a time."""

    def __init__(self, name: str = MUTEX_NAME) -> None:
        self.name = name
        self.handle = None
        self.already_running = False

    def acquire(self) -> bool:
        handle = kernel32.CreateMutexW(None, False, self.name)
        if not handle:
            raise OSError("Could not create the Reaper instance lock.")
        self.handle = handle
        self.already_running = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
        return not self.already_running

    def release(self) -> None:
        if self.handle:
            kernel32.CloseHandle(self.handle)
            self.handle = None


def needs_internet(error: BaseException) -> bool:
    text = str(error).lower()
    markers = (
        "internet",
        "network",
        "timed out",
        "timeout",
        "temporarily unavailable",
        "name or service not known",
        "failed to establish",
        "getaddrinfo",
        "connection",
        "urlopen",
        "speech recognition needs internet",
    )
    return any(marker in text for marker in markers)


def pythonw_path() -> Path:
    return PROJECT_ROOT / ".venv" / "Scripts" / "pythonw.exe"


def main_script() -> Path:
    return PROJECT_ROOT / "reaper.py"
