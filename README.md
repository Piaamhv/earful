# 🎧 Earful

**Turn any topic or document into a podcast, voiced right on your Mac.**

> "Give me an earful about quantum computing." → a friendly two-host episode, ready to play.

## How it works

1. **You** type a topic, and can add PDFs, links or notes.
2. **An AI writer** (your choice: OpenAI, Claude, Gemini, OpenRouter, OpenRouter's **free models**, or Ollama on your Mac) plans the episode, then writes it section by section.
3. **Voices** read the script: Kokoro (natural voices in 9 languages, on your Mac), or Gemini voices (the most expressive: they act out every line, in Persian and 100+ languages, with your Gemini key). For Persian there are also local voices Ava and Chatterbox Persian (free, offline), optional Microsoft Azure voices and basic Piper voices.
4. **You get** an MP3/M4A and a transcript in `~/Music/Earful`.

## Install (about 3 minutes)

1. Unzip this folder.
2. Open **Terminal**, type `bash ` (with a space), drag `install.sh` into the window, and press Enter.
3. Earful opens. Click **Settings**, pick your AI provider, and paste your API key. For a free start, pick **OpenRouter, free models** and paste a free key from openrouter.ai/settings/keys.

After that, open Earful from Launchpad or Spotlight like any app. You can delete the unzipped folder.

## What you can do

| Feature | Where |
|---|---|
| 7 built-in styles (Educational, ELI12, Deep dive, Storytelling, Interview, Briefing, Lecture) | Style chips |
| Save your own style | "Save as my own style…" |
| Solo or two hosts, names, voices matched to the language, preview with ▶ | Hosts |
| Length 3–40 min, speaking speed, 9 languages including Persian (Farsi) | Episode |
| Music composed for each episode: "Match the style" picks a mood (lo-fi, ambient, cinematic, jazzy, news, playful…) and every episode gets its own melody, key and tempo. Quietly under the talking, as radio-style breaks, or both | Episode |
| Projects: group episodes, with shared instructions and knowledge files, like Claude projects | Sidebar → Projects |
| Keep listening while new episodes are made; they queue up in the sidebar. Hear an episode while it's still being made ("Listen so far") and cancel early | Sidebar |
| Feed it PDFs, web links, notes | Material |
| Edit any line of the script and re-record (no AI cost) | Episode → Edit Script |
| Play episodes inside the app: play/pause, −15s / +30s, seek, speed 0.8×–2× | Player bar at the bottom |
| Transcript follows along; click any line to jump there | Episode page |
| Resumes where you stopped; Space bar plays/pauses | Anywhere |

## Go fully offline (later)

1. Install [Ollama](https://ollama.com), then run `ollama pull llama3.1:8b` in Terminal.
2. In Earful's Settings, pick **Ollama (local)**.

Now nothing leaves your Mac. With 32 GB of RAM or more, try a bigger model like `qwen3:32b` for better scripts.

## How the voices stay natural

- The AI writer gives every line a **tone** (excited, curious, thoughtful, serious…) and writes punctuation for delivery: "!" for energy, "?" for real questions, "..." for a pause.
- Each tone changes the line slightly: a little faster and louder when excited, slower and softer when thoughtful.
- Pauses vary: quick for short reactions ("Wait, really?"), longer between topics.

## Good to know

- **Several API keys:** each service (AI writer, Gemini voices, Azure) takes a list of keys. Earful always tries key 1 first and uses key 2 only when key 1 fails for that request (not accepted, over its limit, busy), then key 3. In Settings each key has its own box: **+ Add API key** opens a new box, the bin deletes a key, ↑ moves it up, and typing into a saved key's box replaces it. **Test** checks each key and marks it ✓ or ✕.
- **Privacy:** your API keys are saved in `~/Library/Application Support/Earful/settings.json`, readable only by your user account. Your material is sent only to the AI provider you picked.
- **Logs:** `~/Library/Logs/Earful.log`
- **Gemini voices** use Google's Gemini 3.8 Flash TTS with your Gemini API key (Settings → Gemini voices; the AI writer's Gemini key works too). Only the line being spoken is sent to Google. On the paid tier a 10-minute episode costs roughly $0.10–0.20.
- **Local Persian voices** install the first time you use them (Settings → Persian voices on your Mac): **Ava** ([Ava-82M](https://huggingface.co/xmanii/Ava-82M), Apache-2.0, about 1.5 GB) and **Chatterbox Persian** (Chatterbox + [Gooya-Bozorg v1.5](https://huggingface.co/Reza2kn/Gooya-Bozorg-v1.5), about 5 GB). Gooya's weights are licensed CC BY-NC: fine for personal use, not for commercial episodes. Chatterbox can speak in any voice from a 5–15 second clip; only use voices you have permission to copy.
- **Online Persian voices (optional)** need a free or paid Microsoft Azure "Speech" resource: paste its Key 1 and Region in Settings → Persian voices online. Only the lines being spoken are sent to Azure.
- **Offline Persian voices** come from the [Piper voices collection](https://huggingface.co/rhasspy/piper-voices). Each one downloads (about 60 MB) the first time you use it. Check each voice's model card for its licence before sharing episodes commercially.
- **Run from Terminal:** `cd ~/Library/Application\ Support/Earful/app && .venv/bin/python -m earful` (add `--browser` to open it in a browser tab).
- **Uninstall:** delete `~/Applications/Earful.app` and `~/Library/Application Support/Earful`.
