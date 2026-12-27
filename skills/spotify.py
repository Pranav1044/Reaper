"""Playback skill: YouTube Music by default, Spotify only when music_service says so."""

from __future__ import annotations

from typing import Any

from core.answer_listen import resolve_choice
from core.config import load_config
from core.intent import load_commands
from core.playback import apply_control
from core.song_match import SongDecision, Track, artist_confirmed, choose_song, split_song_artist
from core.song_memory import forget_song, forgotten_reply, lookup_saved, remember_song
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
        try:
            return self._source().search_tracks(query)
        except YouTubeMusicError as error:
            if self.ytmusic is not None:
                from skills.ytmusic_api import speak_api_failure

                speak_api_failure(str(error), self.config)
            raise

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

    def choose(
        self,
        queries: list[str],
        memory: dict[str, Any] | None = None,
        reject_artist: str = "",
    ) -> SongDecision:
        return choose_song(queries, self, load_commands(), memory=memory, reject_artist=reject_artist)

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
        return self.play_saved_or_track(
            decision.track,
            open_browser=open_browser,
            query=query,
            from_memory=decision.reason == "saved song",
        )

    def play_query_with_choice(
        self,
        query: str,
        *,
        open_browser: bool = True,
        queries: list[str] | None = None,
        speak=None,
        listen=None,
        reject_artist: str = "",
    ) -> dict[str, Any]:
        search_queries = [item for item in (queries or [query]) if str(item).strip()]
        if not search_queries and query.strip():
            search_queries = [query]
        decision = self.choose(search_queries, reject_artist=reject_artist)
        if decision.action == "play" and decision.track is not None:
            played = self.play_saved_or_track(
                decision.track,
                open_browser=open_browser,
                query=query,
                from_memory=decision.reason == "saved song",
            )
            if played.get("action") != "ask_choice":
                return played
            retry = played.get("decision")
            if retry is None or retry.action != "ask_choice":
                return played
            decision = retry
        if decision.action == "ask_confirm" and decision.track is not None:
            from core.ask import ask_did_you_mean

            asked = ask_did_you_mean(
                decision.track.name,
                decision.track.artist_label,
                speak=speak,
                listen=listen,
            )
            if asked.get("action") == "yes":
                played = self.play_track(decision.track, open_browser=open_browser, query=query)
                self._remember_if_opened(played, open_browser, heard=query)
                return played
            return {
                "query": query,
                "action": asked.get("action"),
                "confirmed": False,
                "opened": False,
                "title": "",
                "artist": "",
                "url": "",
                "reply": asked.get("reply") or "",
                "reason": "did you mean was not accepted",
            }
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
        if resolved.get("action") == "other_artist":
            song = ""
            if decision.guesses:
                song = decision.guesses[0].song or decision.guesses[0].query
            artist = str(resolved.get("artist") or "")
            named = f"{song} by {artist}".strip()
            chosen = self.choose([named])
            if chosen.action == "play" and chosen.track is not None and artist_confirmed(chosen.track, artist):
                played = self.play_track(chosen.track, open_browser=open_browser, query=song or query)
                played["choice_transcripts"] = resolved.get("transcripts") or []
                self._remember_if_opened(played, open_browser, heard=song or query)
                return played
            reason = "new artist was not confirmed"
            if chosen.track is not None:
                reason = (
                    f"new artist was not confirmed: heard {artist!r}, "
                    f"found {chosen.track.name} by {chosen.track.artist_label}"
                )
            print(f"Song was not played or saved: {reason}")
            return {
                "query": query,
                "action": "not_found",
                "confirmed": False,
                "opened": False,
                "title": "",
                "artist": "",
                "url": "",
                "reply": "Sorry sir, yeh gaana nahi mila",
                "reason": reason,
                "choice_transcripts": resolved.get("transcripts") or [],
            }
        if resolved.get("action") == "play" and resolved.get("track") is not None:
            played = self.play_track(resolved["track"], open_browser=open_browser, query=query)
            played["choice_transcripts"] = resolved.get("transcripts") or []
            self._remember_if_opened(played, open_browser, heard=query)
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

    def play_saved_or_track(
        self,
        track: Track,
        open_browser: bool = True,
        query: str = "",
        from_memory: bool = False,
    ) -> dict[str, Any]:
        if from_memory and self.ytmusic is not None:
            try:
                self.ytmusic.confirm_track(track)
            except YouTubeMusicError:
                forget_song(track.name)
                guess = split_song_artist(query or track.name, load_commands())
                retry = f"{guess.song} by {track.artist_label}".strip()
                decision = self.choose([retry if track.artist_label else guess.song])
                if decision.action == "play" and decision.track is not None:
                    played = self.play_track(decision.track, open_browser=open_browser, query=query)
                    self._remember_if_opened(played, open_browser)
                    return played
                return {
                    "query": query,
                    "action": decision.action,
                    "confirmed": False,
                    "opened": False,
                    "title": "",
                    "artist": "",
                    "url": "",
                    "reply": decision.reply,
                    "reason": "saved link failed, searched again",
                    "decision": decision,
                }
        played = self.play_track(track, open_browser=open_browser, query=query)
        if from_memory or (query and split_song_artist(query, load_commands()).artist):
            self._remember_if_opened(played, open_browser)
        return played

    def _remember_if_opened(self, played: dict[str, Any], open_browser: bool, heard: str = "") -> None:
        del open_browser
        if not played.get("opened") or played.get("action") != "play":
            print(f"Song was not saved: {played.get('reason') or 'the song did not play'}")
            return
        remember_song(
            str(played.get("title") or played.get("query") or ""),
            str(played.get("artist") or ""),
            str(played.get("url") or ""),
            str(played.get("video_id") or ""),
            heard=heard or str(played.get("query") or ""),
        )

    def forget_last(self, query: str = "") -> dict[str, Any]:
        removed = forget_song(query)
        return {
            "removed": bool(removed),
            "song": (removed or {}).get("song") or "",
            "artist": (removed or {}).get("artist") or "",
            "reply": forgotten_reply(removed),
        }

    def replay_after_wrong(self, speak=None, listen=None) -> dict[str, Any]:
        from core.song_memory import load_memory

        memory = load_memory()
        last = str(memory.get("last") or "")
        saved = lookup_saved(last, memory) if last else None
        if saved is None and last:
            saved = (memory.get("songs") or {}).get(last)
        song = str((saved or {}).get("song") or last)
        artist = str((saved or {}).get("artist") or "")
        forgotten = self.forget_last()
        try:
            self.control("pause")
        except Exception:
            pass
        if speak and forgotten.get("reply"):
            speak(str(forgotten.get("reply")))
        if not song:
            return {
                "action": "not_found",
                "reply": forgotten.get("reply") or "Sir, woh gaana saved nahi tha",
                "opened": False,
            }
        return self.play_query_with_choice(
            song,
            open_browser=True,
            speak=speak,
            listen=listen,
            reject_artist=artist,
        )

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
        del open_browser
        from skills.ytmusic_api import YtmApiError, play_video_id, speak_api_failure

        try:
            played = play_video_id(
                track.id,
                title=track.name,
                artist=track.artist_label,
                query=query or track.name,
                config=self.config,
            )
        except YtmApiError as error:
            speak_api_failure(str(error), self.config)
            raise YouTubeMusicError(str(error)) from error
        from skills.ad_watch import start_watching

        start_watching(self.config)
        return {
            "query": query or track.name,
            "action": "play",
            "how": "ytmusic-api",
            "video_id": track.id,
            "title": played.get("playing_title") or played.get("title") or track.name,
            "artist": played.get("playing_artist") or track.artist_label,
            "channel": played.get("playing_artist") or track.artist_label,
            "url": track.id,
            "confirmed": True,
            "opened": True,
            "reply": "",
        }

    def currently_playing_name(self) -> str:
        if self.api is not None:
            return self.api.currently_playing_name()
        return ""

    def control(self, action: str) -> dict[str, Any]:
        if self.ytmusic is not None:
            from skills.ytmusic_api import (
                YtmApiError,
                pause_song,
                resume_song,
                skip_next,
                skip_previous,
                speak_api_failure,
            )

            actions = {
                "pause": pause_song,
                "resume": resume_song,
                "next": skip_next,
                "previous": skip_previous,
            }
            runner = actions.get(action)
            if runner is None:
                return {"ok": False, "plan": action, "how": "ytmusic-api"}
            try:
                runner(config=self.config)
            except YtmApiError as error:
                speak_api_failure(str(error), self.config)
                return {"ok": False, "plan": action, "how": "ytmusic-api", "error": str(error)}
            if action in {"resume", "next", "previous"}:
                from skills.ad_watch import start_watching

                start_watching(self.config)
            return {"ok": True, "plan": action, "how": "ytmusic-api"}
        result = apply_control(action)
        return result
