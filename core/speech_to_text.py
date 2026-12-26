"""Online speech to text for Reaper commands.

Later steps should keep and use every alternative returned here.
Do not drop down to the first transcript only.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import speech_recognition as sr

PRIMARY_LANGUAGE = "en-IN"
SECONDARY_LANGUAGE = "hi-IN"
LANGUAGES = (PRIMARY_LANGUAGE, SECONDARY_LANGUAGE)


def _alternatives_from_response(raw: Any) -> list[dict[str, Any]]:
    """Keep Google's alternatives exactly as returned. Do not translate."""
    if not isinstance(raw, dict):
        return []

    kept: list[dict[str, Any]] = []
    for item in raw.get("alternative") or []:
        if not isinstance(item, dict):
            continue
        transcript = item.get("transcript")
        if not transcript:
            continue
        kept.append(
            {
                "transcript": transcript,
                "confidence": item.get("confidence"),
            }
        )
    return kept


def transcribe_wav(path: Path) -> dict[str, list[dict[str, Any]]]:
    """Return every en-IN and hi-IN alternative for the recorded command."""
    recognizer = sr.Recognizer()
    with sr.AudioFile(str(path)) as source:
        audio = recognizer.record(source)

    results: dict[str, list[dict[str, Any]]] = {}
    request_error: Exception | None = None
    for language in LANGUAGES:
        try:
            raw = recognizer.recognize_google(audio, language=language, show_all=True)
            results[language] = _alternatives_from_response(raw)
        except sr.UnknownValueError:
            results[language] = []
        except sr.RequestError as error:
            request_error = error
            results[language] = []

    if request_error and not any(results.values()):
        raise RuntimeError(
            "Speech recognition needs internet, and the online service did not answer. "
            f"{request_error}"
        )
    return results


def all_transcripts(results: dict[str, list[dict[str, Any]]]) -> list[str]:
    """Flatten every kept alternative, in en-IN then hi-IN order."""
    texts: list[str] = []
    seen: set[str] = set()
    for language in LANGUAGES:
        for item in results.get(language, []):
            text = str(item["transcript"])
            if text not in seen:
                seen.add(text)
                texts.append(text)
    return texts


def save_alternatives(path: Path, results: dict[str, list[dict[str, Any]]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
