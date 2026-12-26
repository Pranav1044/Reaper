"""Voice replies for Reaper: edge-tts first, pyttsx3 if offline."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Any

import edge_tts
import pyttsx3
from just_playback import Playback

from core.config import PROJECT_ROOT, load_config

COMPARE_VOICES = (
    "en-IN-NeerjaExpressiveNeural",
    "en-IN-PrabhatNeural",
    "hi-IN-SwaraNeural",
    "hi-IN-MadhurNeural",
)
DEFAULT_VOICE = "en-IN-NeerjaExpressiveNeural"
DEFAULT_RATE = "+0%"
DEFAULT_PITCH = "+0Hz"
DEFAULT_SCRIPT = "roman"
DEFAULT_CACHE_DIR = "cache/tts"
REPLY_KEYS = ("ok", "done", "song_not_found")


class VoiceReply:
    def __init__(self, config: dict[str, Any] | None = None) -> None:
        settings = config or load_config()
        self.voice = str(settings.get("tts_voice") or DEFAULT_VOICE)
        self.rate = str(settings.get("tts_rate") or DEFAULT_RATE)
        self.pitch = str(settings.get("tts_pitch") or DEFAULT_PITCH)
        self.script = str(settings.get("tts_script") or DEFAULT_SCRIPT)
        self.fallback_rate = int(settings.get("tts_fallback_rate") or 175)
        cache_dir = str(settings.get("tts_cache_dir") or DEFAULT_CACHE_DIR)
        self.cache_dir = PROJECT_ROOT / cache_dir
        self.replies = settings.get("replies") or {}
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._fallback: pyttsx3.Engine | None = None

    def reply_text(self, key: str, script: str | None = None) -> str:
        chosen = script or self.script
        entry = self.replies.get(key) or {}
        if isinstance(entry, str):
            return entry
        text = entry.get(chosen) or entry.get("roman") or entry.get("devanagari")
        if not text:
            raise RuntimeError(f"No reply phrase is configured for '{key}'.")
        return str(text)

    def common_reply_texts(self) -> list[str]:
        texts: list[str] = []
        for key in REPLY_KEYS:
            for script in ("roman", "devanagari"):
                try:
                    texts.append(self.reply_text(key, script))
                except RuntimeError:
                    continue
        return texts

    def cache_common_replies(self, voice: str | None = None) -> list[Path]:
        cached: list[Path] = []
        for text in self.common_reply_texts():
            path = self.ensure_audio(text, voice=voice)
            if path is not None:
                cached.append(path)
        return cached

    def speak_reply(self, key: str = "ok") -> str:
        text = self.reply_text(key)
        self.speak(text)
        return text

    def speak(self, text: str, voice: str | None = None) -> str:
        """Speak text and return the engine used: edge-tts, cache, or pyttsx3."""
        try:
            path, from_cache = self._edge_audio(text, voice=voice)
            self._play(path)
            return "cache" if from_cache else "edge-tts"
        except Exception as error:
            print(f"edge-tts unavailable ({error}). Using the offline pyttsx3 voice.")
            self._speak_fallback(text)
            return "pyttsx3"

    def prepare(self, text: str, voice: str | None = None) -> tuple[Path, bool]:
        return self._edge_audio(text, voice=voice)

    def play_file(self, path: Path) -> None:
        self._play(path)

    def ensure_audio(self, text: str, voice: str | None = None) -> Path | None:
        try:
            path, _from_cache = self._edge_audio(text, voice=voice)
            return path
        except Exception:
            return None

    def stop(self) -> None:
        if self._fallback is not None:
            self._fallback.stop()

    def _cache_path(self, text: str, voice: str) -> Path:
        key = hashlib.sha256(
            f"{voice}|{self.rate}|{self.pitch}|{text}".encode("utf-8")
        ).hexdigest()[:24]
        return self.cache_dir / f"{key}.mp3"

    def _edge_audio(self, text: str, voice: str | None = None) -> tuple[Path, bool]:
        chosen_voice = voice or self.voice
        path = self._cache_path(text, chosen_voice)
        if path.exists() and path.stat().st_size > 0:
            return path, True

        last_error: Exception | None = None
        for attempt in range(3):
            try:
                edge_tts.Communicate(
                    text,
                    chosen_voice,
                    rate=self.rate,
                    pitch=self.pitch,
                    max_retries=3,
                    retry_delay=1.5,
                ).save_sync(str(path))
                if path.exists() and path.stat().st_size > 0:
                    return path, False
                raise RuntimeError("edge-tts wrote an empty audio file.")
            except Exception as error:
                last_error = error
                if path.exists():
                    path.unlink(missing_ok=True)
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(str(last_error) if last_error else "edge-tts failed.")

    def _play(self, path: Path) -> None:
        playback = Playback(str(path))
        try:
            playback.play()
            while playback.active:
                time.sleep(0.03)
        finally:
            playback.close()

    def _speak_fallback(self, text: str) -> None:
        if self._fallback is None:
            self._fallback = pyttsx3.init("sapi5")
            self._fallback.setProperty("rate", self.fallback_rate)
            self._fallback.setProperty("volume", 1.0)
        self._fallback.say(text)
        self._fallback.runAndWait()
