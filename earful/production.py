"""Professional videos: pre-production, an asset folder, and animated shots.

1. Pre-production (AI writer): a style guide, the cast (characters with exact looks), sets (locations) and key
   props, and for every scene: who and what is in it, the framing, the action and the camera/subject motion.
2. Assets, in the video's folder:
       assets/characters/<id>.jpg   character reference sheets (full body + portrait)
       assets/locations/<id>.jpg    set plates (no people)
       assets/props/<id>.jpg        key objects
       assets/assets.json           the index: names, descriptions, prompts, who made each picture
   You can regenerate any asset or replace it with your own picture.
3. Shots: each scene's keyframe is drawn with its cast and set sheets as reference pictures (Google Gemini follows
   them, so faces, clothes and places stay the same), then turned into a moving clip by a clip service
   (Higgsfield image-to-video) → clips/<scene>.mp4. Anything that fails stays a still picture with a camera move.
"""
from __future__ import annotations

import json
import random
import time
import uuid
from pathlib import Path

from . import costs, images, jobctl
from .config import load_settings
from .connections import CLIP_SERVICES, clip_services, usable_clip

KINDS = ("characters", "locations", "props")
SHEET_SIZE = (1536, 864)


def _slug(text: str) -> str:
    out = "".join(c.lower() if c.isalnum() else "-" for c in text).strip("-")
    return "-".join(p for p in out.split("-") if p)[:24] or uuid.uuid4().hex[:6]


# ---------------------------------------------------------------- 1. pre-production
def plan(meta: dict, progress) -> dict:
    """Ask the AI writer for the production bible and a shot plan for the existing storyboard."""
    from .llm import LLM, find_list

    scenes = "\n".join(f"{i + 1}. narration: {sc.get('narration', '')[:300]} | picture idea: {sc.get('image_prompt', '')[:300]}"
                       for i, sc in enumerate(meta["scenes"]))
    system = (
        "You are the production designer, casting director and director of photography for a professional video. "
        "Turn the storyboard into a production plan. Reply with JSON only:\n"
        '{"style": "one paragraph: the visual style for every shot (medium, palette, lighting, lens, texture)", '
        '"characters": [{"name": "...", "role": "...", "look": "..."}], '
        '"locations": [{"name": "...", "look": "..."}], '
        '"props": [{"name": "...", "look": "..."}], '
        '"shots": [{"scene": 1, "cast": ["name"], "location": "name", "props": ["name"], "shot": "...", '
        '"action": "...", "motion": "...", "animate": true}]}\n'
        "Rules:\n"
        "- characters: 0 to 3 recurring people (or animals/mascots). Leave it empty when the video is about an object, a "
        "place or an idea. look = an exact, reusable description in English: age, face, skin, hair, build and the exact "
        "clothing, so a picture of them can be drawn the same way every time. Never real, famous people.\n"
        "- locations: 1 to 4 sets, look in English (architecture, materials, time of day, light). props: 0 to 3 key "
        "objects the video is about or that recur (e.g. the car being explained), look in English with exact design and colours.\n"
        f"- shots: exactly {len(meta['scenes'])}, one per scene, in order, using only the names above. shot = framing "
        "(wide establishing, medium, close-up, over-the-shoulder, detail, overhead, low angle); vary it like a real edit. "
        "action = what visibly happens (simple, physically plausible, one moment; English). motion = for an image-to-video "
        "model: the camera move and the subject movement over 5 seconds, in English (e.g. 'slow dolly in as she turns "
        "toward the window, hair moving slightly'). Avoid fast action, crowds, hands doing fine work, and text.\n"
        "- animate: true for the key moments that gain most from motion (the opening, action, emotional peaks, reveals), "
        "about half of the shots; false for simple explanatory stills."
    )
    user = (f"Video: {meta.get('title') or meta.get('topic')}\nTopic: {meta.get('topic')}\nLanguage of narration: "
            f"{meta.get('language', 'English')}\n" + (f"Continuity notes: {meta['bible']}\n" if meta.get("bible") else "")
            + f"\nStoryboard:\n{scenes}")
    progress(0.05, "Pre-production: casting, sets, props and the shot plan…")
    llm = LLM(load_settings())
    try:
        data = llm.chat_json(system, user, max_tokens=8000)
    except ValueError:
        data = {}
    prod = {"style": str(data.get("style") or "")[:700], "assets": {k: [] for k in KINDS}}
    for kind in KINDS:
        for item in find_list(data, kind, ("look", "name"))[: 3 if kind != "locations" else 4]:
            if not isinstance(item, dict) or not str(item.get("name") or "").strip():
                continue
            name = str(item["name"]).strip()[:40]
            ids = {a["id"] for a in prod["assets"][kind]}
            aid = _slug(name)
            while aid in ids:
                aid += "-2"
            prod["assets"][kind].append({"id": aid, "name": name, "role": str(item.get("role") or "")[:120],
                                         "look": str(item.get("look") or name)[:600], "file": "", "by": "", "version": 0})
    by_name = {k: {a["name"].lower(): a["id"] for a in prod["assets"][k]} for k in KINDS}
    shots = find_list(data, "shots", ("scene", "cast", "motion", "action"))
    for i, sc in enumerate(meta["scenes"]):
        s = shots[i] if i < len(shots) and isinstance(shots[i], dict) else {}

        def ids(kind, names):
            names = names if isinstance(names, list) else [names] if names else []
            return [by_name[kind][str(n).lower()] for n in names if str(n).lower() in by_name[kind]]

        sc["cast"] = ids("characters", s.get("cast"))[:3]
        loc = ids("locations", s.get("location"))
        sc["location"] = loc[0] if loc else (prod["assets"]["locations"][0]["id"] if prod["assets"]["locations"] else "")
        sc["props"] = ids("props", s.get("props"))[:2]
        sc["shot"] = str(s.get("shot") or sc.get("shot") or "medium").strip()[:40]
        sc["action"] = str(s.get("action") or "").strip()[:300]
        sc["motion"] = str(s.get("motion") or "slow cinematic camera push in").strip()[:300]
        sc["animate"] = bool(s.get("animate", i == 0))
    return prod


def asset(meta: dict, kind: str, aid: str) -> dict | None:
    return next((a for a in meta.get("production", {}).get("assets", {}).get(kind, []) if a["id"] == aid), None)


# ---------------------------------------------------------------- 2. assets
def asset_prompt(meta: dict, kind: str, a: dict) -> str:
    style = meta["production"].get("style") or ""
    if kind == "characters":
        return (f"Character reference sheet for a film production: {a['look']}. The same person shown twice side by side "
                "on one plain light-grey studio background: on the left a full-body front view standing naturally, on the "
                f"right a head-and-shoulders portrait. Even soft lighting, sharp focus, true colours, no text. Style: {style}")
    if kind == "locations":
        return f"Establishing view of the set: {a['look']}. No people. Cinematic composition, sharp focus, no text. Style: {style}"
    return (f"Reference picture of the key object: {a['look']}. The whole object in a three-quarter view on a plain light-grey "
            f"studio background, soft lighting, sharp focus, true colours, no text. Style: {style}")


def make_assets(meta: dict, progress, redo: set | None = None) -> None:
    """Make every missing (or requested) asset picture, then write assets/assets.json."""
    from .studio import REQUEST_SIZE, root

    folder = root() / meta["id"]
    prod = meta["production"]
    redo = redo or set()
    todo = [(k, a) for k in KINDS for a in prod["assets"][k]
            if a["id"] in redo or not a.get("file") or not (folder / a["file"]).is_file()]
    for n, (kind, a) in enumerate(todo):
        progress(0.40 + 0.10 * n / max(1, len(todo)), f"Making the {kind[:-1]} “{a['name']}” ({n + 1} of {len(todo)})…")
        size = SHEET_SIZE if kind != "locations" else REQUEST_SIZE[meta["options"]["format"]]
        a["version"] = int(a.get("version", 0)) + 1
        name = f"assets/{kind}/{a['id']}-v{a['version']}.jpg"
        prompt = asset_prompt(meta, kind, a)
        _, by = images.generate(prompt, size[0], size[1], random.randint(0, 999_999), meta["options"]["look"], folder / name,
                                palette_key=meta.get("bible") or meta.get("title", ""))
        old = a.get("file")
        a.update(file=name, by=by, prompt_used=prompt, own=False)
        if old and old != name:
            (folder / old).unlink(missing_ok=True)
        jobctl.check()
    write_index(meta)


def replace_asset(meta: dict, kind: str, aid: str, data: bytes) -> dict:
    """Use the user's own picture for an asset (a photo of the real product, an actor's portrait they may use…)."""
    from PIL import Image
    import io

    from .studio import root

    a = asset(meta, kind, aid)
    if not a:
        raise ValueError("No such asset")
    folder = root() / meta["id"]
    a["version"] = int(a.get("version", 0)) + 1
    name = f"assets/{kind}/{a['id']}-v{a['version']}.jpg"
    (folder / name).parent.mkdir(parents=True, exist_ok=True)
    img = Image.open(io.BytesIO(data)).convert("RGB")
    img.thumbnail((2048, 2048))
    img.save(folder / name, quality=92)
    old = a.get("file")
    a.update(file=name, by="your picture", prompt_used="", own=True)
    if old and old != name:
        (folder / old).unlink(missing_ok=True)
    write_index(meta)
    return a


def write_index(meta: dict) -> None:
    from .studio import root

    folder = root() / meta["id"] / "assets"
    folder.mkdir(parents=True, exist_ok=True)
    prod = meta["production"]
    index = {"style": prod.get("style"), **{k: [{x: a.get(x) for x in ("id", "name", "role", "look", "file", "by", "prompt_used")}
                                                for a in prod["assets"][k]] for k in KINDS},
             "shots": [{"scene": i + 1, "cast": sc.get("cast"), "location": sc.get("location"), "props": sc.get("props"),
                        "shot": sc.get("shot"), "action": sc.get("action"), "motion": sc.get("motion"), "animate": sc.get("animate"),
                        "keyframe": sc.get("image"), "clip": sc.get("clip")} for i, sc in enumerate(meta["scenes"])]}
    (folder / "assets.json").write_text(json.dumps(index, indent=2, ensure_ascii=False))


# ---------------------------------------------------------------- 3. shots
def refs(meta: dict, sc: dict) -> list[Path]:
    """The reference pictures for a scene: its cast sheets, then its set, then its key prop (at most 4)."""
    from .studio import root

    folder = root() / meta["id"]
    out = []
    for kind, ids in (("characters", sc.get("cast") or []), ("locations", [sc.get("location")] if sc.get("location") else []),
                      ("props", sc.get("props") or [])):
        for aid in ids:
            a = asset(meta, kind, aid)
            if a and a.get("file") and (folder / a["file"]).is_file():
                out.append(folder / a["file"])
    return out[:4]


def refs_signature(meta: dict, sc: dict) -> str:
    return "|".join(p.name for p in refs(meta, sc))


def shot_signature(sc: dict) -> str:
    """What the keyframe depends on besides its references: a new framing, action, cast or set means a new picture."""
    return json.dumps([sc.get("shot"), sc.get("action"), sc.get("cast") or [], sc.get("location"), sc.get("props") or []])


def shot_prompt(meta: dict, sc: dict) -> str:
    """The keyframe request: the scene, its framing and action, and exact descriptions of who and where."""
    parts = [sc.get("image_prompt", "")]
    if sc.get("shot"):
        parts.append(f"{sc['shot']} shot")
    if sc.get("action"):
        parts.append(sc["action"])
    for aid in sc.get("cast") or []:
        a = asset(meta, "characters", aid)
        if a:
            parts.append(f"{a['name']}: {a['look']}")
    if sc.get("location") and asset(meta, "locations", sc["location"]):
        parts.append(f"Place: {asset(meta, 'locations', sc['location'])['look']}")
    for aid in sc.get("props") or []:
        a = asset(meta, "props", aid)
        if a:
            parts.append(f"{a['name']}: {a['look']}")
    if meta["production"].get("style"):
        parts.append(f"Style: {meta['production']['style']}")
    parts.append("A single frame from a professional film, no text")
    return ". ".join(p.strip().rstrip(".") for p in parts if p and p.strip())[:2400]


def wants_clip(meta: dict, sc: dict) -> bool:
    mode = meta["options"].get("animate", "key")
    return mode == "all" or (mode == "key" and sc.get("animate"))


def make_clips(meta: dict, spans, progress) -> None:
    """Animate the shots that should move. Uses the clip services in Settings, in order."""
    from .studio import root

    services = [s for s in clip_services(load_settings()) if usable_clip(s)]
    meta["clip_note"] = ""
    todo = [(i, sc) for i, sc in enumerate(meta["scenes"]) if wants_clip(meta, sc) and sc.get("image")
            and not (sc.get("clip") and sc.get("clip_for") == sc["image"] and sc.get("clip_motion") == sc.get("motion")
                     and (root() / meta["id"] / sc["clip"]).is_file())]
    for i, sc in enumerate(meta["scenes"]):  # clips that no longer fit their picture are dropped
        if sc.get("clip") and (sc.get("clip_for") != sc.get("image") or not wants_clip(meta, sc)):
            (root() / meta["id"] / sc["clip"]).unlink(missing_ok=True)
            sc.update(clip="", clip_for="", clip_len=0)
    if not todo:
        return
    if not services:
        meta["clip_note"] = (f"{len(todo)} shot{'s were' if len(todo) > 1 else ' was'} meant to move, but no clip service is set "
                             "up (Settings → Video clips). They're still pictures with a camera move.")
        return
    folder = root() / meta["id"]
    failed = []
    for n, (i, sc) in enumerate(todo):
        a, b = spans[i]
        seconds = b - a
        progress(0.55 + 0.20 * n / len(todo), f"Animating shot {i + 1} ({n + 1} of {len(todo)})…")
        prompt = (f"{sc.get('motion') or 'slow cinematic camera move'}. {sc.get('action') or ''} Natural, realistic motion; "
                  "the people, faces, clothing, objects and lighting stay exactly as in the picture; no text, no cuts.")
        name = f"clips/{sc['id']}-{int(time.time() * 1000) % 100000}.mp4"
        errors = []
        for svc in services:
            try:
                from . import higgsfield

                path, length = higgsfield.clip(folder / sc["image"], prompt, seconds, svc, folder / name)
                old = sc.get("clip")
                sc.update(clip=name, clip_for=sc["image"], clip_len=length, clip_motion=sc.get("motion"),
                          clip_by=f"{CLIP_SERVICES[svc['service']]['label']} · {svc.get('model') or ''}")
                if old and old != name:
                    (folder / old).unlink(missing_ok=True)
                costs.clip(svc["service"], CLIP_SERVICES[svc["service"]]["label"], svc.get("model") or "", length)
                break
            except jobctl.Cancelled:
                raise
            except Exception as exc:
                from .keys import redact

                errors.append(redact(str(exc))[:160])
                print(redact(f"(clip for shot {i + 1} failed: {exc})"))
        else:
            failed.append(f"shot {i + 1}: {errors[-1] if errors else 'no answer'}")
        jobctl.check()
    if failed:
        meta["clip_note"] = (f"{len(failed)} of {len(todo)} clips couldn't be made, so those shots are still pictures. "
                             f"First reason: {failed[0]}")
    write_index(meta)
