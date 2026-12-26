"""Spotify skill: desktop app by default, Web API only when config turns it on."""

from __future__ import annotations

from typing import Any

from core.config import load_config
from core.media_keys import send_action
from core.song_match import Track
from skills.spotify_desktop import SEARCH_OPENED_REPLY, SpotifyDesktop, SpotifyDesktopError

SpotifyError = SpotifyDesktopError


def use_web_api(config: dict[str, Any] | None = None) -> bool:
    settings = config or load_config()
    value = settings.get("spotify_use_web_api", False)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


class SpotifyClient:
    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = config or load_config()
        self.desktop = SpotifyDesktop(self.config)
        self.api = None
        if use_web_api(self.config):
            from skills.spotify_api import SpotifyApiClient

            self.api = SpotifyApiClient(self.config)

    def connect(self) -> None:
        if self.api is not None:
            self.api.connect()
            return
        if not self.desktop.launch():
            raise SpotifyError("Spotify desktop app could not be opened.")

    def search_tracks(self, query: str) -> list[Track]:
        if self.api is None:
            raise SpotifyError("Spotify Web API search is off. Desktop search does not return a catalog.")
        return self.api.search_tracks(query)

    def liked_track_ids(self) -> set[str]:
        if self.api is None:
            return set()
        return self.api.liked_track_ids()

    def recent_track_ids(self) -> set[str]:
        if self.api is None:
            return set()
        return self.api.recent_track_ids()

    def play_query(self, query: str) -> dict[str, Any]:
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
            title = self.desktop.currently_playing_name() or self.api.currently_playing_name()
            confirmed = bool(title)
            return {
                "query": query,
                "how": how,
                "title": title,
                "confirmed": confirmed,
                "reply": "" if confirmed else SEARCH_OPENED_REPLY,
            }
        return self.desktop.play_query(query)

    def play_track(self, track: Track) -> dict[str, Any]:
        if self.api is not None:
            how = self.api.play_track(track)
            title = self.desktop.currently_playing_name() or self.api.currently_playing_name()
            confirmed = bool(title)
            return {
                "query": track.name,
                "how": how,
                "title": title,
                "confirmed": confirmed,
                "reply": "" if confirmed else SEARCH_OPENED_REPLY,
            }
        return self.desktop.play_track(track)

    def currently_playing_name(self) -> str:
        title = self.desktop.currently_playing_name()
        if title:
            return title
        if self.api is not None:
            return self.api.currently_playing_name()
        return ""

    def control(self, action: str) -> None:
        send_action(action)
