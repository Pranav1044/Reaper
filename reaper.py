"""Listen for Reaper, or play one typed song through the YouTube Music desktop API."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from core.config import ensure_local_config
from skills.ytmusic_api import (
    YtmApiError,
    pause_song,
    play_typed_song,
    resume_song,
    skip_next,
    skip_previous,
    speak_api_failure,
)

RUN_FILE = Path(__file__).resolve()
LISTEN_SECONDS = 8.0
AFTER_WAKE_SECONDS = 2.5
SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2


def print_startup() -> None:
    print(RUN_FILE, flush=True)
    print("API playback", flush=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Listen for Reaper, or play one typed song through the YouTube Music desktop API."
    )
    parser.add_argument("song", nargs="*", help="Song name to play. Leave empty to listen.")
    return parser.parse_args()


def song_name_from_args(parts: list[str]) -> str:
    return " ".join(parts).strip()


def play_song(song_name: str, config: dict) -> int:
    try:
        result = play_typed_song(song_name, config=config)
    except YtmApiError as error:
        speak_api_failure(str(error), config)
        return 1
    if result.get("paused"):
        print(
            f"Paused on {result['playing_title'] or result['title']} "
            f"by {result['playing_artist'] or result['artist']}."
        )
        return 0
    print(
        f"Playing {result['playing_title'] or result['title']} "
        f"by {result['playing_artist'] or result['artist']}."
    )
    return 0


def _run_control(intent: str, config: dict) -> None:
    actions = {
        "pause": pause_song,
        "resume": resume_song,
        "next": skip_next,
        "previous": skip_previous,
    }
    action = actions.get(intent)
    if action is None:
        return
    try:
        action(config=config)
        print(f"{intent.capitalize()} sent through the API.", flush=True)
    except YtmApiError as error:
        speak_api_failure(str(error), config)


def listen_for_commands(config: dict) -> int:
    from core.intent import load_commands, play_song_queries, route_alternatives
    from core.mic_stream import MicrophoneStream, microphone_count
    from core.speech_to_text import transcribe_wav
    from core.wake_word import WakeWordEngine
    from mic_test import amplify_pcm, save_wav

    if sys.platform != "win32":
        print("Listening is for Windows.")
        return 1
    if microphone_count() < 1:
        print("FAIL: No microphone was found. Plug in or enable a mic, then run this again.")
        return 1

    commands = load_commands()
    engine = WakeWordEngine(SAMPLE_RATE)
    wav_path = Path(__file__).resolve().parent / "recordings" / "reaper_listen.wav"
    keep_bytes = int(LISTEN_SECONDS * SAMPLE_RATE * SAMPLE_WIDTH)
    extra_bytes = int(AFTER_WAKE_SECONDS * SAMPLE_RATE * SAMPLE_WIDTH)
    recent = bytearray()
    print("Listening. Say Reaper, then a command. Ctrl+C stops.", flush=True)
    try:
        with MicrophoneStream() as stream:
            capturing_until = 0
            captured = 0
            while True:
                chunk = stream.read()
                if not chunk:
                    continue
                recent.extend(chunk)
                if len(recent) > keep_bytes:
                    del recent[: len(recent) - keep_bytes]
                if capturing_until:
                    captured += len(chunk)
                    if captured < extra_bytes:
                        continue
                    pcm = bytes(recent)
                    recent.clear()
                    capturing_until = 0
                    captured = 0
                    engine.reset()
                    boosted, _gain, _peak, _boosted = amplify_pcm(pcm)
                    save_wav(wav_path, boosted)
                    routed = route_alternatives(transcribe_wav(wav_path), commands)
                    print(f"Heard: {routed.transcript or '(nothing)'}", flush=True)
                    if routed.ignored:
                        print("Ignored: wake word was not heard.", flush=True)
                        continue
                    if routed.intent == "stop":
                        try:
                            pause_song(config=config)
                        except YtmApiError as error:
                            speak_api_failure(str(error), config)
                        print("Stopping Reaper.", flush=True)
                        return 0
                    if routed.intent in {"pause", "resume", "next", "previous"}:
                        _run_control(str(routed.intent), config)
                        continue
                    if routed.intent == "play" or routed.needs_song:
                        queries = play_song_queries(routed, commands)
                        song = next((item for item in queries if item.strip()), routed.song_query)
                        if not song:
                            print("Kaunsa gaana, sir?", flush=True)
                            continue
                        play_song(song, config)
                        continue
                    if routed.reply:
                        print(routed.reply, flush=True)
                    continue
                detected, _heard = engine.accept(chunk)
                if detected:
                    print("Heard Reaper.", flush=True)
                    capturing_until = 1
                    captured = 0
    except KeyboardInterrupt:
        print("Play stopped.", flush=True)
        return 1
    return 0


def main(print_banner: bool = True) -> int:
    if print_banner:
        print_startup()
    args = parse_args()
    config = ensure_local_config()
    song_name = song_name_from_args(args.song)
    try:
        if song_name:
            return play_song(song_name, config)
        return listen_for_commands(config)
    except KeyboardInterrupt:
        print("Play stopped.", flush=True)
        return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("Play stopped.", flush=True)
        sys.exit(1)
