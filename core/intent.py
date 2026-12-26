"""Route English and Hinglish command phrases to the same Reaper action."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.config import PROJECT_ROOT, load_config
from core.speech_to_text import LANGUAGES

DEFAULT_COMMANDS_FILE = "commands.json"
PUNCTUATION = re.compile(r"[^\w\s\u0900-\u097F]+", re.UNICODE)
SPACES = re.compile(r"\s+")


@dataclass
class RoutedCommand:
    intent: str | None
    action: str | None
    phrase: str | None
    song_query: str
    transcript: str
    language: str | None = None
    wake_word_heard: bool = False
    alternatives: list[str] = field(default_factory=list)
    conflict: list[str] = field(default_factory=list)

    @property
    def matched(self) -> bool:
        return self.intent is not None and not self.conflict


def commands_path(config: dict[str, Any] | None = None) -> Path:
    settings = config or load_config()
    name = str(settings.get("commands_file") or DEFAULT_COMMANDS_FILE)
    path = Path(name)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


def load_commands(config: dict[str, Any] | None = None) -> dict[str, Any]:
    path = commands_path(config)
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or not isinstance(data.get("intents"), dict):
        raise RuntimeError(f"Command phrases file is not valid: {path}")
    return data


def normalize(text: str) -> str:
    cleaned = PUNCTUATION.sub(" ", text.lower())
    return SPACES.sub(" ", cleaned).strip()


def contains_phrase(text: str, phrase: str) -> bool:
    if not text or not phrase:
        return False
    return f" {phrase} " in f" {text} "


def strip_wake_word(text: str, wake_words: list[str]) -> tuple[str, bool]:
    heard = False
    remaining = f" {text} "
    for wake in sorted((normalize(word) for word in wake_words), key=len, reverse=True):
        if not wake:
            continue
        needle = f" {wake} "
        if needle in remaining:
            heard = True
            remaining = remaining.replace(needle, " ")
    return SPACES.sub(" ", remaining).strip(), heard


def phrase_entries(commands: dict[str, Any]) -> list[tuple[str, str, str]]:
    entries: list[tuple[str, str, str]] = []
    intents = commands.get("intents") or {}
    for intent, spec in intents.items():
        if not isinstance(spec, dict):
            continue
        action = str(spec.get("action") or intent)
        for phrase in spec.get("phrases") or []:
            normalized = normalize(str(phrase))
            if normalized:
                entries.append((normalized, str(intent), action))
    entries.sort(key=lambda item: len(item[0]), reverse=True)
    return entries


def route_text(
    transcript: str,
    commands: dict[str, Any] | None = None,
    language: str | None = None,
) -> RoutedCommand:
    catalog = commands or load_commands()
    wake_words = [str(word) for word in catalog.get("wake_words") or ["reaper", "रीपर"]]
    normalized = normalize(transcript)
    remainder, wake_heard = strip_wake_word(normalized, wake_words)

    for phrase, intent, action in phrase_entries(catalog):
        if contains_phrase(remainder, phrase) or contains_phrase(normalized, phrase):
            song_query = ""
            if intent == "play":
                song_query = SPACES.sub(" ", remainder.replace(phrase, " ")).strip()
            return RoutedCommand(
                intent=intent,
                action=action,
                phrase=phrase,
                song_query=song_query,
                transcript=transcript,
                language=language,
                wake_word_heard=wake_heard,
            )

    return RoutedCommand(
        intent=None,
        action=None,
        phrase=None,
        song_query="",
        transcript=transcript,
        language=language,
        wake_word_heard=wake_heard,
    )


def route_alternatives(
    results: dict[str, list[dict[str, Any]]],
    commands: dict[str, Any] | None = None,
) -> RoutedCommand:
    """Use every speech alternative. Do not trust the first transcript alone."""
    catalog = commands or load_commands()
    heard: list[str] = []
    matches: list[RoutedCommand] = []

    for language in LANGUAGES:
        for item in results.get(language) or []:
            transcript = str(item.get("transcript") or "").strip()
            if not transcript or transcript in heard:
                continue
            heard.append(transcript)
            routed = route_text(transcript, catalog, language)
            if routed.intent:
                matches.append(routed)

    if not matches:
        fallback = heard[0] if heard else ""
        routed = route_text(fallback, catalog)
        routed.alternatives = heard
        return routed

    intents = []
    for match in matches:
        if match.intent not in intents:
            intents.append(match.intent)

    chosen = matches[0]
    chosen.alternatives = heard
    if len(intents) > 1:
        chosen.conflict = intents
    return chosen


def log_route(result: RoutedCommand, config: dict[str, Any] | None = None) -> Path:
    settings = config or load_config()
    log_name = str(settings.get("log_file") or "logs/reaper.log")
    path = Path(log_name)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = (
        f"{stamp} intent={result.intent or 'none'} "
        f"action={result.action or 'none'} "
        f"phrase={result.phrase or ''} "
        f"query={result.song_query} "
        f"transcript={result.transcript}"
    )
    if result.conflict:
        line += f" conflict={','.join(result.conflict)}"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
    return path
