"""Check typed-song playback requests against the uploaded YouTube Music API definition."""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path
from typing import Any

from skills.ytmusic_api import (
    APP_EXE_NAME,
    AUTH_TIMEOUT_SECONDS,
    DEFAULT_API_BASE,
    DEFAULT_AUTH_ID,
    INSERT_AFTER_CURRENT,
    START_WAIT_SECONDS,
    SW_HIDE,
    SongNotFoundError,
    YtmApiError,
    api_settings,
    best_search_track,
    ensure_app_api,
    get_access_token,
    http_request,
    log_line,
    now_stamp,
    play_typed_song,
    queue_body,
    request_plan,
    search_body,
    speak_text,
    track_matches_query,
    begin_listen_duck,
    end_listen_duck,
    mute_song,
    reset_volume_memory,
    saved_volume_level,
    unmute_song,
    volume_body,
    volume_down,
    volume_full,
    volume_request_plan,
    volume_set,
    volume_up,
)

ROOT = Path(__file__).resolve().parent
API_PATH = ROOT / "ytm-api.json"
SCRIPT_PATH = ROOT / "play_song.py"
RUN_PATH = ROOT / "reaper.py"
CLIENT_PATH = ROOT / "skills" / "ytmusic_api.py"
PLAYBACK_PATHS = (
    RUN_PATH,
    SCRIPT_PATH,
    CLIENT_PATH,
    ROOT / "skills" / "ytmusic.py",
    ROOT / "skills" / "youtube.py",
    ROOT / "skills" / "spotify.py",
    ROOT / "spotify_test.py",
    ROOT / "controls_test.py",
)
GITIGNORE_PATH = ROOT / ".gitignore"
EXAMPLE_PATH = ROOT / "config.example.json"
BANNED_IMPORTS = {
    "webbrowser",
    "pywhatkit",
    "pyautogui",
    "keyboard",
    "mouse",
    "pynput",
    "ctypes.wintypes",
}
BANNED_CALLS = {
    "webbrowser.open",
    "pywhatkit",
    "SetForegroundWindow",
    "mouse_event",
    "keybd_event",
    "SendInput",
}
BANNED_TEXT = (
    "youtube.com",
    "youtu.be",
    "music.youtube.com",
    "watch?v=",
)


def load_api() -> dict[str, Any]:
    with API_PATH.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise RuntimeError(f"API definition is not an object: {API_PATH}")
    return data


def fail(name: str, detail: str) -> bool:
    print(f"FAIL: {name}: {detail}")
    return False


def pass_(name: str) -> bool:
    print(f"PASS: {name}")
    return True


def schema_for(api: dict[str, Any], path: str, method: str) -> dict[str, Any]:
    entry = ((api.get("paths") or {}).get(path) or {}).get(method.lower())
    if not isinstance(entry, dict):
        raise AssertionError(f"API definition has no {method.upper()} {path}")
    return entry


def json_schema(entry: dict[str, Any], status: str) -> dict[str, Any]:
    content = (((entry.get("responses") or {}).get(status) or {}).get("content") or {}).get(
        "application/json"
    ) or {}
    schema = content.get("schema") or {}
    return schema if isinstance(schema, dict) else {}


def request_schema(entry: dict[str, Any]) -> dict[str, Any]:
    content = ((entry.get("requestBody") or {}).get("content") or {}).get("application/json") or {}
    schema = content.get("schema") or {}
    return schema if isinstance(schema, dict) else {}


def check_api_definition() -> bool:
    api = load_api()
    ok = True
    auth = schema_for(api, "/auth/{id}", "post")
    if auth.get("security") != []:
        ok = fail("auth security", "POST /auth/{id} should not require a bearer token") and ok
    auth_schema = json_schema(auth, "200")
    if "accessToken" not in (auth_schema.get("required") or []):
        ok = fail("auth response", "200 response must require accessToken") and ok
    if "403" not in (auth.get("responses") or {}):
        ok = fail("auth 403", "POST /auth/{id} must document 403") and ok

    search = schema_for(api, "/api/v1/search", "post")
    search_schema = request_schema(search)
    if search_schema.get("required") != ["query"]:
        ok = fail("search body", "search must require query") and ok
    search_props = set((search_schema.get("properties") or {}).keys())
    if search_props != {"query", "params", "continuation"}:
        ok = fail("search properties", f"unexpected search fields: {sorted(search_props)}") and ok

    queue = schema_for(api, "/api/v1/queue", "post")
    queue_schema = request_schema(queue)
    if queue_schema.get("required") != ["videoId"]:
        ok = fail("queue body", "queue must require videoId") and ok
    insert = ((queue_schema.get("properties") or {}).get("insertPosition") or {})
    if INSERT_AFTER_CURRENT not in (insert.get("enum") or []):
        ok = fail("insertPosition", "queue must allow INSERT_AFTER_CURRENT_VIDEO") and ok
    if "204" not in (queue.get("responses") or {}):
        ok = fail("queue 204", "queue add must succeed with 204") and ok

    nxt = schema_for(api, "/api/v1/next", "post")
    if "204" not in (nxt.get("responses") or {}):
        ok = fail("next 204", "POST /api/v1/next must succeed with 204") and ok

    play = schema_for(api, "/api/v1/play", "post")
    if "204" not in (play.get("responses") or {}):
        ok = fail("play 204", "POST /api/v1/play must succeed with 204") and ok

    pause = schema_for(api, "/api/v1/pause", "post")
    if "204" not in (pause.get("responses") or {}):
        ok = fail("pause 204", "POST /api/v1/pause must succeed with 204") and ok

    queue_get = schema_for(api, "/api/v1/queue", "get")
    if "200" not in (queue_get.get("responses") or {}) or "204" not in (queue_get.get("responses") or {}):
        ok = fail("queue get", "GET /api/v1/queue must document 200 and 204") and ok

    queue_patch = schema_for(api, "/api/v1/queue", "patch")
    patch_schema = request_schema(queue_patch)
    if patch_schema.get("required") != ["index"]:
        ok = fail("queue index", "PATCH /api/v1/queue must require index") and ok
    if "204" not in (queue_patch.get("responses") or {}):
        ok = fail("queue patch 204", "PATCH /api/v1/queue must succeed with 204") and ok

    song = schema_for(api, "/api/v1/song", "get")
    song_required = set(json_schema(song, "200").get("required") or [])
    if not {"title", "artist", "videoId"}.issubset(song_required):
        ok = fail("song response", "GET /api/v1/song must require title, artist, and videoId") and ok

    queue_next = schema_for(api, "/api/v1/queue/next", "get")
    next_required = set(json_schema(queue_next, "200").get("required") or [])
    if "videoId" not in next_required:
        ok = fail("queue next", "GET /api/v1/queue/next must require videoId") and ok

    volume_get = schema_for(api, "/api/v1/volume", "get")
    volume_required = set(json_schema(volume_get, "200").get("required") or [])
    if volume_required != {"state", "isMuted"}:
        ok = fail("volume get", "GET /api/v1/volume must require state and isMuted") and ok

    volume_post = schema_for(api, "/api/v1/volume", "post")
    volume_schema = request_schema(volume_post)
    if volume_schema.get("required") != ["volume"]:
        ok = fail("volume post", "POST /api/v1/volume must require volume") and ok
    if set((volume_schema.get("properties") or {}).keys()) != {"volume"}:
        ok = fail("volume post", "POST /api/v1/volume must send only volume") and ok
    if "204" not in (volume_post.get("responses") or {}):
        ok = fail("volume 204", "POST /api/v1/volume must succeed with 204") and ok

    mute_post = schema_for(api, "/api/v1/toggle-mute", "post")
    if "204" not in (mute_post.get("responses") or {}):
        ok = fail("mute 204", "POST /api/v1/toggle-mute must succeed with 204") and ok
    if mute_post.get("requestBody"):
        ok = fail("mute body", "POST /api/v1/toggle-mute must not send a body") and ok

    security = ((api.get("components") or {}).get("securitySchemes") or {}).get("bearerAuth") or {}
    if security.get("scheme") != "bearer":
        ok = fail("bearer", "API calls must use HTTP bearer auth") and ok
    return pass_("API definition shapes") if ok else False


def check_request_plan() -> bool:
    api = load_api()
    plan = request_plan(DEFAULT_AUTH_ID, "Liggi", "abc123")
    by_name = {item["name"]: item for item in plan}
    ok = True

    auth = by_name["auth"]
    if auth["method"] != "POST" or auth["path"] != "/auth/reaper" or auth["auth"] or auth["body"] is not None:
        ok = fail("auth request", f"unexpected auth request: {auth}") and ok
    schema_for(api, "/auth/{id}", "post")

    search = by_name["search"]
    search_schema = request_schema(schema_for(api, "/api/v1/search", "post"))
    if search["method"] != "POST" or search["path"] != "/api/v1/search" or not search["auth"]:
        ok = fail("search request", f"unexpected search request: {search}") and ok
    body = search["body"] or {}
    missing = [key for key in (search_schema.get("required") or []) if key not in body]
    extra = [key for key in body if key not in (search_schema.get("properties") or {})]
    if missing or extra or body.get("query") != "Liggi":
        ok = fail("search body", f"missing={missing} extra={extra} body={body}") and ok

    queue = by_name["queue"]
    queue_schema = request_schema(schema_for(api, "/api/v1/queue", "post"))
    qbody = queue["body"] or {}
    missing = [key for key in (queue_schema.get("required") or []) if key not in qbody]
    extra = [key for key in qbody if key not in (queue_schema.get("properties") or {})]
    allowed = ((queue_schema.get("properties") or {}).get("insertPosition") or {}).get("enum") or []
    if (
        queue["method"] != "POST"
        or queue["path"] != "/api/v1/queue"
        or not queue["auth"]
        or missing
        or extra
        or qbody.get("insertPosition") not in allowed
        or qbody.get("insertPosition") != INSERT_AFTER_CURRENT
    ):
        ok = fail("queue request", f"missing={missing} extra={extra} body={qbody}") and ok

    nxt = by_name["next"]
    if nxt["method"] != "POST" or nxt["path"] != "/api/v1/next" or nxt["body"] is not None or not nxt["auth"]:
        ok = fail("next request", f"unexpected next request: {nxt}") and ok

    queue_end = by_name["queue_end"]
    end_schema = request_schema(schema_for(api, "/api/v1/queue", "post"))
    end_body = queue_end["body"] or {}
    end_missing = [key for key in (end_schema.get("required") or []) if key not in end_body]
    end_extra = [key for key in end_body if key not in (end_schema.get("properties") or {})]
    if queue_end["method"] != "POST" or queue_end["path"] != "/api/v1/queue" or end_missing or end_extra:
        ok = fail("empty queue add", f"missing={end_missing} extra={end_extra} body={end_body}") and ok

    queue_index = by_name["queue_index"]
    patch_schema = request_schema(schema_for(api, "/api/v1/queue", "patch"))
    index_body = queue_index["body"] or {}
    index_missing = [key for key in (patch_schema.get("required") or []) if key not in index_body]
    index_extra = [key for key in index_body if key not in (patch_schema.get("properties") or {})]
    if (
        queue_index["method"] != "PATCH"
        or queue_index["path"] != "/api/v1/queue"
        or index_missing
        or index_extra
        or index_body.get("index") != 0
    ):
        ok = fail("queue index request", f"missing={index_missing} extra={index_extra} body={index_body}") and ok

    play = by_name["play"]
    if play["method"] != "POST" or play["path"] != "/api/v1/play" or play["body"] is not None or not play["auth"]:
        ok = fail("play request", f"unexpected play request: {play}") and ok

    if search_body("Liggi") != {"query": "Liggi"}:
        ok = fail("search helper", "search_body must send only query") and ok
    if queue_body("abc123") != {"videoId": "abc123", "insertPosition": INSERT_AFTER_CURRENT}:
        ok = fail("queue helper", "queue_body must add after the current song") and ok

    volume_plan = {item["name"]: item for item in volume_request_plan()}
    volume_get = volume_plan["volume_get"]
    if volume_get["method"] != "GET" or volume_get["path"] != "/api/v1/volume" or volume_get["body"] is not None:
        ok = fail("volume get request", f"unexpected volume get: {volume_get}") and ok
    volume_set = volume_plan["volume_set"]
    set_schema = request_schema(schema_for(api, "/api/v1/volume", "post"))
    set_body = volume_set["body"] or {}
    set_missing = [key for key in (set_schema.get("required") or []) if key not in set_body]
    set_extra = [key for key in set_body if key not in (set_schema.get("properties") or {})]
    if (
        volume_set["method"] != "POST"
        or volume_set["path"] != "/api/v1/volume"
        or not volume_set["auth"]
        or set_missing
        or set_extra
        or volume_body(12) != {"volume": 12}
    ):
        ok = fail("volume set request", f"missing={set_missing} extra={set_extra} body={set_body}") and ok
    mute_toggle = volume_plan["toggle_mute"]
    if (
        mute_toggle["method"] != "POST"
        or mute_toggle["path"] != "/api/v1/toggle-mute"
        or mute_toggle["body"] is not None
        or not mute_toggle["auth"]
    ):
        ok = fail("mute request", f"unexpected mute request: {mute_toggle}") and ok
    schema_for(api, "/api/v1/toggle-mute", "post")
    return pass_("script request shapes match the API definition") if ok else False


def search_item(video_id: str, title: str, artist: str) -> dict[str, Any]:
    return {
        "musicResponsiveListItemRenderer": {
            "playlistItemData": {"videoId": video_id},
            "flexColumns": [
                {
                    "musicResponsiveListItemFlexColumnRenderer": {
                        "text": {"runs": [{"text": title}]}
                    }
                },
                {
                    "musicResponsiveListItemFlexColumnRenderer": {
                        "text": {"runs": [{"text": artist}]}
                    }
                },
            ],
        }
    }


def search_payload(items: list[tuple[str, str, str]]) -> dict[str, Any]:
    return {
        "contents": {
            "tabbedSearchResultsRenderer": {
                "tabs": [
                    {
                        "tabRenderer": {
                            "content": {
                                "sectionListRenderer": {
                                    "contents": [
                                        {
                                            "musicShelfRenderer": {
                                                "contents": [
                                                    search_item(video_id, title, artist)
                                                    for video_id, title, artist in items
                                                ]
                                            }
                                        }
                                    ]
                                }
                            }
                        }
                    }
                ]
            }
        }
    }


def sample_search_payload() -> dict[str, Any]:
    return search_payload(
        [
            ("cover1", "Liggi cover", "Someone"),
            ("liggi1", "Liggi", "Ritviz"),
        ]
    )


def laptop_search_payload() -> dict[str, Any]:
    return search_payload(
        [
            (
                "podcast1",
                '"Hope Is the Thing with Feathers": Rhiannon Giddens on New Album, AI, Ed Sheeran, Macklemore & Trump',
                "Democracy Now!",
            ),
            ("lijiye-long", "Naihar Se Apna Manga Lijiye", "Pawan Singh & Sona Singh"),
            ("hope-alex", "Hope", "Alex G"),
            ("hope-ed", "Hope", "Ed Sheeran"),
            ("liggi1", "Liggi", "Ritviz"),
        ]
    )


class FakeApi:
    def __init__(
        self,
        token: str = "saved-token",
        empty: bool = False,
        search: dict[str, Any] | None = None,
        media_type: str = "AUDIO",
        titles: dict[str, tuple[str, str]] | None = None,
    ) -> None:
        self.token = token
        self.calls: list[dict[str, Any]] = []
        self.auth_count = 0
        self.empty = empty
        self.current_id = "" if empty else "old-song"
        self.next_id = ""
        self.queue_ids: list[str] = [] if empty else ["old-song"]
        self.playing = not empty
        self.paused = False
        self.volume = 80.0
        self.written_volume = 80.0
        self.muted = False
        self.search = search or sample_search_payload()
        self.media_type = media_type
        self.titles = titles or {
            "liggi1": ("Liggi", "Ritviz"),
            "hope-alex": ("Hope", "Alex G"),
            "hope-ed": ("Hope", "Ed Sheeran"),
            "podcast1": (
                '"Hope Is the Thing with Feathers": Rhiannon Giddens on New Album, AI, Ed Sheeran, Macklemore & Trump',
                "Democracy Now!",
            ),
            "lijiye-long": ("Naihar Se Apna Manga Lijiye", "Pawan Singh & Sona Singh"),
        }

    def read_from_write(self, written: float) -> float:
        return written

    def __call__(
        self,
        method: str,
        url: str,
        token: str = "",
        body: dict[str, Any] | None = None,
        timeout: float = 20,
    ) -> tuple[int, Any]:
        self.calls.append(
            {"method": method, "url": url, "token": token, "body": body, "timeout": timeout}
        )
        path = url.split("26538", 1)[-1]
        if path == "/auth/reaper":
            self.auth_count += 1
            return 200, {"accessToken": "fresh-token"}
        if token != self.token and token != "fresh-token":
            return 401, "Unauthorized"
        if path == "/api/v1/song" and method == "GET":
            if not self.current_id:
                return 204, None
            title, artist = self.titles.get(self.current_id, ("Old Song", "Other"))
            return 200, {
                "title": title,
                "artist": artist,
                "views": 1,
                "songDuration": 100,
                "videoId": self.current_id,
                "mediaType": self.media_type if self.current_id != "old-song" else "AUDIO",
                "isPaused": self.paused,
            }
        if path == "/api/v1/search":
            return 200, self.search
        if path == "/api/v1/queue" and method == "GET":
            if not self.queue_ids:
                return 204, None
            return 200, {}
        if path == "/api/v1/queue" and method == "POST":
            video_id = str((body or {}).get("videoId") or "")
            insert = str((body or {}).get("insertPosition") or "INSERT_AT_END")
            if insert == INSERT_AFTER_CURRENT and self.queue_ids:
                self.queue_ids.insert(1, video_id)
                self.next_id = video_id
            else:
                self.queue_ids.append(video_id)
                if len(self.queue_ids) == 1:
                    self.next_id = ""
                else:
                    self.next_id = video_id
            return 204, None
        if path == "/api/v1/queue" and method == "PATCH":
            index = int((body or {}).get("index") or 0)
            if 0 <= index < len(self.queue_ids):
                self.current_id = self.queue_ids[index]
            return 204, None
        if path == "/api/v1/queue/next":
            if not self.next_id:
                return 204, None
            title, artist = self.titles.get(self.next_id, ("Liggi", "Ritviz"))
            return 200, {
                "title": title,
                "artist": artist,
                "views": 1,
                "songDuration": 100,
                "videoId": self.next_id,
                "mediaType": self.media_type,
            }
        if path == "/api/v1/next":
            if self.next_id:
                self.current_id = self.next_id
            return 204, None
        if path == "/api/v1/play":
            self.playing = True
            self.paused = False
            if not self.current_id and self.queue_ids:
                self.current_id = self.queue_ids[0]
            return 204, None
        if path == "/api/v1/pause":
            self.playing = False
            self.paused = True
            return 204, None
        if path == "/api/v1/previous":
            return 204, None
        if path == "/api/v1/volume" and method == "GET":
            return 200, {"state": self.volume, "isMuted": self.muted}
        if path == "/api/v1/volume" and method == "POST":
            written = float((body or {}).get("volume"))
            self.written_volume = written
            self.volume = self.read_from_write(written)
            return 204, None
        if path == "/api/v1/toggle-mute" and method == "POST":
            self.muted = not self.muted
            return 204, None
        return 500, {"error": path}


def check_play_sequence() -> bool:
    fake = FakeApi()
    saved: dict[str, Any] = {}

    def save_token(token: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
        settings = dict(config or {})
        settings["ytm_access_token"] = token
        saved.update(settings)
        fake.token = token
        return settings

    import skills.ytmusic_api as client

    original_save = client.save_access_token
    original_log = client.log_line
    client.save_access_token = save_token  # type: ignore[assignment]
    client.log_line = lambda message, config=None: ROOT / "logs" / "reaper.log"  # type: ignore[assignment]
    try:
        result = play_typed_song(
            "Liggi",
            config={
                "ytm_api_base": DEFAULT_API_BASE,
                "ytm_auth_id": DEFAULT_AUTH_ID,
                "ytm_access_token": "saved-token",
                "log_file": "logs/reaper.log",
            },
            http=fake,
            ensure_app=lambda base: None,
            sleeper=lambda seconds: None,
        )
    except YtmApiError as error:
        return fail("play sequence", str(error))
    finally:
        client.save_access_token = original_save  # type: ignore[assignment]
        client.log_line = original_log  # type: ignore[assignment]

    paths = [(call["method"], call["url"].split("26538", 1)[-1], call["body"]) for call in fake.calls]
    needed = [
        ("GET", "/api/v1/song", None),
        ("POST", "/api/v1/search", {"query": "Liggi"}),
        ("GET", "/api/v1/queue", None),
        ("POST", "/api/v1/queue", {"videoId": "liggi1", "insertPosition": INSERT_AFTER_CURRENT}),
        ("POST", "/api/v1/next", None),
    ]
    ok = True
    for item in needed:
        if item not in paths:
            ok = fail("play sequence", f"missing request {item} in {paths}") and ok
    if fake.auth_count != 0:
        ok = fail("token reuse", "saved token should be reused") and ok
    if any(call["token"] != "saved-token" for call in fake.calls if "/api/" in call["url"]):
        ok = fail("bearer token", "API calls must send the saved bearer token") and ok
    if not result.get("ok") or result.get("video_id") != "liggi1":
        ok = fail("best result", f"expected Liggi, got {result}") and ok
    chosen = best_search_track("Liggi", sample_search_payload())
    if chosen.id != "liggi1":
        ok = fail("best search track", f"chose {chosen.id}") and ok
    return pass_("search, queue after current, then skip") if ok else False


def check_new_token_saved() -> bool:
    fake = FakeApi(token="fresh-token")
    saved: dict[str, Any] = {}

    def save_token(token: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
        settings = dict(config or {})
        settings["ytm_access_token"] = token
        saved.update(settings)
        return settings

    import skills.ytmusic_api as client

    original_save = client.save_access_token
    original_log = client.log_line
    client.save_access_token = save_token  # type: ignore[assignment]
    client.log_line = lambda message, config=None: ROOT / "logs" / "reaper.log"  # type: ignore[assignment]
    try:
        play_typed_song(
            "Liggi",
            config={
                "ytm_api_base": DEFAULT_API_BASE,
                "ytm_auth_id": DEFAULT_AUTH_ID,
                "ytm_access_token": "",
                "log_file": "logs/reaper.log",
            },
            http=fake,
            ensure_app=lambda base: None,
            sleeper=lambda seconds: None,
        )
    except YtmApiError as error:
        return fail("new token", str(error))
    finally:
        client.save_access_token = original_save  # type: ignore[assignment]
        client.log_line = original_log  # type: ignore[assignment]

    auth_calls = [call for call in fake.calls if call["url"].endswith("/auth/reaper")]
    if len(auth_calls) != 1 or auth_calls[0]["method"] != "POST" or auth_calls[0]["body"] is not None:
        return fail("new token", f"unexpected auth calls: {auth_calls}")
    if saved.get("ytm_access_token") != "fresh-token":
        return fail("new token", "access token was not saved")
    if auth_calls[0]["timeout"] != AUTH_TIMEOUT_SECONDS or AUTH_TIMEOUT_SECONDS != 60:
        return fail("new token", f"auth wait must be 60 seconds, got {auth_calls[0]['timeout']}")
    return pass_("new access token is requested and saved")


def _run_play(fake: FakeApi) -> dict[str, Any]:
    import skills.ytmusic_api as client

    original_save = client.save_access_token
    original_log = client.log_line
    client.save_access_token = (  # type: ignore[assignment]
        lambda token, config=None: {**(config or {}), "ytm_access_token": token}
    )
    client.log_line = lambda message, config=None: ROOT / "logs" / "reaper.log"  # type: ignore[assignment]
    try:
        return play_typed_song(
            "Liggi",
            config={
                "ytm_api_base": DEFAULT_API_BASE,
                "ytm_auth_id": DEFAULT_AUTH_ID,
                "ytm_access_token": fake.token,
                "log_file": "logs/reaper.log",
            },
            http=fake,
            ensure_app=lambda base: None,
            sleeper=lambda seconds: None,
        )
    finally:
        client.save_access_token = original_save  # type: ignore[assignment]
        client.log_line = original_log  # type: ignore[assignment]


def check_empty_queue_play() -> bool:
    fake = FakeApi(empty=True)
    try:
        result = _run_play(fake)
    except YtmApiError as error:
        return fail("empty queue", str(error))
    paths = [(call["method"], call["url"].split("26538", 1)[-1], call["body"]) for call in fake.calls]
    needed = [
        ("GET", "/api/v1/song", None),
        ("GET", "/api/v1/queue", None),
        ("POST", "/api/v1/search", {"query": "Liggi"}),
        ("POST", "/api/v1/queue", {"videoId": "liggi1"}),
        ("PATCH", "/api/v1/queue", {"index": 0}),
        ("POST", "/api/v1/play", None),
    ]
    ok = True
    for item in needed:
        if item not in paths:
            ok = fail("empty queue", f"missing request {item} in {paths}") and ok
    if ("POST", "/api/v1/next", None) in paths:
        ok = fail("empty queue", "fresh start should not skip with next") and ok
    if not result.get("ok") or not result.get("fresh_start"):
        ok = fail("empty queue", f"expected a fresh-start play, got {result}") and ok
    return pass_("empty queue adds the song, sets index 0, then plays") if ok else False


def check_hidden_start() -> bool:
    launched: list[Path] = []
    polls = {"count": 0}

    def port_open(base: str) -> bool:
        polls["count"] += 1
        return polls["count"] > 2

    try:
        ensure_app_api(
            DEFAULT_API_BASE,
            port_open=port_open,
            process_running=lambda: False,
            find_apps=lambda: [Path("C:/YouTube Music/YouTube Music.exe")],
            starter=lambda exe: launched.append(exe),
            sleeper=lambda seconds: None,
            wait_seconds=START_WAIT_SECONDS,
        )
    except YtmApiError as error:
        return fail("hidden start", str(error))
    if launched != [Path("C:/YouTube Music/YouTube Music.exe")]:
        return fail("hidden start", f"did not start the found exe: {launched}")
    source = CLIENT_PATH.read_text(encoding="utf-8")
    if "SW_HIDE" not in source or "wShowWindow = SW_HIDE" not in source:
        return fail("hidden start", "start must hide the window")
    if START_WAIT_SECONDS != 30:
        return fail("hidden start", "API wait must be 30 seconds")
    if APP_EXE_NAME != "YouTube Music.exe":
        return fail("hidden start", "must look for YouTube Music.exe")
    if SW_HIDE != 0:
        return fail("hidden start", "SW_HIDE must be 0")
    if "SetForegroundWindow" in source:
        return fail("hidden start", "must not bring a window to the front")
    if "hide_youtube_music_windows" not in source:
        return fail("hidden start", "must hide YouTube Music windows after start")
    if "SW_SHOWMINNOACTIVE" not in source or "WS_EX_TOOLWINDOW" not in source:
        return fail("tray", "must leave the tray icon and minimize only the main window")
    if "ShowWindow(hwnd, SW_HIDE)" in source:
        return fail("tray", "must not hide every YouTube Music window")
    return pass_("starts YouTube Music.exe hidden and waits for the API")


def check_start_missing_exe() -> bool:
    try:
        ensure_app_api(
            DEFAULT_API_BASE,
            port_open=lambda base: False,
            process_running=lambda: False,
            find_apps=lambda: [],
            starter=lambda exe: None,
            sleeper=lambda seconds: None,
            wait_seconds=1,
        )
    except YtmApiError as error:
        if "YouTube Music.exe was not found" not in str(error):
            return fail("missing exe", str(error))
        return pass_("missing YouTube Music.exe is reported")
    return fail("missing exe", "expected a failure when the exe is missing")


def imported_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def check_no_automation() -> bool:
    ok = True
    for path in PLAYBACK_PATHS:
        if not path.is_file():
            ok = fail("no automation", f"missing {path.name}") and ok
            continue
        names = imported_names(path)
        banned = sorted(name for name in names if name in BANNED_IMPORTS or name.split(".")[0] in BANNED_IMPORTS)
        text = path.read_text(encoding="utf-8")
        hits = [item for item in BANNED_CALLS if item in text]
        links = [item for item in BANNED_TEXT if item in text]
        startfile_url = "os.startfile" in text and ("http://" in text or "https://" in text)
        if banned or hits or links or startfile_url:
            ok = fail("no automation", f"{path.name} uses {banned or hits or links or ['os.startfile URL']}") and ok
    return pass_("no browser, mouse, keyboard, or YouTube links") if ok else False


def check_run_file() -> bool:
    if not RUN_PATH.is_file():
        return fail("run file", "reaper.py is missing")
    run_text = RUN_PATH.read_text(encoding="utf-8")
    play_text = SCRIPT_PATH.read_text(encoding="utf-8")
    ok = True
    if "API playback" not in run_text or "print_startup" not in run_text:
        ok = fail("startup", "reaper.py must print the file path and API playback") and ok
    if "play_typed_song" not in run_text:
        ok = fail("run file", "reaper.py must use play_typed_song") and ok
    if "listen_for_commands" not in run_text or "WakeWordEngine" not in run_text:
        ok = fail("listen", "python reaper.py with no song must listen for Reaper") and ok
    if "pause_song" not in run_text:
        ok = fail("listen", "spoken pause must use the API pause call") and ok
    if "speak_api_failure" not in run_text:
        ok = fail("run file", "reaper.py must speak and log API failures") and ok
    if "speak_text" not in run_text or "speak=True" not in run_text:
        ok = fail("voice replies", "reaper.py must speak replies on the laptop") and ok
    if "now_stamp" not in run_text:
        ok = fail("timestamps", "reaper.py log lines must include the current time") and ok
    if 'routed.intent == "sleep"' not in run_text:
        ok = fail("sleep", "reaper.py must sleep on reaper sleep") and ok
    if "begin_listen_duck" not in run_text or '"mute"' not in run_text:
        ok = fail("volume", "reaper.py must duck on wake and handle mute") and ok
    if "from reaper import main" not in play_text or "play_typed_song" in play_text:
        ok = fail("play_song.py", "play_song.py must use the reaper.py playback path") and ok
    if "API playback" not in play_text:
        ok = fail("play_song.py", "play_song.py must print API playback") and ok
    client_text = CLIENT_PATH.read_text(encoding="utf-8")
    if "speak_api_failure" not in client_text or "API_FAIL_REPLY" not in client_text:
        ok = fail("voice failure", "API failures must be spoken and logged") and ok
    spotify_text = (ROOT / "skills" / "spotify.py").read_text(encoding="utf-8")
    if "play_video_id" not in spotify_text or "open_track" in spotify_text:
        ok = fail("spotify play", "SpotifyClient.play_track must use the desktop API") and ok
    return pass_("reaper.py is the API playback run file") if ok else False


def check_api_failure_speaks() -> bool:
    import skills.ytmusic_api as client

    spoken: list[str] = []
    logged: list[str] = []
    original_log = client.log_line

    class FakeVoice:
        def __init__(self, config=None) -> None:
            del config

        def speak(self, text: str, voice: str | None = None, style: str | None = None) -> str:
            del voice, style
            spoken.append(text)
            return "fake"

    client.log_line = lambda message, config=None: logged.append(message) or (ROOT / "logs" / "reaper.log")  # type: ignore[assignment]
    import core.voice as voice_mod

    original_voice = voice_mod.VoiceReply
    voice_mod.VoiceReply = FakeVoice  # type: ignore[misc, assignment]
    try:
        client.speak_api_failure("YouTube Music.exe was not found", {"log_file": "logs/reaper.log"})
    finally:
        client.log_line = original_log  # type: ignore[assignment]
        voice_mod.VoiceReply = original_voice
    if spoken != [client.API_FAIL_REPLY]:
        return fail("voice failure", f"spoke {spoken}")
    if "YouTube Music.exe was not found" not in logged:
        return fail("voice failure", f"did not log the error: {logged}")
    return pass_("API failure is spoken and logged")


def check_timeout_log() -> bool:
    import socket
    import threading

    import skills.ytmusic_api as client

    logged: list[str] = []
    original_log = client.log_line
    original_running = client.app_process_running
    client.log_line = lambda message, config=None: logged.append(message) or (ROOT / "logs" / "reaper.log")  # type: ignore[assignment]
    client.app_process_running = lambda: True  # type: ignore[assignment]
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]

    def hang() -> None:
        try:
            conn, _addr = server.accept()
            time_mod = __import__("time")
            time_mod.sleep(2)
            conn.close()
        except OSError:
            return

    threading.Thread(target=hang, daemon=True).start()
    token = "secret-token-must-not-appear"
    try:
        http_request(
            "POST",
            f"http://127.0.0.1:{port}/api/v1/search",
            token=token,
            body={"query": "Liggi"},
            timeout=0.3,
        )
        return fail("timeout log", "expected a timeout")
    except YtmApiError as error:
        text = str(error)
    finally:
        client.log_line = original_log  # type: ignore[assignment]
        client.app_process_running = original_running  # type: ignore[assignment]
        server.close()
    joined = " ".join(logged + [text])
    ok = True
    if "POST /api/v1/search" not in joined:
        ok = fail("timeout log", f"endpoint missing: {joined}") and ok
    if "waited=" not in joined:
        ok = fail("timeout log", f"wait time missing: {joined}") and ok
    if "YouTube Music.exe running=yes" not in joined:
        ok = fail("timeout log", f"process state missing: {joined}") and ok
    if token in joined:
        ok = fail("timeout log", "token was logged") and ok
    return pass_("timeout log names the endpoint, wait, and process") if ok else False


def check_no_launch_when_running() -> bool:
    launched: list[Path] = []
    try:
        ensure_app_api(
            DEFAULT_API_BASE,
            port_open=lambda base: False,
            process_running=lambda: True,
            find_apps=lambda: [Path("C:/YouTube Music/YouTube Music.exe")],
            starter=lambda exe: launched.append(exe),
            sleeper=lambda seconds: None,
            wait_seconds=0,
        )
    except YtmApiError:
        pass
    if launched:
        return fail("no relaunch", f"launched while process existed: {launched}")
    return pass_("timeout does not launch YouTube Music when the process exists")


def check_token_reuse_and_401() -> bool:
    fake = FakeApi(token="fresh-token")
    saved: dict[str, Any] = {}

    def save_token(token: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
        settings = dict(config or {})
        settings["ytm_access_token"] = token
        saved.update(settings)
        fake.token = token
        return settings

    import skills.ytmusic_api as client

    original_save = client.save_access_token
    original_log = client.log_line
    client.save_access_token = save_token  # type: ignore[assignment]
    client.log_line = lambda message, config=None: ROOT / "logs" / "reaper.log"  # type: ignore[assignment]
    try:
        token, _settings = get_access_token(
            {
                "ytm_api_base": DEFAULT_API_BASE,
                "ytm_auth_id": DEFAULT_AUTH_ID,
                "ytm_access_token": "saved-token",
            },
            http=fake,
        )
        if token != "saved-token" or fake.auth_count != 0:
            return fail("token reuse", "saved token should be reused without a new auth request")
        play_typed_song(
            "Liggi",
            config={
                "ytm_api_base": DEFAULT_API_BASE,
                "ytm_auth_id": DEFAULT_AUTH_ID,
                "ytm_access_token": "stale-token",
                "log_file": "logs/reaper.log",
            },
            http=fake,
            ensure_app=lambda base: None,
            sleeper=lambda seconds: None,
        )
    except YtmApiError as error:
        return fail("401 refresh", str(error))
    finally:
        client.save_access_token = original_save  # type: ignore[assignment]
        client.log_line = original_log  # type: ignore[assignment]
    if fake.auth_count != 1:
        return fail("401 refresh", f"expected one new auth after 401, got {fake.auth_count}")
    if saved.get("ytm_access_token") != "fresh-token":
        return fail("401 refresh", "new token was not saved")
    return pass_("saved token is reused until the API returns 401")


def check_refused_search_does_not_launch() -> bool:
    from skills.ytmusic_api import wait_for_api_without_launch

    launched = {"count": 0}
    polls = {"count": 0}

    def port_open(base: str) -> bool:
        del base
        polls["count"] += 1
        return polls["count"] > 2

    try:
        wait_for_api_without_launch(
            DEFAULT_API_BASE,
            port_open=port_open,
            sleeper=lambda seconds: None,
            wait_seconds=START_WAIT_SECONDS,
        )
    except YtmApiError as error:
        return fail("refused search", str(error))
    source = CLIENT_PATH.read_text(encoding="utf-8")
    if "wait_for_api_without_launch" not in source or "launch(" in source.split("def wait_for_api_without_launch", 1)[-1].split("def play_typed_song", 1)[0]:
        return fail("refused search", "refused search recovery must not launch the app")
    if launched["count"]:
        return fail("refused search", "launch was called")
    play_source = source.split("def play_typed_song", 1)[-1]
    if "10061" not in source or "wait_for_api_without_launch" not in play_source:
        return fail("refused search", "play must recover a refused POST /api/v1/search without launching")
    return pass_("refused search waits for the API and does not launch")


def check_pause_stays_paused() -> bool:
    fake = FakeApi(empty=True)
    try:
        _run_play(fake)
    except YtmApiError as error:
        return fail("pause", str(error))
    from skills.ytmusic_api import pause_song

    import skills.ytmusic_api as client

    original_log = client.log_line
    client.log_line = lambda message, config=None: ROOT / "logs" / "reaper.log"  # type: ignore[assignment]
    try:
        pause_song(
            config={
                "ytm_api_base": DEFAULT_API_BASE,
                "ytm_auth_id": DEFAULT_AUTH_ID,
                "ytm_access_token": fake.token,
                "log_file": "logs/reaper.log",
            },
            http=fake,
            ensure_app=lambda base: None,
            sleeper=lambda seconds: None,
        )
    except YtmApiError as error:
        return fail("pause", str(error))
    finally:
        client.log_line = original_log  # type: ignore[assignment]
    paths = [(call["method"], call["url"].split("26538", 1)[-1]) for call in fake.calls]
    if ("POST", "/api/v1/pause") not in paths:
        return fail("pause", "pause must call POST /api/v1/pause")
    play_after_pause = False
    seen_pause = False
    for method, path in paths:
        if method == "POST" and path == "/api/v1/pause":
            seen_pause = True
            continue
        if seen_pause and method == "POST" and path == "/api/v1/play":
            play_after_pause = True
    if play_after_pause or fake.playing:
        return fail("pause", "play was sent after pause")
    source = CLIENT_PATH.read_text(encoding="utf-8")
    if "isPaused" not in source:
        return fail("pause", "play must not resume a paused song")
    return pass_("pause stays paused")


def _play_query(fake: FakeApi, query: str) -> dict[str, Any]:
    import skills.ytmusic_api as client

    original_save = client.save_access_token
    original_log = client.log_line
    client.save_access_token = (  # type: ignore[assignment]
        lambda token, config=None: {**(config or {}), "ytm_access_token": token}
    )
    client.log_line = lambda message, config=None: ROOT / "logs" / "reaper.log"  # type: ignore[assignment]
    try:
        return play_typed_song(
            query,
            config={
                "ytm_api_base": DEFAULT_API_BASE,
                "ytm_auth_id": DEFAULT_AUTH_ID,
                "ytm_access_token": fake.token,
                "log_file": "logs/reaper.log",
            },
            http=fake,
            ensure_app=lambda base: None,
            sleeper=lambda seconds: None,
        )
    finally:
        client.save_access_token = original_save  # type: ignore[assignment]
        client.log_line = original_log  # type: ignore[assignment]


def check_log_timestamps() -> bool:
    stamp = now_stamp()
    if len(stamp) < 19 or stamp[4] != "-" or stamp[10] != " ":
        return fail("timestamps", f"unexpected stamp {stamp!r}")
    path = ROOT / "logs" / "reaper-stamp-test.log"
    if path.exists():
        path.unlink()
    log_line("stamp check", {"log_file": str(path)})
    text = path.read_text(encoding="utf-8")
    path.unlink(missing_ok=True)
    if not text.startswith(stamp[:16]):
        return fail("timestamps", f"log line has no current time: {text!r}")
    run_text = RUN_PATH.read_text(encoding="utf-8")
    if "now_stamp()" not in run_text:
        return fail("timestamps", "console lines must include the current time")
    return pass_("log lines include the current time")


def check_voice_replies() -> bool:
    run_text = RUN_PATH.read_text(encoding="utf-8")
    if "speak_text" not in run_text:
        return fail("voice replies", "spoken replies must call speak_text")
    spoken: list[str] = []
    import skills.ytmusic_api as client

    original = client.speak_text

    def fake_speak(text: str, config=None) -> None:
        del config
        spoken.append(text)

    import reaper as run_mod

    original_run = run_mod.speak_text
    run_mod.speak_text = fake_speak  # type: ignore[assignment]
    try:
        run_mod.emit("Kaunsa gaana, sir?", {"log_file": "logs/reaper.log"}, speak=True)
    finally:
        run_mod.speak_text = original_run  # type: ignore[assignment]
        client.speak_text = original  # type: ignore[assignment]
    if spoken != ["Kaunsa gaana, sir?"]:
        return fail("voice replies", f"spoke {spoken}")
    return pass_("spoken replies are sent to the laptop voice")


def check_sleep_command() -> bool:
    from core.intent import load_commands, route_text

    routed = route_text("reaper sleep", load_commands())
    if routed.intent != "sleep":
        return fail("sleep", f"reaper sleep routed to {routed.intent}")
    if not routed.reply:
        return fail("sleep", "sleep must have a spoken reply")
    run_text = RUN_PATH.read_text(encoding="utf-8")
    if "sleeping = True" not in run_text or 'routed.intent == "wake"' not in run_text:
        return fail("sleep", "listen loop must enter sleep and wait for wake")
    return pass_("reaper sleep sleeps")


def check_title_and_artist_match() -> bool:
    payload = laptop_search_payload()
    try:
        chosen = best_search_track("hope by Ed Sheeran", payload)
    except SongNotFoundError as error:
        return fail("artist match", str(error))
    if chosen.id != "hope-ed":
        return fail("artist match", f"hope by Ed Sheeran chose {chosen.id} {chosen.name}")
    if track_matches_query(
        "hope by Ed Sheeran",
        best_search_track("hope", payload),
    ):
        alex = best_search_track("hope", payload)
        if alex.id == "podcast1":
            return fail("podcast", "hope matched a podcast")
    podcast_only = search_payload(
        [
            (
                "podcast1",
                '"Hope Is the Thing with Feathers": Rhiannon Giddens on New Album, AI, Ed Sheeran, Macklemore & Trump',
                "Democracy Now!",
            )
        ]
    )
    try:
        chosen = best_search_track("hope by Ed Sheeran", podcast_only)
        return fail("podcast", f"played podcast {chosen.name}")
    except SongNotFoundError:
        pass
    fake = FakeApi(search=payload)
    try:
        result = _play_query(fake, "hope by Ed Sheeran")
    except YtmApiError as error:
        return fail("artist match", str(error))
    if result.get("video_id") != "hope-ed":
        return fail("artist match", f"played {result}")
    return pass_("hope by Ed Sheeran matches title and artist")


def check_incomplete_name() -> bool:
    payload = laptop_search_payload()
    try:
        chosen = best_search_track("Lijiye", payload)
        return fail("incomplete name", f"Lijiye played {chosen.name}")
    except SongNotFoundError:
        pass
    fake = FakeApi(search=payload)
    try:
        _play_query(fake, "Lijiye")
        return fail("incomplete name", "Lijiye started playback")
    except SongNotFoundError:
        return pass_("incomplete names do not play a longer different title")
    except YtmApiError as error:
        return fail("incomplete name", str(error))


def _volume_config(fake: FakeApi) -> dict[str, Any]:
    return {
        "ytm_api_base": DEFAULT_API_BASE,
        "ytm_auth_id": DEFAULT_AUTH_ID,
        "ytm_access_token": fake.token,
        "log_file": "logs/reaper.log",
    }


def _volume_paths(fake: FakeApi) -> list[tuple[str, str, Any]]:
    return [(call["method"], call["url"].split("26538", 1)[-1], call["body"]) for call in fake.calls]


def check_speak_ducks_volume() -> bool:
    fake = FakeApi()
    spoken: list[str] = []
    volumes_while_speaking: list[float] = []

    class FakeVoice:
        def __init__(self, config=None) -> None:
            del config

        def speak(self, text: str, voice: str | None = None, style: str | None = None) -> str:
            del voice, style
            spoken.append(text)
            if text == "Kaunsa gaana, sir?":
                volumes_while_speaking.append(fake.volume)
            return "fake"

    import core.voice as voice_mod
    import skills.ytmusic_api as client

    original_voice = voice_mod.VoiceReply
    original_log = client.log_line
    voice_mod.VoiceReply = FakeVoice  # type: ignore[misc, assignment]
    client.log_line = lambda message, config=None: ROOT / "logs" / "reaper.log"  # type: ignore[assignment]
    config = _volume_config(fake)
    session = None
    reset_volume_memory()
    try:
        session = begin_listen_duck(config, http=fake, api_ready=lambda base: True)
        speak_text("Kaunsa gaana, sir?", config, http=fake, api_ready=lambda base: True)
        end_listen_duck(session, config, http=fake)
        session = None
        already_low = FakeApi()
        already_low.volume = 12.0
        low_session = begin_listen_duck(
            _volume_config(already_low),
            http=already_low,
            api_ready=lambda base: True,
        )
        saved_when_low = saved_volume_level()
        end_listen_duck(low_session, _volume_config(already_low), http=already_low)
        recapture = FakeApi()
        recapture.volume = 45.0
        recapture_config = _volume_config(recapture)
        recapture_session = begin_listen_duck(
            recapture_config,
            http=recapture,
            api_ready=lambda base: True,
        )
        saved_at_wake = saved_volume_level()
        ducked_live = recapture.volume
        end_listen_duck(recapture_session, recapture_config, http=recapture)
        recapture.volume = 33.0
        recapture_again = begin_listen_duck(
            recapture_config,
            http=recapture,
            api_ready=lambda base: True,
        )
        saved_second_wake = saved_volume_level()
        end_listen_duck(recapture_again, recapture_config, http=recapture)
        commanded = FakeApi()
        commanded.volume = 50.0
        commanded_config = _volume_config(commanded)
        commanded_session = begin_listen_duck(
            commanded_config,
            http=commanded,
            api_ready=lambda base: True,
        )
        volume_up(
            config=commanded_config,
            http=commanded,
            ensure_app=lambda base: None,
            sleeper=lambda seconds: None,
        )
        ducked_after_command = commanded.volume
        saved_after_command = saved_volume_level()
        end_listen_duck(commanded_session, commanded_config, http=commanded)
        muted_duck = FakeApi()
        muted_duck.volume = 60.0
        muted_config = _volume_config(muted_duck)
        mute_song(
            config=muted_config,
            http=muted_duck,
            ensure_app=lambda base: None,
            sleeper=lambda seconds: None,
        )
        muted_session = begin_listen_duck(
            muted_config,
            http=muted_duck,
            api_ready=lambda base: True,
        )
        saved_during_duck = saved_volume_level()
        mute_song(
            config=muted_config,
            http=muted_duck,
            ensure_app=lambda base: None,
            sleeper=lambda seconds: None,
        )
        end_listen_duck(muted_session, muted_config, http=muted_duck)
        failed = FakeApi()
        failed_session = begin_listen_duck(
            _volume_config(failed),
            http=failed,
            api_ready=lambda base: True,
        )
        try:
            raise YtmApiError("command failed")
        except YtmApiError:
            end_listen_duck(failed_session, _volume_config(failed), http=failed)
    finally:
        end_listen_duck(session, config, http=fake)
        voice_mod.VoiceReply = original_voice
        client.log_line = original_log  # type: ignore[assignment]
        reset_volume_memory()

    paths = _volume_paths(fake)
    ok = True
    if spoken[:1] != ["Kaunsa gaana, sir?"]:
        ok = fail("duck", f"spoke {spoken}") and ok
    if ("GET", "/api/v1/volume", None) not in paths:
        ok = fail("duck", f"missing GET /api/v1/volume in {paths}") and ok
    lowered = [body for method, path, body in paths if method == "POST" and path == "/api/v1/volume"]
    if len(lowered) != 2 or lowered[0] != {"volume": 20.0} or lowered[1] != {"volume": 80.0}:
        ok = fail("duck", f"unexpected volume posts: {lowered}") and ok
    if volumes_while_speaking != [20.0]:
        ok = fail("duck", f"volume while speaking was {volumes_while_speaking}") and ok
    if fake.volume != 80.0:
        ok = fail("duck", f"volume was not restored: {fake.volume}") and ok
    if already_low.volume != 12.0 or (low_session or {}).get("original") != 12.0:
        ok = fail("duck", f"already-low volume changed: {already_low.volume} {low_session}") and ok
    if saved_when_low != 12.0:
        ok = fail("duck", f"already-low wake saved {saved_when_low}") and ok
    if saved_at_wake != 45.0 or ducked_live != 20.0:
        ok = fail("duck", f"wake saved {saved_at_wake} while live volume was {ducked_live}") and ok
    if saved_second_wake != 33.0:
        ok = fail("duck", f"second wake kept an old level: {saved_second_wake}") and ok
    if ducked_after_command != 20.0 or saved_after_command != 70.0:
        ok = fail("duck", f"volume command overwrote duck or saved level: {ducked_after_command} {saved_after_command}") and ok
    if commanded.volume != 70.0:
        ok = fail("duck", f"volume command did not restore the new level: {commanded.volume}") and ok
    if saved_during_duck != 60.0:
        ok = fail("duck", f"ducking overwrote the saved mute level: {saved_during_duck}") and ok
    if not muted_duck.muted or muted_duck.volume != 60.0:
        ok = fail("duck", f"mute was not kept after restore: muted={muted_duck.muted} volume={muted_duck.volume}") and ok
    if failed.volume != 80.0:
        ok = fail("duck", f"volume was not restored after a failed command: {failed.volume}") and ok
    if any(call.get("token") == "" for call in fake.calls):
        ok = fail("duck", "volume calls must send the bearer token") and ok
    log_text = (ROOT / "logs" / "reaper.log").read_text(encoding="utf-8") if (ROOT / "logs" / "reaper.log").exists() else ""
    if fake.token in log_text:
        ok = fail("duck", "token was logged") and ok
    run_text = RUN_PATH.read_text(encoding="utf-8")
    if "begin_listen_duck" not in run_text or "end_listen_duck" not in run_text:
        ok = fail("duck", "reaper.py must lower song volume when Reaper is heard") and ok
    if "continue" not in run_text:
        ok = fail("duck", "reaper.py must restore volume after the reply") and ok
    if "Heard Reaper." not in run_text:
        ok = fail("duck", "reaper.py must duck after the wake word") and ok

    class SplitScaleApi(FakeApi):
        def read_from_write(self, written: float) -> float:
            return written / 2.0

    split = SplitScaleApi()
    split.written_volume = 80.0
    split.volume = 40.0
    split_config = _volume_config(split)
    reset_volume_memory()
    split_session = begin_listen_duck(
        split_config,
        http=split,
        api_ready=lambda base: True,
    )
    ducked_split = split.volume
    end_listen_duck(split_session, split_config, http=split)
    if ducked_split >= 40.0:
        ok = fail("duck", f"split-scale duck did not lower volume: {ducked_split}") and ok
    if abs(split.volume - 40.0) > 0.05:
        ok = fail("duck", f"split-scale restore left GET volume at {split.volume}") and ok
    if split.written_volume == 20.0:
        ok = fail("duck", "restore wrote the lowered volume") and ok
    reset_volume_memory()
    return pass_("wake lowers song volume, then restores it") if ok else False


def check_volume_commands() -> bool:
    from core.intent import load_commands, route_text

    commands = load_commands()
    ok = True
    phrases = (
        ("volume_up", "Reaper volume up"),
        ("volume_up", "Reaper increase volume"),
        ("volume_up", "Reaper awaaz badhao"),
        ("volume_up", "Reaper sound badhao"),
        ("volume_up", "Reaper आवाज़ बढ़ाओ"),
        ("volume_up", "Reaper awaz badao"),
        ("volume_up", "Reaper aavaj bhadao"),
        ("volume_down", "Reaper volume down"),
        ("volume_down", "Reaper decrease volume"),
        ("volume_down", "Reaper awaaz kam karo"),
        ("volume_down", "Reaper आवाज़ कम करो"),
        ("mute", "Reaper mute"),
        ("mute", "Reaper awaaz band karo"),
        ("mute", "Reaper awaaz band"),
        ("mute", "Reaper आवाज़ बंद करो"),
        ("unmute", "Reaper unmute"),
        ("unmute", "Reaper awaaz chalu karo"),
        ("unmute", "Reaper आवाज़ चालू करो"),
        ("volume_full", "Reaper awaaz puri"),
        ("volume_full", "Reaper awaaz poori"),
        ("volume_full", "Reaper full volume"),
        ("volume_full", "Reaper पूरी आवाज़"),
        ("volume_set", "Reaper awaaz 50%"),
        ("volume_set", "Reaper awaaz 50 percent"),
        ("volume_set", "Reaper volume 50"),
        ("volume_set", "Reaper awaaz pachas karo"),
        ("volume_set", "Reaper आवाज़ पचास करो"),
        ("volume_set", "Reaper 50% karo"),
        ("volume_up", "Reaper 50% badhao"),
        ("volume_up", "Reaper badhao 50%"),
        ("volume_down", "Reaper 50% kam karo"),
        ("stop", "Reaper band ho jao"),
    )
    for intent, text in phrases:
        routed = route_text(text, commands)
        if routed.intent != intent:
            ok = fail("volume route", f"{text!r} routed to {routed.intent}") and ok
        if intent == "mute" and routed.intent == "play":
            ok = fail("volume route", f"{text!r} was treated as a song name") and ok
        if intent == "volume_set" and routed.volume_level != 50.0:
            ok = fail("volume route", f"{text!r} set {routed.volume_level}") and ok
        if text in {"Reaper 50% badhao", "Reaper badhao 50%", "Reaper 50% kam karo"} and routed.volume_level != 50.0:
            ok = fail("volume route", f"{text!r} used amount {routed.volume_level}") and ok

    fake = FakeApi()
    fake.volume = 50.0
    config = _volume_config(fake)
    kwargs = {
        "config": config,
        "http": fake,
        "ensure_app": lambda base: None,
        "sleeper": lambda seconds: None,
    }
    reset_volume_memory()
    try:
        volume_up(**kwargs)
        if fake.volume != 70.0:
            ok = fail("volume up", f"volume became {fake.volume}") and ok
        volume_down(**kwargs)
        if fake.volume != 60.0:
            ok = fail("volume down", f"volume became {fake.volume}") and ok
        mute_song(**kwargs)
        if not fake.muted or saved_volume_level() != 60.0:
            ok = fail("mute", f"mute did not save 60: muted={fake.muted} saved={saved_volume_level()}") and ok
        unmute_song(**kwargs)
        if fake.muted or fake.volume != 60.0:
            ok = fail("unmute", f"unmute was not at the saved level: muted={fake.muted} volume={fake.volume}") and ok
        volume_full(**kwargs)
        if fake.volume != 100.0 or fake.muted:
            ok = fail("full volume", f"full volume became {fake.volume} muted={fake.muted}") and ok
        fake.volume = 90.0
        volume_up(**kwargs)
        if fake.volume != 100.0:
            ok = fail("volume clamp", f"volume became {fake.volume}") and ok
        fake.volume = 5.0
        volume_down(**kwargs)
        if fake.volume != 0.0:
            ok = fail("volume clamp", f"volume became {fake.volume}") and ok
        fake.volume = 50.0
        fake.muted = False
        mute_song(**kwargs)
        volume_up(**kwargs)
        if fake.muted or fake.volume != 70.0:
            ok = fail("muted up", f"muted 50 then up became {fake.volume} muted={fake.muted}") and ok
        fake.volume = 50.0
        fake.muted = False
        mute_song(**kwargs)
        volume_down(**kwargs)
        if fake.muted or fake.volume != 40.0:
            ok = fail("muted down", f"muted 50 then down became {fake.volume} muted={fake.muted}") and ok
        fake.volume = 50.0
        fake.muted = False
        mute_song(**kwargs)
        volume_full(**kwargs)
        if fake.muted or fake.volume != 100.0:
            ok = fail("muted full", f"muted full became {fake.volume} muted={fake.muted}") and ok
        mute_song(**kwargs)
        mute_song(**kwargs)
        if not fake.muted:
            ok = fail("mute", "a second mute unmuted the song") and ok
        unmute_song(**kwargs)
        unmute_song(**kwargs)
        if fake.muted:
            ok = fail("unmute", "a second unmute muted the song") and ok
        fake.volume = 40.0
        fake.muted = False
        reset_volume_memory()
        volume_set(50.0, **kwargs)
        if fake.volume != 50.0 or fake.muted or saved_volume_level() != 50.0:
            ok = fail("volume set", f"set 50 became {fake.volume} muted={fake.muted} saved={saved_volume_level()}") and ok
        fake.volume = 30.0
        reset_volume_memory()
        volume_up(50.0, **kwargs)
        if fake.volume != 80.0:
            ok = fail("percent up", f"30 plus 50 became {fake.volume}") and ok
        fake.volume = 80.0
        reset_volume_memory()
        volume_down(50.0, **kwargs)
        if fake.volume != 30.0:
            ok = fail("percent down", f"80 minus 50 became {fake.volume}") and ok
        fake.volume = 40.0
        fake.muted = False
        reset_volume_memory()
        mute_song(**kwargs)
        volume_set(50.0, **kwargs)
        if fake.muted or fake.volume != 50.0 or saved_volume_level() != 50.0:
            ok = fail("muted set", f"muted set became {fake.volume} muted={fake.muted} saved={saved_volume_level()}") and ok
        ducked = FakeApi()
        ducked.volume = 40.0
        ducked_config = _volume_config(ducked)
        ducked_kwargs = {
            "config": ducked_config,
            "http": ducked,
            "ensure_app": lambda base: None,
            "sleeper": lambda seconds: None,
        }
        reset_volume_memory()
        duck_session = begin_listen_duck(
            ducked_config,
            http=ducked,
            api_ready=lambda base: True,
        )
        if saved_volume_level() != 40.0 or ducked.volume != 20.0:
            ok = fail("user volume", f"wake saved {saved_volume_level()} live={ducked.volume}") and ok
        volume_up(**ducked_kwargs)
        if saved_volume_level() != 60.0 or ducked.volume != 20.0:
            ok = fail("user volume", f"badhao used ducked level: saved={saved_volume_level()} live={ducked.volume}") and ok
        volume_down(**ducked_kwargs)
        if saved_volume_level() != 50.0:
            ok = fail("user volume", f"kam used the wrong base: {saved_volume_level()}") and ok
        volume_set(50.0, **ducked_kwargs)
        volume_full(**ducked_kwargs)
        if saved_volume_level() != 100.0:
            ok = fail("user volume", f"full did not become user_volume: {saved_volume_level()}") and ok
        end_listen_duck(duck_session, ducked_config, http=ducked)
        if ducked.volume != 100.0:
            ok = fail("user volume", f"restore used an old level: {ducked.volume}") and ok
    except YtmApiError as error:
        reset_volume_memory()
        return fail("volume commands", str(error))
    reset_volume_memory()

    paths = _volume_paths(fake)
    volume_posts = [body for method, path, body in paths if method == "POST" and path == "/api/v1/volume"]
    mute_posts = [path for method, path, _body in paths if method == "POST" and path == "/api/v1/toggle-mute"]
    if {"volume": 70.0} not in volume_posts or {"volume": 60.0} not in volume_posts or {"volume": 100.0} not in volume_posts:
        ok = fail("volume commands", f"unexpected volume posts: {volume_posts}") and ok
    if len(mute_posts) < 2:
        ok = fail("mute", f"toggle-mute calls: {mute_posts}") and ok
    if any(path not in {"/api/v1/volume", "/api/v1/toggle-mute", "/api/v1/song"} and not path.startswith("/auth/") for _method, path, _body in paths):
        unexpected = [path for _method, path, _body in paths if path not in {"/api/v1/volume", "/api/v1/toggle-mute"}]
        # _session may GET /api/v1/song only for token checks; volume helpers must stay on volume and mute.
        extra = [path for path in unexpected if path != "/api/v1/song"]
        if extra:
            ok = fail("volume endpoints", f"volume helpers used {extra}") and ok
    client_text = CLIENT_PATH.read_text(encoding="utf-8")
    run_text = RUN_PATH.read_text(encoding="utf-8")
    if "/api/v1/toggle-mute" not in client_text or "/api/v1/volume" not in client_text:
        ok = fail("volume endpoints", "volume helpers must use the volume and mute API paths") and ok
    if "volume_up" not in run_text or "mute_song" not in run_text or "volume_full" not in run_text or "volume_set" not in run_text:
        ok = fail("volume commands", "reaper.py must run YouTube Music volume commands") and ok
    banned = ("pycaw", "AudioUtilities", "waveOutSetVolume", "IAudioEndpointVolume")
    if any(item in client_text or item in run_text for item in banned):
        ok = fail("volume commands", "volume control must stay on the YouTube Music player") and ok
    log_text = (ROOT / "logs" / "reaper.log").read_text(encoding="utf-8") if (ROOT / "logs" / "reaper.log").exists() else ""
    if "volume before=" not in log_text or "after=" not in log_text:
        ok = fail("volume log", "each volume command must log the level before and after") and ok
    if fake.token in log_text:
        ok = fail("volume commands", "token was logged") and ok
    return pass_("YouTube Music volume and mute commands use the desktop API") if ok else False


def check_ctrl_c_clean() -> bool:
    run_text = RUN_PATH.read_text(encoding="utf-8")
    play_text = SCRIPT_PATH.read_text(encoding="utf-8")
    if "Play stopped." not in run_text or "speak_api_failure(\"Play was cancelled.\"" in run_text:
        return fail("ctrl-c", "reaper.py must stop cleanly on Ctrl+C")
    if "Play stopped." not in play_text:
        return fail("ctrl-c", "play_song.py must stop cleanly on Ctrl+C")
    return pass_("Ctrl+C stops cleanly")


def check_local_secret_files() -> bool:
    gitignore = GITIGNORE_PATH.read_text(encoding="utf-8")
    example = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
    ok = True
    if "config.json" not in gitignore:
        ok = fail("gitignore", "config.json must stay untracked") and ok
    if example.get("ytm_api_base") != DEFAULT_API_BASE:
        ok = fail("example base", "config.example.json must use http://127.0.0.1:26538") and ok
    if example.get("ytm_auth_id") != DEFAULT_AUTH_ID:
        ok = fail("example auth id", "config.example.json must use auth id reaper") and ok
    if example.get("ytm_access_token"):
        ok = fail("example token", "config.example.json must not contain an access token") and ok
    if example.get("duck_volume_while_speaking") is not False:
        ok = fail("duck option", "duck_volume_while_speaking must default to false") and ok
    settings = api_settings(
        {
            "ytm_api_base": DEFAULT_API_BASE,
            "ytm_auth_id": DEFAULT_AUTH_ID,
            "ytm_access_token": "",
        }
    )
    if settings["base"] != DEFAULT_API_BASE or settings["auth_id"] != DEFAULT_AUTH_ID:
        ok = fail("settings", f"unexpected API settings: {settings}") and ok
    return pass_("token stays in local config.json") if ok else False


def run_checks() -> int:
    checks = [
        check_api_definition,
        check_request_plan,
        check_play_sequence,
        check_new_token_saved,
        check_empty_queue_play,
        check_hidden_start,
        check_start_missing_exe,
        check_no_automation,
        check_run_file,
        check_api_failure_speaks,
        check_timeout_log,
        check_no_launch_when_running,
        check_token_reuse_and_401,
        check_refused_search_does_not_launch,
        check_pause_stays_paused,
        check_log_timestamps,
        check_voice_replies,
        check_sleep_command,
        check_title_and_artist_match,
        check_incomplete_name,
        check_speak_ducks_volume,
        check_volume_commands,
        check_ctrl_c_clean,
        check_local_secret_files,
    ]
    failed = 0
    for check in checks:
        if not check():
            failed += 1
    if failed:
        print(f"FAIL: {failed} of {len(checks)} checks failed.")
        return 1
    print(f"PASS: every typed-song check passed ({len(checks)}).")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Check typed-song YouTube Music API requests.")
    parser.add_argument("--check", action="store_true", help="Run the automated checks.")
    parser.add_argument("--verbose", action="store_true", help="Print every automated check.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    from core.check_output import quiet_checks

    with quiet_checks(args.verbose or not args.check):
        return run_checks()


if __name__ == "__main__":
    sys.exit(main())
