"""Automated Step 8 checks that do not need a microphone or a scheduled task."""

from __future__ import annotations

import argparse
import math
import struct
import sys
import threading
import time
from pathlib import Path

from core.ask import AcceptedAnswer, ask_did_you_mean, ask_question
from core.intent import load_commands, route_text
from core.song_match import choose_song
from core.mic_stream import SAMPLE_RATE
from core.runtime import (
    InstanceLock,
    attach_console_guard,
    needs_internet,
    pythonw_path,
    write_log,
)
from mic_test import SAMPLE_WIDTH, peak_amplitude
from reaper import (
    ANSWER_WAIT_SECONDS,
    known_command_text,
    only_wake_word,
    route_heard,
    session_action,
    speech_ms,
    wait_for_speak,
    wake_settings,
    with_wake_word,
)


def tone_frame(peak: int, freq: float = 180.0) -> bytes:
    samples = int(SAMPLE_RATE * 0.02)
    out = bytearray()
    for index in range(samples):
        value = int(peak * math.sin(2 * math.pi * freq * index / SAMPLE_RATE))
        out += struct.pack("<h", max(-32767, min(32767, value)))
    return bytes(out)


def silence_frame() -> bytes:
    return b"\x00\x00" * int(SAMPLE_RATE * 0.02)


def bursty_command_pcm() -> bytes:
    """Two seconds like the wake preroll: 500 ms of speech, clip peak 2500.

    Only some 20 ms slices reach peak 900. The old counter scored this as
    about 180 ms and rejected it as short_or_quiet.
    """
    frames = [silence_frame() for _ in range(20)]
    for index in range(25):
        frames.append(tone_frame(2500 if index % 3 == 0 else 550))
    frames.extend(silence_frame() for _ in range(55))
    return b"".join(frames)


def click_pcm() -> bytes:
    frames = [tone_frame(3000) for _ in range(3)]
    frames.extend(silence_frame() for _ in range(97))
    return b"".join(frames)


def short_wake_pcm() -> bytes:
    """Laptop logs show real रीपर wakes with speech_ms 100-340 and peak 1200-2100."""
    frames = [silence_frame() for _ in range(20)]
    frames.extend(tone_frame(1800) for _ in range(7))
    frames.extend(silence_frame() for _ in range(73))
    return b"".join(frames)


def quiet_pcm() -> bytes:
    return b"".join(tone_frame(400) for _ in range(40))


def check(name: str, ok: bool, detail: str = "") -> bool:
    if ok:
        print(f"  PASS: {name}")
        return True
    extra = f" ({detail})" if detail else ""
    print(f"  FAIL: {name}{extra}")
    return False


def run_checks() -> int:
    commands = load_commands()
    failed = 0

    print("Checking sleep, wake, and exit phrases...")
    for phrase in ("Reaper stop", "Reaper band ho jao", "Reaper so jao", "Reaper sleep"):
        if not check(phrase, session_action([phrase], commands, wake_already=False) == "sleep"):
            failed += 1
    for phrase in ("Reaper shuru ho jao", "Reaper start", "Reaper jaag jao", "Reaper on"):
        if not check(phrase, session_action([phrase], commands, wake_already=False) == "wake"):
            failed += 1
    for phrase in ("Reaper bilkul band ho jao", "Reaper exit", "Reaper off"):
        if not check(phrase, session_action([phrase], commands, wake_already=False) == "exit"):
            failed += 1
    if not check(
        "play sleep does not sleep",
        session_action(["Reaper play sleep"], commands, wake_already=False) is None,
    ):
        failed += 1
    for phrase in ("jaag jao", "jag jao", "shuru ho jao", "start", "जाग जाओ", "स्टार्ट"):
        if not check(
            f"offline wake {phrase}",
            session_action([phrase], commands, wake_already=True) == "wake",
        ):
            failed += 1
    for phrase in ("Reaper sleep", "Reaper so jao", "Reaper band ho jao", "Reaper stop"):
        routed = route_text(phrase, commands)
        if not check(
            f"{phrase} is sleep, not a song question",
            routed.intent == "stop" and not routed.needs_song,
            routed.intent or "none",
        ):
            failed += 1
    empty_choice = choose_song([], object(), commands, memory={})
    if not check(
        "empty play query asks which song",
        empty_choice.reply == "Kaunsa gaana, sir?",
        empty_choice.reply,
    ):
        failed += 1
    start = route_text("Reaper start", commands)
    if not check("Reaper start routes as wake", start.intent == "wake", start.intent or "none"):
        failed += 1
    jaag = route_text("Reaper jaag jao", commands)
    if not check("Reaper jaag jao routes as wake", jaag.intent == "wake", jaag.intent or "none"):
        failed += 1
    if not check("repair alone is not a command", not known_command_text("repair", commands)):
        failed += 1
    if not check("repair with a command still counts", known_command_text("repair gaana roko", commands)):
        failed += 1
    background = route_heard(
        {"en-IN": [{"transcript": "what time is it"}], "hi-IN": []},
        commands,
        wake_already=True,
    )
    if not check("background talk stays ignored", background.ignored):
        failed += 1

    print("Checking a command after the wake word...")
    follow = route_heard(
        {"en-IN": [{"transcript": "pause the song"}], "hi-IN": []},
        commands,
        wake_already=True,
    )
    if not check("pause after Reaper", follow.intent == "pause", follow.intent or "none"):
        failed += 1
    ignored = route_heard(
        {"en-IN": [{"transcript": "pause the song"}], "hi-IN": []},
        commands,
        wake_already=False,
    )
    if not check("pause without Reaper stays ignored", ignored.ignored):
        failed += 1

    print("Checking wake-only speech...")
    wake_only = route_text("Reaper", commands)
    if not check("Reaper alone waits for a command", only_wake_word(wake_only, commands)):
        failed += 1
    full = route_text("Reaper gaana roko", commands)
    if not check("Reaper gaana roko is a command", not only_wake_word(full, commands)):
        failed += 1
    mixed = route_heard(
        {"en-IN": [{"transcript": "Reaper"}, {"transcript": "what time is it"}], "hi-IN": []},
        commands,
        wake_already=False,
    )
    mixed.alternatives = ["Reaper", "what time is it"]
    if not check("background alternative does not cancel Reaper-only listen", only_wake_word(mixed, commands)):
        failed += 1
    background = route_heard(
        {"en-IN": [{"transcript": "pause the song"}], "hi-IN": []},
        commands,
        wake_already=False,
    )
    if not check("unmatched background talk stays silent", background.ignored):
        failed += 1
    badlo = route_text("Reaper gana badlo", commands)
    if not check("gana badlo is next", badlo.intent == "next", badlo.intent or "none"):
        failed += 1
    bajao = route_text("Reaper Liggi bajao", commands)
    if not check(
        "bajao is stripped from the song name",
        bajao.intent == "play" and bajao.song_query == "liggi",
        f"{bajao.intent} {bajao.song_query}",
    ):
        failed += 1
    baja_do = route_text("Reaper Liggi baja do", commands)
    if not check(
        "baja do is stripped from the song name",
        baja_do.intent == "play" and baja_do.song_query == "liggi",
        f"{baja_do.intent} {baja_do.song_query}",
    ):
        failed += 1

    print("Checking wake speech duration...")
    settings = wake_settings({})
    command_pcm = bursty_command_pcm()
    command_peak = peak_amplitude(command_pcm)
    command_voiced = speech_ms(command_pcm, int(settings["min_peak"]))
    if not check(
        "bursty command peak stays loud",
        command_peak >= 2000,
        str(command_peak),
    ):
        failed += 1
    if not check(
        "bursty command is long enough",
        command_voiced >= settings["min_speech_ms"],
        f"speech_ms={command_voiced}",
    ):
        failed += 1
    click_voiced = speech_ms(click_pcm(), int(settings["min_peak"]))
    if not check(
        "short click stays short",
        click_voiced < settings["min_speech_ms"],
        f"speech_ms={click_voiced}",
    ):
        failed += 1
    quiet_voiced = speech_ms(quiet_pcm(), int(settings["min_peak"]))
    if not check("quiet clip has no speech", quiet_voiced == 0, f"speech_ms={quiet_voiced}"):
        failed += 1
    short_wake = short_wake_pcm()
    short_voiced = speech_ms(short_wake, int(settings["min_peak"]))
    if not check(
        "laptop रीपर length is accepted",
        peak_amplitude(short_wake) >= 1200 and short_voiced >= settings["min_speech_ms"],
        f"speech_ms={short_voiced}",
    ):
        failed += 1
    if not check(
        "wake duration floor fits a real रीपर",
        settings["min_speech_ms"] <= 100 and settings["min_peak"] == 900,
        str(settings),
    ):
        failed += 1

    print("Checking follow-up questions...")
    replies = commands.get("replies") or {}
    short_questions = (
        str(replies.get("did_you_mean") or ""),
        str(replies.get("which_song") or ""),
        str(replies.get("which_artist_one") or ""),
        str(replies.get("ask_song") or ""),
    )
    if not check(
        "follow-up questions stay short",
        all(text and "{" not in text and " by " not in text.lower() for text in short_questions),
        " | ".join(short_questions),
    ):
        failed += 1
    asked: list[str] = []
    meant = ask_did_you_mean(
        "A Very Long Song Title That Should Not Be Spoken",
        "A Very Long Artist Name",
        speak=asked.append,
        listen=lambda: {"status": "heard", "transcripts": ["haan"]},
        commands=commands,
    )
    if not check(
        "did you mean does not speak the title",
        meant.get("action") == "yes" and asked == ["Yeh sahi hai, sir?"],
        str(asked),
    ):
        failed += 1
    log_file = Path(__file__).resolve().parent / "logs" / "reaper.log"
    before = log_file.read_text(encoding="utf-8") if log_file.exists() else ""
    unclear = ask_question(
        "Kaunsa gaana, sir?",
        [AcceptedAnswer(name="song", free_text=True)],
        speak=lambda _text: None,
        listen=lambda: {"status": "heard", "transcripts": ["maybe later"]},
        commands=commands,
    )
    after = log_file.read_text(encoding="utf-8") if log_file.exists() else ""
    logged = after[len(before) :]
    if not check(
        "unclear answer is logged with the heard text",
        unclear.get("action") == "unclear"
        and "answer rejected reason=unclear" in logged
        and "maybe later" in logged,
        logged.strip() or "no new log lines",
    ):
        failed += 1
    if not check("follow-up silence waits 8 seconds", ANSWER_WAIT_SECONDS == 8.0):
        failed += 1

    spoken = {"done": False}

    def slow_speak() -> None:
        time.sleep(0.3)
        spoken["done"] = True

    worker = threading.Thread(target=slow_speak)
    worker.start()
    wait_for_speak(worker, lambda _message: None)
    if not check("listen waits until speech finishes", spoken["done"] and not worker.is_alive()):
        failed += 1

    print("Checking wake-word prefix...")
    if not check("prefix", with_wake_word("agla gaana") == "Reaper agla gaana"):
        failed += 1

    print("Checking one instance lock...")
    first = InstanceLock("Local\\ReaperAssistantTest")
    second = InstanceLock("Local\\ReaperAssistantTest")
    try:
        first_ok = first.acquire()
        second_ok = second.acquire()
        if not check("first instance starts", first_ok):
            failed += 1
        if not check("second instance is refused", not second_ok):
            failed += 1
    finally:
        second.release()
        first.release()

    print("Checking internet errors and the log...")
    if not check("internet error", needs_internet(RuntimeError("Speech recognition needs internet"))):
        failed += 1
    log_file = Path(__file__).resolve().parent / "logs" / "reaper.log"
    write_log("step 8 check")
    if not check("log file", log_file.exists() and "step 8 check" in log_file.read_text(encoding="utf-8")):
        failed += 1

    print("Checking pythonw launch path...")
    if not check("pythonw name", pythonw_path().name.lower() == "pythonw.exe"):
        failed += 1

    print("Checking missing console streams...")
    old_out, old_err = sys.stdout, sys.stderr
    try:
        sys.stdout = None  # type: ignore[assignment]
        sys.stderr = None  # type: ignore[assignment]
        attach_console_guard()
        print("pythonw print check")
        guarded = sys.stdout is not None and sys.stderr is not None
    except Exception as error:
        guarded = False
        detail = str(error)
    else:
        detail = ""
    finally:
        sys.stdout = old_out
        sys.stderr = old_err
    if not check("print with no console", guarded, detail):
        failed += 1

    from autostart import task_command

    command = task_command()
    if not check("autostart uses pythonw", "pythonw.exe" in command and "reaper.py" in command, command):
        failed += 1

    if failed:
        print(f"FAIL: {failed} check(s) failed.")
        return 1
    print("PASS: every automated Step 8 check matched.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Check Step 8 silent startup helpers.")
    parser.add_argument("--check", action="store_true", help="Run the automated Step 8 checks.")
    args = parser.parse_args()
    if not args.check:
        print("Run python reaper_test.py --check")
        return 1
    return run_checks()


if __name__ == "__main__":
    sys.exit(main())
