"""Your AI writers and online voice services, each an ordered list of complete connections.

Every request starts with connection 1. Only when it fails (key refused, over its limit, service busy or
down, model missing…) does Earful try connection 2, then 3. So you can have, say, Gemini first and
OpenAI as a backup for writing, and Gemini voices first with OpenAI or ElevenLabs voices as a backup.

settings["writers"]        = [{"id", "provider", "model", "base_url", "key"}, …]
settings["voice_services"] = [{"id", "service", "model", "region", "key"}, …]

Settings from Earful 0.8 and older (one provider + api_keys, Gemini/Azure keys) are converted on read."""
from __future__ import annotations

import uuid

from .config import PROVIDER_PRESETS, key_slot
from .keys import AZURE, hint, keys_for

# Online voice services Earful can speak with. "model" is the default; you can type another.
VOICE_SERVICES = {
    "gemini": {"label": "Google Gemini", "model": "", "needs_region": False,
               "help": "Most expressive: acts out every line, Persian and 100+ languages. Key from aistudio.google.com."},
    "openai": {"label": "OpenAI", "model": "gpt-4o-mini-tts", "needs_region": False,
               "help": "Natural voices that follow acting directions, many languages. Key from platform.openai.com."},
    "elevenlabs": {"label": "ElevenLabs", "model": "eleven_v3", "needs_region": False,
                   "help": "Very expressive; eleven_v3 speaks 70+ languages including Persian. Key from elevenlabs.io."},
    "azure": {"label": "Microsoft Azure", "model": "", "needs_region": True,
              "help": "Dilara and Farid for Persian, multilingual voices for other languages. Needs the resource's region."},
}


# Picture services for videos. Tried in order; Earful's own designer (no AI, offline) is always last.
IMAGE_SERVICES = {
    "pollinations": {"label": "Pollinations (free)", "model": "flux", "needs_key": False, "needs_account": False,
                     "help": "Free, no key needed (about one picture every 15 s). A free key from auth.pollinations.ai makes it faster and removes the watermark."},
    "cloudflare": {"label": "Cloudflare Workers AI (free daily)", "model": "@cf/black-forest-labs/flux-1-schnell", "needs_key": True,
                   "needs_account": True, "help": "About 230 free pictures a day with a free account. Needs your Account ID and an API token (Workers AI)."},
    "gemini": {"label": "Google Gemini (Nano Banana)", "model": "gemini-2.5-flash-image", "needs_key": True, "needs_account": False,
               "help": "Best quality and follows prompts closely. About $0.02–0.04 a picture. Key from aistudio.google.com."},
    "openai": {"label": "OpenAI", "model": "gpt-image-1", "needs_key": True, "needs_account": False,
               "help": "High quality. Roughly $0.02–0.07 a picture. Key from platform.openai.com."},
    "higgsfield": {"label": "Higgsfield (Soul)", "model": "higgsfield-ai/soul/standard", "needs_key": True, "needs_account": True,
                   "account_label": "API Key ID", "key_label": "API Key Secret",
                   "help": "Photographic, cinematic pictures. Pay per picture from your Higgsfield API balance (separate from a "
                           "higgsfield.ai plan). Key ID and Secret from cloud.higgsfield.ai."},
}
# Services that turn a picture into a short moving clip ("Animate scenes" in Professional videos).
CLIP_SERVICES = {
    "higgsfield": {"label": "Higgsfield", "model": "kling-video/v2.5-turbo/pro/image-to-video", "needs_key": True, "needs_account": True,
                   "account_label": "API Key ID", "key_label": "API Key Secret",
                   "models": ["kling-video/v2.5-turbo/pro/image-to-video", "kling-video/v2.5-turbo/standard/image-to-video",
                              "minimax/hailuo-2.3/standard/image-to-video"],
                   "help": "Turns each shot's picture into a 5–10 s moving clip (Kling, Hailuo and more; any image-to-video model "
                           "path from console.higgsfield.ai works). Paid per clip from your Higgsfield API balance."},
}


def _id() -> str:
    return uuid.uuid4().hex[:8]


def writers(settings: dict) -> list[dict]:
    """The AI writer connections, in the order they're tried."""
    if isinstance(settings.get("writers"), list):
        out = []
        for w in settings["writers"]:
            if not isinstance(w, dict) or w.get("provider") not in PROVIDER_PRESETS:
                continue
            preset = PROVIDER_PRESETS[w["provider"]]
            out.append({"id": w.get("id") or _id(), "provider": w["provider"],
                        "model": (w.get("model") or preset["model"]).strip(),
                        "base_url": (w.get("base_url") or preset["base_url"]).strip(),
                        "key": (w.get("key") or "").strip()})
        return out
    # Earful 0.8 and older: one provider, with a list of keys for it.
    provider = settings.get("provider") or "openai"
    preset = PROVIDER_PRESETS.get(provider, PROVIDER_PRESETS["custom"])
    base = {"provider": provider if provider in PROVIDER_PRESETS else "custom",
            "model": settings.get("model") or preset["model"], "base_url": settings.get("base_url") or preset["base_url"]}
    found = keys_for(settings, key_slot(provider))
    return [dict(base, id=f"w{i + 1}", key=k) for i, k in enumerate(found)] or [dict(base, id="w1", key="")]


def voice_services(settings: dict) -> list[dict]:
    """The online voice services, in the order they're tried."""
    if isinstance(settings.get("voice_services"), list):
        out = []
        for v in settings["voice_services"]:
            if not isinstance(v, dict) or v.get("service") not in VOICE_SERVICES:
                continue
            out.append({"id": v.get("id") or _id(), "service": v["service"],
                        "model": (v.get("model") or VOICE_SERVICES[v["service"]]["model"]).strip(),
                        "region": (v.get("region") or "").strip().lower(), "key": (v.get("key") or "").strip()})
        return out
    # Earful 0.8 and older: Gemini keys (shared with the Gemini writer) and Azure keys + one region.
    out = [{"id": f"g{i + 1}", "service": "gemini", "model": "", "region": "", "key": k}
           for i, k in enumerate(keys_for(settings, "gemini"))]
    out += [{"id": f"a{i + 1}", "service": "azure", "model": "", "region": (settings.get("azure_region") or "").strip().lower(),
             "key": k} for i, k in enumerate(keys_for(settings, AZURE))]
    return out


def image_services(settings: dict) -> list[dict]:
    """Picture services, in the order they're tried. With none set up, free Pollinations is used."""
    out = []
    for v in settings.get("image_services") or []:
        if isinstance(v, dict) and v.get("service") in IMAGE_SERVICES:
            out.append({"id": v.get("id") or _id(), "service": v["service"],
                        "model": (v.get("model") or IMAGE_SERVICES[v["service"]]["model"]).strip(),
                        "account": (v.get("account") or "").strip(), "key": (v.get("key") or "").strip()})
    return out


def clip_services(settings: dict) -> list[dict]:
    """Clip (image-to-video) services, in the order they're tried. None set up: scenes stay still pictures."""
    out = []
    for v in settings.get("clip_services") or []:
        if isinstance(v, dict) and v.get("service") in CLIP_SERVICES:
            out.append({"id": v.get("id") or _id(), "service": v["service"],
                        "model": (v.get("model") or CLIP_SERVICES[v["service"]]["model"]).strip(),
                        "account": (v.get("account") or "").strip(), "key": (v.get("key") or "").strip()})
    return out


def usable_clip(v: dict) -> bool:
    return bool(v.get("key")) and bool(v.get("account"))


def usable_image(v: dict) -> bool:
    p = IMAGE_SERVICES[v["service"]]
    return (bool(v.get("key")) or not p["needs_key"]) and (bool(v.get("account")) or not p["needs_account"])


def usable_writer(w: dict) -> bool:
    return bool(w.get("key")) or not PROVIDER_PRESETS[w["provider"]]["needs_key"]


def usable_voice(v: dict) -> bool:
    return bool(v.get("key")) and (bool(v.get("region")) or not VOICE_SERVICES[v["service"]]["needs_region"])


def has_voice_service(settings: dict, service: str) -> bool:
    return any(v["service"] == service and usable_voice(v) for v in voice_services(settings))


def _public(entry: dict) -> dict:
    out = {k: v for k, v in entry.items() if k != "key"}
    out["key_hint"] = hint(entry["key"]) if entry.get("key") else ""
    return out


def public(settings: dict) -> dict:
    """What the app's page may see: everything except the keys (only their last 4 characters)."""
    return {"writers": [_public(w) for w in writers(settings)],
            "voice_services": [_public(v) for v in voice_services(settings)],
            "image_services": [_public(v) for v in image_services(settings)],
            "clip_services": [_public(v) for v in clip_services(settings)]}


def save(settings: dict, kind: str, entries: list[dict]) -> None:
    """Store the list the page sent. A blank key means "keep the saved key" for that box."""
    current = {"writers": writers, "voice_services": voice_services, "image_services": image_services,
               "clip_services": clip_services}[kind](settings)
    old = {e["id"]: e for e in current}
    clean = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        eid = str(e.get("id") or _id())[:20]
        key = (e.get("key") or "").strip() or old.get(eid, {}).get("key", "")
        if kind == "writers":
            p = e.get("provider")
            if p not in PROVIDER_PRESETS:
                continue
            preset = PROVIDER_PRESETS[p]
            clean.append({"id": eid, "provider": p, "model": (e.get("model") or preset["model"]).strip(),
                          "base_url": (e.get("base_url") or preset["base_url"]).strip(), "key": key})
        elif kind in ("image_services", "clip_services"):
            svc = e.get("service")
            if svc not in (CLIP_SERVICES if kind == "clip_services" else IMAGE_SERVICES):
                continue
            clean.append({"id": eid, "service": svc, "model": (e.get("model") or "").strip(),
                          "account": (e.get("account") or "").strip(), "key": key})
        else:
            svc = e.get("service")
            if svc not in VOICE_SERVICES:
                continue
            clean.append({"id": eid, "service": svc, "model": (e.get("model") or "").strip(),
                          "region": (e.get("region") or "").strip().lower(), "key": key})
    settings[kind] = clean
    if kind == "writers" and clean:  # keep the old single-provider fields in step (shown in older builds)
        settings.update(provider=clean[0]["provider"], model=clean[0]["model"], base_url=clean[0]["base_url"])
