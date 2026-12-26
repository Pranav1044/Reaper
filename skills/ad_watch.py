"""Watch YouTube Music for ads and press YouTube's own Skip button."""

from __future__ import annotations

import ctypes
import threading
import time
from typing import Any

from core.config import load_config
from core.media_session import current_session

AD_REPLY = "Abhi ad chal raha hai"
CHECK_FAILED_REPLY = "Sir, ad check nahi ho pa raha"
POLL_SECONDS = 1.0
START_GRACE_SECONDS = 25.0
STOP_MISS_SECONDS = 8.0
FAILURE_LIMIT = 10
ELEMENT_GONE = -2147220991
SKIP_NAMES = {
    "skip",
    "skip ad",
    "skip ads",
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
BROWSER_MARKERS = ("google chrome", "microsoft edge", "chrome", "edge")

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


def is_skip_button(name: str, ad_active: bool = True) -> bool:
    cleaned = normalize_name(name)
    if not cleaned or cleaned == "next":
        return False
    if any(word in cleaned for word in BLOCKED_SKIP_WORDS):
        return False
    return cleaned in SKIP_NAMES


def looks_like_ad(name: str) -> bool:
    cleaned = normalize_name(name)
    if not cleaned or "premium" in cleaned:
        return False
    if cleaned in {"ad", "ads"}:
        return True
    return any(marker in cleaned for marker in AD_MARKERS)


def element_gone(error: BaseException) -> bool:
    args = getattr(error, "args", ())
    if args and args[0] == ELEMENT_GONE:
        return True
    text = str(error).lower()
    return str(ELEMENT_GONE) in text or "unable to invoke any of the subscribers" in text


def read_name(element) -> str | None:
    try:
        return str(element.CurrentName or "")
    except Exception as error:
        if element_gone(error):
            return None
        raise


def read_enabled(element) -> bool:
    try:
        return bool(element.CurrentIsEnabled)
    except Exception as error:
        if element_gone(error):
            return False
        raise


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


def init_com() -> bool:
    import comtypes

    try:
        comtypes.CoInitialize()
        return True
    except OSError:
        return False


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
        self.failures = 0
        self.failure_logged = False
        self.failure_spoken = False
        self.last_window_title = ""
        self.last_buttons: list[str] = []
        self.last_names: list[str] = []
        self.ad_buttons_printed = False

    def start(self) -> None:
        if self.thread is not None and self.thread.is_alive():
            self.started_at = time.time()
            self.last_music_at = self.started_at
            return
        self.stop_event.clear()
        self.started_at = time.time()
        self.last_music_at = self.started_at
        self.failures = 0
        self.failure_logged = False
        self.failure_spoken = False
        self.ad_buttons_printed = False
        self.thread = threading.Thread(target=self._run, name="reaper-ad-watch", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        thread = self.thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    def _run(self) -> None:
        initialized = init_com()
        try:
            while not self.stop_event.is_set():
                started = time.perf_counter()
                self._check()
                self.last_poll_seconds = time.perf_counter() - started
                self.stop_event.wait(POLL_SECONDS)
        finally:
            if initialized:
                import comtypes

                comtypes.CoUninitialize()

    def _check(self) -> None:
        try:
            self._poll()
        except Exception:
            try:
                self._poll()
            except Exception as error:
                self._note_failure(error)
                return
        self.failures = 0
        self.failure_logged = False
        self.failure_spoken = False

    def _note_failure(self, error: BaseException) -> None:
        self.failures += 1
        if not self.failure_logged:
            print(f"Ad watch skipped a check ({error}).")
            self.failure_logged = True
        if self.failures >= FAILURE_LIMIT and not self.failure_spoken:
            self.failure_spoken = True
            print(CHECK_FAILED_REPLY)
            if self.speak:
                threading.Thread(target=self._speak_line, args=(CHECK_FAILED_REPLY,), daemon=True).start()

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
            self._print_ad_buttons()
            if self.speak:
                threading.Thread(target=self._speak_line, args=(AD_REPLY,), daemon=True).start()
        if not ad_active:
            self.ad_announced = False
            self.ad_buttons_printed = False

        skip = self._find_skip_button()
        if skip is not None and read_enabled(skip) and self._invoke_skip(skip):
            self.skips_clicked += 1
            if not self.ad_announced:
                self.ad_announced = True
                self.ads_seen += 1
                print(AD_REPLY)

    def _print_ad_buttons(self) -> None:
        if self.ad_buttons_printed:
            return
        self.ad_buttons_printed = True
        print(f"Ad check window: {self.last_window_title or '(no browser window)'}")
        if self.last_buttons:
            print("Ad check buttons: " + ", ".join(self.last_buttons))
        else:
            print("Ad check buttons: (none)")
        skip_names = [name for name in self.last_names if "skip" in name.lower() or looks_like_ad(name)]
        if skip_names:
            print("Ad check skip or ad names: " + ", ".join(skip_names))
        else:
            print("Ad check skip or ad names: (none)")

    def _speak_line(self, line: str) -> None:
        try:
            from core.voice import VoiceReply

            VoiceReply().speak(line)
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

    def _window_handle(self, element) -> int:
        try:
            return int(element.CurrentNativeWindowHandle or 0)
        except Exception as error:
            if element_gone(error):
                return 0
            raise

    def _youtube_music_window(self, uia):
        root = uia.GetRootElement()
        walker = uia.ControlViewWalker
        child = walker.GetFirstChildElement(root)
        foreground = int(user32.GetForegroundWindow() or 0)
        foreground_match = None
        music = None
        fallback = None
        while child:
            name = read_name(child)
            if name is None:
                child = walker.GetNextSiblingElement(child)
                continue
            lowered = name.lower()
            music_title = "YouTube Music" in name
            browser_title = "youtube" in lowered and any(marker in lowered for marker in BROWSER_MARKERS)
            if music_title or browser_title:
                if foreground and self._window_handle(child) == foreground:
                    foreground_match = child
                if music_title and music is None:
                    music = child
                elif browser_title and fallback is None:
                    fallback = child
            child = walker.GetNextSiblingElement(child)
        return foreground_match or music or fallback

    def _walk_names(self, window, uia) -> list[tuple[Any, str]]:
        from comtypes.gen.UIAutomationClient import TreeScope_Descendants, UIA_ButtonControlTypeId

        elements = window.FindAll(TreeScope_Descendants, uia.CreateTrueCondition())
        named: list[tuple[Any, str]] = []
        buttons: list[str] = []
        names: list[str] = []
        if elements is None:
            self.last_buttons = []
            self.last_names = []
            return named
        for index in range(int(elements.Length)):
            try:
                element = elements.GetElement(index)
            except Exception as error:
                if element_gone(error):
                    continue
                raise
            name = read_name(element)
            if not name:
                continue
            named.append((element, name))
            names.append(name)
            try:
                if int(element.CurrentControlType or 0) == UIA_ButtonControlTypeId:
                    buttons.append(name)
            except Exception as error:
                if not element_gone(error):
                    raise
        self.last_buttons = buttons
        self.last_names = names
        return named

    def _read_player(self) -> dict[str, Any]:
        empty = {
            "playing": False,
            "ad": False,
            "skip": False,
        }
        uia = self._automation()
        window = self._youtube_music_window(uia)
        if window is None:
            self.last_window_title = ""
            self.last_buttons = []
            self.last_names = []
            return empty
        self.last_window_title = read_name(window) or ""
        named = self._walk_names(window, uia)
        ad = False
        playing = False
        for _element, name in named:
            if name == "Pause":
                playing = True
            if looks_like_ad(name):
                ad = True
        skip = False
        for _element, name in named:
            if is_skip_button(name):
                skip = True
                ad = True
                break
        return {
            "playing": playing,
            "ad": ad,
            "skip": skip,
        }

    def _find_skip_button(self):
        uia = self._automation()
        window = self._youtube_music_window(uia)
        if window is None:
            return None
        for element, name in self._walk_names(window, uia):
            if is_skip_button(name):
                return element
        return None

    def _invoke_skip(self, element) -> bool:
        from comtypes.gen.UIAutomationClient import (
            IUIAutomationInvokePattern,
            UIA_InvokePatternId,
        )

        name = read_name(element) or "Skip"
        before_focus = foreground_window()
        before_mouse = cursor_pos()
        try:
            pattern = element.GetCurrentPattern(UIA_InvokePatternId)
        except Exception as error:
            if element_gone(error):
                return False
            raise
        if pattern is None:
            return False
        invoke = pattern.QueryInterface(IUIAutomationInvokePattern)
        try:
            invoke.Invoke()
        except Exception as error:
            if element_gone(error):
                return False
            raise
        time.sleep(0.15)
        after_focus = foreground_window()
        after_mouse = cursor_pos()
        if after_mouse != before_mouse:
            self.mouse_moved += 1
        if after_focus[0] != before_focus[0]:
            self.focus_stolen += 1
            restore_foreground(before_focus[0])
        print(f"Clicked YouTube Skip: {name}")
        return True


def browser_buttons() -> dict[str, Any]:
    initialized = init_com()
    try:
        watcher = AdWatcher(speak=False)
        uia = watcher._automation()
        window = watcher._youtube_music_window(uia)
        if window is None:
            return {"title": "", "buttons": []}
        title = read_name(window) or ""
        watcher._walk_names(window, uia)
        return {
            "title": title,
            "buttons": list(watcher.last_buttons),
            "names": list(watcher.last_names),
        }
    finally:
        if initialized:
            import comtypes

            comtypes.CoUninitialize()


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


CHROME_ONLY_NAMES = {
    "minimize",
    "maximize",
    "restore",
    "close",
    "back",
    "forward",
    "reload",
    "refresh",
    "new tab",
    "tab search",
    "search tabs",
    "bookmark this tab",
    "add this page to favorites (ctrl+d)",
    "favorites",
    "address and search bar",
    "view site information",
}


def is_browser_chrome_name(name: str) -> bool:
    cleaned = normalize_name(name)
    if not cleaned:
        return True
    if cleaned in CHROME_ONLY_NAMES:
        return True
    if cleaned.startswith("profile ") or " profile," in cleaned:
        return True
    if cleaned.endswith(" - memory usage") or "memory usage" in cleaned:
        return True
    return False


def page_elements() -> dict[str, Any]:
    from comtypes.gen.UIAutomationClient import (
        TreeScope_Descendants,
        UIA_ControlTypePropertyId,
        UIA_DocumentControlTypeId,
    )

    initialized = init_com()
    try:
        watcher = AdWatcher(speak=False)
        uia = watcher._automation()
        window = watcher._youtube_music_window(uia)
        if window is None:
            return {"title": "", "elements": []}
        title = read_name(window) or ""
        document = None
        try:
            condition = uia.CreatePropertyCondition(
                UIA_ControlTypePropertyId,
                UIA_DocumentControlTypeId,
            )
            document = window.FindFirst(TreeScope_Descendants, condition)
        except Exception as error:
            if not element_gone(error):
                raise
        root = document or window
        elements = root.FindAll(TreeScope_Descendants, uia.CreateTrueCondition())
        found: list[str] = []
        if elements is None:
            return {"title": title, "elements": found}
        for index in range(int(elements.Length)):
            try:
                element = elements.GetElement(index)
            except Exception as error:
                if element_gone(error):
                    continue
                raise
            name = read_name(element)
            if not name or is_browser_chrome_name(name):
                continue
            control = ""
            try:
                control = str(int(element.CurrentControlType or 0))
            except Exception as error:
                if not element_gone(error):
                    raise
            found.append(f"{name} [{control}]" if control else name)
        return {"title": title, "elements": found}
    finally:
        if initialized:
            import comtypes

            comtypes.CoUninitialize()


def capture_snapshot() -> str:
    session = current_session()
    page = page_elements()
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    title = str(session.get("title") or "").strip() or "(no media session)"
    lines = [
        stamp,
        f"session: {title}",
        f"window: {page.get('title') or '(no YouTube Music window)'}",
        "page:",
    ]
    elements = [str(item) for item in page.get("elements") or []]
    if elements:
        lines.extend(f"  {item}" for item in elements)
    else:
        lines.append("  (none)")
    lines.append("")
    return "\n".join(lines)
