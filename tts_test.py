"""Step 4 voice-reply test for the configured Gemini voice."""

from __future__ import annotations

import sys
import time

from core.config import CONFIG_PATH, ensure_local_config, save_config
from core.mic_stream import SAMPLE_RATE, MicrophoneStream, microphone_count
from core.voice import VoiceReply
from core.wake_word import WakeWordEngine
from mic_test import list_devices

LISTEN_AFTER_SECONDS = 2.5
TEST_LINES = (
    ("cached", "Ji sir, abhi chalati hoon!"),
    ("cached", "Ho gaya sir!"),
    ("live", "Ji sir, Hope chala rahi hoon!"),
)


def require_api_key(voice: VoiceReply) -> VoiceReply | None:
    if voice.has_api_key():
        return voice

    print("Gemini API key is missing.")
    print(f"Paste it into this file: {CONFIG_PATH}")
    print('Use this line: "gemini_api_key": "YOUR_KEY_HERE"')
    print("Or paste the key here and press Enter.")
    print("Get a key from https://aistudio.google.com/apikey")
    print("config.json is gitignored, so the key stays off GitHub.")
    try:
        pasted = input("Gemini API key: ").strip()
    except EOFError:
        pasted = ""
    if not pasted:
        print("FAIL: No Gemini API key was provided.")
        return None

    settings = ensure_local_config()
    settings["gemini_api_key"] = pasted
    save_config(settings)
    print(f"Saved the key in {CONFIG_PATH}")
    return VoiceReply(settings)


def listen_after_reply() -> tuple[bool, list[str]]:
    engine = WakeWordEngine(SAMPLE_RATE)
    heard: list[str] = []
    detected = False
    deadline = time.time() + LISTEN_AFTER_SECONDS
    with MicrophoneStream() as stream:
        while time.time() < deadline:
            chunk = stream.read()
            if not chunk:
                continue
            chunk_detected, chunk_heard = engine.accept(chunk)
            heard.extend(item for item in chunk_heard if not item.endswith(": [unk]"))
            detected = detected or chunk_detected
    return detected, heard


def speak_line(voice: VoiceReply, kind: str, text: str) -> str:
    print(f"Speaking ({kind}): {text}")
    started = time.perf_counter()
    if kind == "cached":
        cached = voice.cached_variations(text, voice.voice, voice.style)
        if not cached:
            voice.pregenerate_line(text)
        engine_used = voice.speak(text)
    else:
        engine_used = voice.speak(text)
    print(f"Spoken with: {engine_used} in {time.perf_counter() - started:.2f}s")
    return engine_used


def main() -> int:
    if sys.platform != "win32":
        print("This voice-reply test is for Windows.")
        return 1

    inputs, outputs = list_devices()
    if outputs < 1:
        print("FAIL: No speaker or playback device was found. Enable sound output, then run this test again.")
        return 1
    if inputs < 1 or microphone_count() < 1:
        print("FAIL: No microphone was found. Plug in or enable a mic, then run this test again.")
        return 1

    print("Reaper Step 4: Gemini voice-reply test")
    settings = ensure_local_config()
    voice = VoiceReply(settings)
    voice = require_api_key(voice)
    if voice is None:
        return 1

    print(f"Voice: {voice.voice}")
    print(f"Style: {voice.style}")
    print("Cached audio from any other voice has been removed.")
    print("The microphone stays off while Reaper is speaking.")
    print("Stay quiet and do not say Reaper.")
    print()

    try:
        print("Preparing one cached version of each reply...", flush=True)
        for kind, text in TEST_LINES:
            if kind == "cached":
                saved = voice.pregenerate_line(text, limit=1)
                if saved:
                    print(f"  Ready to play '{text}'.", flush=True)
                else:
                    print(f"  No Gemini cache for '{text}'. The test will use a fallback voice.", flush=True)
        print("Playing the test lines...", flush=True)
        for kind, text in TEST_LINES:
            speak_line(voice, kind, text)
            time.sleep(0.4)

        print("Saving the remaining cached variations...", flush=True)
        for kind, text in TEST_LINES:
            if kind == "cached":
                voice.pregenerate_line(text)

        print("Reply finished. Listening again to catch a false wake-up...")
        detected, heard = listen_after_reply()
    except KeyboardInterrupt:
        print()
        print("Stopped before the test finished.")
        return 1
    except Exception as error:
        print(f"FAIL: {error}")
        return 1
    finally:
        voice.stop()

    if heard:
        print("Heard after the reply: " + " | ".join(heard))
    else:
        print("Heard after the reply: (nothing recognized as speech)")

    if detected:
        print("FAIL: Reaper was detected after its own reply.")
        return 1

    print("PASS if the three lines sounded cheerful and natural, and Reaper was not detected.")
    print("To change the voice later, edit tts_voice in config.json.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
