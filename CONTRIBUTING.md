# Contributing to Earful

Thanks for helping! Bug reports, ideas, translations and pull requests are all welcome.

## Report a bug or ask for a feature

[Open an issue](https://github.com/Piaamhv/earful/issues) with:
- what you did, what you expected, and what happened;
- your Earful version (next to the logo) and macOS version;
- the relevant lines from `~/Library/Logs/Earful.log`. Earful masks anything that looks like a key, but please check before posting.

Security problems: please report them privately instead (see [SECURITY.md](SECURITY.md)).

## Run from source

```bash
git clone https://github.com/Piaamhv/earful.git
cd earful
python3 -m venv .venv && source .venv/bin/activate     # Python 3.11–3.13
pip install -r requirements.txt pytest
python -m earful --browser                             # opens in your browser; drop --browser for the Mac window
```

Your development copy uses the same settings as an installed Earful (`~/Library/Application Support/Earful/settings.json`). To keep them apart, run with a different home folder: `HOME=/tmp/earful-dev python -m earful --browser`.

## Run the tests

```bash
python -m pytest -q
```

The tests need no network or keys, and use a temporary home folder. They cover the local server's protections (token, host check, headers, path checks), key handling, and core logic. Please add a test with your change when you can. GitHub runs them on every push and pull request.

## How the code is organised

Plain Python (Flask) on a local server, plus one page of plain HTML, CSS and JavaScript (no build step).

| File | What it does |
|---|---|
| `earful/main.py` | Starts the local server and the Mac window (pywebview), or a browser tab. |
| `earful/server.py` | The local web server: every `/api/...` route, the token and host guard, security headers. |
| `earful/static/` | The app's page: `index.html`, `app.js`, `style.css`. |
| `earful/config.py` | Where settings, models and episodes live; AI writer presets. |
| `earful/connections.py` | Settings → the ordered lists of AI writers, voice, picture and clip services (keys never go to the page). |
| `earful/keys.py` | Key failover for older settings, and `redact()` (masks keys in errors and logs). |
| `earful/llm.py` | One client for all AI writers (OpenAI-compatible and Anthropic), with failover and tolerant JSON reading. |
| `earful/writer.py`, `episodes.py` | Podcast scripts, and making an episode end to end. |
| `earful/voices.py`, `online_voices.py`, `gemini_tts.py`, `localtts.py`, `tts_worker.py` | Local and online voices. |
| `earful/music.py` | Music composed for every episode and video (no samples, no licences). |
| `earful/studio.py` | The video studio: storyboard, pictures, narration, soundtrack, rendering. |
| `earful/production.py` | Professional videos: cast, sets and props, the assets folder, reference shots, animated clips. |
| `earful/images.py`, `higgsfield.py` | Picture services (and Earful's offline designer), Higgsfield pictures and clips. |
| `earful/songmap.py` | Song analysis for music videos (tempo, beats, sections). |
| `earful/video.py` | Short videos made from a podcast episode. |
| `earful/costs.py` | Cost estimates for each episode and video. |

## Guidelines

- **Never commit keys**, settings files, logs or generated media. `.gitignore` covers the usual ones; check `git diff` before committing.
- **Keys stay out of the page.** The page only gets `key_hint` (the last 4 characters). New services should follow `connections.py`.
- **Escape text** from AI services, web pages and files before putting it on the page (`escapeHtml` in `app.js`). Don't add inline `<script>` or `onclick=` attributes: the Content Security Policy blocks them.
- **Plain words in the app.** Short sentences, no jargon; the app is used by non-developers.
- Add a line to `CHANGELOG.md` under a new version for anything users will notice.
