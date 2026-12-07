"""Listen to a song before designing its video: duration, format, tempo, beats, sections and energy.

The map is a working guide, not a guarantee. Tempo detection can mix up normal and half time, section
labels (intro, verse, chorus…) are guesses from energy and changes in sound, and nothing here checks lyrics.
Every number comes with a confidence so the app can say what was measured and what was guessed.

song_map(path) -> {duration, sample_rate, channels, bpm, bpm_confidence, beats, downbeats, onsets,
                   sections: [{start, end, label, energy (1-5), confidence}], phrases: [(start, end)]}
"""
from __future__ import annotations

import re
import subprocess

import numpy as np

SR = 22050
HOP = 512


def probe(path, ffmpeg: str) -> dict:
    """Sample rate, channels and duration from ffmpeg's own report of the file."""
    err = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)], capture_output=True, text=True).stderr
    info = {"sample_rate": 0, "channels": 0, "duration": 0.0, "codec": ""}
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    if m:
        info["duration"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    m = re.search(r"Audio: ([\w\-]+).*?(\d+) Hz, ([^,]+)", err)
    if m:
        info["codec"], info["sample_rate"] = m[1], int(m[2])
        ch = m[3].strip()
        info["channels"] = {"mono": 1, "stereo": 2}.get(ch, int(re.match(r"\d+", ch)[0]) if re.match(r"\d+", ch) else 2)
    return info


def decode(path, ffmpeg: str, sr: int, channels: int = 1) -> np.ndarray:
    raw = subprocess.run([ffmpeg, "-v", "error", "-i", str(path), "-vn", "-ac", str(channels), "-ar", str(sr), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32).copy()
    return x.reshape(-1, channels) if channels > 1 else x


def _stft_mag(x: np.ndarray, n_fft: int = 1024) -> np.ndarray:
    pad = np.pad(x, (n_fft // 2, n_fft // 2))
    frames = 1 + (len(pad) - n_fft) // HOP
    idx = np.arange(n_fft)[None, :] + HOP * np.arange(frames)[:, None]
    win = np.hanning(n_fft).astype(np.float32)
    out = np.empty((frames, n_fft // 2 + 1), np.float32)
    for k in range(0, frames, 2048):  # in blocks, to keep memory small for long songs
        out[k:k + 2048] = np.abs(np.fft.rfft(pad[idx[k:k + 2048]] * win, axis=1))
    return out


def _bands(mag: np.ndarray, n: int = 12) -> np.ndarray:
    """Log-spaced band energies: a compact 'what it sounds like' per frame."""
    freqs = np.fft.rfftfreq((mag.shape[1] - 1) * 2, 1 / SR)
    edges = np.geomspace(40, SR / 2, n + 1)
    return np.stack([mag[:, (freqs >= a) & (freqs < b)].mean(axis=1) for a, b in zip(edges[:-1], edges[1:])], axis=1)


def _tempo(onset: np.ndarray) -> tuple[float, float, float]:
    """(bpm, confidence 0-1, beat period in frames) from the onset envelope's autocorrelation."""
    fps = SR / HOP
    o = onset - onset.mean()
    ac = np.correlate(o, o, mode="full")[len(o) - 1:]
    ac /= ac[0] or 1
    lo, hi = int(fps * 60 / 180), int(fps * 60 / 60)
    lags = np.arange(lo, min(hi, len(ac) - 1))
    if not len(lags):
        return 0.0, 0.0, 0.0
    bpm = 60 * fps / lags
    weight = np.exp(-0.5 * (np.log2(bpm / 115) / 0.9) ** 2)  # mild preference for common tempos
    score = ac[lags] * weight
    best = lags[int(np.argmax(score))]
    conf = float(np.clip((ac[best] - np.median(ac[lags])) / 0.25, 0, 1))
    # refine to a fractional lag
    if lo < best < len(ac) - 1:
        a, b, c = ac[best - 1], ac[best], ac[best + 1]
        best = best + 0.5 * (a - c) / ((a - 2 * b + c) or 1)
    return round(60 * fps / best, 1), round(conf, 2), float(best)


def _beats(onset: np.ndarray, period: float) -> np.ndarray:
    """Beat frames: the phase of a steady grid that lands on the most onset energy, nudged locally."""
    if period <= 0:
        return np.array([], int)
    n = len(onset)
    best, best_phase = -1.0, 0
    for ph in range(int(period)):
        grid = np.arange(ph, n, period).astype(int)
        s = onset[grid].sum()
        if s > best:
            best, best_phase = s, ph
    grid = np.arange(best_phase, n, period)
    out = []
    w = max(1, int(period * 0.12))
    for g in grid:
        g = int(round(g))
        a, b = max(0, g - w), min(n, g + w + 1)
        out.append(a + int(np.argmax(onset[a:b])) if b > a else g)
    return np.array(out, int)


def _novelty(feat: np.ndarray, k: int) -> np.ndarray:
    """Checkerboard novelty over a self-similarity matrix: high where the sound changes."""
    f = feat / (np.linalg.norm(feat, axis=1, keepdims=True) + 1e-9)
    ssm = f @ f.T
    n = len(f)
    g = np.outer(np.r_[-np.ones(k), np.ones(k)], np.r_[-np.ones(k), np.ones(k)])
    taper = np.outer(np.hanning(2 * k), np.hanning(2 * k))
    kern = g * taper  # +1 inside each side (alike), -1 across (different): peaks where the sound changes
    pad = np.pad(ssm, k, mode="edge")
    return np.array([(pad[i:i + 2 * k, i:i + 2 * k] * kern).sum() for i in range(n)])


def song_map(path, ffmpeg: str) -> dict:
    info = probe(path, ffmpeg)
    x = decode(path, ffmpeg, SR, 1)
    dur = len(x) / SR
    if dur < 3:
        raise ValueError("The song is too short (under 3 seconds).")
    mag = _stft_mag(x)
    fps = SR / HOP
    logm = np.log1p(mag * 10)
    flux = np.maximum(0, np.diff(logm, axis=0)).sum(axis=1)
    flux = np.r_[0, flux]
    onset = np.convolve(flux, np.hanning(5) / np.hanning(5).sum(), mode="same")
    onset = onset / (np.percentile(onset, 99) or 1)
    rms = np.sqrt((mag ** 2).mean(axis=1))

    bpm, conf, period = _tempo(onset)
    beat_f = _beats(onset, period)
    beats = (beat_f / fps).round(3)
    # downbeats: the beat-in-bar position (of 4) with the most low-end energy
    low = _bands(mag, 12)[:, :3].sum(axis=1)
    if len(beat_f) >= 8:
        phase = int(np.argmax([low[beat_f[p::4]].mean() for p in range(4)]))
        downbeats = beats[phase::4]
    else:
        downbeats = beats

    # sections: novelty on ~1 s blocks of band energies + loudness
    bands = np.log1p(_bands(mag, 12) * 10)
    block = max(1, int(fps))
    nb = len(bands) // block
    feat = np.c_[bands[:nb * block].reshape(nb, block, -1).mean(axis=1), np.log1p(rms[:nb * block].reshape(nb, block).mean(axis=1) * 10)]
    nov = _novelty(feat, k=min(8, max(2, nb // 6))) if nb > 8 else np.zeros(nb)
    peaks = []
    min_gap = 8  # seconds between section changes
    for i in np.argsort(-nov):
        if nov[i] <= 0 or i < 4 or i > nb - 4:
            continue
        if all(abs(i - p) >= min_gap for p in peaks):
            peaks.append(i)
        if len(peaks) >= max(2, int(dur / 18)):
            break
    snap = downbeats if len(downbeats) > 2 else beats
    bounds = sorted({0.0, round(dur, 3)} | {float(snap[np.argmin(np.abs(snap - p))]) if len(snap) else float(p) for p in peaks})
    bounds = [b for i, b in enumerate(bounds) if i == 0 or b - bounds[i - 1] >= 4.0]
    if bounds[-1] < dur - 0.01:
        bounds[-1] = round(dur, 3)
    loud = np.array([rms[int(a * fps):max(int(a * fps) + 1, int(b * fps))].mean() for a, b in zip(bounds[:-1], bounds[1:])])
    if len(loud):
        ranks = np.argsort(np.argsort(loud))
        levels = 1 + np.round(4 * ranks / max(1, len(loud) - 1)).astype(int) if len(loud) > 1 else np.array([3])
    else:
        levels = np.array([3])
    nov_max = float(nov.max() or 1)
    sections = []
    seen_lift = False
    for i, (a, b) in enumerate(zip(bounds[:-1], bounds[1:])):
        e = int(levels[i])
        if i == 0 and (b - a) < 25 and e <= 2:
            label = "intro"
        elif i == len(bounds) - 2 and e <= 3 and len(bounds) > 3:
            label = "outro"
        elif e >= 4:
            label = "chorus / lift"
            seen_lift = True
        elif seen_lift and e <= 2 and i >= len(bounds) - 4:
            label = "bridge / breakdown"
        else:
            label = "verse"
        c = 0.4 + 0.5 * float(nov[min(nb - 1, int(a))] / nov_max) if i else 0.9
        sections.append({"start": round(a, 2), "end": round(b, 2), "label": label, "energy": e, "confidence": round(min(c, 0.9), 2)})

    # phrases: groups of 8 beats (two bars), never crossing a section change; the editing units
    grid = list(downbeats[::2]) if len(downbeats) > 4 else list(np.arange(0, dur, 8.0))
    cuts = sorted({0.0, dur} | {float(t) for t in grid if 0.5 < t < dur - 0.5} | set(bounds))
    phrases = []
    for a, b in zip(cuts[:-1], cuts[1:]):
        if phrases and b - a < 2.0:
            phrases[-1] = (phrases[-1][0], round(b, 3))
        else:
            phrases.append((round(a, 3), round(b, 3)))
    if len(phrases) > 1 and phrases[0][1] - phrases[0][0] < 2.0:
        phrases[1] = (phrases[0][0], phrases[1][1])
        phrases.pop(0)
    strong = beat_f[onset[beat_f] > np.percentile(onset[beat_f], 70)] / fps if len(beat_f) else np.array([])
    return {"duration": round(dur, 3), "probe": info, "bpm": bpm, "bpm_confidence": conf, "beats": beats.tolist(),
            "downbeats": [round(float(d), 3) for d in downbeats], "accents": [round(float(s), 3) for s in strong],
            "sections": sections, "phrases": phrases,
            "energy_curve": [round(float(v), 3) for v in (np.interp(np.arange(0, dur, 0.5), np.arange(len(rms)) / fps, rms)
                                                           / (rms.max() or 1))]}


def group(phrases: list, n: int) -> list[tuple[float, float]]:
    """Join consecutive phrases into n units of roughly equal length (one picture per unit)."""
    phrases = [tuple(p) for p in phrases]
    n = max(1, min(n, len(phrases)))
    total = phrases[-1][1] - phrases[0][0]
    units, cur = [], phrases[0][0]
    target = total / n
    i = 0
    for u in range(n):
        if u == n - 1:
            units.append((cur, phrases[-1][1]))
            break
        goal = phrases[0][0] + target * (u + 1)
        j = i
        while j + 1 < len(phrases) - (n - u - 1) and abs(phrases[j + 1][1] - goal) <= abs(phrases[j][1] - goal):
            j += 1
        units.append((cur, phrases[j][1]))
        cur, i = phrases[j][1], j + 1
    return units


def describe(m: dict) -> str:
    """The map as text for the AI writer."""
    lines = [f"Song length {m['duration']:.1f} s. Tempo about {m['bpm']} BPM (confidence {m['bpm_confidence']}; may be half or double time)."]
    for s in m["sections"]:
        lines.append(f"- {s['start']:.1f}–{s['end']:.1f} s: {s['label']} (guess), energy {s['energy']}/5")
    return "\n".join(lines)
