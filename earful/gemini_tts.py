"""Google Gemini voices: expressive, emotional speech in 100+ languages, including Iranian Persian.

Uses the Gemini voice services you add in Settings → Online voices.
Each line is sent with a short style direction built from its tone ("excited, full of passion"),
so the hosts actually act the script out. Only the line being spoken is sent to Google."""
from __future__ import annotations

import base64
import io
import os
import re
import time

import numpy as np
import requests
import soundfile as sf

from . import jobctl
from .config import load_settings

API = os.environ.get("EARFUL_GEMINI_API", "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent")
MODELS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "gemini-2.5-flash-preview-tts"]
_working_model: str | None = None

# The 30 prebuilt voices: id -> (gender, character)
VOICES = {
    "Sulafat": ("female", "warm"), "Puck": ("male", "upbeat"), "Kore": ("female", "firm"),
    "Fenrir": ("male", "excitable"), "Aoede": ("female", "breezy"), "Achird": ("male", "friendly"),
    "Zephyr": ("female", "bright"), "Charon": ("male", "informative"), "Leda": ("female", "youthful"),
    "Sadachbia": ("male", "lively"), "Laomedeia": ("female", "upbeat"), "Orus": ("male", "firm"),
    "Callirrhoe": ("female", "easy-going"), "Umbriel": ("male", "easy-going"), "Autonoe": ("female", "bright"),
    "Iapetus": ("male", "clear"), "Despina": ("female", "smooth"), "Algieba": ("male", "smooth"),
    "Erinome": ("female", "clear"), "Rasalgethi": ("male", "informative"), "Achernar": ("female", "soft"),
    "Alnilam": ("male", "firm"), "Gacrux": ("female", "mature"), "Schedar": ("male", "even"),
    "Pulcherrima": ("female", "forward"), "Zubenelgenubi": ("male", "casual"), "Vindemiatrix": ("female", "gentle"),
    "Sadaltager": ("male", "knowledgeable"), "Enceladus": ("male", "breathy"), "Algenib": ("male", "gravelly"),
}

# How each tone should be acted.
TONE_STYLE = {
    "neutral": "natural, engaged and conversational",
    "excited": "excited and energetic, full of passion",
    "surprised": "genuinely surprised and amazed",
    "amused": "amused, smiling, with a light laugh in the voice",
    "curious": "curious and intrigued",
    "warm": "warm, friendly and close",
    "thoughtful": "thoughtful and reflective, a little slower",
    "serious": "serious and grounded",
}
ACCENT = {"Persian": "natural Iranian Persian with a Tehrani accent, like a native podcast host"}


class GeminiVoiceError(RuntimeError):
    pass


LAST_USAGE: dict = {}  # tokens of the last line, for the cost overview


def api_keys(settings: dict | None = None) -> list[str]:
    """Keys of your Gemini voice services, in the order they're tried."""
    from .connections import usable_voice, voice_services

    return [v["key"] for v in voice_services(settings or load_settings()) if v["service"] == "gemini" and usable_voice(v)]


def ready(settings: dict | None = None) -> bool:
    return bool(api_keys(settings))


def voices(language: str | None = None) -> list[dict]:
    has_key = ready()
    note = "" if has_key else " · needs a Gemini key"
    return [{"id": f"gemini:{name}", "label": f"{name} · Gemini, {char} {gender}{note}",
             "language": language or "", "engine": "gemini", "ready": has_key, "gender": gender}
            for name, (gender, char) in VOICES.items()]


def style_for(tone: str | None, speed: float = 1.0, language: str | None = None) -> str:
    parts = [TONE_STYLE.get(tone or "neutral", TONE_STYLE["neutral"]), "speaking on a lively podcast"]
    if language in ACCENT:
        parts.append(ACCENT[language])
    if speed >= 1.12:
        parts.append("fast-paced")
    elif speed <= 0.9:
        parts.append("unhurried")
    return ", ".join(parts)


def _decode(part: dict) -> tuple[np.ndarray, int]:
    data = base64.b64decode(part["data"])
    mime = (part.get("mimeType") or part.get("mime_type") or "").lower()
    if data[:4] == b"RIFF" or "wav" in mime:
        samples, sr = sf.read(io.BytesIO(data), dtype="float32")
        if samples.ndim > 1:
            samples = samples.mean(axis=1)
        return samples, sr
    m = re.search(r"rate=(\d+)", mime)
    sr = int(m.group(1)) if m else 24_000
    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0, sr


def _resample(samples: np.ndarray, sr: int, target: int) -> np.ndarray:
    if sr == target or not samples.size:
        return samples.astype(np.float32)
    n = int(round(len(samples) * target / sr))
    return np.interp(np.linspace(0, len(samples) - 1, n), np.arange(len(samples)), samples).astype(np.float32)


def _body(model: str, text: str, voice: str, style: str) -> dict:
    voice_cfg = {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}
    if model.startswith("gemini-2.5"):  # older model: the direction goes in the text itself
        part = {"text": f"Say this in a way that is {style}: {text}"}
    else:  # 3.x: the text is read verbatim; the acting direction rides along as metadata
        part = {"text": text, "speechMetadata": {"style": style}}
    return {"contents": [{"role": "user", "parts": [part]}],
            "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": voice_cfg}}


def say_once(text: str, voice: str, key: str, target_sr: int, speed: float = 1.0, tone: str | None = None,
             language: str | None = None, model: str = "") -> np.ndarray:
    """Speak one line with one key. Raises online_voices.ServiceError when this connection fails, so the
    next voice service in your list can take over."""
    from .online_voices import ServiceError, error_from

    global _working_model
    style = style_for(tone, speed, language)
    models = [model] if model else ([_working_model] if _working_model else MODELS)
    last = None
    for m in models:
        jobctl.check()
        try:
            r = requests.post(API.format(model=m), json=_body(m, text, voice, style),
                              headers={"x-goog-api-key": key}, timeout=(10, 60))
        except requests.RequestException as exc:
            raise ServiceError(f"couldn't reach Google ({exc.__class__.__name__})", busy=True) from exc
        if r.status_code == 200:
            audio = _audio_from(r)
            if audio is None:
                raise ServiceError("Gemini returned no audio for this line", busy=True)
            if not model:
                _working_model = m
            meta = (r.json() or {}).get("usageMetadata") or {}
            LAST_USAGE.update(model=m, tokens_in=meta.get("promptTokenCount"), tokens_out=meta.get("candidatesTokenCount"))
            samples, sr = audio
            return np.concatenate([_resample(samples, sr, target_sr), np.zeros(int(0.06 * target_sr), dtype=np.float32)])
        msg = _error_text(r)
        last = error_from(r.status_code, msg, r.headers.get("Retry-After"))
        if r.status_code in (400, 404) and "key" not in msg.lower() and not model:
            continue  # this speech model isn't available: try the next one
        raise last
    raise last or ServiceError("Gemini voices aren't available right now")


def _audio_from(r: requests.Response):
    for cand in r.json().get("candidates", []):
        for part in (cand.get("content") or {}).get("parts", []):
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                return _decode(inline)
    return None


def _error_text(r: requests.Response) -> str:
    try:
        return r.json().get("error", {}).get("message", "")[:300] or f"HTTP {r.status_code}"
    except ValueError:
        return f"HTTP {r.status_code} {r.text[:200]}"
