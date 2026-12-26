"""Reaper skills. Each feature plugs in here without changing the core."""

from skills.spotify import SpotifyClient, SpotifyError, music_service, use_web_api
from skills.ytmusic import YouTubeMusicClient, YouTubeMusicError

__all__ = [
    "SpotifyClient",
    "SpotifyError",
    "YouTubeMusicClient",
    "YouTubeMusicError",
    "music_service",
    "use_web_api",
]
