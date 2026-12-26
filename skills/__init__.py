"""Reaper skills. Each feature plugs in here without changing the core."""

from skills.spotify import SpotifyClient, SpotifyError, use_web_api

__all__ = ["SpotifyClient", "SpotifyError", "use_web_api"]
