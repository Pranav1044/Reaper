"""Step 3 speech-to-text test for English and Hinglish commands."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from core.speech_to_text import all_transcripts, save_alternatives, transcribe_wav
from mic_test import amplify_pcm, list_devices, record_seconds, save_wav

OUTPUT_PATH = Path(__file__).resolve().parent / "recordings" / "stt_test.wav"
ALTERNATIVES_PATH = Path(__file__).resolve().parent / "recordings" / "stt_alternatives.json"
DEFAULT_SECONDS = 6
TEST_PHRASES = (
    "Reaper play song Hope",
    "Reaper play song Liggi",
    "Reaper Liggi gaana chalao",
    "Reaper pause the song",
    "Reaper gaana roko",
    "Reaper next song",
    "Reaper agla gaana",
)


def show_results(results: dict[str, list[dict[str, Any]]], verbose: bool = False) -> None:
    save_alternatives(ALTERNATIVES_PATH, results)
    if not all_transcripts(results):
        print("FAIL: neither language setting understood the command.")
        return
    if not verbose:
        heard = all_transcripts(results)
        print("Heard: " + " | ".join(heard[:2]))
        return
    for language in ("en-IN", "hi-IN"):
        alternatives = results.get(language) or []
        print(f"{language} alternatives:")
        if not alternatives:
            print("  (not understood)")
            continue
        for index, item in enumerate(alternatives, start=1):
            transcript = item["transcript"]
            confidence = item.get("confidence")
            if confidence is None:
                print(f"  {index}. {transcript}")
            else:
                print(f"  {index}. {transcript}  (confidence {confidence})")
    print(f"Kept alternatives: {ALTERNATIVES_PATH}")


def test_wav(path: Path, verbose: bool = False) -> int:
    try:
        results = transcribe_wav(path)
    except RuntimeError as error:
        print(f"FAIL: {error}")
        return 1
    show_results(results, verbose)
    return 0 if all_transcripts(results) else 1


def test_microphone(seconds: float, verbose: bool = False) -> int:
    if sys.platform != "win32":
        print("This speech-to-text test is for Windows.")
        return 1

    inputs, _outputs = list_devices()
    if inputs < 1:
        print("FAIL: No microphone was found. Plug in or enable a mic, then run this test again.")
        return 1

    print("Say one command after the prompt. Ctrl+C stops.")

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
            if verbose:
                print(f"Original peak level: {original_peak} / 32767")
            results = transcribe_wav(OUTPUT_PATH)
            show_results(results, verbose)
    except KeyboardInterrupt:
        print("PASS: speech-to-text test stopped.")
        return 0
    except RuntimeError as error:
        print(f"FAIL: {error}")
        return 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Test online speech to text for Reaper commands.")
    parser.add_argument("--wav", type=Path, help="Optional WAV file to transcribe instead of the microphone.")
    parser.add_argument("--verbose", action="store_true", help="Print every speech alternative.")
    parser.add_argument(
        "--seconds",
        type=float,
        default=DEFAULT_SECONDS,
        help=f"How long to record, in seconds (default: {DEFAULT_SECONDS}).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.wav is not None:
        return test_wav(args.wav, args.verbose)
    if args.seconds <= 0:
        print("Recording length must be greater than 0 seconds.")
        return 1
    return test_microphone(args.seconds, args.verbose)


if __name__ == "__main__":
    sys.exit(main())
