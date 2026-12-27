"""Step 5 intent-routing test for English and Hinglish commands."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from core.intent import RoutedCommand, load_commands, log_route, route_alternatives, route_text
from core.speech_to_text import LANGUAGES, transcribe_wav
from mic_test import amplify_pcm, list_devices, record_seconds, save_wav

OUTPUT_PATH = Path(__file__).resolve().parent / "recordings" / "intent_test.wav"
CASES_PATH = Path(__file__).resolve().parent / "intent_cases.json"
DEFAULT_SECONDS = 6
PAIR_CHECKS = (
    ("play", "Reaper play song Liggi", "Reaper Liggi gaana chalao"),
    ("pause", "Reaper pause the song", "Reaper gaana roko"),
    ("resume", "Reaper resume", "Reaper gaana wapas chalao"),
    ("next", "Reaper next song", "Reaper agla gaana"),
    ("previous", "Reaper previous song", "Reaper pichla gaana"),
    ("stop", "Reaper stop", "Reaper band ho jao"),
    ("volume_up", "Reaper volume up", "Reaper awaaz badhao"),
    ("volume_down", "Reaper volume down", "Reaper awaaz kam karo"),
    ("mute", "Reaper mute", "Reaper awaaz band karo"),
    ("unmute", "Reaper unmute", "Reaper awaaz chalu karo"),
    ("volume_full", "Reaper full volume", "Reaper awaaz puri"),
    ("volume_set", "Reaper volume 50", "Reaper awaaz 50%"),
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
    if result.ignored:
        print("Intent: ignored")
        print("Ignored: wake word was not heard.")
        return
    if not result.matched and result.intent != "unsupported":
        print("Intent: none")
        print("No matching command phrase was found.")
        return
    print(f"Intent: {result.intent}")
    print(f"Action: {result.action}")
    print(f"Matched phrase: {result.phrase}")
    if result.intent == "play":
        print(f"Song query: {result.song_query or '(none)'}")
    if result.reply:
        print(f"Reply: {result.reply}")
    print(f"Wake word heard: {'yes' if result.wake_word_heard else 'no'}")


def load_cases() -> list[dict]:
    with CASES_PATH.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, list):
        raise RuntimeError(f"Intent cases file is not a list: {CASES_PATH}")
    return data


def case_results(alternatives: list[str]) -> dict[str, list[dict[str, str]]]:
    results: dict[str, list[dict[str, str]]] = {language: [] for language in LANGUAGES}
    for text in alternatives:
        language = "hi-IN" if any("\u0900" <= char <= "\u097f" for char in text) else "en-IN"
        results[language].append({"transcript": text})
    return results


def case_label(case: dict) -> str:
    if case.get("text"):
        return str(case["text"])
    alternatives = case.get("alternatives") or []
    return " | ".join(str(item) for item in alternatives)


def route_case(case: dict, commands: dict) -> RoutedCommand:
    if case.get("alternatives"):
        return route_alternatives(case_results([str(item) for item in case["alternatives"]]), commands)
    return route_text(str(case["text"]), commands)


def case_matches(result: RoutedCommand, case: dict) -> list[str]:
    problems: list[str] = []
    expected_intent = case.get("intent")
    if result.intent != expected_intent:
        problems.append(f"intent {result.intent!r} != {expected_intent!r}")
    if "song_query" in case and result.song_query != case["song_query"]:
        problems.append(f"song query {result.song_query!r} != {case['song_query']!r}")
    if "reply" in case and result.reply != case["reply"]:
        problems.append(f"reply {result.reply!r} != {case['reply']!r}")
    if "ignored" in case and result.ignored != bool(case["ignored"]):
        problems.append(f"ignored {result.ignored!r} != {bool(case['ignored'])!r}")
    return problems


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

    print("Checking automated routing cases...")
    for case in load_cases():
        result = route_case(case, commands)
        problems = case_matches(result, case)
        status = "PASS" if not problems else "FAIL"
        print(f"  {status}: {case_label(case)!r} -> {result.intent}")
        if problems:
            failed += 1
            for problem in problems:
                print(f"    {problem}")
    if failed:
        print(f"FAIL: {failed} routing check(s) failed.")
        return 1
    print("PASS: every automated routing case matched.")
    return 0


def test_text(text: str) -> int:
    result = route_text(text)
    log_route(result)
    print_route(result)
    if result.ignored or result.intent == "unsupported" or result.needs_song:
        return 0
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
    parser.add_argument("--verbose", action="store_true", help="Print every automated check.")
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
            return run_pair_checks()
    if args.text:
        return test_text(args.text)
    if args.seconds <= 0:
        print("Recording length must be greater than 0 seconds.")
        return 1
    from core.check_output import quiet_checks

    with quiet_checks(args.verbose):
        pair_status = run_pair_checks()
    if pair_status != 0:
        return pair_status
    print()
    return test_microphone(args.seconds)


if __name__ == "__main__":
    sys.exit(main())
