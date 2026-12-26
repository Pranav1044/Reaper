"""Step 2 wake-word test: detect “Reaper” and ignore normal talk."""

from __future__ import annotations

import argparse
import sys
import time
import wave
from pathlib import Path

from core.mic_stream import SAMPLE_RATE, MicrophoneStream, microphone_count
from core.wake_word import WakeWordEngine

COOLDOWN_SECONDS = 1.5


def listen_wav(path: Path) -> int:
    with wave.open(str(path), "rb") as wav_file:
        if wav_file.getnchannels() != 1 or wav_file.getsampwidth() != 2:
            raise RuntimeError("WAV files must be 16-bit mono.")
        engine = WakeWordEngine(wav_file.getframerate())
        detected = False
        heard: list[str] = []
        while True:
            data = wav_file.readframes(4000)
            if not data:
                break
            chunk_detected, chunk_heard = engine.accept(data)
            heard.extend(chunk_heard)
            detected = detected or chunk_detected
        final_detected, final_heard = engine.finish()
        heard.extend(final_heard)
        detected = detected or final_detected

    print(f"File: {path}")
    print("Heard: " + (" | ".join(heard) if heard else "(silence)"))
    if detected:
        print("DETECTED: Reaper")
        return 0
    print("IGNORED: wake word not found")
    return 1


def listen_microphone() -> int:
    if sys.platform != "win32":
        print("This wake-word test is for Windows.")
        return 1
    if microphone_count() < 1:
        print("FAIL: No microphone was found. Plug in or enable a mic, then run this test again.")
        return 1

    print("Reaper Step 2: wake-word test")
    print("Loading the offline English and Hindi Vosk models...")
    engine = WakeWordEngine(SAMPLE_RATE)
    print("Listening. Say “Reaper” to trigger, or talk normally to check that it is ignored.")
    print("Hindi speech without Reaper should also be ignored.")
    print("Press Ctrl+C to stop.")
    print()

    last_detect = 0.0
    last_ignored = ""
    try:
        with MicrophoneStream() as stream:
            while True:
                chunk = stream.read()
                if not chunk:
                    continue
                detected, heard = engine.accept(chunk)
                if not detected and not heard:
                    continue
                useful = [item for item in heard if not item.endswith(": [unk]")]
                if not detected and not useful:
                    continue

                now = time.time()
                summary = " | ".join(useful)
                if detected:
                    if now - last_detect >= COOLDOWN_SECONDS:
                        print("DETECTED: Reaper")
                        last_detect = now
                        last_ignored = ""
                        engine.reset()
                    continue

                if summary != last_ignored:
                    print(f"Ignored: {summary}")
                    last_ignored = summary
    except KeyboardInterrupt:
        print()
        print("Stopped. PASS if “Reaper” was detected and normal talk was ignored.")
        return 0
    except RuntimeError as error:
        print(f"FAIL: {error}")
        return 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Test offline detection of the wake word Reaper.")
    parser.add_argument("--wav", type=Path, help="Optional WAV file to test instead of the microphone.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.wav is not None:
        try:
            return listen_wav(args.wav)
        except RuntimeError as error:
            print(f"FAIL: {error}")
            return 1
    return listen_microphone()


if __name__ == "__main__":
    sys.exit(main())
