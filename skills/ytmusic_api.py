"""Play songs through the YouTube Music desktop API. No browser or input automation."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from core.config import PROJECT_ROOT, ensure_local_config, load_config, save_config
from core.song_match import Track, score_track, split_song_artist
from skills.ytmusic import _walk_tracks

DEFAULT_API_BASE = "http://127.0.0.1:26538"
DEFAULT_AUTH_ID = "reaper"
INSERT_AFTER_CURRENT = "INSERT_AFTER_CURRENT_VIDEO"
API_TIMEOUT_SECONDS = 20
AUTH_TIMEOUT_SECONDS = 90
START_WAIT_SECONDS = 40
QUEUE_WAIT_SECONDS = 8
SW_SHOWMINNOACTIVE = 7
APP_PROCESS_NAMES = (
    "YouTube Music.exe",
    "pear-desktop.exe",
    "Pear Desktop.exe",
)
HttpFn = Callable[..., tuple[int, Any]]


class YtmApiError(RuntimeError):
    """A YouTube Music desktop API problem that can be printed and logged."""


def log_line(message: str, config: dict[str, Any] | None = None) -> Path:
    settings = config or load_config()
    log_name = str(settings.get("log_file") or "logs/reaper.log")
    path = Path(log_name)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"{stamp} ytm-api {message}\n")
    return path


def report_failure(message: str, config: dict[str, Any] | None = None) -> None:
    print(message)
    log_line(message, config)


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
            "name": "next",
            "method": "POST",
            "path": "/api/v1/next",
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


def http_request(
    method: str,
    url: str,
    *,
    token: str = "",
    body: dict[str, Any] | None = None,
    timeout: float = API_TIMEOUT_SECONDS,
) -> tuple[int, Any]:
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return int(response.status), _decode_body(response.read())
    except urllib.error.HTTPError as error:
        return int(error.code), _decode_body(error.read())
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as error:
        raise YtmApiError(f"YouTube Music API request failed: {error}") from error


def api_port_open(base: str, timeout: float = 1.0) -> bool:
    parsed = urlparse(base)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 80
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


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
        return False
    lowered = output.lower()
    return any(name.lower() in lowered for name in APP_PROCESS_NAMES)


def candidate_app_paths() -> list[Path]:
    local = Path(os.environ.get("LOCALAPPDATA") or "")
    program_files = Path(os.environ.get("PROGRAMFILES") or r"C:\Program Files")
    program_files_x86 = Path(os.environ.get("PROGRAMFILES(X86)") or r"C:\Program Files (x86)")
    names = (
        Path("Programs") / "youtube-music" / "YouTube Music.exe",
        Path("Programs") / "YouTube Music" / "YouTube Music.exe",
        Path("youtube-music") / "YouTube Music.exe",
        Path("Programs") / "pear-desktop" / "Pear Desktop.exe",
        Path("Programs") / "pear-desktop" / "pear-desktop.exe",
        Path("Programs") / "Pear Desktop" / "Pear Desktop.exe",
        Path("pear-desktop") / "Pear Desktop.exe",
    )
    roots = [local, program_files, program_files_x86]
    found: list[Path] = []
    for root in roots:
        if not str(root):
            continue
        for name in names:
            path = root / name
            if path.is_file() and path not in found:
                found.append(path)
    return found


def start_app_minimised(exe: Path) -> None:
    if os.name != "nt":
        raise YtmApiError("Starting YouTube Music minimised is only possible on Windows.")
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = SW_SHOWMINNOACTIVE
    subprocess.Popen(
        [str(exe)],
        startupinfo=startupinfo,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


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
    check_port = port_open or api_port_open
    check_process = process_running or app_process_running
    locate = find_apps or candidate_app_paths
    launch = starter or start_app_minimised
    pause = sleeper or time.sleep

    if check_port(base):
        return

    if check_process():
        deadline = time.time() + wait_seconds
        while time.time() < deadline:
            if check_port(base):
                return
            pause(0.5)
        raise YtmApiError(
            "YouTube Music is running, but the API at "
            f"{base} is not reachable. Enable the API Server plugin on port 26538."
        )

    apps = locate()
    if not apps:
        raise YtmApiError(
            "YouTube Music is not running, and starting it minimised is not possible "
            "because the app executable was not found."
        )
    launch(apps[0])
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if check_port(base):
            return
        pause(0.5)
    raise YtmApiError(
        f"Started {apps[0].name} minimised, but the API at {base} did not become reachable."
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
        try:
            if token_works(info["base"], info["token"], http=sender):
                return info["token"], settings
        except YtmApiError:
            pass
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


def best_search_track(query: str, payload: Any) -> Track:
    tracks = tracks_from_search(payload)
    if not tracks:
        raise YtmApiError(f"No song result with a videoId was found for {query!r}.")
    guess = split_song_artist(query)
    ranked = sorted(
        (score_track(guess, track) for track in tracks),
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
) -> Any:
    sender = http or http_request
    status, payload = sender(method, url, token=token, body=body)
    if status == 401:
        raise YtmApiError("unauthorized")
    if status not in expected:
        raise YtmApiError(f"{method} {url} failed with status {status}.")
    return payload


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

    settings = dict(config or ensure_local_config())
    info = api_settings(settings)
    sender = http or http_request
    pause = sleeper or time.sleep
    ready = ensure_app or (lambda base: ensure_app_api(base))
    ready(info["base"])

    token, settings = get_access_token(settings, http=sender)

    def call(method: str, path: str, body: dict[str, Any] | None, expected: set[int]) -> Any:
        nonlocal token, settings
        try:
            return _api_call(
                method,
                f"{info['base']}{path}",
                token=token,
                body=body,
                http=sender,
                expected=expected,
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
            )

    search_payload = call("POST", "/api/v1/search", search_body(song_name), {200})
    track = best_search_track(song_name, search_payload)
    call("POST", "/api/v1/queue", queue_body(track.id), {204})

    deadline = time.time() + QUEUE_WAIT_SECONDS
    queued = False
    while time.time() < deadline:
        try:
            next_payload = call("GET", "/api/v1/queue/next", None, {200, 204})
        except YtmApiError:
            next_payload = None
        if isinstance(next_payload, dict) and str(next_payload.get("videoId") or "") == track.id:
            queued = True
            break
        pause(0.4)

    call("POST", "/api/v1/next", None, {204})
    pause(0.6)
    song_payload = call("GET", "/api/v1/song", None, {200, 204})
    playing_id = ""
    playing_title = ""
    playing_artist = ""
    if isinstance(song_payload, dict):
        playing_id = str(song_payload.get("videoId") or "")
        playing_title = str(song_payload.get("title") or "")
        playing_artist = str(song_payload.get("artist") or "")

    result = {
        "query": song_name,
        "video_id": track.id,
        "title": track.name,
        "artist": track.artist_label,
        "queued_next": queued,
        "playing_id": playing_id,
        "playing_title": playing_title,
        "playing_artist": playing_artist,
        "ok": playing_id == track.id,
    }
    if not result["ok"]:
        raise YtmApiError(
            "The song was searched and queued, but the player did not switch to "
            f"{track.name} ({track.id}). Now playing: {playing_title or 'unknown'}."
        )
    log_line(
        f"played query={song_name} videoId={track.id} title={track.name}",
        settings,
    )
    return result
