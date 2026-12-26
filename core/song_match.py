"""Choose a Spotify track from speech alternatives without guessing silently."""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Protocol

from core.intent import contains_phrase, load_commands, normalize, word_list

STRONG_SCORE = 0.84
GOOD_SCORE = 0.70
ASK_SCORE = 0.55
CLEAR_GAP = 0.08
VERSION_WORDS = (
    "remix",
    "mix",
    "live",
    "cover",
    "karaoke",
    "instrumental",
    "acoustic",
    "slowed",
    "reverb",
    "nightcore",
    "sped up",
    "speed up",
    "unplugged",
    "lofi",
    "lo-fi",
)


@dataclass
class Track:
    id: str
    uri: str
    name: str
    artists: list[str]

    @property
    def artist_label(self) -> str:
        return ", ".join(self.artists) if self.artists else "unknown artist"


@dataclass
class SongGuess:
    query: str
    song: str
    artist: str


@dataclass
class ScoredTrack:
    track: Track
    score: float
    song_score: float
    artist_score: float
    guess: SongGuess


@dataclass
class SongDecision:
    action: str
    track: Track | None = None
    options: list[Track] = field(default_factory=list)
    reply: str = ""
    reason: str = ""
    guesses: list[SongGuess] = field(default_factory=list)
    ranked: list[ScoredTrack] = field(default_factory=list)


class TrackSource(Protocol):
    def search_tracks(self, query: str) -> list[Track]:
        ...

    def liked_track_ids(self) -> set[str]:
        ...

    def recent_track_ids(self) -> set[str]:
        ...


def reply_template(commands: dict[str, Any], key: str, fallback: str) -> str:
    replies = commands.get("replies") or {}
    return str(replies.get(key) or fallback)


def split_song_artist(query: str, commands: dict[str, Any] | None = None) -> SongGuess:
    catalog = commands or load_commands()
    cleaned = normalize(query)
    for separator in word_list(catalog, "artist_separators"):
        needle = f" {separator} "
        padded = f" {cleaned} "
        position = padded.find(needle)
        if position < 0:
            continue
        song = padded[:position].strip()
        artist = padded[position + len(needle) :].strip()
        if song and artist:
            return SongGuess(query=cleaned, song=song, artist=artist)
    return SongGuess(query=cleaned, song=cleaned, artist="")


def name_variants(name: str) -> list[str]:
    variants = [name]
    for separator in ("(", "[", " - ", " – ", "|"):
        if separator in name:
            head = name.split(separator, 1)[0].strip()
            if head:
                variants.append(head)
    unique: list[str] = []
    for item in variants:
        normalized = normalize(item)
        if normalized and normalized not in unique:
            unique.append(normalized)
    return unique


def similarity(left: str, right: str) -> float:
    first = normalize(left)
    second = normalize(right)
    if not first or not second:
        return 0.0
    if first == second:
        return 1.0
    ratio = SequenceMatcher(None, first, second).ratio()
    shorter, longer = (first, second) if len(first) <= len(second) else (second, first)
    if len(shorter) >= 4 and f" {shorter} " in f" {longer} ":
        return max(ratio, 0.88)
    return ratio


def best_name_score(heard: str, candidate: str) -> float:
    return max((similarity(heard, variant) for variant in name_variants(candidate)), default=0.0)


def version_penalty(guess: SongGuess, track: Track) -> float:
    heard = f" {normalize(guess.song)} {normalize(guess.artist)} {normalize(guess.query)} "
    title = f" {normalize(track.name)} "
    for word in VERSION_WORDS:
        needle = f" {normalize(word)} "
        if needle in title and needle not in heard:
            return 0.22
    return 0.0


def score_track(guess: SongGuess, track: Track) -> ScoredTrack:
    song_score = best_name_score(guess.song, track.name)
    if guess.artist:
        artist_score = max(
            (best_name_score(guess.artist, artist) for artist in track.artists),
            default=0.0,
        )
        score = (0.7 * song_score) + (0.3 * artist_score)
        if artist_score < 0.55:
            score *= 0.75
    else:
        artist_score = 0.0
        score = song_score
        combined = f"{track.name} {track.artist_label}"
        score = max(score, similarity(guess.song, combined) * 0.96)
    score = max(0.0, score - version_penalty(guess, track))
    return ScoredTrack(
        track=track,
        score=score,
        song_score=song_score,
        artist_score=artist_score,
        guess=guess,
    )


def search_query(guess: SongGuess) -> str:
    if guess.artist:
        return f"track:{guess.song} artist:{guess.artist}"
    return guess.song


def load_saved_choices(path: Path | None = None) -> dict[str, str]:
    from core.song_memory import load_memory

    memory = load_memory(path)
    return {
        key: str(item.get("video_id") or item.get("url") or "")
        for key, item in (memory.get("songs") or {}).items()
    }


def save_choice(query: str, track_id: str, path: Path | None = None) -> None:
    from core.song_memory import remember_song

    remember_song(query, "", track_id, track_id, path)


def distinct_songs(ranked: list[ScoredTrack]) -> list[ScoredTrack]:
    chosen: list[ScoredTrack] = []
    seen: set[str] = set()
    for item in ranked:
        key = normalize(item.track.name) + "|" + normalize(item.track.artist_label)
        if key in seen:
            continue
        seen.add(key)
        chosen.append(item)
    return chosen


def preferred_match(
    ranked: list[ScoredTrack],
    liked_ids: set[str],
    recent_ids: set[str],
    saved_ids: set[str],
) -> ScoredTrack | None:
    preferred = [
        item
        for item in distinct_songs(ranked)
        if item.score >= GOOD_SCORE
        and (
            item.track.id in liked_ids
            or item.track.id in recent_ids
            or item.track.id in saved_ids
        )
    ]
    if len(preferred) == 1:
        return preferred[0]
    return None


def decide_from_ranked(
    ranked: list[ScoredTrack],
    guesses: list[SongGuess],
    commands: dict[str, Any],
    liked_ids: set[str] | None = None,
    recent_ids: set[str] | None = None,
    saved_ids: set[str] | None = None,
    reject_artist: str = "",
) -> SongDecision:
    liked = liked_ids or set()
    recent = recent_ids or set()
    saved = saved_ids or set()
    songs = distinct_songs(ranked)
    if not songs or songs[0].score < ASK_SCORE:
        return SongDecision(
            action="not_found",
            reply=reply_template(commands, "not_found", "Sorry sir, yeh gaana nahi mila"),
            reason="no close Spotify match",
            guesses=guesses,
            ranked=ranked,
        )

    named_artist = next((guess.artist for guess in guesses if guess.artist), "")
    if named_artist:
        best = songs[0]
        return SongDecision(
            action="play",
            track=best.track,
            options=[item.track for item in songs],
            reason="named artist",
            guesses=guesses,
            ranked=ranked,
        )

    rejected = normalize(reject_artist)
    if rejected:
        kept = [
            item
            for item in songs
            if not any(similarity(rejected, normalize(artist)) >= 0.80 for artist in item.track.artists)
        ]
        if kept:
            songs = kept
        else:
            return SongDecision(
                action="ask_choice",
                track=None,
                options=[],
                reply="Kaunsa artist, sir? Doosra artist ka naam bolo.",
                reason="rejected artist is not offered first",
                guesses=guesses,
                ranked=ranked,
            )

    options = [item.track for item in songs[:2]]
    if len(options) == 1:
        only = options[0]
        reply = reply_template(
            commands,
            "which_artist_one",
            "Kaunsa artist, sir? {song} by {artist}? Ya doosra artist ka naam bolo.",
        ).format(song=only.name, artist=only.artist_label)
    else:
        first, second = options[0], options[1]
        reply = reply_template(
            commands,
            "which_song",
            "Kaunsa, sir? Pehla {first_song} by {first_artist}, ya doosra {second_song} by {second_artist}? Ya artist ka naam bolo.",
        ).format(
            first_song=first.name,
            first_artist=first.artist_label,
            second_song=second.name,
            second_artist=second.artist_label,
        )
    return SongDecision(
        action="ask_choice",
        track=options[0],
        options=options,
        reply=reply,
        reason="unsaved song asks which artist",
        guesses=guesses,
        ranked=ranked,
    )


def saved_choice_decision(
    guesses: list[SongGuess],
    commands: dict[str, Any],
    memory: dict[str, Any] | None = None,
) -> SongDecision | None:
    from core.song_memory import close_saved_matches, load_memory, lookup_saved, track_from_saved

    if any(guess.artist for guess in guesses):
        return None
    catalog = memory if memory is not None else load_memory()
    for guess in guesses:
        query = guess.song or guess.query
        close = close_saved_matches(query, catalog)
        if close:
            options = [track_from_saved(item) for item in close]
            first, second = options[0], options[1]
            reply = reply_template(
                commands,
                "which_song",
                "Kaunsa, sir? Pehla {first_song} by {first_artist}, ya doosra {second_song} by {second_artist}? Ya artist ka naam bolo.",
            ).format(
                first_song=first.name,
                first_artist=first.artist_label,
                second_song=second.name,
                second_artist=second.artist_label,
            )
            return SongDecision(
                action="ask_choice",
                track=first,
                options=options,
                reply=reply,
                reason="two saved songs are close",
                guesses=guesses,
            )
        saved = lookup_saved(query, catalog)
        if saved is not None:
            track = track_from_saved(saved)
            return SongDecision(
                action="play",
                track=track,
                options=[track],
                reason="saved song",
                guesses=guesses,
            )
    return None


def choose_song(
    queries: list[str],
    source: TrackSource,
    commands: dict[str, Any] | None = None,
    saved_choices: dict[str, str] | None = None,
    memory: dict[str, Any] | None = None,
    reject_artist: str = "",
) -> SongDecision:
    catalog = commands or load_commands()
    guesses = [split_song_artist(query, catalog) for query in queries if normalize(query)]
    if not guesses:
        return SongDecision(
            action="not_found",
            reply=reply_template(catalog, "ask_song", "Kaunsa gaana, sir?"),
            reason="no song query",
        )

    remembered = saved_choice_decision(guesses, catalog, memory)
    if remembered is not None:
        return remembered

    best_by_id: dict[str, ScoredTrack] = {}
    for guess in guesses:
        results = list(source.search_tracks(search_query(guess)))
        if guess.artist:
            results.extend(source.search_tracks(guess.query))
        for track in results:
            scored = score_track(guess, track)
            current = best_by_id.get(track.id)
            if current is None or scored.score > current.score:
                best_by_id[track.id] = scored

    ranked = sorted(best_by_id.values(), key=lambda item: item.score, reverse=True)
    return decide_from_ranked(
        ranked,
        guesses,
        catalog,
        liked_ids=set(),
        recent_ids=set(),
        saved_ids=set(),
        reject_artist=reject_artist,
    )


def phrase_hit(text: str, phrases: list[str]) -> bool:
    normalized = normalize(text)
    return any(contains_phrase(normalized, normalize(phrase)) for phrase in phrases)


def choice_answer_words(commands: dict[str, Any] | None = None) -> set[str]:
    catalog = commands or load_commands()
    words = set(word_list(catalog, "choice_first"))
    words.update(word_list(catalog, "choice_second"))
    words.update(word_list(catalog, "choice_cancel"))
    words.update({"wala", "wali", "one", "two"})
    return words


def interpret_answer(
    transcripts: list[str],
    decision: SongDecision,
    commands: dict[str, Any] | None = None,
) -> str | Track | None:
    """Return yes, no, cancel, a chosen track, or None if the answer is unclear."""
    catalog = commands or load_commands()
    texts = [normalize(item) for item in transcripts if normalize(item)]
    if not texts:
        return None

    if decision.action == "ask_choice" and decision.options:
        options = decision.options[:2]
        for text in texts:
            if phrase_hit(text, word_list(catalog, "choice_cancel")):
                return "cancel"
        first_hit = any(phrase_hit(text, word_list(catalog, "choice_first")) for text in texts)
        second_hit = any(phrase_hit(text, word_list(catalog, "choice_second")) for text in texts)
        if first_hit and not second_hit:
            return options[0]
        if second_hit and not first_hit and len(options) > 1:
            return options[1]
        for text in texts:
            artist_hits = [
                track
                for track in options
                if any(contains_phrase(text, normalize(artist)) for artist in track.artists if normalize(artist))
            ]
            if len(artist_hits) == 1:
                return artist_hits[0]
            close_hits = [
                track
                for track in options
                if any(similarity(text, normalize(artist)) >= 0.80 for artist in track.artists if normalize(artist))
            ]
            if len(close_hits) == 1:
                return close_hits[0]
            name_hits = [
                track
                for track in options
                if contains_phrase(text, normalize(track.name))
            ]
            if len(name_hits) == 1 and len(options) == 1:
                return name_hits[0]
        unclear = {"maybe", "later", "maybe later", "pata nahi", "samajh nahi", "kya", "hmm", "huh"}
        answer_words = choice_answer_words(catalog)
        for text in texts:
            if (
                text
                and text not in unclear
                and text not in answer_words
                and not phrase_hit(text, word_list(catalog, "confirm_yes"))
            ):
                return f"artist:{text}"
        return None

    for text in texts:
        if phrase_hit(text, word_list(catalog, "confirm_no")):
            return "no"
        if phrase_hit(text, word_list(catalog, "confirm_yes")):
            return "yes"
    return None


def artist_confirmed(track: Track, artist: str) -> bool:
    heard = normalize(artist)
    if not heard:
        return False
    return any(best_name_score(heard, name) >= 0.55 or similarity(heard, name) >= 0.55 for name in track.artists)
