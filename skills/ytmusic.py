"""Parse YouTube Music search results and play through the desktop API."""

from __future__ import annotations

import re
from typing import Any

from core.song_match import Track

SPOTIFY_FIELD = re.compile(r"\b(?:track|artist):", re.IGNORECASE)


class YouTubeMusicError(RuntimeError):
    """A YouTube Music problem that Reaper can say out loud."""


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
        uri=video_id,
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
    """YouTube Music search and play through the desktop API."""

    def __init__(self) -> None:
        self.service = "ytmusic"

    def connect(self) -> None:
        return

    def search_tracks(self, query: str) -> list[Track]:
        cleaned = plain_search_query(query)
        if not cleaned:
            return []
        from skills.ytmusic_api import YtmApiError, search_api_tracks

        try:
            return search_api_tracks(cleaned)
        except YtmApiError as error:
            raise YouTubeMusicError(str(error)) from error

    def liked_track_ids(self) -> set[str]:
        return set()

    def recent_track_ids(self) -> set[str]:
        return set()

    def confirm_track(self, track: Track) -> dict[str, str]:
        if not track.id:
            raise YouTubeMusicError("No videoId was given for API playback.")
        return {
            "title": track.name,
            "artist": track.artist_label,
        }

    def open_track(self, track: Track) -> None:
        from skills.ytmusic_api import YtmApiError, play_video_id

        try:
            play_video_id(track.id, title=track.name, artist=track.artist_label)
        except YtmApiError as error:
            raise YouTubeMusicError(str(error)) from error
