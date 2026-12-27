"""Listen for Reaper, or play one typed song through the YouTube Music desktop API."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from core.config import ensure_local_config
from skills.ytmusic_api import (
    SongNotFoundError,
    YtmApiError,
    begin_listen_duck,
    end_listen_duck,
    log_line,
    mute_song,
    now_stamp,
    pause_song,
    play_typed_song,
    resume_song,
    skip_next,
    skip_previous,
    song_not_found_reply,
    speak_api_failure,
    speak_text,
    unmute_song,
    volume_down,
    volume_full,
    volume_set,
    volume_up,
)

RUN_FILE = Path(__file__).resolve()
LISTEN_SECONDS = 8.0
AFTER_WAKE_SECONDS = 2.5
SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2


def emit(message: str, config: dict | None = None, speak: bool = False) -> None:
    line = " ".join(str(message or "").split())
    if not line:
        return
    print(f"{now_stamp()} {line}", flush=True)
    if config is not None:
        log_line(line, config)
    if speak:
        speak_text(line, config)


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
    except SongNotFoundError as error:
        log_line(str(error), config)
        emit(song_not_found_reply(config), config, speak=True)
        return 1
    except YtmApiError as error:
        speak_api_failure(str(error), config)
        return 1
    title = result["playing_title"] or result["title"]
    artist = result["playing_artist"] or result["artist"]
    if result.get("paused"):
        emit(f"Paused on {title} by {artist}.", config, speak=True)
        return 0
    emit(f"Playing {title} by {artist}.", config, speak=True)
    return 0


def _run_control(intent: str, config: dict, volume_level: float | None = None) -> None:
    replies = {
        "pause": "Rok diya sir",
        "resume": "Wapas chala diya sir",
        "next": "Agla gaana, sir",
        "previous": "Pichla gaana, sir",
        "volume_up": "Awaaz badha di sir",
        "volume_down": "Awaaz kam kar di sir",
        "volume_full": "Awaaz poori kar di sir",
        "volume_set": "Awaaz set kar di sir",
        "mute": "Awaaz band kar di sir",
        "unmute": "Awaaz chalu kar di sir",
    }
    try:
        if intent == "pause":
            pause_song(config=config)
        elif intent == "resume":
            resume_song(config=config)
        elif intent == "next":
            skip_next(config=config)
        elif intent == "previous":
            skip_previous(config=config)
        elif intent == "volume_up":
            volume_up(volume_level, config=config)
        elif intent == "volume_down":
            volume_down(volume_level, config=config)
        elif intent == "volume_full":
            volume_full(config=config)
        elif intent == "volume_set":
            if volume_level is None:
                raise YtmApiError("No volume level was given.")
            volume_set(volume_level, config=config)
        elif intent == "mute":
            mute_song(config=config)
        elif intent == "unmute":
            unmute_song(config=config)
        else:
            return
        emit(replies.get(intent) or f"{intent.capitalize()} sent through the API.", config, speak=True)
    except YtmApiError as error:
        speak_api_failure(str(error), config)


def drain_microphone(stream, engine, recent: bytearray) -> None:
    deadline = time.time() + 0.4
    while time.time() < deadline:
        stream.read()
    recent.clear()
    engine.reset()


def listen_for_commands(config: dict) -> int:
    from core.intent import load_commands, play_song_queries, reply_text, route_alternatives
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
    sleeping = False
    duck: dict | None = None
    emit("Listening. Say Reaper, then a command. Ctrl+C stops.", config)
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
                    try:
                        boosted, _gain, _peak, _boosted = amplify_pcm(pcm)
                        save_wav(wav_path, boosted)
                        routed = route_alternatives(transcribe_wav(wav_path), commands)
                        emit(f"Heard: {routed.transcript or '(nothing)'}", config)
                        if routed.ignored:
                            emit("Ignored: wake word was not heard.", config)
                            continue
                        if sleeping:
                            if routed.intent == "wake":
                                sleeping = False
                                emit(reply_text(commands, "wake") or "Ji sir, main jaag gayi", config, speak=True)
                                drain_microphone(stream, engine, recent)
                                continue
                            if routed.intent == "sleep":
                                emit(
                                    reply_text(commands, "already_sleeping") or "Main so rahi hoon sir",
                                    config,
                                    speak=True,
                                )
                                drain_microphone(stream, engine, recent)
                                continue
                            drain_microphone(stream, engine, recent)
                            continue
                        if routed.intent == "sleep":
                            sleeping = True
                            emit(routed.reply or reply_text(commands, "sleep"), config, speak=True)
                            drain_microphone(stream, engine, recent)
                            continue
                        if routed.intent == "wake":
                            emit(
                                reply_text(commands, "already_awake") or "Main jaag rahi hoon sir",
                                config,
                                speak=True,
                            )
                            drain_microphone(stream, engine, recent)
                            continue
                        if routed.intent == "stop":
                            try:
                                pause_song(config=config)
                            except YtmApiError as error:
                                speak_api_failure(str(error), config)
                            emit("Stopping Reaper.", config, speak=True)
                            return 0
                        if routed.intent in {
                            "pause",
                            "resume",
                            "next",
                            "previous",
                            "volume_up",
                            "volume_down",
                            "volume_full",
                            "volume_set",
                            "mute",
                            "unmute",
                        }:
                            _run_control(str(routed.intent), config, routed.volume_level)
                            drain_microphone(stream, engine, recent)
                            continue
                        if routed.intent == "play" or routed.needs_song:
                            queries = play_song_queries(routed, commands)
                            song = next((item for item in queries if item.strip()), routed.song_query)
                            if not song:
                                emit(routed.reply or "Kaunsa gaana, sir?", config, speak=True)
                                drain_microphone(stream, engine, recent)
                                continue
                            play_song(song, config)
                            drain_microphone(stream, engine, recent)
                            continue
                        if routed.reply:
                            emit(routed.reply, config, speak=True)
                            drain_microphone(stream, engine, recent)
                        continue
                    finally:
                        end_listen_duck(duck, config)
                        duck = None
                    continue
                detected, _heard = engine.accept(chunk)
                if detected:
                    emit("Heard Reaper.", config)
                    duck = begin_listen_duck(config)
                    capturing_until = 1
                    captured = 0
    except KeyboardInterrupt:
        emit("Play stopped.", config)
        return 1
    finally:
        end_listen_duck(duck, config)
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
        emit("Play stopped.", config)
        return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("Play stopped.", flush=True)
        sys.exit(1)
