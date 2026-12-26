"""Step 6 play test: YouTube by default, Spotify Web API only if config turns it on."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from core.config import ensure_local_config
from core.intent import load_commands, log_route, play_song_queries, route_alternatives, route_text
from core.song_match import Track, choose_song
from core.speech_to_text import LANGUAGES, transcribe_wav
from mic_test import amplify_pcm, list_devices, record_seconds, save_wav
from skills.spotify import SpotifyClient, SpotifyError, use_web_api
from skills.youtube import YouTubeError, YouTubeVideo, choose_video, score_video

OUTPUT_PATH = Path(__file__).resolve().parent / "recordings" / "spotify_test.wav"
CASES_PATH = Path(__file__).resolve().parent / "spotify_cases.json"
DEFAULT_SECONDS = 6
EXPERIMENT_SONGS = (
    ("Tum Hi Ho", "Arijit Singh"),
    ("Kesariya", "Arijit Singh"),
    ("Blinding Lights", "The Weeknd"),
    ("Shape of You", "Ed Sheeran"),
    ("Believer", "Imagine Dragons"),
)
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


def print_video(song: str, artist: str, result: dict[str, Any]) -> None:
    label = song if not artist else f"{song} by {artist}"
    print(f"Song: {label}")
    print(f"Chosen video: {result.get('title')}")
    print(f"Channel: {result.get('channel')}")
    print(f"Watch URL: {result.get('url')}")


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

    print("Checking YouTube video scoring...")
    official = YouTubeVideo("aaa", "Tum Hi Ho | Arijit Singh | Official Video", "T-Series")
    lyrics = YouTubeVideo("bbb", "Tum Hi Ho Lyrics | Arijit Singh", "Lyrics World")
    official.score = score_video(official, "tum hi ho", "arijit singh", 1)
    lyrics.score = score_video(lyrics, "tum hi ho", "arijit singh", 0)
    if official.score > lyrics.score:
        print("  PASS: official song video ranks above a lyrics video")
    else:
        failed += 1
        print(f"  FAIL: official {official.score:.2f} <= lyrics {lyrics.score:.2f}")

    if failed:
        print(f"FAIL: {failed} check(s) failed.")
        return 1
    print("PASS: every automated check matched.")
    return 0


def connect_client() -> SpotifyClient:
    settings = ensure_local_config()
    client = SpotifyClient(settings)
    if use_web_api(settings):
        print("Spotify Web API is on in config.json.")
        client.connect()
    else:
        print("Spotify Web API is off. Play opens a YouTube watch URL in the default browser.")
        print("No Spotify or Google password is requested or stored.")
    return client


def play_song(client: SpotifyClient, query: str, open_browser: bool) -> int:
    print(f"Play query: {query}")
    try:
        result = client.play_query(query, open_browser=open_browser)
    except (SpotifyError, YouTubeError) as error:
        speak_or_print("Sorry sir, yeh gaana nahi mila")
        print(f"FAIL: {error}")
        return 1
    print_video(query, "", result)
    if result.get("opened"):
        print("Opened the watch URL in the default browser.")
    return 0


def run_experiment(open_browser: bool) -> int:
    client = connect_client()
    print("Step 6 experiment: choose a YouTube video for the same 5 songs.")
    chosen = 0
    rows: list[tuple[str, str, dict[str, Any] | None, str]] = []
    for index, (song, artist) in enumerate(EXPERIMENT_SONGS, start=1):
        query = f"{song} by {artist}"
        print()
        print(f"{index}/5 {query}")
        try:
            result = client.play_query(query, open_browser=open_browser)
        except (SpotifyError, YouTubeError) as error:
            print(f"  FAIL: {error}")
            rows.append((song, artist, None, str(error)))
            continue
        print_video(song, artist, result)
        chosen += 1
        rows.append((song, artist, result, ""))

    print()
    print("Experiment results:")
    for song, artist, result, error in rows:
        if result is None:
            print(f"  NONE: {song} by {artist} | {error}")
            continue
        print(f"  CHOSEN: {song} by {artist}")
        print(f"    video: {result.get('title')}")
        print(f"    channel: {result.get('channel')}")
        print(f"    url: {result.get('url')}")
    print(f"Videos chosen: {chosen}/5")
    return 0 if chosen == 5 else 1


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
        client.control(str(result.intent))
        print(f"Sent media key: {result.intent}")
        return 0
    if result.intent != "play":
        if result.reply:
            print(f"Reply: {result.reply}")
        return 0
    query = best_query(play_song_queries(result, commands))
    print(f"Song query: {query or '(none)'}")
    if not play:
        video = choose_video(query)
        print(f"Chosen video: {video.title}")
        print(f"Channel: {video.channel}")
        print(f"Watch URL: {video.watch_url}")
        return 0
    return play_song(connect_client(), query, open_browser=True)


def test_microphone(seconds: float) -> int:
    if sys.platform != "win32":
        print("This play test is for Windows.")
        return 1
    inputs, _outputs = list_devices()
    if inputs < 1:
        print("FAIL: No microphone was found. Plug in or enable a mic, then run this test again.")
        return 1

    client = connect_client()
    print("Reaper Step 6: play a song on YouTube")
    print("Speak one command after the prompt. Try:")
    for phrase in TEST_PHRASES:
        print(f"  {phrase}")
    print("Pause, resume, next, and previous use Windows media keys.")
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
                print()
                continue
            if routed.intent != "play":
                speak_or_print("Sorry sir, yeh abhi nahi aata")
                print()
                continue
            query = best_query(play_song_queries(routed, commands))
            play_song(client, query, open_browser=True)
            print()
    except KeyboardInterrupt:
        print()
        print("Stopped.")
        return 0
    except (RuntimeError, SpotifyError, YouTubeError) as error:
        print(f"FAIL: {error}")
        return 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Test song play on YouTube.")
    parser.add_argument("--check", action="store_true", help="Run the automated checks.")
    parser.add_argument("--experiment", action="store_true", help="Choose videos for the same 5 songs.")
    parser.add_argument("--no-open", action="store_true", help="With --experiment, do not open the browser.")
    parser.add_argument("--text", help="Route one typed phrase. Add --play to open YouTube.")
    parser.add_argument("--play", action="store_true", help="With --text, play the song or send a media key.")
    parser.add_argument(
        "--seconds",
        type=float,
        default=DEFAULT_SECONDS,
        help=f"How long to record, in seconds (default: {DEFAULT_SECONDS}).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.check:
        return run_checks()
    if args.experiment:
        return run_experiment(open_browser=not args.no_open)
    if args.text:
        return test_text(args.text, play=args.play)
    if args.seconds <= 0:
        print("Recording length must be greater than 0 seconds.")
        return 1
    check_status = run_checks()
    if check_status != 0:
        return check_status
    print()
    return test_microphone(args.seconds)


if __name__ == "__main__":
    sys.exit(main())
