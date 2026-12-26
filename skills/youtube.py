"""Find a YouTube video for a song and open its watch URL in the default browser."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass
from typing import Any

from core.song_match import similarity, split_song_artist

SEARCH_URL = "https://www.youtube.com/youtubei/v1/search?prettyPrint=false"
WATCH_URL = "https://www.youtube.com/watch?v={video_id}"
OEMBED_URL = "https://www.youtube.com/oembed?format=json&url={url}"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
PENALTY_WORDS = (
    "lyrics",
    "lyric",
    "cover",
    "karaoke",
    "remix",
    "live",
    "unplugged",
    "reaction",
    "nightcore",
    "slowed",
    "reverb",
    "8d",
    "instrumental",
    "1 hour",
    "hour loop",
)
OFFICIAL_WORDS = (
    "official",
    "vevo",
    "t-series",
    "tseries",
    "sony music",
    "zee music",
    "yrf",
    "topic",
)


class YouTubeError(RuntimeError):
    """A YouTube problem that Reaper can say out loud."""


@dataclass
class YouTubeVideo:
    video_id: str
    title: str
    channel: str
    score: float = 0.0

    @property
    def watch_url(self) -> str:
        return WATCH_URL.format(video_id=self.video_id)


def _text_from_runs(node: Any) -> str:
    if not isinstance(node, dict):
        return ""
    if node.get("simpleText"):
        return str(node["simpleText"])
    parts = []
    for run in node.get("runs") or []:
        if isinstance(run, dict) and run.get("text"):
            parts.append(str(run["text"]))
    return "".join(parts).strip()


def _walk_videos(node: Any, found: list[YouTubeVideo]) -> None:
    if isinstance(node, dict):
        renderer = node.get("videoRenderer")
        if isinstance(renderer, dict):
            video_id = str(renderer.get("videoId") or "").strip()
            title = _text_from_runs(renderer.get("title"))
            channel = _text_from_runs(renderer.get("ownerText") or renderer.get("longBylineText"))
            if video_id and title:
                found.append(YouTubeVideo(video_id=video_id, title=title, channel=channel))
        for value in node.values():
            _walk_videos(value, found)
        return
    if isinstance(node, list):
        for item in node:
            _walk_videos(item, found)


def search_videos(query: str) -> list[YouTubeVideo]:
    cleaned = query.strip()
    if not cleaned:
        return []
    payload = {
        "context": {
            "client": {
                "clientName": "WEB",
                "clientVersion": "2.20241201.00.00",
                "hl": "en",
                "gl": "IN",
            }
        },
        "query": cleaned,
    }
    request = urllib.request.Request(
        SEARCH_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise YouTubeError(f"YouTube search failed: {error}") from error

    found: list[YouTubeVideo] = []
    _walk_videos(data, found)
    unique: list[YouTubeVideo] = []
    seen: set[str] = set()
    for video in found:
        if video.video_id in seen:
            continue
        seen.add(video.video_id)
        unique.append(video)
    return unique


def score_video(video: YouTubeVideo, song: str, artist: str, rank: int) -> float:
    haystack = f"{video.title} {video.channel}".lower()
    song_score = max(similarity(song, video.title), similarity(song, haystack))
    if song and song.lower() in haystack:
        song_score = max(song_score, 0.9)
    artist_score = 0.0
    if artist:
        artist_score = max(
            similarity(artist, video.channel),
            similarity(artist, video.title),
            0.95 if artist.lower() in haystack else 0.0,
        )
    official = 0.12 if any(word in haystack for word in OFFICIAL_WORDS) else 0.0
    penalty = 0.22 if any(word in haystack for word in PENALTY_WORDS) else 0.0
    rank_bonus = max(0.0, 0.08 - (rank * 0.01))
    if artist:
        return (0.45 * song_score) + (0.35 * artist_score) + official + rank_bonus - penalty
    return (0.7 * song_score) + official + rank_bonus - penalty


def choose_video(query: str) -> YouTubeVideo:
    guess = split_song_artist(query)
    search = guess.song if not guess.artist else f"{guess.song} {guess.artist}"
    videos = search_videos(search)
    if not videos and search != query:
        videos = search_videos(query)
    if not videos:
        raise YouTubeError("Sorry sir, yeh gaana nahi mila")
    ranked = []
    for index, video in enumerate(videos):
        video.score = score_video(video, guess.song, guess.artist, index)
        ranked.append(video)
    ranked.sort(key=lambda item: item.score, reverse=True)
    return ranked[0]


def confirm_video(video: YouTubeVideo) -> dict[str, str]:
    url = OEMBED_URL.format(url=urllib.parse.quote(video.watch_url, safe=""))
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise YouTubeError(f"YouTube watch URL could not be confirmed: {error}") from error
    return {
        "title": str(data.get("title") or video.title),
        "channel": str(data.get("author_name") or video.channel),
    }


def open_watch_url(video: YouTubeVideo) -> None:
    opened = webbrowser.open(video.watch_url, new=2)
    if not opened:
        raise YouTubeError("The default browser did not open the YouTube watch URL.")


def play_query(query: str, open_browser: bool = True) -> dict[str, Any]:
    video = choose_video(query)
    confirmed = confirm_video(video)
    if open_browser:
        open_watch_url(video)
    return {
        "query": query,
        "video_id": video.video_id,
        "title": confirmed["title"],
        "channel": confirmed["channel"],
        "url": video.watch_url,
        "score": video.score,
        "opened": open_browser,
    }
