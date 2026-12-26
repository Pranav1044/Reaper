"""Watch YouTube Music for ads and press YouTube's own Skip button."""

from __future__ import annotations

import ctypes
import threading
import time
from typing import Any

from core.config import load_config
from core.media_session import current_session

AD_REPLY = "Abhi ad chal raha hai"
POLL_SECONDS = 1.0
START_GRACE_SECONDS = 25.0
STOP_MISS_SECONDS = 8.0
SKIP_NAMES = {
    "skip ad",
    "skip ads",
    "skip advertisement",
    "skip advertisements",
}
AD_MARKERS = (
    "skip ad",
    "skip ads",
    "ad 1 of",
    "ad 2 of",
    "advertisement",
    "your video will play after",
    "your music will play after",
    "music will play after this ad",
    "video will play after ad",
)
BLOCKED_SKIP_WORDS = (
    "navigation",
    "premium",
    "advertiser",
    "visit",
    "install",
    "shop now",
)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_lock = threading.Lock()
_watcher: "AdWatcher | None" = None


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def auto_skip_enabled(config: dict[str, Any] | None = None) -> bool:
    settings = config or load_config()
    value = settings.get("auto_skip_ads", True)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def normalize_name(name: str) -> str:
    return " ".join((name or "").strip().lower().split())


def is_skip_button(name: str, ad_active: bool) -> bool:
    cleaned = normalize_name(name)
    if not cleaned:
        return False
    if any(word in cleaned for word in BLOCKED_SKIP_WORDS):
        return False
    if cleaned in SKIP_NAMES:
        return True
    return cleaned == "skip" and ad_active


def looks_like_ad(name: str) -> bool:
    cleaned = normalize_name(name)
    if not cleaned or "premium" in cleaned:
        return False
    if cleaned in {"ad", "ads"}:
        return True
    return any(marker in cleaned for marker in AD_MARKERS)


def cursor_pos() -> tuple[int, int]:
    point = POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return int(point.x), int(point.y)


def foreground_window() -> tuple[int, str]:
    hwnd = int(user32.GetForegroundWindow() or 0)
    if not hwnd:
        return 0, ""
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return hwnd, buffer.value


def restore_foreground(hwnd: int) -> None:
    if not hwnd:
        return
    current = kernel32.GetCurrentThreadId()
    foreground = user32.GetForegroundWindow()
    foreground_tid = user32.GetWindowThreadProcessId(foreground, None)
    target_tid = user32.GetWindowThreadProcessId(hwnd, None)
    user32.AttachThreadInput(current, foreground_tid, True)
    user32.AttachThreadInput(current, target_tid, True)
    user32.SetForegroundWindow(hwnd)
    user32.AttachThreadInput(current, foreground_tid, False)
    user32.AttachThreadInput(current, target_tid, False)


class AdWatcher:
    def __init__(self, speak: bool = True) -> None:
        self.speak = speak
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.ad_announced = False
        self.started_at = 0.0
        self.last_music_at = 0.0
        self.saw_music = False
        self.last_poll_seconds = 0.0
        self.ads_seen = 0
        self.skips_clicked = 0
        self.focus_stolen = 0
        self.mouse_moved = 0

    def start(self) -> None:
        if self.thread is not None and self.thread.is_alive():
            self.started_at = time.time()
            self.last_music_at = self.started_at
            return
        self.stop_event.clear()
        self.started_at = time.time()
        self.last_music_at = self.started_at
        self.thread = threading.Thread(target=self._run, name="reaper-ad-watch", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        thread = self.thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    def _run(self) -> None:
        while not self.stop_event.is_set():
            started = time.perf_counter()
            try:
                self._poll()
            except Exception as error:
                print(f"Ad watch skipped a check ({error}).")
            self.last_poll_seconds = time.perf_counter() - started
            self.stop_event.wait(POLL_SECONDS)

    def _poll(self) -> None:
        session = current_session()
        status = str(session.get("status") or "").lower()
        music_active = status in {"playing", "paused"}
        snapshot = self._read_player()
        if snapshot["playing"] or snapshot["ad"] or snapshot["skip"]:
            music_active = True
        now = time.time()
        if music_active:
            self.saw_music = True
            self.last_music_at = now
        elif self.saw_music and (now - self.last_music_at) >= STOP_MISS_SECONDS:
            self.stop_event.set()
            return
        elif not self.saw_music and (now - self.started_at) >= START_GRACE_SECONDS:
            self.stop_event.set()
            return

        ad_active = bool(snapshot["ad"] or snapshot["skip"])
        if ad_active and not self.ad_announced:
            self.ad_announced = True
            self.ads_seen += 1
            print(AD_REPLY)
            if self.speak:
                threading.Thread(target=self._speak_ad, daemon=True).start()
        if not ad_active:
            self.ad_announced = False

        skip = snapshot["skip_element"]
        if skip is not None and bool(skip.CurrentIsEnabled):
            if self._invoke_skip(skip):
                self.skips_clicked += 1

    def _speak_ad(self) -> None:
        try:
            from core.voice import VoiceReply

            VoiceReply().speak(AD_REPLY)
        except Exception as error:
            print(f"Ad reply skipped ({error}).")

    def _automation(self):
        import comtypes.client

        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen.UIAutomationClient import IUIAutomation2

        uia = comtypes.client.CreateObject(
            "{e22ad333-b25f-460c-83d0-0581107395c9}",
            interface=IUIAutomation2,
        )
        uia.AutoSetFocus = False
        return uia

    def _youtube_music_window(self, uia):
        root = uia.GetRootElement()
        walker = uia.ControlViewWalker
        child = walker.GetFirstChildElement(root)
        fallback = None
        while child:
            name = str(child.CurrentName or "")
            if "YouTube Music" in name:
                return child
            if fallback is None and "Edge" in name and "music.youtube.com" in name:
                fallback = child
            child = walker.GetNextSiblingElement(child)
        return fallback

    def _read_player(self) -> dict[str, Any]:
        empty = {
            "playing": False,
            "ad": False,
            "skip": False,
            "skip_element": None,
        }
        uia = self._automation()
        window = self._youtube_music_window(uia)
        if window is None:
            return empty
        from comtypes.gen.UIAutomationClient import TreeScope_Descendants

        elements = window.FindAll(TreeScope_Descendants, uia.CreateTrueCondition())
        if elements is None:
            return empty
        named: list[tuple[Any, str]] = []
        ad = False
        playing = False
        for index in range(elements.Length):
            element = elements.GetElement(index)
            name = str(element.CurrentName or "")
            if not name:
                continue
            named.append((element, name))
            if name == "Pause":
                playing = True
            if looks_like_ad(name):
                ad = True
        skip_element = None
        for element, name in named:
            if is_skip_button(name, ad_active=ad):
                skip_element = element
                ad = True
                break
        return {
            "playing": playing,
            "ad": ad,
            "skip": skip_element is not None,
            "skip_element": skip_element,
        }

    def _invoke_skip(self, element) -> bool:
        from comtypes.gen.UIAutomationClient import (
            IUIAutomationInvokePattern,
            UIA_InvokePatternId,
        )

        before_focus = foreground_window()
        before_mouse = cursor_pos()
        pattern = element.GetCurrentPattern(UIA_InvokePatternId)
        if pattern is None:
            return False
        invoke = pattern.QueryInterface(IUIAutomationInvokePattern)
        invoke.Invoke()
        time.sleep(0.15)
        after_focus = foreground_window()
        after_mouse = cursor_pos()
        if after_mouse != before_mouse:
            self.mouse_moved += 1
        if after_focus[0] != before_focus[0]:
            self.focus_stolen += 1
            restore_foreground(before_focus[0])
        print(f"Clicked YouTube Skip: {element.CurrentName}")
        return True


def start_watching(config: dict[str, Any] | None = None, speak: bool = True) -> AdWatcher | None:
    global _watcher
    settings = config or load_config()
    if not auto_skip_enabled(settings):
        stop_watching()
        return None
    with _lock:
        if _watcher is None:
            _watcher = AdWatcher(speak=speak)
        _watcher.speak = speak
        _watcher.start()
        return _watcher


def stop_watching() -> None:
    global _watcher
    with _lock:
        if _watcher is not None:
            _watcher.stop()


def current_watcher() -> AdWatcher | None:
    return _watcher
