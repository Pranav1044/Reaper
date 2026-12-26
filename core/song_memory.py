"""Local song memory: saved song, artist, and video link."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.config import PROJECT_ROOT
from core.intent import normalize
from core.song_match import Track, similarity

MEMORY_PATH = PROJECT_ROOT / "cache" / "song_memory.json"
SAVED_MATCH = 0.80
SAVED_GAP = 0.08


def empty_memory() -> dict[str, Any]:
    return {"songs": {}, "last": ""}


def _aliases(item: dict[str, Any], key: str = "") -> list[str]:
    values: list[str] = []
    for raw in [key, item.get("song"), *(item.get("aliases") or [])]:
        text = normalize(str(raw or ""))
        if text and text not in values:
            values.append(text)
    return values


def load_memory(path: Path | None = None) -> dict[str, Any]:
    target = path or MEMORY_PATH
    if not target.exists():
        return empty_memory()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return empty_memory()
    if not isinstance(data, dict):
        return empty_memory()
    songs = data.get("songs")
    if not isinstance(songs, dict):
        songs = {}
    cleaned: dict[str, dict[str, Any]] = {}
    for key, item in songs.items():
        if not isinstance(item, dict):
            continue
        song = str(item.get("song") or "").strip()
        artist = str(item.get("artist") or "").strip()
        url = str(item.get("url") or "").strip()
        video_id = str(item.get("video_id") or "").strip()
        if song and url:
            cleaned_key = normalize(str(key) or song)
            cleaned[cleaned_key] = {
                "song": song,
                "artist": artist,
                "url": url,
                "video_id": video_id,
                "aliases": _safe_aliases(item, cleaned_key, song),
            }
    return {"songs": cleaned, "last": normalize(str(data.get("last") or ""))}


def save_memory(memory: dict[str, Any], path: Path | None = None) -> None:
    target = path or MEMORY_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(memory, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def track_from_saved(item: dict[str, str]) -> Track:
    video_id = str(item.get("video_id") or "")
    url = str(item.get("url") or "")
    if not video_id and "v=" in url:
        video_id = url.split("v=", 1)[1].split("&", 1)[0]
    artist = str(item.get("artist") or "")
    return Track(
        id=video_id or url,
        uri=url,
        name=str(item.get("song") or ""),
        artists=[artist] if artist else [],
    )


def _safe_aliases(item: dict[str, Any], key: str, song: str) -> list[str]:
    kept: list[str] = []
    for alias in _aliases(item, key):
        cleaned = clean_heard_alias(alias)
        if not cleaned and alias in {normalize(song), key}:
            cleaned = alias
        if cleaned and cleaned not in kept:
            kept.append(cleaned)
    return kept


def clean_heard_alias(heard: str) -> str:
    from core.song_match import choice_answer_words

    blocked = choice_answer_words()
    blocked.update({"by", "from", "artist"})
    kept = [word for word in normalize(heard).split() if word not in blocked]
    return " ".join(kept)


def remember_song(
    song: str,
    artist: str,
    url: str,
    video_id: str = "",
    path: Path | None = None,
    heard: str = "",
) -> dict[str, Any]:
    memory = load_memory(path)
    key = normalize(song)
    aliases = _aliases({"song": song, "aliases": [clean_heard_alias(heard), song]}, key)
    same_keys = [
        existing_key
        for existing_key, item in memory["songs"].items()
        if _same_saved_song(
            {"song": song, "artist": artist, "url": url, "video_id": video_id, "aliases": aliases},
            existing_key,
            item,
        )
    ]
    for existing_key in same_keys:
        previous = memory["songs"].pop(existing_key)
        for alias in _safe_aliases(previous, existing_key, str(previous.get("song") or "")):
            if alias not in aliases:
                aliases.append(alias)
    memory["songs"][key] = {
        "song": song,
        "artist": artist,
        "url": url,
        "video_id": video_id,
        "aliases": aliases,
    }
    memory["last"] = key
    save_memory(memory, path)
    return memory


def _same_saved_song(target: dict[str, Any], key: str, item: dict[str, Any]) -> bool:
    target_id = str(target.get("video_id") or "")
    item_id = str(item.get("video_id") or "")
    if target_id and item_id and target_id == item_id:
        return True
    target_url = str(target.get("url") or "")
    item_url = str(item.get("url") or "")
    if target_url and item_url and target_url == item_url:
        return True
    target_artist = normalize(str(target.get("artist") or ""))
    item_artist = normalize(str(item.get("artist") or ""))
    if target_artist and item_artist and target_artist != item_artist:
        return False
    target_names = _aliases(target, str(target.get("song") or ""))
    item_names = _aliases(item, key)
    for left in target_names:
        for right in item_names:
            if similarity(left, right) >= SAVED_MATCH:
                return True
    return False


def _resolve_forget_key(query: str, memory: dict[str, Any]) -> str:
    songs = memory.get("songs") or {}
    heard = normalize(query)
    if heard:
        if heard in songs:
            return heard
        for key, item in songs.items():
            if heard in _aliases(item, key):
                return key
        match = lookup_saved(heard, memory)
        if match is not None:
            return str(match.get("key") or "")
        return ""
    last = str(memory.get("last") or "")
    if last and last in songs:
        return last
    if last:
        match = lookup_saved(last, memory)
        if match is not None:
            return str(match.get("key") or "")
    return ""


def forget_song(query: str = "", path: Path | None = None) -> dict[str, Any] | None:
    memory = load_memory(path)
    song_key = _resolve_forget_key(query, memory)
    if not song_key or song_key not in memory["songs"]:
        return None
    target = dict(memory["songs"][song_key])
    removed_keys = [
        key
        for key, item in memory["songs"].items()
        if key == song_key or _same_saved_song(target, key, item)
    ]
    removed = None
    for key in removed_keys:
        item = memory["songs"].pop(key, None)
        if key == song_key:
            removed = item
    if memory.get("last") in removed_keys or memory.get("last") == song_key:
        memory["last"] = ""
    save_memory(memory, path)
    if removed is None:
        return None
    removed["removed_keys"] = removed_keys
    return removed


def lookup_saved(query: str, memory: dict[str, Any] | None = None) -> dict[str, str] | None:
    matches = rank_saved(query, memory)
    if len(matches) == 1:
        return matches[0]
    if len(matches) >= 2 and (matches[0]["score"] - matches[1]["score"]) >= SAVED_GAP:
        return matches[0]
    return None


def rank_saved(query: str, memory: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    catalog = memory or load_memory()
    heard = normalize(query)
    if not heard:
        return []
    ranked: list[dict[str, Any]] = []
    for key, item in (catalog.get("songs") or {}).items():
        names = _aliases(item, str(key))
        score = max((similarity(heard, name) for name in names), default=0.0)
        if score < SAVED_MATCH:
            continue
        ranked.append({**item, "key": key, "score": score})
    ranked.sort(key=lambda item: float(item.get("score") or 0), reverse=True)
    return ranked


def close_saved_matches(query: str, memory: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    ranked = rank_saved(query, memory)
    if len(ranked) < 2:
        return []
    if (float(ranked[0]["score"]) - float(ranked[1]["score"])) < SAVED_GAP:
        return ranked[:2]
    return []


def forgotten_reply(removed: dict[str, Any] | None) -> str:
    if not removed:
        return "Sir, woh gaana saved nahi tha"
    song = str(removed.get("song") or "").strip()
    artist = str(removed.get("artist") or "").strip()
    if song and artist:
        return f"Hata diya sir: {song} by {artist}"
    if song:
        return f"Hata diya sir: {song}"
    return "Hata diya sir"
