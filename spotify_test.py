"""Step 6 Spotify desktop search-and-play test."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from core.config import ensure_local_config
from core.intent import load_commands, log_route, play_song_queries, route_alternatives, route_text
from core.song_match import SongDecision, Track, choose_song, interpret_answer
from core.speech_to_text import LANGUAGES, transcribe_wav
from mic_test import amplify_pcm, list_devices, record_seconds, save_wav
from skills.spotify import SpotifyClient, SpotifyError, use_web_api
from skills.spotify_desktop import (
    SEARCH_OPENED_REPLY,
    title_looks_playing,
    title_matches_song,
)

OUTPUT_PATH = Path(__file__).resolve().parent / "recordings" / "spotify_test.wav"
ANSWER_PATH = Path(__file__).resolve().parent / "recordings" / "spotify_answer.wav"
CASES_PATH = Path(__file__).resolve().parent / "spotify_cases.json"
DEFAULT_SECONDS = 6
ANSWER_SECONDS = 5
EXPERIMENT_SONGS = (
    "Tum Hi Ho",
    "Kesariya",
    "Blinding Lights",
    "Shape of You",
    "Believer",
)
TEST_PHRASES = (
    "Reaper play song Liggi",
    "Reaper Liggi gaana chalao",
    "Reaper play song Hope",
    "Reaper Tum Hi Ho by Arijit Singh gaana chalao",
)
TITLE_CASES = (
    ("Spotify Free", "Tum Hi Ho", False),
    ("Spotify", "Kesariya", False),
    ("Arijit Singh - Tum Hi Ho", "Tum Hi Ho", True),
    ("The Weeknd - Blinding Lights", "Blinding Lights", True),
    ("Advertisement", "Believer", False),
)


class CatalogSpotify:
    def __init__(
        self,
        tracks: list[Track],
        liked: list[str] | None = None,
        recent: list[str] | None = None,
    ) -> None:
        self.tracks = tracks
        self.liked = set(liked or [])
        self.recent = set(recent or [])

    def search_tracks(self, query: str) -> list[Track]:
        return list(self.tracks)

    def liked_track_ids(self) -> set[str]:
        return set(self.liked)

    def recent_track_ids(self) -> set[str]:
        return set(self.recent)


def load_case_file() -> dict[str, Any]:
    with CASES_PATH.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise RuntimeError(f"Spotify cases file is not an object: {CASES_PATH}")
    return data


def catalog_tracks(data: dict[str, Any]) -> list[Track]:
    tracks = []
    for item in data.get("catalog") or []:
        tracks.append(
            Track(
                id=str(item["id"]),
                uri=str(item.get("uri") or f"spotify:track:{item['id']}"),
                name=str(item["name"]),
                artists=[str(artist) for artist in item.get("artists") or []],
            )
        )
    return tracks


def best_query(queries: list[str]) -> str:
    cleaned = [query.strip() for query in queries if query.strip()]
    if not cleaned:
        return ""
    return max(cleaned, key=len)


def speak_or_print(text: str) -> None:
    if not text:
        return
    print(f"Reply: {text}")
    try:
        from core.voice import VoiceReply

        VoiceReply().speak(text)
    except Exception as error:
        print(f"Voice reply skipped ({error}).")


def hear_answer(seconds: float) -> list[str]:
    print("Listening for your answer...")
    pcm = record_seconds(seconds)
    boosted, _gain, _original_peak, _boosted_peak = amplify_pcm(pcm)
    save_wav(ANSWER_PATH, boosted)
    results = transcribe_wav(ANSWER_PATH)
    heard: list[str] = []
    for language in LANGUAGES:
        for item in results.get(language) or []:
            text = str(item.get("transcript") or "").strip()
            if text and text not in heard:
                heard.append(text)
                print(f"  {language}: {text}")
    return heard


def report_play(result: dict[str, Any], song: str) -> int:
    title = str(result.get("title") or "")
    print(f"Spotify window title: {title or '(none)'}")
    if result.get("confirmed"):
        print(f"CONFIRMED: {song} started. Title: {title}")
        speak_or_print("Ho gaya sir!")
        return 0
    print("NOT CONFIRMED: playback did not start, or the title did not change.")
    speak_or_print(str(result.get("reply") or SEARCH_OPENED_REPLY))
    return 1


def play_query(client: SpotifyClient, query: str) -> int:
    print(f"Opening Spotify search for: {query}")
    try:
        result = client.play_query(query)
    except SpotifyError as error:
        print(f"FAIL: {error}")
        speak_or_print(SEARCH_OPENED_REPLY)
        return 1
    return report_play(result, query)


def run_checks() -> int:
    commands = load_commands()
    data = load_case_file()
    tracks = catalog_tracks(data)
    failed = 0

    print("Checking Step 5 routing still extracts play queries...")
    english = route_text("Reaper play song Liggi", commands)
    hinglish = route_text("Reaper Liggi gaana chalao", commands)
    if english.song_query != "liggi" or hinglish.song_query != "liggi":
        failed += 1
        print(f"  FAIL: play queries were {english.song_query!r} and {hinglish.song_query!r}")
    else:
        print("  PASS: English and Hinglish play commands both ask for liggi")

    print("Checking song matching cases...")
    for case in data.get("cases") or []:
        source = CatalogSpotify(
            tracks,
            liked=list(case.get("liked") or []),
            recent=list(case.get("recent") or []),
        )
        decision = choose_song(
            [str(item) for item in case.get("queries") or []],
            source,
            commands,
            saved_choices={str(key): str(value) for key, value in (case.get("saved") or {}).items()},
        )
        problems: list[str] = []
        if decision.action != case.get("action"):
            problems.append(f"action {decision.action!r} != {case.get('action')!r}")
        if case.get("track"):
            chosen = decision.track.name if decision.track is not None else ""
            if chosen != case["track"]:
                problems.append(f"track {chosen!r} != {case['track']!r}")
        status = "PASS" if not problems else "FAIL"
        print(f"  {status}: {case.get('name')}")
        if problems:
            failed += 1
            for problem in problems:
                print(f"    {problem}")

    print("Checking window-title confirmation...")
    for title, song, expected in TITLE_CASES:
        matched = title_matches_song(title, song)
        playing = title_looks_playing(title)
        ok = matched is expected
        if expected is False and title.lower() in {"spotify", "spotify free"}:
            ok = ok and not playing
        status = "PASS" if ok else "FAIL"
        print(f"  {status}: title {title!r} song {song!r} -> {matched}")
        if not ok:
            failed += 1

    if failed:
        print(f"FAIL: {failed} Spotify check(s) failed.")
        return 1
    print("PASS: every automated Spotify check matched.")
    return 0


def connect_client() -> SpotifyClient | None:
    settings = ensure_local_config()
    client = SpotifyClient(settings)
    if use_web_api(settings):
        print("Spotify Web API is on in config.json.")
        try:
            client.connect()
        except Exception as error:
            print(f"FAIL: {error}")
            return None
        return client
    print("Spotify Web API is off. Using the desktop app, search URI, and window title.")
    try:
        client.connect()
    except SpotifyError as error:
        print(f"FAIL: {error}")
        return None
    print("Spotify desktop app is open.")
    return client


def run_experiment() -> int:
    if sys.platform != "win32":
        print("This Spotify experiment is for Windows.")
        return 1
    client = connect_client()
    if client is None:
        return 1

    print("Step 6 experiment: play 5 songs through the Spotify desktop app.")
    print("A song counts as played only if the Spotify window title confirms it.")
    played = 0
    results: list[tuple[str, bool, str]] = []
    for index, song in enumerate(EXPERIMENT_SONGS, start=1):
        print()
        print(f"{index}/5 {song}")
        try:
            outcome = client.play_query(song)
        except SpotifyError as error:
            print(f"  FAIL: {error}")
            results.append((song, False, ""))
            continue
        title = str(outcome.get("title") or "")
        confirmed = bool(outcome.get("confirmed"))
        print(f"  title: {title or '(none)'}")
        print(f"  played: {'yes' if confirmed else 'no'}")
        if confirmed:
            played += 1
        else:
            print(f"  reply: {SEARCH_OPENED_REPLY}")
        results.append((song, confirmed, title))

    print()
    print("Experiment results:")
    for song, confirmed, title in results:
        mark = "PLAYED" if confirmed else "NOT PLAYED"
        print(f"  {mark}: {song} | title={title or '(none)'}")
    print(f"Played correctly: {played}/5")
    return 0 if played == 5 else 1


def test_text(text: str, play: bool) -> int:
    commands = load_commands()
    result = route_text(text, commands)
    log_route(result)
    print(f"Heard: {result.transcript}")
    print(f"Intent: {result.intent}")
    if result.ignored:
        print("Ignored: wake word was not heard.")
        return 0
    if result.intent in {"pause", "resume", "next", "previous"}:
        if not play:
            print(f"Would send the Windows media key for {result.intent}.")
            return 0
        client = connect_client()
        if client is None:
            return 1
        client.control(result.intent)
        print(f"Sent media key: {result.intent}")
        print(f"Spotify window title: {client.currently_playing_name() or '(idle or unknown)'}")
        return 0
    if result.intent != "play":
        if result.reply:
            print(f"Reply: {result.reply}")
        return 0
    queries = play_song_queries(result, commands)
    query = best_query(queries)
    print(f"Song query: {query or '(none)'}")
    if not play:
        return 0
    client = connect_client()
    if client is None:
        return 1
    return play_query(client, query)


def test_microphone(seconds: float, confirm_seconds: float) -> int:
    if sys.platform != "win32":
        print("This Spotify test is for Windows.")
        return 1
    inputs, _outputs = list_devices()
    if inputs < 1:
        print("FAIL: No microphone was found. Plug in or enable a mic, then run this test again.")
        return 1

    client = connect_client()
    if client is None:
        return 1

    print("Reaper Step 6: Spotify desktop search and play")
    print("Open the Spotify desktop app and sign in. Premium is not required.")
    print("Speak one command after the prompt. Try:")
    for phrase in TEST_PHRASES:
        print(f"  {phrase}")
    print("Pause, resume, next, and previous use Windows media keys.")
    print("Reaper says a song started only after the Spotify window title confirms it.")
    print("Press Ctrl+C to stop.")
    print()

    commands = load_commands()
    try:
        while True:
            try:
                input("Press Enter, then say one command...")
            except EOFError:
                print("No keyboard input was available, so recording will start now.")
            print("Recording... speak now.")
            pcm = record_seconds(seconds)
            boosted, _gain, original_peak, _boosted_peak = amplify_pcm(pcm)
            save_wav(OUTPUT_PATH, boosted)
            print(f"Original peak level: {original_peak} / 32767")
            results = transcribe_wav(OUTPUT_PATH)
            routed = route_alternatives(results, commands)
            log_route(routed)
            print(f"Heard: {routed.transcript or '(nothing)'}")
            if routed.alternatives:
                print("Alternatives: " + " | ".join(routed.alternatives))
            if routed.ignored:
                print("Ignored: wake word was not heard.")
                print()
                continue
            if routed.intent == "stop":
                print("Stopping Reaper.")
                return 0
            if routed.needs_song:
                speak_or_print(routed.reply or "Kaunsa gaana, sir?")
                print()
                continue
            if routed.intent in {"pause", "resume", "next", "previous"}:
                client.control(str(routed.intent))
                print(f"Sent media key: {routed.intent}")
                print(f"Spotify window title: {client.currently_playing_name() or '(idle or unknown)'}")
                print()
                continue
            if routed.intent != "play":
                speak_or_print("Sorry sir, yeh abhi nahi aata")
                print()
                continue
            query = best_query(play_song_queries(routed, commands))
            play_query(client, query)
            print()
    except KeyboardInterrupt:
        print()
        print("Stopped. PASS if the requested song played in the Spotify desktop app.")
        return 0
    except (RuntimeError, SpotifyError) as error:
        print(f"FAIL: {error}")
        return 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Test Spotify desktop search and play.")
    parser.add_argument("--check", action="store_true", help="Run the automated matching cases.")
    parser.add_argument("--experiment", action="store_true", help="Play 5 test songs and count title confirmations.")
    parser.add_argument("--text", help="Route one typed phrase. Add --play to use Spotify.")
    parser.add_argument("--play", action="store_true", help="With --text, search or send a media key.")
    parser.add_argument(
        "--seconds",
        type=float,
        default=DEFAULT_SECONDS,
        help=f"How long to record, in seconds (default: {DEFAULT_SECONDS}).",
    )
    parser.add_argument(
        "--answer-seconds",
        type=float,
        default=ANSWER_SECONDS,
        help=f"How long to listen for haan or nahi (default: {ANSWER_SECONDS}).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.check:
        return run_checks()
    if args.experiment:
        return run_experiment()
    if args.text:
        return test_text(args.text, play=args.play)
    if args.seconds <= 0 or args.answer_seconds <= 0:
        print("Recording length must be greater than 0 seconds.")
        return 1
    check_status = run_checks()
    if check_status != 0:
        return check_status
    print()
    return test_microphone(args.seconds, args.answer_seconds)


if __name__ == "__main__":
    sys.exit(main())
