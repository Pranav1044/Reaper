"""Play songs through the YouTube Music desktop API. No browser or input automation."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

if os.name == "nt":
    import winreg

from core.config import PROJECT_ROOT, ensure_local_config, load_config, save_config
from core.intent import load_commands, normalize, reply_text
from core.song_match import Track, best_name_score, name_variants, score_track, split_song_artist
from skills.ytmusic import _walk_tracks

DEFAULT_API_BASE = "http://127.0.0.1:26538"
DEFAULT_AUTH_ID = "reaper"
INSERT_AFTER_CURRENT = "INSERT_AFTER_CURRENT_VIDEO"
API_TIMEOUT_SECONDS = 20
AUTH_TIMEOUT_SECONDS = 60
START_WAIT_SECONDS = 30
QUEUE_WAIT_SECONDS = 8
API_RETRY_COUNT = 2
API_RETRY_PAUSE = 0.5
SW_HIDE = 0
SW_SHOWMINNOACTIVE = 7
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
APP_EXE_NAME = "YouTube Music.exe"
APP_PROCESS_NAMES = (APP_EXE_NAME,)
CREATE_NO_WINDOW = 0x08000000
HttpFn = Callable[..., tuple[int, Any]]


class YtmApiError(RuntimeError):
    """A YouTube Music desktop API problem that can be printed and logged."""


def now_stamp() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S%z")


def log_line(message: str, config: dict[str, Any] | None = None) -> Path:
    settings = config or load_config()
    log_name = str(settings.get("log_file") or "logs/reaper.log")
    path = Path(log_name)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = now_stamp()
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"{stamp} ytm-api {message}\n")
    return path


def report_failure(message: str, config: dict[str, Any] | None = None) -> None:
    print(f"{now_stamp()} {message}", flush=True)
    log_line(message, config)


API_FAIL_REPLY = "Sir, YouTube Music API se gaana nahi chal paya"
SONG_NOT_FOUND_REPLY = "Sorry sir, yeh gaana nahi mila"
VOICE_FAIL_TIMEOUT = 20
CLOSE_TITLE_SCORE = 0.84
CLOSE_ARTIST_SCORE = 0.70
PODCAST_MEDIA_TYPE = "PODCAST_EPISODE"


class SongNotFoundError(YtmApiError):
    """No search result matched the requested title and artist."""


VOLUME_UP_STEP = 20.0
VOLUME_DOWN_STEP = 10.0
VOLUME_MIN = 0.0
VOLUME_MAX = 100.0
VOLUME_FULL = 100.0
LISTEN_DUCK_VOLUME = 20.0
VOLUME_MATCH_EPSILON = 0.01
VOLUME_SETTLE_TRIES = 8
VOLUME_SETTLE_PAUSE = 0.05
VOLUME_SEARCH_STEPS = 16

_user_volume: float | None = None
_active_duck: dict[str, Any] | None = None


def volume_body(volume: float) -> dict[str, float]:
    return {"volume": volume}


def clamp_volume(volume: float) -> float:
    return max(VOLUME_MIN, min(VOLUME_MAX, float(volume)))


def volumes_match(left: float, right: float) -> bool:
    return abs(float(left) - float(right)) <= VOLUME_MATCH_EPSILON


def reset_volume_memory() -> None:
    global _user_volume, _active_duck
    _user_volume = None
    _active_duck = None


def saved_volume_level() -> float | None:
    return _user_volume


def user_volume_level() -> float | None:
    return _user_volume


def remember_volume_level(level: float) -> float:
    global _user_volume
    _user_volume = clamp_volume(level)
    return _user_volume


def working_volume_level(state: float, muted: bool) -> float:
    if _active_duck is not None:
        if _user_volume is not None:
            return _user_volume
        return float(_active_duck.get("restore_to", _active_duck["original"]))
    if muted and _user_volume is not None:
        return _user_volume
    if _user_volume is not None and not muted:
        return float(state)
    return float(state)


def note_volume_result(level: float, muted: bool) -> None:
    remember_volume_level(level)
    if _active_duck is not None:
        _active_duck["restore_to"] = float(level)
        _active_duck["stay_muted"] = bool(muted)
        _active_duck["volume_changed"] = True


def log_volume_change(
    before: float,
    after: float,
    config: dict[str, Any] | None = None,
) -> None:
    log_line(f"volume before={before:g} after={after:g}", config)


def read_volume_state(
    config: dict[str, Any] | None = None,
    *,
    http: HttpFn | None = None,
) -> tuple[float, bool] | None:
    settings = config or load_config()
    info = api_settings(settings)
    if not info["token"]:
        return None
    sender = http or http_request
    try:
        status, payload = sender("GET", f"{info['base']}/api/v1/volume", token=info["token"])
    except YtmApiError:
        return None
    if status != 200 or not isinstance(payload, dict):
        return None
    if "state" not in payload or "isMuted" not in payload:
        return None
    try:
        state = float(payload["state"])
    except (TypeError, ValueError):
        return None
    muted = payload["isMuted"]
    if not isinstance(muted, bool):
        return None
    return state, muted


def write_volume(
    volume: float,
    config: dict[str, Any] | None = None,
    *,
    http: HttpFn | None = None,
) -> bool:
    settings = config or load_config()
    info = api_settings(settings)
    if not info["token"]:
        return False
    sender = http or http_request
    try:
        status, _payload = sender(
            "POST",
            f"{info['base']}/api/v1/volume",
            token=info["token"],
            body=volume_body(volume),
        )
    except YtmApiError:
        return False
    return status == 204


def read_volume_after_write(
    previous: float | None,
    config: dict[str, Any] | None = None,
    *,
    http: HttpFn | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> tuple[float, bool] | None:
    pause = sleeper or time.sleep
    last: tuple[float, bool] | None = None
    for attempt in range(VOLUME_SETTLE_TRIES):
        current = read_volume_state(config, http=http)
        if current is not None:
            last = current
            if previous is None or not volumes_match(current[0], previous):
                return current
        if attempt + 1 < VOLUME_SETTLE_TRIES:
            pause(VOLUME_SETTLE_PAUSE)
    return last


def restore_volume_state(
    target_state: float,
    config: dict[str, Any] | None = None,
    *,
    http: HttpFn | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> bool:
    """Bring GET /api/v1/volume state back to target_state using only volume GET and POST."""
    target = clamp_volume(target_state)
    current = read_volume_state(config, http=http)
    if current is not None and volumes_match(current[0], target):
        return True
    before = None if current is None else current[0]
    if not write_volume(target, config, http=http):
        return False
    after = read_volume_after_write(before, config, http=http, sleeper=sleeper)
    if after is not None and volumes_match(after[0], target):
        return True

    low = VOLUME_MIN
    high = VOLUME_MAX
    best_write = target
    best_error = abs((after[0] if after is not None else target) - target)
    for _step in range(VOLUME_SEARCH_STEPS):
        mid = (low + high) / 2.0
        previous = None if after is None else after[0]
        if not write_volume(mid, config, http=http):
            return False
        after = read_volume_after_write(previous, config, http=http, sleeper=sleeper)
        if after is None:
            continue
        error = abs(after[0] - target)
        if error < best_error:
            best_error = error
            best_write = mid
        if volumes_match(after[0], target):
            return True
        if after[0] < target:
            low = mid
        else:
            high = mid
    if after is None or not volumes_match(after[0], target):
        write_volume(best_write, config, http=http)
        after = read_volume_after_write(
            None if after is None else after[0],
            config,
            http=http,
            sleeper=sleeper,
        )
        if after is not None:
            best_error = abs(after[0] - target)
    return best_error <= 1.0


def write_mute_state(
    muted: bool,
    config: dict[str, Any] | None = None,
    *,
    http: HttpFn | None = None,
) -> bool:
    current = read_volume_state(config, http=http)
    if current is None:
        return False
    _state, is_muted = current
    if is_muted == muted:
        return True
    settings = config or load_config()
    info = api_settings(settings)
    if not info["token"]:
        return False
    sender = http or http_request
    try:
        status, _payload = sender(
            "POST",
            f"{info['base']}/api/v1/toggle-mute",
            token=info["token"],
        )
    except YtmApiError:
        return False
    return status == 204


def begin_listen_duck(
    config: dict[str, Any] | None = None,
    *,
    http: HttpFn | None = None,
    api_ready: Callable[[str], bool] | None = None,
) -> dict[str, Any] | None:
    """Save the live song volume as user_volume, then lower it. Never save the ducked level."""
    global _active_duck
    settings = dict(config or load_config())
    info = api_settings(settings)
    ready = api_ready or api_responds
    if http is None and not ready(info["base"]):
        return None
    current = read_volume_state(settings, http=http)
    if current is None:
        return None
    state, muted = current
    intended = remember_volume_level(float(state))
    ducked_to = state
    if state > LISTEN_DUCK_VOLUME:
        if not write_volume(LISTEN_DUCK_VOLUME, settings, http=http):
            return None
        ducked_to = LISTEN_DUCK_VOLUME
    session = {
        "original": intended,
        "ducked_to": ducked_to,
        "restore_to": intended,
        "stay_muted": muted,
        "started_muted": muted,
        "volume_changed": False,
    }
    _active_duck = session
    return session


def end_listen_duck(
    session: dict[str, Any] | None,
    config: dict[str, Any] | None = None,
    *,
    http: HttpFn | None = None,
) -> None:
    """Restore the intended song volume after the reply. Never restore the ducked level."""
    global _active_duck
    if not session:
        _active_duck = None
        return
    original = float(session["original"])
    ducked_to = float(session.get("ducked_to", original))
    restore_to = float(session.get("restore_to", original))
    stay_muted = bool(session.get("stay_muted"))
    volume_changed = bool(session.get("volume_changed"))
    if (
        not volume_changed
        and volumes_match(restore_to, ducked_to)
        and original > ducked_to + VOLUME_MATCH_EPSILON
    ):
        restore_to = original
        volume_changed = False
    before = read_volume_state(config, http=http)
    before_level = ducked_to if before is None else before[0]
    if volume_changed:
        write_volume(restore_to, config, http=http)
    else:
        restore_volume_state(restore_to, config, http=http)
    write_mute_state(stay_muted, config, http=http)
    remember_volume_level(restore_to)
    after = read_volume_state(config, http=http)
    after_level = restore_to if after is None else after[0]
    log_line(
        f"volume restore before={before_level:g} after={after_level:g} target={restore_to:g}",
        config,
    )
    _active_duck = None


def _speak_line(
    text: str,
    config: dict[str, Any] | None = None,
    *,
    http: HttpFn | None = None,
    api_ready: Callable[[str], bool] | None = None,
) -> None:
    del http, api_ready
    result: dict[str, Any] = {}

    def worker() -> None:
        try:
            from core.voice import VoiceReply

            VoiceReply(config).speak(text)
            result["ok"] = True
        except Exception as error:
            result["error"] = error

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    thread.join(VOICE_FAIL_TIMEOUT)
    if thread.is_alive():
        fail_text = "Voice reply timed out."
        print(f"{now_stamp()} {fail_text}", flush=True)
        log_line(fail_text, config)
        return
    error = result.get("error")
    if error is not None:
        fail_text = f"Voice reply failed: {error}"
        print(f"{now_stamp()} {fail_text}", flush=True)
        log_line(fail_text, config)


def speak_text(
    text: str,
    config: dict[str, Any] | None = None,
    *,
    http: HttpFn | None = None,
    api_ready: Callable[[str], bool] | None = None,
) -> None:
    line = " ".join(str(text or "").split())
    if not line:
        return
    _speak_line(line, config, http=http, api_ready=api_ready)


def speak_api_failure(
    message: str,
    config: dict[str, Any] | None = None,
    *,
    http: HttpFn | None = None,
    api_ready: Callable[[str], bool] | None = None,
) -> None:
    report_failure(message, config)
    _speak_line(API_FAIL_REPLY, config, http=http, api_ready=api_ready)


def api_settings(config: dict[str, Any] | None = None) -> dict[str, str]:
    settings = config or load_config()
    base = str(settings.get("ytm_api_base") or DEFAULT_API_BASE).rstrip("/")
    auth_id = str(settings.get("ytm_auth_id") or DEFAULT_AUTH_ID).strip() or DEFAULT_AUTH_ID
    token = str(settings.get("ytm_access_token") or "").strip()
    return {"base": base, "auth_id": auth_id, "token": token}


def auth_path(auth_id: str) -> str:
    return f"/auth/{auth_id}"


def search_body(query: str) -> dict[str, str]:
    return {"query": query}


def queue_body(video_id: str) -> dict[str, str]:
    return {"videoId": video_id, "insertPosition": INSERT_AFTER_CURRENT}


def volume_request_plan() -> list[dict[str, Any]]:
    return [
        {
            "name": "volume_get",
            "method": "GET",
            "path": "/api/v1/volume",
            "auth": True,
            "body": None,
        },
        {
            "name": "volume_set",
            "method": "POST",
            "path": "/api/v1/volume",
            "auth": True,
            "body": volume_body(0),
        },
        {
            "name": "toggle_mute",
            "method": "POST",
            "path": "/api/v1/toggle-mute",
            "auth": True,
            "body": None,
        },
    ]


def request_plan(auth_id: str = DEFAULT_AUTH_ID, query: str = "", video_id: str = "") -> list[dict[str, Any]]:
    """Request shapes used to get a token and play one typed song."""
    return [
        {
            "name": "auth",
            "method": "POST",
            "path": auth_path(auth_id),
            "auth": False,
            "body": None,
        },
        {
            "name": "search",
            "method": "POST",
            "path": "/api/v1/search",
            "auth": True,
            "body": search_body(query),
        },
        {
            "name": "queue",
            "method": "POST",
            "path": "/api/v1/queue",
            "auth": True,
            "body": queue_body(video_id),
        },
        {
            "name": "queue_end",
            "method": "POST",
            "path": "/api/v1/queue",
            "auth": True,
            "body": {"videoId": video_id},
        },
        {
            "name": "queue_index",
            "method": "PATCH",
            "path": "/api/v1/queue",
            "auth": True,
            "body": {"index": 0},
        },
        {
            "name": "next",
            "method": "POST",
            "path": "/api/v1/next",
            "auth": True,
            "body": None,
        },
        {
            "name": "play",
            "method": "POST",
            "path": "/api/v1/play",
            "auth": True,
            "body": None,
        },
        {
            "name": "song",
            "method": "GET",
            "path": "/api/v1/song",
            "auth": True,
            "body": None,
        },
        {
            "name": "queue_info",
            "method": "GET",
            "path": "/api/v1/queue",
            "auth": True,
            "body": None,
        },
        {
            "name": "queue_next",
            "method": "GET",
            "path": "/api/v1/queue/next",
            "auth": True,
            "body": None,
        },
    ]


def _decode_body(raw: bytes) -> Any:
    if not raw:
        return None
    text = raw.decode("utf-8")
    if not text.strip():
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def endpoint_label(method: str, url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path or "/"
    return f"{method.upper()} {path}"


def _is_timeout(error: BaseException) -> bool:
    if isinstance(error, (TimeoutError, socket.timeout)):
        return True
    reason = getattr(error, "reason", None)
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return True
    text = str(error).lower()
    return "timed out" in text


def log_timeout(method: str, url: str, waited: float, config: dict[str, Any] | None = None) -> str:
    running = "yes" if app_process_running() else "no"
    message = (
        f"timeout {endpoint_label(method, url)} waited={waited:.1f}s "
        f"YouTube Music.exe running={running}"
    )
    log_line(message, config)
    return message


def http_request(
    method: str,
    url: str,
    *,
    token: str = "",
    body: dict[str, Any] | None = None,
    timeout: float = API_TIMEOUT_SECONDS,
    config: dict[str, Any] | None = None,
) -> tuple[int, Any]:
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return int(response.status), _decode_body(response.read())
    except urllib.error.HTTPError as error:
        return int(error.code), _decode_body(error.read())
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as error:
        waited = time.time() - started
        if _is_timeout(error):
            message = log_timeout(method, url, waited, config)
            raise YtmApiError(message) from error
        raise YtmApiError(
            f"{endpoint_label(method, url)} failed: {error}"
        ) from error


def http_request_with_retry(
    method: str,
    url: str,
    *,
    token: str = "",
    body: dict[str, Any] | None = None,
    timeout: float = API_TIMEOUT_SECONDS,
    config: dict[str, Any] | None = None,
    sleeper: Callable[[float], None] | None = None,
    retries: int = API_RETRY_COUNT,
) -> tuple[int, Any]:
    pause = sleeper or time.sleep
    last_error: YtmApiError | None = None
    attempts = max(1, retries + 1)
    for attempt in range(attempts):
        try:
            return http_request(
                method,
                url,
                token=token,
                body=body,
                timeout=timeout,
                config=config,
            )
        except YtmApiError as error:
            last_error = error
            if attempt + 1 >= attempts:
                break
            pause(API_RETRY_PAUSE)
    raise last_error or YtmApiError(f"{endpoint_label(method, url)} failed.")


def api_responds(base: str, timeout: float = 1.0) -> bool:
    """Return True when the API host sends any HTTP response."""
    request = urllib.request.Request(base, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout):
            return True
    except urllib.error.HTTPError:
        return True
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError):
        return False


def api_port_open(base: str, timeout: float = 1.0) -> bool:
    return api_responds(base, timeout=timeout)


def _pid_image_name(pid: int) -> str:
    if os.name != "nt" or pid <= 0:
        return ""
    import ctypes
    from ctypes import wintypes

    process_query = 0x1000
    handle = ctypes.windll.kernel32.OpenProcess(process_query, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        if ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return Path(buffer.value).name
        return ""
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def youtube_music_window_handles() -> list[int]:
    if os.name != "nt":
        return []
    import ctypes
    from ctypes import wintypes

    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd: int, _lparam: int) -> bool:
        pid = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if _pid_image_name(int(pid.value)).lower() == APP_EXE_NAME.lower():
            found.append(int(hwnd))
        return True

    ctypes.windll.user32.EnumWindows(callback, 0)
    return found


def _is_main_app_window(hwnd: int) -> bool:
    if os.name != "nt":
        return False
    import ctypes

    user32 = ctypes.windll.user32
    if not user32.IsWindowVisible(hwnd):
        return False
    style = int(user32.GetWindowLongW(hwnd, GWL_EXSTYLE))
    if style & WS_EX_TOOLWINDOW:
        return False
    return True


def hide_youtube_music_windows() -> None:
    """Keep the tray icon. Minimize only the visible main window, without activating it."""
    if os.name != "nt":
        return
    import ctypes

    for hwnd in youtube_music_window_handles():
        if _is_main_app_window(hwnd):
            ctypes.windll.user32.ShowWindow(hwnd, SW_SHOWMINNOACTIVE)


def app_process_running() -> bool:
    if os.name != "nt":
        return False
    try:
        output = subprocess.check_output(
            ["tasklist", "/FO", "CSV", "/NH"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError):
        output = ""
    lowered = output.lower()
    if any(name.lower() in lowered for name in APP_PROCESS_NAMES):
        return True
    return bool(youtube_music_window_handles())


def _add_exe(found: list[Path], path: Path) -> None:
    try:
        resolved = path.expanduser()
    except OSError:
        return
    if resolved.is_file() and resolved.name.lower() == APP_EXE_NAME.lower() and resolved not in found:
        found.append(resolved)


def _exe_from_display_icon(value: str) -> Path | None:
    text = str(value or "").strip().strip('"')
    if not text:
        return None
    if "," in text:
        text = text.rsplit(",", 1)[0].strip().strip('"')
    path = Path(text)
    if path.name.lower() == APP_EXE_NAME.lower():
        return path
    return None


def _registry_app_paths() -> list[Path]:
    if os.name != "nt":
        return []
    found: list[Path] = []
    roots = (
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    for hive, key_name in roots:
        try:
            key = winreg.OpenKey(hive, key_name)
        except OSError:
            continue
        index = 0
        while True:
            try:
                sub_name = winreg.EnumKey(key, index)
            except OSError:
                break
            index += 1
            try:
                sub = winreg.OpenKey(key, sub_name)
            except OSError:
                continue
            values: dict[str, str] = {}
            for value_name in ("DisplayName", "DisplayIcon", "InstallLocation"):
                try:
                    values[value_name] = str(winreg.QueryValueEx(sub, value_name)[0] or "")
                except OSError:
                    values[value_name] = ""
            winreg.CloseKey(sub)
            label = values["DisplayName"].lower()
            if "youtube music" not in label and "youtubemusic" not in label.replace(" ", ""):
                continue
            icon = _exe_from_display_icon(values["DisplayIcon"])
            if icon is not None:
                _add_exe(found, icon)
            location = values["InstallLocation"].strip().strip('"')
            if location:
                _add_exe(found, Path(location) / APP_EXE_NAME)
        winreg.CloseKey(key)
    return found


def _shortcut_target(path: Path) -> Path | None:
    if os.name != "nt":
        return None
    escaped = str(path).replace("'", "''")
    script = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('"
        + escaped
        + "'); Write-Output $s.TargetPath"
    )
    try:
        output = subprocess.check_output(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-Command",
                script,
            ],
            text=True,
            stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    target = output.strip().strip('"')
    return Path(target) if target else None


def _start_menu_app_paths() -> list[Path]:
    found: list[Path] = []
    roots = [
        Path(os.environ.get("APPDATA") or "") / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("PROGRAMDATA") or "") / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    ]
    for root in roots:
        if not root.is_dir():
            continue
        try:
            shortcuts = list(root.rglob("*.lnk"))
        except OSError:
            continue
        for shortcut in shortcuts:
            if "youtube music" not in shortcut.stem.lower():
                continue
            target = _shortcut_target(shortcut)
            if target is not None:
                _add_exe(found, target)
    return found


def _walk_for_exe(root: Path, max_depth: int = 4) -> list[Path]:
    found: list[Path] = []
    if not root.is_dir():
        return found
    root_depth = len(root.parts)
    try:
        for current, dirs, files in os.walk(root):
            depth = len(Path(current).parts) - root_depth
            if depth >= max_depth:
                dirs[:] = []
            if APP_EXE_NAME in files:
                _add_exe(found, Path(current) / APP_EXE_NAME)
    except OSError:
        return found
    return found


def candidate_app_paths() -> list[Path]:
    local = Path(os.environ.get("LOCALAPPDATA") or "")
    program_files = Path(os.environ.get("PROGRAMFILES") or r"C:\Program Files")
    program_files_x86 = Path(os.environ.get("PROGRAMFILES(X86)") or r"C:\Program Files (x86)")
    names = (
        Path("Programs") / "youtube-music" / APP_EXE_NAME,
        Path("Programs") / "YouTube Music" / APP_EXE_NAME,
        Path("youtube-music") / APP_EXE_NAME,
        Path("YouTube Music") / APP_EXE_NAME,
    )
    found: list[Path] = []
    for root in (local, program_files, program_files_x86):
        if not str(root):
            continue
        for name in names:
            _add_exe(found, root / name)
        for path in _walk_for_exe(root / "Programs"):
            _add_exe(found, path)
    for path in _registry_app_paths():
        _add_exe(found, path)
    for path in _start_menu_app_paths():
        _add_exe(found, path)
    return found


def start_app_hidden(exe: Path) -> None:
    if os.name != "nt":
        raise YtmApiError("Starting YouTube Music hidden is only possible on Windows.")
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = SW_HIDE
    subprocess.Popen(
        [str(exe)],
        startupinfo=startupinfo,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=CREATE_NO_WINDOW,
    )
    hide_youtube_music_windows()


def start_app_minimised(exe: Path) -> None:
    start_app_hidden(exe)


def ensure_app_api(
    base: str,
    *,
    port_open: Callable[[str], bool] | None = None,
    process_running: Callable[[], bool] | None = None,
    find_apps: Callable[[], list[Path]] | None = None,
    starter: Callable[[Path], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
    wait_seconds: float = START_WAIT_SECONDS,
) -> None:
    check_port = port_open or api_responds
    check_process = process_running or app_process_running
    locate = find_apps or candidate_app_paths
    launch = starter or start_app_hidden
    pause = sleeper or time.sleep

    running = check_process()
    if check_port(base):
        return

    started = False
    if not running:
        apps = locate()
        if not apps:
            raise YtmApiError(
                "YouTube Music is not running, and YouTube Music.exe was not found, "
                "so it could not be started hidden."
            )
        launch(apps[0])
        started = True

    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if started:
            hide_youtube_music_windows()
        if check_port(base):
            hide_youtube_music_windows()
            return
        pause(0.5)
    if started:
        raise YtmApiError(
            f"Started YouTube Music hidden, but {base} did not respond within {int(wait_seconds)} seconds."
        )
    raise YtmApiError(
        "YouTube Music is running, but the API at "
        f"{base} did not respond within {int(wait_seconds)} seconds. "
        "Enable the API Server plugin on port 26538."
    )


def save_access_token(token: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
    settings = dict(config or ensure_local_config())
    settings["ytm_api_base"] = str(settings.get("ytm_api_base") or DEFAULT_API_BASE)
    settings["ytm_auth_id"] = str(settings.get("ytm_auth_id") or DEFAULT_AUTH_ID)
    settings["ytm_access_token"] = token
    save_config(settings)
    return settings


def request_access_token(
    base: str,
    auth_id: str,
    *,
    http: HttpFn | None = None,
) -> str:
    sender = http or http_request
    status, payload = sender(
        "POST",
        f"{base}{auth_path(auth_id)}",
        timeout=AUTH_TIMEOUT_SECONDS,
    )
    if status == 403:
        raise YtmApiError(
            "YouTube Music refused the Reaper auth request. "
            "If a permission dialog is open, choose Allow, then run the script again."
        )
    if status != 200 or not isinstance(payload, dict) or not str(payload.get("accessToken") or "").strip():
        raise YtmApiError(f"Auth failed with status {status}.")
    return str(payload["accessToken"]).strip()


def token_works(base: str, token: str, *, http: HttpFn | None = None) -> bool:
    sender = http or http_request
    status, _payload = sender("GET", f"{base}/api/v1/song", token=token)
    return status in {200, 204}


def get_access_token(
    config: dict[str, Any] | None = None,
    *,
    http: HttpFn | None = None,
    force_new: bool = False,
) -> tuple[str, dict[str, Any]]:
    settings = dict(config or ensure_local_config())
    info = api_settings(settings)
    sender = http or http_request
    if info["token"] and not force_new:
        return info["token"], settings
    token = request_access_token(info["base"], info["auth_id"], http=sender)
    settings = save_access_token(token, settings)
    return token, settings


def tracks_from_search(payload: Any) -> list[Track]:
    found: list[Track] = []
    _walk_tracks(payload, found)
    unique: list[Track] = []
    seen: set[str] = set()
    for track in found:
        if track.id in seen:
            continue
        seen.add(track.id)
        unique.append(track)
    return unique


def close_title(heard: str, title: str) -> bool:
    target = normalize(heard)
    if not target:
        return False
    for variant in name_variants(title):
        if target == variant:
            return True
        if SequenceMatcher(None, target, variant).ratio() >= CLOSE_TITLE_SCORE:
            return True
    return False


def close_artist(heard: str, artists: list[str]) -> bool:
    target = normalize(heard)
    if not target:
        return True
    return any(best_name_score(target, artist) >= CLOSE_ARTIST_SCORE for artist in artists if artist)


def track_matches_query(query: str, track: Track) -> bool:
    guess = split_song_artist(query)
    if not close_title(guess.song, track.name):
        return False
    if guess.artist and not close_artist(guess.artist, track.artists):
        return False
    return True


def song_not_found_reply(config: dict[str, Any] | None = None) -> str:
    try:
        text = reply_text(load_commands(config), "not_found")
    except Exception:
        text = ""
    return text or SONG_NOT_FOUND_REPLY


def best_search_track(query: str, payload: Any) -> Track:
    tracks = tracks_from_search(payload)
    if not tracks:
        raise SongNotFoundError(f"No song result with a videoId was found for {query!r}.")
    matched = [track for track in tracks if track_matches_query(query, track)]
    if not matched:
        raise SongNotFoundError(f"No song matched the title and artist in {query!r}.")
    guess = split_song_artist(query)
    ranked = sorted(
        (score_track(guess, track) for track in matched),
        key=lambda item: item.score,
        reverse=True,
    )
    return ranked[0].track


def _api_call(
    method: str,
    url: str,
    *,
    token: str,
    body: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    expected: set[int],
    retry: bool = True,
    sleeper: Callable[[float], None] | None = None,
    config: dict[str, Any] | None = None,
) -> Any:
    if http is None:
        if retry:
            status, payload = http_request_with_retry(
                method,
                url,
                token=token,
                body=body,
                sleeper=sleeper,
                config=config,
            )
        else:
            status, payload = http_request(
                method,
                url,
                token=token,
                body=body,
                config=config,
            )
    else:
        sender = http
        last_error: YtmApiError | None = None
        attempts = (API_RETRY_COUNT + 1) if retry else 1
        status, payload = 0, None
        for attempt in range(attempts):
            try:
                status, payload = sender(method, url, token=token, body=body)
                last_error = None
                break
            except YtmApiError as error:
                last_error = error
                if attempt + 1 >= attempts:
                    raise
                (sleeper or time.sleep)(API_RETRY_PAUSE)
        if last_error is not None:
            raise last_error
    if status == 401:
        raise YtmApiError("unauthorized")
    if status not in expected:
        raise YtmApiError(f"{method} {url} failed with status {status}.")
    return payload


def wait_for_player(
    call: Callable[[str, str, dict[str, Any] | None, set[int]], Any],
    *,
    sleeper: Callable[[float], None],
    wait_seconds: float = START_WAIT_SECONDS,
) -> tuple[int, Any]:
    deadline = time.time() + wait_seconds
    last_error = "player did not become ready"
    while time.time() < deadline:
        try:
            payload = call("GET", "/api/v1/song", None, {200, 204}, retry=False)
            return (200 if isinstance(payload, dict) else 204), payload
        except YtmApiError as error:
            last_error = str(error)
            sleeper(0.5)
    raise YtmApiError(
        f"YouTube Music API responded, but the player was not ready within {int(wait_seconds)} seconds: {last_error}"
    )


def _song_fields(payload: Any) -> tuple[str, str, str]:
    if not isinstance(payload, dict):
        return "", "", ""
    return (
        str(payload.get("videoId") or ""),
        str(payload.get("title") or ""),
        str(payload.get("artist") or ""),
    )


def _song_paused(payload: Any) -> bool:
    return isinstance(payload, dict) and bool(payload.get("isPaused"))


def _session(
    config: dict[str, Any] | None = None,
    *,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> tuple[dict[str, Any], Callable[..., Any], Callable[[float], None]]:
    settings = dict(config or ensure_local_config())
    info = api_settings(settings)
    sender = http or http_request
    pause = sleeper or time.sleep
    ready = ensure_app or (lambda base: ensure_app_api(base))
    ready(info["base"])
    token, settings = get_access_token(settings, http=sender)

    def call(
        method: str,
        path: str,
        body: dict[str, Any] | None,
        expected: set[int],
        retry: bool = True,
    ) -> Any:
        nonlocal token, settings
        try:
            return _api_call(
                method,
                f"{info['base']}{path}",
                token=token,
                body=body,
                http=sender,
                expected=expected,
                retry=retry,
                sleeper=pause,
                config=settings,
            )
        except YtmApiError as error:
            if str(error) != "unauthorized":
                raise
            token, settings = get_access_token(settings, http=sender, force_new=True)
            return _api_call(
                method,
                f"{info['base']}{path}",
                token=token,
                body=body,
                http=sender,
                expected=expected,
                retry=retry,
                sleeper=pause,
                config=settings,
            )

    return settings, call, pause


def search_api_tracks(
    query: str,
    *,
    config: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> list[Track]:
    song_name = " ".join(str(query or "").split())
    if not song_name:
        return []
    _settings, call, pause = _session(
        config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    wait_for_player(call, sleeper=pause)
    payload = call("POST", "/api/v1/search", search_body(song_name), {200})
    return tracks_from_search(payload)


def play_video_id(
    video_id: str,
    *,
    title: str = "",
    artist: str = "",
    query: str = "",
    config: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    track_id = str(video_id or "").strip()
    if not track_id:
        raise YtmApiError("No videoId was given for API playback.")
    track = Track(id=track_id, uri=track_id, name=title or track_id, artists=[artist] if artist else [])
    settings, call, pause = _session(
        config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    return _play_track(
        track,
        query=query or title or track_id,
        settings=settings,
        call=call,
        pause=pause,
    )


def _is_refused(error: BaseException) -> bool:
    text = str(error).lower()
    return "10061" in text or "actively refused" in text or "connection refused" in text


def wait_for_api_without_launch(
    base: str,
    *,
    port_open: Callable[[str], bool] | None = None,
    sleeper: Callable[[float], None] | None = None,
    wait_seconds: float = START_WAIT_SECONDS,
) -> None:
    check_port = port_open or api_responds
    pause = sleeper or time.sleep
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if check_port(base):
            return
        pause(0.5)
    raise YtmApiError(
        f"POST /api/v1/search was refused, and {base} did not accept connections within {int(wait_seconds)} seconds."
    )


def play_typed_song(
    query: str,
    *,
    config: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    song_name = " ".join(str(query or "").split())
    if not song_name:
        raise YtmApiError("Type a song name.")
    settings, call, pause = _session(
        config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    wait_for_player(call, sleeper=pause)
    try:
        search_payload = call("POST", "/api/v1/search", search_body(song_name), {200})
    except YtmApiError as error:
        if not _is_refused(error):
            raise
        wait_for_api_without_launch(
            api_settings(settings)["base"],
            sleeper=pause,
        )
        search_payload = call("POST", "/api/v1/search", search_body(song_name), {200})
    track = best_search_track(song_name, search_payload)
    result = _play_track(
        track,
        query=song_name,
        settings=settings,
        call=call,
        pause=pause,
    )
    hide_youtube_music_windows()
    return result


def pause_song(
    *,
    config: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> None:
    _settings, call, _pause = _session(
        config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    call("POST", "/api/v1/pause", None, {204})
    hide_youtube_music_windows()


def resume_song(
    *,
    config: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> None:
    _settings, call, _pause = _session(
        config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    call("POST", "/api/v1/play", None, {204})
    hide_youtube_music_windows()


def skip_next(
    *,
    config: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> None:
    _settings, call, _pause = _session(
        config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    call("POST", "/api/v1/next", None, {204})
    hide_youtube_music_windows()


def skip_previous(
    *,
    config: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> None:
    _settings, call, _pause = _session(
        config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    call("POST", "/api/v1/previous", None, {204})
    hide_youtube_music_windows()


def _volume_payload(payload: Any) -> tuple[float, bool]:
    if not isinstance(payload, dict) or "state" not in payload or "isMuted" not in payload:
        raise YtmApiError("GET /api/v1/volume did not return state and isMuted.")
    try:
        state = float(payload["state"])
    except (TypeError, ValueError) as error:
        raise YtmApiError("GET /api/v1/volume returned a volume that is not a number.") from error
    muted = payload["isMuted"]
    if not isinstance(muted, bool):
        raise YtmApiError("GET /api/v1/volume returned isMuted that is not true or false.")
    return state, muted


def read_player_volume(
    *,
    config: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> tuple[float, bool]:
    _settings, call, _pause = _session(
        config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    return _volume_payload(call("GET", "/api/v1/volume", None, {200}))


def set_player_volume(
    volume: float,
    *,
    config: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> float:
    target = clamp_volume(volume)
    _settings, call, _pause = _session(
        config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    call("POST", "/api/v1/volume", volume_body(target), {204})
    hide_youtube_music_windows()
    return target


def apply_volume_level(
    volume: float,
    *,
    muted: bool,
    config: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> float:
    target = clamp_volume(volume)
    _settings, call, _pause = _session(
        config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    _state, is_muted = _volume_payload(call("GET", "/api/v1/volume", None, {200}))
    ducked = _active_duck is not None
    if not ducked:
        call("POST", "/api/v1/volume", volume_body(target), {204})
        if is_muted != muted:
            call("POST", "/api/v1/toggle-mute", None, {204})
    elif is_muted and not muted:
        call("POST", "/api/v1/toggle-mute", None, {204})
    elif not is_muted and muted:
        call("POST", "/api/v1/toggle-mute", None, {204})
    note_volume_result(target, muted)
    hide_youtube_music_windows()
    return target


def change_player_volume(
    delta: float,
    *,
    config: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> float:
    state, muted = read_player_volume(
        config=config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    before = working_volume_level(state, muted)
    after = apply_volume_level(
        before + delta,
        muted=False,
        config=config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    log_volume_change(before, after, config)
    return after


def volume_up(
    amount: float | None = None,
    *,
    config: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> float:
    step = VOLUME_UP_STEP if amount is None else float(amount)
    return change_player_volume(
        step,
        config=config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )


def volume_down(
    amount: float | None = None,
    *,
    config: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> float:
    step = VOLUME_DOWN_STEP if amount is None else float(amount)
    return change_player_volume(
        -step,
        config=config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )


def volume_set(
    level: float,
    *,
    config: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> float:
    state, muted = read_player_volume(
        config=config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    before = working_volume_level(state, muted)
    after = apply_volume_level(
        level,
        muted=False,
        config=config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    log_volume_change(before, after, config)
    return after


def volume_full(
    *,
    config: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> float:
    state, muted = read_player_volume(
        config=config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    before = working_volume_level(state, muted)
    after = apply_volume_level(
        VOLUME_FULL,
        muted=False,
        config=config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    log_volume_change(before, after, config)
    return after


def mute_song(
    *,
    config: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> bool:
    state, muted = read_player_volume(
        config=config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    level = working_volume_level(state, muted)
    remember_volume_level(level)
    apply_volume_level(
        level,
        muted=True,
        config=config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    log_volume_change(level, level, config)
    return True


def unmute_song(
    *,
    config: dict[str, Any] | None = None,
    http: HttpFn | None = None,
    ensure_app: Callable[[str], None] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> bool:
    state, muted = read_player_volume(
        config=config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    before = working_volume_level(state, muted)
    level = _user_volume if _user_volume is not None else before
    apply_volume_level(
        level,
        muted=False,
        config=config,
        http=http,
        ensure_app=ensure_app,
        sleeper=sleeper,
    )
    log_volume_change(before, level, config)
    return False


def _play_track(
    track: Track,
    *,
    query: str,
    settings: dict[str, Any],
    call: Callable[[str, str, dict[str, Any] | None, set[int]], Any],
    pause: Callable[[float], None],
) -> dict[str, Any]:
    song_status, song_payload = wait_for_player(call, sleeper=pause)
    queue_status = 204
    try:
        queue_payload = call("GET", "/api/v1/queue", None, {200, 204})
        queue_status = 200 if queue_payload is not None else 204
    except YtmApiError:
        # A failed queue read is not an empty player. Do not POST play over a pause.
        queue_status = 204 if song_status == 204 else 200

    nothing_playing = song_status == 204 or queue_status == 204
    queued = False

    if nothing_playing:
        call("POST", "/api/v1/queue", {"videoId": track.id}, {204})
        deadline = time.time() + QUEUE_WAIT_SECONDS
        while time.time() < deadline:
            try:
                queued_payload = call("GET", "/api/v1/queue", None, {200, 204}, retry=False)
            except YtmApiError:
                queued_payload = None
            if queued_payload is not None:
                queued = True
                break
            pause(0.4)
        call("PATCH", "/api/v1/queue", {"index": 0}, {204})
        current = call("GET", "/api/v1/song", None, {200, 204})
        if not _song_paused(current):
            call("POST", "/api/v1/play", None, {204})
    else:
        call("POST", "/api/v1/queue", queue_body(track.id), {204})
        deadline = time.time() + QUEUE_WAIT_SECONDS
        while time.time() < deadline:
            try:
                next_payload = call("GET", "/api/v1/queue/next", None, {200, 204}, retry=False)
            except YtmApiError:
                next_payload = None
            if isinstance(next_payload, dict) and str(next_payload.get("videoId") or "") == track.id:
                queued = True
                break
            pause(0.4)
        call("POST", "/api/v1/next", None, {204})

    pause(0.6)
    deadline = time.time() + QUEUE_WAIT_SECONDS
    playing_id = ""
    playing_title = ""
    playing_artist = ""
    song_payload: Any = None
    while time.time() < deadline:
        song_payload = call("GET", "/api/v1/song", None, {200, 204})
        playing_id, playing_title, playing_artist = _song_fields(song_payload)
        if playing_id == track.id:
            break
        pause(0.4)
    user_paused = _song_paused(song_payload)
    media_type = ""
    if isinstance(song_payload, dict):
        media_type = str(song_payload.get("mediaType") or "")
    if media_type == PODCAST_MEDIA_TYPE:
        try:
            call("POST", "/api/v1/pause", None, {204})
        except YtmApiError:
            pass
        raise SongNotFoundError(
            f"Search played a podcast episode for {query!r}, so it was stopped."
        )

    result = {
        "query": query,
        "video_id": track.id,
        "title": track.name,
        "artist": track.artist_label,
        "queued_next": queued,
        "fresh_start": nothing_playing,
        "playing_id": playing_id,
        "playing_title": playing_title,
        "playing_artist": playing_artist,
        "paused": user_paused,
        "ok": playing_id == track.id,
    }
    if user_paused and playing_id == track.id:
        result["ok"] = True
    if not result["ok"]:
        raise YtmApiError(
            "The song was searched and queued, but the player did not switch to "
            f"{track.name} ({track.id}). Now playing: {playing_title or 'unknown'}."
        )
    log_line(
        f"played query={query} videoId={track.id} title={track.name}",
        settings,
    )
    return result
