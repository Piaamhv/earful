"""Speech worker for Earful's big local voices (Ava and Chatterbox).

Each engine lives in its own Python environment, so its heavy libraries (PyTorch and friends)
never clash with Earful's own. Earful starts this script with that environment's Python and talks
to it one JSON line at a time:  {"text", "out", "speed", "tone", "ref"}  ->  {"ok": true} or {"ok": false, "error"}.
Only the standard library, numpy and soundfile are imported up front."""
from __future__ import annotations

import json
import os
import sys
import traceback

ENGINE = sys.argv[1]
MODEL_DIR = sys.argv[2] if len(sys.argv) > 2 else ""

# Keep stdin/stdout for our own requests and replies. Libraries that print go to the log, and a
# library that tries to read input (a prompt) gets "nothing" instead of eating our requests and hanging.
_reply = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8")
_requests = os.fdopen(os.dup(0), "r", encoding="utf-8")
os.dup2(2, 1)
sys.stdout = sys.stderr
_null = os.open(os.devnull, os.O_RDONLY)
os.dup2(_null, 0)
sys.stdin = open(os.devnull, encoding="utf-8")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

# Tone -> (exaggeration, cfg_weight) for Chatterbox: more exaggeration = livelier, more emotional delivery.
CHATTERBOX_TONE = {
    "neutral": (0.5, 0.5), "excited": (0.75, 0.35), "surprised": (0.7, 0.4), "amused": (0.62, 0.45),
    "curious": (0.55, 0.5), "warm": (0.5, 0.5), "thoughtful": (0.38, 0.55), "serious": (0.35, 0.55),
}


def pick_device() -> str:
    import torch

    if torch.backends.mps.is_available():
        return "mps"
    return "cuda" if torch.cuda.is_available() else "cpu"


class AvaEngine:
    def __init__(self):
        from ava_tts import Ava

        self.tts = Ava()  # downloads the model on first use (~330 MB)

    def say(self, job: dict):
        gen = self.tts.generate(job["text"], speed=max(0.5, float(job.get("speed", 1.0))))
        return np.asarray(gen.audio, dtype=np.float32), int(gen.sample_rate)


class ChatterboxEngine:
    """Chatterbox with Gooya's Persian weights (Reza2kn/Gooya-Bozorg-v1.5)."""

    def __init__(self, folder: str):
        self.folder = folder
        self.device = pick_device()
        try:
            self.model = self._load(self.device)
        except Exception:
            if self.device == "cpu":
                raise
            traceback.print_exc()
            self.device = "cpu"
            self.model = self._load("cpu")

    def _load(self, device: str):
        from pathlib import Path

        import torch
        from safetensors.torch import load_file

        from chatterbox.models.s3gen import S3Gen
        from chatterbox.models.t3 import T3
        from chatterbox.models.t3.modules.t3_config import T3Config
        from chatterbox.models.tokenizers import MTLTokenizer
        from chatterbox.models.voice_encoder import VoiceEncoder
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS

        d = Path(self.folder)
        ve = VoiceEncoder()
        ve.load_state_dict(load_file(str(d / "ve.safetensors"), device="cpu"))
        ve.to(device).eval()

        t3_state = load_file(str(d / "t3_fa.safetensors"), device="cpu")
        if "model" in t3_state:
            t3_state = t3_state["model"][0]
        rows = t3_state["text_emb.weight"].shape[0] if "text_emb.weight" in t3_state else 2454

        class PersianConfig(T3Config):  # same network as the multilingual model, Persian vocabulary
            @property
            def is_multilingual(self):
                return True

        t3 = T3(PersianConfig(text_tokens_dict_size=rows))
        t3.load_state_dict(t3_state)
        t3.to(device).eval()

        s3gen = S3Gen()
        missing, unexpected = s3gen.load_state_dict(load_file(str(d / "s3gen.safetensors"), device="cpu"), strict=False)
        bad = [k for k in missing if not k.startswith("tokenizer.window")] + list(unexpected)
        if bad:
            raise RuntimeError(f"The Persian voice files don't match this Chatterbox version ({bad[:3]}…)")
        s3gen.to(device).eval()

        tokenizer = None
        for name in ("grapheme_mtl_merged_expanded_v1.json", "mtl_tokenizer.json"):
            if (d / name).exists():
                candidate = MTLTokenizer(str(d / name))
                if candidate.tokenizer.get_vocab_size() <= rows:
                    tokenizer = candidate
                    break
        if tokenizer is None:
            raise RuntimeError("The Persian voice's tokenizer file is missing.")
        import perth

        if getattr(perth, "PerthImplicitWatermarker", None) is None:  # its import needs pkg_resources
            perth.PerthImplicitWatermarker = perth.DummyWatermarker
        torch.manual_seed(4200)
        return ChatterboxMultilingualTTS(t3, s3gen, ve, tokenizer, device)

    def say(self, job: dict):
        exaggeration, cfg = CHATTERBOX_TONE.get(job.get("tone") or "neutral", CHATTERBOX_TONE["neutral"])
        wav = self.model.generate(job["text"], language_id=None, audio_prompt_path=job["ref"],
                                  exaggeration=exaggeration, cfg_weight=cfg)
        audio = wav.squeeze(0).detach().cpu().numpy().astype(np.float32)
        return audio, int(self.model.sr)


def main():
    engine = None
    for raw in _requests:
        raw = raw.strip()
        if not raw:
            continue
        try:
            job = json.loads(raw)
            if engine is None:
                print("[earful] loading the voice model…", file=sys.stderr, flush=True)
                engine = AvaEngine() if ENGINE == "ava" else ChatterboxEngine(MODEL_DIR)
                print("[earful] voice model loaded", file=sys.stderr, flush=True)
            if job.get("warmup"):
                _reply.write(json.dumps({"ok": True}) + "\n")
                continue
            audio, sr = engine.say(job)
            sf.write(job["out"], audio, sr, subtype="PCM_16")
            _reply.write(json.dumps({"ok": True, "sr": sr}) + "\n")
        except Exception as exc:
            traceback.print_exc()
            _reply.write(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}) + "\n")


if __name__ == "__main__":
    main()
