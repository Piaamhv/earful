"""Makes an episode from start to finish, and keeps the episode library."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
import time
import traceback
import uuid
from datetime import datetime
from pathlib import Path

import numpy as np
import soundfile as sf

from . import voices
from .config import episodes_dir, load_settings
from .llm import LLM
from .writer import write_script

TURN_PAUSE = 0.35  # seconds of silence between speakers


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "episode"


AUDIO_NAMES = ("episode.mp3", "episode.m4a", "episode.wav")


def encode(wav: Path) -> Path:
    """WAV → MP3 (ffmpeg) or M4A (macOS afconvert). Never loses the episode: if
    compressing fails for any reason, the WAV is kept and used as-is."""
    attempts = []
    if shutil.which("ffmpeg"):
        attempts.append((wav.with_suffix(".mp3"), ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-codec:a", "libmp3lame", "-q:a", "3"]))
    if shutil.which("afconvert"):
        # Voices are 24 kHz mono: AAC can't do 128 kbps at that rate, so use 64 kbps,
        # and as a last resort let afconvert pick the bitrate itself.
        m4a = wav.with_suffix(".m4a")
        attempts.append((m4a, ["afconvert", "-f", "m4af", "-d", "aac", "-b", "64000", str(wav)]))
        attempts.append((m4a, ["afconvert", "-f", "m4af", "-d", "aac", str(wav)]))
    for out, cmd in attempts:
        try:
            subprocess.run(cmd + [str(out)], check=True, capture_output=True, timeout=600)
            if out.exists() and out.stat().st_size > 1000:
                wav.unlink()
                return out
        except Exception as exc:
            print(f"(Compressing audio with {cmd[0]} failed: {exc}; trying the next way.)")
        out.unlink(missing_ok=True)
    return wav


def render_audio(script: dict, req: dict, engine: str, folder: Path, progress) -> Path:
    hosts = {"A": req["hosts"][0], "B": req["hosts"][-1]}
    speed = float(req.get("speed", 1.0))
    lines = script["lines"]
    pause = np.zeros(int(TURN_PAUSE * voices.SAMPLE_RATE), dtype=np.float32)
    wav_path = folder / "episode.wav"
    times = []  # when each line starts, so the transcript can follow along
    try:
        _record(lines, hosts, engine, speed, pause, wav_path, times, progress)
    except BaseException:
        wav_path.unlink(missing_ok=True)  # never leave a half-recorded episode behind
        raise
    script["times"] = times
    progress(0.98, "Saving the audio file…")
    return encode(wav_path)


def _record(lines, hosts, engine, speed, pause, wav_path, times, progress) -> None:
    pos = 0
    with sf.SoundFile(wav_path, "w", samplerate=voices.SAMPLE_RATE, channels=1, subtype="PCM_16") as out:
        for i, line in enumerate(lines):
            times.append(round(pos / voices.SAMPLE_RATE, 2))
            progress(0.47 + 0.5 * i / len(lines), f"Recording line {i + 1} of {len(lines)} ({hosts[line['speaker']]['name']})…")
            samples = voices.speak(engine, line["text"], hosts[line["speaker"]]["voice"], speed)
            peak = float(np.max(np.abs(samples))) if samples.size else 0
            if peak > 0:
                samples = samples * (0.89 / peak)  # even loudness across lines
            out.write(samples)
            out.write(pause)
            pos += len(samples) + len(pause)


def transcript_md(script: dict, req: dict) -> str:
    names = {"A": req["hosts"][0]["name"], "B": req["hosts"][-1]["name"]}
    body = "\n\n".join(f"**{names[l['speaker']]}:** {l['text']}" for l in script["lines"])
    return f"# {script['title']}\n\n_{script.get('summary', '')}_\n\n{body}\n"


def save_episode(folder: Path, script: dict, req: dict, audio: Path | None, seconds: float) -> dict:
    meta = {
        "id": folder.name,
        "title": script["title"],
        "summary": script.get("summary", ""),
        "created": datetime.now().isoformat(timespec="seconds"),
        "topic": req.get("topic", ""),
        "style": req.get("style_name", ""),
        "hosts": req["hosts"],
        "minutes_target": req["minutes"],
        "audio": audio.name if audio else None,
        "duration_sec": round(seconds),
        "lines": script["lines"],
        "times": script.get("times"),
        "outline": script.get("outline"),
    }
    (folder / "episode.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    (folder / "transcript.md").write_text(transcript_md(script, req))
    return meta


ACTIVE: set[str] = set()  # episode folders still being recorded right now


def _repair(folder: Path, meta: dict) -> dict:
    """If the audio file is there but the episode doesn't point at it (for example the
    app was closed during the last step), link it up so it shows and plays."""
    if folder.name in ACTIVE:
        return meta
    if meta.get("audio") and (folder / meta["audio"]).exists():
        return meta
    for name in AUDIO_NAMES:
        path = folder / name
        if path.exists() and path.stat().st_size > 1000:
            try:
                seconds = _duration(path)
            except Exception:
                seconds = 0
            meta["audio"], meta["duration_sec"] = name, round(seconds)
            try:
                (folder / "episode.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
            except OSError:
                pass
            break
    return meta


def list_episodes(settings: dict) -> list[dict]:
    items = []
    for f in episodes_dir(settings).glob("*/episode.json"):
        try:
            meta = _repair(f.parent, json.loads(f.read_text()))
        except (OSError, json.JSONDecodeError):
            continue
        meta.pop("outline", None)
        meta.pop("lines", None)
        meta.pop("times", None)
        items.append(meta)
    return sorted(items, key=lambda m: m.get("created", ""), reverse=True)


def get_episode(settings: dict, episode_id: str) -> dict | None:
    if not re.fullmatch(r"[\w\-]+", episode_id):
        return None
    f = episodes_dir(settings) / episode_id / "episode.json"
    if not f.exists():
        return None
    try:
        return _repair(f.parent, json.loads(f.read_text()))
    except (OSError, json.JSONDecodeError):
        return None


def busy() -> bool:
    return any(not j["done"] for j in JOBS.values())


# ---------------------------------------------------------------- background jobs

JOBS: dict[str, dict] = {}


class Cancelled(Exception):
    pass


def start_job(req: dict, source_text: str, revoice_of: str | None = None) -> str:
    job_id = uuid.uuid4().hex[:10]
    JOBS[job_id] = {"id": job_id, "progress": 0.0, "message": "Starting…", "done": False, "error": None, "episode": None, "cancel": False}
    threading.Thread(target=_run_job, args=(job_id, req, source_text, revoice_of), daemon=True).start()
    return job_id


def _run_job(job_id: str, req: dict, source_text: str, revoice_of: str | None) -> None:
    job = JOBS[job_id]

    def progress(fraction: float, message: str) -> None:
        if job["cancel"]:
            raise Cancelled()
        job["progress"], job["message"] = round(fraction, 3), message

    try:
        settings = load_settings()
        engine = settings.get("voice_engine", "kokoro")
        if engine == "kokoro" and not voices.kokoro_ready():
            voices.download_kokoro(lambda f, m: progress(0.01, m))
        if revoice_of:  # re-record an edited script, no LLM needed
            old = get_episode(settings, revoice_of) or {}
            script = {"title": old.get("title", "Episode"), "summary": old.get("summary", ""), "outline": old.get("outline"), "lines": req["lines"]}
        else:
            script = write_script(LLM(settings), req, source_text, progress)
        stamp = datetime.now().strftime("%Y-%m-%d-%H%M")
        base = episodes_dir(settings) / f"{stamp}-{slugify(script['title'])}"
        folder, n = base, 2
        while folder.exists():
            folder, n = base.with_name(f"{base.name}-{n}"), n + 1
        folder.mkdir(parents=True)
        ACTIVE.add(folder.name)
        try:
            save_episode(folder, script, req, None, 0)  # keep the script even if recording fails
            audio = render_audio(script, req, engine, folder, progress)
            seconds = _duration(audio)
            job["episode"] = save_episode(folder, script, req, audio, seconds)
        finally:
            ACTIVE.discard(folder.name)
        job["progress"], job["message"] = 1.0, "Done! Your episode is ready."
    except Cancelled:
        job["error"] = "Cancelled."
    except Exception as exc:  # show the reason in the app
        traceback.print_exc()
        job["error"] = str(exc) or exc.__class__.__name__
    finally:
        job["done"] = True


def _duration(path: Path) -> float:
    try:
        return sf.info(path).duration
    except Exception:
        pass
    if shutil.which("ffprobe"):
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout
        try:
            return float(out.strip())
        except ValueError:
            pass
    if shutil.which("afinfo"):
        m = re.search(r"estimated duration: ([\d.]+)", subprocess.run(["afinfo", str(path)], capture_output=True, text=True).stdout)
        if m:
            return float(m.group(1))
    return 0.0


def wait_for(job_id: str, poll: float = 0.5) -> dict:
    while not JOBS[job_id]["done"]:
        time.sleep(poll)
    return JOBS[job_id]
