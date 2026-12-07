# 🎧 Earful

**Turn any topic or document into a podcast, voiced right on your Mac.**

> "Give me an earful about quantum computing." → a friendly two-host episode, ready to play.

## How it works

1. **You** type a topic, and can add PDFs, links or notes.
2. **An AI writer** (your choice: OpenAI, Claude, Gemini, OpenRouter, OpenRouter's **free models**, or Ollama on your Mac) plans the episode, then writes it section by section.
3. **Voices** read the script: Kokoro (natural voices in 9 languages, on your Mac), or online voices from Google Gemini, OpenAI, ElevenLabs or Microsoft Azure (the most expressive: they act out every line, in Persian and many other languages, with your own key). For Persian there are also local voices Ava and Chatterbox Persian (free, offline) and basic Piper voices.
4. **You get** an MP3/M4A and a transcript in `~/Music/Earful`.

## Install (about 3 minutes)

1. Unzip this folder.
2. Open **Terminal**, type `bash ` (with a space), drag `install.sh` into the window, and press Enter.
3. Earful opens. Click **Settings**, and in the AI writer box pick your provider and paste your API key. For a free start, pick **OpenRouter, free models** and paste a free key from openrouter.ai/settings/keys.

After that, open Earful from Launchpad or Spotlight like any app. You can delete the unzipped folder.

## What you can do

| Feature | Where |
|---|---|
| 7 built-in styles (Educational, ELI12, Deep dive, Storytelling, Interview, Briefing, Lecture). Picking one sets what suits it: length, hosts, music and speed | Style chips |
| Save your own style (it remembers your length, hosts, music and speed) | "Save as my own style…" |
| What each episode cost: AI writing and online voices, line by line (an estimate from public list prices) | Episode page → Cost |
| **Video studio**: a video from scratch. Give a topic; Earful writes the scenes, makes a picture for each, records the narration, composes music (or uses your song) and cuts it together. Styles: Storytelling, Presentation, Explainer, Top list, News brief, Quotes. Choose the format (9:16, 16:9, 1:1), length, picture style, cuts, narrator and captions; afterwards edit any scene, get a new picture, and re-render | Sidebar → New Video |
| **Professional videos**: switch Production to Professional. Earful casts the characters, designs the sets and key props and makes a reference picture of each (kept in the video's `assets/` folder, with an `assets.json` index; swap in your own pictures any time), draws every shot from those references so faces, clothes and places stay the same, and animates the key shots into moving clips with Higgsfield. Upgrade any finished video with "Make it professional" | New Video → Production |
| **How it works (3D)**: explainer videos in the style of engineering channels: one subject shown in clean 3D renders (cutaways, close-ups, exploded views), chapters with numbered orange chapter cards and a chapter tag, two-colour captions that type on ("Battery Pack | Most expensive part") and part labels | New Video → How it works (3D) |
| **Music videos**: give your song (and lyrics if you like). Earful listens first (length, tempo, quiet and loud parts), writes a short story idea, a continuity description and a shot list, makes one picture per musical phrase, and cuts and frames them on the beat. The song plays complete and untouched. The finished file is checked (size, streams, length, the song's ending) and a production record (manifest.json) is saved next to it | New Video → Music video |
| Videos from an episode: Reels / TikTok / Shorts (9:16), YouTube (16:9) or square posts (1:1), with moving sound bars and captions that light up word by word (Persian too). Clip: the best 30/60/90 seconds (the AI writer picks), the first minute or the whole episode | Sidebar → Videos, or "Make video" on an episode |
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

- **Backups for the AI writer and voices:** in Settings, every AI writer and every online voice service is its own box with its provider, model and key. **+ Add a backup** adds another, which can be a different provider (e.g. Google Gemini first, OpenAI second). Box 1 is used for every request; box 2 only when box 1 fails (key refused, over its limit, busy), then box 3. A backup voice service reads the line with a similar voice (same gender). Reorder with ↑, remove with the bin, and **Test** each box.
- **Privacy:** your API keys are saved in `~/Library/Application Support/Earful/settings.json`, readable only by your user account. Your material is sent only to the AI provider you picked.
- **Logs:** `~/Library/Logs/Earful.log`
- **Online voices** (Settings → Online voices): Google Gemini 3.8 Flash TTS, OpenAI gpt-4o-mini-tts, ElevenLabs eleven_v3 (70+ languages including Persian) and Microsoft Azure (Dilara and Farid for Persian, multilingual voices otherwise; needs the resource's region). Only the line being spoken is sent, with your own key.
- **Local Persian voices** install the first time you use them (Settings → Persian voices on your Mac): **Ava** ([Ava-82M](https://huggingface.co/xmanii/Ava-82M), Apache-2.0, about 1.5 GB) and **Chatterbox Persian** (Chatterbox + [Gooya-Bozorg v1.5](https://huggingface.co/Reza2kn/Gooya-Bozorg-v1.5), about 5 GB). Gooya's weights are licensed CC BY-NC: fine for personal use, not for commercial episodes. Chatterbox can speak in any voice from a 5–15 second clip; only use voices you have permission to copy.
- **Offline Persian voices** come from the [Piper voices collection](https://huggingface.co/rhasspy/piper-voices). Each one downloads (about 60 MB) the first time you use it. Check each voice's model card for its licence before sharing episodes commercially.
- **Video clips** (Settings → Video clips): Higgsfield's API (cloud.higgsfield.ai) turns shots into 5–10 s moving clips with models like Kling 2.5 and Hailuo 2.3. Enter its API Key ID and Secret; Test checks them without making a clip. It's billed from Higgsfield's API balance, which is separate from a higgsfield.ai plan.
- **Pictures for videos** (Settings → Pictures for videos): Pollinations (free, no key; about one picture every 15 s), Cloudflare Workers AI (about 230 free pictures a day with a free account), Google Gemini "Nano Banana" and OpenAI (paid, about 2–7 cents a picture). Tried in order; if all fail, Earful's own designer draws abstract artwork on your Mac, offline. Only the picture description is sent.
- **Run from Terminal:** `cd ~/Library/Application\ Support/Earful/app && .venv/bin/python -m earful` (add `--browser` to open it in a browser tab).
- **Uninstall:** delete `~/Applications/Earful.app` and `~/Library/Application Support/Earful`.
