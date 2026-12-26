"""Automated Step 8 checks that do not need a microphone or a scheduled task."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from core.intent import load_commands, route_text
from core.runtime import (
    InstanceLock,
    attach_console_guard,
    needs_internet,
    pythonw_path,
    write_log,
)
from reaper import known_command_text, only_wake_word, route_heard, session_action, with_wake_word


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
