"""Background music, made on the fly: soft chords, a gentle melody line and (for
"upbeat") light drums. Generated here, so there are no music files or licences
to worry about. mix() lays it under the voices with an intro, quiet "ducking"
while people talk, and an outro."""
from __future__ import annotations

import numpy as np

STYLES = {
    # bpm, chord progression (MIDI notes, one chord per 2 bars), drums?
    "calm": {"bpm": 68, "drums": False, "chords": [[53, 57, 60, 64], [57, 60, 64, 67], [48, 55, 59, 64], [55, 59, 62, 66]]},
    "upbeat": {"bpm": 98, "drums": True, "chords": [[48, 55, 60, 64], [43, 55, 59, 62], [45, 57, 60, 64], [41, 53, 57, 60]]},
}
INTRO_SEC = 4.0
OUTRO_SEC = 5.0
BREAK_SEC = {"calm": 5.5, "upbeat": 4.5}  # length of a music break between topics


def _hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def _add(buf: np.ndarray, start: int, sig: np.ndarray) -> None:
    end = min(len(buf), start + len(sig))
    if start < end:
        buf[start:end] += sig[: end - start]


def _pad_note(freq: float, length: int, sr: int) -> np.ndarray:
    t = np.arange(length) / sr
    sig = np.zeros(length, dtype=np.float32)
    for detune in (0.9985, 1.0015):  # two slightly detuned voices: a soft chorus
        f = freq * detune
        sig += np.sin(2 * np.pi * f * t) + 0.3 * np.sin(4 * np.pi * f * t) + 0.08 * np.sin(6 * np.pi * f * t)
    attack, release = int(1.2 * sr), int(1.6 * sr)
    env = np.ones(length, dtype=np.float32)
    env[:attack] = np.linspace(0, 1, min(attack, length))[: len(env[:attack])]
    if release < length:
        env[-release:] *= np.linspace(1, 0, release)
    return (sig * env * 0.5).astype(np.float32)


def _pluck(freq: float, sr: int, decay: float = 5.0, length_s: float = 1.2) -> np.ndarray:
    t = np.arange(int(length_s * sr)) / sr
    sig = np.sin(2 * np.pi * freq * t) + 0.25 * np.sin(4 * np.pi * freq * t)
    env = np.exp(-t * decay) * np.minimum(1, t / 0.005)
    return (sig * env).astype(np.float32)


def _kick(sr: int) -> np.ndarray:
    t = np.arange(int(0.35 * sr)) / sr
    freq = 45 + 75 * np.exp(-t * 30)
    phase = 2 * np.pi * np.cumsum(freq) / sr
    return (np.sin(phase) * np.exp(-t * 9)).astype(np.float32)


def _hat(sr: int, rng: np.random.Generator) -> np.ndarray:
    n = int(0.06 * sr)
    noise = np.diff(rng.standard_normal(n + 1)).astype(np.float32)  # crude high-pass: bright, airy
    return noise * np.exp(-np.arange(n) / sr * 70).astype(np.float32)


def render(seconds: float, style: str, sr: int) -> np.ndarray:
    cfg = STYLES.get(style, STYLES["calm"])
    n = int(seconds * sr)
    out = np.zeros(n, dtype=np.float32)
    beat = 60.0 / cfg["bpm"]
    bar = 4 * beat
    chord_len = 2 * bar
    rng = np.random.default_rng(7)
    pattern = [0, 2, 1, 3, 2, 1, 3, 2]  # eighth-note arpeggio over the chord
    t, i = 0.0, 0
    while t < seconds:
        chord = cfg["chords"][i % len(cfg["chords"])]
        start = int(t * sr)
        length = int((chord_len + 1.6) * sr)  # overlap into the next chord for smooth changes
        for note in chord:
            _add(out, start, 0.16 * _pad_note(_hz(note), length, sr))
        _add(out, start, 0.22 * _pad_note(_hz(chord[0] - 12), length, sr))  # soft bass
        for step in range(16):  # two bars of eighth notes
            if style == "calm" and step % 2:  # calm: quarter notes only
                continue
            note = chord[pattern[step % 8]] + 12
            vel = 0.10 if step % 4 == 0 else 0.07
            _add(out, start + int(step * beat / 2 * sr), vel * _pluck(_hz(note), sr, decay=4.0 if style == "calm" else 6.5))
        if cfg["drums"]:
            kick, hat = _kick(sr), None
            for b in range(8):
                pos = start + int(b * beat * sr)
                _add(out, pos, (0.35 if b % 2 == 0 else 0.22) * kick)
                hat = _hat(sr, rng)
                _add(out, pos + int(beat / 2 * sr), 0.05 * hat)
        t += chord_len
        i += 1
    rms = float(np.sqrt(np.mean(out**2))) or 1.0
    return out * (0.2 / rms)


def _smooth(x: np.ndarray, attack: float, release: float) -> np.ndarray:
    y = np.empty_like(x)
    level = 0.0
    for k, v in enumerate(x):  # runs on ~20 values a second, so a loop is fine
        coef = attack if v > level else release
        level += coef * (v - level)
        y[k] = level
    return y


def mix(voice: np.ndarray, style: str, sr: int, bed: bool = True, breaks=()) -> tuple[np.ndarray, float]:
    """Return (voice with music, seconds of intro added before the voice).
    bed: music quietly under the talking. breaks: (start, end) seconds in the voice track
    where the voices pause and the music comes up on its own, like a radio show's cut to music."""
    lead, tail = int(INTRO_SEC * sr), int(OUTRO_SEC * sr)
    total = lead + len(voice) + tail
    music = render(total / sr, style, sr)[:total]
    speech = np.zeros(total, dtype=np.float32)
    speech[lead : lead + len(voice)] = voice

    # Is someone talking? 50 ms frames, smoothed so the music doesn't pump.
    hop = int(0.05 * sr)
    frames = len(speech) // hop + 1
    padded = np.pad(np.abs(speech), (0, frames * hop - len(speech)))
    active = (padded.reshape(frames, hop).max(axis=1) > 0.05).astype(np.float32)
    active = _smooth(active, attack=0.6, release=0.08)
    vad = np.interp(np.arange(total), np.arange(frames) * hop, active).astype(np.float32)

    talk, gap, loud = 10 ** (-21 / 20), 10 ** (-15 / 20), 10 ** (-3 / 20)
    gain = gap + (talk - gap) * vad if bed else np.zeros(total, dtype=np.float32)
    # Intro: music up front, then settle under the first words.
    settle = int(1.5 * sr)
    gain[:lead] = loud
    s0 = max(0, lead - settle)
    gain[s0:lead] = np.linspace(loud, gain[lead] if lead < total else talk, lead - s0)
    # Outro: swell after the last words, then fade out.
    end = lead + len(voice)
    swell = min(int(1.5 * sr), total - end)
    gain[end : end + swell] = np.linspace(gain[end - 1] if end else talk, loud, swell)
    gain[end + swell :] = loud
    fade_out = int(3.0 * sr)
    gain[-fade_out:] *= np.linspace(1, 0, fade_out)
    fade_in = int(1.0 * sr)
    gain[:fade_in] *= np.linspace(0, 1, fade_in)

    # Music breaks: swell up quickly, hold, then ease back down as the next words begin.
    for start, end in breaks:
        a, b = lead + int(start * sr), min(total, lead + int(end * sr))
        if b - a < sr:
            continue
        up, down = int(0.35 * sr), int(1.2 * sr)
        base_a, base_b = float(gain[a]), float(gain[min(b, total - 1)])
        gain[a : a + up] = np.linspace(base_a, loud, up)
        gain[a + up : b - down] = loud
        gain[b - down : b] = np.linspace(loud, base_b, down)

    out = speech + music * gain
    peak = float(np.max(np.abs(out))) or 1.0
    if peak > 0.98:
        out *= 0.98 / peak
    return out.astype(np.float32), INTRO_SEC
