"""Reaper skills. Each feature plugs in here without changing the core."""

from skills.spotify import SpotifyClient, SpotifyError

__all__ = ["SpotifyClient", "SpotifyError"]
