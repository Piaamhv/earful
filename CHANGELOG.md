# Earful changelog

## 0.2.0 (2026-12-04)

**Play episodes inside the app**
- New "now playing" bar at the bottom: play/pause, back 15s, forward 30s, seek bar, speed (1×, 1.25×, 1.5×, 1.75×, 2×, 0.8×).
- Keeps playing while you browse other pages. Space bar plays/pauses.
- Big Play/Pause button on each episode page.
- Transcript highlights the line being spoken; click any line to jump there. New episodes store exact line start times (`times` in episode.json); older ones use an estimate.
- Each episode remembers where you stopped (`position` in episode.json). Playback speed is saved in settings.

**Fixes**
- Saving no longer fails at the last step. macOS AAC can't encode 24 kHz mono at 128 kbps, so episodes were left marked "no audio". Now it tries 64 kbps, then afconvert's default, and if all fail keeps the WAV.
- Self-repair: an episode whose audio file exists but isn't linked in episode.json gets fixed when the library loads.
- A cancelled or failed recording no longer leaves a half-written WAV behind.
- Closing the window while an episode is being made now asks for confirmation instead of silently losing it.

## 0.1.0 (2026-12-04)
- First version: topic/material → AI script → local voices (Kokoro or macOS) → audio + transcript. Mac installer, light/dark design.
