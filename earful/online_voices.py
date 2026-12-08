"""Online voices: Google Gemini, OpenAI, ElevenLabs and Microsoft Azure, used in the order you list them.

Every line starts with voice service 1. If it fails for that line (key refused, over its limit, busy,
down), service 2 reads the line, then 3. When the backup is a different service than the host's
chosen voice, it uses a similar voice from its own set (same gender, and always the same stand-in for
the same host, so the two hosts stay different). Only the line being spoken is sent."""
from __future__ import annotations

import os
import zlib
from xml.sax.saxutils import escape

import numpy as np
import requests

from . import costs, gemini_tts, jobctl
from .config import load_settings
from .connections import VOICE_SERVICES, usable_voice, voice_services

SAMPLE_RATE = 24_000
OPENAI_URL = os.environ.get("EARFUL_OPENAI_TTS", "https://api.openai.com/v1/audio/speech")
ELEVEN_URL = os.environ.get("EARFUL_ELEVEN_TTS", "https://api.elevenlabs.io/v1/text-to-speech/{voice}")

# id -> (gender, character)
OPENAI_VOICES = {
    "coral": ("female", "warm"), "nova": ("female", "bright"), "shimmer": ("female", "clear"), "sage": ("female", "calm"),
    "marin": ("female", "natural"), "alloy": ("female", "balanced"), "ash": ("male", "friendly"), "onyx": ("male", "deep"),
    "echo": ("male", "even"), "verse": ("male", "expressive"), "cedar": ("male", "natural"), "ballad": ("male", "soft"),
    "fable": ("male", "storyteller"),
}
# ElevenLabs' built-in voices: id -> (name, gender, character)
ELEVEN_VOICES = {
    "21m00Tcm4TlvDq8ikWAM": ("Rachel", "female", "calm"), "EXAVITQu4vr4xnZDQuYF": ("Sarah", "female", "soft"),
    "Xb7hH8MSUJpSbSDYk0k2": ("Alice", "female", "confident"), "XrExE9yKIg1WjnnlVkGX": ("Matilda", "female", "warm"),
    "JBFqnCBsd6RMkjVDRZzb": ("George", "male", "warm"), "pNInz6obpgDQGcFmaJgB": ("Adam", "male", "deep"),
    "TX3LPaxmHKxFdv7VOQHJ": ("Liam", "male", "articulate"), "onwK4e9ZLuTAKqWW03F9": ("Daniel", "male", "authoritative"),
    "nPczCjzI2devNBz1zQrb": ("Brian", "male", "deep"),
}
# Azure: Persian voices, and multilingual voices that speak most other languages.
AZURE_PERSIAN = {"fa-IR-DilaraNeural": ("female", "Dilara"), "fa-IR-FaridNeural": ("male", "Farid")}
AZURE_MULTI = {"en-US-AvaMultilingualNeural": ("female", "Ava"), "en-US-AndrewMultilingualNeural": ("male", "Andrew"),
               "en-US-EmmaMultilingualNeural": ("female", "Emma"), "en-US-BrianMultilingualNeural": ("male", "Brian")}
# Persian Azure voices have no speaking styles, so tone is carried by prosody: rate %, pitch %, volume %.
AZURE_TONE = {
    "neutral": (0, 0, 0), "excited": (6, 6, 6), "surprised": (3, 9, 4), "amused": (3, 4, 2),
    "curious": (1, 4, 0), "warm": (-2, 1, -2), "thoughtful": (-6, -3, -4), "serious": (-4, -4, 0),
}
# ElevenLabs v3/v4 act on audio tags.
ELEVEN_TAGS = {"excited": "[excited]", "surprised": "[surprised]", "amused": "[laughs softly]", "curious": "[curious]",
               "warm": "[warmly]", "thoughtful": "[thoughtfully]", "serious": "[seriously]"}
PREFIXES = tuple(f"{s}:" for s in VOICE_SERVICES)


class ServiceError(RuntimeError):
    """One voice service failed for this line. busy=True: it may work again after a wait."""

    def __init__(self, message: str, busy: bool = False, wait: float = 0.0):
        super().__init__(message)
        self.busy, self.wait = busy, wait


class VoiceSetupError(RuntimeError):
    pass


def error_from(status: int, message: str, retry_after: str | None = None) -> ServiceError:
    busy = status == 429 or status >= 500
    if status in (401, 403):
        message = f"the key wasn't accepted ({message})"
    elif busy:
        message = f"busy or over its limit ({message})"
    try:
        wait = float(retry_after or 0)
    except ValueError:
        wait = 0.0
    return ServiceError(message[:300], busy=busy, wait=wait)


def _http_error(r: requests.Response) -> ServiceError:
    try:
        data = r.json()
        msg = data.get("error", {}).get("message") if isinstance(data.get("error"), dict) else None
        msg = msg or (data.get("detail", {}).get("message") if isinstance(data.get("detail"), dict) else data.get("detail"))
        msg = str(msg or data)[:300]
    except ValueError:
        msg = r.text[:300] or f"HTTP {r.status_code}"
    return error_from(r.status_code, f"HTTP {r.status_code}: {msg}", r.headers.get("Retry-After"))


def _pcm16(data: bytes) -> np.ndarray:
    pcm = np.frombuffer(data[: len(data) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
    return np.concatenate([pcm, np.zeros(int(0.08 * SAMPLE_RATE), dtype=np.float32)])


# ---------------------------------------------------------------- the four services (one attempt each)
def _gemini(text, voice, svc, speed, tone, language):
    return gemini_tts.say_once(text, voice, svc["key"], SAMPLE_RATE, speed=speed, tone=tone, language=language,
                               model=svc.get("model") or "")


def _openai(text, voice, svc, speed, tone, language):
    body = {"model": svc.get("model") or VOICE_SERVICES["openai"]["model"], "voice": voice, "input": text,
            "instructions": "Speak " + gemini_tts.style_for(tone, speed, language) + ".", "response_format": "pcm"}
    try:
        r = requests.post(OPENAI_URL, json=body, timeout=(10, 60),
                          headers={"Authorization": f"Bearer {svc['key']}"})
    except requests.RequestException as exc:
        raise ServiceError(f"couldn't reach OpenAI ({exc.__class__.__name__})", busy=True) from exc
    if r.status_code >= 400:
        raise _http_error(r)
    return _pcm16(r.content)


def _elevenlabs(text, voice, svc, speed, tone, language):
    model = svc.get("model") or VOICE_SERVICES["elevenlabs"]["model"]
    if model.startswith(("eleven_v3", "eleven_v4")) and tone in ELEVEN_TAGS:
        text = f"{ELEVEN_TAGS[tone]} {text}"
    try:
        r = requests.post(ELEVEN_URL.format(voice=voice), params={"output_format": "pcm_24000"},
                          json={"text": text, "model_id": model}, timeout=(10, 90), headers={"xi-api-key": svc["key"]})
    except requests.RequestException as exc:
        raise ServiceError(f"couldn't reach ElevenLabs ({exc.__class__.__name__})", busy=True) from exc
    if r.status_code >= 400:
        raise _http_error(r)
    return _pcm16(r.content)


def _azure(text, voice, svc, speed, tone, language):
    rate, pitch, volume = AZURE_TONE.get(tone or "neutral", AZURE_TONE["neutral"])
    rate += round((speed - 1) * 100)
    lang = "fa-IR" if voice.startswith("fa-IR") else "en-US"
    ssml = (f"<speak version='1.0' xml:lang='{lang}'><voice name='{voice}'>"
            f"<prosody rate='{rate:+d}%' pitch='{pitch:+d}%' volume='{volume:+d}%'>{escape(text)}</prosody></voice></speak>")
    url = f"https://{svc['region']}.tts.speech.microsoft.com/cognitiveservices/v1"
    headers = {"Ocp-Apim-Subscription-Key": svc["key"], "Content-Type": "application/ssml+xml",
               "X-Microsoft-OutputFormat": "raw-24khz-16bit-mono-pcm", "User-Agent": "Earful"}
    try:
        r = requests.post(url, data=ssml.encode("utf-8"), headers=headers, timeout=60)
    except requests.RequestException as exc:
        raise ServiceError(f"couldn't reach Azure in region {svc['region']} ({exc.__class__.__name__})", busy=True) from exc
    if r.status_code >= 400:
        raise ServiceError(f"the key or region wasn't accepted (HTTP {r.status_code})") if r.status_code in (401, 403) \
            else error_from(r.status_code, f"HTTP {r.status_code} {r.text[:200]}", r.headers.get("Retry-After"))
    return _pcm16(r.content)


ENGINES = {"gemini": _gemini, "openai": _openai, "elevenlabs": _elevenlabs, "azure": _azure}


# ---------------------------------------------------------------- voice catalogue and stand-ins
def catalog(service: str, language: str | None = None) -> dict[str, tuple[str, str]]:
    """id -> (gender, display name with character)."""
    if service == "gemini":
        return {k: (g, f"{k}, {c}") for k, (g, c) in gemini_tts.VOICES.items()}
    if service == "openai":
        return {k: (g, f"{k.title()}, {c}") for k, (g, c) in OPENAI_VOICES.items()}
    if service == "elevenlabs":
        return {k: (g, f"{n}, {c}") for k, (n, g, c) in ELEVEN_VOICES.items()}
    if service == "azure":
        return {k: (g, f"{n}, natural") for k, (g, n) in (AZURE_PERSIAN if language == "Persian" else AZURE_MULTI).items()}
    return {}


def gender_of(voice_id: str) -> str:
    service, _, name = voice_id.partition(":")
    for lang in ("Persian", None):
        if name in catalog(service, lang):
            return catalog(service, lang)[name][0]
    return "female"


def stand_in(service: str, voice_id: str, language: str | None) -> str:
    """A similar voice from another service: same gender, and always the same one for the same host."""
    gender = gender_of(voice_id)
    pool = [k for k, (g, _) in catalog(service, language).items() if g == gender] or list(catalog(service, language))
    return pool[zlib.crc32(voice_id.encode()) % len(pool)]


def voices_for(language: str | None, settings: dict | None = None) -> list[dict]:
    """Voices for the host pickers: services in your list first (in your order), then Gemini as a suggestion."""
    s = settings or load_settings()
    order, seen = [], set()
    for v in voice_services(s):
        if usable_voice(v) and v["service"] not in seen:
            order.append(v["service"]); seen.add(v["service"])
    out = []
    for service in order + ([] if "gemini" in seen else ["gemini"]):
        ready = service in seen
        label = VOICE_SERVICES[service]["label"].replace("Google ", "").replace("Microsoft ", "")
        note = "" if ready else " · add a Gemini voice service in Settings"
        for vid, (gender, name) in catalog(service, language).items():
            out.append({"id": f"{service}:{vid}", "label": f"{name} {gender} · {label}{note}", "language": language or "",
                        "engine": service, "ready": ready, "gender": gender})
    return out


def is_online(voice_id: str) -> bool:
    return voice_id.startswith(PREFIXES)


def ready(settings: dict | None = None) -> bool:
    return any(usable_voice(v) for v in voice_services(settings or load_settings()))


# ---------------------------------------------------------------- speaking a line
def speak(text: str, voice_id: str, speed: float = 1.0, tone: str | None = None, language: str | None = None,
          only: dict | None = None) -> np.ndarray:
    """Service 1 first for every line; the next only when it fails. All busy: wait and go round again."""
    services = [only] if only else [v for v in voice_services(load_settings()) if usable_voice(v)]
    if not services:
        raise VoiceSetupError("Online voices need a voice service. Add one in Settings → Online voices "
                              "(Google Gemini, OpenAI, ElevenLabs or Azure), with its API key.")
    want_service, _, want_voice = voice_id.partition(":")
    errors: list[str] = []
    for attempt in range(5):
        errors, any_busy, wait = [], False, 0.0
        for i, svc in enumerate(services):
            jobctl.check()
            label = VOICE_SERVICES[svc["service"]]["label"]
            voice = want_voice if svc["service"] == want_service else stand_in(svc["service"], voice_id, language)
            try:
                gemini_tts.LAST_USAGE.clear()
                samples = ENGINES[svc["service"]](text, voice, svc, speed, tone, language)
                u = gemini_tts.LAST_USAGE if svc["service"] == "gemini" else {}
                costs.voice(svc["service"], label, u.get("model") or svc.get("model") or VOICE_SERVICES[svc["service"]]["model"],
                            chars=len(text), seconds=len(samples) / SAMPLE_RATE, tokens_in=u.get("tokens_in"), tokens_out=u.get("tokens_out"))
                return samples
            except ServiceError as exc:
                any_busy, wait = any_busy or exc.busy, max(wait, exc.wait)
                name = f"{i + 1} ({label})" if len(services) > 1 else label
                from .keys import redact

                errors.append(redact(f"{name}: {exc}"))
                print(redact(f"(Voice service {name} failed: {exc})"))
                if i + 1 < len(services):
                    nxt = VOICE_SERVICES[services[i + 1]["service"]]["label"]
                    jobctl.status(f"· voice {i + 1} ({label}) failed, trying {i + 2} ({nxt})…")
        if not any_busy:  # every service refused for good: waiting won't help
            break
        wait = min(60.0, wait or 5 * 2 ** attempt)
        every = "all your voice services are" if len(services) > 1 else f"{VOICE_SERVICES[services[0]['service']]['label']} is"
        jobctl.status(f"· {every} busy or over the limit, retrying in {int(wait)} s ({attempt + 1}/5)…")
        jobctl.wait(wait)
    if len(services) == 1:
        raise VoiceSetupError(f"{VOICE_SERVICES[services[0]['service']]['label']} voice failed: {errors[-1].split(': ', 1)[-1]}")
    raise VoiceSetupError("None of your voice services worked:\n" + "\n".join(errors))
