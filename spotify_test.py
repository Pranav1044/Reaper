"""Step 6 play test: YouTube Music by default, Spotify only if music_service says so."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from core.config import ensure_local_config
from core.intent import load_commands, log_route, play_song_queries, route_alternatives, route_text
from core.media_session import current_session, session_label
from core.song_match import Track, choose_song
from core.speech_to_text import transcribe_wav
from mic_test import amplify_pcm, list_devices, record_seconds, save_wav
from skills.ad_watch import (
    auto_skip_enabled,
    browser_buttons,
    capture_snapshot,
    is_skip_button,
    looks_like_ad,
    replay_capture,
    start_watching,
    stop_watching,
)
from skills.spotify import SpotifyClient, SpotifyError, music_service
from skills.ytmusic import YouTubeMusicError

OUTPUT_PATH = Path(__file__).resolve().parent / "recordings" / "spotify_test.wav"
CASES_PATH = Path(__file__).resolve().parent / "spotify_cases.json"
REPLAY_PATH = Path(__file__).resolve().parent / "ad_replay_fixture.txt"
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
    "Reaper gaana chalao",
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


def print_choice(song: str, artist: str, result: dict[str, Any]) -> None:
    label = song if not artist else f"{song} by {artist}"
    print(f"Song: {label}")
    print(f"Action: {result.get('action')}")
    if result.get("reply"):
        print(f"Reply: {result.get('reply')}")
    print(f"Chosen song: {result.get('title')}")
    print(f"Artist: {result.get('artist')}")
    print(f"Video ID: {result.get('video_id') or result.get('url')}")


def run_checks() -> int:
    commands = load_commands()
    data = load_case_file()
    tracks = catalog_tracks(data)
    failed = 0
    settings = ensure_local_config()

    print("Checking music_service stays on YouTube Music...")
    if music_service(settings) != "ytmusic":
        failed += 1
        print(f"  FAIL: music_service is {music_service(settings)!r}")
    else:
        print("  PASS: music_service is ytmusic")

    print("Checking auto_skip_ads and Skip button matching...")
    if not auto_skip_enabled(settings):
        failed += 1
        print("  FAIL: auto_skip_ads is off in the default config")
    else:
        print("  PASS: auto_skip_ads is on")
    skip_cases = (
        ("Skip", True, True),
        ("Skip", False, True),
        ("Skip ad", True, False),
        ("SKIP", False, False),
        ("Next", True, False),
        ("Skip navigation", True, False),
        ("Skip ads with Premium", True, False),
    )
    for name, ad_active, expected in skip_cases:
        got = is_skip_button(name, ad_active)
        if got != expected:
            failed += 1
            print(f"  FAIL: {name!r} ad={ad_active} -> {got}, expected {expected}")
        else:
            print(f"  PASS: {name!r} ad={ad_active}")
    if not looks_like_ad("Sponsored", 50020) or not looks_like_ad("Sponsored · Brand", 50020):
        failed += 1
        print("  FAIL: a Sponsored text element was not treated as an ad")
    else:
        print("  PASS: Sponsored text is treated as an ad")
    if not looks_like_ad("Video will play after ad") or not looks_like_ad("My Ad Center", 50000):
        failed += 1
        print("  FAIL: an ad marker from the capture was missed")
    else:
        print("  PASS: Video will play after ad and My Ad Center count as an ad")
    if looks_like_ad("Skip ads with Premium") or is_skip_button("Next", control=50000):
        failed += 1
        print("  FAIL: a non-skip label was treated as Skip or an ad")
    else:
        print("  PASS: Premium upsell and Next are not treated as Skip")
    if not is_skip_button("Skip", control=50000) or is_skip_button("Skip", control=50020):
        failed += 1
        print("  FAIL: Skip must be a button named exactly Skip")
    else:
        print("  PASS: Skip is a button named exactly Skip")
    print("Replaying the ad capture evidence...")
    replay = replay_capture(REPLAY_PATH)
    if not replay["ad"] or not replay["skip"]:
        failed += 1
        print(f"  FAIL: replay ad={replay['ad']} skip={replay['skip']}")
    else:
        print("  PASS: replay detected an ad and found Skip")
    if replay["skip_on_first_ad"]:
        failed += 1
        print("  FAIL: replay treated the first ad as skippable")
    else:
        print("  PASS: the first ad had no Skip button")

    print("Checking Step 5 routing still extracts play queries...")
    english = route_text("Reaper play song Liggi", commands)
    hinglish = route_text("Reaper Liggi gaana chalao", commands)
    missing = route_text("Reaper gaana chalao", commands)
    if english.song_query != "liggi" or hinglish.song_query != "liggi":
        failed += 1
        print(f"  FAIL: play queries were {english.song_query!r} and {hinglish.song_query!r}")
    else:
        print("  PASS: English and Hinglish play commands both ask for liggi")
    if not missing.needs_song or missing.reply != "Kaunsa gaana, sir?":
        failed += 1
        print(f"  FAIL: empty play reply was {missing.reply!r}")
    else:
        print("  PASS: play with no song asks Kaunsa gaana, sir?")

    print("Checking song matching cases...")
    for case in data.get("cases") or []:
        source = CatalogSpotify(
            tracks,
            liked=[],
            recent=[],
        )
        saved_songs = case.get("saved") or {}
        memory = {"songs": {}, "last": ""}
        if isinstance(saved_songs, dict):
            for key, item in saved_songs.items():
                if isinstance(item, dict):
                    memory["songs"][str(key)] = item
        if case.get("liked"):
            print(f"  SKIP: {case.get('name')} (liked songs are off for now)")
            continue
        decision = choose_song(
            [str(item) for item in case.get("queries") or []],
            source,
            commands,
            memory=memory,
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

    if failed:
        print(f"FAIL: {failed} check(s) failed.")
        return 1
    print("PASS: every automated check matched.")
    return 0


def connect_client() -> SpotifyClient:
    settings = ensure_local_config()
    client = SpotifyClient(settings)
    service = music_service(settings)
    if service == "spotify":
        print("music_service is spotify. Spotify stays unused until you ask to switch.")
        client.connect()
    else:
        print("music_service is ytmusic. Play uses the YouTube Music desktop API.")
        print("No Spotify or Google password is requested or stored.")
        if auto_skip_enabled(settings):
            print("auto_skip_ads is on. Reaper will press YouTube's Skip button when it appears.")
        else:
            print("auto_skip_ads is off. Ads play as YouTube Music shows them.")
    return client


def play_song(client: SpotifyClient, query: str, open_browser: bool, queries: list[str] | None = None) -> int:
    print(f"Play query: {query or '(none)'}")
    if not (query or queries):
        from core.ask import ask_song_name

        answered = ask_song_name(speak=speak_or_print)
        song = str(answered.get("heard") or "").strip()
        if answered.get("action") != "song" or not song:
            print(f"No song played: {answered.get('reply') or answered.get('action')}")
            return 0
        query = song
        queries = [song]
    try:
        result = client.play_query_with_choice(
            query,
            open_browser=open_browser,
            queries=queries,
            speak=speak_or_print,
        )
    except (SpotifyError, YouTubeMusicError) as error:
        speak_or_print("Sorry sir, yeh gaana nahi mila")
        print(f"FAIL: {error}")
        return 1
    print_choice(query, "", result)
    if result.get("choice_transcripts"):
        print("Choice heard: " + " | ".join(str(item) for item in result.get("choice_transcripts") or []))
    if result.get("action") != "play":
        print(f"Song was not played: {result.get('reason') or result.get('action') or 'unknown reason'}")
        if result.get("reply"):
            speak_or_print(str(result.get("reply")))
        return 0
    if result.get("opened"):
        print("Played through the YouTube Music desktop API.")
    return 0


def run_experiment(open_browser: bool) -> int:
    client = connect_client()
    print("Step 6 experiment: choose a YouTube Music song for the same 5 songs.")
    chosen = 0
    rows: list[tuple[str, str, dict[str, Any] | None, str]] = []
    for index, (song, artist) in enumerate(EXPERIMENT_SONGS, start=1):
        query = f"{song} by {artist}"
        print()
        print(f"{index}/5 {query}")
        try:
            result = client.play_query(query, open_browser=open_browser)
        except (SpotifyError, YouTubeMusicError) as error:
            print(f"  FAIL: {error}")
            rows.append((song, artist, None, str(error)))
            continue
        print_choice(song, artist, result)
        if result.get("action") == "play" and result.get("url"):
            chosen += 1
            rows.append((song, artist, result, ""))
        else:
            rows.append((song, artist, result, str(result.get("reply") or result.get("action"))))

    print()
    print("Experiment results:")
    for song, artist, result, error in rows:
        if result is None or result.get("action") != "play":
            print(f"  NONE: {song} by {artist} | {error}")
            continue
        print(f"  CHOSEN: {song} by {artist}")
        print(f"    song: {result.get('title')}")
        print(f"    artist: {result.get('artist')}")
        print(f"    url: {result.get('url')}")
    print(f"Songs chosen: {chosen}/5")
    return 0 if chosen == 5 else 1


def wait_for_session(timeout: float = 20.0) -> dict[str, str]:
    deadline = time.time() + timeout
    last = current_session()
    while time.time() < deadline:
        last = current_session()
        if last.get("title") or last.get("status"):
            return last
        time.sleep(1)
    return last


def wait_for_status(wanted: set[str], timeout: float = 8.0) -> dict[str, str]:
    deadline = time.time() + timeout
    last = current_session()
    while time.time() < deadline:
        last = current_session()
        status = str(last.get("status") or "").lower()
        if status in wanted:
            return last
        time.sleep(0.5)
    return last


def run_controls() -> int:
    client = connect_client()
    print("Media key test with YouTube Music.")
    result = client.play_query("Believer by Imagine Dragons", open_browser=True)
    print_choice("Believer", "Imagine Dragons", result)
    if result.get("action") != "play":
        print("FAIL: could not open a YouTube Music song for the media key test.")
        return 1

    before = wait_for_session()
    print(f"Now playing: {session_label(before)}")
    if not before.get("title") and not before.get("status"):
        print("FAIL: Windows did not show a media session for YouTube Music.")
        return 1

    checks = []

    pause = client.control("pause")
    paused = pause.get("after") or wait_for_status({"paused", "stopped"})
    pause_ok = bool(pause.get("ok"))
    checks.append(("pause", pause_ok, session_label(paused)))

    resume = client.control("resume")
    resumed = resume.get("after") or wait_for_status({"playing"})
    resume_ok = bool(resume.get("ok"))
    checks.append(("resume", resume_ok, session_label(resumed)))

    nxt = client.control("next")
    after_next = nxt.get("after") or current_session()
    checks.append(("next", bool(nxt.get("ok")), session_label(after_next)))

    prev = client.control("previous")
    after_prev = prev.get("after") or current_session()
    checks.append(("previous", bool(prev.get("ok")), session_label(after_prev)))

    failed = 0
    print()
    print("Media key results:")
    for name, ok, detail in checks:
        status = "PASS" if ok else "FAIL"
        print(f"  {status}: {name} | {detail}")
        if not ok:
            failed += 1
    return 0 if failed == 0 else 1


def run_ad_buttons() -> int:
    print("Ad button diagnostic: browser window title and the button names Windows can see.")
    found = browser_buttons()
    title = str(found.get("title") or "")
    buttons = [str(name) for name in found.get("buttons") or []]
    names = [str(name) for name in found.get("names") or []]
    print(f"Window: {title or '(no YouTube Music browser window)'}")
    if buttons:
        print("Buttons: " + ", ".join(buttons))
    else:
        print("Buttons: (none)")
    skip_names = [name for name in names if "skip" in name.lower()]
    if skip_names:
        print("Skip names: " + ", ".join(skip_names))
    else:
        print("Skip names: (none)")
    if not title:
        print("FAIL: no YouTube Music browser window was visible.")
        return 1
    page_buttons = {"Play", "Pause", "Skip", "Skip ad", "Skip ads", "Previous", "Next"}
    if not any(name in page_buttons or name.lower().startswith("skip") for name in buttons + names):
        print("The browser window is visible, but no YouTube Music player button was listed.")
        return 1
    print("PASS: Windows can see YouTube Music player buttons in this browser window.")
    return 0


CAPTURE_PATH = Path(__file__).resolve().parent / "logs" / "ad_capture.log"


def run_ad_capture() -> int:
    CAPTURE_PATH.parent.mkdir(parents=True, exist_ok=True)
    print("Ad capture is running. Play songs until an ad appears, then press Ctrl+C.")
    print(f"Writing {CAPTURE_PATH}")
    try:
        while True:
            block = capture_snapshot()
            with CAPTURE_PATH.open("a", encoding="utf-8") as handle:
                handle.write(block)
            time.sleep(1.0)
    except KeyboardInterrupt:
        print()
        print(f"Stopped. Capture saved in {CAPTURE_PATH}")
        return 0


def run_ad_watch(seconds: float) -> int:
    client = connect_client()
    print("Ad watch test: play one song and watch YouTube Music for a real ad.")
    result = client.play_query("Believer by Imagine Dragons", open_browser=True)
    print_choice("Believer", "Imagine Dragons", result)
    if result.get("action") != "play":
        print("FAIL: could not open a YouTube Music song for the ad test.")
        return 1
    watcher = start_watching(speak=True)
    if watcher is None:
        print("FAIL: auto_skip_ads is off, so the ad watcher did not start.")
        return 1
    deadline = time.time() + max(seconds, 1.0)
    try:
        while time.time() < deadline:
            if watcher.ads_seen and (watcher.skips_clicked or not watcher.ad_announced):
                break
            if watcher.stop_event.is_set() and watcher.ads_seen == 0:
                break
            time.sleep(1.0)
    finally:
        stop_watching()
    print()
    print("Ad watch results:")
    print(f"  ads seen: {watcher.ads_seen}")
    print(f"  skips clicked: {watcher.skips_clicked}")
    print(f"  focus stolen: {watcher.focus_stolen}")
    print(f"  mouse moved: {watcher.mouse_moved}")
    print(f"  last check seconds: {watcher.last_poll_seconds:.2f}")
    if watcher.ads_seen < 1:
        print("FAIL: no real YouTube Music ad appeared during the watch.")
        return 1
    if watcher.focus_stolen or watcher.mouse_moved:
        print("FAIL: Skip moved the mouse or took keyboard focus.")
        return 1
    print("PASS: a real ad was seen. Skip ran only if YouTube showed its Skip button.")
    return 0


def test_text(text: str, play: bool) -> int:
    commands = load_commands()
    result = route_text(text, commands)
    log_route(result)
    print(f"Heard: {result.transcript}")
    print(f"Intent: {result.intent}")
    if result.ignored:
        print("Ignored: wake word was not heard.")
        return 0
    if result.needs_song:
        if not play:
            print("Would ask Kaunsa gaana, sir? and wait for the answer.")
            return 0
        return play_song(connect_client(), "", open_browser=True, queries=[])
    if result.intent in {"pause", "resume", "next", "previous"}:
        if not play:
            print(f"Would send the Windows media key for {result.intent}.")
            return 0
        client = connect_client()
        control = client.control(str(result.intent))
        print(f"Control: {result.intent} via {control.get('how')}")
        print(f"After: {control.get('after_label')}")
        return 0 if control.get("ok") else 1
    if result.intent == "forget_song":
        if not play:
            print("Would forget the saved song.")
            return 0
        forgotten = connect_client().forget_last(result.song_query)
        speak_or_print(str(forgotten.get("reply") or "Sir, woh gaana saved nahi tha"))
        return 0
    if result.intent == "wrong_song":
        if not play:
            print("Would clear the saved artist and ask again.")
            return 0
        play_result = connect_client().replay_after_wrong(speak=speak_or_print)
        print(f"Wrong song replay: {play_result.get('action')} {play_result.get('title')}")
        return 0
    if result.intent != "play":
        if result.reply:
            print(f"Reply: {result.reply}")
        return 0
    queries = play_song_queries(result, commands)
    query = best_query(queries)
    print(f"Song query: {query or '(none)'}")
    if not play:
        client = connect_client()
        decision = client.choose(queries or [query])
        print(f"Action: {decision.action}")
        if decision.reply:
            print(f"Reply: {decision.reply}")
        if decision.track is not None:
            print(f"Chosen song: {decision.track.name}")
            print(f"Artist: {decision.track.artist_label}")
            print(f"Video ID: {decision.track.id}")
        return 0
    return play_song(connect_client(), query, open_browser=True, queries=queries)


def test_microphone(seconds: float) -> int:
    if sys.platform != "win32":
        print("This play test is for Windows.")
        return 1
    inputs, _outputs = list_devices()
    if inputs < 1:
        print("FAIL: No microphone was found. Plug in or enable a mic, then run this test again.")
        return 1

    client = connect_client()
    print("Reaper Step 6: play a song on YouTube Music")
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
                stop_watching()
                print("Stopping Reaper.")
                return 0
            if routed.needs_song:
                play_song(client, "", open_browser=True, queries=[])
                print()
                continue
            if routed.intent in {"pause", "resume", "next", "previous"}:
                control = client.control(str(routed.intent))
                print(f"Control: {routed.intent} via {control.get('how')}")
                print(f"After: {control.get('after_label')}")
                print()
                continue
            if routed.intent == "forget_song":
                forgotten = client.forget_last(routed.song_query)
                speak_or_print(str(forgotten.get("reply") or "Sir, woh gaana saved nahi tha"))
                print()
                continue
            if routed.intent == "wrong_song":
                play_result = client.replay_after_wrong(speak=speak_or_print)
                print(f"Wrong song replay: {play_result.get('action')} {play_result.get('title')}")
                print()
                continue
            if routed.intent != "play":
                speak_or_print("Sorry sir, yeh abhi nahi aata")
                print()
                continue
            queries = play_song_queries(routed, commands)
            query = best_query(queries)
            play_song(client, query, open_browser=True, queries=queries)
            print()
    except KeyboardInterrupt:
        print()
        stop_watching()
        print("Stopped.")
        return 0
    except (RuntimeError, SpotifyError, YouTubeMusicError) as error:
        print(f"FAIL: {error}")
        return 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Test song play on YouTube Music.")
    parser.add_argument("--check", action="store_true", help="Run the automated checks.")
    parser.add_argument("--verbose", action="store_true", help="Print every automated check.")
    parser.add_argument("--experiment", action="store_true", help="Choose songs for the same 5 songs.")
    parser.add_argument("--controls", action="store_true", help="Test media keys with YouTube Music.")
    parser.add_argument("--ads", action="store_true", help="Play one song and watch for a real YouTube Music ad.")
    parser.add_argument("--ad-seconds", type=float, default=180.0, help="How long --ads watches for an ad.")
    parser.add_argument(
        "--ad-buttons",
        action="store_true",
        help="List the browser window title and button names Windows can see.",
    )
    parser.add_argument(
        "--ad-capture",
        action="store_true",
        help="Log the media session and YouTube Music page elements until Ctrl+C.",
    )
    parser.add_argument("--no-open", action="store_true", help="Kept for older commands. Play still uses the desktop API.")
    parser.add_argument("--text", help="Route one typed phrase. Add --play to open YouTube Music.")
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
        from core.check_output import quiet_checks

        with quiet_checks(args.verbose):
            return run_checks()
    if args.experiment:
        return run_experiment(open_browser=not args.no_open)
    if args.controls:
        return run_controls()
    if args.ads:
        return run_ad_watch(args.ad_seconds)
    if args.ad_buttons:
        return run_ad_buttons()
    if args.ad_capture:
        return run_ad_capture()
    if args.text:
        return test_text(args.text, play=args.play)
    if args.seconds <= 0:
        print("Recording length must be greater than 0 seconds.")
        return 1
    from core.check_output import quiet_checks

    with quiet_checks(args.verbose):
        check_status = run_checks()
    if check_status != 0:
        return check_status
    print()
    return test_microphone(args.seconds)


if __name__ == "__main__":
    sys.exit(main())
