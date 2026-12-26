"""Search YouTube Music and open a music.youtube.com watch link."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from typing import Any

from core.song_match import Track

SEARCH_URL = "https://music.youtube.com/youtubei/v1/search?prettyPrint=false"
WATCH_URL = "https://music.youtube.com/watch?v={video_id}"
OEMBED_URL = "https://www.youtube.com/oembed?format=json&url={url}"
SONGS_FILTER = "EgWKAQIIAWoKEAkQBRAKEAMQBA%3D%3D"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
SPOTIFY_FIELD = re.compile(r"\b(?:track|artist):", re.IGNORECASE)


class YouTubeMusicError(RuntimeError):
    """A YouTube Music problem that Reaper can say out loud."""


def watch_url(video_id: str) -> str:
    return WATCH_URL.format(video_id=video_id)


def _text_from_runs(node: Any) -> str:
    if not isinstance(node, dict):
        return ""
    if node.get("simpleText"):
        return str(node["simpleText"])
    parts = []
    for run in node.get("runs") or []:
        if isinstance(run, dict) and run.get("text"):
            parts.append(str(run["text"]))
    return "".join(parts).strip()


def _video_id(item: dict[str, Any]) -> str:
    data = item.get("playlistItemData") or {}
    if isinstance(data, dict) and data.get("videoId"):
        return str(data["videoId"]).strip()
    nav = item.get("navigationEndpoint") or {}
    if isinstance(nav, dict):
        watch = nav.get("watchEndpoint") or {}
        if isinstance(watch, dict) and watch.get("videoId"):
            return str(watch["videoId"]).strip()
    overlay = (
        ((item.get("overlay") or {}).get("musicItemThumbnailOverlayRenderer") or {}).get("content")
        or {}
    )
    button = overlay.get("musicPlayButtonRenderer") or {}
    watch = ((button.get("playNavigationEndpoint") or {}).get("watchEndpoint") or {})
    if isinstance(watch, dict) and watch.get("videoId"):
        return str(watch["videoId"]).strip()
    title = item.get("title") or {}
    for run in title.get("runs") or []:
        if not isinstance(run, dict):
            continue
        endpoint = run.get("navigationEndpoint") or {}
        watch = endpoint.get("watchEndpoint") or {}
        if isinstance(watch, dict) and watch.get("videoId"):
            return str(watch["videoId"]).strip()
    return ""


def _artists_from_subtitle(subtitle: str) -> list[str]:
    head = subtitle.split("•", 1)[0].strip()
    if not head:
        return []
    parts = re.split(r"\s*(?:,|&| and )\s*", head)
    artists = [part.strip() for part in parts if part.strip() and part.strip() != "•"]
    return artists or [head]


def _track_from_item(item: dict[str, Any]) -> Track | None:
    video_id = _video_id(item)
    columns = item.get("flexColumns") or []
    title = ""
    subtitle = ""
    if columns:
        title = _text_from_runs(
            ((columns[0] or {}).get("musicResponsiveListItemFlexColumnRenderer") or {}).get("text")
        )
    if len(columns) > 1:
        subtitle = _text_from_runs(
            ((columns[1] or {}).get("musicResponsiveListItemFlexColumnRenderer") or {}).get("text")
        )
    if not title:
        title = _text_from_runs(item.get("title"))
    if not subtitle:
        subtitle = _text_from_runs(item.get("subtitle"))
    if not video_id or not title:
        return None
    return Track(
        id=video_id,
        uri=watch_url(video_id),
        name=title,
        artists=_artists_from_subtitle(subtitle),
    )


def _walk_tracks(node: Any, found: list[Track]) -> None:
    if isinstance(node, dict):
        for key in ("musicResponsiveListItemRenderer", "musicCardShelfRenderer"):
            item = node.get(key)
            if isinstance(item, dict):
                track = _track_from_item(item)
                if track is not None:
                    found.append(track)
        for value in node.values():
            _walk_tracks(value, found)
        return
    if isinstance(node, list):
        for item in node:
            _walk_tracks(item, found)


def plain_search_query(query: str) -> str:
    cleaned = SPOTIFY_FIELD.sub(" ", query)
    return " ".join(cleaned.split())


class YouTubeMusicClient:
    """YouTube Music search. Liked songs stay unused for now."""

    def __init__(self) -> None:
        self.service = "ytmusic"

    def connect(self) -> None:
        return

    def search_tracks(self, query: str) -> list[Track]:
        cleaned = plain_search_query(query)
        if not cleaned:
            return []
        payload = {
            "context": {
                "client": {
                    "clientName": "WEB_REMIX",
                    "clientVersion": "1.20241218.01.00",
                    "hl": "en",
                    "gl": "IN",
                }
            },
            "query": cleaned,
            "params": SONGS_FILTER,
        }
        request = urllib.request.Request(
            SEARCH_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "User-Agent": USER_AGENT,
                "Content-Type": "application/json",
                "Origin": "https://music.youtube.com",
                "Referer": "https://music.youtube.com/",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            raise YouTubeMusicError(f"YouTube Music search failed: {error}") from error

        found: list[Track] = []
        _walk_tracks(data, found)
        unique: list[Track] = []
        seen: set[str] = set()
        for track in found:
            if track.id in seen:
                continue
            seen.add(track.id)
            unique.append(track)
        return unique

    def liked_track_ids(self) -> set[str]:
        return set()

    def recent_track_ids(self) -> set[str]:
        return set()

    def confirm_track(self, track: Track) -> dict[str, str]:
        url = OEMBED_URL.format(url=urllib.parse.quote(track.uri, safe=""))
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            raise YouTubeMusicError(
                f"YouTube Music watch URL could not be confirmed: {error}"
            ) from error
        return {
            "title": str(data.get("title") or track.name),
            "artist": str(data.get("author_name") or track.artist_label),
        }

    def open_track(self, track: Track) -> None:
        opened = webbrowser.open(track.uri, new=2)
        if not opened:
            raise YouTubeMusicError("The default browser did not open the YouTube Music watch URL.")
