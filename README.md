# 🎧 Earful

**Turn any topic or document into a podcast or a video, made on your Mac.**

> "Give me an earful about quantum computing." → a friendly two-host episode, ready to play. Or a narrated explainer video, a music video for your song, or a "how it works" 3D explainer.

Earful is a free, open-source Mac app. You bring your own AI accounts (or use the free and offline options), and everything you make is saved as normal files on your computer.

- **Podcasts:** an AI writer plans and scripts the episode; natural voices read it (on your Mac, or expressive online voices); music is composed for it.
- **Videos:** storytelling, presentations, explainers, top lists, news briefs, quotes, "How it works (3D)" explainers and music videos, with pictures, narration, music, captions and cuts. **Professional mode** adds a cast, sets and props kept in an assets folder, shots drawn from them so characters stay the same, and animated clips.
- **Your keys, your files:** keys stay on your Mac, readable only by your user account. Nothing goes to Earful's authors: there is no Earful server.

---

## Contents

1. [What you need](#what-you-need)
2. [Install](#install)
3. [First-time setup](#first-time-setup)
4. [Getting API keys](#getting-api-keys)
5. [What it costs](#what-it-costs)
6. [What you can do](#what-you-can-do)
7. [Privacy and security](#privacy-and-security)
8. [Troubleshooting](#troubleshooting)
9. [Update and uninstall](#update-and-uninstall)
10. [Licences of models and voices](#licences-of-models-and-voices)
11. [Contributing](#contributing) · [License](#license)

---

## What you need

| | |
|---|---|
| **Computer** | A Mac with **macOS 12 (Monterey) or newer**. Apple Silicon (M1 or newer) recommended; Intel Macs work but local voices are slower. |
| **Disk space** | About **1.5 GB** for the app and its main voice model. Optional extras: Persian voices Ava (about 1.5 GB) and Chatterbox (about 5 GB). |
| **Internet** | For the installer, and for any online AI services you choose. With Ollama and local voices, podcasts can be made fully offline. |
| **An AI writer** | At least one: a free OpenRouter key, a paid key (OpenAI, Google Gemini, Anthropic, Groq…), or Ollama running on your Mac. See [Getting API keys](#getting-api-keys). |
| **Other systems** | Linux can run Earful in a browser tab (experimental: see [Run from source](#run-from-source-any-system)). Windows is untested. |

Python is **not** needed in advance: the installer brings its own.

## Install

**1. Get the code.** Either:

- **Download:** on this GitHub page click **Code → Download ZIP**, then double-click the ZIP in Downloads to unzip it; or
- **Clone with git:**
  ```bash
  git clone https://github.com/Piaamhv/earful.git
  ```

**2. Run the installer.** Open **Terminal** (Applications → Utilities), type `bash ` (with a space after it), drag the `install.sh` file from the Earful folder into the Terminal window, and press **Enter**.

The installer takes about 3–5 minutes. It:

1. installs **[uv](https://docs.astral.sh/uv/)**, a Python manager, in your home folder (if you don't have it), which brings its own Python, so your system stays untouched;
2. copies Earful to `~/Library/Application Support/Earful/app` and installs its Python packages there, in a private environment;
3. downloads the local voice model **Kokoro** (about 350 MB, one time);
4. creates **Earful.app** in `~/Applications`, so it's in Launchpad and Spotlight.

**3. Open Earful.** It opens by itself the first time. Later, open it from Launchpad or Spotlight (⌘ Space, type "Earful"). You can delete the downloaded folder afterwards.

> **macOS says the app can't be opened?** Earful.app is built on your Mac by the installer, so this is rare. If it happens, right-click Earful.app → **Open** → **Open**.

## First-time setup

Open **Settings** (bottom left). Each section is a list of boxes: **box 1 is used first**, and the next box is only tried if the one above fails (wrong key, over its limit, busy). Every box has a **Test** button.

**1. AI writer (required):** writes the scripts and storyboards. Pick one:

| Option | Cost | Notes |
|---|---|---|
| **OpenRouter, free models** | Free | Easiest start. Free key; about 50 requests a day. An episode or video uses a few requests. |
| **Google Gemini** | Low cost; free tier available | Fast and good. The same key also works for Gemini voices and pictures. |
| **OpenAI**, **Anthropic (Claude)**, **Groq**, **OpenRouter** | Pay per use | Paste the key; the default model is filled in for you. |
| **Ollama** or **LM Studio** | Free, offline | Runs on your Mac. Install [Ollama](https://ollama.com), run `ollama pull llama3.1:8b`, pick "Ollama (local)". |
| **Custom** | Depends | Any OpenAI-compatible server: set its address and model. |

**2. Voices (optional):** without any setup, Earful uses **Kokoro**, free natural voices that run on your Mac (9 languages). For the most expressive voices (they act out every line), add an **online voice** service: Google Gemini, OpenAI, ElevenLabs or Microsoft Azure. For Persian there are also free local voices (Settings → Persian voices on your Mac).

**3. Pictures for videos (optional):** with nothing set up, Earful uses **Pollinations** (free, no key; slow when busy). For better and more reliable pictures add **Google Gemini** (recommended: it also keeps characters consistent in Professional videos), **Cloudflare Workers AI** (free daily allowance), **OpenAI** or **Higgsfield**.

**4. Video clips (optional):** to animate shots in Professional videos, add **Higgsfield** with its API Key ID and Secret.

That's it. Click **+ New Episode** or **+ New Video** and describe a topic.

## Getting API keys

You create the accounts and keys yourself; Earful never creates accounts or buys anything for you. Paste each key into its box in Settings. **Keep keys private**: anyone with a key can spend from that account.

| Service | Used for | Where to get a key | Notes |
|---|---|---|---|
| OpenRouter | AI writer (free models, or paid ones) | [openrouter.ai/settings/keys](https://openrouter.ai/settings/keys) | Free models need no credit. |
| Google Gemini | AI writer, voices, pictures | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) | Has a free tier; pictures and voices are paid. |
| OpenAI | AI writer, voices, pictures | [platform.openai.com/api-keys](https://platform.openai.com/api-keys) | Needs prepaid credit. |
| Anthropic | AI writer | [console.anthropic.com](https://console.anthropic.com/) | |
| Groq | AI writer (fast, open models) | [console.groq.com/keys](https://console.groq.com/keys) | Free tier available. |
| ElevenLabs | Voices (70+ languages) | [elevenlabs.io](https://elevenlabs.io/) → Profile → API keys | |
| Microsoft Azure Speech | Voices (Persian: Dilara, Farid) | [portal.azure.com](https://portal.azure.com/) → create a Speech resource → Keys and Endpoint | Needs the key **and** the region (e.g. westeurope). Free monthly allowance. |
| Cloudflare Workers AI | Pictures (free daily allowance) | [dash.cloudflare.com](https://dash.cloudflare.com/) → AI → Workers AI → Use REST API | Needs an API token **and** your Account ID. |
| Higgsfield | Pictures (Soul) and video clips | [cloud.higgsfield.ai](https://cloud.higgsfield.ai/) | Needs the **API Key ID and Secret**. The API has its own dollar balance, separate from a higgsfield.ai plan. |
| Pollinations | Pictures | No key needed | An optional free key from [auth.pollinations.ai](https://auth.pollinations.ai/) makes it faster. |

## What it costs

Earful itself is free. You pay only the AI services you choose, at their prices, from your own accounts. Every episode and video shows a **Cost** line with an estimate, broken down by service (from public list prices; free tiers and credits aren't counted).

Rough examples:
- **A 10-minute podcast** with a paid writer and online voices: about $0.05–0.50. With the free OpenRouter writer and Kokoro voices: **free**.
- **A 1-minute video** with Gemini pictures and an online narrator: about $0.30–0.60. With free Pollinations pictures: a few cents.
- **Animated clips** (Professional videos): paid per second of clip, roughly $0.10–0.25 a second depending on the model, so about $3 for five 5-second clips.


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
### Good to know

- **Backups:** every AI writer, voice, picture and clip service is its own box with its own provider, model and key. **+ Add a backup** adds another, which can be a different provider (e.g. Gemini first, OpenAI second). Reorder with ↑, remove with the bin.
- **Go fully offline:** install [Ollama](https://ollama.com), run `ollama pull llama3.1:8b`, pick **Ollama (local)** as the writer and use Kokoro (or the local Persian) voices. Nothing then leaves your Mac. With 32 GB of memory or more, try a bigger model like `qwen3:32b`.
- **Natural delivery:** the writer gives every line a tone (excited, curious, thoughtful…) and writes punctuation for delivery; each tone changes speed, loudness and pauses.
- **Your files:** episodes are saved in `~/Music/Earful` (change it in Settings → Storage); videos in `~/Music/Earful/Videos/<video>/`, together with their pictures, narration, clips, an `assets/` folder (Professional videos) and a `manifest.json` production record.

## Privacy and security

- **No Earful server.** Earful runs entirely on your Mac. It talks only to the AI services **you** add, sending each one only what it needs: the writer gets your topic and material; a voice service gets the line being spoken; a picture service gets the picture description (and, for Professional videos with Gemini, the reference pictures).
- **Keys** are stored in `~/Library/Application Support/Earful/settings.json` with permissions so only your user account can read it. They are never shown in the app's page (only their last 4 characters), never written to logs (anything key-like in an error message is masked), and only sent to the service they belong to, in request headers.
- **The local app server** listens only on your own Mac (127.0.0.1, a new random port each launch) and needs a secret token that changes on every launch, so websites you visit can't control Earful. The page runs under a strict Content Security Policy.
- **Downloads:** optional local voice engines are downloaded from Hugging Face and the Python package index the first time you install them, into their own private folders.
- Found a security problem? Please see [SECURITY.md](SECURITY.md) and report it privately.

## Troubleshooting

| Problem | What to do |
|---|---|
| **"First, add an AI writer and its key"** | Settings → AI writer: pick a provider, paste the key, press **Test**. |
| **A Test says the key wasn't accepted** | Copy the key again (no spaces), check the account has credit, and that the key belongs to that service. |
| **"The AI writer's answer had no scenes"** | Try again, or add a second AI writer as a backup. The message quotes what the writer replied. |
| **Videos have abstract emoji pictures** | The free picture service was busy. Press **Try AI pictures again** on the video, or add Google Gemini or Cloudflare under Settings → Pictures. |
| **Characters look different from shot to shot** | Use Professional mode and put **Google Gemini first** under Settings → Pictures; it's the service that follows the reference pictures. |
| **Episodes save as .m4a, not .mp3** | Install ffmpeg (`brew install ffmpeg`) for MP3. |
| **Something else went wrong** | The log is at `~/Library/Logs/Earful.log`. Please [open an issue](https://github.com/Piaamhv/earful/issues) with the relevant lines (check they contain no keys; Earful masks them, but please look). |

### Run from source (any system)

```bash
git clone https://github.com/Piaamhv/earful.git
cd earful
python3 -m venv .venv && source .venv/bin/activate     # Python 3.11–3.13
pip install -r requirements.txt
python -m earful             # opens a window on macOS
python -m earful --browser   # or in your web browser (Linux, or if the window doesn't open)
```

On Linux, `pywebview` is skipped and Earful opens in your browser. Kokoro voices download on first use.

## Update and uninstall

- **Update:** download or `git pull` the newest version, quit Earful, and run `install.sh` again. Your settings, keys, episodes and videos are kept.
- **Uninstall:** delete `~/Applications/Earful.app` and the folder `~/Library/Application Support/Earful` (this removes your settings and keys). Your episodes and videos stay in `~/Music/Earful` until you delete them.

## Licences of models and voices

Earful's own code is MIT-licensed (see [LICENSE](LICENSE)). The models and services it can use have their own terms; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). In short:

- **Kokoro** voices (default): Apache-2.0.
- **Ava-82M** (Persian): Apache-2.0.
- **Chatterbox Persian** uses Gooya-Bozorg weights under **CC BY-NC**: fine for personal use, **not for commercial work**. Only copy voices you have permission to use.
- **Piper** voices: each voice has its own licence on its model card.
- **Online services** (OpenAI, Google, Anthropic, ElevenLabs, Azure, Cloudflare, Pollinations, Higgsfield…): their own terms of use apply to what you generate. Check them before commercial use.
- Music in podcasts and videos is composed by Earful itself, so it's yours to use. A song you add to a music video must be yours or licensed to you.

## Contributing

Bug reports, ideas and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for how to run Earful from source, how the code is organised, and how to run the tests. Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE) © 2026 Payam Hoveidi
