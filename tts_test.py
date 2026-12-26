"""Step 4 voice-reply test: hear “Ok sir” without re-triggering Reaper."""

from __future__ import annotations

import sys
import threading
import time

from core.mic_stream import SAMPLE_RATE, MicrophoneStream, microphone_count
from core.voice import DEFAULT_REPLY, VoiceReply
from core.wake_word import WakeWordEngine
from mic_test import list_devices

LISTEN_AFTER_SECONDS = 2.5


class WakeWatch:
    def __init__(self, engine: WakeWordEngine) -> None:
        self._engine = engine
        self._stop = threading.Event()
        self.detected = False
        self.heard: list[str] = []
        self.error: str | None = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=3)

    def _run(self) -> None:
        try:
            with MicrophoneStream() as stream:
                while not self._stop.is_set():
                    chunk = stream.read()
                    if not chunk:
                        continue
                    detected, heard = self._engine.accept(chunk)
                    useful = [item for item in heard if not item.endswith(": [unk]")]
                    self.heard.extend(useful)
                    if detected:
                        self.detected = True
        except RuntimeError as error:
            self.error = str(error)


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
    print("Loading the offline English and Hindi Vosk models...")
    wake_engine = WakeWordEngine(SAMPLE_RATE)
    print("Preparing the offline voice...")
    voice = VoiceReply()
    print(f'Reaper will say "{DEFAULT_REPLY}".')
    print("Listen for that reply. Stay quiet, and do not say Reaper.")
    print()

    watch = WakeWatch(wake_engine)
    watch.start()
    time.sleep(0.4)
    try:
        print(f'Speaking: {DEFAULT_REPLY}')
        voice.speak(DEFAULT_REPLY)
        print("Reply finished. Still listening so a false wake-up can be caught...")
        time.sleep(LISTEN_AFTER_SECONDS)
    except KeyboardInterrupt:
        print()
        print("Stopped before the test finished.")
        return 1
    except Exception as error:
        print(f"FAIL: Voice reply failed: {error}")
        return 1
    finally:
        watch.stop()
        voice.stop()

    if watch.error:
        print(f"FAIL: {watch.error}")
        return 1

    if watch.heard:
        print("Heard during the reply: " + " | ".join(watch.heard))
    else:
        print("Heard during the reply: (nothing recognized as speech)")

    if watch.detected:
        print('FAIL: "Ok sir" re-triggered Reaper.')
        return 1

    print('PASS if you heard "Ok sir" clearly, and Reaper was not detected.')
    print("The wake-word listener stayed quiet during and after the reply.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
