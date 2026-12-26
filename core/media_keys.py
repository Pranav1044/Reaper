"""Windows media keys for pause, resume, next, and previous."""

from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes

VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
INPUT_KEYBOARD = 1

ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", INPUTUNION),
    ]


def _send_vk(vk: int) -> None:
    if sys.platform != "win32":
        raise RuntimeError("Windows media keys are only available on Windows.")
    extra = ULONG_PTR(0)
    user32 = ctypes.windll.user32
    user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
    user32.SendInput.restype = wintypes.UINT
    down = INPUT(
        type=INPUT_KEYBOARD,
        union=INPUTUNION(
            ki=KEYBDINPUT(vk, 0, KEYEVENTF_EXTENDEDKEY, 0, extra),
        ),
    )
    up = INPUT(
        type=INPUT_KEYBOARD,
        union=INPUTUNION(
            ki=KEYBDINPUT(vk, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0, extra),
        ),
    )
    inputs = (INPUT * 2)(down, up)
    sent = user32.SendInput(2, inputs, ctypes.sizeof(INPUT))
    if sent != 2:
        raise RuntimeError("Windows did not accept the media key.")
    time.sleep(0.15)


def play_pause() -> None:
    _send_vk(VK_MEDIA_PLAY_PAUSE)


def pause() -> None:
    play_pause()


def resume() -> None:
    play_pause()


def next_track() -> None:
    _send_vk(VK_MEDIA_NEXT_TRACK)


def previous_track() -> None:
    _send_vk(VK_MEDIA_PREV_TRACK)


def send_action(action: str) -> None:
    if action in {"pause", "resume"}:
        play_pause()
        return
    if action == "next":
        next_track()
        return
    if action == "previous":
        previous_track()
        return
    raise RuntimeError(f"No media key is mapped for action {action!r}.")
