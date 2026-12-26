"""Step 5 intent-routing test for English and Hinglish commands."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from core.intent import RoutedCommand, load_commands, log_route, route_alternatives, route_text
from core.speech_to_text import transcribe_wav
from mic_test import amplify_pcm, list_devices, record_seconds, save_wav

OUTPUT_PATH = Path(__file__).resolve().parent / "recordings" / "intent_test.wav"
DEFAULT_SECONDS = 6
PAIR_CHECKS = (
    ("play", "Reaper play song Liggi", "Reaper Liggi gaana chalao"),
    ("pause", "Reaper pause the song", "Reaper gaana roko"),
    ("resume", "Reaper resume", "Reaper gaana wapas chalao"),
    ("next", "Reaper next song", "Reaper agla gaana"),
    ("previous", "Reaper previous song", "Reaper pichla gaana"),
    ("stop", "Reaper stop", "Reaper band ho jao"),
)
TEST_PHRASES = tuple(phrase for _intent, english, hinglish in PAIR_CHECKS for phrase in (english, hinglish))


def print_route(result: RoutedCommand) -> None:
    print(f"Heard: {result.transcript or '(nothing)'}")
    if result.alternatives:
        print("Alternatives: " + " | ".join(result.alternatives))
    if result.conflict:
        print("CONFLICT: alternatives matched different actions: " + ", ".join(result.conflict))
        print("No action was chosen.")
        return
    if not result.matched:
        print("Intent: none")
        print("No matching command phrase was found.")
        return
    print(f"Intent: {result.intent}")
    print(f"Action: {result.action}")
    print(f"Matched phrase: {result.phrase}")
    if result.intent == "play":
        print(f"Song query: {result.song_query or '(none)'}")
    print(f"Wake word heard: {'yes' if result.wake_word_heard else 'no'}")


def run_pair_checks() -> int:
    commands = load_commands()
    failed = 0
    print("Checking that English and Hinglish phrases reach the same action...")
    for intent, english, hinglish in PAIR_CHECKS:
        english_route = route_text(english, commands)
        hinglish_route = route_text(hinglish, commands)
        same = (
            english_route.intent == intent
            and hinglish_route.intent == intent
            and english_route.action == hinglish_route.action
        )
        status = "PASS" if same else "FAIL"
        print(f"  {status}: {english!r} and {hinglish!r} -> {intent}")
        if not same:
            failed += 1
            print(f"    English routed to {english_route.intent}, Hinglish routed to {hinglish_route.intent}")
    if failed:
        print(f"FAIL: {failed} phrase pair(s) did not reach the same action.")
        return 1
    print("PASS: every English and Hinglish pair reached the same action.")
    return 0


def test_text(text: str) -> int:
    result = route_text(text)
    log_route(result)
    print_route(result)
    return 0 if result.matched else 1


def test_microphone(seconds: float) -> int:
    if sys.platform != "win32":
        print("This intent-routing test is for Windows.")
        return 1

    inputs, _outputs = list_devices()
    if inputs < 1:
        print("FAIL: No microphone was found. Plug in or enable a mic, then run this test again.")
        return 1

    print("Reaper Step 5: intent-routing test")
    print("Speak one command after the prompt. Try these pairs:")
    for intent, english, hinglish in PAIR_CHECKS:
        print(f"  {intent}: {english}  |  {hinglish}")
    print("English and Hinglish should print the same intent.")
    print("This step only routes the command. It does not play Spotify.")
    print("Press Ctrl+C to stop.")
    print()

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
            result = route_alternatives(results)
            log_route(result)
            print_route(result)
            print()
    except KeyboardInterrupt:
        print()
        print("Stopped. PASS if each English and Hinglish pair printed the same intent.")
        return 0
    except RuntimeError as error:
        print(f"FAIL: {error}")
        return 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Test English and Hinglish intent routing.")
    parser.add_argument("--text", help="Route one typed phrase instead of using the microphone.")
    parser.add_argument("--check", action="store_true", help="Check the built-in English and Hinglish pairs.")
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
        return run_pair_checks()
    if args.text:
        return test_text(args.text)
    if args.seconds <= 0:
        print("Recording length must be greater than 0 seconds.")
        return 1
    pair_status = run_pair_checks()
    if pair_status != 0:
        return pair_status
    print()
    return test_microphone(args.seconds)


if __name__ == "__main__":
    sys.exit(main())
