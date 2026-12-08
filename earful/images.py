"""Pictures for videos. Your picture services are tried in order (Settings → Pictures for videos):
Pollinations (free, no key), Cloudflare Workers AI (free daily allowance), Google Gemini (Nano Banana),
OpenAI. With none set up, free Pollinations is used. If every service fails, or you choose "Earful's own
designer", Earful draws the picture itself: abstract artwork in the scene's colours, made on your Mac
with no AI and no internet, so a video always gets made."""
from __future__ import annotations

import base64
import io
import math
import os
import random
import time
import urllib.parse
import zlib
from colorsys import hls_to_rgb
from pathlib import Path

import requests

from . import costs, jobctl
from .config import load_settings
from .connections import IMAGE_SERVICES, image_services, usable_image
from .online_voices import ServiceError, error_from

POLLINATIONS_URL = os.environ.get("EARFUL_POLLINATIONS", "https://image.pollinations.ai/prompt/{prompt}")
GEMINI_URL = os.environ.get("EARFUL_GEMINI_IMAGE", "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent")
OPENAI_URL = os.environ.get("EARFUL_OPENAI_IMAGE", "https://api.openai.com/v1/images/generations")
CLOUDFLARE_URL = os.environ.get("EARFUL_CLOUDFLARE", "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}")

# How each "look" is described to an image model (added to every scene's prompt).
LOOKS = {
    "studio3d": {"label": "3D explainer (clean studio renders)",
                 "prompt": "photorealistic 3D technical render, product visualisation, clean studio lighting, soft shadows, "
                           "smooth light teal-to-blue gradient background, the subject large and centred, crisp detail, "
                           "sharp focus everywhere, bright and clear, colour-coded parts, Octane render"},
    "cinematic": {"label": "Cinematic photo", "prompt": "cinematic film still, well lit, sharp focus on the subject, rich colour grading, 35mm"},
    "photo": {"label": "Natural photo", "prompt": "high quality natural photograph, soft daylight, realistic detail"},
    "illustration": {"label": "Illustration", "prompt": "modern editorial illustration, clean shapes, vibrant flat colours, subtle texture"},
    "3d": {"label": "3D cartoon (clay)", "prompt": "soft 3D render, clay style, studio lighting, pastel colours, isometric, sharp focus"},
    "anime": {"label": "Anime", "prompt": "anime style, detailed background art, warm light, Studio-style animation frame"},
    "watercolor": {"label": "Watercolour", "prompt": "delicate watercolour painting, paper texture, soft washes of colour"},
    "neon": {"label": "Dark neon", "prompt": "dark moody scene with neon lights, cyberpunk glow, high contrast"},
    "minimal": {"label": "Minimal", "prompt": "minimalist composition, lots of empty space, simple geometric forms, muted palette"},
}
DESIGNER_LABEL = "Earful's own designer"
NO_TEXT = "No text, no letters, no words, no watermark, no logo."
_last_anonymous = [0.0]


def aspect(w: int, h: int) -> str:
    r = w / h
    return "9:16" if r < 0.8 else "16:9" if r > 1.25 else "1:1"


def _save(data: bytes, out: Path) -> Path:
    from PIL import Image

    img = Image.open(io.BytesIO(data)).convert("RGB")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    img.save(out, quality=92)
    return out


# ---------------------------------------------------------------- services (one attempt each)
def _pollinations(prompt, w, h, seed, svc, out, ref=None):
    headers = {"User-Agent": "Earful"}
    if svc.get("key"):
        headers["Authorization"] = f"Bearer {svc['key']}"
    else:  # the free anonymous tier allows about one picture every 15 seconds
        wait = 15.5 - (time.time() - _last_anonymous[0])
        if wait > 0:
            jobctl.status(f"· Pollinations (free) allows one picture every 15 s, waiting {int(wait) + 1} s…")
            jobctl.wait(wait)
        _last_anonymous[0] = time.time()
    params = {"width": w, "height": h, "seed": seed, "model": svc.get("model") or "flux", "nologo": "true", "private": "true"}
    url = POLLINATIONS_URL.format(prompt=urllib.parse.quote(prompt[:900], safe=""))
    try:
        r = requests.get(url, params=params, headers=headers, timeout=(10, 120))
    except requests.RequestException as exc:
        raise ServiceError(f"couldn't reach Pollinations ({exc.__class__.__name__})", busy=True) from exc
    if r.status_code >= 400 or not r.headers.get("content-type", "").startswith("image"):
        raise error_from(r.status_code if r.status_code >= 400 else 502, f"HTTP {r.status_code}: {r.text[:200]}", r.headers.get("Retry-After"))
    return _save(r.content, out)


def _cloudflare(prompt, w, h, seed, svc, out, ref=None):
    url = CLOUDFLARE_URL.format(account=svc["account"], model=svc.get("model") or IMAGE_SERVICES["cloudflare"]["model"])
    try:
        r = requests.post(url, json={"prompt": prompt[:2000], "steps": 6, "seed": seed}, timeout=(10, 120),
                          headers={"Authorization": f"Bearer {svc['key']}"})
    except requests.RequestException as exc:
        raise ServiceError(f"couldn't reach Cloudflare ({exc.__class__.__name__})", busy=True) from exc
    if r.status_code >= 400:
        raise error_from(r.status_code, f"HTTP {r.status_code}: {r.text[:200]}", r.headers.get("Retry-After"))
    try:
        image = r.json()["result"]["image"]
    except (ValueError, KeyError, TypeError) as exc:
        raise ServiceError(f"Cloudflare returned no picture ({r.text[:120]})", busy=True) from exc
    return _save(base64.b64decode(image), out)


def _gemini(prompt, w, h, seed, svc, out, ref=None):
    model = svc.get("model") or IMAGE_SERVICES["gemini"]["model"]
    parts = [{"text": prompt}]
    refs = [Path(r) for r in (ref if isinstance(ref, (list, tuple)) else [ref]) if r and Path(r).is_file()][:4]
    if refs:  # reference pictures: the cast and set sheets (Professional), or the video's first picture
        parts = [{"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(r.read_bytes()).decode()}} for r in refs]
        tail = (" The reference pictures are the production's character sheets and set: every person and place in the new "
                "picture must look exactly like them (same face, hair, age, clothing, colours), in the same visual style."
                if isinstance(ref, (list, tuple)) else
                " Keep the same main subject, its exact design and colours, and the same visual style and background as the "
                "reference picture; change only the view or detail described.")
        parts.append({"text": prompt + tail})
    body = {"contents": [{"parts": parts}],
            "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": aspect(w, h)}}}
    for attempt in range(2):
        try:
            r = requests.post(GEMINI_URL.format(model=model), json=body, timeout=(10, 120), headers={"x-goog-api-key": svc["key"]})
        except requests.RequestException as exc:
            raise ServiceError(f"couldn't reach Google ({exc.__class__.__name__})", busy=True) from exc
        if r.status_code == 400 and attempt == 0 and "imageConfig" in r.text:
            body["generationConfig"].pop("imageConfig")  # older image models don't take an aspect ratio
            continue
        break
    if r.status_code >= 400:
        raise error_from(r.status_code, f"HTTP {r.status_code}: {r.text[:200]}", r.headers.get("Retry-After"))
    for cand in r.json().get("candidates", []):
        for part in (cand.get("content") or {}).get("parts", []):
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                return _save(base64.b64decode(inline["data"]), out)
    raise ServiceError("Gemini returned no picture (it may have declined this prompt)")


def _openai(prompt, w, h, seed, svc, out, ref=None):
    size = "1024x1536" if h > w * 1.2 else "1536x1024" if w > h * 1.2 else "1024x1024"
    try:
        r = requests.post(OPENAI_URL, json={"model": svc.get("model") or IMAGE_SERVICES["openai"]["model"], "prompt": prompt[:3000],
                                            "size": size, "n": 1}, timeout=(10, 180),
                          headers={"Authorization": f"Bearer {svc['key']}"})
    except requests.RequestException as exc:
        raise ServiceError(f"couldn't reach OpenAI ({exc.__class__.__name__})", busy=True) from exc
    if r.status_code >= 400:
        raise error_from(r.status_code, f"HTTP {r.status_code}: {r.text[:200]}", r.headers.get("Retry-After"))
    item = (r.json().get("data") or [{}])[0]
    if item.get("b64_json"):
        return _save(base64.b64decode(item["b64_json"]), out)
    if item.get("url"):
        return _save(requests.get(item["url"], timeout=60).content, out)
    raise ServiceError("OpenAI returned no picture")


def _higgsfield(prompt, w, h, seed, svc, out, ref=None):
    from . import higgsfield

    return higgsfield.picture(prompt, w, h, svc, Path(out))


ENGINES = {"pollinations": _pollinations, "cloudflare": _cloudflare, "gemini": _gemini, "openai": _openai, "higgsfield": _higgsfield}


# ---------------------------------------------------------------- Earful's own designer (no AI, offline)
def palette_for(text: str, look: str) -> list[tuple[int, int, int]]:
    h = (zlib.crc32(text.encode()) % 360) / 360
    if look == "neon":
        return [(10, 8, 24)] + [tuple(int(c * 255) for c in hls_to_rgb((h + d) % 1, 0.55, 1.0)) for d in (0, 0.33, 0.6)]
    if look in ("watercolor", "3d", "minimal"):
        return [tuple(int(c * 255) for c in hls_to_rgb((h + d) % 1, l, 0.45)) for d, l in ((0, 0.86), (0.08, 0.72), (0.5, 0.66), (0.6, 0.55))]
    return [tuple(int(c * 255) for c in hls_to_rgb((h + d) % 1, l, s)) for d, l, s in
            ((0, 0.18, 0.6), (0.06, 0.38, 0.75), (0.45, 0.5, 0.7), (0.12, 0.62, 0.85))]


def designer(w: int, h: int, seed_text: str, look: str, out: Path, emoji: str = "", emoji_at=(0.5, 0.40), palette_key: str = "") -> Path:
    """Abstract artwork: a colour field with soft light, waves or shapes, film grain, and an optional big emoji."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter

    rng = random.Random(zlib.crc32(seed_text.encode()))
    pal = palette_for(palette_key or seed_text, look)  # one palette_key for a whole video keeps its colours consistent
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    ang = rng.random() * math.pi
    t = ((xx / w) * math.cos(ang) + (yy / h) * math.sin(ang))
    t = (t - t.min()) / (t.max() - t.min() + 1e-6)
    a, b = np.array(pal[0], np.float32), np.array(pal[1], np.float32)
    base = (a * (1 - t[..., None]) + b * t[..., None]).clip(0, 255).astype(np.uint8)
    img = Image.fromarray(base).convert("RGBA")
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    kind = rng.choice(["orbs", "waves", "shapes", "rays"] if look != "minimal" else ["shapes", "orbs"])
    s = min(w, h)
    if kind == "orbs":
        for _ in range(rng.randint(6, 12)):
            r = rng.uniform(0.08, 0.35) * s
            x, y = rng.uniform(0, w), rng.uniform(0, h)
            c = rng.choice(pal[1:])
            d.ellipse((x - r, y - r, x + r, y + r), fill=c + (rng.randint(50, 130),))
        layer = layer.filter(ImageFilter.GaussianBlur(s * 0.05))
    elif kind == "waves":
        for k in range(5):
            c = pal[1 + k % (len(pal) - 1)]
            amp, freq, ph = rng.uniform(0.03, 0.09) * h, rng.uniform(1.0, 2.6), rng.uniform(0, 6.3)
            base_y = h * (0.35 + 0.13 * k)
            pts = [(x, base_y + amp * math.sin(freq * x / w * 2 * math.pi + ph)) for x in range(0, w + 20, 20)]
            d.polygon(pts + [(w, h), (0, h)], fill=c + (90,))
        layer = layer.filter(ImageFilter.GaussianBlur(s * 0.006))
    elif kind == "shapes":
        for _ in range(rng.randint(5, 9)):
            c = rng.choice(pal[1:]) + (rng.randint(70, 150),)
            x, y, r = rng.uniform(0, w), rng.uniform(0, h), rng.uniform(0.06, 0.24) * s
            if rng.random() < 0.5:
                d.ellipse((x - r, y - r, x + r, y + r), fill=c)
            else:
                n = rng.choice([3, 4, 6])
                rot = rng.uniform(0, 6.3)
                d.polygon([(x + r * math.cos(rot + i * 2 * math.pi / n), y + r * math.sin(rot + i * 2 * math.pi / n)) for i in range(n)], fill=c)
        layer = layer.filter(ImageFilter.GaussianBlur(s * 0.004))
    else:  # rays of light from a corner
        cx, cy = rng.choice([(0, 0), (w, 0), (w * 0.5, -h * 0.1)])
        for k in range(14):
            a0 = k / 14 * math.pi + rng.uniform(-0.05, 0.05)
            a1 = a0 + rng.uniform(0.03, 0.09)
            R = (w + h) * 1.2
            d.polygon([(cx, cy), (cx + R * math.cos(a0), cy + R * math.sin(a0)), (cx + R * math.cos(a1), cy + R * math.sin(a1))],
                      fill=pal[3] + (rng.randint(25, 60),))
        layer = layer.filter(ImageFilter.GaussianBlur(s * 0.02))
    img = Image.alpha_composite(img, layer)
    if emoji:
        _draw_emoji(img, emoji, s, emoji_at)
    grain = (np.random.default_rng(rng.randint(0, 9999)).normal(0, 7, (h, w, 1))).astype(np.float32)
    arr = (np.asarray(img.convert("RGB")).astype(np.float32) + grain).clip(0, 255).astype(np.uint8)
    Image.fromarray(arr).save(out, quality=92)
    return out


EMOJI_FONTS = [("/System/Library/Fonts/Apple Color Emoji.ttc", 160), ("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf", 109)]


def _draw_emoji(img, emoji: str, s: int, at=(0.5, 0.40)) -> None:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    for path, size in EMOJI_FONTS:
        if not Path(path).exists():
            continue
        try:
            font = ImageFont.truetype(path, size)
            tile = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
            ImageDraw.Draw(tile).text((size // 2, size // 2), emoji[:2], font=font, embedded_color=True)
            box = tile.getbbox()
            if not box:
                continue
            tile = tile.crop(box)
            target = int(s * 0.34)
            tile = tile.resize((target, int(target * tile.height / tile.width)), Image.LANCZOS)
            glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
            x, y = int(img.width * at[0] - tile.width / 2), int(img.height * at[1] - tile.height / 2)
            glow.paste((255, 255, 255, 110), (x - 30, y - 30, x + tile.width + 30, y + tile.height + 30), tile.resize((tile.width + 60, tile.height + 60)).getchannel("A"))
            img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(s * 0.04)))
            img.alpha_composite(tile, (x, y))
            return
        except Exception:
            continue


# ---------------------------------------------------------------- one picture, with backups
def generate(prompt: str, w: int, h: int, seed: int, look: str, out: Path, emoji: str = "",
             only: dict | None = None, designer_only: bool = False, emoji_at=(0.5, 0.40),
             palette_key: str = "", ref: Path | None = None, patient: bool = True) -> tuple[Path, str]:
    """Make one picture. Returns (path, which service made it)."""
    look_prompt = LOOKS.get(look, LOOKS["cinematic"])["prompt"]
    full = f"{prompt.strip().rstrip('.')}. {look_prompt}. {NO_TEXT}"
    if designer_only:
        costs.image("designer", "Earful's own designer", "")
        return designer(w, h, prompt, look, out, emoji, emoji_at, palette_key), "Earful's own designer"
    services = [only] if only else [v for v in image_services(load_settings()) if usable_image(v)]
    if not services:  # nothing set up: free Pollinations, no key
        services = [{"id": "free", "service": "pollinations", "model": "flux", "account": "", "key": ""}]
    errors = []
    rounds = 5 if patient else 2
    for attempt in range(rounds):
        any_busy, errors, wait_hint = False, [], 0.0
        for i, svc in enumerate(services):
            jobctl.check()
            label = IMAGE_SERVICES[svc["service"]]["label"]
            try:
                path = ENGINES[svc["service"]](full, w, h, seed, svc, out, ref=ref)
                costs.image(svc["service"], label, svc.get("model") or IMAGE_SERVICES[svc["service"]]["model"])
                return path, label
            except ServiceError as exc:
                any_busy = any_busy or exc.busy
                wait_hint = max(wait_hint, float(getattr(exc, "wait", 0) or 0))
                from .keys import redact

                errors.append(redact(f"{label}: {exc}"))
                print(redact(f"(Picture service {label} failed: {exc})"))
                if i + 1 < len(services):
                    jobctl.status(f"· pictures: {label} failed, trying {IMAGE_SERVICES[services[i + 1]['service']]['label']}…")
        if not any_busy or only or attempt == rounds - 1:
            break
        # Free services queue up: give them real time (12 s, 24 s, 36 s, 48 s) before drawing the picture ourselves.
        pause = min(60.0, max(wait_hint, 12.0 * (attempt + 1)))
        jobctl.status(f"· picture service busy ({errors[-1][:80]}), trying again in {int(pause)} s ({attempt + 2}/{rounds})…")
        jobctl.wait(pause)
    if only:
        raise ServiceError("; ".join(errors))
    jobctl.status("· no picture service worked, Earful is drawing this one itself…")
    costs.image("designer", "Earful's own designer", "")
    return designer(w, h, prompt, look, out, emoji, emoji_at, palette_key), "Earful's own designer"
