"""Type a song name and play it in the YouTube Music desktop app."""

from __future__ import annotations

import argparse
import sys

from core.config import ensure_local_config
from skills.ytmusic_api import YtmApiError, play_typed_song, report_failure


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Search YouTube Music, queue the best result after the current song, then skip to it."
    )
    parser.add_argument("song", nargs="*", help="Song name to play.")
    return parser.parse_args()


def song_name_from_args(parts: list[str]) -> str:
    typed = " ".join(parts).strip()
    if typed:
        return typed
    return input("Song name: ").strip()


def main() -> int:
    args = parse_args()
    config = ensure_local_config()
    try:
        song_name = song_name_from_args(args.song)
        result = play_typed_song(song_name, config=config)
    except YtmApiError as error:
        report_failure(str(error), config)
        return 1
    except KeyboardInterrupt:
        report_failure("Play was cancelled.", config)
        return 1
    print(
        f"Playing {result['playing_title'] or result['title']} "
        f"by {result['playing_artist'] or result['artist']}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
