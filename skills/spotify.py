"""Playback skill: YouTube Music by default, Spotify only when music_service says so."""

from __future__ import annotations

from typing import Any

from core.answer_listen import resolve_choice
from core.config import load_config
from core.intent import load_commands
from core.playback import apply_control
from core.song_match import SongDecision, Track, choose_song
from skills.ytmusic import YouTubeMusicClient, YouTubeMusicError

SpotifyError = YouTubeMusicError


def music_service(config: dict[str, Any] | None = None) -> str:
    settings = config or load_config()
    value = str(settings.get("music_service") or "ytmusic").strip().lower()
    if value in {"spotify"}:
        return "spotify"
    return "ytmusic"


def use_web_api(config: dict[str, Any] | None = None) -> bool:
    return music_service(config) == "spotify"


class SpotifyClient:
    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = config or load_config()
        self.service = music_service(self.config)
        self.api = None
        self.ytmusic = None
        if self.service == "spotify":
            from skills.spotify_api import SpotifyApiClient

            self.api = SpotifyApiClient(self.config)
        else:
            self.ytmusic = YouTubeMusicClient()

    def connect(self) -> None:
        if self.api is not None:
            self.api.connect()

    def search_tracks(self, query: str) -> list[Track]:
        return self._source().search_tracks(query)

    def liked_track_ids(self) -> set[str]:
        return set()

    def recent_track_ids(self) -> set[str]:
        return set()

    def _source(self):
        if self.api is not None:
            return self.api
        if self.ytmusic is None:
            raise SpotifyError("YouTube Music is not ready.")
        return self.ytmusic

    def choose(self, queries: list[str]) -> SongDecision:
        return choose_song(queries, self, load_commands())

    def play_query(
        self,
        query: str,
        open_browser: bool = True,
        queries: list[str] | None = None,
    ) -> dict[str, Any]:
        search_queries = [item for item in (queries or [query]) if str(item).strip()]
        if not search_queries and query.strip():
            search_queries = [query]
        decision = self.choose(search_queries)
        if decision.action != "play" or decision.track is None:
            return {
                "query": query,
                "action": decision.action,
                "confirmed": False,
                "opened": False,
                "title": decision.track.name if decision.track is not None else "",
                "artist": decision.track.artist_label if decision.track is not None else "",
                "url": "",
                "reply": decision.reply,
                "reason": decision.reason,
                "options": [
                    {
                        "id": track.id,
                        "uri": track.uri,
                        "name": track.name,
                        "artists": list(track.artists),
                    }
                    for track in decision.options
                ],
                "decision": decision,
            }
        return self.play_track(decision.track, open_browser=open_browser, query=query)

    def play_query_with_choice(
        self,
        query: str,
        *,
        open_browser: bool = True,
        queries: list[str] | None = None,
        speak=None,
        listen=None,
    ) -> dict[str, Any]:
        search_queries = [item for item in (queries or [query]) if str(item).strip()]
        if not search_queries and query.strip():
            search_queries = [query]
        decision = self.choose(search_queries)
        if decision.action == "play" and decision.track is not None:
            return self.play_track(decision.track, open_browser=open_browser, query=query)
        if decision.action != "ask_choice":
            return {
                "query": query,
                "action": decision.action,
                "confirmed": False,
                "opened": False,
                "title": decision.track.name if decision.track is not None else "",
                "artist": decision.track.artist_label if decision.track is not None else "",
                "url": "",
                "reply": decision.reply,
                "reason": decision.reason,
            }
        resolved = resolve_choice(decision, listen=listen, speak=speak)
        if resolved.get("action") == "play" and resolved.get("track") is not None:
            played = self.play_track(resolved["track"], open_browser=open_browser, query=query)
            played["choice_transcripts"] = resolved.get("transcripts") or []
            return played
        return {
            "query": query,
            "action": resolved.get("action"),
            "confirmed": False,
            "opened": False,
            "title": "",
            "artist": "",
            "url": "",
            "reply": resolved.get("reply") or "",
            "reason": "choice was cancelled, unclear, or timed out",
            "choice_transcripts": resolved.get("transcripts") or [],
        }

    def play_track(
        self,
        track: Track,
        open_browser: bool = True,
        query: str = "",
    ) -> dict[str, Any]:
        if self.api is not None:
            how = self.api.play_track(track)
            title = self.api.currently_playing_name()
            return {
                "query": query or track.name,
                "action": "play",
                "how": how,
                "title": title or track.name,
                "artist": track.artist_label,
                "url": track.uri,
                "confirmed": bool(title),
                "opened": False,
                "reply": "" if title else "Sorry sir, yeh gaana nahi mila",
            }
        if self.ytmusic is None:
            raise SpotifyError("YouTube Music is not ready.")
        confirmed = self.ytmusic.confirm_track(track)
        if open_browser:
            self.ytmusic.open_track(track)
            from skills.ad_watch import start_watching

            start_watching(self.config)
        return {
            "query": query or track.name,
            "action": "play",
            "how": "ytmusic",
            "video_id": track.id,
            "title": confirmed["title"] or track.name,
            "artist": track.artist_label,
            "channel": confirmed["artist"],
            "url": track.uri,
            "confirmed": True,
            "opened": open_browser,
            "reply": "",
        }

    def currently_playing_name(self) -> str:
        if self.api is not None:
            return self.api.currently_playing_name()
        return ""

    def control(self, action: str) -> dict[str, Any]:
        player_press = None
        player_status = None
        if self.ytmusic is not None:
            from skills.ytmusic_controls import player_status as read_player_status
            from skills.ytmusic_controls import press_player

            player_press = press_player
            player_status = read_player_status
        result = apply_control(
            action,
            player_press=player_press,
            player_status=player_status,
        )
        if action in {"resume", "next", "previous"} and result.get("ok") and self.ytmusic is not None:
            from skills.ad_watch import start_watching

            start_watching(self.config)
        return result
