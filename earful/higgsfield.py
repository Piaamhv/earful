"""Higgsfield's developer API (api.higgsfield.ai): pictures (Soul) and picture-to-video clips (Kling, Hailuo, …).

Every generation is a queued request: submit → poll its status → download the result before it expires.
Input pictures are uploaded first through a one-hour presigned link. Credentials are a Key ID and a Secret,
sent as "Authorization: Key ID:SECRET" (never to the upload link). Billing is the API's own dollar balance,
separate from a higgsfield.ai plan.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import requests

from . import jobctl
from .online_voices import ServiceError, error_from

BASE = os.environ.get("EARFUL_HIGGSFIELD", "https://api.higgsfield.ai").rstrip("/")
ASPECTS = {"1:1": 1.0, "4:3": 4 / 3, "3:4": 3 / 4, "3:2": 1.5, "2:3": 2 / 3, "5:4": 1.25, "4:5": 0.8, "16:9": 16 / 9, "9:16": 9 / 16,
           "21:9": 21 / 9}
NEGATIVE = "text, letters, watermark, logo, subtitles, distorted face, extra fingers, extra limbs, morphing, flicker, blurry"


def _headers(svc: dict) -> dict:
    return {"Authorization": f"Key {svc.get('account', '').strip()}:{svc.get('key', '').strip()}", "Content-Type": "application/json"}


def _check(r, what: str):
    if r.status_code in (401, 403):
        raise ServiceError(f"Higgsfield didn't accept the Key ID and Secret ({r.status_code}). Check them in Settings.")
    if r.status_code == 402:
        raise ServiceError("Higgsfield: the API balance is empty. Add funds at cloud.higgsfield.ai.")
    if r.status_code >= 400:
        raise error_from(r.status_code, f"Higgsfield {what}: HTTP {r.status_code}: {r.text[:200]}", r.headers.get("Retry-After"))
    try:
        return r.json()
    except ValueError as exc:
        raise ServiceError(f"Higgsfield {what}: unexpected answer {r.text[:120]}", busy=True) from exc


def upload(svc: dict, path: Path) -> str:
    """Put a local picture where Higgsfield can read it; returns its public URL."""
    ctype = "image/png" if str(path).lower().endswith(".png") else "image/jpeg"
    try:
        r = requests.post(f"{BASE}/files/generate-upload-url", json={"content_type": ctype}, headers=_headers(svc), timeout=30)
        info = _check(r, "upload link")
        put = requests.put(info["upload_url"], data=Path(path).read_bytes(),
                           headers={**(info.get("upload_headers") or {}), "Content-Type": info.get("content_type") or ctype}, timeout=120)
    except requests.RequestException as exc:
        raise ServiceError(f"couldn't reach Higgsfield ({exc.__class__.__name__})", busy=True) from exc
    if put.status_code >= 400:
        raise ServiceError(f"Higgsfield upload failed: HTTP {put.status_code}", busy=True)
    return info["public_url"]


def submit(svc: dict, model: str, body: dict) -> dict:
    try:
        r = requests.post(f"{BASE}/{model.strip('/')}", json=body, headers=_headers(svc), timeout=60)
    except requests.RequestException as exc:
        raise ServiceError(f"couldn't reach Higgsfield ({exc.__class__.__name__})", busy=True) from exc
    if r.status_code == 404:
        raise ServiceError(f"Higgsfield doesn't know the model \"{model}\". Pick one listed at console.higgsfield.ai.")
    return _check(r, "request")


def wait(svc: dict, job: dict, what: str, limit: float = 900.0) -> dict:
    """Poll until the request finishes. Cancel in Earful cancels it at Higgsfield too."""
    url = job.get("status_url") or f"{BASE}/requests/{job['request_id']}/status"
    started, pause = time.time(), 2.0
    status = job
    while status.get("status") not in ("completed", "failed", "nsfw", "canceled"):
        if time.time() - started > limit:
            raise ServiceError(f"Higgsfield took longer than {int(limit // 60)} min for {what}", busy=True)
        jobctl.status(f"· Higgsfield is making {what} ({status.get('status', 'queued').replace('_', ' ')}, {int(time.time() - started)} s)…")
        try:
            jobctl.wait(pause)
        except BaseException:
            try:
                requests.post(job.get("cancel_url") or f"{BASE}/requests/{job['request_id']}/cancel", headers=_headers(svc), timeout=10)
            except requests.RequestException:
                pass
            raise
        pause = min(8.0, pause * 1.4)
        try:
            status = _check(requests.get(url, headers=_headers(svc), timeout=30), "status")
        except ServiceError as exc:
            if not getattr(exc, "busy", False):
                raise
    if status["status"] == "nsfw":
        raise ServiceError(f"Higgsfield's safety filter declined {what}.")
    if status["status"] != "completed":
        raise ServiceError(f"Higgsfield couldn't make {what}: {status.get('error') or status['status']}", busy=status["status"] == "failed")
    return status


def _download(url: str, out: Path) -> Path:
    try:
        r = requests.get(url, timeout=300)
        r.raise_for_status()
    except requests.RequestException as exc:
        raise ServiceError(f"couldn't download Higgsfield's result ({exc.__class__.__name__})", busy=True) from exc
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(r.content)
    return out


def aspect(w: int, h: int) -> str:
    r = w / h
    return min(ASPECTS, key=lambda k: abs(ASPECTS[k] - r))


def picture(prompt: str, w: int, h: int, svc: dict, out: Path) -> Path:
    """One picture from a Soul-style text-to-image model; saved (as JPEG) at out."""
    model = svc.get("model") or "higgsfield-ai/soul/standard"
    job = submit(svc, model, {"prompt": prompt[:2000], "aspect_ratio": aspect(w, h), "resolution": "2K", "num_images": 1})
    done = wait(svc, job, "a picture", limit=420)
    url = ((done.get("images") or [{}])[0] or {}).get("url")
    if not url:
        raise ServiceError("Higgsfield returned no picture")
    tmp = _download(url, Path(out).with_suffix(".download"))
    from PIL import Image

    Image.open(tmp).convert("RGB").save(out, quality=92)
    tmp.unlink(missing_ok=True)
    return Path(out)


def durations(model: str) -> list[int]:
    """Clip lengths a model accepts (from Higgsfield's API reference); others are assumed 5 or 10 s."""
    if "hailuo" in model or "minimax" in model:
        return [6, 10]
    return [5, 10]


def clip(image: Path, prompt: str, seconds: float, svc: dict, out: Path) -> tuple[Path, int]:
    """Animate a picture into a short clip. Returns (path, clip length in seconds)."""
    model = svc.get("model") or "kling-video/v2.5-turbo/pro/image-to-video"
    lengths = durations(model)
    length = next((d for d in lengths if d >= seconds - 0.5), lengths[-1])
    url = upload(svc, image)
    body = {"prompt": prompt[:1500], "image_url": url, "duration": length}
    if "kling" in model:
        body.update(negative_prompt=NEGATIVE, cfg_scale=0.5)
    if "hailuo" in model or "minimax" in model:
        body["prompt_optimizer"] = True
    done = wait(svc, submit(svc, model, body), f"a {length}-second clip")
    url = (done.get("video") or {}).get("url")
    if not url:
        raise ServiceError("Higgsfield returned no video")
    return _download(url, Path(out)), length
