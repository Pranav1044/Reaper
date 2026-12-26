"""Unused Spotify desktop UI automation.

Step 6 no longer starts songs through the Spotify window. Play uses YouTube
Music unless `music_service` is `spotify`. This module is kept only as old notes.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any
from urllib.parse import quote

from core.song_match import Track, normalize

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SW_RESTORE = 9
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
KEYEVENTF_KEYUP = 0x0002
VK_RETURN = 0x0D
VK_TAB = 0x09
VK_MENU = 0x12

IDLE_TITLES = {
    "",
    "spotify",
    "spotify free",
    "spotify premium",
    "spotify.exe",
}
SEARCH_WAIT_SECONDS = 4.0
PLAY_WAIT_SECONDS = 8.0
WINDOW_WAIT_SECONDS = 15.0
SEARCH_OPENED_REPLY = "Sir, search khol diya hai, aap play daba do"


class SpotifyDesktopError(RuntimeError):
    """A desktop Spotify problem that Reaper can say out loud."""


def spotify_exe_candidates() -> list[Path]:
    paths = []
    appdata = os.environ.get("APPDATA") or ""
    local = os.environ.get("LOCALAPPDATA") or ""
    if appdata:
        paths.append(Path(appdata) / "Spotify" / "Spotify.exe")
    if local:
        paths.append(Path(local) / "Microsoft" / "WindowsApps" / "Spotify.exe")
        paths.append(Path(local) / "Spotify" / "Spotify.exe")
    return paths


def process_image_name(pid: int) -> str:
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return Path(buffer.value).name.lower()
        return ""
    finally:
        kernel32.CloseHandle(handle)


def window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value.strip()


def spotify_windows() -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if process_image_name(int(pid.value)) != "spotify.exe":
            return True
        title = window_title(hwnd)
        if not title:
            return True
        found.append((int(hwnd), title))
        return True

    user32.EnumWindows(callback, 0)
    return found


def current_spotify_title() -> str:
    windows = spotify_windows()
    if not windows:
        return ""
    playing = [title for _hwnd, title in windows if title_looks_playing(title)]
    if playing:
        return playing[0]
    return windows[0][1]


def title_looks_playing(title: str) -> bool:
    cleaned = title.strip()
    lowered = cleaned.lower()
    if lowered in IDLE_TITLES:
        return False
    if "advertisement" in lowered:
        return False
    return bool(cleaned)


def title_matches_song(title: str, song: str) -> bool:
    if not title_looks_playing(title):
        return False
    heard = normalize(song)
    shown = normalize(title)
    if not heard:
        return title_looks_playing(title)
    if heard in shown:
        return True
    words = [word for word in heard.split() if len(word) >= 3]
    if words and all(word in shown for word in words):
        return True
    return False


def focus_window(hwnd: int) -> None:
    user32.ShowWindow(hwnd, SW_RESTORE)
    user32.keybd_event(VK_MENU, 0, 0, 0)
    user32.SetForegroundWindow(hwnd)
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    time.sleep(0.2)


def click_point(x: int, y: int) -> None:
    user32.SetCursorPos(int(x), int(y))
    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def double_click_point(x: int, y: int) -> None:
    click_point(x, y)
    time.sleep(0.05)
    click_point(x, y)


def send_key(vk: int) -> None:
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
    time.sleep(0.08)


class SpotifyDesktop:
    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = config or {}
        self.search_wait = float(self.config.get("spotify_search_wait_seconds") or SEARCH_WAIT_SECONDS)
        self.play_wait = float(self.config.get("spotify_play_wait_seconds") or PLAY_WAIT_SECONDS)

    def launch(self) -> bool:
        if spotify_windows():
            return True
        for path in spotify_exe_candidates():
            if path.exists():
                subprocess.Popen([str(path)], close_fds=True)
                return self.wait_for_window() is not None
        try:
            os.startfile("spotify:")  # type: ignore[attr-defined]
            return self.wait_for_window() is not None
        except OSError:
            return False

    def wait_for_window(self, timeout: float = WINDOW_WAIT_SECONDS) -> tuple[int, str] | None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            windows = spotify_windows()
            if windows:
                return windows[0]
            time.sleep(0.3)
        return None

    def open_search(self, query: str) -> None:
        cleaned = query.strip()
        if not cleaned:
            raise SpotifyDesktopError("No song name was given.")
        if not self.launch():
            raise SpotifyDesktopError("Spotify desktop app could not be opened.")
        uri = "spotify:search:" + quote(cleaned)
        try:
            os.startfile(uri)  # type: ignore[attr-defined]
        except OSError as error:
            raise SpotifyDesktopError(f"Spotify search could not be opened: {error}") from error
        time.sleep(self.search_wait)
        window = self.wait_for_window()
        if window is None:
            raise SpotifyDesktopError("Spotify desktop window was not found after search.")
        focus_window(window[0])

    def play_query(self, query: str) -> dict[str, Any]:
        before = current_spotify_title()
        self.open_search(query)
        started = self.try_start_first_song()
        title = self.wait_for_playing_title(query, before)
        confirmed = bool(title) and title_matches_song(title, query)
        if not confirmed and title_looks_playing(title) and title != before:
            confirmed = title_matches_song(title, query) or self._title_changed_to_track(title, before)
            if confirmed and not title_matches_song(title, query):
                confirmed = False
        return {
            "query": query,
            "started_attempt": started,
            "title": title or current_spotify_title(),
            "confirmed": confirmed,
            "reply": "" if confirmed else SEARCH_OPENED_REPLY,
        }

    def play_track(self, track: Track) -> dict[str, Any]:
        query = track.name
        if track.artists:
            query = f"{track.name} {track.artist_label}"
        return self.play_query(query)

    def login_is_blocking(self, hwnd: int) -> bool:
        names = self._named_elements(hwnd)
        markers = (
            "log in",
            "sign up free",
            "scan code to log in",
            "redirecting to browser",
            "spotify - login",
        )
        lowered = [name.lower() for name in names]
        return any(marker in item for item in lowered for marker in markers)

    def try_start_first_song(self) -> bool:
        window = self.wait_for_window(timeout=3)
        if window is None:
            return False
        hwnd, _title = window
        focus_window(hwnd)
        if self.login_is_blocking(hwnd):
            return False
        if self._invoke_first_song(hwnd):
            return True
        return self._keyboard_start(hwnd)

    def wait_for_playing_title(self, song: str, before: str) -> str:
        deadline = time.time() + self.play_wait
        last = current_spotify_title()
        while time.time() < deadline:
            last = current_spotify_title()
            if title_matches_song(last, song):
                return last
            time.sleep(0.35)
        return last

    def currently_playing_name(self) -> str:
        title = current_spotify_title()
        if title_looks_playing(title):
            return title
        return ""

    def _title_changed_to_track(self, title: str, before: str) -> bool:
        return title_looks_playing(title) and title != before

    def _automation(self):
        try:
            import comtypes.client
            from comtypes.gen.UIAutomationClient import IUIAutomation
        except Exception:
            import comtypes.client

            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen.UIAutomationClient import IUIAutomation
        return comtypes.client.CreateObject(
            "{ff48dba4-60ef-4201-aa87-54103eef594e}",
            interface=IUIAutomation,
        )

    def _named_elements(self, hwnd: int) -> list[str]:
        try:
            uia = self._automation()
            root = uia.ElementFromHandle(hwnd)
            if root is None:
                return []
            elements = root.FindAll(4, uia.CreateTrueCondition())
            if elements is None:
                return []
            names: list[str] = []
            for index in range(elements.Length):
                name = str(elements.GetElement(index).CurrentName or "").strip()
                if name:
                    names.append(name)
            return names
        except Exception:
            return []

    def _invoke_first_song(self, hwnd: int) -> bool:
        try:
            uia = self._automation()
            root = uia.ElementFromHandle(hwnd)
            if root is None:
                return False
            condition = uia.CreateTrueCondition()
            elements = root.FindAll(4, condition)
            if elements is None:
                return False
            candidates: list[tuple[int, str, Any]] = []
            for index in range(elements.Length):
                element = elements.GetElement(index)
                name = str(element.CurrentName or "").strip()
                control = int(element.CurrentControlType or 0)
                if not name:
                    continue
                lowered = name.lower()
                if lowered in {"songs", "artists", "albums", "playlists", "podcasts", "spotify"}:
                    continue
                if "log in" in lowered or "sign up" in lowered:
                    continue
                if control in {50007, 50029, 50000, 50025}:
                    candidates.append((control, name, element))
            song_items = [
                item
                for item in candidates
                if item[0] in {50007, 50029} and " - " not in item[1][:2]
            ]
            chosen = song_items[0] if song_items else None
            if chosen is None:
                play_buttons = [item for item in candidates if item[1].lower() in {"play", "play song"}]
                chosen = play_buttons[0] if play_buttons else None
            if chosen is None:
                return False
            element = chosen[2]
            try:
                pattern = element.GetCurrentPattern(10000)
                if pattern is not None:
                    invoke = pattern.QueryInterface(
                        comtypes.gen.UIAutomationClient.IUIAutomationInvokePattern
                    )
                    invoke.Invoke()
                    time.sleep(0.4)
                    return True
            except Exception:
                pass
            rect = element.CurrentBoundingRectangle
            left, top, right, bottom = int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
            if right > left and bottom > top:
                double_click_point((left + right) // 2, (top + bottom) // 2)
                time.sleep(0.4)
                return True
        except Exception:
            return False
        return False

    def _keyboard_start(self, hwnd: int) -> bool:
        focus_window(hwnd)
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        width = max(1, rect.right - rect.left)
        height = max(1, rect.bottom - rect.top)
        click_point(rect.left + int(width * 0.45), rect.top + int(height * 0.42))
        time.sleep(0.2)
        for _ in range(4):
            send_key(VK_TAB)
        send_key(VK_RETURN)
        time.sleep(0.3)
        double_click_point(rect.left + int(width * 0.38), rect.top + int(height * 0.40))
        return True
