"""Offline wake-word detection for Reaper, using English and Hindi Vosk models."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from urllib.request import urlretrieve

from vosk import KaldiRecognizer, Model, SetLogLevel

SAMPLE_RATE = 16000
WAKE_WORD = "reaper"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = PROJECT_ROOT / "models"

MODEL_SPECS = (
    {
        "label": "English",
        "name": "vosk-model-small-en-us-0.15",
        "grammar": '["reaper", "[unk]"]',
        "wake_forms": {"reaper"},
        "session_grammar": (
            '["reaper jaag jao", "jaag jao", "reaper jag jao", "jag jao", '
            '"reaper jaago", "jaago", "reaper shuru ho jao", "shuru ho jao", '
            '"reaper start", "start", "reaper on", "on", "reaper sleep", "sleep", '
            '"reaper stop", "stop", "[unk]"]'
        ),
    },
    {
        "label": "Hindi",
        "name": "vosk-model-small-hi-0.22",
        "grammar": '["रीपर", "[unk]"]',
        "wake_forms": {"रीपर"},
        "session_grammar": (
            '["रीपर जाग जाओ", "जाग जाओ", "रीपर जागो", "जागो", '
            '"रीपर शुरू हो जाओ", "शुरू हो जाओ", "रीपर स्टार्ट", "स्टार्ट", '
            '"रीपर बंद हो जाओ", "बंद हो जाओ", "रीपर सो जाओ", "सो जाओ", "[unk]"]'
        ),
    },
)


def model_dir(model_name: str) -> Path:
    return MODELS_DIR / model_name


def ensure_model(model_name: str) -> Path:
    destination = model_dir(model_name)
    if (destination / "am" / "final.mdl").exists():
        return destination

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = MODELS_DIR / f"{model_name}.zip"
    url = f"https://alphacephei.com/vosk/models/{model_name}.zip"
    print(f"Downloading the {model_name} model...")
    urlretrieve(url, zip_path)
    print(f"Unpacking {model_name}...")
    with zipfile.ZipFile(zip_path, "r") as archive:
        archive.extractall(MODELS_DIR)
    zip_path.unlink(missing_ok=True)

    if not (destination / "am" / "final.mdl").exists():
        raise RuntimeError(f"The Vosk model was not found after download: {destination}")
    return destination


def ensure_models() -> None:
    for spec in MODEL_SPECS:
        ensure_model(spec["name"])


def result_text(payload: str) -> str:
    data = json.loads(payload)
    return str(data.get("text") or data.get("partial") or "").strip()


def wake_confidence(payload: str, wake_forms: set[str]) -> float | None:
    data = json.loads(payload)
    scores: list[float] = []
    for item in data.get("result") or []:
        word = str(item.get("word") or "").strip("[]")
        if word in wake_forms or word.lower() in wake_forms:
            try:
                scores.append(float(item.get("conf")))
            except (TypeError, ValueError):
                continue
    if not scores:
        return None
    return max(scores)


def text_has_wake_word(text: str, wake_forms: set[str] | None = None) -> bool:
    forms = wake_forms or {"reaper", "रीपर"}
    words = [part.strip("[]") for part in text.split()]
    lowered = [word.lower() for word in words]
    return any(form in words or form in lowered for form in forms)


class WakeWordEngine:
    def __init__(self, sample_rate: int = SAMPLE_RATE) -> None:
        SetLogLevel(-1)
        ensure_models()
        self.sample_rate = sample_rate
        self._models: dict[str, Model] = {}
        self._recognizers: list[tuple[dict, KaldiRecognizer]] = []
        self.last_confidence: float | None = None
        self.last_text = ""
        for spec in MODEL_SPECS:
            model = Model(str(model_dir(spec["name"])))
            self._models[spec["name"]] = model
            recognizer = KaldiRecognizer(model, sample_rate, spec["grammar"])
            recognizer.SetWords(True)
            self._recognizers.append((spec, recognizer))

    def accept(self, chunk: bytes) -> tuple[bool, list[str]]:
        detected = False
        heard: list[str] = []
        self.last_confidence = None
        self.last_text = ""
        for spec, recognizer in self._recognizers:
            if not recognizer.AcceptWaveform(chunk):
                continue
            payload = recognizer.Result()
            text = result_text(payload)
            if not text:
                continue
            heard.append(f"{spec['label']}: {text}")
            if text_has_wake_word(text, spec["wake_forms"]):
                detected = True
                self.last_text = text
                confidence = wake_confidence(payload, spec["wake_forms"])
                if confidence is not None:
                    self.last_confidence = confidence
        return detected, heard

    def finish(self) -> tuple[bool, list[str]]:
        detected = False
        heard: list[str] = []
        for spec, recognizer in self._recognizers:
            text = result_text(recognizer.FinalResult())
            if not text:
                continue
            heard.append(f"{spec['label']}: {text}")
            if text_has_wake_word(text, spec["wake_forms"]):
                detected = True
        return detected, heard

    def partial_wake(self) -> bool:
        """True when a live partial result already contains the wake word."""
        for spec, recognizer in self._recognizers:
            text = result_text(recognizer.PartialResult())
            if text and text_has_wake_word(text, spec["wake_forms"]):
                return True
        return False

    def offline_texts(self, pcm: bytes) -> list[str]:
        """Recognize speech offline. This does not use the internet."""
        texts: list[str] = []
        for spec in MODEL_SPECS:
            model = self._models.get(spec["name"])
            if model is None:
                continue
            for grammar in (spec.get("session_grammar"), None):
                try:
                    if grammar:
                        recognizer = KaldiRecognizer(model, self.sample_rate, grammar)
                    else:
                        recognizer = KaldiRecognizer(model, self.sample_rate)
                    recognizer.AcceptWaveform(pcm)
                    text = result_text(recognizer.FinalResult())
                except Exception:
                    continue
                if text and text not in {"[unk]"} and text not in texts:
                    texts.append(text)
        return texts

    def reset(self) -> None:
        self.last_confidence = None
        self.last_text = ""
        for _, recognizer in self._recognizers:
            recognizer.Reset()
