"""Step 8 main app: listen for Reaper with no Enter key and no console."""

from __future__ import annotations

import math
import os
import sys
import threading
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
    contains_phrase,
    detect_wake_word,
    intent_phrases,
    load_commands,
    log_route,
    normalize,
    play_song_queries,
    route_alternatives,
    strip_fillers,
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
ANSWER_WAIT_SECONDS = 8.0
SPEAK_WAIT_SECONDS = 30.0
MAX_COMMAND_SECONDS = 10.0
END_SILENCE_SECONDS = 0.9
SPEECH_PEAK = 700
MIC_RETRY_SECONDS = 2.0
CONTROL_INTENTS = ("pause", "resume", "next", "previous")
KNOWN_INTENTS = {
    "play",
    "pause",
    "resume",
    "next",
    "previous",
    "stop",
    "exit",
    "wake",
    "forget_song",
    "wrong_song",
}
REPLY_KEYS = {
    "pause": "paused",
    "resume": "resumed",
    "next": "next",
    "previous": "previous",
}
SLEEP_REPLY = "Ji sir, main so rahi hoon"
WAKE_REPLY = "Ji sir, main sun rahi hoon"
ALREADY_AWAKE_REPLY = "Ji sir, main pehle se sun rahi hoon"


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


def wake_settings(config: dict[str, Any]) -> dict[str, float]:
    return {
        "min_confidence": float(config.get("wake_min_confidence") or 0.8),
        "min_speech_ms": float(config.get("wake_min_speech_ms") or 350),
        "min_peak": float(config.get("wake_min_peak") or 900),
    }


FRAME_MS = 20
SPEECH_RMS_RATIO = 0.18
SPEECH_RMS_FLOOR = 40.0


def frame_rms(pcm: bytes) -> float:
    usable = pcm[: len(pcm) - (len(pcm) % SAMPLE_WIDTH)]
    if not usable:
        return 0.0
    samples = memoryview(usable).cast("h")
    total = 0.0
    for sample in samples:
        total += float(sample) * float(sample)
    return math.sqrt(total / len(samples))


def speech_ms(pcm: bytes, peak_limit: int) -> int:
    """Count voiced milliseconds. peak_limit is the clip quietness floor.

    Speech is bursty: a real command can peak at 2000-3700 while most 20 ms
    slices stay below wake_min_peak. Count a frame when its RMS is close to
    the loudest frame in this clip, not when that slice independently hits
    the clip-level peak gate.
    """
    frame = int(SAMPLE_RATE * (FRAME_MS / 1000.0)) * SAMPLE_WIDTH
    if frame <= 0 or not pcm:
        return 0
    if peak_amplitude(pcm) < peak_limit:
        return 0
    rms_values = [
        frame_rms(pcm[start : start + frame])
        for start in range(0, len(pcm) - frame + 1, frame)
    ]
    if not rms_values:
        return 0
    loudest = max(rms_values)
    if loudest <= 0:
        return 0
    floor = max(loudest * SPEECH_RMS_RATIO, SPEECH_RMS_FLOOR)
    return sum(FRAME_MS for rms in rms_values if rms >= floor)


def play_listen_beep() -> None:
    try:
        import winsound

        winsound.Beep(880, 160)
    except Exception:
        pass


def wait_for_speak(worker: threading.Thread, log) -> None:
    """Return only after speech finishes, so the next listen cannot hear Reaper."""
    worker.join(SPEAK_WAIT_SECONDS)
    if worker.is_alive():
        log("speak still playing, waiting until it finishes")
        worker.join()


def remainder_text(text: str, commands: dict[str, Any], wake_already: bool) -> str | None:
    normalized = normalize(text)
    if not normalized:
        return None
    rest, heard = detect_wake_word(normalized, commands)
    if heard:
        return rest
    if wake_already:
        return normalized
    return None


def exact_phrase(remainder: str, phrases: list[str], commands: dict[str, Any]) -> bool:
    cleaned = strip_fillers(remainder, commands)
    return cleaned in phrases or remainder in phrases


def phrase_matches(remainder: str, phrases: list[str], commands: dict[str, Any]) -> bool:
    """Short English words must be the whole command. Longer phrases may sit inside it."""
    cleaned = strip_fillers(remainder, commands)
    for phrase in phrases:
        if " " not in phrase and len(phrase) <= 5:
            if cleaned == phrase or remainder == phrase:
                return True
            continue
        if contains_phrase(remainder, phrase):
            return True
    return False


def session_action(
    texts: list[str],
    commands: dict[str, Any],
    *,
    wake_already: bool,
) -> str | None:
    exit_phrases = intent_phrases(commands, "exit")
    sleep_phrases = intent_phrases(commands, "stop")
    wake_phrases = intent_phrases(commands, "wake")
    for text in texts:
        rest = remainder_text(text, commands, wake_already)
        if rest is None:
            continue
        if phrase_matches(rest, exit_phrases, commands):
            return "exit"
        if phrase_matches(rest, sleep_phrases, commands):
            return "sleep"
        if phrase_matches(rest, wake_phrases, commands):
            return "wake"
    return None


def known_command_text(text: str, commands: dict[str, Any]) -> bool:
    from core.intent import route_text

    trial = text if detect_wake_word(normalize(text), commands)[1] else with_wake_word(text)
    if session_action([trial], commands, wake_already=True):
        return True
    routed = route_text(trial, commands)
    return bool(routed.needs_song or routed.intent in KNOWN_INTENTS)


def with_wake_word(text: str) -> str:
    cleaned = text.strip()
    if not cleaned:
        return "reaper"
    normalized = normalize(cleaned)
    if normalized.startswith("reaper ") or normalized == "reaper":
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
    heard = []
    for text in all_transcripts(results):
        if known_command_text(text, commands):
            heard.append(with_wake_word(text))
    if not heard:
        routed.ignored = True
        routed.intent = None
        routed.alternatives = all_transcripts(results)
        return routed
    fake = {"en-IN": [{"transcript": text} for text in heard], "hi-IN": []}
    routed = route_alternatives(fake, commands)
    routed.alternatives = all_transcripts(results)
    return routed


def only_wake_word(routed, commands: dict[str, Any]) -> bool:
    texts = list(routed.alternatives) or ([routed.transcript] if routed.transcript else [])
    if not texts:
        return True
    heard_wake = False
    for text in texts:
        remainder, heard = detect_wake_word(normalize(text), commands)
        if not heard:
            continue
        heard_wake = True
        if command_follows(remainder, commands) or session_action(
            [text], commands, wake_already=False
        ):
            return False
    return heard_wake


def valid_command(routed) -> bool:
    if routed.ignored or routed.needs_song:
        return bool(routed.needs_song and not routed.ignored)
    return routed.intent in KNOWN_INTENTS


class ReaperApp:
    def __init__(self) -> None:
        self.settings = ensure_local_config()
        self.commands = load_commands(self.settings)
        self.sensitivity = wake_settings(self.settings)
        self.voice = None
        self.client: SpotifyClient | None = None
        self.engine: WakeWordEngine | None = None
        self.stream: MicrophoneStream | None = None
        self.running = True
        self.asleep = False
        self.pending_session: str | None = None
        self.mic_spoken = False
        self.internet_spoken = False
        self.last_wake = 0.0

    def log(self, message: str) -> None:
        write_log(message, self.settings)

    def speak(self, text: str, important: bool = False) -> None:
        if not text:
            return
        self.log(f"speak {text}")

        def run_speak() -> None:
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

        worker = threading.Thread(target=run_speak, daemon=True)
        worker.start()
        wait_for_speak(worker, self.log)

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
            self.log("listening")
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

    def drain_mic(self, seconds: float = 0.4) -> None:
        if self.stream is None:
            return
        drain_until = time.time() + seconds
        while time.time() < drain_until:
            try:
                self.read_chunk()
            except Exception:
                break

    def listen_answer(self) -> dict[str, Any]:
        if self.stream is None and not self.open_mic():
            return {"status": "timeout", "transcripts": []}
        assert self.stream is not None
        self.drain_mic()
        captured = collect_answer_pcm(self.stream.read, silence_seconds=ANSWER_WAIT_SECONDS)
        if captured.get("status") != "heard" or not captured.get("pcm"):
            self.log("answer listen timeout")
            return {"status": "timeout", "transcripts": [], "pcm": b""}
        try:
            results = self.transcribe(captured["pcm"])
        except Exception as error:
            self.log(f"answer listen failed: {error}")
            if needs_internet(error):
                self.speak(INTERNET_REPLY, important=True)
            return {"status": "timeout", "transcripts": []}
        transcripts = all_transcripts(results)
        self.log(f"answer heard={' | '.join(transcripts) or '(nothing)'}")
        action = session_action(transcripts, self.commands, wake_already=True)
        if action in {"sleep", "exit"}:
            self.pending_session = action
            return {"status": "heard", "transcripts": ["rehne do"], "pcm": captured["pcm"]}
        return {
            "status": "heard",
            "transcripts": transcripts,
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

    def apply_session(self, action: str) -> bool:
        if action == "exit":
            self.log("exit")
            self.running = False
            self.asleep = False
            stop_watching()
            return True
        if action == "sleep":
            self.asleep = True
            self.pending_session = None
            stop_watching()
            self.log("sleep")
            self.speak(SLEEP_REPLY)
            return True
        if action == "wake":
            if self.asleep:
                self.asleep = False
                self.log("wake")
                self.speak(WAKE_REPLY)
                return True
            self.log("already awake")
            self.speak(ALREADY_AWAKE_REPLY)
            return True
        return False

    def handle_route(self, routed) -> None:
        log_route(routed, self.settings)
        self.log(
            f"heard={routed.transcript!r} intent={routed.intent or 'none'} ignored={routed.ignored}"
        )
        texts = list(routed.alternatives) or ([routed.transcript] if routed.transcript else [])
        action = session_action(texts, self.commands, wake_already=True)
        if not action and routed.intent == "stop":
            action = "sleep"
        elif not action and routed.intent in {"exit", "wake"}:
            action = str(routed.intent)
        if action and self.apply_session(action):
            return
        if self.pending_session and self.apply_session(self.pending_session):
            return
        if routed.intent in {"stop", "exit", "wake"}:
            self.log(f"session command handled intent={routed.intent}")
            return
        if not valid_command(routed):
            self.log(
                "false_wake reason=no_command "
                f"heard={routed.transcript!r} alternatives={' | '.join(texts)}"
            )
            return
        if routed.needs_song:
            answered = ask_song_name(speak=self.speak, listen=self.listen_answer, commands=self.commands)
            if self.pending_session and self.apply_session(self.pending_session):
                return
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
            if self.pending_session:
                self.apply_session(self.pending_session)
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
        if self.pending_session and self.apply_session(self.pending_session):
            return
        if result.get("action") != "play":
            reply = str(result.get("reply") or "")
            if reply and result.get("action") not in {"timeout", "cancel", "unclear"}:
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

    def handle_audio(self, pcm: bytes) -> None:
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
        routed = route_heard(results, self.commands, wake_already=False)
        if only_wake_word(routed, self.commands):
            self.log("wake word only, listening for the command")
            play_listen_beep()
            answer = self.listen_answer()
            if self.pending_session and self.apply_session(self.pending_session):
                return
            transcripts = [str(item) for item in answer.get("transcripts") or [] if str(item).strip()]
            if answer.get("status") != "heard" or not transcripts:
                self.log("false_wake reason=no_command heard=''")
                return
            fake = {"en-IN": [{"transcript": text} for text in transcripts], "hi-IN": []}
            routed = route_heard(fake, self.commands, wake_already=True)
        self.handle_route(routed)

    def handle_sleep_audio(self, pcm: bytes) -> None:
        if self.engine is None or not pcm:
            return
        texts = self.engine.offline_texts(pcm)
        self.log(f"sleep_offline heard={' | '.join(texts) or '(nothing)'}")
        action = session_action(texts, self.commands, wake_already=True)
        if action in {"wake", "exit"}:
            self.apply_session(action)
            return
        self.log(f"false_wake reason=asleep heard={' | '.join(texts)}")

    def wake_allowed(self, pcm: bytes) -> bool:
        peak = peak_amplitude(pcm)
        voiced = speech_ms(pcm, int(self.sensitivity["min_peak"]))
        confidence = None if self.engine is None else self.engine.last_confidence
        text = "" if self.engine is None else self.engine.last_text
        self.log(
            "wake_candidate "
            f"text={text!r} conf={confidence} peak={peak} speech_ms={voiced} asleep={self.asleep}"
        )
        if peak < self.sensitivity["min_peak"] or voiced < self.sensitivity["min_speech_ms"]:
            self.log("false_wake reason=short_or_quiet")
            return False
        if confidence is not None and confidence < self.sensitivity["min_confidence"]:
            self.log("false_wake reason=low_confidence")
            return False
        return True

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
            except Exception as error:
                self.log(f"wake word failed: {error}")
                continue
            if not detected:
                continue
            if now - self.last_wake < WAKE_COOLDOWN:
                self.engine.reset()
                continue
            candidate = b"".join(preroll)
            if not self.wake_allowed(candidate):
                self.engine.reset()
                preroll.clear()
                continue
            self.last_wake = now
            pcm = self.capture_command(list(preroll))
            self.engine.reset()
            preroll.clear()
            try:
                if self.asleep:
                    self.handle_sleep_audio(pcm)
                else:
                    self.handle_audio(pcm)
            except Exception as error:
                self.log(f"command failed: {error}")
                if needs_internet(error):
                    self.speak(INTERNET_REPLY, important=True)
            if self.stream is not None:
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
            self.log(f"reaper starting pid={os.getpid()}")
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
