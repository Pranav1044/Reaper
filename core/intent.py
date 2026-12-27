"""Route English and Hinglish command phrases to the same Reaper action."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from core.config import PROJECT_ROOT, load_config
from core.speech_to_text import LANGUAGES
from core.volume_level import parse_volume_command

DEFAULT_COMMANDS_FILE = "commands.json"
PUNCTUATION = re.compile(r"[^\w\s\u0900-\u097F]+", re.UNICODE)
SPACES = re.compile(r"\s+")
CONTROL_ORDER = (
    "pause",
    "resume",
    "stop",
    "sleep",
    "wake",
    "unmute",
    "mute",
    "volume_up",
    "volume_down",
    "volume_full",
    "volume_set",
    "next",
    "previous",
)
VOLUME_INTENTS = ("unmute", "mute", "volume_up", "volume_down", "volume_full", "volume_set")
VOLUME_SPELLINGS = {
    "awaz": "awaaz",
    "aavaj": "awaaz",
    "aawaz": "awaaz",
    "avaz": "awaaz",
    "awaaj": "awaaz",
    "badao": "badhao",
    "bhadao": "badhao",
    "आवाज": "आवाज़",
}


@dataclass
class RoutedCommand:
    intent: str | None
    action: str | None
    phrase: str | None
    song_query: str
    transcript: str
    language: str | None = None
    wake_word_heard: bool = False
    ignored: bool = False
    needs_song: bool = False
    reply: str = ""
    alternatives: list[str] = field(default_factory=list)
    conflict: list[str] = field(default_factory=list)
    volume_level: float | None = None

    @property
    def matched(self) -> bool:
        return self.intent is not None and not self.conflict and not self.ignored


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


def canonicalize_volume_speech(text: str) -> str:
    words = [VOLUME_SPELLINGS.get(word, word) for word in text.split()]
    return " ".join(words)


def contains_phrase(text: str, phrase: str) -> bool:
    if not text or not phrase:
        return False
    return f" {phrase} " in f" {text} "


def remove_phrase(text: str, phrase: str) -> str:
    if not phrase:
        return text
    return SPACES.sub(" ", f" {text} ".replace(f" {phrase} ", " ")).strip()


def word_list(commands: dict[str, Any], key: str) -> list[str]:
    values = []
    for item in commands.get(key) or []:
        normalized = normalize(str(item))
        if normalized:
            values.append(normalized)
    values.sort(key=len, reverse=True)
    return values


def reply_text(commands: dict[str, Any], key: str) -> str:
    replies = commands.get("replies") or {}
    return str(replies.get(key) or "")


def intent_spec(commands: dict[str, Any], intent: str) -> dict[str, Any]:
    spec = (commands.get("intents") or {}).get(intent) or {}
    return spec if isinstance(spec, dict) else {}


def intent_phrases(commands: dict[str, Any], intent: str) -> list[str]:
    phrases = []
    for phrase in intent_spec(commands, intent).get("phrases") or []:
        normalized = normalize(str(phrase))
        if normalized:
            phrases.append(normalized)
    phrases.sort(key=len, reverse=True)
    return phrases


def intent_markers(commands: dict[str, Any], intent: str) -> list[str]:
    markers = []
    for marker in intent_spec(commands, intent).get("markers") or []:
        normalized = normalize(str(marker))
        if normalized:
            markers.append(normalized)
    markers.sort(key=len, reverse=True)
    return markers


def first_phrase(text: str, phrases: list[str]) -> str | None:
    for phrase in phrases:
        if contains_phrase(text, phrase):
            return phrase
    return None


def has_song_word(text: str, commands: dict[str, Any]) -> bool:
    return any(contains_phrase(text, word) for word in word_list(commands, "song_words"))


def strip_fillers(text: str, commands: dict[str, Any]) -> str:
    remaining = text
    for filler in word_list(commands, "fillers"):
        remaining = remove_phrase(remaining, filler)
    return remaining


def command_follows(remainder: str, commands: dict[str, Any]) -> bool:
    if not remainder:
        return False
    spoken = canonicalize_volume_speech(remainder)
    if parse_volume_command(spoken):
        return True
    for intent in (*CONTROL_ORDER, "wrong_song", "forget_song", "play"):
        if first_phrase(spoken, intent_phrases(commands, intent)):
            return True
        if intent in {"next", "previous"} and has_song_word(remainder, commands):
            if first_phrase(remainder, intent_markers(commands, intent)):
                return True
    cleaned = strip_fillers(remainder, commands)
    return bool(cleaned)


def detect_wake_word(text: str, commands: dict[str, Any]) -> tuple[str, bool]:
    remaining = text
    heard = False
    for wake in word_list(commands, "wake_words"):
        if contains_phrase(remaining, wake):
            heard = True
            remaining = remove_phrase(remaining, wake)

    if heard:
        return remaining, True

    for mishearing in word_list(commands, "wake_mishearings"):
        if not contains_phrase(remaining, mishearing):
            continue
        candidate = remove_phrase(remaining, mishearing)
        if command_follows(candidate, commands):
            return candidate, True
    return remaining, False


def play_song_name(text: str, commands: dict[str, Any]) -> str | None:
    padded = f" {text} "
    for prefix in word_list(commands, "play_song_prefixes"):
        needle = f" {prefix} "
        position = padded.find(needle)
        if position < 0:
            continue
        before = padded[:position].strip()
        after = padded[position + len(needle) :].strip()
        if before and strip_fillers(before, commands):
            continue
        return after
    return None


def forget_song_query(text: str, commands: dict[str, Any]) -> str:
    remaining = text
    for phrase in (
        "forget this song",
        "forget the song",
        "forget song",
        "ye gaana bhool jao",
        "ye gana bhool jao",
        "yeh gaana bhool jao",
        "bhool jao",
        "यह गाना भूल जाओ",
        "ये गाना भूल जाओ",
        "भूल जाओ",
    ):
        remaining = remove_phrase(remaining, phrase)
    for word in ("ye", "yeh", "this", "the", "song", *word_list(commands, "song_words")):
        remaining = remove_phrase(remaining, word)
    remaining = strip_fillers(remaining, commands)
    if remaining in {"ye", "yeh", "this", "that"}:
        return ""
    return remaining


def clean_song_query(text: str, commands: dict[str, Any], drop_song_words: bool) -> str:
    remaining = text
    if drop_song_words:
        for word in word_list(commands, "song_words"):
            remaining = remove_phrase(remaining, word)
    for phrase in intent_phrases(commands, "play"):
        remaining = remove_phrase(remaining, phrase)
    return strip_fillers(remaining, commands)


def make_result(
    *,
    intent: str | None,
    action: str | None,
    phrase: str | None,
    song_query: str,
    transcript: str,
    language: str | None,
    wake_word_heard: bool,
    commands: dict[str, Any],
    ignored: bool = False,
    volume_level: float | None = None,
) -> RoutedCommand:
    needs_song = intent == "play" and not song_query
    reply = ""
    if ignored:
        reply = ""
    elif needs_song:
        reply = reply_text(commands, "ask_song")
    elif intent == "unsupported":
        reply = reply_text(commands, "unsupported")
    elif intent == "sleep":
        reply = reply_text(commands, "sleep")
    elif intent == "wake":
        reply = reply_text(commands, "wake")
    elif intent in VOLUME_INTENTS:
        reply = reply_text(commands, intent)
    return RoutedCommand(
        intent=intent,
        action=action,
        phrase=phrase,
        song_query=song_query,
        transcript=transcript,
        language=language,
        wake_word_heard=wake_word_heard,
        ignored=ignored,
        needs_song=needs_song,
        reply=reply,
        volume_level=volume_level,
    )


def route_text(
    transcript: str,
    commands: dict[str, Any] | None = None,
    language: str | None = None,
) -> RoutedCommand:
    catalog = commands or load_commands()
    normalized = canonicalize_volume_speech(normalize(transcript))
    remainder, wake_heard = detect_wake_word(normalized, catalog)
    if not wake_heard:
        return make_result(
            intent=None,
            action=None,
            phrase=None,
            song_query="",
            transcript=transcript,
            language=language,
            wake_word_heard=False,
            commands=catalog,
            ignored=True,
        )

    parsed_volume = parse_volume_command(remainder)
    if parsed_volume is not None:
        intent, level = parsed_volume
        spec = intent_spec(catalog, intent)
        return make_result(
            intent=intent,
            action=str(spec.get("action") or intent),
            phrase=remainder,
            song_query="",
            transcript=transcript,
            language=language,
            wake_word_heard=True,
            commands=catalog,
            volume_level=level,
        )

    for intent in (
        "pause",
        "resume",
        "stop",
        "sleep",
        "wake",
        "unmute",
        "mute",
        "volume_up",
        "volume_down",
        "volume_full",
        "volume_set",
        "wrong_song",
        "forget_song",
    ):
        phrase = first_phrase(remainder, intent_phrases(catalog, intent))
        if phrase:
            if intent in {"sleep", "wake"} and strip_fillers(remainder, catalog) != phrase:
                continue
            spec = intent_spec(catalog, intent)
            return make_result(
                intent=intent,
                action=str(spec.get("action") or intent),
                phrase=phrase,
                song_query=forget_song_query(remainder, catalog) if intent == "forget_song" else "",
                transcript=transcript,
                language=language,
                wake_word_heard=True,
                commands=catalog,
            )

    named_song = play_song_name(remainder, catalog)
    if named_song is not None:
        query = named_song
        spec = intent_spec(catalog, "play")
        return make_result(
            intent="play",
            action=str(spec.get("action") or "play"),
            phrase=first_phrase(remainder, word_list(catalog, "play_song_prefixes")),
            song_query=query,
            transcript=transcript,
            language=language,
            wake_word_heard=True,
            commands=catalog,
        )

    if has_song_word(remainder, catalog):
        for intent in ("next", "previous"):
            marker = first_phrase(remainder, intent_markers(catalog, intent))
            phrase = first_phrase(remainder, intent_phrases(catalog, intent))
            if marker or phrase:
                spec = intent_spec(catalog, intent)
                return make_result(
                    intent=intent,
                    action=str(spec.get("action") or intent),
                    phrase=phrase or marker,
                    song_query="",
                    transcript=transcript,
                    language=language,
                    wake_word_heard=True,
                    commands=catalog,
                )

    for intent in ("next", "previous"):
        phrase = first_phrase(remainder, intent_phrases(catalog, intent))
        if phrase:
            spec = intent_spec(catalog, intent)
            return make_result(
                intent=intent,
                action=str(spec.get("action") or intent),
                phrase=phrase,
                song_query="",
                transcript=transcript,
                language=language,
                wake_word_heard=True,
                commands=catalog,
            )

    play_phrase = first_phrase(remainder, intent_phrases(catalog, "play"))
    if play_phrase:
        query = clean_song_query(remainder, catalog, drop_song_words=True)
        spec = intent_spec(catalog, "play")
        return make_result(
            intent="play",
            action=str(spec.get("action") or "play"),
            phrase=play_phrase,
            song_query=query,
            transcript=transcript,
            language=language,
            wake_word_heard=True,
            commands=catalog,
        )

    return make_result(
        intent="unsupported",
        action="unsupported",
        phrase=None,
        song_query="",
        transcript=transcript,
        language=language,
        wake_word_heard=True,
        commands=catalog,
    )


def route_alternatives(
    results: dict[str, list[dict[str, Any]]],
    commands: dict[str, Any] | None = None,
) -> RoutedCommand:
    """Use every speech alternative. Ignore transcripts that have no wake word."""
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
            if routed.wake_word_heard:
                matches.append(routed)

    if not matches:
        fallback = heard[0] if heard else ""
        routed = route_text(fallback, catalog)
        routed.alternatives = heard
        return routed

    intents = []
    for match in matches:
        label = match.intent or "unsupported"
        if label not in intents:
            intents.append(label)

    chosen = matches[0]
    for intent in ("stop", "forget_song", "wrong_song"):
        preferred = next((match for match in matches if match.intent == intent), None)
        if preferred is not None:
            chosen = preferred
            break
    chosen.alternatives = heard
    if len(intents) > 1:
        chosen.conflict = intents
    return chosen


def play_song_queries(
    result: RoutedCommand,
    commands: dict[str, Any] | None = None,
) -> list[str]:
    """Collect every play song query from the kept speech alternatives."""
    catalog = commands or load_commands()
    queries: list[str] = []
    texts = list(result.alternatives) or ([result.transcript] if result.transcript else [])
    for text in texts:
        routed = route_text(text, catalog)
        query = routed.song_query.strip()
        if routed.intent == "play" and query and query not in queries:
            queries.append(query)
    chosen = result.song_query.strip()
    if result.intent == "play" and chosen and chosen not in queries:
        queries.append(chosen)
    return queries


def log_route(result: RoutedCommand, config: dict[str, Any] | None = None) -> Path:
    settings = config or load_config()
    log_name = str(settings.get("log_file") or "logs/reaper.log")
    path = Path(log_name)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S%z")
    line = (
        f"{stamp} intent={result.intent or 'none'} "
        f"action={result.action or 'none'} "
        f"phrase={result.phrase or ''} "
        f"query={result.song_query} "
        f"ignored={result.ignored} "
        f"reply={result.reply} "
        f"transcript={result.transcript}"
    )
    if result.conflict:
        line += f" conflict={','.join(result.conflict)}"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
    return path
