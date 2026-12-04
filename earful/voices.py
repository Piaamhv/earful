"""Local voices: Kokoro (neural, natural) or macOS's built-in `say` voices. Nothing is sent online."""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import numpy as np
import requests
import soundfile as sf

from .config import KOKORO_MODEL, KOKORO_MODEL_URL, KOKORO_VOICES, KOKORO_VOICES_URL, MODELS_DIR

SAMPLE_RATE = 24_000

# Kokoro voice ids start with a language letter, then f/m for female/male.
KOKORO_LANGS = {
    "a": ("en-us", "American English"), "b": ("en-gb", "British English"), "e": ("es", "Spanish"),
    "f": ("fr-fr", "French"), "h": ("hi", "Hindi"), "i": ("it", "Italian"), "j": ("ja", "Japanese"),
    "p": ("pt-br", "Brazilian Portuguese"), "z": ("cmn", "Mandarin Chinese"),
}
# The nicest-sounding voices first in the picker.
KOKORO_FAVOURITES = ["af_heart", "am_michael", "af_bella", "am_fenrir", "bf_emma", "bm_george", "af_nicole", "am_puck"]


def clean_for_speech(text: str) -> str:
    text = re.sub(r"[*_#`>~]|\[|\]", "", text)  # markdown leftovers
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF☀-➿]", "", text)  # emojis
    return re.sub(r"\s+", " ", text).strip()


def split_sentences(text: str, max_chars: int = 280) -> list[str]:
    """Kokoro reads up to ~500 phonemes at once, so feed it sentence-sized pieces."""
    sentences = re.split(r"(?<=[.!?…])\s+", text)
    chunks, current = [], ""
    for sentence in sentences:
        while len(sentence) > max_chars:  # very long sentence: break at a comma or space
            cut = sentence.rfind(", ", 0, max_chars) + 1
            if cut < 40:
                cut = sentence.rfind(" ", 0, max_chars)
            if cut <= 0:
                cut = max_chars
            if current:
                chunks.append(current)
                current = ""
            chunks.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if current and len(current) + len(sentence) + 1 > max_chars:
            chunks.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        chunks.append(current)
    return [c for c in chunks if c]


# ---------------------------------------------------------------- Kokoro

def kokoro_ready() -> bool:
    return KOKORO_MODEL.exists() and KOKORO_VOICES.exists()


def download_kokoro(progress=None) -> None:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    files = [(KOKORO_VOICES_URL, KOKORO_VOICES), (KOKORO_MODEL_URL, KOKORO_MODEL)]
    for n, (url, dest) in enumerate(files):
        if dest.exists():
            continue
        tmp = dest.with_suffix(".part")
        with requests.get(url, stream=True, timeout=60) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length", 0)) or 1
            done = 0
            with open(tmp, "wb") as f:
                for block in r.iter_content(1 << 20):
                    f.write(block)
                    done += len(block)
                    if progress:
                        progress((n + done / total) / len(files), f"Downloading voices ({done >> 20} of {total >> 20} MB)…")
        tmp.replace(dest)


_kokoro = None
_kokoro_lock = threading.Lock()


def _get_kokoro():
    global _kokoro
    with _kokoro_lock:
        if _kokoro is None:
            if not kokoro_ready():
                download_kokoro()
            from kokoro_onnx import Kokoro

            _kokoro = Kokoro(str(KOKORO_MODEL), str(KOKORO_VOICES))
        return _kokoro


def kokoro_voices() -> list[dict]:
    if kokoro_ready():
        ids = _get_kokoro().get_voices()
    else:  # before the download: the well-known list
        ids = KOKORO_FAVOURITES
    ordered = [v for v in KOKORO_FAVOURITES if v in ids] + sorted(v for v in ids if v not in KOKORO_FAVOURITES)
    out = []
    for vid in ordered:
        lang = KOKORO_LANGS.get(vid[0], ("en-us", "English"))[1]
        gender = "female" if vid[1:2] == "f" else "male"
        out.append({"id": vid, "label": f"{vid.split('_', 1)[-1].title()} ({lang}, {gender})", "language": lang})
    return out


def kokoro_say(text: str, voice: str, speed: float = 1.0) -> np.ndarray:
    kokoro = _get_kokoro()
    lang = KOKORO_LANGS.get(voice[0], ("en-us", ""))[0]
    pieces = []
    for chunk in split_sentences(clean_for_speech(text)):
        samples, sr = kokoro.create(chunk, voice=voice, speed=speed, lang=lang)
        pieces.append(samples.astype(np.float32))
        pieces.append(np.zeros(int(0.12 * SAMPLE_RATE), dtype=np.float32))
    return np.concatenate(pieces) if pieces else np.zeros(1, dtype=np.float32)


# ---------------------------------------------------------------- macOS `say`

def macos_available() -> bool:
    return sys.platform == "darwin" and shutil.which("say") is not None


def macos_voices() -> list[dict]:
    if not macos_available():
        return []
    out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
    voices = []
    for line in out.splitlines():
        m = re.match(r"^(.+?)\s{2,}([a-z]{2}[_-][A-Za-z]+)\s", line)
        if m:
            name, locale = m.group(1).strip(), m.group(2)
            voices.append({"id": name, "label": f"{name} ({locale})", "language": locale})
    return voices


def macos_say(text: str, voice: str, speed: float = 1.0) -> np.ndarray:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "line.wav"
        rate = str(int(180 * speed))
        subprocess.run(
            ["say", "-v", voice, "-r", rate, "--file-format=WAVE", f"--data-format=LEF32@{SAMPLE_RATE}", "-o", str(out), clean_for_speech(text)],
            check=True,
        )
        samples, _ = sf.read(out, dtype="float32")
    if samples.ndim > 1:
        samples = samples.mean(axis=1)
    return samples


# ---------------------------------------------------------------- shared

def list_voices(engine: str) -> list[dict]:
    return macos_voices() if engine == "macos" else kokoro_voices()


def speak(engine: str, text: str, voice: str, speed: float = 1.0) -> np.ndarray:
    if engine == "macos":
        return macos_say(text, voice, speed)
    return kokoro_say(text, voice, speed)
