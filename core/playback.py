"""Pause, resume, next, and previous for the current Windows media session."""

from __future__ import annotations

import time
from typing import Any, Callable

from core.media_keys import send_action
from core.media_session import current_session, session_command, session_label

CONTROL_ACTIONS = ("pause", "resume", "next", "previous")
PAUSED_STATUSES = {"paused", "stopped", "closed"}
PLAYING_STATUSES = {"playing", "opened", "changing"}
SETTLE_SECONDS = 0.6
WAIT_SECONDS = 6.0

SessionReader = Callable[[], dict[str, str]]
SessionSender = Callable[[str], bool]
KeySender = Callable[[str], None]
PlayerPress = Callable[[str], bool]
PlayerStatus = Callable[[], str]


def normalize_status(status: str) -> str:
    return str(status or "").strip().lower()


def is_paused(status: str) -> bool:
    return normalize_status(status) in PAUSED_STATUSES


def is_playing(status: str) -> bool:
    return normalize_status(status) in PLAYING_STATUSES


def planned_control(action: str, status: str) -> str:
    """Decide whether a control should run, stay put, or fall back to a toggle."""
    if action not in CONTROL_ACTIONS:
        raise RuntimeError(f"No playback control is mapped for action {action!r}.")
    current = normalize_status(status)
    if action == "pause":
        if is_paused(current):
            return "noop"
        return "pause"
    if action == "resume":
        if is_playing(current):
            return "noop"
        return "resume"
    return action


def _wait_for(
    reader: SessionReader,
    wanted: Callable[[dict[str, str]], bool],
    timeout: float = WAIT_SECONDS,
) -> dict[str, str]:
    deadline = time.time() + timeout
    last = reader()
    while time.time() < deadline:
        last = reader()
        if wanted(last):
            return last
        time.sleep(0.4)
    return last


def apply_control(
    action: str,
    *,
    reader: SessionReader | None = None,
    session_sender: SessionSender | None = None,
    key_sender: KeySender | None = None,
    player_press: PlayerPress | None = None,
    player_status: PlayerStatus | None = None,
    settle_seconds: float = SETTLE_SECONDS,
    wait_seconds: float = WAIT_SECONDS,
) -> dict[str, Any]:
    """Run one playback control and report the media session before and after."""
    if action not in CONTROL_ACTIONS:
        raise RuntimeError(f"No playback control is mapped for action {action!r}.")

    raw_read = reader or current_session
    send_session = session_sender or session_command
    send_key = key_sender or send_action

    def read() -> dict[str, str]:
        session = dict(raw_read())
        if not str(session.get("status") or "").strip() and player_status is not None:
            session["status"] = str(player_status() or "")
        return session

    before = read()
    plan = planned_control(action, str(before.get("status") or ""))
    how = "none"
    if plan == "noop":
        after = before
        ok = True
    else:
        pressed = False
        if player_press is not None:
            try:
                pressed = bool(player_press(plan))
            except Exception:
                pressed = False
        sent = False
        if not pressed:
            try:
                sent = bool(send_session(plan))
            except Exception:
                sent = False
        if pressed:
            how = "player"
        elif sent:
            how = "session"
        else:
            how = "media_key"
            send_key(plan)
        if settle_seconds > 0:
            time.sleep(settle_seconds)
        after = _after_control(action, before, read, wait_seconds)
        ok = _control_ok(action, before, after)

        if not ok and how in {"player", "session"}:
            send_key(plan)
            how = f"{how}+media_key"
            if settle_seconds > 0:
                time.sleep(settle_seconds)
            after = _after_control(action, before, read, wait_seconds)
            ok = _control_ok(action, before, after)

    return {
        "action": action,
        "plan": plan,
        "how": how,
        "ok": ok,
        "before": before,
        "after": after,
        "before_label": session_label(before),
        "after_label": session_label(after),
    }


def _after_control(
    action: str,
    before: dict[str, str],
    reader: SessionReader,
    wait_seconds: float,
) -> dict[str, str]:
    if action == "pause":
        return _wait_for(
            reader,
            lambda session: is_paused(str(session.get("status") or "")),
            timeout=wait_seconds,
        )
    if action == "resume":
        return _wait_for(
            reader,
            lambda session: is_playing(str(session.get("status") or "")),
            timeout=wait_seconds,
        )
    title_before = str(before.get("title") or "")
    return _wait_for(
        reader,
        lambda session: bool(str(session.get("title") or ""))
        and str(session.get("title") or "") != title_before,
        timeout=min(wait_seconds, 4.0) if wait_seconds else 0.0,
    )


def _control_ok(action: str, before: dict[str, str], after: dict[str, str]) -> bool:
    status = str(after.get("status") or "")
    if action == "pause":
        return is_paused(status)
    if action == "resume":
        return is_playing(status)
    if action == "next":
        title_after = str(after.get("title") or "")
        title_before = str(before.get("title") or "")
        if title_after and title_before:
            return title_after != title_before
        return is_playing(status)
    if action == "previous":
        title_after = str(after.get("title") or "")
        title_before = str(before.get("title") or "")
        if title_after and title_after != title_before:
            return True
        # YouTube Music often restarts the same song on previous.
        return bool(title_after or status) and (is_playing(status) or is_paused(status))
    return False
