"""Step 4 voice-reply test: compare voices, scripts, and self-triggering."""

from __future__ import annotations

import sys
import time

from core.mic_stream import SAMPLE_RATE, MicrophoneStream, microphone_count
from core.voice import COMPARE_VOICES, REPLY_KEYS, VoiceReply
from core.wake_word import WakeWordEngine
from mic_test import list_devices

LISTEN_AFTER_SECONDS = 2.5
SCRIPTS = ("roman", "devanagari")


def pause(prompt: str) -> None:
    try:
        input(prompt)
    except EOFError:
        print("No keyboard input was available, so the test will continue.")


def compare_voices(voice: VoiceReply) -> None:
    print("Part 1: choose a voice and a script")
    print("The same Hinglish lines will play in four voices.")
    print("Each line is spoken in Roman, then in Devanagari.")
    print("Stay quiet. Press Enter before each voice.")
    print()

    for voice_name in COMPARE_VOICES:
        pause(f"Press Enter to hear {voice_name}...")
        print(f"Voice: {voice_name}")
        for key in REPLY_KEYS:
            for script in SCRIPTS:
                text = voice.reply_text(key, script)
                print(f"  {script}: {text}")
                try:
                    path, from_cache = voice.prepare(text, voice=voice_name)
                    print("  playing from cache" if from_cache else "  playing new edge-tts audio")
                    voice.play_file(path)
                except Exception as error:
                    print(f"  SKIP: {voice_name} could not speak this {script} line.")
                    print(f"  {error}")
                time.sleep(0.4)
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


def check_reply_does_not_trigger(voice: VoiceReply) -> int:
    print("Part 2: reply clarity and self-trigger check")
    print("Loading the offline English and Hindi Vosk models...")
    print("The microphone stays off while Reaper is speaking.")
    print(f"Configured voice: {voice.voice}")
    print(f"Configured script: {voice.script}")
    print("Stay quiet and do not say Reaper.")
    print()

    print("Caching the common replies...")
    cached = voice.cache_common_replies()
    print(f"Cached {len(cached)} reply audio files.")

    reply = voice.reply_text("ok")
    print(f'Speaking: {reply}')
    engine_used = voice.speak(reply)
    print(f"Spoken with: {engine_used}")
    print("Reply finished. Listening again to catch a false wake-up...")
    detected, heard = listen_after_reply()

    if heard:
        print("Heard after the reply: " + " | ".join(heard))
    else:
        print("Heard after the reply: (nothing recognized as speech)")

    if detected:
        print("FAIL: Reaper was detected after its own reply.")
        return 1

    print('PASS if the reply sounded clear and natural, and Reaper was not detected.')
    print("After you choose, put the voice name and script in config.json.")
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

    print("Reaper Step 4: voice-reply test")
    print("This comparison needs internet the first time, then cached replies can play offline.")
    print()

    try:
        voice = VoiceReply()
        compare_voices(voice)
        return check_reply_does_not_trigger(voice)
    except KeyboardInterrupt:
        print()
        print("Stopped before the test finished.")
        return 1
    except Exception as error:
        print(f"FAIL: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
