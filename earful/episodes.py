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

from . import costs, jobctl, music, online_voices, voices
from .config import episodes_dir, load_settings
from .llm import LLM
from .writer import write_script

TURN_PAUSE = 0.35  # seconds of silence between speakers (adjusted per line below)

# How each tone is delivered: speaking-speed factor, loudness, extra pause before the line.
# Small changes on purpose: enough to hear energy and calm, not enough to sound odd.
TONE_DELIVERY = {
    "neutral": (1.00, 0.86, 0.00),
    "excited": (1.07, 0.95, -0.08),
    "surprised": (1.05, 0.93, 0.00),
    "amused": (1.04, 0.90, -0.05),
    "curious": (1.02, 0.86, 0.00),
    "warm": (0.98, 0.84, 0.05),
    "thoughtful": (0.94, 0.80, 0.20),
    "serious": (0.95, 0.84, 0.10),
}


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


def render_audio(script: dict, req: dict, folder: Path, progress, on_audio=None) -> Path:
    hosts = {"A": req["hosts"][0], "B": req["hosts"][-1]}
    speed = float(req.get("speed", 1.0))
    lines = script["lines"]
    wav_path = folder / "episode.wav"
    times = []  # when each line starts, so the transcript can follow along
    style = music.resolve(req)  # the mood, e.g. "cinematic" (Auto picks one that fits the show's style)
    script["music_mood"] = style
    use = req.get("music_use") or "both"  # "background", "breaks" or "both"
    breaks_on = bool(style) and use in ("breaks", "both")
    if breaks_on and not any(l.get("break_before") for l in lines):
        # The writer placed no breaks: put one at each change of topic.
        for prev, line in zip(lines, lines[1:]):
            if line.get("section") is not None and line.get("section") != prev.get("section"):
                line["break_before"] = True
    try:
        windows = _record(lines, hosts, speed, wav_path, times, progress, music.BREAK_SEC.get(style, 5.0) if breaks_on else 0,
                          language=req.get("language"), on_audio=on_audio)
        if style:
            progress(0.97, f"Composing {music.MOODS[style]['label'].lower()} music for this episode…")
            voice, sr = sf.read(wav_path, dtype="float32")
            mixed, offset = music.mix(voice, style, sr, bed=use in ("background", "both"), breaks=windows,
                                      seed=music.seed_for(script.get("title", "") + req.get("topic", "")))
            sf.write(wav_path, mixed, sr, subtype="PCM_16")
            times = [round(t + offset, 2) for t in times]
    except BaseException:
        wav_path.unlink(missing_ok=True)  # never leave a half-recorded episode behind
        raise
    script["times"] = times
    progress(0.98, "Saving the audio file…")
    return encode(wav_path)


def _pause_before(line: dict, prev: dict | None) -> float:
    """Natural gaps: quick for short reactions, longer at a new section or a thoughtful line."""
    if prev is None:
        return 0.0
    pause = TURN_PAUSE if line["speaker"] != prev["speaker"] else 0.25
    if len(line["text"].split()) <= 5:
        pause -= 0.12  # "Right!", "Wait, really?" come in fast
    if line.get("section") is not None and line.get("section") != prev.get("section"):
        pause += 0.6  # a breath between topics
    pause += TONE_DELIVERY.get(line.get("tone", "neutral"), TONE_DELIVERY["neutral"])[2]
    return max(0.12, pause)


def _record(lines, hosts, speed, wav_path, times, progress, break_sec: float = 0, language: str | None = None,
            on_audio=None) -> list[tuple[float, float]]:
    """Record every line into one WAV. Returns the music-break windows (start, end) in seconds.
    on_audio(samples) receives the audio as it's made, so you can listen before the episode is finished."""
    def write(samples):
        out.write(samples)
        if on_audio:
            on_audio(samples)

    pos, prev, windows = 0, None, []
    with sf.SoundFile(wav_path, "w", samplerate=voices.SAMPLE_RATE, channels=1, subtype="PCM_16") as out:
        for i, line in enumerate(lines):
            if break_sec and prev is not None and line.get("break_before"):
                start = pos / voices.SAMPLE_RATE + 0.3
                gap = np.zeros(int((break_sec + 0.6) * voices.SAMPLE_RATE), dtype=np.float32)
                windows.append((round(start, 2), round(start + break_sec, 2)))
            else:
                gap = np.zeros(int(_pause_before(line, prev) * voices.SAMPLE_RATE), dtype=np.float32)
            write(gap)
            pos += len(gap)
            times.append(round(pos / voices.SAMPLE_RATE, 2))
            progress(0.47 + 0.5 * i / len(lines), f"Recording line {i + 1} of {len(lines)} ({hosts[line['speaker']]['name']})…")
            jobctl.check()
            tone = line.get("tone", "neutral")
            pace, loud, _ = TONE_DELIVERY.get(tone, TONE_DELIVERY["neutral"])
            voice_id = hosts[line["speaker"]]["voice"]
            if voices.takes_tone(voice_id):  # Gemini, Azure and Chatterbox act out the tone themselves
                samples = voices.speak(line["text"], voice_id, speed, tone, language)
            else:
                samples = voices.speak(line["text"], voice_id, speed * pace)
            peak = float(np.max(np.abs(samples))) if samples.size else 0
            if peak > 0:
                samples = samples * (loud / peak)  # even loudness, with a little life per tone
            write(samples)
            pos += len(samples)
            prev = line
        out.write(np.zeros(int(0.5 * voices.SAMPLE_RATE), dtype=np.float32))
    return windows


def transcript_md(script: dict, req: dict) -> str:
    names = {"A": req["hosts"][0]["name"], "B": req["hosts"][-1]["name"]}
    body = "\n\n".join(f"**{names[l['speaker']]}:** {l['text']}" for l in script["lines"])
    return f"# {script['title']}\n\n_{script.get('summary', '')}_\n\n{body}\n"


def save_episode(folder: Path, script: dict, req: dict, audio: Path | None, seconds: float, costs_runs: list | None = None) -> dict:
    meta = {
        "id": folder.name,
        "title": script["title"],
        "summary": script.get("summary", ""),
        "created": datetime.now().isoformat(timespec="seconds"),
        "topic": req.get("topic", ""),
        "style": req.get("style_name", ""),
        "style_instructions": req.get("style_instructions", ""),
        "hosts": req["hosts"],
        "minutes_target": req["minutes"],
        "language": req.get("language", "English"),
        "music": req.get("music") or "off",
        "music_use": req.get("music_use") or "both",
        "music_mood": script.get("music_mood"),
        "project": req.get("project_id") or None,
        "audio": audio.name if audio else None,
        "duration_sec": round(seconds),
        "lines": script["lines"],
        "times": script.get("times"),
        "outline": script.get("outline"),
        "costs": costs_runs or [],  # what making it cost (see costs.py); videos add their own runs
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


def add_cost(folder: Path, run: dict) -> None:
    """Add a cost record (e.g. a video's AI pick) to an existing episode."""
    path = folder / "episode.json"
    meta = json.loads(path.read_text())
    meta.setdefault("costs", []).append(run)
    path.write_text(json.dumps(meta, indent=2, ensure_ascii=False))


def busy() -> bool:
    return any(not j["done"] for j in JOBS.values())


# ---------------------------------------------------------------- background jobs

JOBS: dict[str, dict] = {}
_WORK = threading.Lock()  # one episode at a time; the next one waits its turn


Cancelled = jobctl.Cancelled
RUNNING: dict = {"id": None}  # the episode being made right now (the others wait their turn)


def start_job(req: dict, source_text: str, revoice_of: str | None = None) -> str:
    job_id = uuid.uuid4().hex[:10]
    title = req.get("title") or (req.get("topic") or "New episode")[:80]
    JOBS[job_id] = {"id": job_id, "title": title, "progress": 0.0, "message": "Starting…", "done": False, "error": None,
                    "episode": None, "cancel": False, "started": time.time(), "recorded_sec": 0.0, "_audio": []}
    threading.Thread(target=_run_job, args=(job_id, req, source_text, revoice_of), daemon=True).start()
    return job_id


def _run_job(job_id: str, req: dict, source_text: str, revoice_of: str | None) -> None:
    job = JOBS[job_id]

    def progress(fraction: float, message: str) -> None:
        if job["cancel"]:
            raise Cancelled()
        job["progress"], job["message"], job["_base"] = round(fraction, 3), message, message

    def detail(text: str) -> None:  # what a slow voice is doing, shown under the current step
        job["message"] = f"{job.get('_base', '')} {text}".strip()

    try:
        if not _WORK.acquire(blocking=False):
            progress(0.0, "Waiting for the episode before it to finish…")
            while not _WORK.acquire(timeout=0.5):
                progress(0.0, "Waiting for the episode before it to finish…")
    except Cancelled:
        job["error"], job["done"] = "Cancelled.", True
        return
    RUNNING["id"] = job_id
    jobctl.start(detail)
    costs.begin()
    if job["cancel"]:  # cancelled while it was waiting for the lock
        jobctl.cancel()
    try:
        settings = load_settings()
        voices.ensure_ready([h["voice"] for h in req["hosts"]], lambda f, m: progress(0.01, m))
        if revoice_of:  # re-record an edited script, no LLM needed
            old = get_episode(settings, revoice_of) or {}
            script = {"title": old.get("title", "Episode"), "summary": old.get("summary", ""), "outline": old.get("outline"), "lines": req["lines"]}
            job["title"] = script["title"]
        else:
            script = write_script(LLM(settings), req, source_text, progress)
            job["title"] = script["title"]
        stamp = datetime.now().strftime("%Y-%m-%d-%H%M")
        base = episodes_dir(settings) / f"{stamp}-{slugify(script['title'])}"
        folder, n = base, 2
        while folder.exists():
            folder, n = base.with_name(f"{base.name}-{n}"), n + 1
        folder.mkdir(parents=True)
        ACTIVE.add(folder.name)
        try:
            save_episode(folder, script, req, None, 0)  # keep the script even if recording fails
            def keep(samples):  # what's recorded so far, for "Listen so far"
                job["_audio"].append((np.clip(samples, -1, 1) * 32767).astype("<i2"))
                job["recorded_sec"] = round(job["recorded_sec"] + len(samples) / voices.SAMPLE_RATE, 1)

            audio = render_audio(script, req, folder, progress, on_audio=keep)
            seconds = _duration(audio)
            run = costs.summarize(costs.end(), "Re-recorded (voices only)" if revoice_of else "Made the episode")
            local = sorted({voices.voice_label(h["voice"]) for h in req["hosts"] if not online_voices.is_online(h["voice"])})
            for name in local:  # voices on your Mac: free, shown so the breakdown is complete
                run["lines"].append({"kind": "voice", "service": name, "model": "", "calls": 0, "in": 0, "out": 0, "chars": 0,
                                     "seconds": 0, "usd": 0.0, "unknown": False, "local": True})
            job["episode"] = save_episode(folder, script, req, audio, seconds, costs_runs=[run])
        finally:
            ACTIVE.discard(folder.name)
        job["progress"], job["message"] = 1.0, "Done! Your episode is ready."
    except Cancelled:
        job["error"] = "Cancelled."
    except Exception as exc:  # show the reason in the app
        traceback.print_exc()
        job["error"] = str(exc) or exc.__class__.__name__
    finally:
        costs.end()
        jobctl.finish()
        RUNNING["id"] = None
        _WORK.release()
        job["_audio"] = []  # free the memory; the finished episode has the real file
        job["done"] = True


def preview_wav(job_id: str) -> bytes | None:
    """The audio recorded so far for an episode still being made (voices only; music is added at the end)."""
    import io

    job = JOBS.get(job_id)
    chunks = list(job.get("_audio") or []) if job else []
    if not chunks:
        return None
    buf = io.BytesIO()
    sf.write(buf, np.concatenate(chunks), voices.SAMPLE_RATE, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def public_job(job: dict) -> dict:
    return {k: v for k, v in job.items() if k != "cancel" and not k.startswith("_")}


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
