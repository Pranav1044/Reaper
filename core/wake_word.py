"""Offline wake-word detection for Reaper, using Vosk."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from urllib.request import urlretrieve

from vosk import KaldiRecognizer, Model, SetLogLevel

SAMPLE_RATE = 16000
WAKE_WORD = "reaper"
MODEL_NAME = "vosk-model-small-en-us-0.15"
MODEL_URL = f"https://alphacephei.com/vosk/models/{MODEL_NAME}.zip"
GRAMMAR = '["reaper", "[unk]"]'

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODEL_DIR = PROJECT_ROOT / "models" / MODEL_NAME


def ensure_model(model_dir: Path = MODEL_DIR) -> Path:
    if (model_dir / "am" / "final.mdl").exists():
        return model_dir

    model_dir.parent.mkdir(parents=True, exist_ok=True)
    zip_path = model_dir.parent / f"{MODEL_NAME}.zip"
    print(f"Downloading the offline wake-word model to {zip_path} ...")
    urlretrieve(MODEL_URL, zip_path)
    print("Unpacking the wake-word model...")
    with zipfile.ZipFile(zip_path, "r") as archive:
        archive.extractall(model_dir.parent)
    zip_path.unlink(missing_ok=True)

    if not (model_dir / "am" / "final.mdl").exists():
        raise RuntimeError(f"The Vosk model was not found after download: {model_dir}")
    return model_dir


def load_recognizer(sample_rate: int = SAMPLE_RATE) -> KaldiRecognizer:
    SetLogLevel(-1)
    model = Model(str(ensure_model()))
    recognizer = KaldiRecognizer(model, sample_rate, GRAMMAR)
    recognizer.SetWords(True)
    return recognizer


def text_has_wake_word(text: str) -> bool:
    words = [part.strip("[]").lower() for part in text.split()]
    return WAKE_WORD in words


def result_text(payload: str) -> str:
    data = json.loads(payload)
    return str(data.get("text") or data.get("partial") or "").strip()
