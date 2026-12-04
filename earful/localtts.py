"""Big local voices that run in their own Python environment: Ava (Persian, fast) and
Chatterbox with Gooya's Persian weights (natural, emotional, voice cloning).

Both are free and run fully on your Mac. They need PyTorch, so each one gets a private
environment under Application Support/Earful/engines, installed the first time you use it."""
from __future__ import annotations

import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import numpy as np
import requests
import soundfile as sf

from .config import DATA_DIR

ENGINES_DIR = DATA_DIR / "engines"
WORKER = Path(__file__).with_name("tts_worker.py")
GOOYA_REPO = "https://huggingface.co/Reza2kn/Gooya-Bozorg-v1.5/resolve/main"
GOOYA_FILES = ["ve.safetensors", "t3_fa.safetensors", "s3gen.safetensors",
               "grapheme_mtl_merged_expanded_v1.json", "mtl_tokenizer.json"]
GOOYA_SAMPLES = {"conversational": "Gooya, conversational", "canonical": "Gooya, calm", "codeswitch": "Gooya, mixed"}

ENGINES = {
    "ava": {
        "name": "Ava", "python": "3.12", "size": "about 1.5 GB",
        "packages": ["https://huggingface.co/xmanii/Ava-82M/resolve/main/ava_tts-0.2.0-py3-none-any.whl"],
    },
    "chatterbox": {
        "name": "Chatterbox Persian", "python": "3.11", "size": "about 5 GB",
        "packages": ["chatterbox-tts==0.1.7", "setuptools<81"],  # setuptools: its watermark library needs pkg_resources
    },
}
VERSION_TAG = "1"  # bump to force a reinstall of the environments


class EngineNotReady(RuntimeError):
    pass


def folder(name: str) -> Path:
    return ENGINES_DIR / name


def python_of(name: str) -> Path:
    return folder(name) / ".venv" / "bin" / "python"


def voices_dir() -> Path:
    return folder("chatterbox") / "voices"


def installed(name: str) -> bool:
    marker = folder(name) / "ready"
    return marker.exists() and marker.read_text().strip() == VERSION_TAG and python_of(name).exists()


# ---------------------------------------------------------------- install state (shown in Settings)
STATUS: dict[str, dict] = {n: {"state": "idle", "message": "", "fraction": 0.0} for n in ENGINES}
_install_locks = {n: threading.Lock() for n in ENGINES}


def status() -> dict:
    out = {}
    for n, spec in ENGINES.items():
        s = dict(STATUS[n])
        if installed(n) and s["state"] != "installing":
            s["state"] = "ready"
        out[n] = {**s, "name": spec["name"], "size": spec["size"]}
    return out


def find_uv() -> str:
    candidates = [shutil.which("uv"), str(Path.home() / ".local/bin/uv"), str(Path.home() / ".cargo/bin/uv"),
                  "/opt/homebrew/bin/uv", "/usr/local/bin/uv"]
    for c in candidates:
        if c and os.access(c, os.X_OK):
            return c
    raise EngineNotReady("Earful couldn't find uv (its Python installer). Run the Earful installer again.")


def _run(cmd: list[str], progress, base: float, span: float, label: str) -> None:
    env = dict(os.environ, PATH=os.environ.get("PATH", "") + ":/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    tail, n = [], 0
    for line in proc.stdout:
        line = line.strip()
        if not line:
            continue
        tail = (tail + [line])[-15:]
        n += 1
        print(f"[{label}] {line}", file=sys.stderr)
        if progress:
            progress(base + span * min(0.95, n / 60), f"{label}: {line[:90]}")
    if proc.wait() != 0:
        raise EngineNotReady(f"{label} failed:\n" + "\n".join(tail[-6:]))


def _download(url: str, dest: Path, progress, base: float, span: float, label: str) -> None:
    if dest.exists():
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    try:
        r = requests.get(url, stream=True, timeout=60)
        r.raise_for_status()
    except requests.RequestException as exc:
        raise EngineNotReady(f"Couldn't download {dest.name}. Check your internet connection and try again. ({exc.__class__.__name__})") from exc
    with r:
        total = int(r.headers.get("content-length", 0)) or 1
        done = 0
        with open(tmp, "wb") as f:
            for block in r.iter_content(1 << 20):
                f.write(block)
                done += len(block)
                if progress:
                    progress(base + span * min(1.0, done / total), f"{label} ({done >> 20} of {total >> 20} MB)…")
    tmp.replace(dest)


def install(name: str, progress=None) -> None:
    """Create the engine's private environment and fetch its model. Safe to call again."""
    spec = ENGINES[name]

    def report(frac: float, msg: str):
        STATUS[name].update(state="installing", fraction=round(frac, 3), message=msg)
        if progress:
            progress(frac, msg)

    with _install_locks[name]:
        if installed(name):
            return
        try:
            report(0.01, f"Setting up {spec['name']} ({spec['size']}, one time)…")
            uv = find_uv()
            d = folder(name)
            d.mkdir(parents=True, exist_ok=True)
            if not python_of(name).exists():
                _run([uv, "venv", "--quiet", "--python", spec["python"], str(d / ".venv")], report, 0.02, 0.05,
                     f"Preparing Python for {spec['name']}")
            _run([uv, "pip", "install", "--python", str(python_of(name)), *spec["packages"]], report, 0.07, 0.5,
                 f"Installing {spec['name']}")
            if name == "chatterbox":
                files = GOOYA_FILES + [f"samples/{s}.wav" for s in GOOYA_SAMPLES]
                for i, f in enumerate(files):
                    _download(f"{GOOYA_REPO}/{f}", d / "model" / f, report, 0.6 + 0.3 * i / len(files),
                              0.3 / len(files), f"Downloading the Persian voice: {f.split('/')[-1]}")
                voices_dir().mkdir(parents=True, exist_ok=True)
                for stem in GOOYA_SAMPLES:
                    target = voices_dir() / f"{stem}.wav"
                    if not target.exists():
                        shutil.copy(d / "model" / "samples" / f"{stem}.wav", target)
            # First run downloads Ava's model / loads Chatterbox: do it now so episodes start fast.
            report(0.92, f"Warming up {spec['name']} (first run downloads its model)…")
            _worker(name).warmup()
            (d / "ready").write_text(VERSION_TAG)
            STATUS[name].update(state="ready", fraction=1.0, message=f"{spec['name']} is ready.")
            if name == "chatterbox" or installed("ava"):
                _make_ava_reference()
        except Exception as exc:
            STATUS[name].update(state="error", message=str(exc))
            raise


def install_in_background(name: str) -> None:
    if STATUS[name]["state"] == "installing" or installed(name):
        return
    STATUS[name].update(state="installing", fraction=0.0, message="Starting…")
    threading.Thread(target=lambda: _safe_install(name), daemon=True).start()


def _safe_install(name: str) -> None:
    try:
        install(name)
    except Exception:
        pass  # the error is in STATUS for the Settings page


# ---------------------------------------------------------------- workers
class _Worker:
    def __init__(self, name: str):
        self.name = name
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()

    def _start(self):
        if self.proc and self.proc.poll() is None:
            return
        python = python_of(self.name)
        if not python.exists():
            raise EngineNotReady(f"{ENGINES[self.name]['name']} isn't installed yet.")
        env = dict(os.environ, PYTORCH_ENABLE_MPS_FALLBACK="1", TOKENIZERS_PARALLELISM="false")
        self.proc = subprocess.Popen(
            [str(python), "-I", str(WORKER), self.name, str(folder(self.name) / "model")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=sys.stderr, text=True, encoding="utf-8", env=env,
        )

    def ask(self, job: dict) -> dict:
        with self.lock:
            self._start()
            self.proc.stdin.write(json.dumps(job, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
            line = self.proc.stdout.readline()
            if not line:
                self.proc = None
                raise RuntimeError(f"{ENGINES[self.name]['name']} stopped unexpectedly. See ~/Library/Logs/Earful.log.")
            reply = json.loads(line)
            if not reply.get("ok"):
                raise RuntimeError(f"{ENGINES[self.name]['name']}: {reply.get('error')}")
            return reply

    def warmup(self):
        self.ask({"warmup": True})

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        self.proc = None


_workers: dict[str, _Worker] = {}
atexit.register(lambda: stop_all())


def _worker(name: str) -> _Worker:
    if name not in _workers:
        _workers[name] = _Worker(name)
    return _workers[name]


def stop_all():
    for w in _workers.values():
        w.stop()


def _to_rate(samples: np.ndarray, sr: int, target: int) -> np.ndarray:
    if samples.ndim > 1:
        samples = samples.mean(axis=1)
    if sr == target or not samples.size:
        return samples.astype(np.float32)
    n = int(round(len(samples) * target / sr))
    return np.interp(np.linspace(0, len(samples) - 1, n), np.arange(len(samples)), samples).astype(np.float32)


def say(name: str, text: str, target_sr: int, speed: float = 1.0, tone: str | None = None, ref: str | None = None) -> np.ndarray:
    if not installed(name):
        raise EngineNotReady(f"{ENGINES[name]['name']} isn't installed yet.")
    with tempfile.TemporaryDirectory() as tmp:
        out = str(Path(tmp) / "line.wav")
        _worker(name).ask({"text": text, "out": out, "speed": speed, "tone": tone, "ref": ref})
        samples, sr = sf.read(out, dtype="float32")
    return _to_rate(samples, sr, target_sr)


# ---------------------------------------------------------------- Chatterbox reference voices
def chatterbox_voices() -> list[tuple[str, str]]:
    """(id, label) for every reference clip Chatterbox can speak with: Gooya's built-in clips first."""
    out = list(GOOYA_SAMPLES.items())
    d = voices_dir()
    if d.exists():
        for wav in sorted(d.glob("*.wav")):
            if wav.stem not in GOOYA_SAMPLES:
                out.append((wav.stem, "Ava's voice" if wav.stem == "ava" else wav.stem.replace("-", " ").replace("_", " ").title()))
    return out


def reference_path(stem: str) -> str:
    path = voices_dir() / f"{stem}.wav"
    if not path.exists():
        raise EngineNotReady("That voice clip is missing. Pick another voice or add the clip again in Settings.")
    return str(path)


def _make_ava_reference() -> None:
    """Give Chatterbox a second, different host: a clip of Ava's voice."""
    target = voices_dir() / "ava.wav"
    if target.exists() or not installed("ava"):
        return
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        text = "سلام! خیلی خوشحالم که امروز با شما هستم. بیایید با هم درباره‌ی یک موضوع جالب صحبت کنیم."
        samples = say("ava", text, 24_000)
        sf.write(str(target), samples, 24_000, subtype="PCM_16")
    except Exception as exc:  # optional extra; never block an install
        print(f"Couldn't make Ava's reference clip: {exc}", file=sys.stderr)


def save_clip(name: str, data: bytes) -> str:
    """Save your own 5–15 second clip as a Chatterbox voice. Returns its voice id."""
    import io
    import re

    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-").lower()[:40] or "my-voice"
    if stem in GOOYA_SAMPLES or stem == "ava":
        stem = f"my-{stem}"
    try:
        samples, sr = sf.read(io.BytesIO(data), dtype="float32")
    except Exception:  # e.g. an .m4a voice memo: let macOS convert it
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / "clip", Path(tmp) / "clip.wav"
            src.write_bytes(data)
            if not shutil.which("afconvert") or subprocess.run(
                    ["afconvert", "-f", "WAVE", "-d", "LEI16", str(src), str(dst)], capture_output=True).returncode:
                raise ValueError("Earful couldn't read that file. Use a WAV, MP3, M4A or FLAC recording.")
            samples, sr = sf.read(str(dst), dtype="float32")
    samples = _to_rate(samples, sr, 24_000)
    if len(samples) < 3 * 24_000:
        raise ValueError("The clip is too short. Use 5 to 15 seconds of clear speech.")
    samples = samples[: 20 * 24_000]
    voices_dir().mkdir(parents=True, exist_ok=True)
    sf.write(str(voices_dir() / f"{stem}.wav"), samples, 24_000, subtype="PCM_16")
    return stem


def delete_clip(stem: str) -> None:
    if stem in GOOYA_SAMPLES:
        raise ValueError("The built-in voices can't be removed.")
    (voices_dir() / f"{stem}.wav").unlink(missing_ok=True)
