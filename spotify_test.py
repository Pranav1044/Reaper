"""Step 6 Spotify search-and-play test."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from core.config import CONFIG_PATH, ensure_local_config, save_config
from core.intent import load_commands, log_route, play_song_queries, route_alternatives, route_text
from core.song_match import (
    SongDecision,
    Track,
    choose_song,
    interpret_answer,
    save_choice,
)
from core.speech_to_text import LANGUAGES, transcribe_wav
from mic_test import amplify_pcm, list_devices, record_seconds, save_wav
from skills.spotify import SpotifyClient, SpotifyError

OUTPUT_PATH = Path(__file__).resolve().parent / "recordings" / "spotify_test.wav"
ANSWER_PATH = Path(__file__).resolve().parent / "recordings" / "spotify_answer.wav"
CASES_PATH = Path(__file__).resolve().parent / "spotify_cases.json"
DEFAULT_SECONDS = 6
ANSWER_SECONDS = 5
TEST_PHRASES = (
    "Reaper play song Liggi",
    "Reaper Liggi gaana chalao",
    "Reaper play song Hope",
    "Reaper Tum Hi Ho by Arijit Singh gaana chalao",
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


def print_decision(decision: SongDecision) -> None:
    print(f"Match: {decision.action}")
    if decision.reason:
        print(f"Reason: {decision.reason}")
    if decision.guesses:
        shown = []
        for guess in decision.guesses:
            label = guess.song if not guess.artist else f"{guess.song} by {guess.artist}"
            shown.append(label)
        print("Song guesses: " + " | ".join(shown))
    if decision.ranked:
        print("Top Spotify matches:")
        for item in decision.ranked[:5]:
            print(f"  {item.score:.2f}  {item.track.name} by {item.track.artist_label}")
    if decision.track is not None:
        print(f"Chosen: {decision.track.name} by {decision.track.artist_label}")
    if decision.reply:
        print(f"Reply: {decision.reply}")


def speak_or_print(text: str) -> None:
    if not text:
        return
    print(f"Reply: {text}")
    try:
        from core.voice import VoiceReply

        VoiceReply().speak(text)
    except Exception as error:
        print(f"Voice reply skipped ({error}).")


def require_spotify_keys(settings: dict[str, Any]) -> dict[str, Any] | None:
    client_id = str(settings.get("spotify_client_id") or "").strip()
    client_secret = str(settings.get("spotify_client_secret") or "").strip()
    if client_id and client_secret:
        return settings

    print("Spotify client ID or secret is missing.")
    print(f"Paste them into this file: {CONFIG_PATH}")
    print('Use the lines "spotify_client_id" and "spotify_client_secret".')
    print("Create an app at https://developer.spotify.com/dashboard")
    print("Add this redirect URI: http://127.0.0.1:8888/callback")
    print("The Spotify app owner needs Premium. config.json is gitignored.")
    try:
        if not client_id:
            client_id = input("Spotify client ID: ").strip()
        if not client_secret:
            client_secret = input("Spotify client secret: ").strip()
    except EOFError:
        client_id = client_id
        client_secret = client_secret
    if not client_id or not client_secret:
        print("FAIL: Spotify client ID and secret are required.")
        return None

    settings = ensure_local_config()
    settings["spotify_client_id"] = client_id
    settings["spotify_client_secret"] = client_secret
    save_config(settings)
    print(f"Saved the Spotify app keys in {CONFIG_PATH}")
    return settings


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


def next_candidate(decision: SongDecision, current: Track | None) -> Track | None:
    seen = current.id if current is not None else ""
    for item in decision.ranked:
        if item.track.id != seen:
            return item.track
    for track in decision.options:
        if track.id != seen:
            return track
    return None


def play_choice(
    client: SpotifyClient,
    decision: SongDecision,
    track: Track,
    query: str,
    confirm_seconds: float,
    listen_for_correction: bool,
) -> int:
    speak_or_print("Ji sir, abhi chalati hoon!")
    try:
        how = client.play_track(track)
    except SpotifyError as error:
        speak_or_print("Sorry sir, yeh gaana nahi mila")
        print(f"FAIL: {error}")
        return 1

    playing = client.currently_playing_name()
    print(f"Started {track.name} by {track.artist_label} via {how}.")
    if playing:
        print(f"Spotify reports: {playing}")
    if how == "app":
        print("Spotify opened the song in the desktop app. Autoplay is not guaranteed.")
    print("PASS if that song is playing in the Spotify desktop app.")

    if not listen_for_correction:
        return 0

    print('If this is the wrong song, say "nahi" or "wrong song".')
    try:
        heard = hear_answer(confirm_seconds)
    except RuntimeError as error:
        print(f"Could not listen for a correction: {error}")
        return 0
    answer = interpret_answer(heard, SongDecision(action="ask_confirm", track=track))
    if answer != "no":
        save_choice(query, track.id)
        return 0

    replacement = next_candidate(decision, track)
    if replacement is None:
        speak_or_print("Sorry sir, yeh gaana nahi mila")
        print("No other candidate was available.")
        return 1
    print(f"Trying the next candidate: {replacement.name} by {replacement.artist_label}")
    save_choice(query, replacement.id)
    return play_choice(client, decision, replacement, query, confirm_seconds, False)


def resolve_decision(
    client: SpotifyClient,
    decision: SongDecision,
    query: str,
    confirm_seconds: float,
    listen: bool,
) -> int:
    print_decision(decision)
    if decision.action == "not_found" or decision.track is None and decision.action != "ask_choice":
        speak_or_print(decision.reply or "Sorry sir, yeh gaana nahi mila")
        print("FAIL: the requested song was not found.")
        return 1

    chosen = decision.track
    if decision.action in {"ask_confirm", "ask_choice"}:
        speak_or_print(decision.reply)
        if not listen:
            print("Stopped before playback because the match needs a spoken answer.")
            return 0
        heard = hear_answer(confirm_seconds)
        answer = interpret_answer(heard, decision)
        if answer == "no" or answer is None:
            if decision.action == "ask_confirm":
                replacement = next_candidate(decision, decision.track)
                if answer == "no" and replacement is not None:
                    chosen = replacement
                else:
                    print("No song was played.")
                    return 1
            else:
                print("No song was played.")
                return 1
        elif answer == "yes":
            chosen = decision.track
        elif isinstance(answer, Track):
            chosen = answer
        else:
            print("No song was played.")
            return 1

    if chosen is None:
        print("FAIL: no song was chosen.")
        return 1
    return play_choice(client, decision, chosen, query, confirm_seconds, listen)


def handle_play(
    client: SpotifyClient,
    queries: list[str],
    confirm_seconds: float,
    listen: bool,
) -> int:
    if not queries:
        speak_or_print("Kaunsa gaana, sir?")
        return 0
    print("Searching Spotify with every song query:")
    for query in queries:
        print(f"  {query}")
    decision = choose_song(queries, client)
    return resolve_decision(client, decision, queries[0], confirm_seconds, listen)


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
        if case.get("artist") and decision.track is not None:
            if case["artist"] not in decision.track.artists:
                problems.append(f"artist {decision.track.artists!r} does not include {case['artist']!r}")
        if case.get("tracks"):
            names = [track.name for track in decision.options]
            for name in case["tracks"]:
                if name not in names:
                    problems.append(f"missing choice {name!r} in {names!r}")
        status = "PASS" if not problems else "FAIL"
        print(f"  {status}: {case.get('name')}")
        if problems:
            failed += 1
            print_decision(decision)
            for problem in problems:
                print(f"    {problem}")

    print("Checking spoken answers...")
    catalog = {track.name: track for track in tracks}
    for case in data.get("answers") or []:
        if case.get("action") == "ask_choice":
            options = [
                Track(
                    id=str(item["name"]),
                    uri=f"spotify:track:{item['name']}",
                    name=str(item["name"]),
                    artists=[str(artist) for artist in item.get("artists") or []],
                )
                for item in case.get("options") or []
            ]
            decision = SongDecision(action="ask_choice", track=options[0], options=options)
        else:
            track = catalog.get(str(case.get("track"))) or Track(
                id="x",
                uri="spotify:track:x",
                name=str(case.get("track") or ""),
                artists=[str(case.get("artist") or "")],
            )
            decision = SongDecision(action="ask_confirm", track=track, options=[track])
        answer = interpret_answer([str(item) for item in case.get("heard") or []], decision, commands)
        problems = []
        if "expect" in case and answer != case["expect"]:
            problems.append(f"answer {answer!r} != {case['expect']!r}")
        if case.get("expect_track"):
            name = answer.name if isinstance(answer, Track) else ""
            if name != case["expect_track"]:
                problems.append(f"track {name!r} != {case['expect_track']!r}")
        status = "PASS" if not problems else "FAIL"
        print(f"  {status}: {case.get('name')}")
        if problems:
            failed += 1
            for problem in problems:
                print(f"    {problem}")

    if failed:
        print(f"FAIL: {failed} Spotify matching check(s) failed.")
        return 1
    print("PASS: every automated Spotify matching case matched.")
    return 0


def connect_client() -> SpotifyClient | None:
    settings = ensure_local_config()
    ready = require_spotify_keys(settings)
    if ready is None:
        return None
    client = SpotifyClient(ready)
    print("Opening Spotify sign-in if needed...")
    try:
        client.connect()
    except SpotifyError as error:
        print(f"FAIL: {error}")
        return None
    print("Spotify is connected.")
    return client


def test_text(text: str, play: bool) -> int:
    commands = load_commands()
    result = route_text(text, commands)
    log_route(result)
    print(f"Heard: {result.transcript}")
    print(f"Intent: {result.intent}")
    if result.ignored:
        print("Ignored: wake word was not heard.")
        return 0
    if result.intent != "play":
        print("Step 6 only searches and plays a song. Playback controls come in Step 7.")
        if result.reply:
            print(f"Reply: {result.reply}")
        return 0
    queries = play_song_queries(result, commands)
    if not play:
        decision = choose_song(
            queries,
            CatalogSpotify(catalog_tracks(load_case_file())),
            commands,
        )
        print_decision(decision)
        return 0
    client = connect_client()
    if client is None:
        return 1
    return handle_play(client, queries, ANSWER_SECONDS, listen=False)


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

    print("Reaper Step 6: Spotify search and play")
    print("Open the Spotify desktop app. Premium is required for automatic playback.")
    print("Speak one play command after the prompt. Try:")
    for phrase in TEST_PHRASES:
        print(f"  {phrase}")
    print("If Reaper is unsure, answer haan or nahi, or pehla / doosra.")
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
            if routed.conflict:
                print("CONFLICT: alternatives matched different actions: " + ", ".join(routed.conflict))
                print()
                continue
            if routed.intent == "stop":
                print("Stopping Reaper.")
                return 0
            if routed.needs_song:
                speak_or_print(routed.reply or "Kaunsa gaana, sir?")
                print()
                continue
            if routed.intent != "play":
                speak_or_print("Sorry sir, yeh abhi nahi aata")
                print("Step 6 only searches and plays a song. Playback controls come in Step 7.")
                print()
                continue
            queries = play_song_queries(routed, commands)
            handle_play(client, queries, confirm_seconds, listen=True)
            print()
    except KeyboardInterrupt:
        print()
        print("Stopped. PASS if the requested song played in the Spotify desktop app.")
        return 0
    except (RuntimeError, SpotifyError) as error:
        print(f"FAIL: {error}")
        return 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Test Spotify search and play.")
    parser.add_argument("--check", action="store_true", help="Run the automated matching cases.")
    parser.add_argument("--text", help="Route one typed phrase. Add --play to search Spotify.")
    parser.add_argument("--play", action="store_true", help="With --text, search and play on Spotify.")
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
