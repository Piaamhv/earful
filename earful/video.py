"""Videos from an episode: Reels / TikTok / Shorts (9:16), YouTube (16:9) or a square post (1:1).

Each video is an "audiogram": the episode's colours, its title, bars that move with the voices, and big
captions that light up word by word as they're spoken (Persian included, right to left). The clip can be
the best moment (the AI writer picks it), the start, or the whole episode. Frames are drawn with numpy and
Pillow and encoded by ffmpeg (yours, or the one that comes with the imageio-ffmpeg package)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
import time
import traceback
import uuid
import zlib
from colorsys import hls_to_rgb
from datetime import datetime
from pathlib import Path

import numpy as np

from . import costs
from .config import episodes_dir, load_settings

FPS = 24
FORMATS = {
    "reel": {"size": (1080, 1920), "label": "Reel · TikTok · Shorts", "ratio": "9:16"},
    "youtube": {"size": (1920, 1080), "label": "YouTube", "ratio": "16:9"},
    "square": {"size": (1080, 1080), "label": "Square post", "ratio": "1:1"},
}
CLIPS = {
    "best30": ("best", 30), "best60": ("best", 60), "best90": ("best", 90),
    "start60": ("start", 60), "full": ("full", 0),
}
_LOCK = threading.Lock()  # one video at a time (episodes can still be made alongside)

ARABIC = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")
DEVANAGARI = re.compile(r"[ऀ-ॿ]")


class Cancelled(Exception):
    pass


def ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise RuntimeError("Making videos needs ffmpeg. Re-run Install Earful.command, or install it with: brew install ffmpeg") from exc


# ---------------------------------------------------------------- fonts (Latin, Persian/Arabic, CJK, Devanagari)
FONT_CANDIDATES = {
    "latin": ["/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
              "/System/Library/Fonts/Supplemental/Arial Rounded Bold.ttf", "/System/Library/Fonts/Helvetica.ttc",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
    "arabic": ["/System/Library/Fonts/Supplemental/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf",
               "/System/Library/Fonts/Supplemental/Tahoma Bold.ttf", "/System/Library/Fonts/Supplemental/Tahoma.ttf",
               "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/System/Library/Fonts/GeezaPro.ttc",
               "/System/Library/Fonts/Supplemental/GeezaPro.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
    "cjk": ["/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc",
            "/System/Library/Fonts/STHeiti Medium.ttc", "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"],
    "devanagari": ["/System/Library/Fonts/Kohinoor.ttc", "/System/Library/Fonts/Supplemental/Devanagari Sangam MN.ttc",
                   "/System/Library/Fonts/Supplemental/Arial Unicode.ttf", "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf"],
}
FONT_NEEDS = {"latin": "A", "arabic": "ﺳا", "cjk": "你あ", "devanagari": "क"}
_font_paths: dict[str, str | None] = {}
_fonts: dict[tuple, object] = {}


def _has_glyphs(path: str, chars: str) -> bool:
    try:
        from fontTools.ttLib import TTFont

        font = TTFont(path, fontNumber=0, lazy=True)
        cmap = font.getBestCmap() or {}
        return all(ord(c) in cmap for c in chars)
    except Exception:
        return False


def _script(text: str) -> str:
    if ARABIC.search(text):
        return "arabic"
    if CJK.search(text):
        return "cjk"
    if DEVANAGARI.search(text):
        return "devanagari"
    return "latin"


def font(text: str, size: int):
    from PIL import ImageFont

    script = _script(text)
    if script not in _font_paths:
        _font_paths[script] = next((p for p in FONT_CANDIDATES[script] if Path(p).exists() and _has_glyphs(p, FONT_NEEDS[script])), None)
    path = _font_paths[script] or _font_paths.get("latin")
    key = (path, size)
    if key not in _fonts:
        engine = ImageFont.Layout.RAQM if raqm() else ImageFont.Layout.BASIC
        _fonts[key] = ImageFont.truetype(path, size, layout_engine=engine) if path else ImageFont.load_default(size)
    return _fonts[key]


_RAQM: list = []


def raqm() -> bool:
    """Pillow's raqm layout joins and orders Persian letters itself (and shapes Hindi). Not every install has it."""
    if not _RAQM:
        try:
            from PIL import features

            ok = bool(features.check("raqm"))
            try:
                ok = ok and bool(features.check_feature("fribidi"))
            except Exception:
                pass
        except Exception:
            ok = False
        _RAQM.append(ok and not FORCE_BASIC)
    return _RAQM[0]


FORCE_BASIC = False  # tests: pretend raqm isn't there


def shape(word: str) -> str:
    """Persian/Arabic letters join up and read right to left. With raqm Pillow does that; otherwise we do."""
    if not ARABIC.search(word) or raqm():
        return word
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display

        return get_display(arabic_reshaper.reshape(word))
    except Exception:
        return word


def tokens(text: str) -> list[str]:
    """Words, or characters for Chinese and Japanese (no spaces between words)."""
    if CJK.search(text):
        out, buf = [], ""
        for ch in text:
            if CJK.match(ch):
                if buf.strip():
                    out.append(buf.strip())
                buf = ""
                out.append(ch)
            else:
                buf += ch
        if buf.strip():
            out.append(buf.strip())
        return out
    return text.split()


# ---------------------------------------------------------------- colours and the still background
def palette(title: str) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """Same colours as the episode's cover in the app."""
    h = 0
    for c in title:
        h = (h * 31 + ord(c)) % 360
    a = hls_to_rgb(h / 360, 0.40, 0.70)
    b = hls_to_rgb(((h + 50) % 360) / 360, 0.24, 0.75)
    return tuple(int(x * 255) for x in a), tuple(int(x * 255) for x in b)


def background(w: int, h: int, title: str) -> np.ndarray:
    a, b = (np.array(c, dtype=np.float32) for c in palette(title))
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    t = np.clip((xx / w * 0.35 + yy / h * 0.65), 0, 1)[..., None]
    img = a * (1 - t) + b * t
    # soft vignette so white text always reads
    d = np.sqrt(((xx - w / 2) / (w / 1.2)) ** 2 + ((yy - h / 2) / (h / 1.2)) ** 2)[..., None]
    img *= np.clip(1.05 - d * 0.55, 0.45, 1.0)
    return img.clip(0, 255).astype(np.uint8)


def draw_text_block(img, text: str, box: tuple[int, int, int, int], size: int, max_lines: int, fill=(255, 255, 255, 255),
                    align="center"):
    """Wrap and draw a short block of text (title, labels) into box = (x0, y0, x1, y1). Returns the bottom y."""
    from PIL import ImageDraw

    draw = ImageDraw.Draw(img)
    x0, y0, x1, _ = box
    words = tokens(text)
    rtl = bool(ARABIC.search(text))
    f = font(text, size)
    sp = f.getlength(" ")
    lines, cur = [], []
    for w in words:
        trial = cur + [w]
        width = sum(f.getlength(shape(x)) for x in trial) + sp * (len(trial) - 1)
        if cur and width > x1 - x0:
            lines.append(cur)
            cur = [w]
        else:
            cur = trial
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1] + ["…"]
    y = y0
    line_h = int(size * 1.22)
    for ln in lines:
        parts = [shape(w) for w in (reversed(ln) if rtl else ln)]
        width = sum(f.getlength(p) for p in parts) + sp * (len(parts) - 1)
        x = x0 + ((x1 - x0) - width) / 2 if align == "center" else (x1 - width if rtl else x0)
        for p in parts:
            draw.text((x, y), p, font=f, fill=fill)
            x += f.getlength(p) + sp
        y += line_h
    return y


# ---------------------------------------------------------------- captions, word by word
class Page:
    """A few rows of one speaker's line, shown while those words are spoken; words light up one by one."""

    def __init__(self, speaker: str, words: list[str], t0: float, t1: float):
        self.speaker, self.words, self.t0, self.t1 = speaker, words, t0, t1
        self.boxes: list[tuple[int, int, int, int]] = []  # per word, in spoken order: x0, y0, x1, y1
        self.ends: list[float] = []                       # when each word has been said
        self.dim = self.bright = None


def paginate(lines: list[dict], times: list[float], names: dict, clip_start: float, clip_end: float, total: float,
             fnt_size: int, width: int, max_rows: int) -> list[Page]:
    pages = []
    for i, line in enumerate(lines):
        t0 = times[i]
        t1 = times[i + 1] if i + 1 < len(times) else total
        if t1 <= clip_start or t0 >= clip_end:
            continue
        words = tokens(line["text"])
        if not words:
            continue
        f = font(line["text"], fnt_size)
        sp = f.getlength(" ")
        rows, cur, cur_w = [], [], 0.0
        for w in words:
            ww = f.getlength(shape(w))
            if cur and cur_w + sp + ww > width:
                rows.append(cur)
                cur, cur_w = [w], ww
            else:
                cur_w = cur_w + (sp if cur else 0) + ww
                cur.append(w)
        if cur:
            rows.append(cur)
        groups = [sum(rows[k:k + max_rows], []) for k in range(0, len(rows), max_rows)]
        speak_t0, speak_t1 = t0, max(t0 + 0.5, t1 - 0.35)  # the pause before the next line isn't speech
        chars = sum(len(w) + 1 for w in words)
        done = 0
        for g in groups:
            g_chars = sum(len(w) + 1 for w in g)
            a = speak_t0 + (speak_t1 - speak_t0) * done / chars
            b = speak_t0 + (speak_t1 - speak_t0) * (done + g_chars) / chars
            p = Page(names.get(line["speaker"], ""), g, a, b)
            acc = 0
            for w in g:
                acc += len(w) + 1
                p.ends.append(a + (b - a) * acc / g_chars)
            pages.append(p)
            done += g_chars
    return pages


def render_page(page: Page, w: int, h: int, area: tuple[int, int, int, int], size: int, max_rows: int, accent) -> None:
    """Draw a page twice (dim and lit) as RGBA layers, remembering where each word sits."""
    from PIL import Image, ImageDraw

    x0, y0, x1, y1 = area
    text = " ".join(page.words)
    f = font(text, size)
    sp = f.getlength(" ")
    rtl = bool(ARABIC.search(text))
    rows, cur, cur_w = [], [], 0.0
    for i, word in enumerate(page.words):
        ww = f.getlength(shape(word))
        if cur and cur_w + sp + ww > x1 - x0:
            rows.append(cur)
            cur, cur_w = [(i, word, ww)], ww
        else:
            cur_w = cur_w + (sp if cur else 0) + ww
            cur.append((i, word, ww))
    if cur:
        rows.append(cur)
    line_h = int(size * 1.3)
    pill = int(size * 0.62)
    block_h = pill + int(size * 0.5) + line_h * len(rows)
    top = y0 + max(0, ((y1 - y0) - block_h) // 2)
    dim = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    lit = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dd, dl = ImageDraw.Draw(dim), ImageDraw.Draw(lit)
    # speaker name in a pill (shown on both layers)
    if page.speaker:
        pf = font(page.speaker, int(pill * 0.62))
        label = shape(page.speaker)
        pw = pf.getlength(label) + pill
        px = (w - pw) / 2
        for d in (dd, dl):
            d.rounded_rectangle((px, top, px + pw, top + pill), radius=pill // 2, fill=accent[0] + (235,))
            d.text((px + pill / 2, top + pill * 0.14), label, font=pf, fill=accent[1] + (255,))
    y = top + pill + int(size * 0.5)
    page.boxes = [None] * len(page.words)
    for row in rows:
        width = sum(ww for _, _, ww in row) + sp * (len(row) - 1)
        x = (w + width) / 2 if rtl else (w - width) / 2
        for i, word, ww in row:
            wx = x - ww if rtl else x
            glyphs = shape(word)
            # a soft shadow keeps captions readable on any colour
            dd.text((wx + 3, y + 4), glyphs, font=f, fill=(0, 0, 0, 90))
            dd.text((wx, y), glyphs, font=f, fill=(255, 255, 255, 120))
            dl.text((wx + 3, y + 4), glyphs, font=f, fill=(0, 0, 0, 120))
            dl.text((wx, y), glyphs, font=f, fill=(255, 255, 255, 255))
            page.boxes[i] = (int(wx - 4), int(y - size * 0.1), int(wx + ww + 8), int(y + size * 1.25))
            x = x - ww - sp if rtl else x + ww + sp
        y += line_h
    page.dim, page.bright = np.asarray(dim), np.asarray(lit)


def blend(base: np.ndarray, layer: np.ndarray, region=None) -> None:
    """Alpha-blend an RGBA layer onto an RGB frame, in place (only inside region, if given)."""
    if region:
        x0, y0, x1, y1 = (max(0, region[0]), max(0, region[1]), min(base.shape[1], region[2]), min(base.shape[0], region[3]))
        if x1 <= x0 or y1 <= y0:
            return
        b, l = base[y0:y1, x0:x1], layer[y0:y1, x0:x1]
    else:
        b, l = base, layer
    a = l[..., 3:4].astype(np.float32) / 255.0
    if not a.any():
        return
    b[...] = (b * (1 - a) + l[..., :3] * a).astype(np.uint8)


# ---------------------------------------------------------------- audio
def decode(path: Path, start: float, seconds: float, sr: int = 24_000) -> np.ndarray:
    cmd = [ffmpeg(), "-v", "error", "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}", "-i", str(path),
           "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def spectrum_frames(samples: np.ndarray, sr: int, n_frames: int, bands: int) -> np.ndarray:
    """Per video frame, the loudness of `bands` frequency bands (0..1), smoothed so bars move nicely."""
    win = 2048
    edges = np.geomspace(90, 7500, bands + 1)
    freqs = np.fft.rfftfreq(win, 1 / sr)
    idx = [np.where((freqs >= edges[i]) & (freqs < edges[i + 1]))[0] for i in range(bands)]
    idx = [ix if ix.size else np.array([np.argmin(np.abs(freqs - edges[i]))]) for i, ix in enumerate(idx)]
    hann = np.hanning(win).astype(np.float32)
    need = int(n_frames / FPS * sr) + win  # the saved length can be a little longer than the audio itself
    tail = max(win, need - len(samples) + win)
    padded = np.concatenate([np.zeros(win, np.float32), samples, np.zeros(tail, np.float32)])
    out = np.zeros((n_frames, bands), np.float32)
    for f in range(n_frames):
        c = int(f / FPS * sr) + win
        seg = padded[c - win // 2: c + win // 2] * hann
        mag = np.abs(np.fft.rfft(seg))
        out[f] = [mag[ix].mean() for ix in idx]
    out = np.log1p(out * 4)
    peak = np.percentile(out, 98) or 1.0
    out = np.clip(out / peak, 0, 1)
    smooth = np.zeros_like(out)
    prev = np.zeros(bands, np.float32)
    for f in range(n_frames):  # fast rise, slower fall
        cur = out[f]
        prev = np.where(cur > prev, prev + (cur - prev) * 0.7, prev + (cur - prev) * 0.25)
        smooth[f] = prev
    return smooth


# ---------------------------------------------------------------- choosing the clip
def pick_best(meta: dict, seconds: float) -> tuple[float, str]:
    """Ask the AI writer for the most gripping stretch. Falls back to the start if that fails."""
    from .llm import LLM

    lines, times = meta["lines"], meta.get("times") or []
    names = {h_i: h["name"] for h_i, h in zip("AB", meta["hosts"] + meta["hosts"][-1:])}
    numbered = "\n".join(f"{i} [{times[i]:.0f}s] {names.get(l['speaker'], '')}: {l['text'][:220]}" for i, l in enumerate(lines) if i < len(times))
    system = ("You pick the single most gripping moment of a podcast for a short social video. It must make sense "
              "on its own: a surprising fact, a strong question and answer, a funny or emotional exchange. Avoid the "
              "greeting and the goodbye. Reply with JSON only: {\"start_line\": <number>, \"why\": \"<few words>\"}.")
    user = f"The clip lasts about {int(seconds)} seconds (each line shows its start time). Transcript:\n\n{numbered[:60000]}"
    try:
        answer = LLM(load_settings()).chat_json(system, user, max_tokens=200)
        i = max(0, min(int(answer.get("start_line", 0)), len(times) - 1))
        return float(times[i]), str(answer.get("why", ""))[:120]
    except Exception as exc:
        print(f"(Couldn't pick the best moment, using the start: {exc})")
        return float(times[1] if len(times) > 2 else 0.0), ""


def clip_window(meta: dict, clip: str, total: float) -> tuple[float, float, str]:
    mode, seconds = CLIPS.get(clip, CLIPS["best60"])
    if mode == "full" or total <= seconds + 2:
        return 0.0, total, ""
    times = meta.get("times") or [0.0]
    why = ""
    start = float(times[0]) if mode == "start" else 0.0
    if mode == "best":
        start, why = pick_best(meta, seconds)
    start = max(0.0, min(start - 0.2, total - seconds))
    end = start + seconds
    # end on a line break when one is close, so nobody is cut off mid-sentence
    later = [t for t in times if start + seconds * 0.7 < t <= end + 4]
    if later:
        end = min(later[-1], total)
    return round(start, 2), round(end, 2), why


# ---------------------------------------------------------------- the render
def render(folder: Path, meta: dict, fmt: str, clip: str, captions: bool, progress, cancelled) -> dict:
    from PIL import Image

    w, h = FORMATS[fmt]["size"]
    audio = folder / meta["audio"]
    total = float(meta.get("duration_sec") or 0)
    progress(0.02, "Choosing the clip…" if clip.startswith("best") else "Getting ready…")
    start, end, why = clip_window(meta, clip, total)
    seconds = max(1.0, end - start)
    n_frames = int(seconds * FPS)
    title = meta["title"]
    rtl_title = bool(ARABIC.search(title))
    hosts = meta["hosts"]
    names = {"A": hosts[0]["name"], "B": hosts[-1]["name"]}
    a_col, b_col = palette(title)
    dark = tuple(int(c * 0.45) for c in b_col)
    accents = {names["A"]: ((255, 255, 255), dark), names["B"]: (dark, (255, 255, 255))}  # (pill, text)

    # layout
    m = int(min(w, h) * 0.07)
    tall, wide = h > w * 1.3, w > h * 1.3
    title_size = int(w * (0.058 if tall else 0.034 if wide else 0.05))
    cap_size = int(w * (0.064 if tall else 0.036 if wide else 0.055))
    cap_rows = 3 if tall else 2
    bars_n = 36 if tall else 64 if wide else 44
    if tall:
        title_box = (m, int(h * 0.09), w - m, int(h * 0.30))
        bars_box = (m, int(h * 0.34), w - m, int(h * 0.50))
        cap_box = (m, int(h * 0.55), w - m, int(h * 0.86))
    elif wide:
        title_box = (m, int(h * 0.08), w - m, int(h * 0.30))
        bars_box = (int(w * 0.12), int(h * 0.34), int(w * 0.88), int(h * 0.56))
        cap_box = (int(w * 0.08), int(h * 0.60), int(w * 0.92), int(h * 0.92))
    else:
        title_box = (m, int(h * 0.07), w - m, int(h * 0.27))
        bars_box = (m, int(h * 0.30), w - m, int(h * 0.48))
        cap_box = (m, int(h * 0.52), w - m, int(h * 0.90))

    progress(0.06, "Drawing the background…")
    base = Image.fromarray(background(w, h, title)).convert("RGBA")
    small = int(title_size * 0.42)
    y = draw_text_block(base, "EARFUL  ·  PODCAST", (title_box[0], title_box[1], title_box[2], title_box[3]), small, 1,
                        fill=(255, 255, 255, 170))
    draw_text_block(base, title, (title_box[0], y + small // 2, title_box[2], title_box[3]), title_size, 3)
    draw_text_block(base, "Made with Earful", (m, h - int(m * 0.9), w - m, h), int(small * 0.85), 1, fill=(255, 255, 255, 110))
    base_rgb = np.asarray(base.convert("RGB")).copy()

    progress(0.10, "Listening to the audio…")
    sr = 24_000
    samples = decode(audio, start, seconds, sr)
    bands = spectrum_frames(samples, sr, n_frames, bars_n // 2)
    levels = np.concatenate([bands[:, ::-1], bands], axis=1)  # mirrored: low tones in the middle

    pages = paginate(meta["lines"], meta.get("times") or [0.0], names, start, end, total, cap_size,
                     cap_box[2] - cap_box[0], cap_rows) if captions else []

    out = folder / "videos"
    out.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    name = f"{fmt}-{clip}-{stamp}.mp4"
    path = out / name
    fade_out = max(0.0, seconds - 0.6)
    cmd = [ffmpeg(), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(FPS), "-i", "-",
           "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}", "-i", str(audio), "-map", "0:v", "-map", "1:a",
           "-af", f"afade=t=in:d=0.25,afade=t=out:st={fade_out:.2f}:d=0.6",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

    bx0, by0, bx1, by1 = bars_box
    slot = (bx1 - bx0) / len(levels[0])
    bar_w = max(4, int(slot * 0.55))
    mid = (by0 + by1) // 2
    half = (by1 - by0) // 2
    prog_y, prog_h = h - int(m * 1.15), max(4, h // 300)
    page_i, cache, current = 0, {}, None
    thumb = None
    started = time.time()
    try:
        for f in range(n_frames):
            if f % 12 == 0:
                if cancelled():
                    raise Cancelled()
                left = (time.time() - started) / max(1, f) * (n_frames - f)
                progress(0.12 + 0.86 * f / n_frames, f"Rendering the video… {int(f / n_frames * 100)}%"
                         + (f" (about {int(left // 60)} min {int(left % 60)} s left)" if f > 48 else ""))
            t = start + f / FPS
            # caption page for this moment
            while page_i + 1 < len(pages) and pages[page_i + 1].t0 <= t:
                page_i += 1
            page = pages[page_i] if pages and pages[page_i].t0 - 0.4 <= t <= pages[page_i].t1 + 0.6 else None
            if page is not current:
                cache, current = {}, page
                if page is not None and page.dim is None:
                    render_page(page, w, h, cap_box, cap_size, cap_rows, accents.get(page.speaker, ((0, 0, 0), (255, 255, 255))))
            lit = sum(1 for e in page.ends if e - 0.18 <= t) if page else 0
            key = lit
            if key not in cache:
                frame0 = base_rgb.copy()
                if page is not None:
                    blend(frame0, page.dim)
                    for k in range(lit):
                        blend(frame0, page.bright, page.boxes[k])
                cache[key] = frame0
            frame = cache[key].copy()
            # bars
            for k, lv in enumerate(levels[f]):
                bh = int(4 + lv * half)
                x = int(bx0 + k * slot + (slot - bar_w) / 2)
                region = frame[mid - bh: mid + bh, x: x + bar_w]
                region[...] = (region * 0.12 + 255 * 0.88).astype(np.uint8)
            # progress line
            pw = int((w - 2 * m) * f / max(1, n_frames - 1))
            frame[prog_y: prog_y + prog_h, m: w - m] = (frame[prog_y: prog_y + prog_h, m: w - m] * 0.6 + 255 * 0.4).astype(np.uint8)
            frame[prog_y: prog_y + prog_h, m: m + pw] = 255
            if f == min(n_frames - 1, int(FPS * 1.5)):
                thumb = frame.copy()
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
        err = proc.stderr.read().decode(errors="replace")
        if proc.wait() != 0:
            raise RuntimeError(f"ffmpeg couldn't make the video: {err[-400:]}")
    except BaseException:
        proc.kill()
        path.unlink(missing_ok=True)
        raise
    if thumb is not None:
        Image.fromarray(thumb).resize((w // 4, h // 4)).save(path.with_suffix(".jpg"), quality=82)
    return {"file": name, "format": fmt, "clip": clip, "captions": captions, "start": start, "seconds": round(seconds, 1),
            "why": why, "width": w, "height": h, "created": datetime.now().isoformat(timespec="seconds")}


# ---------------------------------------------------------------- jobs (shown in the sidebar with the episodes)
def start(episode_id: str, fmt: str, clip: str, captions: bool) -> str:
    from . import episodes

    if fmt not in FORMATS:
        raise ValueError("Unknown video format")
    meta = episodes.get_episode(load_settings(), episode_id)
    if not meta or not meta.get("audio"):
        raise ValueError("This episode has no audio yet.")
    job_id = uuid.uuid4().hex[:10]
    label = f"{FORMATS[fmt]['label']} video"
    episodes.JOBS[job_id] = {"id": job_id, "kind": "video", "title": f"{label}: {meta['title']}"[:90], "progress": 0.0,
                             "message": "Waiting for the video before it…" if _LOCK.locked() else "Starting…", "done": False,
                             "error": None, "episode": None, "video": None, "episode_id": episode_id, "cancel": False,
                             "started": time.time(), "recorded_sec": 0.0, "_audio": []}
    threading.Thread(target=_run, args=(job_id, episode_id, fmt, clip, captions), daemon=True).start()
    return job_id


def _run(job_id: str, episode_id: str, fmt: str, clip: str, captions: bool) -> None:
    from . import episodes

    job = episodes.JOBS[job_id]

    def progress(fraction: float, message: str) -> None:
        job["progress"], job["message"] = round(fraction, 3), message

    with _LOCK:
        costs.begin()
        try:
            if job["cancel"]:
                raise Cancelled()
            settings = load_settings()
            folder = episodes_dir(settings) / episode_id
            meta = json.loads((folder / "episode.json").read_text())
            info = render(folder, meta, fmt, clip, captions, progress, lambda: job["cancel"])
            items = costs.end()
            if items:  # the AI pick of the best moment
                run = costs.summarize(items, f"{FORMATS[fmt]['label']} video: picking the best moment")
                episodes.add_cost(folder, run)
            meta = json.loads((folder / "episode.json").read_text())
            meta.setdefault("videos", []).append(info)
            (folder / "episode.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
            job["video"], job["episode"] = info, {"id": episode_id, "title": meta["title"]}
            job["progress"], job["message"] = 1.0, "Done! Your video is ready."
        except Cancelled:
            job["error"] = "Cancelled."
        except Exception as exc:
            traceback.print_exc()
            job["error"] = str(exc) or exc.__class__.__name__
        finally:
            costs.end()
            job["done"] = True


def delete(episode_id: str, file: str) -> None:
    folder = episodes_dir(load_settings()) / episode_id
    path = folder / "episode.json"
    meta = json.loads(path.read_text())
    meta["videos"] = [v for v in meta.get("videos", []) if v["file"] != file]
    path.write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    for suffix in (".mp4", ".jpg"):
        (folder / "videos" / Path(file).with_suffix(suffix).name).unlink(missing_ok=True)


def all_videos() -> list[dict]:
    from . import episodes

    out = []
    for ep in episodes.list_episodes(load_settings()):
        for v in ep.get("videos") or []:
            out.append(dict(v, episode_id=ep["id"], episode_title=ep["title"]))
    return sorted(out, key=lambda v: v.get("created", ""), reverse=True)
