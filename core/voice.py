"""Offline voice replies for Reaper."""

from __future__ import annotations

import pyttsx3

DEFAULT_REPLY = "Ok sir"
DEFAULT_RATE = 175
DEFAULT_VOLUME = 1.0


class VoiceReply:
    def __init__(self, rate: int = DEFAULT_RATE, volume: float = DEFAULT_VOLUME) -> None:
        self._engine = pyttsx3.init("sapi5")
        self._engine.setProperty("rate", rate)
        self._engine.setProperty("volume", volume)

    def speak(self, text: str = DEFAULT_REPLY) -> None:
        self._engine.say(text)
        self._engine.runAndWait()

    def stop(self) -> None:
        self._engine.stop()
