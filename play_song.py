"""Type a song name and play it in the YouTube Music desktop app."""

from __future__ import annotations

import sys
from pathlib import Path

from reaper import main


if __name__ == "__main__":
    print(Path(__file__).resolve(), flush=True)
    print("API playback", flush=True)
    try:
        sys.exit(main(print_banner=False))
    except KeyboardInterrupt:
        print("Play stopped.", flush=True)
        sys.exit(1)
