"""Listen for a follow-up answer with no Enter key and no wake word."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable

from core.intent import load_commands, reply_text
from core.mic_stream import SAMPLE_RATE, MicrophoneStream
from core.song_match import SongDecision, Track, interpret_answer
from core.speech_to_text import all_transcripts, transcribe_wav
from mic_test import SAMPLE_WIDTH, amplify_pcm, peak_amplitude, save_wav

SILENCE_SECONDS = 8.0
SPEECH_PEAK = 700
END_SILENCE_SECONDS = 0.9
MAX_SPEECH_SECONDS = 6.0
ANSWER_WAV = Path(__file__).resolve().parent.parent / "recordings" / "choice_answer.wav"

ListenFn = Callable[[], dict[str, Any]]
SpeakFn = Callable[[str], None]


def _chunk_peak(chunk: bytes) -> int:
    return peak_amplitude(chunk) if chunk else 0


def collect_answer_pcm(
    read_chunk: Callable[[], bytes | None],
    *,
    silence_seconds: float = SILENCE_SECONDS,
    speech_peak: int = SPEECH_PEAK,
    end_silence_seconds: float = END_SILENCE_SECONDS,
    max_speech_seconds: float = MAX_SPEECH_SECONDS,
    clock: Callable[[], float] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Wait for speech, then capture one answer. Silence ends the wait."""
    now = clock or time.time
    sleep = sleeper or time.sleep
    started = now()
    speech_started_at: float | None = None
    last_speech_at: float | None = None
    frames: list[bytes] = []

    while True:
        chunk = read_chunk()
        current = now()
        if chunk:
            frames.append(chunk)
            if _chunk_peak(chunk) >= speech_peak:
                if speech_started_at is None:
                    speech_started_at = current
                last_speech_at = current
        else:
            sleep(0.01)

        if speech_started_at is None:
            if current - started >= silence_seconds:
                return {"status": "timeout", "pcm": b""}
            continue

        spoken_for = current - speech_started_at
        quiet_for = current - (last_speech_at or speech_started_at)
        if quiet_for >= end_silence_seconds or spoken_for >= max_speech_seconds:
            return {"status": "heard", "pcm": b"".join(frames)}


def listen_for_speech(
    *,
    silence_seconds: float = SILENCE_SECONDS,
    wav_path: Path | None = None,
) -> dict[str, Any]:
    """Open the microphone immediately and listen for one answer."""
    path = wav_path or ANSWER_WAV
    with MicrophoneStream() as stream:
        captured = collect_answer_pcm(stream.read, silence_seconds=silence_seconds)
    if captured["status"] != "heard" or not captured["pcm"]:
        return {"status": "timeout", "transcripts": [], "pcm": b""}
    boosted, _gain, _original, _boosted = amplify_pcm(captured["pcm"])
    save_wav(path, boosted)
    results = transcribe_wav(path)
    return {
        "status": "heard",
        "transcripts": all_transcripts(results),
        "pcm": captured["pcm"],
        "sample_rate": SAMPLE_RATE,
        "sample_width": SAMPLE_WIDTH,
    }


def resolve_choice(
    decision: SongDecision,
    *,
    listen: ListenFn | None = None,
    speak: SpeakFn | None = None,
    commands: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Ask which song, listen at once, and retry once if the answer is unclear."""
    catalog = commands or load_commands()
    hear = listen or listen_for_speech
    say = speak or (lambda _text: None)
    question = decision.reply
    attempts = 0

    while attempts < 2:
        attempts += 1
        if question:
            say(question)
        heard = hear()
        status = str(heard.get("status") or "")
        transcripts = [str(item) for item in heard.get("transcripts") or [] if str(item).strip()]
        if status == "timeout" or not transcripts:
            reply = reply_text(catalog, "choice_timeout") or "Theek hai sir"
            return {
                "action": "timeout",
                "track": None,
                "reply": reply,
                "transcripts": transcripts,
                "attempts": attempts,
            }
        answer = interpret_answer(transcripts, decision, catalog)
        if answer == "cancel" or answer == "no":
            reply = reply_text(catalog, "choice_cancelled") or "Theek hai sir"
            return {
                "action": "cancel",
                "track": None,
                "reply": reply,
                "transcripts": transcripts,
                "attempts": attempts,
            }
        if isinstance(answer, Track):
            return {
                "action": "play",
                "track": answer,
                "reply": "",
                "transcripts": transcripts,
                "attempts": attempts,
            }
        if isinstance(answer, str) and answer.startswith("artist:"):
            return {
                "action": "other_artist",
                "track": None,
                "artist": answer.split(":", 1)[1].strip(),
                "reply": "",
                "transcripts": transcripts,
                "attempts": attempts,
            }
        if attempts >= 2:
            reply = reply_text(catalog, "choice_cancelled") or "Theek hai sir"
            return {
                "action": "unclear",
                "track": None,
                "reply": reply,
                "transcripts": transcripts,
                "attempts": attempts,
            }
    return {
        "action": "unclear",
        "track": None,
        "reply": reply_text(catalog, "choice_cancelled") or "Theek hai sir",
        "transcripts": [],
        "attempts": attempts,
    }
