"""Voices. Local: Kokoro (natural neural voices, 9 languages); for Persian, Ava (fast, natural) and
Chatterbox with Gooya's Persian weights (most natural, emotional, can copy a voice from a clip),
plus Piper (basic offline Persian). Online, optional: Microsoft Azure's Persian voices (Dilara, Farid);
only the line of script being spoken is sent, with your own Azure key."""
from __future__ import annotations

import re
import threading
import time
from xml.sax.saxutils import escape

import numpy as np
import requests

from . import gemini_tts, jobctl, localtts
from .keys import AZURE, key_problem, keys_for, label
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


# ---------------------------------------------------------------- Microsoft Azure (natural Persian, online)
AZURE_VOICES = {  # id -> display name
    "fa-IR-DilaraNeural": "Dilara (female, natural)",
    "fa-IR-FaridNeural": "Farid (male, natural)",
}
# Persian Azure voices have no speaking styles, so tone is carried by prosody: rate %, pitch %, volume %.
AZURE_TONE = {
    "neutral": (0, 0, 0), "excited": (6, 6, 6), "surprised": (3, 9, 4), "amused": (3, 4, 2),
    "curious": (1, 4, 0), "warm": (-2, 1, -2), "thoughtful": (-6, -3, -4), "serious": (-4, -4, 0),
}


class VoiceSetupError(RuntimeError):
    pass


def azure_ready(settings: dict | None = None) -> bool:
    s = settings or load_settings()
    return bool(keys_for(s, AZURE)) and bool(s.get("azure_region"))


def azure_say(text: str, vid: str, speed: float = 1.0, tone: str | None = None, only_key: str | None = None) -> np.ndarray:
    s = load_settings()
    if not azure_ready(s):
        raise VoiceSetupError("To use Dilara or Farid, add your Azure Speech key and region in Settings.")
    rate, pitch, volume = AZURE_TONE.get(tone or "neutral", AZURE_TONE["neutral"])
    rate += round((speed - 1) * 100)
    ssml = (
        "<speak version='1.0' xml:lang='fa-IR'>"
        f"<voice name='{vid}'><prosody rate='{rate:+d}%' pitch='{pitch:+d}%' volume='{volume:+d}%'>"
        f"{escape(clean_for_speech(text))}</prosody></voice></speak>"
    )
    url = f"https://{s['azure_region'].strip().lower()}.tts.speech.microsoft.com/cognitiveservices/v1"
    keys = [only_key] if only_key else keys_for(s, AZURE)  # key 1 first; the next one only when it fails
    last = ""
    for attempt in range(4):
        all_wrong = True
        for i, key in enumerate(keys):
            headers = {
                "Ocp-Apim-Subscription-Key": key,
                "Content-Type": "application/ssml+xml",
                "X-Microsoft-OutputFormat": "raw-24khz-16bit-mono-pcm",  # same rate as the rest of Earful
                "User-Agent": "Earful",
            }
            try:
                r = requests.post(url, data=ssml.encode("utf-8"), headers=headers, timeout=60)
            except requests.RequestException as exc:
                last, all_wrong = f"Couldn't reach Azure ({exc}). Check your internet connection.", False
                break
            if r.status_code < 400:
                pcm = np.frombuffer(r.content, dtype="<i2").astype(np.float32) / 32768.0
                return np.concatenate([pcm, np.zeros(int(0.08 * SAMPLE_RATE), dtype=np.float32)])
            if not key_problem(r.status_code, r.text):
                raise VoiceSetupError(f"Azure said: HTTP {r.status_code} {r.text[:200]}")
            wrong = r.status_code in (401, 403)
            all_wrong = all_wrong and wrong
            last = "Azure didn't accept the key" if wrong else "Azure is busy right now"
            if i + 1 < len(keys):
                why = "wasn't accepted" if wrong else "is busy or over its limit"
                jobctl.status(f"· Azure {label(i, len(keys))} {why}, trying key {i + 2}…")
        if all_wrong and last:
            raise VoiceSetupError(("None of your Azure keys was accepted" if len(keys) > 1 else "Azure didn't accept the key")
                                  + ". Check the Azure Speech keys and region in Settings.")
        if attempt < 3:
            jobctl.wait(2 * (attempt + 1))
    raise VoiceSetupError((last or "Azure is busy right now") + ". Try again in a minute.")


# ---------------------------------------------------------------- shared
# Which voices fit which episode language (Kokoro voice ids start with a language letter).
LANGUAGE_VOICES = {
    "English": ("a", "b"), "Spanish": ("e",), "French": ("f",), "Italian": ("i",),
    "Portuguese": ("p",), "Hindi": ("h",), "Japanese": ("j",), "Chinese": ("z",), "Persian": ("piper",),
}


def persian_voices() -> list[dict]:
    """Best first: Gemini (most expressive) when there's a key, local Ava and Chatterbox, Azure, basic Piper."""
    def note(engine: str) -> str:
        return "" if localtts.installed(engine) else f" · installs {localtts.ENGINES[engine]['size']} first"

    out = [{"id": "ava:ava", "label": f"Ava · natural, fast{note('ava')}", "language": "Persian", "engine": "ava",
            "ready": localtts.installed("ava")}]
    for stem, label in localtts.chatterbox_voices():
        out.append({"id": f"chatterbox:{stem}", "label": f"{label} · Chatterbox, most natural{note('chatterbox')}",
                    "language": "Persian", "engine": "chatterbox", "ready": localtts.installed("chatterbox")})
    gemini = gemini_tts.voices("Persian")
    out = (gemini + out) if gemini_tts.ready() else (out + gemini)
    out += [{"id": f"azure:{vid}", "label": f"{name}, online (Azure key)", "language": "Persian", "engine": "azure",
             "ready": azure_ready()}
            for vid, name in AZURE_VOICES.items()]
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
    return local + gemini_tts.voices(language)  # Gemini speaks every language, online


PERSIAN_PREFIXES = ("ava:", "chatterbox:", "piper:", "azure:")
ONLINE_PREFIXES = ("gemini:",)  # speak any language


def is_persian_voice(voice: str) -> bool:
    return voice.startswith(PERSIAN_PREFIXES)


def is_kokoro_voice(voice: str) -> bool:
    return not voice.startswith(PERSIAN_PREFIXES + ONLINE_PREFIXES)


def takes_tone(voice: str) -> bool:
    """Voices that act out the tone themselves (the rest get it through pace and loudness)."""
    return voice.startswith(("azure:", "chatterbox:", "gemini:"))


def speak(text: str, voice: str, speed: float = 1.0, tone: str | None = None, language: str | None = None) -> np.ndarray:
    if voice.startswith("gemini:"):
        return gemini_tts.say(clean_for_speech(text), voice.split(":", 1)[1], SAMPLE_RATE, speed=speed, tone=tone, language=language)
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
    if voice.startswith("azure:"):
        return azure_say(text, voice.split(":", 1)[1], speed, tone)
    if voice.startswith("piper:"):
        return piper_say(text, voice.split(":", 1)[1], speed)
    return kokoro_say(text, voice, speed)


def ensure_ready(voice_ids, progress=None) -> None:
    """Install or download whatever these voices need, before recording starts."""
    if any(v.startswith("azure:") for v in voice_ids) and not azure_ready():
        raise VoiceSetupError("To use Dilara or Farid, add your Azure Speech key and region in Settings.")
    if any(v.startswith("gemini:") for v in voice_ids) and not gemini_tts.ready():
        raise VoiceSetupError("Gemini voices need a Google Gemini API key. Add it in Settings.")
    if any(is_kokoro_voice(v) for v in voice_ids) and not kokoro_ready():
        download_kokoro(progress)
    for engine in ("ava", "chatterbox"):
        if any(v.startswith(engine + ":") for v in voice_ids) and not localtts.installed(engine):
            localtts.install(engine, progress)
    for v in voice_ids:
        if v.startswith("piper:") and not piper_ready(v.split(":", 1)[1]):
            download_piper(v.split(":", 1)[1], progress)
