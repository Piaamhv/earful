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

from . import costs, episodes, images, jobctl, music, production, songmap, video, voices
from .config import episodes_dir, load_settings

SR = 24_000      # narration files
OUT_SR = 48_000  # the video's soundtrack: 48 kHz stereo
FPS = 24
# Export preset (from a tested 1080p music-video workflow): H.264 CRF 18, capped bitrate, AAC 48 kHz stereo.
X264 = ["-c:v", "libx264", "-preset", "faster", "-crf", "18", "-maxrate", "12M", "-bufsize", "24M", "-profile:v", "high",
        "-pix_fmt", "yuv420p"]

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
    "howitworks": {"label": "How it works (3D)",
                   "desc": "Clean 3D renders of the thing you're explaining, chapter by chapter, with labels and bold captions, like engineering explainer channels.",
                   "per_scene": 11, "layout": "chapters",
                   "recommend": {"format": "youtube", "seconds": 150, "music": "ambient", "cuts": "smooth", "look": "studio3d", "captions": False,
                                 "narration": True}},
    "musicvideo": {"label": "Music video", "desc": "Your song from start to end, with a picture story that follows its parts and beats. No voice.",
                   "per_scene": 9, "layout": "cinema",
                   "recommend": {"format": "youtube", "seconds": 0, "music": "own", "cuts": "beat", "look": "cinematic", "captions": False,
                                 "narration": False}},
    "quotes": {"label": "Quotes & ideas", "desc": "Big words over calm pictures, no voice. Great for reels.", "per_scene": 5, "layout": "quote",
               "recommend": {"format": "reel", "seconds": 30, "music": "ambient", "cuts": "fade", "look": "watercolor", "captions": False, "narration": False}},
}
CUTS = {
    "smooth": {"label": "Smooth (crossfade, slow zoom)", "t": 0.7, "zoom": 0.10},
    "fast": {"label": "Fast cuts (punchy)", "t": 0.0, "zoom": 0.16},
    "slide": {"label": "Slide (push to the next)", "t": 0.5, "zoom": 0.07},
    "fade": {"label": "Fade through black", "t": 0.9, "zoom": 0.08},
    "beat": {"label": "On the beat (follows the music)", "t": 0.0, "zoom": 0.10},
}
def emoji_spot(layout: str, fmt: str) -> tuple[float, float]:
    """Where Earful's designer puts the scene's emoji, so it doesn't sit under the text."""
    wide = fmt == "youtube"
    return {"slides": (0.76, 0.48) if wide else (0.5, 0.24), "list": (0.5, 0.56), "quote": (0.5, 0.17),
            "news": (0.5, 0.36), "explainer": (0.5, 0.45), "story": (0.5, 0.42), "cinema": (0.5, 0.45), "chapters": (0.5, 0.45)}.get(layout, (0.5, 0.42))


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
        out.append({k: m.get(k) for k in ("id", "title", "style", "options", "file", "thumb", "duration", "created", "needs_render", "verify")}
                   | {"scenes": len(m.get("scenes", []))})
    return sorted(out, key=lambda m: m.get("created") or "", reverse=True)


def public(meta: dict) -> dict:
    """What the video page gets: the saved video, plus where each scene sits in time (music videos)."""
    out = dict(meta)
    if meta.get("style") == "musicvideo" and meta.get("song_map") and meta.get("scenes"):
        out["spans"] = [[round(a, 2), round(b, 2)] for a, b in timeline(meta)]
        out["song_map"] = {k: v for k, v in meta["song_map"].items() if k not in ("beats", "accents", "downbeats", "phrases")}
    return out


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
        "chapters": "",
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
        "emoji: one emoji that fits the scene. heading and bullets in the video's language.\n"
        'Also add "bible": ONE English paragraph (max 60 words) fixing what must stay the same in every picture: '
        "recurring characters (age, hair, clothing), the main place, palette and light. It is added to every picture request."
    )
    if style.get("layout") == "chapters":
        system += (
            "\nTHIS IS A 'HOW IT WORKS' EXPLAINER, like the best engineering channels. Organise it into 3 to 6 chapters that walk "
            "through the subject part by part (e.g. Introduction, then each key component, then how it all works together). "
            "Each chapter has 1 to 4 scenes. For every scene also give:\n"
            '"chapter": the chapter name, 1 to 4 words, identical for all scenes of that chapter;\n'
            '"caption": the on-screen line as "Key term | short fact" (max 9 words, the video\'s language), e.g. '
            '"Battery Pack | The most expensive part";\n'
            '"labels": 0 to 2 names of parts visible in that picture (max 3 words each, the video\'s language).\n'
            "Pictures: ONE main subject for the whole video, fixed in the bible (the same object, design and colours every time). "
            "Every image_prompt shows exactly what that scene's narration explains: the whole object to introduce it, then "
            "cutaway or transparent views revealing the inside, close-ups of the part being discussed, exploded views of how parts fit, "
            "with the part being discussed colour-coded or glowing (e.g. 'the battery modules glowing cyan'). Vary the angle. "
            "Clean, bright, technical, never moody or dark. Leave heading and bullets empty."
        )
    user = (f"Topic: {req['topic']}\nStyle: {style['label']}: {style['desc']}\n"
            + (f"Extra instructions: {req['extra']}\n" if req.get("extra") else "")
            + (f"\nMaterial to base it on:\n{source_text[:40000]}" if source_text else ""))
    progress(0.03, "Writing the storyboard…")
    from .llm import find_list

    llm = LLM(load_settings())
    fields = ("narration", "image_prompt", "heading")
    data = _ask(llm, system, user, 8000)
    raw = find_list(data, "scenes", fields)
    if not raw:  # one more go, with a stricter reminder, before giving up
        print(f"(Storyboard had no scenes. The reply began: {llm.last_reply[:400]!r})")
        progress(0.04, "The storyboard came back empty, asking the AI writer again…")
        data = _ask(llm, system + '\nIMPORTANT: the reply must be ONE JSON object with a "scenes" list. Nothing else.',
                             user, 8000)
        raw = find_list(data, "scenes", fields)
    scenes = []
    for s in raw[:30]:
        if not isinstance(s, dict):
            continue
        labels = s.get("labels") or []
        labels = [str(x).strip() for x in (labels if isinstance(labels, list) else [labels]) if str(x).strip()][:2]
        scenes.append({"id": uuid.uuid4().hex[:6], "narration": str(s.get("narration") or "").strip(),
                       "chapter": str(s.get("chapter") or "").strip()[:40], "caption": str(s.get("caption") or "").strip()[:90],
                       "labels": [x[:28] for x in labels],
                       "heading": str(s.get("heading") or "").strip(), "bullets": [str(b).strip() for b in (s.get("bullets") or [])][:4],
                       "image_prompt": str(s.get("image_prompt") or req["topic"]).strip(), "emoji": str(s.get("emoji") or "")[:4],
                       "image": "", "image_by": "", "audio": "", "audio_text": "", "image_prompt_used": ""})
    if not scenes:
        said = " ".join(llm.last_reply.split())[:160]
        raise RuntimeError("The AI writer's answer had no scenes, even after asking twice. "
                           + (f"It replied: “{said}…”. " if said else "") + "Try again, or add a backup AI writer in Settings.")
    return {"title": str(data.get("title") or req["topic"])[:120], "scenes": scenes, "bible": str(data.get("bible") or "")[:500]}


SHOT_TYPES = ("wide establishing", "medium", "close portrait", "detail of an object", "over-the-shoulder", "overhead", "low angle")


def storyboard_music(req: dict, smap: dict, progress) -> dict:
    """A music video's plan: a short treatment, a continuity bible and one picture per musical unit."""
    from .llm import LLM

    dur = smap["duration"]
    n = max(4, min(40, round(dur / 9)))
    units = songmap.group(smap["phrases"], n)
    n = len(units)

    def section_at(t):
        return next((s for s in smap["sections"] if s["start"] <= t < s["end"]), smap["sections"][-1])

    unit_lines = "\n".join(f"{i + 1}. {a:.1f}–{b:.1f} s · {section_at((a + b) / 2)['label']} · energy {section_at((a + b) / 2)['energy']}/5"
                           for i, (a, b) in enumerate(units))
    system = (
        "You are a music-video director, cinematographer and editor. Plan a coherent, cinematic music video for the song. "
        "Reply with JSON only, in this shape:\n"
        '{"title": "...", "treatment": {"about": "who or what the video is about", "change": "what changes from beginning to end", '
        '"motif": "one recurring image that ties the story to the music", "ending": "why the ending feels earned"}, '
        '"bible": "...", "scenes": [{"action": "...", "shot": "...", "image_prompt": "..."}]}\n'
        f"Write exactly {n} scenes, one per unit listed below, in order.\n"
        "Use the music's structure as the arc: open with a strong image; verses introduce character and place; the first lift "
        "makes the central feeling clear; later sections add new actions or points of view instead of repeating; a lift late "
        "in the song deepens the story with a change of scale; a quiet bridge changes rhythm and leaves room for reflection; "
        "the final lift and outro deliver the strongest image, then hold a calm ending. A repeated chorus may revisit the motif "
        "but must show progression.\n"
        "Keep it small and consistent: one or two recurring characters (or none, for atmosphere), a few places, one central idea. "
        "Don't force a romance. Lyrics guide imagery but are not illustrated word by word; respect cultural details.\n"
        '"bible": ONE English paragraph (max 70 words): the recurring characters (age, face, hair, exact clothing), the places, '
        "palette, light and texture. It is added to every picture request, so it must be specific and never change.\n"
        '"shot": vary it: ' + ", ".join(SHOT_TYPES) + ". Mix establishing views, medium action, portraits and meaningful details; "
        "match energy (calm: wide and still; high energy: closer and more dynamic).\n"
        '"action": one concrete, physically simple moment in the video\'s language (max 14 words). Avoid complex hand '
        "interactions, crowds and fast motion.\n"
        '"image_prompt": ALWAYS English: one still frame for that moment: subject, setting, composition and framing, light, '
        "mood. Never text, letters, logos, watermarks or real people's faces. Don't repeat the bible; it is added for you."
    )
    user = (f"Song / idea: {req['topic']}\n" + (f"Direction: {req['extra']}\n" if req.get("extra") else "")
            + (f"Lyrics (may be incomplete):\n{req['lyrics'][:6000]}\n" if req.get("lyrics") else "Lyrics: not given (treat as instrumental).\n")
            + f"\nSong map (measured; section names are guesses):\n{songmap.describe(smap)}\n\nUnits (one scene each):\n{unit_lines}")
    progress(0.06, "Writing the treatment and shot list…")
    from .llm import find_list

    llm = LLM(load_settings())
    data = _ask(llm, system, user, 9000)
    raw = find_list(data, "scenes", ("image_prompt", "action", "shot"))
    if not raw:
        print(f"(Shot list had no scenes. The reply began: {llm.last_reply[:400]!r})")
        progress(0.07, "The shot list came back empty, asking the AI writer again…")
        data = _ask(llm, system + '\nIMPORTANT: the reply must be ONE JSON object with a "scenes" list. Nothing else.', user, 9000)
        raw = find_list(data, "scenes", ("image_prompt", "action", "shot"))
    raw = [x for x in raw if isinstance(x, dict)][:n]
    if not raw:
        said = " ".join(llm.last_reply.split())[:160]
        raise RuntimeError("The AI writer's answer had no shot list, even after asking twice. "
                           + (f"It replied: “{said}…”. " if said else "") + "Try again, or add a backup AI writer in Settings.")
    while len(raw) < n:  # too few: reuse the last idea rather than leave the song uncovered
        raw.append(dict(raw[-1]))
    scenes = []
    for i, s in enumerate(raw):
        shot = str(s.get("shot") or SHOT_TYPES[i % len(SHOT_TYPES)]).strip()
        scenes.append({"id": uuid.uuid4().hex[:6], "narration": str(s.get("action") or "").strip(), "heading": "", "bullets": [],
                       "shot": shot, "image_prompt": str(s.get("image_prompt") or req["topic"]).strip(), "emoji": "",
                       "image": "", "image_by": "", "audio": "", "audio_text": "", "image_prompt_used": ""})
    t = data.get("treatment") if isinstance(data.get("treatment"), dict) else {}
    return {"title": str(data.get("title") or req["topic"])[:120], "scenes": scenes, "bible": str(data.get("bible") or "")[:600],
            "treatment": {k: str(t.get(k) or "")[:300] for k in ("about", "change", "motif", "ending")}}


def _ask(llm, system: str, user: str, max_tokens: int) -> dict:
    """The writer's JSON answer, or {} when it never sent valid JSON (so we can ask again, then explain)."""
    try:
        return llm.chat_json(system, user, max_tokens=max_tokens)
    except ValueError:
        return {}


def picture_prompt(meta: dict, sc: dict) -> str:
    """What is sent to the picture service: the scene, its framing, and the continuity bible."""
    parts = [sc["image_prompt"]]
    if sc.get("shot"):
        parts.append(f"{sc['shot']} shot")
    if meta.get("bible"):
        parts.append(f"Consistent world: {meta['bible']}")
    return ". ".join(p.strip().rstrip(".") for p in parts if p)[:1100]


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
            audio = voices.speak(sc["narration"], voice, float(opts.get("speed") or 1.0), None, meta.get("language"))
            name = f"scenes/{sc['id']}.wav"
            import soundfile as sf

            sf.write(folder / name, audio.astype(np.float32), SR)
            sc.update(audio=name, audio_text=sc["narration"], audio_voice=voice)
        jobctl.check()
    w, h = REQUEST_SIZE[opts["format"]]
    drawn = images.DESIGNER_LABEL
    pro = bool(meta.get("production")) and opts.get("production") == "pro"
    if pro:
        production.make_assets(meta, progress, set(meta.pop("redo_assets", [])))

    def ref_for(i: int):
        """Scenes after the first use the first AI picture as a reference (Gemini keeps the same subject and style)."""
        if pro:
            return production.refs(meta, sc_now[0]) or None
        if i == 0:
            return None
        first = next((x for x in meta["scenes"] if x.get("image") and x.get("image_by") not in ("", drawn)), None)
        return folder / first["image"] if first and first is not sc_now[0] and (folder / first["image"]).is_file() else None

    def prompt_for(sc: dict) -> str:
        return production.shot_prompt(meta, sc) if pro else picture_prompt(meta, sc)

    sc_now = [None]
    for i, sc in enumerate(meta["scenes"]):
        sc_now[0] = sc
        stale = (new_pictures is True or (new_pictures == "drawn" and sc.get("image_by") == drawn)
                 or not sc.get("image") or not (folder / sc["image"]).is_file()
                 or sc.get("image_prompt_used") != sc["image_prompt"] or sc.get("image_look") != opts["look"]
                 or (pro and sc.get("refs_used") != production.refs_signature(meta, sc))
                 or (pro and sc.get("shot_used") != production.shot_signature(sc))
                 or sc.get("image_format") != opts["format"])
        if stale:
            progress(0.45 + 0.33 * i / n, f"Making the picture for scene {i + 1} of {n}…")
            name = f"scenes/{sc['id']}-{int(time.time() * 1000) % 100000}.jpg"
            seed = zlib.crc32((meta["id"] + sc["id"] + sc["image_prompt"]).encode()) % 1_000_000
            _, by = images.generate(prompt_for(sc), w, h, seed, opts["look"], folder / name, "" if pro else sc.get("emoji", ""),
                                    designer_only=opts.get("pictures") == "designer",
                                    emoji_at=emoji_spot(STYLES.get(meta["style"], STYLES["storytelling"])["layout"], opts["format"]),
                                    palette_key=meta.get("bible") or meta.get("title", ""), ref=ref_for(i))
            old = sc.get("image")
            sc.update(image=name, image_by=by, image_prompt_used=sc["image_prompt"], image_look=opts["look"], image_format=opts["format"])
            if pro:
                sc.update(refs_used=production.refs_signature(meta, sc), shot_used=production.shot_signature(sc))
            if old and old != name:
                (folder / old).unlink(missing_ok=True)
        jobctl.check()
    # Second chance: a busy free service often works again a minute later. Retry the ones Earful had to draw itself.
    if opts.get("pictures") != "designer":
        again = [sc for sc in meta["scenes"] if sc.get("image_by") == drawn]
        for j, sc in enumerate(again):
            sc_now[0] = sc
            progress(0.78, f"Trying again for {len(again) - j} picture{'s' if len(again) - j > 1 else ''} the picture service skipped…")
            name = f"scenes/{sc['id']}-{int(time.time() * 1000) % 100000}.jpg"
            seed = random.randint(0, 999_999)
            _, by = images.generate(prompt_for(sc), w, h, seed, opts["look"], folder / name, "" if pro else sc.get("emoji", ""),
                                    emoji_at=emoji_spot(STYLES.get(meta["style"], STYLES["storytelling"])["layout"], opts["format"]),
                                    palette_key=meta.get("bible") or meta.get("title", ""), ref=ref_for(meta["scenes"].index(sc)),
                                    patient=False)
            if by != drawn:
                (folder / sc["image"]).unlink(missing_ok=True)
                sc.update(image=name, image_by=by)
            else:
                (folder / name).unlink(missing_ok=True)
            jobctl.check()
    meta["drawn"] = sum(1 for sc in meta["scenes"] if sc.get("image_by") == drawn) if opts.get("pictures") != "designer" else 0
    if pro:
        production.write_index(meta)
        if opts.get("animate", "key") != "none" or any(sc.get("clip") for sc in meta["scenes"]):
            production.make_clips(meta, timeline(meta), progress)


def new_picture(vid: str, index: int, prompt: str | None = None) -> dict:
    """Ask for a fresh picture for one scene (a new seed), right away."""
    meta = load(vid)
    sc = meta["scenes"][index]
    if prompt:
        sc["image_prompt"] = prompt.strip()
    folder = root() / vid
    (folder / "scenes").mkdir(parents=True, exist_ok=True)
    w, h = REQUEST_SIZE[meta["options"]["format"]]
    name = f"scenes/{sc['id']}-{int(time.time() * 1000) % 100000}.jpg"
    pro = bool(meta.get("production")) and meta["options"].get("production") == "pro"
    costs.begin()
    try:
        _, by = images.generate(production.shot_prompt(meta, sc) if pro else picture_prompt(meta, sc), w, h, random.randint(0, 999_999),
                                meta["options"]["look"], folder / name,
                                "" if pro else sc.get("emoji", ""), designer_only=meta["options"].get("pictures") == "designer",
                                emoji_at=emoji_spot(STYLES.get(meta["style"], STYLES["storytelling"])["layout"], meta["options"]["format"]),
                                palette_key=meta.get("bible") or meta.get("title", ""),
                                ref=production.refs(meta, sc) or None if pro else None)
    finally:
        items = costs.end()
    if pro:
        sc.update(refs_used=production.refs_signature(meta, sc), shot_used=production.shot_signature(sc))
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
CHAPTER_CARD = 1.7  # seconds a chapter card shows before its narration starts


def chapter_starts(meta: dict) -> list[bool]:
    """Which scenes open a new chapter (only in the 'How it works' layout)."""
    if STYLES.get(meta.get("style"), {}).get("layout") != "chapters":
        return [False] * len(meta.get("scenes", []))
    out, prev = [], None
    for sc in meta["scenes"]:
        ch = (sc.get("chapter") or "").strip().lower()
        out.append(bool(ch) and ch != prev)
        prev = ch or prev
    return out


def lead(meta: dict, i: int) -> float:
    return CHAPTER_CARD if chapter_starts(meta)[i] else 0.0


def timeline(meta: dict) -> list[tuple[float, float]]:
    """(start, end) of each scene: the narration decides; without it, reading time."""
    if meta.get("song_map") and meta.get("style") == "musicvideo":  # the song decides: one musical unit per scene
        return songmap.group(meta["song_map"]["phrases"], len(meta["scenes"]))
    folder = root() / meta["id"]
    opts = meta["options"]
    out, t = [], 0.35
    n = max(1, len(meta["scenes"]))
    starts = chapter_starts(meta)
    target = float(opts.get("seconds") or 60)
    for i, sc in enumerate(meta["scenes"]):
        if opts.get("narration", True) and sc.get("audio") and (folder / sc["audio"]).is_file():
            import soundfile as sf

            d = sf.info(folder / sc["audio"]).duration + 0.55
        else:
            words = len((sc.get("narration") or "").split()) + len(sc.get("heading", "").split()) + sum(len(b.split()) for b in sc.get("bullets", []))
            d = max(target / n, words / 2.6 + 1.2, 2.5)
        d += CHAPTER_CARD if starts[i] else 0.0
        out.append((t, t + d))
        t += d
    return out


def _limit(x: np.ndarray, ceiling: float = 0.89) -> np.ndarray:
    """Soft limiter: leaves normal levels alone and rounds off only the loudest peaks (no global squash)."""
    knee = ceiling * 0.8
    y = x.copy()
    over = np.abs(y) > knee
    y[over] = np.sign(y[over]) * (knee + (ceiling - knee) * np.tanh((np.abs(y[over]) - knee) / (ceiling - knee)))
    return y


def _talk_regions(spans_audio: list[tuple[float, float]], bridge: float = 1.6) -> list[tuple[float, float]]:
    """Narration stretches, with short gaps between scenes bridged, so the music doesn't bob up and down."""
    out = []
    for a, b in sorted(spans_audio):
        if out and a - out[-1][1] < bridge:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def soundtrack(meta: dict, spans: list[tuple[float, float]], total: float, progress) -> Path:
    """48 kHz stereo: narration (levelled, with click-free edges) over music that dips smoothly under it.
    A music video's soundtrack is the supplied song itself, from its first sample to its last, untouched."""
    folder = root() / meta["id"]
    opts = meta["options"]
    sr = OUT_SR
    n_total = int(round(total * sr))
    ff = video.ffmpeg()
    song_file = folder / meta["song"] if meta.get("song") else None
    if meta.get("style") == "musicvideo" and song_file and song_file.is_file():
        progress(0.80, "Preparing your song…")
        x = songmap.decode(song_file, ff, sr, 2)[:n_total]
        out = np.zeros((n_total, 2), np.float32)
        out[: len(x)] = x
        path = folder / "soundtrack.wav"
        import soundfile as sf

        sf.write(path, out, sr, subtype="FLOAT")  # no level changes, no fades: the song as you gave it
        return path

    voice = np.zeros(n_total, np.float32)
    talk = []
    if opts.get("narration", True):
        for i_sc, (sc, (a, _)) in enumerate(zip(meta["scenes"], spans)):
            a = a + lead(meta, i_sc)
            if sc.get("audio") and (folder / sc["audio"]).is_file():
                x = songmap.decode(folder / sc["audio"], ff, sr, 1)
                if not len(x):
                    continue
                rms = float(np.sqrt(np.mean(x ** 2))) or 1.0
                x = x * min(4.0, 0.14 / rms)  # every scene at the same speaking level (about -17 dBFS)
                edge = min(len(x) // 4, int(0.012 * sr))  # 12 ms fades: no clicks where clips start and stop
                if edge:
                    x[:edge] *= np.linspace(0, 1, edge)
                    x[-edge:] *= np.linspace(1, 0, edge)
                s0 = int(a * sr)
                x = x[: max(0, n_total - s0)]
                voice[s0: s0 + len(x)] += x
                talk.append((a, a + len(x) / sr))
    progress(0.80, "Adding the music…")
    mood = opts.get("music", "off")
    bed = None
    if mood == "own" and song_file and song_file.is_file():
        song = songmap.decode(song_file, ff, sr, 1)
        if len(song):
            if len(song) >= n_total:
                bed = song[:n_total].copy()
            else:  # shorter than the video: repeat with a 2 s crossfade instead of a hard jump
                xf = min(int(2 * sr), len(song) // 3)
                bed = song.copy()
                while len(bed) < n_total:
                    ramp = np.linspace(0, 1, xf, dtype=np.float32)
                    bed[-xf:] = bed[-xf:] * (1 - ramp) + song[:xf] * ramp
                    bed = np.concatenate([bed, song[xf:]])
                bed = bed[:n_total]
            bed *= 0.2 / (float(np.sqrt(np.mean(bed ** 2))) or 1.0)
    elif mood not in ("off", "own", ""):
        bed = music.render(total, mood, sr, zlib.crc32(meta["id"].encode()) % 10_000)[:n_total]
        if len(bed) < n_total:
            bed = np.pad(bed, (0, n_total - len(bed)))
    out = voice
    if bed is not None:
        under = 10 ** (-22 / 20)  # music well under the voice (about 20 dB)…
        alone = 10 ** ((-9 if talk else -5) / 20)  # …fuller between lines, and full on its own in videos without a voice
        gain = np.full(n_total, alone, np.float32)
        ramp_down, ramp_up = int(0.35 * sr), int(0.9 * sr)
        for a, b in _talk_regions(talk):
            i_a, i_b = min(n_total, int(a * sr)), min(n_total, int(b * sr))
            d0 = max(0, i_a - ramp_down)  # dip just before the voice starts…
            gain[d0:i_a] = np.minimum(gain[d0:i_a], np.linspace(alone, under, i_a - d0, dtype=np.float32))
            gain[i_a:i_b] = under  # …stay down while it talks (short pauses included)…
            u1 = min(n_total, i_b + ramp_up)  # …and come back up gently after
            gain[i_b:u1] = np.minimum(gain[i_b:u1], np.linspace(under, alone, ramp_up, dtype=np.float32)[: u1 - i_b])
        fade = min(n_total, int(1.0 * sr))
        gain[:fade] *= np.linspace(0, 1, fade)
        tail = min(n_total, int(2.5 * sr))
        gain[-tail:] *= np.linspace(1, 0, tail)
        out = voice + bed * gain
    out = _limit(out)
    stereo = np.stack([out, out], axis=1)
    path = folder / "soundtrack.wav"
    import soundfile as sf

    sf.write(path, stereo.astype(np.float32), sr, subtype="FLOAT")
    return path


# ---------------------------------------------------------------- 5. the render
def _ease(p: float) -> float:
    return p * p * (3 - 2 * p)


class ClipReader:
    """Frames of an animated clip, read in order through ffmpeg, scaled and cropped to fill the video's frame."""

    OPEN: list = []

    def __init__(self, path: Path, size: tuple[int, int]):
        self.path, self.size = path, size
        self.proc = None
        self.index, self.last = -1, None

    def _start(self):
        w, h = self.size
        self.proc = subprocess.Popen([video.ffmpeg(), "-v", "error", "-i", str(self.path), "-an",
                                      "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={FPS}",
                                      "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        ClipReader.OPEN.append(self)

    def frame(self, n: int) -> np.ndarray | None:
        """Frame n (0-based); after the clip's end, its last frame. None if the clip can't be read at all."""
        if self.proc is None and self.last is None:
            self._start()
        w, h = self.size
        while self.index < n and self.proc is not None:
            raw = self.proc.stdout.read(w * h * 3)
            if len(raw) < w * h * 3:
                self.close()
                break
            self.last = np.frombuffer(raw, np.uint8).reshape(h, w, 3)
            self.index += 1
        return self.last

    def close(self):
        if self.proc is not None:
            try:
                self.proc.stdout.close()
                self.proc.kill()
                self.proc.wait(timeout=5)
            except Exception:
                pass
            self.proc = None
        if self in ClipReader.OPEN:
            ClipReader.OPEN.remove(self)

    @classmethod
    def close_all(cls):
        for r in list(cls.OPEN):
            r.close()


class Shot:
    """One scene on screen: its animated clip, or its picture with a slow camera move; and its text layers."""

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
        self.clip = None
        if sc.get("clip") and sc.get("clip_for") == sc.get("image") and (folder / sc["clip"]).is_file():
            self.clip = ClipReader(folder / sc["clip"], size)
            self.clip_len = float(sc.get("clip_len") or 5)

    def picture(self, t: float) -> np.ndarray:
        from PIL import Image

        a, b = self.span
        if self.clip is not None:
            # Play the clip from the start of the scene. A clip shorter than its scene is slowed (up to 1.5×), then
            # its last frame is held with a gentle push-in, so the shot never jumps back to the still.
            local = max(0.0, t - a)
            speed = max(1 / 1.5, min(1.0, self.clip_len / max(0.1, b - a)))
            frame = self.clip.frame(int(local * speed * FPS))
            if frame is not None:
                over = local * speed - self.clip_len
                if over > 0:
                    z = 1.0 + min(0.06, 0.012 * over)
                    w, h = self.size
                    cw, ch = w / z, h / z
                    img = Image.fromarray(frame)
                    return np.asarray(img.resize((w, h), Image.BILINEAR, box=((w - cw) / 2, (h - ch) / 2, (w + cw) / 2, (h + ch) / 2)))
                return frame.copy()  # writable: text layers are drawn onto it
            self.clip = None  # unreadable clip: fall back to the still picture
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
    if layout == "chapters":  # drawn by chapter_graphics() instead
        return []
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



# ---------------------------------------------------------------- "How it works" graphics (chapter pill, cards, captions, labels)
ACCENT = (242, 104, 34)        # orange, as in engineering explainer channels
ACCENT_TEXT = (255, 146, 48)
DISPLAY_FONTS = ["/System/Library/Fonts/Supplemental/DIN Condensed Bold.ttf", "/System/Library/Fonts/Supplemental/Impact.ttf",
                 "/Library/Fonts/Impact.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf"]
_DISPLAY: dict = {}


def display_font(text: str, size: int):
    """A bold condensed headline font for Latin text; the normal font (with Persian etc.) otherwise."""
    from PIL import ImageFont

    if video._script(text) != "latin":
        return video.font(text, size)
    path = next((p for p in DISPLAY_FONTS if Path(p).exists()), None)
    if not path:
        return video.font(text, size)
    if (path, size) not in _DISPLAY:
        _DISPLAY[(path, size)] = ImageFont.truetype(path, size)
    return _DISPLAY[(path, size)]


def chapter_graphics(meta: dict, shots: list, rtl: bool) -> list[dict | None]:
    """Per scene: the chapter card (if it opens a chapter), the chapter pill, the two-colour caption and part labels."""
    from PIL import ImageDraw

    starts = chapter_starts(meta)
    names = [sc.get("chapter", "") for sc, st in zip(meta["scenes"], starts) if st]
    total = len(names)
    out, current, k = [], "", 0
    for i, shot in enumerate(shots):
        sc = shot.sc
        w, h = shot.size
        tall = h > w * 1.3
        m = int(min(w, h) * 0.055)
        unit = w * 0.62 if tall else h  # text sizes follow the short side
        if starts[i]:
            k += 1
            current = sc.get("chapter", "")
        g = {"lead": CHAPTER_CARD if starts[i] else 0.0, "card": None, "pill": None, "caption": None, "labels": []}
        mirror = (lambda x0, x1: (w - x1, w - x0)) if rtl else (lambda x0, x1: (x0, x1))

        if starts[i]:
            def card(img, k=k, name=current, first=(k == 1)):
                from PIL import Image

                tint = Image.new("RGBA", (w, h), ACCENT + (226,))
                img.alpha_composite(tint)
                big = int(unit * (0.17 if tall else 0.19))
                f_big = display_font(name, big)
                tw = f_big.getlength(name)
                while tw > w - 2 * m and big > 30:
                    big = int(big * 0.9)
                    f_big = display_font(name, big)
                    tw = f_big.getlength(name)
                d = ImageDraw.Draw(img)
                y = int(h * 0.5 - big * 0.55)
                d.text(((w - tw) / 2, y), name, font=f_big, fill=(255, 255, 255, 255))
                small = f"{k} of {total}" if total > 1 else ""
                if first and meta.get("title"):
                    small = meta["title"] + (f"  ·  {small}" if small else "")
                if small:
                    f_s = display_font(small, int(big * 0.36))
                    d.text(((w - f_s.getlength(small)) / 2, y - big * 0.55), small, font=f_s, fill=(255, 222, 120, 255))
            g["card"] = _text_layer(shot.size, card)

        if current:
            def pill(img, name=current):
                size = int(unit * 0.042)
                f = display_font(name, size)
                tw = f.getlength(name)
                px, py = int(size * 0.75), int(size * 0.38)
                x0, x1 = mirror(m, m + tw + 2 * px)
                d = ImageDraw.Draw(img)
                d.rounded_rectangle((x0, m, x1, m + size + 2 * py), radius=(size + 2 * py) // 2, fill=ACCENT + (240,))
                d.text((x0 + px, m + py - size * 0.06), name, font=f, fill=(255, 255, 255, 255))
            g["pill"] = _text_layer(shot.size, pill)

        cap = (sc.get("caption") or "").strip()
        if cap:
            key, _, rest = (x.strip() for x in cap.partition("|"))
            box = {}

            def caption(img, key=key, rest=rest):
                size = int(unit * (0.058 if tall else 0.064))
                sep = "  |  " if rest else ""
                while True:
                    fk, fr = display_font(key, size), display_font(rest or key, size)
                    width = fk.getlength(key) + fk.getlength(sep) + (fr.getlength(rest) if rest else 0)
                    if width <= w - 2 * m or size < 24:
                        break
                    size = int(size * 0.92)
                y = h - m - int(size * 1.25)
                x0, _ = mirror(m, m + width)
                d = ImageDraw.Draw(img)
                st = max(2, size // 22)
                parts = [(key, (255, 255, 255, 255)), (sep, (255, 255, 255, 200)), (rest, ACCENT_TEXT + (255,))]
                if rtl:
                    parts = parts[::-1]
                x = x0
                for text, col in parts:
                    if not text:
                        continue
                    f = display_font(text, size)
                    d.text((x, y), text, font=f, fill=col, stroke_width=st, stroke_fill=(0, 0, 0, 110))
                    x += f.getlength(text)
                box["b"] = (int(x0) - st - 2, y - st - 4, int(x0 + width) + st + 4, y + int(size * 1.25) + st)
            layer = _text_layer(shot.size, caption)
            g["caption"] = (layer, box.get("b", (0, 0, w, h)))
            g["shade"] = _shade(shot.size, "bottom", 0.42)
            sh = np.zeros((h, w, 4), np.uint8)
            sh[..., 3] = g["shade"] if g["shade"].ndim == 2 else g["shade"][..., 3]
            g["shade"] = sh

        for j, label in enumerate(sc.get("labels") or []):
            def lab(img, text=label.upper(), j=j):
                size = int(unit * 0.05)
                f = display_font(text, size)
                tw = f.getlength(text)
                cx, cy = (0.60, 0.20) if j == 0 else (0.56, 0.58)
                if tall:
                    cx, cy = (0.10, 0.20) if j == 0 else (0.10, 0.52)
                x0, x1 = mirror(int(w * cx), int(w * cx + tw))
                y0 = int(h * cy)
                d = ImageDraw.Draw(img)
                d.text((x0, y0), text, font=f, fill=(255, 255, 255, 255), stroke_width=max(2, size // 14), stroke_fill=(0, 0, 0, 140))
                d.rectangle((x0, y0 + size * 1.12, x0 + min(tw, size * 2.4), y0 + size * 1.12 + max(3, size // 9)), fill=ACCENT + (255,))
                dot = max(5, size // 4)
                dx = x0 - dot * 3 if not rtl else x1 + dot * 2
                d.ellipse((dx, y0 + size * 0.35, dx + dot, y0 + size * 0.35 + dot), fill=ACCENT_TEXT + (255,))
            g["labels"].append(_text_layer(shot.size, lab))
        out.append(g)
    return out


def draw_chapter(frame: np.ndarray, g: dict, span: tuple[float, float], t: float) -> None:
    """Put one scene's chapter graphics on the frame at time t."""
    a, b = span
    base = a + g["lead"]
    if g["card"] is not None and t < base:
        fade = min(1.0, (base - t) / 0.35)
        if t - a < 0.25 and a > 0.5:
            fade = min(fade, (t - a) / 0.25)
        blend_into(frame, g["card"], max(0.0, fade))
        if fade >= 0.999:
            return
    if g["pill"] is not None:
        blend_into(frame, g["pill"], min(1.0, max(0.0, (t - base + 0.1) / 0.3)) if g["lead"] else 1.0)
    if g["caption"] is not None:
        layer, (x0, y0, x1, y1) = g["caption"]
        blend_into(frame, g["shade"], min(1.0, max(0.0, (t - base) / 0.4)))
        p = (t - base - 0.35) / 0.9  # types on from the left, like the examples
        if p >= 1:
            blend_into(frame, layer, 1.0)
        elif p > 0:
            blend_into(frame, layer, 1.0, region=(x0, y0, int(x0 + (x1 - x0) * p), y1))
    talk = max(0.5, b - base)
    for j, layer in enumerate(g["labels"]):
        at = base + talk * (0.28 + 0.25 * j)
        if t >= at:
            blend_into(frame, layer, min(1.0, (t - at) / 0.35))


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


def verify(path: Path, expected: float, size: tuple[int, int], song: Path | None = None) -> dict:
    """Check the finished file: both streams there, the right size and length, and (music videos) the song's ending."""
    import re

    err = subprocess.run([video.ffmpeg(), "-hide_banner", "-i", str(path)], capture_output=True, text=True).stderr
    out = {"checked": datetime.now().isoformat(timespec="seconds"), "notes": []}
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    out["duration"] = round(int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]), 2) if m else 0.0
    v = re.search(r"Video: (\w+).*?(\d{3,5})x(\d{3,5}).*?([\d.]+) fps", err)
    a = re.search(r"Audio: (\w+).*?(\d+) Hz, (\w+)", err)
    out["video"] = f"{v[1]} {v[2]}×{v[3]} {v[4]} fps" if v else ""
    out["audio"] = f"{a[1]} {int(a[2]) // 1000} kHz {a[3]}" if a else ""
    ok = bool(v and a)
    if not v:
        out["notes"].append("No video stream found.")
    if not a:
        out["notes"].append("No audio stream found.")
    if v and (int(v[2]), int(v[3])) != tuple(size):
        ok = False
        out["notes"].append(f"Size is {v[2]}×{v[3]}, expected {size[0]}×{size[1]}.")
    if abs(out["duration"] - expected) > 0.25:
        ok = False
        out["notes"].append(f"Length is {out['duration']:.2f} s, expected {expected:.2f} s.")
    if song is not None and a:
        try:  # is the song's real ending in the video? compare the last 3 seconds' loudness
            mine = songmap.decode(path, video.ffmpeg(), 16000, 1)[-48000:]
            orig = songmap.decode(song, video.ffmpeg(), 16000, 1)[-48000:]
            r1, r2 = float(np.sqrt(np.mean(mine ** 2)) + 1e-9), float(np.sqrt(np.mean(orig ** 2)) + 1e-9)
            out["tail_db"] = round(20 * math.log10(r1 / r2), 1)
            if abs(out["tail_db"]) > 3:
                ok = False
                out["notes"].append(f"The ending sounds different from the song ({out['tail_db']:+.1f} dB).")
        except Exception as exc:
            out["notes"].append(f"Couldn't compare the ending: {exc.__class__.__name__}.")
    out["ok"] = ok
    return out


def write_manifest(meta: dict, spans, shots: list[dict]) -> None:
    """A production record next to the video: what was planned, sent, made and checked, to reproduce or repair it later."""
    folder = root() / meta["id"]
    w, h = video.FORMATS[meta["options"]["format"]]["size"]
    rw, rh = REQUEST_SIZE[meta["options"]["format"]]
    man = {
        "video": meta.get("file"), "title": meta.get("title"), "style": meta.get("style"), "made": meta.get("rendered"),
        "export": {"size": f"{w}x{h}", "fps": FPS, "video": "H.264 CRF 18, max 12 Mb/s", "audio": f"AAC {OUT_SR // 1000} kHz stereo",
                   "pictures": f"requested at {rw}x{rh}; shown at {w}x{h}" + (" with crops up to 1.6x, so close-ups are enlarged" if shots else "")},
        "audio_policy": ("the supplied song, complete from 0 s to its end, unchanged (no fades, no added sound)"
                         if meta.get("style") == "musicvideo" else f"narration + music ({meta['options'].get('music')})"),
        "treatment": meta.get("treatment"), "bible": meta.get("bible"),
        "song_map": {k: meta["song_map"][k] for k in ("duration", "bpm", "bpm_confidence", "sections", "probe")} if meta.get("song_map") else None,
        "scenes": [{"n": i + 1, "start": round(a, 2), "end": round(b, 2), "action_or_narration": sc.get("narration"), "shot": sc.get("shot", ""),
                    "prompt_sent": picture_prompt(meta, sc), "picture": sc.get("image"), "made_by": sc.get("image_by")}
                   for i, (sc, (a, b)) in enumerate(zip(meta["scenes"], spans))],
        "shots": shots, "verify": meta.get("verify"),
    }
    (folder / "manifest.json").write_text(json.dumps(man, indent=2, ensure_ascii=False))


def _focus(img) -> tuple[float, float]:
    """The most detailed part of a picture (for close-ups): edge energy, blurred, gently pulled to the centre."""
    from PIL import ImageFilter

    small = img.convert("L").resize((64, max(8, int(64 * img.height / img.width))))
    g = np.asarray(small.filter(ImageFilter.FIND_EDGES).filter(ImageFilter.GaussianBlur(4)), np.float32)
    hh, ww = g.shape
    yy, xx = np.mgrid[0:hh, 0:ww]
    g *= np.exp(-(((xx / ww - 0.5) / 0.35) ** 2 + ((yy / hh - 0.5) / 0.35) ** 2))
    y, x = np.unravel_index(int(np.argmax(g)), g.shape)
    return float(np.clip(x / ww, 0.3, 0.7)), float(np.clip(y / hh, 0.3, 0.7))


FRAMINGS = {  # zoom and centre over the shot (p from 0 to 1); f = the picture's focus point
    "wide": lambda p, f, d: (1.0 + 0.06 * p, (0.5, 0.5)),
    "push": lambda p, f, d: (1.08 + 0.22 * p, (0.5 + (f[0] - 0.5) * p, 0.5 + (f[1] - 0.5) * p)),
    "detail": lambda p, f, d: (1.5 + 0.06 * p, f),
    "pan": lambda p, f, d: (1.3, (0.5 + d[0] * 0.12 * (2 * p - 1), 0.5 + d[1] * 0.12 * (2 * p - 1))),
    "pullout": lambda p, f, d: (1.38 - 0.32 * p, (f[0] + (0.5 - f[0]) * p, f[1] + (0.5 - f[1]) * p)),
}
ORDERS = (("wide", "push", "detail", "pan"), ("push", "pan", "wide", "detail"), ("pullout", "detail", "pan", "wide"))


def plan_shots(meta: dict, spans) -> list[dict]:
    """Cut each scene (one picture) into 1-4 shots with different framing, cut on the music's accents."""
    smap = meta["song_map"]
    beats, accents = np.array(smap["beats"] or [0.0]), np.array(smap["accents"] or [0.0])

    def energy(t):
        return next((sct["energy"] for sct in smap["sections"] if sct["start"] <= t < sct["end"]), 3)

    def snap(t, lo, hi):
        for grid, tol in ((accents, 0.5), (beats, 0.4)):
            if len(grid):
                c = float(grid[np.argmin(np.abs(grid - t))])
                if abs(c - t) <= tol and lo + 1.0 < c < hi - 1.0:
                    return c
        return t

    shots = []
    for i, (sc, (a, b)) in enumerate(zip(meta["scenes"], spans)):
        e = energy((a + b) / 2)
        length = {5: 2.4, 4: 3.2, 3: 4.6, 2: 6.5, 1: 8.5}.get(e, 4.6)
        k = int(max(1, min(4, round((b - a) / length))))
        cuts = [a] + [snap(a + j * (b - a) / k, a, b) for j in range(1, k)] + [b]
        order = ORDERS[i % len(ORDERS)]
        kind = (sc.get("shot") or "").lower()
        if any(x in kind for x in ("portrait", "detail", "close")):
            order = ("detail",) + tuple(o for o in order if o != "detail")
        elif "wide" in kind or "establish" in kind:
            order = ("wide",) + tuple(o for o in order if o != "wide")
        rng = random.Random(zlib.crc32(sc["id"].encode()))
        for j in range(k):
            boundary = "scene" if j == 0 else "shot"
            if boundary == "scene":
                trans = 0.0 if (i == 0 or e >= 4) else min(1.0, 0.3 + 0.15 * (4 - e))
            else:
                trans = 0.0 if e >= 3 else 0.4
            shots.append({"scene": i, "start": round(cuts[j], 3), "end": round(cuts[j + 1], 3), "framing": order[j % len(order)],
                          "energy": e, "dissolve_in": round(trans, 2), "dir": (rng.choice((-1, 1)), rng.choice((-1, 0, 1)) * 0.5)})
    return shots


def render_music(meta: dict, progress) -> dict:
    """A song-led video: the whole song as the soundtrack, pictures cut and framed to its sections and accents."""
    from PIL import Image, ImageDraw

    folder = root() / meta["id"]
    opts = meta["options"]
    w, h = video.FORMATS[opts["format"]]["size"]
    smap = meta["song_map"]
    total = float(smap["duration"])
    spans = timeline(meta)
    sound = soundtrack(meta, spans, total, progress)
    progress(0.82, "Planning the cuts on the music…")
    shots = plan_shots(meta, spans)
    pics, focus = [], []
    for sc in meta["scenes"]:
        try:
            img = Image.open(folder / sc["image"]).convert("RGB")
        except Exception:
            img = Image.open(images.designer(*REQUEST_SIZE[opts["format"]], sc["image_prompt"], opts["look"],
                                             folder / "scenes" / f"{sc['id']}-fallback.jpg"))
        # crop to the frame's shape (no enlargement yet: each frame is cut straight from the original pixels)
        ar = w / h
        if img.width / img.height > ar:
            nw = int(img.height * ar)
            img = img.crop(((img.width - nw) // 2, 0, (img.width - nw) // 2 + nw, img.height))
        else:
            nh = int(img.width / ar)
            img = img.crop((0, (img.height - nh) // 2, img.width, (img.height - nh) // 2 + nh))
        pics.append(img)
        focus.append(_focus(img))
    accents = np.array([t for t in smap["accents"]
                        if next((sct["energy"] for sct in smap["sections"] if sct["start"] <= t < sct["end"]), 0) >= 4])

    def picture(si: int, t: float) -> np.ndarray:
        sh = shots[si]
        img = pics[sh["scene"]]
        p = _ease(min(1.0, max(0.0, (t - sh["start"]) / max(0.1, sh["end"] - sh["start"]))))
        z, (cx, cy) = FRAMINGS[sh["framing"]](p, focus[sh["scene"]], sh["dir"])
        if len(accents):  # a small push on strong beats in the loud parts
            i = int(np.searchsorted(accents, t, side="right")) - 1
            if i >= 0 and 0 <= t - accents[i] < 0.3:
                z *= 1 + 0.018 * math.exp(-(t - accents[i]) / 0.09)
        bw, bh = img.width / z, img.height / z
        cx = min(max(cx * img.width, bw / 2), img.width - bw / 2)
        cy = min(max(cy * img.height, bh / 2), img.height - bh / 2)
        box = (cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2)
        return np.asarray(img.resize((w, h), Image.BILINEAR, box=box))

    title_layer = None
    if opts.get("title_card", True) and meta.get("title"):
        def tfn(img):
            m = int(min(w, h) * 0.06)
            sz = int(min(w, h) * 0.045)
            img.alpha_composite(Image.fromarray(_shade((w, h), "bottom", 0.45)))
            video.draw_text_block(img, meta["title"], (m, int(h * 0.80), int(w * 0.8), h - m), sz, 2, align="start")
        title_layer = _text_layer((w, h), tfn)

    n_frames = int(math.ceil(total * FPS))
    name = f"video-{datetime.now().strftime('%Y%m%d-%H%M%S')}.mp4"
    path = folder / name
    cmd = [video.ffmpeg(), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(FPS), "-i", "-",
           "-i", str(sound), "-map", "0:v:0", "-map", "1:a:0", "-t", f"{total:.3f}", *X264,
           "-c:a", "aac", "-b:a", "384k", "-ar", str(OUT_SR), "-ac", "2", "-movflags", "+faststart", str(path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    started = time.time()
    loudest = max(range(len(shots)), key=lambda k: (shots[k]["energy"], -k))
    thumb_t = (shots[loudest]["start"] + shots[loudest]["end"]) / 2
    thumb = None
    try:
        k = 0
        for f in range(n_frames):
            t = f / FPS
            if f % 12 == 0:
                jobctl.check()
                left = (time.time() - started) / max(1, f) * (n_frames - f)
                progress(0.84 + 0.14 * f / n_frames, f"Rendering… {int(f / n_frames * 100)}%"
                         + (f" (about {int(left // 60)} min {int(left % 60)} s left)" if f > 48 else ""))
            while k + 1 < len(shots) and t >= shots[k + 1]["start"]:
                k += 1
            frame = picture(k, t)
            # a dissolve is centred on the cut: the outgoing shot keeps moving into the incoming one
            nxt = k + 1 if k + 1 < len(shots) else None
            if nxt is not None and shots[nxt]["dissolve_in"] > 0 and t >= shots[nxt]["start"] - shots[nxt]["dissolve_in"] / 2:
                d = shots[nxt]["dissolve_in"]
                q = _ease((t - (shots[nxt]["start"] - d / 2)) / d)
                frame = (frame * (1 - q) + picture(nxt, t) * q).astype(np.uint8)
            elif k > 0 and shots[k]["dissolve_in"] > 0 and t < shots[k]["start"] + shots[k]["dissolve_in"] / 2:
                d = shots[k]["dissolve_in"]
                q = _ease((t - (shots[k]["start"] - d / 2)) / d)
                frame = (picture(k - 1, t) * (1 - q) + frame * q).astype(np.uint8)
            else:
                frame = frame.copy()
            if title_layer is not None and 0.6 <= t < 4.6:
                blend_into(frame, title_layer, min(1.0, (t - 0.6) / 0.6, (4.6 - t) / 0.6))
            fade = min(1.0, t / 0.6, (total - t) / 1.6)  # in from black; out to black over the song's last moments
            if fade < 1.0:
                frame = (frame * max(0.0, fade)).astype(np.uint8)
            if thumb is None and t >= thumb_t:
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
    progress(0.99, "Checking the finished video…")
    meta["verify"] = verify(path, total, (w, h), folder / meta["song"])
    meta["shots"] = len(shots)
    write_manifest(meta, spans, shots)
    return meta


def render(meta: dict, progress) -> dict:
    if meta.get("style") == "musicvideo" and meta.get("song_map"):
        return render_music(meta, progress)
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
    chap = chapter_graphics(meta, shots, rtl) if layout == "chapters" else [None] * len(shots)
    # word-by-word captions
    cap_pages = []
    if opts.get("captions") and opts.get("narration", True) and layout not in ("quote", "slides", "chapters"):
        lines = [{"speaker": "A", "text": sc["narration"]} for sc in meta["scenes"]]
        times = [a + lead(meta, i) for i, (a, _) in enumerate(spans)]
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
           "-i", str(sound), "-map", "0:v:0", "-map", "1:a:0", "-t", f"{n_frames / FPS:.3f}", *X264,
           "-c:a", "aac", "-b:a", "256k", "-ar", str(OUT_SR), "-ac", "2", "-movflags", "+faststart", str(path)]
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
        if chap[k] is not None:
            draw_chapter(frame, chap[k], shots[k].span, t)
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
        ClipReader.close_all()
        path.unlink(missing_ok=True)
        raise
    _PREP.clear()
    ClipReader.close_all()
    if thumb is not None:
        Image.fromarray(thumb).resize((w // 3, h // 3)).save(folder / "thumb.jpg", quality=85)
    old = meta.get("file")
    if old and old != name:
        (folder / old).unlink(missing_ok=True)
    meta.update(file=name, thumb="thumb.jpg", duration=round(total, 1), needs_render=False,
                rendered=datetime.now().isoformat(timespec="seconds"))
    meta["verify"] = verify(path, total, (w, h))
    write_manifest(meta, spans, [])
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
            if req.get("make_pro"):
                what = "Made professional"
                meta["options"].update(production="pro", animate=req.get("animate") if req.get("animate") in ("key", "all", "none") else "key")
                if meta["options"].get("pictures") == "designer":
                    meta["options"]["pictures"] = "ai"
                if not meta.get("production"):
                    meta["production"] = production.plan(meta, progress)
                save(meta)
        else:
            what = "Made the video"
            opts = {k: req.get(k) for k in ("format", "seconds", "music", "cuts", "look", "captions", "narration", "voice", "speed", "pictures",
                                            "production", "animate")}
            opts["production"] = "pro" if opts.get("production") == "pro" else "quick"
            opts["animate"] = opts.get("animate") if opts.get("animate") in ("key", "all", "none") else "key"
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
            if meta["style"] == "musicvideo":
                if not meta.get("song"):
                    raise RuntimeError("A music video needs your song.")
                progress(0.02, "Listening to the song: length, tempo, sections…")
                meta["song_map"] = songmap.song_map(root() / meta["id"] / meta["song"], video.ffmpeg())
                meta["lyrics"] = (req.get("lyrics") or "")[:8000]
                meta["options"].update(narration=False, captions=False, music="own", seconds=round(meta["song_map"]["duration"]))
                meta.update(storyboard_music(req, meta["song_map"], progress))
            else:
                meta.update(storyboard(dict(req, style=meta["style"]), source_text, progress))
            if opts["production"] == "pro" and opts.get("pictures") != "designer":
                meta["production"] = production.plan(meta, progress)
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
    if meta.get("production") and isinstance(data.get("production"), dict):
        prod = data["production"]
        if "style" in prod and str(prod["style"] or "").strip() != meta["production"].get("style"):
            meta["production"]["style"] = str(prod["style"] or "").strip()[:700]
        for kind, items in (prod.get("assets") or {}).items():
            for item in items if isinstance(items, list) else []:
                a = production.asset(meta, kind, str(item.get("id")))
                if a is None:
                    continue
                if "name" in item:
                    a["name"] = str(item["name"] or a["name"]).strip()[:40]
                if "look" in item and str(item["look"] or "").strip() != a["look"]:
                    a["look"] = str(item["look"]).strip()[:600]
                    meta.setdefault("redo_assets", []).append(a["id"])  # new description: a new picture next render
        meta["needs_render"] = True
    if "bible" in data:
        meta["bible"] = str(data["bible"] or "")[:600]
    if isinstance(data.get("scenes"), list):
        old = {s["id"]: s for s in meta["scenes"]}
        scenes = []
        for s in data["scenes"][:40]:
            base = dict(old.get(s.get("id"), {"id": uuid.uuid4().hex[:6], "image": "", "audio": "", "audio_text": "", "image_prompt_used": ""}))
            for f in ("narration", "heading", "image_prompt", "emoji", "chapter", "caption", "shot", "action", "motion", "location"):
                if f in s:
                    base[f] = str(s[f] or "").strip()
            for f in ("cast", "props"):
                if f in s and isinstance(s[f], list):
                    base[f] = [str(x) for x in s[f]][:3]
            if "animate" in s:
                base["animate"] = bool(s["animate"])
            if "labels" in s:
                lab = s["labels"] if isinstance(s["labels"], list) else str(s["labels"]).split(",")
                base["labels"] = [str(x).strip()[:28] for x in lab if str(x).strip()][:2]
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
        for k in ("format", "music", "cuts", "look", "captions", "narration", "voice", "speed", "pictures", "title_card", "animate"):
            if k in o:
                meta["options"][k] = o[k]
        if meta.get("style") == "musicvideo":  # the song stays the soundtrack, untouched
            meta["options"].update(music="own", narration=False)
        meta["options"]["narration"] = bool(meta["options"].get("narration")) and bool(meta["options"].get("voice"))
    meta["needs_render"] = True
    save(meta)
    return meta
