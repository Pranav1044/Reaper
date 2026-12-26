"""Reaper skills. Each feature plugs in here without changing the core."""

from skills.spotify import SpotifyClient, SpotifyError, use_web_api
from skills.youtube import YouTubeError, YouTubeVideo, choose_video, play_query

__all__ = [
    "SpotifyClient",
    "SpotifyError",
    "YouTubeError",
    "YouTubeVideo",
    "choose_video",
    "play_query",
    "use_web_api",
]
