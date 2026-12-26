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
    if changed:
        save_config(current)
        print(f"Updated {CONFIG_PATH} with missing settings, including gemini_api_key.")
    return current
