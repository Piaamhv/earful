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
from .keys import key_problem, keys_for, label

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


def api_keys(settings: dict | None = None) -> list[str]:
    """All Gemini keys, in the order they're tried (shared with the Gemini AI writer)."""
    return keys_for(settings or load_settings(), "gemini")


def api_key(settings: dict | None = None) -> str:
    keys = api_keys(settings)
    return keys[0] if keys else ""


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


def say(text: str, voice: str, target_sr: int, speed: float = 1.0, tone: str | None = None,
        language: str | None = None, only_key: str | None = None) -> np.ndarray:
    """Speak one line. Every line starts with key 1; key 2 is used only when key 1 fails for that line
    (not accepted, over its limit, or Google busy), then key 3… If every key is busy, wait and retry."""
    global _working_model
    keys = [only_key] if only_key else api_keys()
    if not keys:
        raise GeminiVoiceError("Gemini voices need a Google Gemini API key. Add it in Settings (AI writer or Gemini voices).")
    style = style_for(tone, speed, language)
    models = [_working_model] if _working_model else MODELS
    last = ""
    for model in models:
        next_model = False
        for attempt in range(6):
            all_wrong, wait_for = True, 0.0
            for i, key in enumerate(keys):
                jobctl.check()
                try:
                    r = requests.post(API.format(model=model), json=_body(model, text, voice, style),
                                      headers={"x-goog-api-key": key}, timeout=(10, 60))
                except requests.RequestException as exc:  # no internet: another key won't help
                    last = f"Couldn't reach Google ({exc.__class__.__name__}). Check your internet connection."
                    all_wrong, wait_for = False, 2 * (attempt + 1)
                    jobctl.status(f"· can't reach Google, retrying ({attempt + 1}/6)…")
                    break
                if r.status_code == 200:
                    audio = _audio_from(r)
                    if audio is not None:
                        _working_model = model
                        samples, sr = audio
                        return np.concatenate([_resample(samples, sr, target_sr),
                                               np.zeros(int(0.06 * target_sr), dtype=np.float32)])
                    last = "Gemini returned no audio for this line."
                    all_wrong, wait_for = False, 1.5
                    break
                msg = _error_text(r)
                if not key_problem(r.status_code, msg):
                    last = f"Gemini said: {msg}"
                    next_model = True  # 400/404: this speech model isn't available, try the next one
                    break
                wrong = r.status_code in (401, 403) or (r.status_code == 400 and "key" in msg.lower())
                all_wrong = all_wrong and wrong
                who = label(i, len(keys))
                if wrong:
                    last = f"Google didn't accept {who}: {msg}"
                else:
                    last = f"Gemini is busy or over its limit: {msg}"
                    wait_for = max(wait_for, float(r.headers.get("Retry-After") or 0) or min(60, 5 * 2 ** attempt))
                if i + 1 < len(keys):
                    why = "wasn't accepted" if wrong else "is over its limit or busy"
                    print(f"(Gemini voice: {who} {why}; trying key {i + 2}.)")
                    jobctl.status(f"· Gemini {who} {why}, trying key {i + 2}…")
            if next_model:
                break
            if all_wrong:
                which = "None of your Gemini keys was" if len(keys) > 1 else "Google didn't accept the Gemini key"
                raise GeminiVoiceError(f"{which} accepted: {last}" if len(keys) > 1 else f"{which}: {last}")
            if wait_for and "busy" in last:
                every = "all your keys are" if len(keys) > 1 else "Gemini is"
                jobctl.status(f"· {every} busy or over the limit, retrying in {int(wait_for)} s ({attempt + 1}/6)…")
            jobctl.wait(wait_for or 1)
    raise GeminiVoiceError(last or "Gemini voices aren't available right now.")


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
