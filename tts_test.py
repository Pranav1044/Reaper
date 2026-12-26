"""Step 4 voice-reply test: compare Gemini voices and styles."""

from __future__ import annotations

import sys
import time

from core.config import CONFIG_PATH, ensure_local_config, save_config
from core.mic_stream import SAMPLE_RATE, MicrophoneStream, microphone_count
from core.voice import COMPARE_STYLES, COMPARE_VOICES, REPLY_KEYS, VoiceReply
from core.wake_word import WakeWordEngine
from mic_test import list_devices

LISTEN_AFTER_SECONDS = 2.5
LIVE_SAMPLE = "Playing Hope by the artist you asked for."


def pause(prompt: str) -> None:
    try:
        input(prompt)
    except EOFError:
        print("No keyboard input was available, so the test will continue.")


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


def compare_voices(voice: VoiceReply) -> None:
    print("Part 1: choose a Gemini voice and style")
    print("The same short Hinglish replies will play in 3 voices and 2 styles.")
    print("Stay quiet. Press Enter before each voice and style.")
    print()

    for voice_name in COMPARE_VOICES:
        for style in COMPARE_STYLES:
            pause(f"Press Enter to hear {voice_name} / {style}...")
            print(f"Voice: {voice_name}")
            print(f"Style: {style}")
            for key in REPLY_KEYS:
                text = voice.reply_text(key)
                print(f"  {text}")
                try:
                    path, from_cache = voice.prepare_comparison_clip(text, voice_name, style)
                    print("  playing from cache" if from_cache else "  playing new Gemini audio")
                    voice.play_file(path)
                except Exception as error:
                    print(f"  SKIP: {voice_name} / {style} could not speak this line.")
                    print(f"  {error}")
                time.sleep(0.35)
            print()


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


def check_cached_and_live(voice: VoiceReply) -> int:
    print("Part 2: cached replies, live song text, and self-trigger check")
    print(f"Configured voice: {voice.voice}")
    print(f"Configured style: {voice.style}")
    print("The microphone stays off while Reaper is speaking.")
    print("Stay quiet and do not say Reaper.")
    print()

    print("Pre-generating cached variations of the common replies...")
    saved = voice.pregenerate_common_replies()
    print(f"Saved {len(saved)} reply audio files.")

    reply = voice.reply_text("ok")
    started = time.perf_counter()
    print(f"Speaking cached reply: {reply}")
    engine_used = voice.speak(reply)
    print(f"Spoken with: {engine_used} in {time.perf_counter() - started:.2f}s")

    print(f"Speaking live text: {LIVE_SAMPLE}")
    started = time.perf_counter()
    live_engine = voice.speak(LIVE_SAMPLE)
    print(f"Spoken with: {live_engine} in {time.perf_counter() - started:.2f}s")

    print("Reply finished. Listening again to catch a false wake-up...")
    detected, heard = listen_after_reply()
    if heard:
        print("Heard after the reply: " + " | ".join(heard))
    else:
        print("Heard after the reply: (nothing recognized as speech)")

    if detected:
        print("FAIL: Reaper was detected after its own reply.")
        return 1

    print("PASS if the replies sounded energetic and expressive, and Reaper was not detected.")
    print("After you choose, set tts_voice and tts_style in config.json.")
    return 0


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
    ensure_local_config()
    voice = VoiceReply()
    voice = require_api_key(voice)
    if voice is None:
        return 1

    try:
        compare_voices(voice)
        return check_cached_and_live(voice)
    except KeyboardInterrupt:
        print()
        print("Stopped before the test finished.")
        return 1
    except Exception as error:
        print(f"FAIL: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
