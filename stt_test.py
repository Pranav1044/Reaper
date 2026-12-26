"""Step 3 speech-to-text test for English and Hinglish commands."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from core.speech_to_text import preferred_transcript, transcribe_wav
from mic_test import amplify_pcm, list_devices, record_seconds, save_wav

OUTPUT_PATH = Path(__file__).resolve().parent / "recordings" / "stt_test.wav"
DEFAULT_SECONDS = 6
TEST_PHRASES = (
    "Reaper play song Liggi",
    "Reaper Liggi gaana chalao",
    "Reaper pause the song",
    "Reaper gaana roko",
    "Reaper next song",
    "Reaper agla gaana",
)


def show_results(results: dict[str, str]) -> None:
    print(f"en-IN: {results.get('en-IN') or '(not understood)'}")
    print(f"hi-IN: {results.get('hi-IN') or '(not understood)'}")
    chosen = preferred_transcript(results)
    if chosen:
        print(f"Usable text: {chosen}")
    else:
        print("FAIL: neither language setting understood the command.")


def test_wav(path: Path) -> int:
    print(f"File: {path}")
    try:
        results = transcribe_wav(path)
    except RuntimeError as error:
        print(f"FAIL: {error}")
        return 1
    show_results(results)
    return 0 if preferred_transcript(results) else 1


def test_microphone(seconds: float) -> int:
    if sys.platform != "win32":
        print("This speech-to-text test is for Windows.")
        return 1

    inputs, _outputs = list_devices()
    if inputs < 1:
        print("FAIL: No microphone was found. Plug in or enable a mic, then run this test again.")
        return 1

    print("Reaper Step 3: speech-to-text test")
    print("Speak one command after the beep prompt. Try these:")
    for phrase in TEST_PHRASES:
        print(f"  {phrase}")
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
            show_results(results)
            print()
    except KeyboardInterrupt:
        print()
        print("Stopped. PASS if English and Hinglish commands, including song names, came out usably.")
        return 0
    except RuntimeError as error:
        print(f"FAIL: {error}")
        return 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Test online speech to text for Reaper commands.")
    parser.add_argument("--wav", type=Path, help="Optional WAV file to transcribe instead of the microphone.")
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
        return test_wav(args.wav)
    if args.seconds <= 0:
        print("Recording length must be greater than 0 seconds.")
        return 1
    return test_microphone(args.seconds)


if __name__ == "__main__":
    sys.exit(main())
