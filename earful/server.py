"""The local web server behind Earful's window. Listens on 127.0.0.1 only."""
from __future__ import annotations

import secrets

from flask import Flask, abort, jsonify, request, send_from_directory

from . import episodes, voices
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
    if request.path.startswith("/api/") and request.headers.get("X-Earful-Token") != TOKEN:
        abort(403)
    if request.path.startswith("/audio/") and request.args.get("t") != TOKEN:
        abort(403)


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


def public_settings(s: dict) -> dict:
    keys = s.get("api_keys") or {}
    out = {k: v for k, v in s.items() if k != "api_keys"}
    out["has_key"] = {p: bool(k) for p, k in keys.items()}
    return out


@app.get("/api/bootstrap")
def bootstrap():
    s = load_settings()
    return jsonify(
        settings=public_settings(s),
        providers=PROVIDER_PRESETS,
        styles=BUILTIN_STYLES + s.get("custom_styles", []),
        engines={"kokoro": True, "macos": voices.macos_available()},
        kokoro_ready=voices.kokoro_ready(),
    )


@app.post("/api/settings")
def update_settings():
    s = load_settings()
    data = request.get_json(force=True)
    for field in ("provider", "base_url", "model", "temperature", "voice_engine", "episodes_dir", "custom_styles", "last", "playback_rate"):
        if field in data:
            s[field] = data[field]
    if data.get("api_key") is not None:  # only sent when you type a new one
        s.setdefault("api_keys", {})[s["provider"]] = data["api_key"].strip()
    save_settings(s)
    return jsonify(settings=public_settings(s), styles=BUILTIN_STYLES + s.get("custom_styles", []))


@app.post("/api/test-llm")
def test_llm():
    try:
        reply = LLM(load_settings()).chat("You are terse.", "Say: Earful is connected.", max_tokens=20)
        return jsonify(ok=True, reply=reply.strip())
    except (LLMError, Exception) as exc:
        return jsonify(ok=False, error=str(exc))


@app.get("/api/voices")
def list_voices():
    engine = request.args.get("engine") or load_settings().get("voice_engine", "kokoro")
    return jsonify(voices=voices.list_voices(engine))


@app.post("/api/preview-voice")
def preview_voice():
    data = request.get_json(force=True)
    engine = load_settings().get("voice_engine", "kokoro")
    name = data.get("name") or "your host"
    text = data.get("text") or f"Hi, I'm {name}. Welcome to Earful."
    try:
        import io

        import soundfile as sf

        samples = voices.speak(engine, text, data["voice"], float(data.get("speed", 1.0)))
        buf = io.BytesIO()
        sf.write(buf, samples, voices.SAMPLE_RATE, format="WAV")
        return buf.getvalue(), 200, {"Content-Type": "audio/wav"}
    except Exception as exc:
        return jsonify(error=str(exc)), 500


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
    if not req.get("topic") and not sources:
        return jsonify(error="Tell Earful what the episode is about, or add some material."), 400
    return jsonify(job=episodes.start_job(req, combine(sources)))


@app.post("/api/revoice/<episode_id>")
def revoice(episode_id):
    data = request.get_json(force=True)
    old = episodes.get_episode(load_settings(), episode_id)
    if not old:
        abort(404)
    req = {"topic": old.get("topic", ""), "style_name": old.get("style", ""), "minutes": old.get("minutes_target", 10),
           "hosts": data.get("hosts") or old["hosts"], "lines": data["lines"], "speed": data.get("speed", 1.0)}
    return jsonify(job=episodes.start_job(req, "", revoice_of=episode_id))


@app.get("/api/jobs/<job_id>")
def job_status(job_id):
    job = episodes.JOBS.get(job_id)
    if not job:
        abort(404)
    return jsonify({k: v for k, v in job.items() if k != "cancel"})


@app.post("/api/jobs/<job_id>/cancel")
def job_cancel(job_id):
    if job_id in episodes.JOBS:
        episodes.JOBS[job_id]["cancel"] = True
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


@app.get("/audio/<episode_id>/<name>")
def audio(episode_id, name):
    if not episodes.get_episode(load_settings(), episode_id):
        abort(404)
    return send_from_directory(episodes_dir(load_settings()) / episode_id, name, conditional=True)
