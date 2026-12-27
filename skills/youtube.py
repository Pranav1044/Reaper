"""Play a song through the YouTube Music desktop API."""

from __future__ import annotations

from typing import Any

from skills.ytmusic_api import YtmApiError, play_typed_song


class YouTubeError(RuntimeError):
    """A YouTube Music API problem that Reaper can say out loud."""


def play_query(query: str, open_browser: bool = False) -> dict[str, Any]:
    del open_browser
    try:
        result = play_typed_song(query)
    except YtmApiError as error:
        raise YouTubeError(str(error)) from error
    return {
        "query": query,
        "video_id": result.get("video_id"),
        "title": result.get("title"),
        "channel": result.get("artist"),
        "url": result.get("video_id"),
        "score": 1.0,
        "opened": bool(result.get("ok")),
    }
