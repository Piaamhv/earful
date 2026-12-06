"""Voices. Local: Kokoro (natural neural voices, 9 languages); for Persian, Ava (fast, natural) and
Chatterbox with Gooya's Persian weights (most natural, emotional, can copy a voice from a clip),
plus Piper (basic offline Persian). Online, optional: Gemini, OpenAI, ElevenLabs and Azure voices
(online_voices.py); only the line of script being spoken is sent, with your own keys."""
from __future__ import annotations

import re
import threading
import time

import numpy as np
import requests

from . import jobctl, localtts, online_voices
from .config import KOKORO_MODEL, KOKORO_MODEL_URL, KOKORO_VOICES, KOKORO_VOICES_URL, MODELS_DIR, load_settings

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
    sentences = re.split(r"(?<=[.!?…؟])\s+", text)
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


# ---------------------------------------------------------------- Piper (Persian)
# Kokoro has no Persian voices, so Farsi episodes use Piper: also free, local and offline.
PIPER_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
PIPER_VOICES = {  # id -> (repo path, display name)
    "fa_IR-amir-medium": ("fa/fa_IR/amir/medium", "Amir"),
    "fa_IR-gyro-medium": ("fa/fa_IR/gyro/medium", "Gyro"),
    "fa_IR-ganji-medium": ("fa/fa_IR/ganji/medium", "Ganji"),
    "fa_IR-ganji_adabi-medium": ("fa/fa_IR/ganji_adabi/medium", "Ganji (literary)"),
    "fa_IR-reza_ibrahim-medium": ("fa/fa_IR/reza_ibrahim/medium", "Reza & Ibrahim"),
    "fa_IR-magnoliasis-medium": ("fa/fa_IR/magnoliasis/medium", "Magnolia"),
}
_piper: dict = {}
_piper_lock = threading.Lock()


def piper_ready(vid: str) -> bool:
    return (MODELS_DIR / "piper" / f"{vid}.onnx").exists() and (MODELS_DIR / "piper" / f"{vid}.onnx.json").exists()


def download_piper(vid: str, progress=None) -> None:
    folder = MODELS_DIR / "piper"
    folder.mkdir(parents=True, exist_ok=True)
    path, name = PIPER_VOICES[vid]
    for suffix in (".onnx.json", ".onnx"):
        dest = folder / f"{vid}{suffix}"
        if dest.exists():
            continue
        tmp = dest.with_suffix(dest.suffix + ".part")
        with requests.get(f"{PIPER_BASE}/{path}/{vid}{suffix}", stream=True, timeout=60) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length", 0)) or 1
            done = 0
            with open(tmp, "wb") as f:
                for block in r.iter_content(1 << 20):
                    f.write(block)
                    done += len(block)
                    if progress:
                        progress(done / total, f"Downloading the Persian voice {name} ({done >> 20} of {total >> 20} MB)…")
        tmp.replace(dest)


def _get_piper(vid: str):
    with _piper_lock:
        if vid not in _piper:
            if not piper_ready(vid):
                download_piper(vid)
            try:
                from piper_tts import PiperVoice
            except ImportError:  # older package name
                from piper import PiperVoice
            _piper[vid] = PiperVoice.load(str(MODELS_DIR / "piper" / f"{vid}.onnx"))
        return _piper[vid]


def _resample(samples: np.ndarray, sr: int) -> np.ndarray:
    if sr == SAMPLE_RATE or not samples.size:
        return samples.astype(np.float32)
    n = int(round(len(samples) * SAMPLE_RATE / sr))
    return np.interp(np.linspace(0, len(samples) - 1, n), np.arange(len(samples)), samples).astype(np.float32)


def piper_say(text: str, vid: str, speed: float = 1.0) -> np.ndarray:
    try:
        from piper_tts import SynthesisConfig
    except ImportError:
        from piper import SynthesisConfig
    voice = _get_piper(vid)
    cfg = SynthesisConfig(length_scale=1.0 / max(0.5, speed), noise_scale=0.7, noise_w_scale=0.9)
    pieces = []
    for chunk in voice.synthesize(clean_for_speech(text), syn_config=cfg):
        pieces.append(_resample(chunk.audio_float_array, chunk.sample_rate))
        pieces.append(np.zeros(int(0.12 * SAMPLE_RATE), dtype=np.float32))
    return np.concatenate(pieces) if pieces else np.zeros(1, dtype=np.float32)


# ---------------------------------------------------------------- online voices (Gemini, OpenAI, ElevenLabs, Azure)
# They live in online_voices.py: tried in the order of your list in Settings, with automatic backup.
VoiceSetupError = online_voices.VoiceSetupError


# ---------------------------------------------------------------- shared
# Which voices fit which episode language (Kokoro voice ids start with a language letter).
LANGUAGE_VOICES = {
    "English": ("a", "b"), "Spanish": ("e",), "French": ("f",), "Italian": ("i",),
    "Portuguese": ("p",), "Hindi": ("h",), "Japanese": ("j",), "Chinese": ("z",), "Persian": ("piper",),
}


def persian_voices() -> list[dict]:
    """Best first: your online voice services (most expressive), local Ava and Chatterbox, basic Piper."""
    def note(engine: str) -> str:
        return "" if localtts.installed(engine) else f" · installs {localtts.ENGINES[engine]['size']} first"

    local = [{"id": "ava:ava", "label": f"Ava · natural, fast{note('ava')}", "language": "Persian", "engine": "ava",
              "ready": localtts.installed("ava")}]
    for stem, label in localtts.chatterbox_voices():
        local.append({"id": f"chatterbox:{stem}", "label": f"{label} · Chatterbox, most natural{note('chatterbox')}",
                      "language": "Persian", "engine": "chatterbox", "ready": localtts.installed("chatterbox")})
    online = online_voices.voices_for("Persian")
    ready = [v for v in online if v["ready"]]
    out = ready + local + [v for v in online if not v["ready"]]
    out += [{"id": f"piper:{vid}", "label": f"{name} (offline, basic)", "language": "Persian", "engine": "piper", "ready": True}
            for vid, (_, name) in PIPER_VOICES.items()]
    return out


def list_voices(language: str | None = None) -> list[dict]:
    """Voices for an episode language. With no language: every Kokoro voice."""
    if language == "Persian":
        return persian_voices()
    voices = kokoro_voices()
    prefixes = LANGUAGE_VOICES.get(language or "")
    local = [v for v in voices if v["id"][0] in prefixes] if prefixes else voices
    online = online_voices.voices_for(language)
    return [v for v in online if v["ready"]] + local + [v for v in online if not v["ready"]]


PERSIAN_PREFIXES = ("ava:", "chatterbox:", "piper:")


def is_persian_voice(voice: str) -> bool:
    return voice.startswith(PERSIAN_PREFIXES) or voice.startswith("azure:fa-IR")


def voice_label(voice: str) -> str:
    """Which engine speaks a voice, in words, for the cost overview."""
    for prefix, name in (("ava:", "Ava"), ("chatterbox:", "Chatterbox Persian"), ("piper:", "Piper")):
        if voice.startswith(prefix):
            return f"{name} voice on your Mac"
    return "Kokoro voice on your Mac" if is_kokoro_voice(voice) else voice.split(":", 1)[0]


def is_kokoro_voice(voice: str) -> bool:
    return not voice.startswith(PERSIAN_PREFIXES) and not online_voices.is_online(voice)


def takes_tone(voice: str) -> bool:
    """Voices that act out the tone themselves (the rest get it through pace and loudness)."""
    return voice.startswith("chatterbox:") or online_voices.is_online(voice)


def speak(text: str, voice: str, speed: float = 1.0, tone: str | None = None, language: str | None = None) -> np.ndarray:
    if online_voices.is_online(voice):  # Gemini, OpenAI, ElevenLabs, Azure: your list, with backup
        return online_voices.speak(clean_for_speech(text), voice, speed=speed, tone=tone, language=language)
    if voice.startswith("ava:"):
        return localtts.say("ava", clean_for_speech(text), SAMPLE_RATE, speed=speed)
    if voice.startswith("chatterbox:"):
        ref = localtts.reference_path(voice.split(":", 1)[1])
        pieces = []
        # Chatterbox loses its way on long text, so speak a line in sentence-sized chunks.
        for chunk in split_sentences(clean_for_speech(text), max_chars=220):
            jobctl.check()
            pieces.append(localtts.say("chatterbox", chunk, SAMPLE_RATE, speed=speed, tone=tone, ref=ref))
            pieces.append(np.zeros(int(0.1 * SAMPLE_RATE), dtype=np.float32))
        return np.concatenate(pieces) if pieces else np.zeros(1, dtype=np.float32)
    if voice.startswith("piper:"):
        return piper_say(text, voice.split(":", 1)[1], speed)
    return kokoro_say(text, voice, speed)


def ensure_ready(voice_ids, progress=None) -> None:
    """Install or download whatever these voices need, before recording starts."""
    if any(online_voices.is_online(v) for v in voice_ids) and not online_voices.ready():
        raise VoiceSetupError("Online voices need a voice service. Add one in Settings → Online voices "
                              "(Google Gemini, OpenAI, ElevenLabs or Azure), with its API key.")
    if any(is_kokoro_voice(v) for v in voice_ids) and not kokoro_ready():
        download_kokoro(progress)
    for engine in ("ava", "chatterbox"):
        if any(v.startswith(engine + ":") for v in voice_ids) and not localtts.installed(engine):
            localtts.install(engine, progress)
    for v in voice_ids:
        if v.startswith("piper:") and not piper_ready(v.split(":", 1)[1]):
            download_piper(v.split(":", 1)[1], progress)
