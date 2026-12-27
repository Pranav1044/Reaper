"""Play songs through the YouTube Music desktop API at http://127.0.0.1:26538."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from core.config import ensure_local_config
from skills.ytmusic_api import YtmApiError, play_typed_song, speak_api_failure

RUN_FILE = Path(__file__).resolve()


def print_startup() -> None:
    print(RUN_FILE, flush=True)
    print("API playback", flush=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Start YouTube Music hidden if needed, then search and play one typed song."
    )
    parser.add_argument("song", nargs="*", help="Song name to play.")
    return parser.parse_args()


def song_name_from_args(parts: list[str]) -> str:
    typed = " ".join(parts).strip()
    if typed:
        return typed
    return input("Song name: ").strip()


def main(print_banner: bool = True) -> int:
    if print_banner:
        print_startup()
    args = parse_args()
    config = ensure_local_config()
    try:
        song_name = song_name_from_args(args.song)
        result = play_typed_song(song_name, config=config)
    except YtmApiError as error:
        speak_api_failure(str(error), config)
        return 1
    except KeyboardInterrupt:
        print("Play stopped.", flush=True)
        return 1
    print(
        f"Playing {result['playing_title'] or result['title']} "
        f"by {result['playing_artist'] or result['artist']}."
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("Play stopped.", flush=True)
        sys.exit(1)
