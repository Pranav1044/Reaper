"""Step 2 wake-word test: detect “Reaper” and ignore normal talk."""

from __future__ import annotations

import argparse
import sys
import time
import wave
from pathlib import Path

from core.mic_stream import SAMPLE_RATE, MicrophoneStream, microphone_count
from core.wake_word import load_recognizer, result_text, text_has_wake_word

COOLDOWN_SECONDS = 1.5


def listen_wav(path: Path) -> int:
    recognizer = load_recognizer_for_wav(path)
    detected = False
    heard: list[str] = []
    with wave.open(str(path), "rb") as wav_file:
        while True:
            data = wav_file.readframes(4000)
            if not data:
                break
            if recognizer.AcceptWaveform(data):
                text = result_text(recognizer.Result())
                if text:
                    heard.append(text)
                    if text_has_wake_word(text):
                        detected = True
        final_text = result_text(recognizer.FinalResult())
        if final_text:
            heard.append(final_text)
            if text_has_wake_word(final_text):
                detected = True

    print(f"File: {path}")
    print("Heard: " + (" | ".join(heard) if heard else "(silence)"))
    if detected:
        print("DETECTED: Reaper")
        return 0
    print("IGNORED: wake word not found")
    return 1


def load_recognizer_for_wav(path: Path):
    with wave.open(str(path), "rb") as wav_file:
        if wav_file.getnchannels() != 1 or wav_file.getsampwidth() != 2:
            raise RuntimeError("WAV files must be 16-bit mono.")
        return load_recognizer(wav_file.getframerate())


def listen_microphone() -> int:
    if sys.platform != "win32":
        print("This wake-word test is for Windows.")
        return 1
    if microphone_count() < 1:
        print("FAIL: No microphone was found. Plug in or enable a mic, then run this test again.")
        return 1

    print("Reaper Step 2: wake-word test")
    print("Loading the offline Vosk model...")
    recognizer = load_recognizer(SAMPLE_RATE)
    print("Listening. Say “Reaper” to trigger, or talk normally to check that it is ignored.")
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
                if recognizer.AcceptWaveform(chunk):
                    text = result_text(recognizer.Result())
                else:
                    text = result_text(recognizer.PartialResult())

                if not text or text == "[unk]":
                    continue

                now = time.time()
                if text_has_wake_word(text):
                    if now - last_detect >= COOLDOWN_SECONDS:
                        print("DETECTED: Reaper")
                        last_detect = now
                        last_ignored = ""
                        recognizer.Reset()
                    continue

                if text != last_ignored:
                    print(f"Ignored: {text}")
                    last_ignored = text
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
