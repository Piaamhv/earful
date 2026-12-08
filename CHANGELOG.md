# Earful changelog

## 0.14.1 (2026-12-08)

**Earful is now open source** (MIT licence), with everything needed to set it up yourself.
- **New README**: what you need, step-by-step install, first-time setup, where to get each API key, what things cost, troubleshooting, running from source, updating and uninstalling.
- **New files**: `LICENSE` (MIT), `SECURITY.md` (how to report a problem privately, and how Earful protects your keys and files), `CONTRIBUTING.md` (how the code is organised and how to help), `THIRD_PARTY_NOTICES.md` (the licences of the libraries, models and voices Earful uses; note the Persian Gooya voice is non-commercial).
- **Automatic tests**: `tests/` checks the app's protections and core logic without network or keys, and runs on GitHub for every change.

**Safety hardening**
- The local server now sends strict browser security rules (Content Security Policy, no framing, no referrer, no caching of API answers) and compares its secret token in constant time.
- Error messages from AI, voice, picture and clip services have anything that looks like a key or token masked before they're shown or logged.
- Web pages you add as a source must be http(s) and are capped at 25 MB.
- Voice clip names and studio file paths are checked more strictly.


## 0.14.0 (2026-12-07)

**New: Professional videos** (New Video → Production → Professional)
A real production pipeline instead of one picture per scene:
1. **Pre-production**: after the storyboard, your AI writer acts as production designer, casting director and director of photography. It fixes a **visual style**, casts **up to 3 characters** (exact age, face, hair and clothing), designs **up to 4 sets** and **up to 3 key props**, and plans every shot: who and what is in it, the framing (wide, medium, close-up…), the action, the camera and subject movement, and whether it should move.
2. **Assets, in the video's own folder**: a reference picture for each, in `assets/characters/`, `assets/locations/` and `assets/props/` (character sheets show a full-body view and a portrait), plus `assets/assets.json`, an index of every asset, its description, the exact prompt and who made it.
3. **Shots drawn from the assets**: each shot's picture is made with its cast, set and prop pictures as references, so the same people, clothes, places and objects appear in every shot. This works with **Google Gemini** as your first picture service (other services get the written descriptions).
4. **Animated shots**: the key shots (or every shot, or none: your choice) are turned into **5–10 second moving clips** by **Higgsfield** (Kling 2.5 by default; Hailuo 2.3 and any other image-to-video model path from console.higgsfield.ai work too). Clips are saved in `clips/` and play in the video, slowed slightly or held on their last frame when a scene runs longer. A shot whose clip fails stays a picture with a camera move, and the video page says why.
- **The video page** shows the production: the visual style, and a card per character, set and prop with its picture and description. **Edit a description**, ask for a **New picture**, or **Use my picture** (a photo of the real product, a portrait you may use); the shots that use it are redrawn on the next render. Each shot shows its framing, who's in it, its action and movement, and an **Animate** switch.
- **Make it professional**: any existing studio video can be upgraded from its page.

**New: Higgsfield**
- **Settings → Video clips**: add Higgsfield with your **API Key ID and Secret** (from cloud.higgsfield.ai). **Test** checks the key without making a clip, so it costs nothing.
- Higgsfield's **Soul** model is also available as a picture service.
- Clips appear in the cost overview. Higgsfield's API has its own dollar balance, separate from a higgsfield.ai plan; models without a published per-second price show as "price unknown".


## 0.13.0 (2026-12-07)

**New style: How it works (3D)**, modelled on engineering explainer channels:
- **One subject, shown properly**: the AI writer fixes one main subject (same design and colours throughout) and every picture shows exactly what that moment explains: the whole thing first, then cutaways, transparent and exploded views, and close-ups of the part being discussed, colour-coded.
- **Chapters**: 3–6 chapters, each opening with a full **orange chapter card** ("2 of 6 · Battery Pack") over the picture, then a **chapter tag** in the corner.
- **Captions that type on**: one bold line per scene, two colours: "**Battery Pack** | Most expensive part".
- **Part labels**: up to two names of the parts in view, appearing as they're explained.
- New picture style **3D explainer (clean studio renders)**: bright, sharp, photorealistic 3D on a clean gradient background. Defaults to YouTube 16:9, about 2½ minutes, quiet ambient music.
- Edit each scene's chapter, caption and labels on the video page.

**Better pictures everywhere**
- **Far fewer "Earful's own drawings"**: when the free picture service is busy, Earful now keeps trying for longer (up to five rounds with growing pauses, instead of giving up after a few seconds), and at the end goes back once more for any picture it had to draw itself.
- If some still had to be drawn, the video page says how many, with a **Try AI pictures again** button that redoes only those.
- **Same subject in every picture with Google Gemini**: when Gemini makes the pictures, the video's first picture is sent along as a reference, so later scenes keep the same object, design and style.
- "Cinematic photo" no longer asks for a shallow depth of field, which made pictures blurry and dark; it now asks for a sharp, well-lit subject.


## 0.12.1 (2026-12-07)

**Fixed: "The AI writer didn't return any scenes"**
- **Google Gemini Flash** (Earful's default writer) thinks before it answers, and that thinking came out of the same budget as the answer. On a big storyboard it could use it all and send back an **empty answer**, which Earful then "repaired" into nothing. Now Earful keeps Gemini Flash's thinking short (about 1,000 tokens), and an empty answer counts as a failure: Earful tries again, or moves to your backup writer.
- A reply that was **cut off** is asked for again with twice the room (instead of being patched and losing scenes).
- Scenes are found even when the writer **names or wraps them differently** (e.g. inside "storyboard", "Scenes", or as a plain list), puts them in a code block, or adds chatter around them.
- If the storyboard still has no scenes, Earful **asks once more** with a stricter reminder. If that fails too, the message shows **what the writer actually replied**, so the reason is visible.
- Episodes (outline and script) read the writer's answers the same tolerant way.
- More room for long answers: storyboards up to 8,000 tokens, music-video shot lists up to 9,000.


## 0.12.0 (2026-12-07)

**Fixed: the noisy background sound in videos (and episodes)**
- The **cinematic strings warbled more and more** through every long note (their vibrato was calculated wrongly, so the pitch wobble grew with time). That smeared into a noisy, wavering sound under Storytelling videos and cinematic episodes. Now the vibrato is steady.
- **Less hiss**: hi-hats and shakers are softer at the top, and lo-fi's vinyl hiss and crackle are much quieter (hiss above 5 kHz is down about 13×).
- **No more pumping**: music used to jump up and down between every scene's narration. Now it dips smoothly under the voice, stays down through short pauses and comes back up gently.
- **Better balance**: music sits about 20 dB under the voice; every scene's narration is at the same level; peaks are rounded off softly instead of turning the whole video down.
- **Cleaner audio quality**: videos now have 48 kHz stereo sound (was 24 kHz mono), with click-free edges on every narration clip. Your own song is used at full quality; if it's shorter than the video it repeats with a smooth crossfade instead of a hard jump.
- Sharper picture: H.264 at CRF 18 (was 20).

**New: music videos (New Video → Music video)**, following a proven music-video production method:
- **Your song, complete and untouched**: it plays from its first second to its last. It isn't cut, looped, faded early or mixed with anything. The video is exactly as long as the song.
- **Earful listens first**: length, sample rate and channels, tempo (with how sure it is), beats, the louder and quieter parts and where the sound changes. These become a **song map** (intro, verse, chorus, bridge, outro; names are guesses).
- **A plan before pictures**: your AI writer writes a short **story idea** (what it's about, what changes, a recurring image, why the ending lands), a **continuity description** (characters, clothes, places, palette) that's added to every picture request so they stay consistent, and a **shot list** with one picture per musical phrase and varied framing (wide, medium, portrait, detail, overhead…). Lyrics are optional and guide the imagery.
- **Cut to the music**: each picture becomes 1–4 shots (wide, push-in, close-up on its most detailed part, pan), cut on the song's strong beats. Loud parts get quicker hard cuts and a small push on the beat; quiet parts get longer, slower shots and soft dissolves. Fades in from black and out over the song's last moments.
- The video page shows the **song map** (coloured by energy, with a mark where each picture starts), the story idea, and each scene's time and section. Edit a scene, get a new picture, add or remove scenes (the song is re-divided), then re-render.

**New for every studio video**
- **Checked after rendering**: Earful reads the finished file and confirms video and audio are both there, at the right size and length. For music videos it also checks the song's ending is intact. The result shows under the cost (✓ or ⚠ with the reason).
- **Production record**: a manifest.json next to each video lists the plan, every picture request exactly as sent, which service made each picture, the shots and timings, the export settings (including when close-ups are enlarged), and the check result.
- **Consistent pictures**: storyboards now include a continuity description that's added to every picture request. Earful's offline designer keeps one colour palette per video.
- Fixed: "New picture" could fail with "No such file" on a video whose scenes folder didn't exist yet.


## 0.11.0 (2026-12-07)

**New: the video studio (Sidebar → New Video)**
- Make a video from scratch, like an episode but with pictures. Describe a topic (and add notes, links or files), and Earful:
  1. writes a **storyboard**: scenes with narration, on-screen text and a picture idea (your AI writer);
  2. records the **narration** with the narrator you pick (or none: music and text only);
  3. makes a **picture for every scene** (see Pictures below);
  4. composes **music** for the mood, quietly under the voice, or uses **your own song**;
  5. **cuts it together**: slow camera moves over each picture, transitions, titles, bullet points, numbers and word-by-word captions.
- **Styles**, each setting the rest to suit it: **Storytelling**, **Presentation** (slides with a title and key points that appear one by one), **Explainer**, **Top list** (numbered, punchy), **News brief** (headline bar) and **Quotes & ideas** (big words, no voice).
- **Choose everything**: format (Reel 9:16, YouTube 16:9, Square 1:1), length (15 s to 5 min), picture style (cinematic photo, natural photo, illustration, 3D, anime, watercolour, dark neon, minimal), cuts (smooth crossfade, fast cuts, slide, fade through black), music, narrator, language (Persian included) and captions.
- **Edit afterwards**: every scene's narration, heading, key points and picture idea; reorder, remove or add scenes; ask for a **new picture**; change format, picture style, cuts, music, narrator or captions; then **Re-render** (only what changed is redone; tick "New pictures for every scene" for a fresh set).
- Videos are saved in your episodes folder under Videos/, with their pictures and narration. The Videos page lists studio videos and episode clips.

**New: pictures for videos (Settings → Pictures for videos)**
- Picture services, tried in order like voices: **Pollinations** (free, no key needed), **Cloudflare Workers AI** (about 230 free pictures a day with a free account), **Google Gemini "Nano Banana"** and **OpenAI**. With none added, free Pollinations is used.
- **Earful's own designer**: if every service fails (or you choose it), Earful draws the picture itself on your Mac: abstract artwork in the scene's colours with an emoji for the scene, no AI and no internet. A video always gets made.
- Each picture service has a **Test** button. Pictures show up in the cost overview.


## 0.10.0 (2026-12-06)

**New: videos (Reels, TikTok, Shorts, YouTube, square posts)**
- New **Videos** section in the sidebar, and a **Make video** button on every episode.
- Formats: **Reel / TikTok / Shorts (9:16)**, **YouTube (16:9)** and **square post (1:1)**, in full HD.
- Each video shows the episode's colours and title, sound bars that move with the voices, the speaker's name, and **big captions that light up word by word** as they're spoken. Persian captions run right to left with joined letters. Captions can be turned off.
- Clip: the **best 30, 60 or 90 seconds** (your AI writer reads the transcript and picks the most gripping moment, and the video shows why), the first minute, or the whole episode. Clips end at a natural break.
- Videos are made on your Mac (about 3× faster than real time) and follow along in the sidebar like episodes, with Cancel. Watch them in the app, show them in Finder, or delete them. They're saved in the episode's folder under videos/.

**New: what each episode cost**
- The episode page has a **Cost** row (≈ $0.04, say). Tap it for the breakdown: each AI writer and voice service, with tokens, characters, spoken time and price.
- Prices come from the providers' public list prices (checked 2026-12-06). OpenRouter reports its exact cost; local voices and Ollama are free. Free tiers, credits and plan allowances aren't counted, so it's an estimate. A video's "best moment" pick adds its own small line.

**New: styles set the rest for you**
- Picking a style sets **length, number of hosts, music mood, how the music is used and speaking speed** to suit it, e.g. Storytelling: 15 min, cinematic music, 0.95×; Quick briefing: 5 min solo with news-style breaks. A note says what changed; you can still change anything.
- "Save as my own style" now remembers your current length, hosts, music and speed too.

**Fixed**
- The first episode you make after opening Earful now opens by itself when it's ready.


## 0.9.0 (2026-12-06)

**New: backups that can be a different provider**
- **AI writer:** every box is a complete connection: **provider, model, address and API key**. Add as many as you like with **+ Add a backup AI writer**, e.g. Google Gemini first and OpenAI second, or a paid model first and "OpenRouter, free models" as the backup.
- **Online voices:** every box is a voice service: **Google Gemini, OpenAI, ElevenLabs or Microsoft Azure**, with its own key (and region for Azure). Add backups with **+ Add a backup voice service**.
- Box 1 is used for every request (every script call, every spoken line). Box 2 is used only when box 1 fails (key refused, over its limit, busy, down, model missing), then box 3. The next request starts with box 1 again.
- When a backup voice service reads a line, it uses a **similar voice**: same gender, and always the same stand-in for the same host, so the two hosts still sound different.
- Each box has its own **Test** button (✓ works / ✕ and the reason), **↑** to move it up and a bin to remove it. Box changes save as you go.
- The episode card says when Earful switches, e.g. "voice 1 (Google Gemini) failed, trying 2 (OpenAI)…".
- If every box fails, the message lists each one and why.

**New voice services**
- **OpenAI** voices (gpt-4o-mini-tts, 13 voices such as Coral, Nova, Ash, Onyx), acted out with the line's tone.
- **ElevenLabs** voices (eleven_v3 by default, 70+ languages including Persian), with tone tags such as [excited].
- **Azure** now also offers multilingual voices (Ava, Andrew, Emma, Brian) for languages other than Persian.
- Host voice menus list the voices of the services in your list, in your order.

**Changed**
- Settings: the separate "Gemini voices" and "Persian voices online (Azure)" sections are replaced by **Online voices**.
- Your existing settings carry over: each saved AI-writer key becomes a writer box, and your Gemini and Azure keys become voice-service boxes.


## 0.8.1 (2026-12-06)

**Easier API keys in Settings**
- Every key now has **its own box**, labelled Key 1 (tried first), Key 2 (backup), and so on.
- **+ Add API key** opens a new empty box. Paste a key and press Enter, or just click away: it's saved.
- Each box has buttons to **delete** the key (bin), **move it up** (↑) and **show what you type** (eye). An empty box you opened can be closed the same way.
- Saved keys show as ••••abcd. **Type into a saved key's box to replace it.**
- Keys left typed in a box are saved when you press Done or Test.
- After Test, each box says ✓ works or ✕ failed.


## 0.8.0 (2026-12-06)

**New: several API keys per service, with automatic switching**
- Settings now takes a **list of keys** for the AI writer, Gemini voices and Azure voices. Add as many as you like, remove them, and reorder them with ↑.
- **Key 1 is always tried first.** Earful uses key 2 only when key 1 fails for that request (key not accepted, over its limit or out of quota, or the service is busy), then key 3, and so on. The next request starts with key 1 again.
- The episode card says when it switches, e.g. "Gemini key 1 is over its limit or busy, trying key 2…".
- If every key is refused, you get one clear message ("None of your keys was accepted") instead of retries. If every key is busy, Earful waits and goes round again.
- **Test** checks each key on its own and marks it ✓ or ✕ in the list.
- Keys never go to the app's page: it only sees the last 4 characters (••••abcd). Keys saved by older versions are kept as key 1.

**New: OpenRouter's free models**
- New AI writer provider **"OpenRouter, free models"**: $0 per request, with a free key from openrouter.ai/settings/keys. It shares your OpenRouter keys.
- The default model is **openrouter/free**, which lets OpenRouter pick a free model for each request. The Model field also lists every free model available right now. If the one you chose is busy, another free model answers.
- Free accounts get about 50 requests a day (20 a minute), and an episode uses several. When that runs out, Earful says so plainly.


## 0.7.1 (2026-12-05)

**Fixed**
- **Cancel works at any moment.** Before, Cancel was only checked between lines, so an episode stuck on one line (a busy or rate-limited Gemini, or a slow or frozen local voice) couldn't be cancelled, and every new episode queued behind it. Now Cancel stops it within a second: it interrupts Gemini's retry waits and shuts down a local voice engine mid-line.
- **A slow line no longer looks frozen.** The card shows what the voice is doing, e.g. "Gemini is busy or over its limit, retrying in 30 s (2/6)…" or "Chatterbox Persian working 40 s…".
- Gemini voice requests now time out after 60 seconds instead of 120.


## 0.7.0 (2026-12-05)

**New**
- **Listen while it's being made**: as soon as a few seconds are recorded, the episode's card in the sidebar shows **▶ Listen so far**. It plays what's ready in the player (voices only; music is added at the end), so you can decide early and press **Cancel** if it's not what you wanted.
  - Click again to pick up the newest audio and carry on where you were. When you reach the end and more is ready, it keeps going by itself.
  - If the episode finishes while you're listening, playback switches to the finished episode (with music) at the same spot.
- **Version next to the logo** (e.g. "v0.7.0"), so you always know which version you're running.

**Under the hood**
- New `GET /preview/<job id>.wav` (token-protected like `/audio`), jobs report `recorded_sec`, and `/api/bootstrap` returns `version`.


## 0.6.0 (2026-12-05)

**New: Gemini voices, the most expressive option (Persian and 100+ languages)**
- Google's **Gemini 3.8 Flash TTS**, using the same Gemini API key as the AI writer (or one added under Settings → Gemini voices). 30 voices, e.g. Sulafat (warm), Puck (upbeat), Fenrir (excitable).
- Every line is acted out: its tone becomes a direction ("excited and energetic, full of passion", "genuinely surprised", "thoughtful"…), and Persian lines ask for a natural Tehrani accent.
- With a Gemini key, new Persian episodes default to two Gemini hosts. Gemini voices are also offered for every other language, after the free local ones.
- Settings → Gemini voices: key field and a Test button. Falls back to older Gemini speech models automatically, and waits and retries when Google is busy.

**New: music made for each podcast**
- Music is now a menu: Off, **Match the style** (new default), Lo-fi, Ambient, Cinematic, Jazzy, News, Playful, Upbeat, Calm.
- Each mood has its own instruments and groove: lo-fi electric piano with vinyl crackle, ambient pads and bells, cinematic strings with timpani, jazzy walking bass and brushes, a news pulse, playful marimba and claps.
- "Match the style" picks the mood from the show's style (Storytelling → cinematic, Interview → jazzy, Quick briefing → news, Explain like I'm 12 → playful, Deep dive and lectures → ambient, others → lo-fi).
- Every episode gets its own key, tempo, chord progression and melody (seeded from its title), so no two episodes sound the same. The chosen mood is saved as `music_mood` in episode.json.

**Fixed**
- Persian episodes could hang forever when queued behind others: if a local voice (Ava) was still installing or stuck, the job waited on it with no end, and every later episode waited too. Now:
  - A job waiting for an install shows that install's progress, and gives up with a clear message instead of waiting forever.
  - Local voice engines time out (45 min for the first model load, 10 min per line) and report their last message instead of hanging.
  - The engine can no longer swallow Earful's requests if one of its libraries asks a question on the command line.
  - Installs in Settings show live download progress from the engine.


## 0.5.0 (2026-12-04)

**New: natural Persian voices that run on your Mac (no account, no key)**
- **Ava** ([Ava-82M](https://huggingface.co/xmanii/Ava-82M), Apache-2.0): a natural, fast Persian voice. Now the default Persian voice. Installs once (about 1.5 GB) the first time you use or preview it.
- **Chatterbox Persian** (Chatterbox with [Gooya-Bozorg v1.5](https://huggingface.co/Reza2kn/Gooya-Bozorg-v1.5) Persian weights, non-commercial licence): the most natural option, with emotion. Each line's tone sets how expressive it sounds. Slower than Ava. Installs once (about 5 GB) from Settings → Persian voices on your Mac.
- **Your own host voices**: add a 5–15 second clip of clear Persian speech (WAV, MP3, M4A voice memo or FLAC) in Settings, and Chatterbox speaks in that voice. Built-in voices: Gooya (conversational, calm, mixed) and Ava's voice.
- Settings shows install progress for each engine. Previewing a voice that isn't installed starts its install.
- Persian defaults: two Chatterbox voices once it's installed, otherwise Ava plus a second voice. Azure (Dilara, Farid) and the basic Piper voices are still there.

**How it works**
- Each engine gets its own private Python environment (in Application Support/Earful/engines), so its PyTorch libraries never clash with Earful's own. Earful talks to it through a small worker process (`tts_worker.py`) that stays loaded while you make an episode.


## 0.4.0 (2026-12-04)

**New**
- **Natural Persian voices** with Microsoft Azure: Dilara (female) and Farid (male). Add an Azure Speech key and region in Settings (the free tier covers about 500,000 characters a month). Each line's tone is carried by Azure prosody (speed, pitch, volume). The offline Piper voices stay as a fallback, now labelled "offline, basic".
- **Music breaks**: short cuts to music between topics, like a radio show. Under Music, choose what music is used for: Background, Breaks or Both. The AI writer places the breaks (after the opening, between big topics, before the wrap-up) and follows your wishes, e.g. "one music break after the intro" in "Anything else?". Hosts can lead into and come back from a break.


## 0.3.0 (2026-12-04)

**New**
- **Persian (Farsi)**: the writer produces natural spoken Persian, voiced by local Piper voices (Amir, Gyro, Ganji, Ganji literary, Reza & Ibrahim, Magnolia). Persian transcripts read right to left.
- **Voices match the language**: picking a language shows only voices for it (e.g. Spanish voices for Spanish).
- **Projects**, like Claude projects: group related episodes; each project has instructions applied to every episode in it and knowledge files (PDFs, notes) every episode can draw on. Move episodes between projects from the episode page.
- **Background music**: Off / Calm / Upbeat. Generated on the Mac (no music files or licences), with a short intro, quieter while people talk, and an outro.
- **Keep listening while creating**: episodes are made in the background, shown as progress cards in the sidebar with Cancel. Several requests queue up and run one after another. When one finishes you get a notice with an "Open" button; playback is never interrupted.
- **More expressive delivery**: every line gets a tone (excited, curious, amused, surprised, warm, thoughtful, serious) that adjusts speed, loudness and the pause before it; quick reactions come in fast and topics get a breath between them. The writer is told to write reactions and punctuation the voices can act on.

**Removed**
- macOS built-in voices (they sounded robotic next to Kokoro).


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
