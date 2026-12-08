# Security

## Reporting a problem

If you find a security issue (for example a way for a website to control Earful, read your API keys, or read or write files it shouldn't), **please don't open a public issue**. Instead use GitHub's private reporting: on this repository go to **Security → Report a vulnerability**.

Please include what you found, how to reproduce it, and which version (shown next to the logo in the app). You'll get a reply as soon as possible, and credit in the changelog if you'd like.

Supported versions: the latest release.

## How Earful protects you

Earful is a desktop app with no server of its own. The things worth protecting are your **API keys** (they can spend money), your **files**, and your **Mac**.

**API keys**
- Stored only in `~/Library/Application Support/Earful/settings.json`, written with file permissions `600` (only your user account can read it).
- Never sent to the app's page: the page only sees the last 4 characters of each key. A blank key field means "keep the saved key".
- Sent only to the service each key belongs to, in request headers (never in URLs).
- Anything that looks like a key or token is masked (`•••`) in error messages and in the log.

**The local app server** (the app's window talks to a small server on your own Mac)
- Listens on `127.0.0.1` only, on a random port chosen at each launch; it is never reachable from your network.
- Requires a random 32-character token, new at every launch, on every API call and media file (compared in constant time). Websites you visit can't guess it, and can't read it because of the browser's same-origin rules.
- Rejects requests whose `Host` isn't `127.0.0.1`/`localhost` (protects against DNS-rebinding attacks).
- Sends a strict Content Security Policy (scripts only from Earful itself, no framing, no outside connections), plus `nosniff`, `no-referrer` and `X-Frame-Options: DENY`.
- All text from AI services, web pages and your files is escaped before it's shown.

**Files**
- Episode, video, project and voice-clip names coming from the page are validated; media files are served with safe path joining, so nothing outside Earful's folders can be read or deleted through the app.
- Web links you add as material are fetched only over `http`/`https`, up to 25 MB.

**Third-party code and models**
- Python packages are installed from PyPI into Earful's private environment. The installer installs [uv](https://docs.astral.sh/uv/) from astral.sh if it's missing.
- Optional local voice engines (Ava, Chatterbox) are downloaded from Hugging Face into their own environments when you choose to install them.
- Earful uses `ffmpeg` (bundled through `imageio-ffmpeg`, or your own) to read and write audio and video.

## Things to know

- Material you give Earful (topics, files, web pages) is sent to the AI writer you chose; spoken lines go to your voice service; picture descriptions (and reference pictures in Professional videos) go to your picture service. Choose services whose privacy terms you're comfortable with, or use the offline options.
- Text from web pages or files could try to steer the AI writer ("prompt injection"). The worst it can do is change what's written in your episode or video: the writer's output is treated as text, never run as code.
- If you share your `settings.json`, logs or a screen recording of Settings, check they don't contain keys.
