"""Voice replies for Reaper: Gemini TTS first, then edge-tts, then pyttsx3."""

from __future__ import annotations

import base64
import hashlib
import random
import re
import threading
import time
from pathlib import Path
from typing import Any

import edge_tts
import pyttsx3
from google import genai
from just_playback import Playback

from core.config import CONFIG_PATH, PROJECT_ROOT, load_config

GEMINI_MODEL = "gemini-3.8-flash-tts"
DEFAULT_VOICE = "Laomedeia"
DEFAULT_STYLE = "cheerful, energetic and natural, speaking Hinglish"
DEFAULT_SCRIPT = "roman"
DEFAULT_CACHE_DIR = "cache/tts"
DEFAULT_VARIATIONS = 4
DEFAULT_LIVE_TIMEOUT = 5.0
DEFAULT_CACHE_TIMEOUT = 20.0
DEFAULT_EDGE_VOICE = "hi-IN-SwaraNeural"
REPLY_KEYS = ("ok", "done", "song_not_found")


def slug(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")
    return cleaned or "default"


class VoiceReply:
    def __init__(self, config: dict[str, Any] | None = None) -> None:
        settings = config or load_config()
        self.api_key = str(settings.get("gemini_api_key") or "").strip()
        self.model = str(settings.get("tts_model") or GEMINI_MODEL)
        self.voice = str(settings.get("tts_voice") or DEFAULT_VOICE)
        self.style = str(settings.get("tts_style") or DEFAULT_STYLE)
        self.script = str(settings.get("tts_script") or DEFAULT_SCRIPT)
        self.variations = int(settings.get("tts_variations") or DEFAULT_VARIATIONS)
        self.live_timeout = float(settings.get("tts_live_timeout_seconds") or DEFAULT_LIVE_TIMEOUT)
        self.cache_timeout = float(settings.get("tts_cache_timeout_seconds") or DEFAULT_CACHE_TIMEOUT)
        self.edge_voice = str(settings.get("edge_tts_voice") or DEFAULT_EDGE_VOICE)
        self.edge_rate = str(settings.get("tts_rate") or "+0%")
        self.edge_pitch = str(settings.get("tts_pitch") or "+0Hz")
        self.fallback_rate = int(settings.get("tts_fallback_rate") or 175)
        cache_dir = str(settings.get("tts_cache_dir") or DEFAULT_CACHE_DIR)
        self.cache_dir = PROJECT_ROOT / cache_dir
        self.replies = settings.get("replies") or {}
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._client: genai.Client | None = None
        self._fallback: pyttsx3.Engine | None = None
        self._gemini_lock = threading.Lock()
        self._gemini_thread: threading.Thread | None = None
        self.clear_other_voice_cache()

    def has_api_key(self) -> bool:
        return bool(self.api_key)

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
            try:
                texts.append(self.reply_text(key))
            except RuntimeError:
                continue
        return texts

    def is_common_reply(self, text: str) -> bool:
        return text in self.common_reply_texts()

    def speak_reply(self, key: str = "ok") -> str:
        text = self.reply_text(key)
        self.speak(text)
        return text

    def speak(self, text: str, voice: str | None = None, style: str | None = None) -> str:
        """Speak text. Common replies play from cache. New text is generated live."""
        chosen_voice = voice or self.voice
        chosen_style = style or self.style
        cached = self.cached_variations(text, chosen_voice, chosen_style)
        if cached:
            self.play_file(random.choice(cached))
            return "gemini-cache"

        try:
            path = self.generate_live(text, chosen_voice, chosen_style)
            self.play_file(path)
            return "gemini-live"
        except Exception as error:
            print(f"Gemini TTS unavailable ({error}). Using edge-tts.")
            return self._speak_edge_or_offline(text)

    def clear_other_voice_cache(self) -> None:
        gemini_root = self.cache_dir / "gemini"
        if not gemini_root.exists():
            return
        keep_voice = slug(self.voice)
        keep_style = slug(self.style)
        for voice_dir in gemini_root.iterdir():
            if not voice_dir.is_dir():
                continue
            if voice_dir.name != keep_voice:
                self._delete_tree(voice_dir)
                continue
            for style_dir in voice_dir.iterdir():
                if style_dir.is_dir() and style_dir.name != keep_style:
                    self._delete_tree(style_dir)

    def _delete_tree(self, path: Path) -> None:
        for child in path.rglob("*"):
            if child.is_file():
                child.unlink(missing_ok=True)
        for child in sorted(path.rglob("*"), reverse=True):
            if child.is_dir():
                child.rmdir()
        if path.exists():
            path.rmdir()

    def pregenerate_line(self, text: str, limit: int | None = None) -> list[Path]:
        saved: list[Path] = []
        count = self.variations if limit is None else max(1, min(limit, self.variations))
        for variation in range(1, count + 1):
            print(f"  Caching '{text}' variation {variation}/{count}...", flush=True)
            started = time.perf_counter()
            try:
                saved.append(
                    self._gemini_audio(
                        text,
                        self.voice,
                        self.style,
                        variation,
                        timeout=self.cache_timeout,
                    )
                )
                print(
                    f"  Cached variation {variation} in {time.perf_counter() - started:.1f}s.",
                    flush=True,
                )
            except Exception as error:
                print(f"  Cache variation {variation} failed: {error}", flush=True)
                break
        return saved

    def pregenerate_common_replies(
        self, voice: str | None = None, style: str | None = None
    ) -> list[Path]:
        chosen_voice = voice or self.voice
        chosen_style = style or self.style
        saved: list[Path] = []
        for text in self.common_reply_texts():
            for variation in range(1, self.variations + 1):
                saved.append(self._gemini_audio(text, chosen_voice, chosen_style, variation))
        return saved

    def cached_variations(self, text: str, voice: str, style: str) -> list[Path]:
        folder = self._variation_dir(text, voice, style)
        if not folder.exists():
            return []
        files = [
            path
            for path in sorted(folder.glob("*.wav"))
            if path.is_file() and path.stat().st_size > 0
        ]
        return files

    def generate_live(self, text: str, voice: str, style: str) -> Path:
        if not self.has_api_key():
            raise RuntimeError(
                f"Paste your Gemini API key into {CONFIG_PATH} as gemini_api_key."
            )
        return self._gemini_audio(text, voice, style, 0, timeout=self.live_timeout)

    def play_file(self, path: Path) -> None:
        playback = Playback(str(path))
        try:
            playback.play()
            while playback.active:
                time.sleep(0.03)
        finally:
            playback.close()

    def stop(self) -> None:
        if self._fallback is not None:
            self._fallback.stop()

    def _client_or_raise(self) -> genai.Client:
        if not self.has_api_key():
            raise RuntimeError(
                f"Paste your Gemini API key into {CONFIG_PATH} as gemini_api_key."
            )
        if self._client is None:
            self._client = genai.Client(
                api_key=self.api_key,
                http_options={
                    "api_version": "v1beta",
                    "timeout": int(self.cache_timeout * 1000),
                },
            )
        return self._client

    def _variation_dir(self, text: str, voice: str, style: str) -> Path:
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
        return self.cache_dir / "gemini" / slug(voice) / slug(style) / digest

    def _variation_path(self, text: str, voice: str, style: str, variation: int) -> Path:
        folder = self._variation_dir(text, voice, style)
        folder.mkdir(parents=True, exist_ok=True)
        name = "live.wav" if variation <= 0 else f"v{variation}.wav"
        return folder / name

    def _gemini_audio(
        self,
        text: str,
        voice: str,
        style: str,
        variation: int,
        timeout: float | None = None,
    ) -> Path:
        path = self._variation_path(text, voice, style, variation)
        if path.exists() and path.stat().st_size > 0:
            return path

        wait_for = timeout if timeout is not None else self.cache_timeout
        if self._gemini_thread is not None and self._gemini_thread.is_alive():
            raise RuntimeError("Gemini TTS is still busy from an earlier request.")
        if not self._gemini_lock.acquire(timeout=wait_for):
            raise RuntimeError("Gemini TTS is still busy from an earlier request.")

        result: dict[str, Any] = {}

        def worker() -> None:
            try:
                result["path"] = self._request_gemini_audio(text, voice, style, path, wait_for)
            except Exception as error:
                result["error"] = error
            finally:
                self._gemini_lock.release()

        thread = threading.Thread(target=worker, daemon=True)
        self._gemini_thread = thread
        thread.start()
        thread.join(wait_for)
        if thread.is_alive():
            raise RuntimeError(f"Gemini TTS took longer than {wait_for:.0f} seconds.")
        if "error" in result:
            error = result["error"]
            message = str(error).lower()
            if "timed out" in message or "timeout" in message:
                raise RuntimeError(
                    f"Gemini TTS took longer than {wait_for:.0f} seconds."
                ) from error
            raise error
        return result["path"]

    def _request_gemini_audio(
        self,
        text: str,
        voice: str,
        style: str,
        path: Path,
        timeout: float,
    ) -> Path:
        if path.exists() and path.stat().st_size > 0:
            return path
        client = self._client_or_raise()
        interaction = client.interactions.create(
            model=self.model,
            input=[
                {
                    "type": "user_input",
                    "content": [
                        {
                            "type": "text",
                            "text": text,
                            "annotations": [
                                {
                                    "type": "speech_metadata",
                                    "style": style,
                                }
                            ],
                        }
                    ],
                }
            ],
            response_format={"type": "audio"},
            generation_config={"speech_config": [{"voice": voice}]},
            timeout=timeout,
            automatic_continuation=False,
        )
        status = str(getattr(interaction, "status", "") or "")
        if status and status not in {"completed", "succeeded"}:
            errors = getattr(interaction, "errors", None)
            raise RuntimeError(f"Gemini TTS status was {status}: {errors}")
        audio = getattr(getattr(interaction, "output_audio", None), "data", None)
        if not audio:
            raise RuntimeError("Gemini TTS returned no audio.")
        raw = base64.b64decode(audio) if isinstance(audio, str) else bytes(audio)
        if not raw:
            raise RuntimeError("Gemini TTS returned empty audio.")
        path.write_bytes(raw)
        return path

    def _speak_edge_or_offline(self, text: str) -> str:
        try:
            path = self._edge_audio(text)
            self.play_file(path)
            return "edge-tts"
        except Exception as error:
            print(f"edge-tts unavailable ({error}). Using the offline pyttsx3 voice.")
            self._speak_fallback(text)
            return "pyttsx3"

    def _edge_audio(self, text: str) -> Path:
        digest = hashlib.sha256(
            f"{self.edge_voice}|{self.edge_rate}|{self.edge_pitch}|{text}".encode("utf-8")
        ).hexdigest()[:24]
        path = self.cache_dir / "edge" / f"{digest}.mp3"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > 0:
            return path

        last_error: Exception | None = None
        for attempt in range(3):
            try:
                edge_tts.Communicate(
                    text,
                    self.edge_voice,
                    rate=self.edge_rate,
                    pitch=self.edge_pitch,
                    max_retries=3,
                    retry_delay=1.5,
                ).save_sync(str(path))
                if path.exists() and path.stat().st_size > 0:
                    return path
                raise RuntimeError("edge-tts wrote an empty audio file.")
            except Exception as error:
                last_error = error
                if path.exists():
                    path.unlink(missing_ok=True)
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(str(last_error) if last_error else "edge-tts failed.")

    def _speak_fallback(self, text: str) -> None:
        if self._fallback is None:
            self._fallback = pyttsx3.init("sapi5")
            self._fallback.setProperty("rate", self.fallback_rate)
            self._fallback.setProperty("volume", 1.0)
        self._fallback.say(text)
        self._fallback.runAndWait()
