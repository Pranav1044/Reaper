"""Press YouTube Music player buttons for pause, resume, next, and previous."""

from __future__ import annotations

from typing import Any

from skills.ad_watch import (
    BUTTON_CONTROL,
    AdWatcher,
    init_com,
    read_enabled,
    read_name,
)

PLAYER_BUTTONS = {
    "pause": "Pause",
    "resume": "Play",
    "next": "Next",
    "previous": "Previous",
}


def _with_player(callback):
    initialized = init_com()
    try:
        watcher = AdWatcher(speak=False)
        uia = watcher._automation()
        window = watcher._youtube_music_window(uia)
        if window is None:
            return callback(watcher, uia, None)
        return callback(watcher, uia, window)
    finally:
        if initialized:
            import comtypes

            comtypes.CoUninitialize()


def player_buttons() -> dict[str, Any]:
    def collect(watcher: AdWatcher, uia, window) -> dict[str, Any]:
        empty = {
            "title": "",
            "play": False,
            "pause": False,
            "next": False,
            "previous": False,
        }
        if window is None:
            return empty
        names = {name for _element, name, control in watcher._walk_names(window, uia) if control == BUTTON_CONTROL}
        return {
            "title": read_name(window) or "",
            "play": "Play" in names,
            "pause": "Pause" in names,
            "next": "Next" in names,
            "previous": "Previous" in names,
        }

    return _with_player(collect)


def player_status() -> str:
    buttons = player_buttons()
    if buttons.get("pause"):
        return "playing"
    if buttons.get("play"):
        return "paused"
    return ""


def press_player(action: str) -> bool:
    wanted = PLAYER_BUTTONS.get(action)
    if not wanted:
        raise RuntimeError(f"No YouTube Music button is mapped for action {action!r}.")

    def invoke(watcher: AdWatcher, uia, window) -> bool:
        if window is None:
            return False
        target = None
        for element, name, control in watcher._walk_names(window, uia):
            if control == BUTTON_CONTROL and name == wanted and read_enabled(element):
                target = element
                break
        if target is None:
            return False
        from comtypes.gen.UIAutomationClient import (
            IUIAutomationInvokePattern,
            UIA_InvokePatternId,
        )

        try:
            pattern = target.GetCurrentPattern(UIA_InvokePatternId)
        except Exception:
            return False
        if pattern is None:
            return False
        invoke_pattern = pattern.QueryInterface(IUIAutomationInvokePattern)
        invoke_pattern.Invoke()
        return True

    return bool(_with_player(invoke))
