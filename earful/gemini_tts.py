"""Google Gemini voices: expressive, emotional speech in 100+ languages, including Iranian Persian.

Uses the Gemini API key you already set for the AI writer (or one added in Settings).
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


def api_key(settings: dict | None = None) -> str:
    s = settings or load_settings()
    return ((s.get("api_keys") or {}).get("gemini") or "").strip()


def ready(settings: dict | None = None) -> bool:
    return bool(api_key(settings))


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


def say(text: str, voice: str, target_sr: int, speed: float = 1.0, tone: str | None = None,
        language: str | None = None) -> np.ndarray:
    global _working_model
    key = api_key()
    if not key:
        raise GeminiVoiceError("Gemini voices need a Google Gemini API key. Add it in Settings (AI writer or Gemini voices).")
    style = style_for(tone, speed, language)
    models = [_working_model] if _working_model else MODELS
    last = ""
    for model in models:
        for attempt in range(6):
            jobctl.check()
            try:
                r = requests.post(API.format(model=model), json=_body(model, text, voice, style),
                                  headers={"x-goog-api-key": key}, timeout=(10, 60))
            except requests.RequestException as exc:
                last = f"Couldn't reach Google ({exc.__class__.__name__}). Check your internet connection."
                jobctl.status(f"· can't reach Google, retrying ({attempt + 1}/6)…")
                jobctl.wait(2 * (attempt + 1))
                continue
            if r.status_code == 200:
                for cand in r.json().get("candidates", []):
                    for part in (cand.get("content") or {}).get("parts", []):
                        inline = part.get("inlineData") or part.get("inline_data")
                        if inline and inline.get("data"):
                            _working_model = model
                            samples, sr = _decode(inline)
                            return np.concatenate([_resample(samples, sr, target_sr),
                                                   np.zeros(int(0.06 * target_sr), dtype=np.float32)])
                last = "Gemini returned no audio for this line."
                jobctl.wait(1.5)
                continue
            msg = _error_text(r)
            if r.status_code in (401, 403) or "API key" in msg:
                raise GeminiVoiceError(f"Google didn't accept the Gemini key: {msg}")
            if r.status_code == 429 or r.status_code >= 500:  # busy or rate-limited: wait and retry
                wait = float(r.headers.get("Retry-After") or 0) or min(60, 5 * 2 ** attempt)
                last = f"Gemini is busy or over its limit: {msg}"
                jobctl.status(f"· Gemini is busy or over its limit, retrying in {int(wait)} s ({attempt + 1}/6)…")
                jobctl.wait(wait)
                continue
            last = f"Gemini said: {msg}"
            break  # 400/404: try the next model
    raise GeminiVoiceError(last or "Gemini voices aren't available right now.")


def _error_text(r: requests.Response) -> str:
    try:
        return r.json().get("error", {}).get("message", "")[:300] or f"HTTP {r.status_code}"
    except ValueError:
        return f"HTTP {r.status_code} {r.text[:200]}"
