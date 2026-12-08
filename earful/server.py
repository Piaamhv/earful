"""The local web server behind Earful's window. Listens on 127.0.0.1 only."""
from __future__ import annotations

import secrets
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_from_directory

from . import production
from . import __version__, connections, episodes, images, localtts, online_voices, projects, studio, video, voices
from .config import PROVIDER_PRESETS, episodes_dir, load_settings, save_settings
from .llm import LLM, LLMError
from .sources import combine, text_from_file, text_from_url
from .styles import BUILTIN_STYLES

TOKEN = secrets.token_urlsafe(24)  # new every launch; stops web pages from poking the local API

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024


@app.before_request
def guard():
    host = (request.host or "").split(":")[0]
    if host not in ("127.0.0.1", "localhost"):
        abort(403)  # blocks DNS-rebinding tricks
    if request.path.startswith("/api/") and not secrets.compare_digest(request.headers.get("X-Earful-Token", ""), TOKEN):
        abort(403)
    if request.path.startswith(("/audio/", "/preview/", "/video/", "/studio/")) and not secrets.compare_digest(request.args.get("t", ""), TOKEN):
        abort(403)


# Defence in depth: even if some text ever slipped through unescaped, the page can't run scripts from anywhere but
# Earful itself, can't be framed by another site, and never leaks its address (with the token) to other sites.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "media-src 'self' blob:; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; "
       "form-action 'self'; frame-ancestors 'none'")


@app.after_request
def security_headers(resp):
    resp.headers["Content-Security-Policy"] = CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


def public_settings(s: dict) -> dict:
    # Secrets never go to the page: each connection shows only its key's last 4 characters.
    out = {k: v for k, v in s.items() if k not in ("api_keys", "azure_key", "writers", "voice_services")}
    out.update(connections.public(s))
    out["has_writer"] = any(connections.usable_writer(w) for w in connections.writers(s))
    out["has_voice_service"] = online_voices.ready(s)
    out["has_gemini_key"] = connections.has_voice_service(s, "gemini")
    out["has_azure_key"] = connections.has_voice_service(s, "azure")
    out["has_image_service"] = any(connections.usable_image(v) for v in connections.image_services(s))
    out["has_clip_service"] = any(connections.usable_clip(v) for v in connections.clip_services(s))
    out["has_gemini_images"] = any(v["service"] == "gemini" and connections.usable_image(v) for v in connections.image_services(s))
    return out


@app.get("/api/bootstrap")
def bootstrap():
    s = load_settings()
    return jsonify(
        settings=public_settings(s),
        providers=PROVIDER_PRESETS,
        voice_services=connections.VOICE_SERVICES,
        styles=BUILTIN_STYLES + s.get("custom_styles", []),
        projects=projects.list_projects(s),
        kokoro_ready=voices.kokoro_ready(),
        video_formats=video.FORMATS,
        image_services=connections.IMAGE_SERVICES,
        clip_services=connections.CLIP_SERVICES,
        studio={"styles": studio.STYLES, "cuts": {k: v["label"] for k, v in studio.CUTS.items()},
                "looks": {k: v["label"] for k, v in images.LOOKS.items()}},
        version=__version__,
    )


@app.post("/api/settings")
def update_settings():
    s = load_settings()
    data = request.get_json(force=True)
    for field in ("temperature", "episodes_dir", "custom_styles", "last", "playback_rate"):  # connections: /api/connections
        if field in data:
            s[field] = data[field]
    save_settings(s)
    return jsonify(settings=public_settings(s), styles=BUILTIN_STYLES + s.get("custom_styles", []))


_free_cache: dict = {"at": 0.0, "models": []}


@app.get("/api/openrouter/free-models")
def openrouter_free_models():
    """OpenRouter's free models right now (they change often), for the Model menu."""
    import time

    import requests

    if time.time() - _free_cache["at"] > 3600 or not _free_cache["models"]:
        try:
            r = requests.get("https://openrouter.ai/api/v1/models", timeout=20)
            r.raise_for_status()
            found = []
            for m in r.json().get("data", []):
                mid, price = m.get("id", ""), m.get("pricing") or {}
                free = mid.endswith(":free") or (str(price.get("prompt")) in ("0", "0.0") and str(price.get("completion")) in ("0", "0.0"))
                if free and mid != "openrouter/free" and "text" in str((m.get("architecture") or {}).get("output_modalities", ["text"])):
                    found.append({"id": mid, "name": m.get("name") or mid, "context": m.get("context_length") or 0})
            found.sort(key=lambda m: -m["context"])
            _free_cache.update(at=time.time(), models=found)
        except Exception as exc:
            return jsonify(models=[], error=f"Couldn't load OpenRouter's model list ({exc.__class__.__name__}).")
    return jsonify(models=[{"id": "openrouter/free", "name": "Any free model (OpenRouter picks)", "context": 0}] + _free_cache["models"])


@app.post("/api/connections/<kind>")
def save_connections(kind):
    """Save your AI writers or voice services: an ordered list, tried from the top. A blank key keeps the saved one."""
    if kind not in ("writers", "voice_services", "image_services", "clip_services"):
        abort(404)
    s = load_settings()
    connections.save(s, kind, (request.get_json(force=True) or {}).get("list") or [])
    save_settings(s)
    return jsonify(settings=public_settings(s))


def _find(kind: str, cid: str) -> dict | None:
    s = load_settings()
    found = {"writers": connections.writers, "voice_services": connections.voice_services,
             "image_services": connections.image_services, "clip_services": connections.clip_services}[kind](s)
    return next((c for c in found if c["id"] == cid), None)


@app.post("/api/test-writer/<cid>")
def test_writer(cid):
    conn = _find("writers", cid)
    if not conn:
        abort(404)
    try:
        reply = LLM(load_settings(), only=conn).chat("You are terse.", "Say: Earful is connected.", max_tokens=20)
        return jsonify(ok=True, reply=reply.strip())
    except Exception as exc:
        return jsonify(ok=False, error=str(exc))


@app.post("/api/test-voice-service/<cid>")
def test_voice_service(cid):
    svc = _find("voice_services", cid)
    if not svc:
        abort(404)
    language = (request.get_json(silent=True) or {}).get("language") or "Persian"
    text = "سلام! صدای من را می‌شنوید؟" if language == "Persian" else "Hi! Can you hear me?"
    voice = online_voices.voices_for(language)
    voice = next((v["id"] for v in voice if v["engine"] == svc["service"]), f"{svc['service']}:x")
    try:
        if not connections.usable_voice(svc):
            raise RuntimeError("Add the API key" + (" and region" if svc["service"] == "azure" else "") + " first.")
        samples = online_voices.speak(text, voice, 1.0, "excited", language, only=svc)
        return jsonify(ok=True, seconds=round(len(samples) / voices.SAMPLE_RATE, 1))
    except Exception as exc:
        return jsonify(ok=False, error=str(exc))


@app.get("/api/voices")
def list_voices():
    return jsonify(voices=voices.list_voices(request.args.get("language")))


@app.post("/api/preview-voice")
def preview_voice():
    data = request.get_json(force=True)
    name = data.get("name") or "your host"
    persian = voices.is_persian_voice(str(data.get("voice", ""))) or data.get("language") == "Persian"
    text = data.get("text") or (f"سلام، من {name} هستم. به ارفول خوش آمدید!" if persian else f"Hi, I'm {name}. Welcome to Earful!")
    engine = str(data.get("voice", "")).split(":", 1)[0]
    if engine in localtts.ENGINES and not localtts.installed(engine):
        localtts.install_in_background(engine)
        spec = localtts.ENGINES[engine]
        return jsonify(error=f"Installing {spec['name']} ({spec['size']}, one time). Follow it in Settings, then try again.",
                       installing=engine), 409
    try:
        import io

        import soundfile as sf

        samples = voices.speak(text, data["voice"], float(data.get("speed", 1.0)), "excited" if online_voices.is_online(data["voice"]) else None,
                               data.get("language"))
        buf = io.BytesIO()
        sf.write(buf, samples, voices.SAMPLE_RATE, format="WAV")
        return buf.getvalue(), 200, {"Content-Type": "audio/wav"}
    except Exception as exc:
        return jsonify(error=str(exc)), 500


@app.get("/api/engines")
def engines_status():
    return jsonify(engines=localtts.status(), clips=[{"id": i, "label": l} for i, l in localtts.chatterbox_voices()])


@app.post("/api/engines/<name>/install")
def engine_install(name):
    if name not in localtts.ENGINES:
        abort(404)
    localtts.install_in_background(name)
    return jsonify(engines=localtts.status())


@app.post("/api/voice-clips")
def add_voice_clip():
    f = request.files.get("file")
    if not f:
        return jsonify(error="No file"), 400
    try:
        stem = localtts.save_clip(request.form.get("name") or f.filename.rsplit(".", 1)[0], f.read())
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(id=f"chatterbox:{stem}")


@app.delete("/api/voice-clips/<stem>")
def remove_voice_clip(stem):
    try:
        localtts.delete_clip(stem)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(ok=True)


@app.post("/api/generate")
def generate():
    form = request.form
    import json

    req = json.loads(form["request"])
    sources = []
    for f in request.files.getlist("files"):
        try:
            sources.append((f.filename, text_from_file(f.filename, f.read())))
        except Exception as exc:
            return jsonify(error=f"Couldn't read {f.filename}: {exc}"), 400
    for url in [u.strip() for u in req.get("urls", []) if u.strip()]:
        try:
            sources.append((url, text_from_url(url)))
        except Exception as exc:
            return jsonify(error=f"Couldn't open {url}: {exc}"), 400
    if req.get("notes"):
        sources.append(("Pasted notes", req["notes"]))
    settings = load_settings()
    project = projects.get_project(settings, req.get("project_id") or "")
    if project:
        req["project_instructions"] = project.get("instructions", "")
        sources.extend(projects.knowledge_sources(settings, project["id"]))
    else:
        req["project_id"] = None
    if not req.get("topic") and not sources:
        return jsonify(error="Tell Earful what the episode is about, or add some material."), 400
    return jsonify(job=episodes.start_job(req, combine(sources)))


# ---------------------------------------------------------------- the video studio
@app.post("/api/studio")
def studio_create():
    import json
    import tempfile

    req = json.loads(request.form["request"])
    sources = []
    for f in request.files.getlist("files"):
        try:
            sources.append((f.filename, text_from_file(f.filename, f.read())))
        except Exception as exc:
            return jsonify(error=f"Couldn't read {f.filename}: {exc}"), 400
    for url in [u.strip() for u in req.get("urls", []) if u.strip()]:
        try:
            sources.append((url, text_from_url(url)))
        except Exception as exc:
            return jsonify(error=f"Couldn't open {url}: {exc}"), 400
    if req.get("notes"):
        sources.append(("Pasted notes", req["notes"]))
    song = request.files.get("song")
    music_video = req.get("style") == "musicvideo"
    if music_video and not (song and song.filename):
        return jsonify(error="A music video needs your song: add the audio file under Sound."), 400
    if not req.get("topic") and not sources and not music_video:
        return jsonify(error="Tell Earful what the video is about, or add some material."), 400
    req["topic"] = req.get("topic") or (Path(song.filename).stem if music_video else "the material provided")
    if song and song.filename:
        suffix = Path(song.filename).suffix.lower()[:6] or ".mp3"
        tmp = Path(tempfile.mkstemp(suffix=suffix)[1])
        song.save(tmp)
        req["song_path"], req["music"] = str(tmp), "own"
    return jsonify(job=studio.start(req, combine(sources)))


@app.get("/api/studio")
def studio_list():
    return jsonify(videos=studio.list_all())


@app.get("/api/studio/<vid>")
def studio_get(vid):
    meta = studio.load(vid)
    if not meta:
        abort(404)
    return jsonify(studio.public(meta))


@app.post("/api/studio/<vid>")
def studio_update(vid):
    if not studio.load(vid):
        abort(404)
    return jsonify(studio.public(studio.update(vid, request.get_json(force=True) or {})))


@app.post("/api/studio/<vid>/render")
def studio_render(vid):
    if not studio.load(vid):
        abort(404)
    data = request.get_json(silent=True) or {}
    return jsonify(job=studio.start({}, vid=vid, new_pictures="drawn" if data.get("retry_drawn") else bool(data.get("new_pictures"))))


@app.post("/api/studio/<vid>/scenes/<int:index>/picture")
def studio_picture(vid, index):
    meta = studio.load(vid)
    if not meta or not 0 <= index < len(meta["scenes"]):
        abort(404)
    try:
        return jsonify(studio.public(studio.new_picture(vid, index, (request.get_json(silent=True) or {}).get("prompt"))))
    except Exception as exc:
        return jsonify(error=str(exc)), 400


@app.delete("/api/studio/<vid>")
def studio_delete(vid):
    studio.delete(vid)
    return jsonify(ok=True)


@app.post("/api/studio/<vid>/reveal")
def studio_reveal(vid):
    import subprocess
    import sys

    meta = studio.load(vid)
    if meta and sys.platform == "darwin":
        target = studio.root() / vid / (meta.get("file") or "")
        subprocess.run(["open", "-R", str(target)] if meta.get("file") else ["open", str(studio.root() / vid)])
    return jsonify(ok=True)


@app.get("/studio/<vid>/<path:name>")
def studio_file(vid, name):
    if not studio.load(vid) or ".." in name:
        abort(404)
    return send_from_directory(studio.root() / vid, name, conditional=True)


@app.post("/api/test-image-service/<cid>")
def test_image_service(cid):
    import tempfile

    svc = _find("image_services", cid)
    if not svc:
        abort(404)
    out = Path(tempfile.mkstemp(suffix=".jpg")[1])
    try:
        if not connections.usable_image(svc):
            raise RuntimeError("Add the " + ("API Key ID and Secret" if svc["service"] == "higgsfield" else "API key"
                                             + (" and Account ID" if svc["service"] == "cloudflare" else "")) + " first.")
        images.generate("a friendly honeybee on a sunflower, morning light", 512, 512, 7, "illustration", out, only=svc)
        return jsonify(ok=True)
    except Exception as exc:
        return jsonify(ok=False, error=str(exc))
    finally:
        out.unlink(missing_ok=True)


@app.post("/api/test-clip-service/<cid>")
def test_clip_service(cid):
    """Checks the Key ID and Secret without making (and paying for) a clip: asks for a request that doesn't exist."""
    import uuid as _uuid

    import requests as rq

    from . import higgsfield

    svc = _find("clip_services", cid)
    if not svc:
        abort(404)
    if not connections.usable_clip(svc):
        return jsonify(ok=False, error="Add the API Key ID and Secret first.")
    try:
        r = rq.get(f"{higgsfield.BASE}/requests/{_uuid.uuid4()}/status", headers=higgsfield._headers(svc), timeout=20)
    except rq.RequestException as exc:
        return jsonify(ok=False, error=f"Couldn't reach Higgsfield ({exc.__class__.__name__}).")
    if r.status_code in (401, 403):
        return jsonify(ok=False, error="Higgsfield didn't accept this Key ID and Secret.")
    if r.status_code in (200, 404):
        return jsonify(ok=True, note="Key accepted. (No clip was made, so nothing was charged.)")
    return jsonify(ok=False, error=f"Higgsfield answered HTTP {r.status_code}: {r.text[:150]}")


@app.post("/api/studio/<vid>/assets/<kind>/<aid>/replace")
def studio_asset_replace(vid, kind, aid):
    meta = studio.load(vid)
    f = request.files.get("file")
    if not meta or not meta.get("production") or not f:
        abort(400)
    try:
        production.replace_asset(meta, kind, aid, f.read())
    except Exception as exc:
        return jsonify(error=f"Couldn't use that picture: {exc}"), 400
    meta["needs_render"] = True
    studio.save(meta)
    return jsonify(studio.public(meta))


@app.post("/api/studio/<vid>/assets/<kind>/<aid>/regenerate")
def studio_asset_regenerate(vid, kind, aid):
    meta = studio.load(vid)
    if not meta or not production.asset(meta, kind, aid):
        abort(404)
    meta.setdefault("redo_assets", []).append(aid)
    meta["needs_render"] = True
    studio.save(meta)
    return jsonify(job=studio.start({}, vid=vid))


@app.post("/api/studio/<vid>/professional")
def studio_make_professional(vid):
    """Upgrade a video: plan cast, sets and props, make them, redraw the shots from them, animate key shots."""
    meta = studio.load(vid)
    if not meta:
        abort(404)
    data = request.get_json(silent=True) or {}
    return jsonify(job=studio.start({"make_pro": True, "animate": data.get("animate", "key")}, vid=vid))


@app.post("/api/revoice/<episode_id>")
def revoice(episode_id):
    data = request.get_json(force=True)
    old = episodes.get_episode(load_settings(), episode_id)
    if not old:
        abort(404)
    req = {"topic": old.get("topic", ""), "title": old.get("title"), "style_name": old.get("style", ""),
           "minutes": old.get("minutes_target", 10), "hosts": data.get("hosts") or old["hosts"], "lines": data["lines"],
           "speed": data.get("speed", 1.0), "language": old.get("language", "English"),
           "music": data.get("music", old.get("music", "off")), "music_use": old.get("music_use", "both"),
           "style_instructions": old.get("style_instructions", ""),
           "project_id": old.get("project")}
    return jsonify(job=episodes.start_job(req, "", revoice_of=episode_id))


@app.get("/api/jobs")
def all_jobs():
    """Episodes being made right now (and ones that just finished), so the sidebar can show them."""
    return jsonify(jobs=[episodes.public_job(j) for j in list(episodes.JOBS.values())])


@app.post("/api/jobs/<job_id>/dismiss")
def job_dismiss(job_id):
    job = episodes.JOBS.get(job_id)
    if job and job["done"]:
        episodes.JOBS.pop(job_id, None)
    return jsonify(ok=True)


@app.get("/api/jobs/<job_id>")
def job_status(job_id):
    job = episodes.JOBS.get(job_id)
    if not job:
        abort(404)
    return jsonify(episodes.public_job(job))


@app.get("/preview/<job_id>.wav")
def job_preview(job_id):
    """Listen to an episode while it's still being made (so you can cancel it early)."""
    data = episodes.preview_wav(job_id)
    if data is None:
        abort(404)
    return data, 200, {"Content-Type": "audio/wav", "Cache-Control": "no-store"}


@app.post("/api/jobs/<job_id>/cancel")
def job_cancel(job_id):
    job = episodes.JOBS.get(job_id)
    if job and not job["done"]:
        job["cancel"] = True
        job["message"] = "Cancelling…"
        if episodes.RUNNING["id"] == job_id:  # stop it now, even in the middle of a slow voice
            from . import jobctl
            jobctl.cancel()
    return jsonify(ok=True)


@app.get("/api/episodes")
def all_episodes():
    return jsonify(episodes=episodes.list_episodes(load_settings()))


@app.get("/api/episodes/<episode_id>")
def one_episode(episode_id):
    ep = episodes.get_episode(load_settings(), episode_id)
    return jsonify(ep) if ep else abort(404)


@app.post("/api/episodes/<episode_id>/position")
def save_position(episode_id):
    """Remember where you stopped listening, so the episode resumes there next time."""
    import json

    settings = load_settings()
    ep = episodes.get_episode(settings, episode_id)
    if not ep:
        abort(404)
    ep["position"] = max(0, int((request.get_json(force=True) or {}).get("seconds", 0)))
    (episodes_dir(settings) / episode_id / "episode.json").write_text(json.dumps(ep, indent=2, ensure_ascii=False))
    return jsonify(ok=True)


@app.post("/api/episodes/<episode_id>/project")
def move_episode(episode_id):
    import json

    settings = load_settings()
    ep = episodes.get_episode(settings, episode_id)
    if not ep:
        abort(404)
    pid = (request.get_json(force=True) or {}).get("project_id")
    ep["project"] = pid if pid and projects.get_project(settings, pid) else None
    (episodes_dir(settings) / episode_id / "episode.json").write_text(json.dumps(ep, indent=2, ensure_ascii=False))
    return jsonify(ok=True, project=ep["project"])


# ---------------------------------------------------------------- projects

@app.get("/api/projects")
def all_projects():
    return jsonify(projects=projects.list_projects(load_settings()))


@app.post("/api/projects")
def new_project():
    data = request.get_json(force=True) or {}
    p = projects.create_project(load_settings(), data.get("name", ""), data.get("description", ""), data.get("instructions", ""))
    return jsonify(p)


@app.put("/api/projects/<pid>")
def edit_project(pid):
    p = projects.update_project(load_settings(), pid, request.get_json(force=True) or {})
    return jsonify(p) if p else abort(404)


@app.delete("/api/projects/<pid>")
def remove_project(pid):
    import json

    settings = load_settings()
    for ep in episodes.list_episodes(settings):  # its episodes stay, outside any project
        if ep.get("project") == pid:
            full = episodes.get_episode(settings, ep["id"])
            full["project"] = None
            (episodes_dir(settings) / ep["id"] / "episode.json").write_text(json.dumps(full, indent=2, ensure_ascii=False))
    projects.delete_project(settings, pid)
    return jsonify(ok=True)


@app.post("/api/projects/<pid>/knowledge")
def add_knowledge(pid):
    settings = load_settings()
    if not projects.get_project(settings, pid):
        abort(404)
    added = []
    for f in request.files.getlist("files"):
        try:
            text = text_from_file(f.filename, f.read())
        except Exception as exc:
            return jsonify(error=f"Couldn't read {f.filename}: {exc}"), 400
        if text.strip():
            added.append(projects.add_knowledge(settings, pid, f.filename, text))
    note = (request.form.get("note") or "").strip()
    if note:
        added.append(projects.add_knowledge(settings, pid, request.form.get("note_title") or "Notes", note))
    return jsonify(added=added, knowledge=projects.list_knowledge(settings, pid))


@app.delete("/api/projects/<pid>/knowledge/<name>")
def delete_knowledge(pid, name):
    settings = load_settings()
    projects.remove_knowledge(settings, pid, name)
    return jsonify(knowledge=projects.list_knowledge(settings, pid))


@app.post("/api/episodes/<episode_id>/reveal")
def reveal(episode_id):
    import subprocess
    import sys

    folder = episodes_dir(load_settings()) / episode_id
    if folder.is_dir() and sys.platform == "darwin":
        subprocess.run(["open", str(folder)])
    return jsonify(ok=True, path=str(folder))


@app.delete("/api/episodes/<episode_id>")
def delete_episode(episode_id):
    import shutil

    if episodes.get_episode(load_settings(), episode_id):
        shutil.rmtree(episodes_dir(load_settings()) / episode_id)
    return jsonify(ok=True)


# ---------------------------------------------------------------- videos (Reels, YouTube, square posts)
@app.post("/api/episodes/<episode_id>/videos")
def make_video(episode_id):
    data = request.get_json(force=True) or {}
    try:
        job_id = video.start(episode_id, data.get("format", "reel"), data.get("clip", "best60"), bool(data.get("captions", True)))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(job_id=job_id)


@app.get("/api/videos")
def list_videos():
    return jsonify(videos=video.all_videos())


@app.delete("/api/episodes/<episode_id>/videos/<name>")
def delete_video(episode_id, name):
    if not episodes.get_episode(load_settings(), episode_id):
        abort(404)
    video.delete(episode_id, name)
    return jsonify(ok=True)


@app.post("/api/episodes/<episode_id>/videos/<name>/reveal")
def reveal_video(episode_id, name):
    import subprocess
    import sys

    path = episodes_dir(load_settings()) / episode_id / "videos" / name
    if path.exists() and sys.platform == "darwin":
        subprocess.run(["open", "-R", str(path)])  # Finder, with the video selected
    return jsonify(ok=True, path=str(path))


@app.get("/video/<episode_id>/<name>")
def video_file(episode_id, name):
    if not episodes.get_episode(load_settings(), episode_id):
        abort(404)
    return send_from_directory(episodes_dir(load_settings()) / episode_id / "videos", name, conditional=True)


@app.get("/audio/<episode_id>/<name>")
def audio(episode_id, name):
    if not episodes.get_episode(load_settings(), episode_id):
        abort(404)
    return send_from_directory(episodes_dir(load_settings()) / episode_id, name, conditional=True)
