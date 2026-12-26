"""Load Reaper settings from config.json, or the example file if needed."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.json"
EXAMPLE_PATH = PROJECT_ROOT / "config.example.json"


def load_example() -> dict[str, Any]:
    with EXAMPLE_PATH.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise RuntimeError(f"Config file is not a JSON object: {EXAMPLE_PATH}")
    return data


def load_config() -> dict[str, Any]:
    path = CONFIG_PATH if CONFIG_PATH.exists() else EXAMPLE_PATH
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise RuntimeError(f"Config file is not a JSON object: {path}")
    return data


def save_config(data: dict[str, Any]) -> None:
    CONFIG_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


OLD_MAIN_VOICES = {
    "Puck",
    "Fenrir",
    "Aoede",
    "en-IN-NeerjaExpressiveNeural",
    "en-IN-PrabhatNeural",
    "hi-IN-SwaraNeural",
    "hi-IN-MadhurNeural",
}
OLD_STYLES = {
    "cheerful and energetic",
    "calm and confident",
}


def ensure_local_config() -> dict[str, Any]:
    """Create or update config.json so required keys such as gemini_api_key exist."""
    example = load_example()
    if not CONFIG_PATH.exists():
        shutil.copyfile(EXAMPLE_PATH, CONFIG_PATH)
        print(f"Created {CONFIG_PATH} from the example file.")
        return load_config()

    current = load_config()
    changed = False
    for key, value in example.items():
        if key not in current:
            current[key] = value
            changed = True
    if "gemini_api_key" not in current:
        current["gemini_api_key"] = ""
        changed = True
    if str(current.get("tts_voice") or "") in OLD_MAIN_VOICES:
        current["tts_voice"] = example["tts_voice"]
        changed = True
    if str(current.get("tts_style") or "") in OLD_STYLES:
        current["tts_style"] = example["tts_style"]
        changed = True
    if float(current.get("tts_live_timeout_seconds") or 0) < 5:
        current["tts_live_timeout_seconds"] = 5
        changed = True
    if float(current.get("wake_min_speech_ms") or 0) >= 350:
        current["wake_min_speech_ms"] = example.get("wake_min_speech_ms", 80)
        changed = True
    replies = current.get("replies")
    example_replies = example.get("replies")
    if isinstance(replies, dict) and isinstance(example_replies, dict):
        for key, phrases in example_replies.items():
            if key not in replies:
                replies[key] = phrases
                changed = True
                continue
            current_phrases = replies.get(key)
            if (
                isinstance(current_phrases, dict)
                and isinstance(phrases, dict)
                and current_phrases.get("roman")
                in {
                    "Ji sir, abhi chalati hoon",
                    "Ho gaya sir",
                    "Sorry sir, yeh gaana nahi mila",
                }
            ):
                current_phrases["roman"] = phrases.get("roman", current_phrases.get("roman"))
                changed = True
    if changed:
        save_config(current)
        print(f"Updated {CONFIG_PATH} with the current Reaper settings.")
    return current
