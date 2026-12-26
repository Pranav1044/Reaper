"""Online speech to text for Reaper commands."""

from __future__ import annotations

from pathlib import Path

import speech_recognition as sr

PRIMARY_LANGUAGE = "en-IN"
SECONDARY_LANGUAGE = "hi-IN"


def transcribe_wav(path: Path) -> dict[str, str]:
    recognizer = sr.Recognizer()
    with sr.AudioFile(str(path)) as source:
        audio = recognizer.record(source)

    results: dict[str, str] = {}
    request_error: Exception | None = None
    for language in (PRIMARY_LANGUAGE, SECONDARY_LANGUAGE):
        try:
            results[language] = recognizer.recognize_google(audio, language=language)
        except sr.UnknownValueError:
            results[language] = ""
        except sr.RequestError as error:
            request_error = error
            results[language] = ""

    if request_error and not any(results.values()):
        raise RuntimeError(
            "Speech recognition needs internet, and the online service did not answer. "
            f"{request_error}"
        )
    return results


def preferred_transcript(results: dict[str, str]) -> str:
    return results.get(PRIMARY_LANGUAGE) or results.get(SECONDARY_LANGUAGE) or ""
