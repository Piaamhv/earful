"""The local web server behind Earful's window. Listens on 127.0.0.1 only."""
from __future__ import annotations

import secrets

from flask import Flask, abort, jsonify, request, send_from_directory

from . import __version__, episodes, keys, localtts, projects, voices
from .config import PROVIDER_PRESETS, episodes_dir, key_slot, load_settings, save_settings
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
    if request.path.startswith(("/audio/", "/preview/")) and request.args.get("t") != TOKEN:
        abort(403)


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


def public_settings(s: dict) -> dict:
    out = {k: v for k, v in s.items() if k not in ("api_keys", "azure_key")}  # secrets never go to the page
    hints = keys.hints(s)  # only "…abcd" (last 4 characters) per saved key
    out["key_hints"] = hints
    out["has_key"] = {slot: bool(h) for slot, h in hints.items()}
    out["has_azure_key"] = bool(hints.get(keys.AZURE))
    out["has_gemini_key"] = bool(hints.get("gemini"))
    return out


@app.get("/api/bootstrap")
def bootstrap():
    s = load_settings()
    return jsonify(
        settings=public_settings(s),
        providers=PROVIDER_PRESETS,
        styles=BUILTIN_STYLES + s.get("custom_styles", []),
        projects=projects.list_projects(s),
        kokoro_ready=voices.kokoro_ready(),
        version=__version__,
    )


@app.post("/api/settings")
def update_settings():
    s = load_settings()
    data = request.get_json(force=True)
    for field in ("provider", "base_url", "model", "temperature", "episodes_dir", "custom_styles", "last", "playback_rate", "azure_region"):
        if field in data:
            s[field] = data[field]
    # A key typed in a field is added at the end of that service's list (see /api/keys for the rest).
    if (data.get("azure_key") or "").strip():
        keys.add_key(s, keys.AZURE, data["azure_key"])
    if (data.get("api_key") or "").strip():
        keys.add_key(s, key_slot(s["provider"]), data["api_key"])
    if (data.get("gemini_key") or "").strip():  # the Gemini key for voices (same list the AI writer uses)
        keys.add_key(s, "gemini", data["gemini_key"])
    save_settings(s)
    return jsonify(settings=public_settings(s), styles=BUILTIN_STYLES + s.get("custom_styles", []))


@app.post("/api/keys/<slot>")
def edit_keys(slot):
    """Add, remove or reorder a service's keys. Key 1 is always tried first; the next only when it fails."""
    if slot not in PROVIDER_PRESETS and slot != keys.AZURE:
        abort(404)
    s = load_settings()
    data = request.get_json(force=True) or {}
    action, index = data.get("action"), int(data.get("index", -1))
    if action == "add" and (data.get("key") or "").strip():
        keys.add_key(s, slot, data["key"])
    elif action == "replace" and (data.get("key") or "").strip():
        keys.replace_key(s, slot, index, data["key"])
    elif action == "remove":
        keys.remove_key(s, slot, index)
    elif action == "up":
        keys.move_up(s, slot, index)
    else:
        return jsonify(error="Unknown action"), 400
    save_settings(s)
    return jsonify(settings=public_settings(s))


def _test_each(slot: str, attempt) -> dict:
    """Try every saved key on its own, so the app can show which ones work."""
    found = keys.keys_for(load_settings(), slot)
    results = []
    for i, key in enumerate(found or [""]):
        try:
            results.append({"key": i + 1, "hint": keys.hint(key) if key else "", "ok": True, "detail": attempt(key)})
        except Exception as exc:
            results.append({"key": i + 1, "hint": keys.hint(key) if key else "", "ok": False, "error": str(exc)})
    ok = any(r["ok"] for r in results)
    first_error = next((r["error"] for r in results if not r["ok"]), "")
    return dict(ok=ok, results=results, error="" if ok else first_error,
                reply=next((r["detail"] for r in results if r["ok"]), ""))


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


@app.post("/api/test-llm")
def test_llm():
    s = load_settings()

    def attempt(key):
        one = dict(s, api_keys={**(s.get("api_keys") or {}), key_slot(s["provider"]): [key] if key else []})
        return LLM(one).chat("You are terse.", "Say: Earful is connected.", max_tokens=20).strip()

    return jsonify(_test_each(key_slot(s.get("provider", "")), attempt))


@app.post("/api/test-azure")
def test_azure():
    def attempt(key):
        samples = voices.azure_say("سلام! صدای من را می‌شنوید؟", "fa-IR-DilaraNeural", only_key=key)
        return f"{len(samples) / voices.SAMPLE_RATE:.1f} s"

    return jsonify(_test_each(keys.AZURE, attempt))


@app.post("/api/test-gemini-voice")
def test_gemini_voice():
    from . import gemini_tts

    def attempt(key):
        samples = gemini_tts.say("سلام! صدای من را می‌شنوید؟", "Sulafat", voices.SAMPLE_RATE, tone="excited",
                                 language="Persian", only_key=key)
        return f"{len(samples) / voices.SAMPLE_RATE:.1f} s"

    return jsonify(_test_each("gemini", attempt))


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

        samples = voices.speak(text, data["voice"], float(data.get("speed", 1.0)), "excited" if data["voice"].startswith("gemini:") else None,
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


@app.get("/audio/<episode_id>/<name>")
def audio(episode_id, name):
    if not episodes.get_episode(load_settings(), episode_id):
        abort(404)
    return send_from_directory(episodes_dir(load_settings()) / episode_id, name, conditional=True)
