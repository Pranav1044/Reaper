"""Playback skill: YouTube by default, Spotify Web API only when config turns it on."""

from __future__ import annotations

from typing import Any

from core.config import load_config
from core.media_keys import send_action
from core.song_match import Track
from skills.youtube import YouTubeError, play_query as play_youtube

SpotifyError = YouTubeError


def use_web_api(config: dict[str, Any] | None = None) -> bool:
    settings = config or load_config()
    value = settings.get("spotify_use_web_api", False)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


class SpotifyClient:
    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = config or load_config()
        self.api = None
        if use_web_api(self.config):
            from skills.spotify_api import SpotifyApiClient

            self.api = SpotifyApiClient(self.config)

    def connect(self) -> None:
        if self.api is not None:
            self.api.connect()

    def search_tracks(self, query: str) -> list[Track]:
        if self.api is None:
            raise SpotifyError("Spotify Web API search is off.")
        return self.api.search_tracks(query)

    def liked_track_ids(self) -> set[str]:
        if self.api is None:
            return set()
        return self.api.liked_track_ids()

    def recent_track_ids(self) -> set[str]:
        if self.api is None:
            return set()
        return self.api.recent_track_ids()

    def play_query(self, query: str, open_browser: bool = True) -> dict[str, Any]:
        if self.api is not None:
            tracks = self.api.search_tracks(query)
            if not tracks:
                return {
                    "query": query,
                    "confirmed": False,
                    "title": "",
                    "reply": "Sorry sir, yeh gaana nahi mila",
                }
            how = self.api.play_track(tracks[0])
            title = self.api.currently_playing_name()
            return {
                "query": query,
                "how": how,
                "title": title,
                "confirmed": bool(title),
                "reply": "" if title else "Sorry sir, yeh gaana nahi mila",
            }
        result = play_youtube(query, open_browser=open_browser)
        result["confirmed"] = True
        result["how"] = "youtube"
        return result

    def play_track(self, track: Track) -> dict[str, Any]:
        query = track.name
        if track.artists:
            query = f"{track.name} by {track.artist_label}"
        return self.play_query(query)

    def currently_playing_name(self) -> str:
        if self.api is not None:
            return self.api.currently_playing_name()
        return ""

    def control(self, action: str) -> None:
        send_action(action)
