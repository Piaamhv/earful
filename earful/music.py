"""Background music, composed on the fly for every episode. Nothing is downloaded: no music files, no licences.

Each mood has its own instruments, drums and harmony (lo-fi keys and vinyl crackle, cinematic strings and
timpani, jazzy walking bass and brushes, a bright news pulse, playful marimba…). "Auto" picks the mood that
fits the podcast's style, and every episode gets its own key, tempo, chord progression and melody (seeded
from its title), so no two shows sound the same. mix() lays it under the voices with an intro, quiet
"ducking" while people talk, music breaks between topics, and an outro."""
from __future__ import annotations

import zlib

import numpy as np

# Chord shapes as semitones above the chord root.
MAJ7, MIN7, DOM7, MAJ9, MIN9 = (0, 4, 7, 11), (0, 3, 7, 10), (0, 4, 7, 10), (0, 4, 7, 11, 14), (0, 3, 7, 10, 14)
MAJ, MIN, SUS2, ADD9 = (0, 4, 7, 12), (0, 3, 7, 12), (0, 2, 7, 12), (0, 4, 7, 14)

MOODS = {
    # bpm range, scale for melodies, progressions (root offset from the key, chord shape), instruments
    "lofi": {"label": "Lo-fi", "bpm": (72, 84), "swing": 0.58, "scale": (0, 3, 5, 7, 10),
             "progressions": [[(0, MIN9), (5, MIN7), (10, MAJ7), (3, MAJ7)], [(2, MIN7), (7, DOM7), (0, MAJ9), (9, MIN7)],
                              [(0, MAJ7), (9, MIN7), (2, MIN7), (7, DOM7)], [(5, MAJ7), (4, MIN7), (2, MIN7), (0, MAJ9)]],
             "pad": "keys", "lead": "bell", "bass": "soft", "drums": "lofi", "vinyl": True, "density": 0.35},
    "ambient": {"label": "Ambient", "bpm": (58, 68), "swing": 0.5, "scale": (0, 2, 4, 7, 9),
                "progressions": [[(0, ADD9), (5, SUS2), (9, MIN), (7, SUS2)], [(0, MAJ7), (4, MIN7), (5, MAJ7), (2, MIN7)],
                                 [(9, MIN9), (5, MAJ9), (0, ADD9), (7, SUS2)]],
                "pad": "warm", "lead": "bell", "bass": "drone", "drums": None, "vinyl": False, "density": 0.18},
    "cinematic": {"label": "Cinematic", "bpm": (70, 88), "swing": 0.5, "scale": (0, 2, 3, 5, 7, 8, 10),
                  "progressions": [[(0, MIN), (8, MAJ), (3, MAJ), (10, MAJ)], [(0, MIN), (5, MIN), (8, MAJ), (7, MAJ)],
                                   [(0, MIN), (10, MAJ), (8, MAJ), (7, SUS2)]],
                  "pad": "strings", "lead": "piano", "bass": "drone", "drums": "cinematic", "vinyl": False, "density": 0.3,
                  "ostinato": True},
    "jazz": {"label": "Jazzy", "bpm": (92, 112), "swing": 0.64, "scale": (0, 2, 3, 5, 7, 9, 10),
             "progressions": [[(2, MIN7), (7, DOM7), (0, MAJ7), (9, DOM7)], [(0, MAJ7), (9, MIN7), (2, MIN7), (7, DOM7)],
                              [(5, MAJ7), (4, MIN7), (9, DOM7), (2, MIN7)]],
             "pad": "keys", "lead": "vibes", "bass": "walking", "drums": "brushes", "vinyl": False, "density": 0.3},
    "news": {"label": "News", "bpm": (100, 116), "swing": 0.5, "scale": (0, 2, 4, 7, 9),
             "progressions": [[(0, MAJ), (7, MAJ), (9, MIN), (5, MAJ)], [(0, SUS2), (5, ADD9), (9, MIN), (7, SUS2)],
                              [(9, MIN), (5, MAJ), (0, MAJ), (7, MAJ)]],
             "pad": "warm", "lead": "pluck", "bass": "pulse", "drums": "pulse", "vinyl": False, "density": 0.4, "ostinato": True},
    "playful": {"label": "Playful", "bpm": (104, 120), "swing": 0.56, "scale": (0, 2, 4, 7, 9),
                "progressions": [[(0, MAJ), (5, MAJ), (7, MAJ), (0, MAJ)], [(0, MAJ), (9, MIN), (5, MAJ), (7, DOM7)],
                                 [(5, MAJ), (7, MAJ), (4, MIN), (9, MIN)]],
                "pad": "organ", "lead": "marimba", "bass": "pizz", "drums": "claps", "vinyl": False, "density": 0.5},
    "upbeat": {"label": "Upbeat", "bpm": (96, 104), "swing": 0.5, "scale": (0, 2, 4, 7, 9),
               "progressions": [[(0, MAJ), (7, MAJ), (9, MIN), (5, MAJ)], [(0, MAJ), (5, MAJ), (9, MIN), (7, MAJ)]],
               "pad": "soft", "lead": "pluck", "bass": "soft", "drums": "pop", "vinyl": False, "density": 0.45, "arp": True},
    "calm": {"label": "Calm", "bpm": (64, 72), "swing": 0.5, "scale": (0, 2, 4, 7, 9),
             "progressions": [[(5, MAJ7), (9, MIN7), (0, MAJ7), (7, SUS2)], [(0, MAJ7), (4, MIN7), (5, MAJ7), (7, SUS2)]],
             "pad": "soft", "lead": "pluck", "bass": "soft", "drums": None, "vinyl": False, "density": 0.25, "arp": True},
}
STYLES = MOODS  # older name, kept for callers
INTRO_SEC = 4.0
OUTRO_SEC = 5.0
BREAK_SEC = {"ambient": 6.0, "cinematic": 6.0, "calm": 5.5, "lofi": 5.0, "jazz": 5.0, "news": 4.0, "playful": 4.5, "upbeat": 4.5}

# Auto: which mood fits which kind of show (matched against the style's name and instructions).
AUTO_RULES = [
    (("story", "narrat", "documentary", "drama", "mystery", "history"), "cinematic"),
    (("interview", "guest", "talk show", "conversation with"), "jazz"),
    (("brief", "news", "update", "headline", "crisp"), "news"),
    (("12", "kid", "child", "simple language", "playful", "fun", "game"), "playful"),
    (("deep", "lecture", "nuanc", "philosoph", "science", "meditat", "calm"), "ambient"),
    (("energy", "hype", "motivat", "sport", "upbeat"), "upbeat"),
]


def auto_mood(style_text: str) -> str:
    text = (style_text or "").lower()
    for words, mood in AUTO_RULES:
        if any(w in text for w in words):
            return mood
    return "lofi"


def resolve(req: dict) -> str | None:
    """The mood an episode will use, or None for no music."""
    choice = (req.get("music") or "off").lower()
    if choice == "off":
        return None
    if choice == "auto":
        return auto_mood(f"{req.get('style_name', '')} {req.get('style_instructions', '')} {req.get('extra', '')}")
    return choice if choice in MOODS else "lofi"


def seed_for(text: str) -> int:
    return zlib.crc32((text or "earful").encode("utf-8"))


# ---------------------------------------------------------------- instruments
def _hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def _add(buf: np.ndarray, start: int, sig: np.ndarray, gain: float = 1.0) -> None:
    start = max(0, start)
    end = min(len(buf), start + len(sig))
    if start < end:
        buf[start:end] += gain * sig[: end - start]


def _env(length: int, sr: int, attack: float, release: float) -> np.ndarray:
    env = np.ones(length, dtype=np.float32)
    a, r = min(length, int(attack * sr)), min(length, int(release * sr))
    if a:
        env[:a] = np.linspace(0, 1, a)
    if r:
        env[-r:] *= np.linspace(1, 0, r)
    return env


def pad(kind: str, freq: float, length: int, sr: int) -> np.ndarray:
    t = np.arange(length) / sr
    sig = np.zeros(length, dtype=np.float32)
    if kind == "strings":  # bowed: many detuned saw-ish voices, slow swell, gentle vibrato
        # Vibrato as a proper phase integral: the old "t * (1 + depth·sin)" made the pitch wobble grow
        # with time, so long notes smeared into a noisy warble.
        warped = t - 0.003 / (2 * np.pi * 5.2) * (np.cos(2 * np.pi * 5.2 * t) - 1)
        for d in (0.996, 1.0, 1.004):
            for h, amp in ((1, 1.0), (2, 0.45), (3, 0.25), (4, 0.12), (5, 0.07)):
                sig += amp * np.sin(2 * np.pi * freq * d * h * warped)
        return (sig * _env(length, sr, 1.8, 2.0) * 0.18).astype(np.float32)
    if kind == "organ":  # bright and bouncy: drawbar-style harmonics
        for h, amp in ((1, 1.0), (2, 0.6), (3, 0.3), (4, 0.25), (6, 0.1)):
            sig += amp * np.sin(2 * np.pi * freq * h * t)
        return (sig * _env(length, sr, 0.05, 0.6) * 0.22).astype(np.float32)
    if kind == "keys":  # electric piano (FM): a bell-like attack that mellows out
        mod = np.exp(-t * 2.5) * 1.6
        sig = np.sin(2 * np.pi * freq * t + mod * np.sin(2 * np.pi * freq * t))
        sig += 0.25 * np.sin(2 * np.pi * freq * 2 * t) * np.exp(-t * 3)
        return (sig * np.exp(-t * 0.55) * _env(length, sr, 0.004, 0.8) * 0.5).astype(np.float32)
    if kind == "warm":  # soft synth pad with a slow filter-like swell of harmonics
        swell = np.minimum(1, t / 2.5)
        for d in (0.997, 1.003):
            sig += np.sin(2 * np.pi * freq * d * t) + swell * (0.35 * np.sin(4 * np.pi * freq * d * t) + 0.12 * np.sin(6 * np.pi * freq * d * t))
        return (sig * _env(length, sr, 1.5, 1.8) * 0.3).astype(np.float32)
    for d in (0.9985, 1.0015):  # "soft": the classic gentle chorus pad
        sig += np.sin(2 * np.pi * freq * d * t) + 0.3 * np.sin(4 * np.pi * freq * d * t) + 0.08 * np.sin(6 * np.pi * freq * d * t)
    return (sig * _env(length, sr, 1.2, 1.6) * 0.32).astype(np.float32)


def lead(kind: str, freq: float, sr: int, length_s: float = 1.4) -> np.ndarray:
    t = np.arange(int(length_s * sr)) / sr
    click = np.minimum(1, t / 0.004)
    if kind == "bell":  # FM bell: inharmonic shimmer
        sig = np.sin(2 * np.pi * freq * t + 1.8 * np.exp(-t * 3) * np.sin(2 * np.pi * freq * 3.5 * t))
        return (sig * np.exp(-t * 2.2) * click).astype(np.float32)
    if kind == "marimba":
        sig = np.sin(2 * np.pi * freq * t) + 0.35 * np.sin(2 * np.pi * freq * 4 * t) * np.exp(-t * 18)
        return (sig * np.exp(-t * 6) * click).astype(np.float32)
    if kind == "vibes":  # vibraphone with tremolo
        trem = 1 - 0.25 * (1 + np.sin(2 * np.pi * 5.5 * t)) / 2
        sig = np.sin(2 * np.pi * freq * t) + 0.2 * np.sin(2 * np.pi * freq * 4 * t) * np.exp(-t * 8)
        return (sig * trem * np.exp(-t * 1.6) * click).astype(np.float32)
    if kind == "piano":
        sig = sum(a * np.sin(2 * np.pi * freq * h * t) * np.exp(-t * (1.2 + h * 0.8))
                  for h, a in ((1, 1.0), (2, 0.5), (3, 0.25), (4, 0.12)))
        return (sig * click).astype(np.float32)
    sig = np.sin(2 * np.pi * freq * t) + 0.25 * np.sin(4 * np.pi * freq * t)  # pluck
    return (sig * np.exp(-t * 5.5) * click).astype(np.float32)


def bass_note(kind: str, freq: float, sr: int, length_s: float) -> np.ndarray:
    t = np.arange(int(length_s * sr)) / sr
    if kind == "pizz":
        return (np.sin(2 * np.pi * freq * t) * np.exp(-t * 7) * np.minimum(1, t / 0.003)).astype(np.float32)
    if kind == "drone":
        return (np.sin(2 * np.pi * freq * t) * _env(len(t), sr, 1.5, 1.5) * 0.9).astype(np.float32)
    sig = np.sin(2 * np.pi * freq * t) + 0.18 * np.sin(4 * np.pi * freq * t)
    decay = 2.0 if kind in ("walking", "pulse") else 1.0
    return (sig * np.exp(-t * decay) * _env(len(t), sr, 0.01, 0.08)).astype(np.float32)


def kick(sr: int, deep: bool = False) -> np.ndarray:
    t = np.arange(int((0.6 if deep else 0.35) * sr)) / sr
    freq = (38 if deep else 45) + (60 if deep else 75) * np.exp(-t * (18 if deep else 30))
    return (np.sin(2 * np.pi * np.cumsum(freq) / sr) * np.exp(-t * (4.5 if deep else 9))).astype(np.float32)


def noise_hit(sr: int, rng, length: float, decay: float, bright: bool = True) -> np.ndarray:
    n = int(length * sr)
    noise = rng.standard_normal(n + 1).astype(np.float32)
    if bright:  # hats and shakers: bright but not fizzy (the plain difference hissed up to the top)
        noise = np.diff(noise)
        noise = np.convolve(noise, np.array([0.25, 0.5, 0.25], np.float32), mode="same")
    else:
        noise = (noise[1:] + noise[:-1]) / 2
    return noise * np.exp(-np.arange(n) / sr * decay).astype(np.float32)


def snare(sr: int, rng) -> np.ndarray:
    t = np.arange(int(0.25 * sr)) / sr
    tone = np.sin(2 * np.pi * 190 * t) * np.exp(-t * 25)
    return (0.6 * noise_hit(sr, rng, 0.25, 18) + 0.4 * tone).astype(np.float32)


# ---------------------------------------------------------------- composer
def render(seconds: float, mood: str, sr: int, seed: int = 7) -> np.ndarray:
    cfg = MOODS.get(mood, MOODS["lofi"])
    rng = np.random.default_rng(seed)
    key = 48 + int(rng.integers(-3, 5))                       # each episode in its own key…
    bpm = float(rng.uniform(*cfg["bpm"]))                     # …tempo…
    prog = cfg["progressions"][int(rng.integers(len(cfg["progressions"])))]  # …and chords
    beat = 60.0 / bpm
    chord_len = 8 * beat  # two bars per chord
    swing = cfg["swing"]
    n = int(seconds * sr)
    out = np.zeros(n, dtype=np.float32)
    drums = np.zeros(n, dtype=np.float32)

    # A short melody motif for this episode, varied as it repeats.
    scale = [key + 24 + s for s in cfg["scale"]] + [key + 36 + s for s in cfg["scale"][:3]]
    steps_per_chord = 16  # eighth notes
    motif = [(int(rng.integers(steps_per_chord)), int(rng.integers(len(scale)))) for _ in range(max(2, int(cfg["density"] * 8)))]
    motif.sort()

    def at(step: float) -> int:  # eighth-note position (with swing) inside a chord, in samples
        whole, frac = divmod(step, 2)
        return int((whole * 2 * beat + (swing * 2 * beat if frac >= 1 else 0)) * sr)

    cache: dict = {}

    def cached(name, fn):
        if name not in cache:
            cache[name] = fn()
        return cache[name]

    t, i = 0.0, 0
    while t < seconds + chord_len:
        root_off, shape = prog[i % len(prog)]
        root = key + root_off
        chord = [root + 12 + s for s in shape]
        start = int(t * sr)
        span = int((chord_len + 1.8) * sr)

        if cfg["pad"] == "keys":  # comped chords: hit, then a softer re-hit on the off-beat
            for hit, vel in ((0, 0.16), (5 if mood == "jazz" else 8, 0.1), (11 if mood == "jazz" else 12, 0.08)):
                for note in chord:
                    _add(out, start + at(hit), cached(("k", note), lambda note=note: pad("keys", _hz(note), int(2.5 * sr), sr)), vel)
        else:
            for note in chord:
                _add(out, start, pad(cfg["pad"], _hz(note), span, sr), 0.15)

        bass = cfg["bass"]
        if bass == "walking":  # quarter-note walking line toward the next chord
            nxt = key + prog[(i + 1) % len(prog)][0]
            line = [root, root + shape[1], root + shape[2], nxt - 1 if rng.random() < 0.5 else nxt + 1]
            for q in range(8):
                note = line[q % 4] - 12
                _add(out, start + int(q * beat * sr), cached(("bw", note), lambda note=note: bass_note("walking", _hz(note), sr, beat * 0.95)), 0.3)
        elif bass == "pulse":
            for e in range(16):
                _add(out, start + at(e), cached(("bp", root), lambda: bass_note("pulse", _hz(root - 12), sr, beat * 0.45)), 0.22)
        elif bass == "pizz":
            for q in (0, 2, 4, 6):
                note = root - 12 + (7 if q in (2, 6) else 0)
                _add(out, start + int(q * beat * sr), cached(("bz", note), lambda note=note: bass_note("pizz", _hz(note), sr, 0.6)), 0.35)
        elif bass == "drone":
            _add(out, start, bass_note("drone", _hz(root - 12), sr, chord_len + 1.5), 0.22)
        else:
            _add(out, start, bass_note("soft", _hz(root - 12), sr, chord_len), 0.25)

        if cfg.get("arp"):  # arpeggio over the chord
            pattern = [0, 2, 1, 3, 2, 1, 3, 2]
            for e in range(16):
                if mood == "calm" and e % 2:
                    continue
                note = chord[pattern[e % 8] % len(chord)] + 12
                _add(out, start + at(e), cached(("a", note), lambda note=note: lead("pluck", _hz(note), sr, 1.0)), 0.09 if e % 4 == 0 else 0.06)
        if cfg.get("ostinato"):  # driving repeated notes (cinematic, news)
            for e in range(16):
                note = chord[0] + (12 if e % 4 == 2 else 0)
                _add(out, start + at(e), cached(("o", note), lambda note=note: lead("pluck", _hz(note), sr, 0.4)), 0.07)

        # Melody: the motif, nudged to fit the chord, with small changes every few repeats.
        vary = (i // len(prog)) % 3
        for step, idx in motif:
            if rng.random() > 0.85:  # leave some notes out: breathing room
                continue
            note = scale[(idx + vary) % len(scale)]
            if (note - root) % 12 not in [(s % 12) for s in shape] and rng.random() < 0.5:
                note = min(chord, key=lambda c: abs(c + 12 - note)) + 12  # snap to a chord tone
            _add(out, start + at(step), cached(("l", note), lambda note=note: lead(cfg["lead"], _hz(note), sr, 1.6)), 0.11)

        style = cfg["drums"]
        if style:
            for b in range(8):  # eight beats (two bars)
                pos = start + int(b * beat * sr)
                if style == "lofi":
                    if b % 4 in (0, 2) and not (b % 4 == 2 and rng.random() < 0.3):
                        _add(drums, pos, cached("kick", lambda: kick(sr)), 0.4)
                    if b % 2 == 1:
                        _add(drums, pos, noise_hit(sr, rng, 0.2, 22, bright=False), 0.18)
                    for e in (0, 1):
                        _add(drums, start + at(b * 2 + e), noise_hit(sr, rng, 0.05, 80), 0.035 + 0.015 * (e == 0))
                elif style == "brushes":
                    if b % 2 == 1:
                        _add(drums, pos, noise_hit(sr, rng, 0.35, 9, bright=False), 0.07)
                    _add(drums, pos, noise_hit(sr, rng, 0.4, 7), 0.025)  # ride swish
                    if b % 4 == 0:
                        _add(drums, pos, cached("kick", lambda: kick(sr)), 0.18)
                elif style == "pulse":
                    _add(drums, pos, cached("kick", lambda: kick(sr)), 0.32)
                    for e in range(4):
                        _add(drums, pos + int(e * beat / 4 * sr), noise_hit(sr, rng, 0.03, 120), 0.025 if e else 0.035)
                elif style == "claps":
                    if b % 2 == 0:
                        _add(drums, pos, cached("kick", lambda: kick(sr)), 0.3)
                    else:
                        for k in range(3):  # a clap is a few quick bursts
                            _add(drums, pos + int(k * 0.008 * sr), noise_hit(sr, rng, 0.12, 30), 0.05)
                elif style == "cinematic":
                    if b == 0:
                        _add(drums, pos, cached("deep", lambda: kick(sr, deep=True)), 0.5)  # timpani-like hit
                    if b == 6 and rng.random() < 0.4:
                        _add(drums, pos, cached("deep", lambda: kick(sr, deep=True)), 0.3)
                else:  # pop
                    _add(drums, pos, cached("kick", lambda: kick(sr)), 0.35 if b % 2 == 0 else 0.2)
                    _add(drums, pos + int(beat / 2 * sr), noise_hit(sr, rng, 0.06, 70), 0.05)
                    if b % 2 == 1:
                        _add(drums, pos, cached("snare", lambda: snare(sr, rng)), 0.12)
        t += chord_len
        i += 1

    out += drums
    if cfg.get("vinyl"):  # lo-fi: soft hiss and the odd crackle
        hiss = rng.standard_normal(n).astype(np.float32)
        hiss = np.convolve(hiss, np.ones(16, dtype=np.float32) / 16, mode="same") * 0.005
        pops = np.zeros(n, dtype=np.float32)
        idx = rng.integers(0, n, size=max(1, int(seconds * 0.8)))
        pops[idx] = rng.uniform(0.03, 0.10, size=len(idx)).astype(np.float32) * rng.choice([-1, 1], size=len(idx))
        out += hiss + np.convolve(pops, np.exp(-np.arange(40) / 6).astype(np.float32), mode="same")
    rms = float(np.sqrt(np.mean(out**2))) or 1.0
    return (out * (0.2 / rms)).astype(np.float32)


def _smooth(x: np.ndarray, attack: float, release: float) -> np.ndarray:
    y = np.empty_like(x)
    level = 0.0
    for k, v in enumerate(x):  # runs on ~20 values a second, so a loop is fine
        coef = attack if v > level else release
        level += coef * (v - level)
        y[k] = level
    return y


def mix(voice: np.ndarray, style: str, sr: int, bed: bool = True, breaks=(), seed: int = 7) -> tuple[np.ndarray, float]:
    """Return (voice with music, seconds of intro added before the voice).
    bed: music quietly under the talking. breaks: (start, end) seconds in the voice track
    where the voices pause and the music comes up on its own, like a radio show's cut to music."""
    lead_n, tail = int(INTRO_SEC * sr), int(OUTRO_SEC * sr)
    total = lead_n + len(voice) + tail
    music = render(total / sr, style, sr, seed)[:total]
    speech = np.zeros(total, dtype=np.float32)
    speech[lead_n : lead_n + len(voice)] = voice

    # Is someone talking? 50 ms frames, smoothed so the music doesn't pump.
    hop = int(0.05 * sr)
    frames = len(speech) // hop + 1
    padded = np.pad(np.abs(speech), (0, frames * hop - len(speech)))
    active = (padded.reshape(frames, hop).max(axis=1) > 0.05).astype(np.float32)
    active = _smooth(active, attack=0.6, release=0.08)
    vad = np.interp(np.arange(total), np.arange(frames) * hop, active).astype(np.float32)

    talk, gap, loud = 10 ** (-21 / 20), 10 ** (-15 / 20), 10 ** (-3 / 20)
    gain = gap + (talk - gap) * vad if bed else np.zeros(total, dtype=np.float32)
    settle = int(1.5 * sr)
    gain[:lead_n] = loud
    s0 = max(0, lead_n - settle)
    gain[s0:lead_n] = np.linspace(loud, gain[lead_n] if lead_n < total else talk, lead_n - s0)
    end = lead_n + len(voice)
    swell = min(int(1.5 * sr), total - end)
    gain[end : end + swell] = np.linspace(gain[end - 1] if end else talk, loud, swell)
    gain[end + swell :] = loud
    fade_out = int(3.0 * sr)
    gain[-fade_out:] *= np.linspace(1, 0, fade_out)
    fade_in = int(1.0 * sr)
    gain[:fade_in] *= np.linspace(0, 1, fade_in)

    for start, stop in breaks:
        a, b = lead_n + int(start * sr), min(total, lead_n + int(stop * sr))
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
