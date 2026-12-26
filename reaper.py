"""Step 8 main app: listen for Reaper with no Enter key and no console."""

from __future__ import annotations

import sys
import time
from collections import deque
from pathlib import Path
from typing import Any

from core.runtime import attach_console_guard, install_crash_hook

attach_console_guard()
install_crash_hook()

from core.answer_listen import collect_answer_pcm
from core.ask import ask_song_name
from core.config import PROJECT_ROOT, ensure_local_config
from core.intent import (
    command_follows,
    detect_wake_word,
    load_commands,
    log_route,
    normalize,
    play_song_queries,
    route_alternatives,
)
from core.mic_stream import SAMPLE_RATE, MicrophoneStream, microphone_count
from core.runtime import (
    INTERNET_REPLY,
    MIC_REPLY,
    START_FAIL_REPLY,
    InstanceLock,
    needs_internet,
    write_log,
)
from core.speech_to_text import all_transcripts, transcribe_wav
from core.wake_word import WakeWordEngine
from mic_test import SAMPLE_WIDTH, amplify_pcm, peak_amplitude, save_wav
from skills.ad_watch import stop_watching
from skills.spotify import SpotifyClient, SpotifyError
from skills.ytmusic import YouTubeMusicError

COMMAND_WAV = PROJECT_ROOT / "recordings" / "reaper_command.wav"
PREROLL_CHUNKS = 8
WAKE_COOLDOWN = 1.5
COMMAND_WAIT_SECONDS = 6.0
MAX_COMMAND_SECONDS = 10.0
END_SILENCE_SECONDS = 0.9
SPEECH_PEAK = 700
MIC_RETRY_SECONDS = 2.0
CONTROL_INTENTS = ("pause", "resume", "next", "previous")
REPLY_KEYS = {
    "pause": "paused",
    "resume": "resumed",
    "next": "next",
    "previous": "previous",
}


def control_reply(commands: dict[str, Any], action: str, ok: bool) -> str:
    replies = commands.get("replies") or {}
    if not ok:
        return str(replies.get("control_failed") or "Sorry sir, yeh control nahi chal paya")
    key = REPLY_KEYS.get(action) or ""
    return str(replies.get(key) or "Ho gaya sir!")


def best_query(queries: list[str]) -> str:
    cleaned = [query.strip() for query in queries if query.strip()]
    if not cleaned:
        return ""
    return max(cleaned, key=len)


def with_wake_word(text: str) -> str:
    cleaned = text.strip()
    if not cleaned:
        return "reaper"
    if normalize(cleaned).startswith("reaper ") or normalize(cleaned) == "reaper":
        return cleaned
    return f"Reaper {cleaned}"


def route_heard(
    results: dict[str, list[dict[str, Any]]],
    commands: dict[str, Any],
    *,
    wake_already: bool,
):
    routed = route_alternatives(results, commands)
    if routed.wake_word_heard or not wake_already:
        return routed
    heard = [with_wake_word(text) for text in all_transcripts(results)]
    fake = {
        "en-IN": [{"transcript": text} for text in heard],
        "hi-IN": [],
    }
    routed = route_alternatives(fake, commands)
    routed.alternatives = all_transcripts(results)
    return routed


def only_wake_word(routed, commands: dict[str, Any]) -> bool:
    texts = list(routed.alternatives) or ([routed.transcript] if routed.transcript else [])
    if not texts:
        return True
    for text in texts:
        remainder, heard = detect_wake_word(normalize(text), commands)
        candidate = remainder if heard else normalize(text)
        if command_follows(candidate, commands):
            return False
    return True


class ReaperApp:
    def __init__(self) -> None:
        self.settings = ensure_local_config()
        self.commands = load_commands(self.settings)
        self.voice = None
        self.client: SpotifyClient | None = None
        self.engine: WakeWordEngine | None = None
        self.stream: MicrophoneStream | None = None
        self.running = True
        self.mic_spoken = False
        self.internet_spoken = False
        self.last_wake = 0.0

    def log(self, message: str) -> None:
        write_log(message, self.settings)

    def speak(self, text: str, important: bool = False) -> None:
        if not text:
            return
        self.log(f"speak {text}")
        try:
            if self.voice is None:
                from core.voice import VoiceReply

                self.voice = VoiceReply(self.settings)
            self.voice.speak(text)
        except Exception as error:
            self.log(f"speak failed: {error}")
            if important:
                try:
                    import pyttsx3

                    engine = pyttsx3.init("sapi5")
                    engine.say(text)
                    engine.runAndWait()
                except Exception as fallback_error:
                    self.log(f"offline speak failed: {fallback_error}")

    def music(self) -> SpotifyClient:
        if self.client is None:
            self.client = SpotifyClient(self.settings)
        return self.client

    def open_mic(self) -> bool:
        self.close_mic()
        if microphone_count() < 1:
            return False
        try:
            stream = MicrophoneStream()
            stream.__enter__()
            self.stream = stream
            if self.mic_spoken:
                self.log("microphone recovered")
            self.mic_spoken = False
            return True
        except Exception as error:
            self.log(f"microphone open failed: {error}")
            self.close_mic()
            return False

    def close_mic(self) -> None:
        stream = self.stream
        self.stream = None
        if stream is None:
            return
        try:
            stream.__exit__(None, None, None)
        except Exception as error:
            self.log(f"microphone close failed: {error}")

    def read_chunk(self) -> bytes | None:
        if self.stream is None:
            raise RuntimeError("The microphone is not open.")
        return self.stream.read()

    def wait_for_mic(self) -> bool:
        while self.running:
            if self.open_mic():
                return True
            if not self.mic_spoken:
                self.speak(MIC_REPLY, important=True)
                self.mic_spoken = True
            self.log("waiting for a microphone")
            time.sleep(MIC_RETRY_SECONDS)
        return False

    def transcribe(self, pcm: bytes) -> dict[str, list[dict[str, Any]]]:
        boosted, _gain, _original, _boosted = amplify_pcm(pcm)
        save_wav(COMMAND_WAV, boosted)
        return transcribe_wav(COMMAND_WAV)

    def listen_answer(self) -> dict[str, Any]:
        if self.stream is None and not self.open_mic():
            return {"status": "timeout", "transcripts": []}
        assert self.stream is not None
        captured = collect_answer_pcm(self.stream.read, silence_seconds=COMMAND_WAIT_SECONDS)
        if captured.get("status") != "heard" or not captured.get("pcm"):
            return {"status": "timeout", "transcripts": [], "pcm": b""}
        try:
            results = self.transcribe(captured["pcm"])
        except Exception as error:
            self.log(f"answer listen failed: {error}")
            if needs_internet(error):
                self.speak(INTERNET_REPLY, important=True)
            return {"status": "timeout", "transcripts": []}
        return {
            "status": "heard",
            "transcripts": all_transcripts(results),
            "pcm": captured["pcm"],
            "sample_rate": SAMPLE_RATE,
            "sample_width": SAMPLE_WIDTH,
        }

    def capture_command(self, preroll: list[bytes]) -> bytes:
        frames = list(preroll)
        started = time.time()
        speech_started = any(peak_amplitude(chunk) >= SPEECH_PEAK for chunk in frames)
        last_speech = started if speech_started else None
        while self.running:
            try:
                chunk = self.read_chunk()
            except Exception as error:
                self.log(f"microphone read failed: {error}")
                break
            now = time.time()
            if chunk:
                frames.append(chunk)
                if peak_amplitude(chunk) >= SPEECH_PEAK:
                    speech_started = True
                    last_speech = now
            else:
                time.sleep(0.02)
            if not speech_started:
                if now - started >= COMMAND_WAIT_SECONDS:
                    break
                continue
            quiet_for = now - (last_speech or started)
            if quiet_for >= END_SILENCE_SECONDS or now - started >= MAX_COMMAND_SECONDS:
                break
        return b"".join(frames)

    def handle_route(self, routed) -> None:
        log_route(routed, self.settings)
        self.log(
            f"heard={routed.transcript!r} intent={routed.intent or 'none'} ignored={routed.ignored}"
        )
        if routed.ignored:
            return
        if routed.intent == "stop":
            self.speak("Theek hai sir")
            self.running = False
            return
        if routed.needs_song:
            answered = ask_song_name(speak=self.speak, listen=self.listen_answer, commands=self.commands)
            song = str(answered.get("heard") or "").strip()
            if answered.get("action") != "song" or not song:
                return
            self.play(song, [song])
            return
        if routed.intent in CONTROL_INTENTS:
            self.control(str(routed.intent))
            return
        if routed.intent == "forget_song":
            forgotten = self.music().forget_last(routed.song_query)
            self.speak(str(forgotten.get("reply") or "Sir, woh gaana saved nahi tha"))
            return
        if routed.intent == "wrong_song":
            self.music().replay_after_wrong(speak=self.speak, listen=self.listen_answer)
            return
        if routed.intent != "play":
            self.speak(str((self.commands.get("replies") or {}).get("unsupported") or "Sorry sir, yeh abhi nahi aata"))
            return
        queries = play_song_queries(routed, self.commands)
        self.play(best_query(queries), queries)

    def play(self, query: str, queries: list[str]) -> None:
        try:
            result = self.music().play_query_with_choice(
                query,
                open_browser=True,
                queries=queries,
                speak=self.speak,
                listen=self.listen_answer,
            )
        except (SpotifyError, YouTubeMusicError, RuntimeError, OSError) as error:
            self.log(f"play failed: {error}")
            if needs_internet(error):
                self.speak(INTERNET_REPLY, important=True)
            else:
                self.speak("Sorry sir, yeh gaana nahi mila", important=True)
            return
        if result.get("action") != "play":
            reply = str(result.get("reply") or "")
            if reply:
                self.speak(reply)
            self.log(f"song was not played: {result.get('reason') or result.get('action')}")
            return
        self.speak("Ji sir, abhi chalati hoon!")

    def control(self, action: str) -> None:
        try:
            result = self.music().control(action)
        except Exception as error:
            self.log(f"control failed: {error}")
            self.speak(control_reply(self.commands, action, False), important=True)
            return
        ok = bool(result.get("ok"))
        self.log(f"control {action} ok={ok} via={result.get('how')}")
        self.speak(control_reply(self.commands, action, ok), important=not ok)

    def handle_audio(self, pcm: bytes, *, wake_already: bool) -> None:
        if not pcm:
            return
        try:
            results = self.transcribe(pcm)
            self.internet_spoken = False
        except Exception as error:
            self.log(f"speech recognition failed: {error}")
            if needs_internet(error) or isinstance(error, RuntimeError):
                if not self.internet_spoken:
                    self.speak(INTERNET_REPLY, important=True)
                    self.internet_spoken = True
            return
        routed = route_heard(results, self.commands, wake_already=wake_already)
        if wake_already and only_wake_word(routed, self.commands):
            self.log("wake word only, listening for the command")
            answer = self.listen_answer()
            transcripts = [str(item) for item in answer.get("transcripts") or [] if str(item).strip()]
            if answer.get("status") != "heard" or not transcripts:
                return
            fake = {"en-IN": [{"transcript": text} for text in transcripts], "hi-IN": []}
            routed = route_heard(fake, self.commands, wake_already=True)
        self.handle_route(routed)

    def loop(self) -> None:
        if self.engine is None:
            self.engine = WakeWordEngine(SAMPLE_RATE)
        preroll: deque[bytes] = deque(maxlen=PREROLL_CHUNKS)
        last_mic_check = 0.0
        while self.running:
            now = time.time()
            if self.stream is None or (now - last_mic_check >= 2.0 and microphone_count() < 1):
                last_mic_check = now
                if not self.wait_for_mic():
                    return
                preroll.clear()
                self.engine.reset()
            try:
                chunk = self.read_chunk()
            except Exception as error:
                self.log(f"microphone dropped: {error}")
                self.close_mic()
                continue
            if not chunk:
                time.sleep(0.02)
                continue
            preroll.append(chunk)
            try:
                detected, _heard = self.engine.accept(chunk)
                if not detected:
                    detected = self.engine.partial_wake()
            except Exception as error:
                self.log(f"wake word failed: {error}")
                continue
            if not detected:
                continue
            if now - self.last_wake < WAKE_COOLDOWN:
                self.engine.reset()
                continue
            self.last_wake = now
            self.log("wake word detected")
            pcm = self.capture_command(list(preroll))
            self.engine.reset()
            preroll.clear()
            try:
                self.handle_audio(pcm, wake_already=True)
            except Exception as error:
                self.log(f"command failed: {error}")
                if needs_internet(error):
                    self.speak(INTERNET_REPLY, important=True)
                else:
                    self.speak("Sorry sir, yeh abhi nahi ho paya", important=True)
            if self.stream is not None:
                # Drop audio captured while Reaper was speaking.
                drain_until = time.time() + 0.4
                while time.time() < drain_until:
                    try:
                        self.read_chunk()
                    except Exception:
                        break
            self.engine.reset()

    def run(self) -> int:
        lock = InstanceLock()
        if not lock.acquire():
            write_log("second instance ignored")
            return 0
        try:
            self.log("reaper starting")
            try:
                self.engine = WakeWordEngine(SAMPLE_RATE)
            except Exception as error:
                self.log(f"wake models failed: {error}")
                self.speak(START_FAIL_REPLY, important=True)
                return 1
            self.loop()
            self.log("reaper stopped")
            return 0
        except Exception as error:
            self.log(f"reaper crashed: {error}")
            self.speak(START_FAIL_REPLY, important=True)
            return 1
        finally:
            self.close_mic()
            try:
                stop_watching()
            except Exception as error:
                write_log(f"ad watch stop failed: {error}")
            lock.release()


def main() -> int:
    if sys.platform != "win32":
        write_log("Reaper main app is for Windows.")
        return 1
    return ReaperApp().run()


if __name__ == "__main__":
    sys.exit(main())
