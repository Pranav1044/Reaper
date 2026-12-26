"""Optional Spotify Web API client. Off unless config turns it on.

Playback through this API needs Spotify Premium. Keep this module unused
until `spotify_use_web_api` is true in config.json.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Any

from core.config import PROJECT_ROOT, load_config
from core.song_match import Track

SCOPES = " ".join(
    (
        "user-modify-playback-state",
        "user-read-playback-state",
        "user-read-currently-playing",
        "user-library-read",
        "user-read-recently-played",
    )
)
SEARCH_LIMIT = 10
DEVICE_WAIT_SECONDS = 8
DEFAULT_REDIRECT = "http://127.0.0.1:8888/callback"
DEFAULT_CACHE = ".spotify_cache"
DEFAULT_MARKET = "IN"


class SpotifyError(RuntimeError):
    """A Spotify problem that Reaper can say out loud."""


def track_from_payload(payload: dict[str, Any] | None) -> Track | None:
    if not isinstance(payload, dict):
        return None
    track_id = str(payload.get("id") or "").strip()
    uri = str(payload.get("uri") or "").strip()
    name = str(payload.get("name") or "").strip()
    if not track_id or not name:
        return None
    if not uri:
        uri = f"spotify:track:{track_id}"
    artists = []
    for artist in payload.get("artists") or []:
        if isinstance(artist, dict) and artist.get("name"):
            artists.append(str(artist["name"]))
    return Track(id=track_id, uri=uri, name=name, artists=artists)


def spotify_exe_candidates() -> list[Path]:
    paths = []
    appdata = os.environ.get("APPDATA") or ""
    local = os.environ.get("LOCALAPPDATA") or ""
    if appdata:
        paths.append(Path(appdata) / "Spotify" / "Spotify.exe")
    if local:
        paths.append(Path(local) / "Microsoft" / "WindowsApps" / "Spotify.exe")
        paths.append(Path(local) / "Spotify" / "Spotify.exe")
    return paths


class SpotifyApiClient:
    def __init__(self, config: dict[str, Any] | None = None) -> None:
        settings = config or load_config()
        self.client_id = str(settings.get("spotify_client_id") or "").strip()
        self.client_secret = str(settings.get("spotify_client_secret") or "").strip()
        self.redirect_uri = str(settings.get("spotify_redirect_uri") or DEFAULT_REDIRECT).strip()
        cache_name = str(settings.get("spotify_cache") or DEFAULT_CACHE)
        cache_path = Path(cache_name)
        if not cache_path.is_absolute():
            cache_path = PROJECT_ROOT / cache_path
        self.cache_path = cache_path
        self.market = str(settings.get("spotify_market") or DEFAULT_MARKET).strip() or DEFAULT_MARKET
        self._spotify = None

    def has_app_keys(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def connect(self) -> None:
        if not self.has_app_keys():
            raise SpotifyError(
                "Spotify client ID and secret are missing. Paste them into config.json."
            )
        try:
            import spotipy
            from spotipy.oauth2 import SpotifyOAuth
        except ImportError as error:
            raise SpotifyError(
                "spotipy is not installed. Run pip install -r requirements.txt."
            ) from error

        auth = SpotifyOAuth(
            client_id=self.client_id,
            client_secret=self.client_secret,
            redirect_uri=self.redirect_uri,
            scope=SCOPES,
            cache_path=str(self.cache_path),
            open_browser=True,
        )
        self._spotify = spotipy.Spotify(auth_manager=auth)
        try:
            self._spotify.current_user()
        except Exception as error:
            raise SpotifyError(self._explain(error, "Spotify sign-in failed.")) from error

    def _api(self):
        if self._spotify is None:
            self.connect()
        return self._spotify

    def search_tracks(self, query: str) -> list[Track]:
        cleaned = query.strip()
        if not cleaned:
            return []
        try:
            payload = self._api().search(
                q=cleaned,
                type="track",
                limit=SEARCH_LIMIT,
                market=self.market,
            )
        except Exception as error:
            raise SpotifyError(self._explain(error, "Spotify search failed.")) from error
        tracks: list[Track] = []
        items = ((payload or {}).get("tracks") or {}).get("items") or []
        for item in items:
            track = track_from_payload(item if isinstance(item, dict) else None)
            if track is not None:
                tracks.append(track)
        return tracks

    def liked_track_ids(self) -> set[str]:
        ids: set[str] = set()
        offset = 0
        for _page in range(4):
            payload = self._api().current_user_saved_tracks(limit=50, offset=offset)
            items = (payload or {}).get("items") or []
            if not items:
                break
            for item in items:
                track = None
                if isinstance(item, dict):
                    track = track_from_payload(item.get("track") or item.get("item"))
                if track is not None:
                    ids.add(track.id)
            if len(items) < 50:
                break
            offset += 50
        return ids

    def recent_track_ids(self) -> set[str]:
        payload = self._api().current_user_recently_played(limit=50)
        ids: set[str] = set()
        for item in (payload or {}).get("items") or []:
            track = None
            if isinstance(item, dict):
                track = track_from_payload(item.get("track"))
            if track is not None:
                ids.add(track.id)
        return ids

    def devices(self) -> list[dict[str, Any]]:
        payload = self._api().devices() or {}
        devices = payload.get("devices") or []
        return [item for item in devices if isinstance(item, dict)]

    def launch_desktop_app(self) -> bool:
        for path in spotify_exe_candidates():
            if path.exists():
                subprocess.Popen([str(path)], close_fds=True)
                return True
        try:
            os.startfile("spotify:")  # type: ignore[attr-defined]
            return True
        except OSError:
            return False

    def desktop_device(self) -> dict[str, Any] | None:
        devices = self.devices()
        computers = [
            device
            for device in devices
            if str(device.get("type") or "").lower() == "computer" and device.get("id")
        ]
        active = [device for device in computers if device.get("is_active")]
        if active:
            return active[0]
        if computers:
            return computers[0]
        active_any = [device for device in devices if device.get("is_active") and device.get("id")]
        if active_any:
            return active_any[0]
        named = [device for device in devices if device.get("id")]
        return named[0] if named else None

    def ensure_desktop_device(self) -> dict[str, Any]:
        device = self.desktop_device()
        if device is not None:
            return device
        self.launch_desktop_app()
        deadline = time.time() + DEVICE_WAIT_SECONDS
        while time.time() < deadline:
            time.sleep(1)
            device = self.desktop_device()
            if device is not None:
                return device
        raise SpotifyError(
            "Spotify desktop app is not available. Open Spotify, play or pause any song once, then try again."
        )

    def play_track(self, track: Track) -> str:
        device = self.ensure_desktop_device()
        device_id = str(device.get("id"))
        try:
            self._api().transfer_playback(device_id, force_play=False)
        except Exception:
            pass
        try:
            self._api().start_playback(device_id=device_id, uris=[track.uri])
            return "api"
        except Exception as error:
            message = self._explain(error, "Spotify could not start playback.")
            if self.open_track_in_app(track):
                return "app"
            raise SpotifyError(message) from error

    def open_track_in_app(self, track: Track) -> bool:
        try:
            os.startfile(track.uri)  # type: ignore[attr-defined]
            return True
        except OSError:
            return False

    def currently_playing_name(self) -> str:
        try:
            payload = self._api().current_user_playing_track()
        except Exception:
            return ""
        if not isinstance(payload, dict):
            return ""
        track = track_from_payload(payload.get("item") if isinstance(payload.get("item"), dict) else None)
        return track.name if track is not None else ""

    def _explain(self, error: Exception, fallback: str) -> str:
        text = str(error)
        lowered = text.lower()
        if "premium" in lowered or "403" in lowered:
            return (
                "Spotify playback needs a Premium account, and this Spotify app must allow your user. "
                + text
            )
        if "401" in lowered or "token" in lowered:
            return "Spotify sign-in expired or was rejected. Run the test again and sign in. " + text
        if "429" in lowered:
            return "Spotify asked Reaper to wait before sending more requests. " + text
        return f"{fallback} {text}".strip()
