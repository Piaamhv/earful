"""The video studio: a video from scratch, like an episode but with pictures.

You give a topic (and notes, links), pick a style, look, cuts, music and a narrator. Earful then:
1. writes a storyboard: scenes, each with narration, on-screen text and a picture idea (your AI writer);
2. records the narration (your voices);
3. makes a picture per scene (your picture services, or Earful's own designer);
4. composes music for the mood (or uses your own song), quietly under the voice;
5. renders it: slow camera moves over each picture, cuts or transitions between scenes, titles,
   bullet points, numbers and word-by-word captions, as a 9:16, 16:9 or 1:1 video.
Afterwards you can edit any scene, ask for a new picture, change the look, cuts or music, and re-render.
Videos are saved in your episodes folder under Videos/."""
from __future__ import annotations

import json
import math
import random
import shutil
import subprocess
import threading
import time
import traceback
import uuid
import zlib
from datetime import datetime
from pathlib import Path

import numpy as np

from . import costs, episodes, images, jobctl, music, video, voices
from .config import episodes_dir, load_settings

SR = 24_000
FPS = 24

STYLES = {
    "storytelling": {"label": "Storytelling", "desc": "A narrated story told in pictures, scene by scene.", "per_scene": 7, "layout": "story",
                     "recommend": {"format": "reel", "seconds": 60, "music": "cinematic", "cuts": "smooth", "look": "cinematic", "captions": True, "narration": True}},
    "presentation": {"label": "Presentation", "desc": "Slides with a title and key points over a picture, like a talk.", "per_scene": 12, "layout": "slides",
                     "recommend": {"format": "youtube", "seconds": 120, "music": "calm", "cuts": "slide", "look": "minimal", "captions": False, "narration": True}},
    "explainer": {"label": "Explainer", "desc": "Explains one idea step by step, with a heading per step.", "per_scene": 9, "layout": "explainer",
                  "recommend": {"format": "youtube", "seconds": 90, "music": "lofi", "cuts": "smooth", "look": "illustration", "captions": True, "narration": True}},
    "toplist": {"label": "Top list", "desc": "“5 things you didn't know…”: numbered, punchy, quick cuts.", "per_scene": 6, "layout": "list",
                "recommend": {"format": "reel", "seconds": 45, "music": "upbeat", "cuts": "fast", "look": "3d", "captions": True, "narration": True}},
    "news": {"label": "News brief", "desc": "A short news-style report with headlines.", "per_scene": 7, "layout": "news",
             "recommend": {"format": "square", "seconds": 45, "music": "news", "cuts": "fast", "look": "photo", "captions": True, "narration": True}},
    "quotes": {"label": "Quotes & ideas", "desc": "Big words over calm pictures, no voice. Great for reels.", "per_scene": 5, "layout": "quote",
               "recommend": {"format": "reel", "seconds": 30, "music": "ambient", "cuts": "fade", "look": "watercolor", "captions": False, "narration": False}},
}
CUTS = {
    "smooth": {"label": "Smooth (crossfade, slow zoom)", "t": 0.7, "zoom": 0.10},
    "fast": {"label": "Fast cuts (punchy)", "t": 0.0, "zoom": 0.16},
    "slide": {"label": "Slide (push to the next)", "t": 0.5, "zoom": 0.07},
    "fade": {"label": "Fade through black", "t": 0.9, "zoom": 0.08},
}
def emoji_spot(layout: str, fmt: str) -> tuple[float, float]:
    """Where Earful's designer puts the scene's emoji, so it doesn't sit under the text."""
    wide = fmt == "youtube"
    return {"slides": (0.76, 0.48) if wide else (0.5, 0.24), "list": (0.5, 0.56), "quote": (0.5, 0.17),
            "news": (0.5, 0.36), "explainer": (0.5, 0.45), "story": (0.5, 0.42)}.get(layout, (0.5, 0.42))


REQUEST_SIZE = {"reel": (864, 1536), "youtube": (1536, 864), "square": (1088, 1088)}  # what we ask picture services for
_LOCK = episodes._WORK  # videos and episodes take turns (they share the voices)


class Cancelled(Exception):
    pass


def root() -> Path:
    path = episodes_dir(load_settings()) / "Videos"
    path.mkdir(parents=True, exist_ok=True)
    return path


def load(vid: str) -> dict | None:
    path = root() / vid / "video.json"
    if not (vid and "/" not in vid and ".." not in vid and path.exists()):
        return None
    return json.loads(path.read_text())


def save(meta: dict) -> None:
    folder = root() / meta["id"]
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / "video.json.tmp"
    tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    tmp.replace(folder / "video.json")


def list_all() -> list[dict]:
    out = []
    for f in root().glob("*/video.json"):
        try:
            m = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        out.append({k: m.get(k) for k in ("id", "title", "style", "options", "file", "thumb", "duration", "created", "needs_render")}
                   | {"scenes": len(m.get("scenes", []))})
    return sorted(out, key=lambda m: m.get("created") or "", reverse=True)


def delete(vid: str) -> None:
    if load(vid):
        shutil.rmtree(root() / vid)


# ---------------------------------------------------------------- 1. storyboard
def storyboard(req: dict, source_text: str, progress) -> dict:
    from .llm import LLM

    style = STYLES.get(req["style"], STYLES["storytelling"])
    seconds = int(req.get("seconds") or style["recommend"]["seconds"])
    n = max(3, min(30, round(seconds / style["per_scene"])))
    wps = 2.0 if req.get("language") == "Persian" else 2.4  # spoken words per second
    words = max(6, int(seconds / n * wps)) if req.get("narration", True) else 0
    layout = style["layout"]
    extra = {
        "slides": 'Each scene is a slide: "heading" is the slide title (max 6 words) and "bullets" are 2-3 key points (max 7 words each). The narration explains the slide.',
        "explainer": '"heading" names the step (max 6 words). No bullets.',
        "list": f'It is a numbered list counting down from {n - 1} to 1 after a 1-scene hook; the hook has "heading" = the list title, each item has "heading" = the item name (max 5 words).',
        "news": '"heading" is a short headline (max 7 words) for each scene, like a news lower third.',
        "quote": '"heading" is a short attribution or theme (max 5 words). "narration" holds the on-screen quote or idea itself (max 18 words), no voice will read it.',
        "story": '"heading" is optional: only for chapter titles (max 4 words), otherwise "".',
    }[layout]
    system = (
        "You write storyboards for short videos. Reply with JSON only, no commentary, in this shape:\n"
        '{"title": "...", "scenes": [{"narration": "...", "heading": "...", "bullets": ["..."], '
        '"image_prompt": "...", "emoji": "..."}]}\n'
        f"Write exactly {n} scenes. {extra}\n"
        f"Narration: about {words or 12} words per scene, spoken language, vivid and clear, in {req.get('language', 'English')}. "
        "The first scene hooks the viewer in the first seconds; the last one lands a memorable ending.\n"
        "image_prompt: ALWAYS in English, a concrete visual description of one striking picture for that scene "
        "(subject, setting, composition, light, mood). Never ask for text, letters, logos or real people's faces. "
        "Keep the same main characters and setting described consistently across scenes.\n"
        "emoji: one emoji that fits the scene. heading and bullets in the video's language."
    )
    user = (f"Topic: {req['topic']}\nStyle: {style['label']}: {style['desc']}\n"
            + (f"Extra instructions: {req['extra']}\n" if req.get("extra") else "")
            + (f"\nMaterial to base it on:\n{source_text[:40000]}" if source_text else ""))
    progress(0.03, "Writing the storyboard…")
    data = LLM(load_settings()).chat_json(system, user, max_tokens=6000)
    scenes = []
    for s in (data.get("scenes") or [])[:30]:
        scenes.append({"id": uuid.uuid4().hex[:6], "narration": str(s.get("narration") or "").strip(),
                       "heading": str(s.get("heading") or "").strip(), "bullets": [str(b).strip() for b in (s.get("bullets") or [])][:4],
                       "image_prompt": str(s.get("image_prompt") or req["topic"]).strip(), "emoji": str(s.get("emoji") or "")[:4],
                       "image": "", "image_by": "", "audio": "", "audio_text": "", "image_prompt_used": ""})
    if not scenes:
        raise RuntimeError("The AI writer didn't return any scenes. Try again, or try another AI writer.")
    return {"title": str(data.get("title") or req["topic"])[:120], "scenes": scenes}


# ---------------------------------------------------------------- 2-3. narration and pictures
def build_assets(meta: dict, progress, new_pictures: bool = False) -> None:
    """Record narration and make pictures for scenes that need them (new or changed)."""
    folder = root() / meta["id"]
    (folder / "scenes").mkdir(parents=True, exist_ok=True)
    opts = meta["options"]
    voice = opts.get("voice") if opts.get("narration", True) else None
    if voice:
        voices.ensure_ready([voice], lambda f, m: progress(0.10, m))
    n = len(meta["scenes"])
    for i, sc in enumerate(meta["scenes"]):
        if voice and sc["narration"] and (sc.get("audio_text") != sc["narration"] or sc.get("audio_voice") != voice
                                          or not (folder / sc.get("audio", "")).is_file()):
            progress(0.12 + 0.30 * i / n, f"Recording scene {i + 1} of {n}…")
            audio = voices.speak(sc["narration"], voice, float(opts.get("speed", 1.0)), None, meta.get("language"))
            name = f"scenes/{sc['id']}.wav"
            import soundfile as sf

            sf.write(folder / name, audio.astype(np.float32), SR)
            sc.update(audio=name, audio_text=sc["narration"], audio_voice=voice)
        jobctl.check()
    w, h = REQUEST_SIZE[opts["format"]]
    for i, sc in enumerate(meta["scenes"]):
        stale = (new_pictures or not sc.get("image") or not (folder / sc["image"]).is_file()
                 or sc.get("image_prompt_used") != sc["image_prompt"] or sc.get("image_look") != opts["look"]
                 or sc.get("image_format") != opts["format"])
        if stale:
            progress(0.45 + 0.33 * i / n, f"Making the picture for scene {i + 1} of {n}…")
            name = f"scenes/{sc['id']}-{int(time.time() * 1000) % 100000}.jpg"
            seed = zlib.crc32((meta["id"] + sc["id"] + sc["image_prompt"]).encode()) % 1_000_000
            _, by = images.generate(sc["image_prompt"], w, h, seed, opts["look"], folder / name, sc.get("emoji", ""),
                                    designer_only=opts.get("pictures") == "designer",
                                    emoji_at=emoji_spot(STYLES.get(meta["style"], STYLES["storytelling"])["layout"], opts["format"]))
            old = sc.get("image")
            sc.update(image=name, image_by=by, image_prompt_used=sc["image_prompt"], image_look=opts["look"], image_format=opts["format"])
            if old and old != name:
                (folder / old).unlink(missing_ok=True)
        jobctl.check()


def new_picture(vid: str, index: int, prompt: str | None = None) -> dict:
    """Ask for a fresh picture for one scene (a new seed), right away."""
    meta = load(vid)
    sc = meta["scenes"][index]
    if prompt:
        sc["image_prompt"] = prompt.strip()
    folder = root() / vid
    w, h = REQUEST_SIZE[meta["options"]["format"]]
    name = f"scenes/{sc['id']}-{int(time.time() * 1000) % 100000}.jpg"
    costs.begin()
    try:
        _, by = images.generate(sc["image_prompt"], w, h, random.randint(0, 999_999), meta["options"]["look"], folder / name,
                                sc.get("emoji", ""), designer_only=meta["options"].get("pictures") == "designer",
                                emoji_at=emoji_spot(STYLES.get(meta["style"], STYLES["storytelling"])["layout"], meta["options"]["format"]))
    finally:
        items = costs.end()
    if sc.get("image"):
        (folder / sc["image"]).unlink(missing_ok=True)
    sc.update(image=name, image_by=by, image_prompt_used=sc["image_prompt"], image_look=meta["options"]["look"],
              image_format=meta["options"]["format"])
    meta["needs_render"] = True
    if items:
        meta.setdefault("costs", []).append(costs.summarize(items, f"New picture for scene {index + 1}"))
    save(meta)
    return meta


# ---------------------------------------------------------------- 4. timeline and sound
def timeline(meta: dict) -> list[tuple[float, float]]:
    """(start, end) of each scene: the narration decides; without it, reading time."""
    folder = root() / meta["id"]
    opts = meta["options"]
    out, t = [], 0.35
    n = max(1, len(meta["scenes"]))
    target = float(opts.get("seconds") or 60)
    for i, sc in enumerate(meta["scenes"]):
        if opts.get("narration", True) and sc.get("audio") and (folder / sc["audio"]).is_file():
            import soundfile as sf

            d = sf.info(folder / sc["audio"]).duration + 0.55
        else:
            words = len((sc.get("narration") or "").split()) + len(sc.get("heading", "").split()) + sum(len(b.split()) for b in sc.get("bullets", []))
            d = max(target / n, words / 2.6 + 1.2, 2.5)
        out.append((t, t + d))
        t += d
    return out


def soundtrack(meta: dict, spans: list[tuple[float, float]], total: float, progress) -> Path:
    folder = root() / meta["id"]
    opts = meta["options"]
    n_total = int(total * SR)
    voice = np.zeros(n_total, np.float32)
    if opts.get("narration", True):
        import soundfile as sf

        for sc, (a, _) in zip(meta["scenes"], spans):
            if sc.get("audio") and (folder / sc["audio"]).is_file():
                x, _ = sf.read(folder / sc["audio"], dtype="float32")
                s = int(a * SR)
                x = x[: max(0, n_total - s)]
                voice[s: s + len(x)] += x
    progress(0.80, "Adding the music…")
    mood = opts.get("music", "off")
    bed = None
    if mood == "own" and meta.get("song") and (folder / meta["song"]).is_file():
        raw = subprocess.run([video.ffmpeg(), "-v", "error", "-i", str(folder / meta["song"]), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                             capture_output=True, check=True).stdout
        song = np.frombuffer(raw, np.float32)
        if len(song):
            reps = int(math.ceil(n_total / len(song)))
            bed = np.tile(song, reps)[:n_total].copy()
            peak = np.abs(bed).max() or 1
            bed *= 0.9 / peak
    elif mood not in ("off", "own", ""):
        bed = music.render(total, mood, SR, zlib.crc32(meta["id"].encode()) % 10_000)[:n_total]
        if len(bed) < n_total:
            bed = np.pad(bed, (0, n_total - len(bed)))
    out = voice.copy()
    if bed is not None:
        hop = int(0.05 * SR)
        frames = n_total // hop + 1
        padded = np.pad(np.abs(voice), (0, frames * hop - n_total))
        active = (padded.reshape(frames, hop).max(axis=1) > 0.03).astype(np.float32)
        active = music._smooth(active, attack=0.6, release=0.1)
        vad = np.interp(np.arange(n_total), np.arange(frames) * hop, active).astype(np.float32)
        talk, alone = 10 ** (-19 / 20), 10 ** (-7 / 20)
        gain = alone + (talk - alone) * vad if opts.get("narration", True) else np.full(n_total, alone, np.float32)
        fade = min(n_total, int(0.8 * SR))
        gain[:fade] *= np.linspace(0, 1, fade)
        tail = min(n_total, int(2.0 * SR))
        gain[-tail:] *= np.linspace(1, 0, tail)
        out += bed * gain
    peak = float(np.abs(out).max() or 1.0)
    out *= min(1.0, 0.89 / peak) if peak > 0.89 else 1.0
    path = folder / "soundtrack.wav"
    import soundfile as sf

    sf.write(path, out.astype(np.float32), SR)
    return path


# ---------------------------------------------------------------- 5. the render
def _ease(p: float) -> float:
    return p * p * (3 - 2 * p)


class Shot:
    """One scene on screen: its picture with a slow camera move, and its text layers."""

    def __init__(self, meta, i, sc, span, size, opts, layout):
        from PIL import Image

        w, h = size
        self.span, self.size, self.layout = span, size, layout
        folder = root() / meta["id"]
        try:
            img = Image.open(folder / sc["image"]).convert("RGB")
        except Exception:
            img = Image.open(images.designer(w, h, sc["image_prompt"], opts["look"], folder / "scenes" / f"{sc['id']}-fallback.jpg"))
        margin = 1.0 + CUTS[opts["cuts"]]["zoom"] + 0.02
        bw, bh = int(w * margin), int(h * margin)
        scale = max(bw / img.width, bh / img.height)
        img = img.resize((int(img.width * scale) + 1, int(img.height * scale) + 1), Image.LANCZOS)
        left, top = (img.width - bw) // 2, (img.height - bh) // 2
        self.big = img.crop((left, top, left + bw, top + bh))
        rng = random.Random(zlib.crc32(sc["id"].encode()))
        z = CUTS[opts["cuts"]]["zoom"]
        self.z0, self.z1 = (1.0, 1.0 + z) if rng.random() < 0.6 else (1.0 + z, 1.0)
        self.dx, self.dy = rng.uniform(-1, 1), rng.uniform(-1, 1)
        self.punch = opts["cuts"] == "fast"
        self.layers: dict = {}
        self.sc, self.i, self.meta, self.opts = sc, i, meta, opts

    def picture(self, t: float) -> np.ndarray:
        from PIL import Image

        a, b = self.span
        p = _ease(min(1.0, max(0.0, (t - a) / max(0.1, b - a))))
        z = self.z0 + (self.z1 - self.z0) * p
        if self.punch:  # a quick push-in at the start of each fast cut
            k = min(1.0, max(0.0, (t - a) / 0.25))
            z *= 1.0 + 0.05 * (1 - k)
        w, h = self.size
        bw, bh = self.big.size
        cw, ch = bw / z, bh / z  # the part of the (slightly larger) picture that fills the frame
        room_x, room_y = (bw - cw) / 2, (bh - ch) / 2
        cx = bw / 2 + self.dx * room_x * (p - 0.5)
        cy = bh / 2 + self.dy * room_y * (p - 0.5)
        box = (cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2)
        return np.asarray(self.big.resize((w, h), Image.BILINEAR, box=box))


def _text_layer(size, draw_fn):
    from PIL import Image

    img = Image.new("RGBA", size, (0, 0, 0, 0))
    draw_fn(img)
    return np.asarray(img)


def _shade(size, where: str, strength: float = 0.62) -> np.ndarray:
    """A soft dark gradient so white text reads on any picture."""
    w, h = size
    a = np.zeros((h, w), np.float32)
    yy = np.linspace(0, 1, h)[:, None]
    xx = np.linspace(0, 1, w)[None, :]
    if where == "bottom":
        a = np.clip((yy - 0.45) / 0.55, 0, 1) ** 1.4 * strength * np.ones((1, w))
    elif where == "top":
        a = np.clip((0.35 - yy) / 0.35, 0, 1) ** 1.4 * strength * np.ones((1, w))
    elif where == "left":
        a = np.clip((0.62 - xx) / 0.62, 0, 1) ** 1.2 * strength * np.ones((h, 1))
    elif where == "all":
        a = np.full((h, w), strength * 0.75, np.float32)
    layer = np.zeros((h, w, 4), np.uint8)
    layer[..., 3] = (a * 255).astype(np.uint8)
    return layer


def overlays(shot: Shot, n_scenes: int, rtl: bool, title: str, first: bool) -> list[tuple[float, np.ndarray]]:
    """Text for one scene, as (time it appears, RGBA layer). Bullets appear one by one."""
    from PIL import Image, ImageDraw

    w, h = shot.size
    sc, layout = shot.sc, shot.layout
    a, b = shot.span
    tall, wide = h > w * 1.3, w > h * 1.3
    m = int(min(w, h) * 0.07)
    big = int(w * (0.075 if tall else 0.045 if wide else 0.065))
    mid = int(big * 0.62)
    out = []
    heading = sc.get("heading", "")
    if layout == "slides":
        bullets = sc.get("bullets", [])
        box = (m, int(h * (0.42 if tall else 0.22)), int(w * (0.92 if tall else 0.56)), h - m)

        def draw(k):
            def fn(img):
                img.alpha_composite(Image.fromarray(_shade(shot.size, "bottom" if tall else "left", 0.78)))
                y = video.draw_text_block(img, heading, box, big, 3, align="start")
                y += int(big * 0.4)
                d = ImageDraw.Draw(img)
                for j, bl in enumerate(bullets[:k]):
                    dot = int(mid * 0.32)
                    dx = box[2] - dot * 2 if rtl else box[0]
                    d.ellipse((dx, y + mid * 0.42, dx + dot, y + mid * 0.42 + dot), fill=(255, 210, 90, 255))
                    inner = (box[0], y, box[2] - dot * 3, box[3]) if rtl else (box[0] + dot * 3, y, box[2], box[3])
                    y = video.draw_text_block(img, bl, inner, mid, 3, fill=(255, 255, 255, 235), align="start") + int(mid * 0.35)
            return fn

        out.append((a, _text_layer(shot.size, draw(0))))
        for k in range(1, len(bullets) + 1):
            out.append((a + (b - a) * (0.15 + 0.6 * (k - 1) / max(1, len(bullets))), _text_layer(shot.size, draw(k))))
    elif layout == "quote":
        def fn(img):
            img.alpha_composite(Image.fromarray(_shade(shot.size, "all", 0.55)))
            y = video.draw_text_block(img, "“" + sc.get("narration", "") + "”", (m, int(h * 0.30), w - m, int(h * 0.75)), int(big * 0.95), 7)
            if heading:
                video.draw_text_block(img, "— " + heading, (m, y + int(big * 0.4), w - m, h - m), mid, 2, fill=(255, 255, 255, 200))
        out.append((a + 0.3, _text_layer(shot.size, fn)))
    else:
        def fn(img):
            from PIL import Image

            img.alpha_composite(Image.fromarray(_shade(shot.size, "bottom", 0.7)))
            if layout in ("story", "explainer", "news"):
                img.alpha_composite(Image.fromarray(_shade(shot.size, "top", 0.45)))
            d = ImageDraw.Draw(img)
            if layout == "list" and shot.i > 0:
                num = str(n_scenes - shot.i)
                f = video.font(num, int(big * 2.2))
                tw = f.getlength(num)
                d.text(((w - tw) / 2, int(h * 0.08)), num, font=f, fill=(255, 210, 90, 255), stroke_width=4, stroke_fill=(0, 0, 0, 120))
                video.draw_text_block(img, heading, (m, int(h * 0.08 + big * 2.6), w - m, int(h * 0.4)), big, 2)
            elif layout == "list":
                video.draw_text_block(img, heading or title, (m, int(h * 0.10), w - m, int(h * 0.4)), big, 3)
            elif layout == "news" and heading:
                bar_h = int(mid * 1.9)
                y0 = int(h * (0.62 if tall else 0.66))
                d.rectangle((0, y0, w, y0 + bar_h), fill=(200, 30, 45, 235))
                video.draw_text_block(img, heading, (m, y0 + int(bar_h * 0.22), w - m, y0 + bar_h), mid, 1, align="start")
                tag = "EARFUL NEWS"
                tf = video.font(tag, int(mid * 0.55))
                d.rectangle((m, y0 - int(mid * 0.9), m + tf.getlength(tag) + mid * 0.6, y0), fill=(255, 255, 255, 240))
                d.text((m + mid * 0.3, y0 - int(mid * 0.8)), tag, font=tf, fill=(200, 30, 45, 255))
            elif heading:
                video.draw_text_block(img, heading, (m, int(h * 0.07), w - m, int(h * 0.3)), mid if layout == "story" else big, 2)
        out.append((a, _text_layer(shot.size, fn)))
    if first and layout not in ("list", "quote"):  # the video's title over the first seconds; scene 1's text waits for it
        out = [(max(at, 2.3) if at != -1.0 else at, layer) for at, layer in out]
        def tfn(img):
            from PIL import Image

            img.alpha_composite(Image.fromarray(_shade(shot.size, "all", 0.5)))
            video.draw_text_block(img, title, (m, int(h * 0.36), w - m, int(h * 0.64)), int(big * 1.1), 4)
        out.append((-1.0, _text_layer(shot.size, tfn)))  # -1: the title card, shown for the first 2.4 s
    return out


_PREP: dict = {}


def _prepare(layer: np.ndarray):
    """Once per layer: where it draws, and its colour × alpha, as integers for fast blending."""
    key = id(layer)
    if key not in _PREP:
        alpha = layer[..., 3]
        ys, xs = np.nonzero(alpha)
        if not len(ys):
            _PREP[key] = (layer, None)
        else:
            y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
            a = alpha[y0:y1, x0:x1].astype(np.uint16)[..., None]
            pre = layer[y0:y1, x0:x1, :3].astype(np.uint16) * a
            _PREP[key] = (layer, (y0, y1, x0, x1, (255 - a), pre, a))
    return _PREP[key][1]


def blend_into(frame: np.ndarray, layer: np.ndarray, alpha: float = 1.0, region=None) -> None:
    """Alpha-blend an RGBA layer onto the frame (only where it draws; integer maths unless it's fading)."""
    prep = _prepare(layer)
    if prep is None or alpha <= 0:
        return
    y0, y1, x0, x1, inv, pre, a = prep
    if region is not None:  # only part of the layer (e.g. one lit word)
        rx0, ry0, rx1, ry1 = region
        sy0, sy1, sx0, sx1 = max(y0, ry0), min(y1, ry1), max(x0, rx0), min(x1, rx1)
        if sy1 <= sy0 or sx1 <= sx0:
            return
        inv = inv[sy0 - y0: sy1 - y0, sx0 - x0: sx1 - x0]
        pre = pre[sy0 - y0: sy1 - y0, sx0 - x0: sx1 - x0]
        a = a[sy0 - y0: sy1 - y0, sx0 - x0: sx1 - x0]
        y0, y1, x0, x1 = sy0, sy1, sx0, sx1
    f = frame[y0:y1, x0:x1]
    if alpha >= 0.999:
        frame[y0:y1, x0:x1] = ((f.astype(np.uint16) * inv + pre + 127) // 255).astype(np.uint8)
    else:
        k = alpha
        af = a.astype(np.float32) * k / 255.0
        frame[y0:y1, x0:x1] = (f * (1 - af) + (pre.astype(np.float32) / np.maximum(a, 1)) * af).astype(np.uint8)


def render(meta: dict, progress) -> dict:
    from PIL import Image

    folder = root() / meta["id"]
    opts = meta["options"]
    w, h = video.FORMATS[opts["format"]]["size"]
    layout = STYLES.get(meta["style"], STYLES["storytelling"])["layout"]
    spans = timeline(meta)
    total = spans[-1][1] + 0.9
    sound = soundtrack(meta, spans, total, progress)
    progress(0.82, "Setting up the scenes…")
    rtl = meta.get("language") == "Persian"
    shots = [Shot(meta, i, sc, span, (w, h), opts, layout) for i, (sc, span) in enumerate(zip(meta["scenes"], spans))]
    layers = [overlays(s, len(shots), rtl, meta["title"], i == 0) for i, s in enumerate(shots)]
    # word-by-word captions
    cap_pages = []
    if opts.get("captions") and opts.get("narration", True) and layout not in ("quote", "slides"):
        lines = [{"speaker": "A", "text": sc["narration"]} for sc in meta["scenes"]]
        times = [a for a, _ in spans]
        tall = h > w * 1.3
        cap_size = int(w * (0.058 if tall else 0.034 if w > h * 1.3 else 0.05))
        cap_box = (int(w * 0.07), int(h * (0.66 if tall else 0.70)), int(w * 0.93), int(h * 0.94))
        cap_pages = video.paginate(lines, times, {"A": ""}, 0, total, total, cap_size, cap_box[2] - cap_box[0], 2 if not tall else 3)
        for p in cap_pages:
            p.t1 = min(p.t1, next((b for a, b in spans if a <= p.t0 < b), p.t1))
    cut = CUTS[opts["cuts"]]
    T = cut["t"]
    n_frames = int(total * FPS)
    name = f"video-{datetime.now().strftime('%Y%m%d-%H%M%S')}.mp4"
    path = folder / name
    cmd = [video.ffmpeg(), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(FPS), "-i", "-",
           "-i", str(sound), "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    cap_i, cap_cur, cap_cache = 0, None, {}
    started = time.time()
    thumb = None

    def scene_frame(k: int, t: float) -> np.ndarray:
        frame = shots[k].picture(t).copy()
        title_card = next((l for at, l in layers[k] if at == -1.0), None)
        # the latest text layer that has appeared (bullets build up), fading in over 0.3 s
        shown = [(at, l) for at, l in layers[k] if at != -1.0 and at <= t]
        if shown:
            at, layer = shown[-1]
            prev = shown[-2][1] if len(shown) > 1 else None
            fade = min(1.0, (t - at) / 0.3) if at > shots[k].span[0] + 0.01 else 1.0
            if prev is not None and fade < 1.0:
                blend_into(frame, prev, 1.0 - fade)
            blend_into(frame, layer, fade)
        if title_card is not None and t < 2.4:  # the video's title over the first seconds
            blend_into(frame, title_card, 1.0 if t < 1.9 else (2.4 - t) / 0.5)
        return frame

    try:
        k = 0
        for f in range(n_frames):
            t = f / FPS
            if f % 12 == 0:
                jobctl.check()
                left = (time.time() - started) / max(1, f) * (n_frames - f)
                progress(0.84 + 0.15 * f / n_frames, f"Rendering… {int(f / n_frames * 100)}%"
                         + (f" (about {int(left // 60)} min {int(left % 60)} s left)" if f > 48 else ""))
            while k + 1 < len(shots) and t >= shots[k + 1].span[0]:
                k += 1
            frame = scene_frame(k, t)
            nxt = k + 1 if k + 1 < len(shots) else None
            if nxt is not None and T > 0 and t >= shots[nxt].span[0] - T:
                q = _ease((t - (shots[nxt].span[0] - T)) / T)
                other = scene_frame(nxt, shots[nxt].span[0])
                if opts["cuts"] == "slide":
                    off = int(w * q)
                    frame = np.concatenate([frame[:, off:], other[:, :off]], axis=1) if off else frame
                elif opts["cuts"] == "fade":
                    frame = (frame * max(0.0, 1 - 2 * q) if q < 0.5 else other * min(1.0, 2 * q - 1)).astype(np.uint8)
                else:
                    frame = (frame * (1 - q) + other * q).astype(np.uint8)
            # captions
            if cap_pages:
                while cap_i + 1 < len(cap_pages) and cap_pages[cap_i + 1].t0 <= t:
                    cap_i += 1
                page = cap_pages[cap_i] if cap_pages[cap_i].t0 - 0.15 <= t <= cap_pages[cap_i].t1 + 0.08 else None
                if page is not cap_cur:
                    cap_cur, cap_cache = page, {}
                    if page is not None and page.dim is None:
                        tall = h > w * 1.3
                        cap_size = int(w * (0.058 if tall else 0.034 if w > h * 1.3 else 0.05))
                        video.render_page(page, w, h, (int(w * 0.07), int(h * (0.66 if tall else 0.70)), int(w * 0.93), int(h * 0.94)),
                                          cap_size, 3 if tall else 2, ((0, 0, 0), (255, 255, 255)))
                if page is not None:
                    lit = sum(1 for e in page.ends if e - 0.18 <= t)
                    blend_into(frame, page.dim)
                    for j in range(lit):
                        blend_into(frame, page.bright, region=page.boxes[j])
            if f == min(n_frames - 1, int(FPS * 3)):
                thumb = frame.copy()
            proc.stdin.write(np.ascontiguousarray(frame).tobytes())
        proc.stdin.close()
        err = proc.stderr.read().decode(errors="replace")
        if proc.wait() != 0:
            raise RuntimeError(f"ffmpeg couldn't make the video: {err[-400:]}")
    except BaseException:
        proc.kill()
        path.unlink(missing_ok=True)
        raise
    _PREP.clear()
    if thumb is not None:
        Image.fromarray(thumb).resize((w // 3, h // 3)).save(folder / "thumb.jpg", quality=85)
    old = meta.get("file")
    if old and old != name:
        (folder / old).unlink(missing_ok=True)
    meta.update(file=name, thumb="thumb.jpg", duration=round(total, 1), needs_render=False,
                rendered=datetime.now().isoformat(timespec="seconds"))
    return meta


# ---------------------------------------------------------------- jobs
def start(req: dict, source_text: str = "", vid: str | None = None, new_pictures: bool = False) -> str:
    """New video (req) or a re-render of an existing one (vid)."""
    job_id = uuid.uuid4().hex[:10]
    title = (load(vid) or {}).get("title") if vid else (req.get("topic") or "New video")[:80]
    episodes.JOBS[job_id] = {"id": job_id, "kind": "studio", "title": f"Video: {title}"[:90], "progress": 0.0, "message": "Starting…",
                             "done": False, "error": None, "episode": None, "video_id": vid, "cancel": False,
                             "started": time.time(), "recorded_sec": 0.0, "_audio": []}
    threading.Thread(target=_run, args=(job_id, req, source_text, vid, new_pictures), daemon=True).start()
    return job_id


def _run(job_id: str, req: dict, source_text: str, vid: str | None, new_pictures: bool) -> None:
    job = episodes.JOBS[job_id]

    def progress(fraction: float, message: str) -> None:
        if job["cancel"]:
            raise episodes.Cancelled()
        job["progress"], job["message"], job["_base"] = round(fraction, 3), message, message

    def detail(text: str) -> None:
        job["message"] = f"{job.get('_base', '')} {text}".strip()

    try:
        while not _LOCK.acquire(timeout=0.5):
            progress(0.0, "Waiting for the episode or video before it…")
    except episodes.Cancelled:
        job["error"], job["done"] = "Cancelled.", True
        return
    episodes.RUNNING["id"] = job_id
    jobctl.start(detail)
    costs.begin()
    if job["cancel"]:
        jobctl.cancel()
    meta = None
    try:
        if vid:
            meta = load(vid)
            what = "Re-rendered"
        else:
            what = "Made the video"
            opts = {k: req.get(k) for k in ("format", "seconds", "music", "cuts", "look", "captions", "narration", "voice", "speed", "pictures")}
            opts["format"] = opts["format"] if opts["format"] in video.FORMATS else "reel"
            opts["cuts"] = opts["cuts"] if opts["cuts"] in CUTS else "smooth"
            opts["look"] = opts["look"] if opts["look"] in images.LOOKS else "cinematic"
            opts["narration"] = bool(opts.get("narration", True)) and bool(opts.get("voice"))
            meta = {"id": datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4], "topic": req["topic"], "extra": req.get("extra", ""),
                    "style": req.get("style") if req.get("style") in STYLES else "storytelling", "language": req.get("language", "English"),
                    "options": opts, "created": datetime.now().isoformat(timespec="seconds"), "costs": []}
            if req.get("song_path"):
                (root() / meta["id"]).mkdir(parents=True, exist_ok=True)
                song = Path(req["song_path"])
                shutil.move(str(song), root() / meta["id"] / f"song{song.suffix}")
                meta["song"] = f"song{song.suffix}"
            meta.update(storyboard(dict(req, style=meta["style"]), source_text, progress))
            save(meta)
            job["video_id"] = meta["id"]
        build_assets(meta, progress, new_pictures)
        save(meta)
        render(meta, progress)
        run = costs.summarize(costs.end(), what)
        if run["lines"]:
            meta.setdefault("costs", []).append(run)
        save(meta)
        job["video"] = {"id": meta["id"], "title": meta["title"]}
        job["progress"], job["message"] = 1.0, "Done! Your video is ready."
    except (episodes.Cancelled, jobctl.Cancelled):
        job["error"] = "Cancelled."
        if meta:
            save(meta)
    except Exception as exc:
        traceback.print_exc()
        job["error"] = str(exc) or exc.__class__.__name__
        if meta and meta.get("scenes"):
            meta["needs_render"] = True
            save(meta)
    finally:
        costs.end()
        jobctl.finish()
        episodes.RUNNING["id"] = None
        _LOCK.release()
        job["done"] = True


def update(vid: str, data: dict) -> dict:
    """Save edits: title, scenes (text, prompts, order, added or removed) and options. Re-render to see them."""
    meta = load(vid)
    if "title" in data:
        meta["title"] = str(data["title"])[:120]
    if isinstance(data.get("scenes"), list):
        old = {s["id"]: s for s in meta["scenes"]}
        scenes = []
        for s in data["scenes"][:40]:
            base = dict(old.get(s.get("id"), {"id": uuid.uuid4().hex[:6], "image": "", "audio": "", "audio_text": "", "image_prompt_used": ""}))
            for f in ("narration", "heading", "image_prompt", "emoji"):
                if f in s:
                    base[f] = str(s[f] or "").strip()
            if "bullets" in s:
                base["bullets"] = [str(b).strip() for b in s["bullets"] if str(b).strip()][:4]
            base.setdefault("bullets", [])
            base.setdefault("emoji", "")
            base.setdefault("image_prompt", meta["topic"])
            scenes.append(base)
        removed = set(old) - {s["id"] for s in scenes}
        for rid in removed:
            for f in ("image", "audio"):
                if old[rid].get(f):
                    (root() / vid / old[rid][f]).unlink(missing_ok=True)
        meta["scenes"] = scenes
    if isinstance(data.get("options"), dict):
        o = data["options"]
        for k in ("format", "music", "cuts", "look", "captions", "narration", "voice", "speed", "pictures"):
            if k in o:
                meta["options"][k] = o[k]
        meta["options"]["narration"] = bool(meta["options"].get("narration")) and bool(meta["options"].get("voice"))
    meta["needs_render"] = True
    save(meta)
    return meta
