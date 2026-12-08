# Third-party notices

Earful's own code is under the [MIT License](LICENSE). It relies on the following open-source software, models and services, each under its own terms. Earful does not include any of the models in this repository: they are downloaded from their official sources when installed or first used.

## Python packages (installed from PyPI)

| Package | Licence |
|---|---|
| Flask | BSD-3-Clause |
| requests | Apache-2.0 |
| NumPy | BSD-3-Clause |
| soundfile (with libsndfile) | BSD-3-Clause (libsndfile: LGPL-2.1) |
| kokoro-onnx | MIT |
| pypdf | BSD-3-Clause |
| Beautiful Soup 4 | MIT |
| pywebview (macOS) | BSD-3-Clause |
| piper-tts | MIT (GPL-3.0 for some optional components; see the project) |
| Pillow | MIT-CMU (HPND) |
| imageio-ffmpeg (bundles an FFmpeg build) | BSD-2-Clause; FFmpeg is LGPL/GPL depending on the build |
| arabic-reshaper | MIT |
| python-bidi | LGPL-3.0 |
| fontTools | MIT |
| uv (used by the installer) | MIT / Apache-2.0 |

## Models and voices (downloaded on demand)

| Model | Source | Licence |
|---|---|---|
| Kokoro-82M (ONNX) and its voices | hexgrad / thewh1teagle (kokoro-onnx) | Apache-2.0 |
| Ava-82M (Persian) | huggingface.co/xmanii/Ava-82M | Apache-2.0 |
| Chatterbox (Resemble AI) | github.com/resemble-ai/chatterbox | MIT |
| Gooya-Bozorg v1.5 Persian weights for Chatterbox | huggingface.co/Reza2kn/Gooya-Bozorg-v1.5 | **CC BY-NC 4.0: not for commercial use** |
| Piper voices | huggingface.co/rhasspy/piper-voices | Per voice: see each voice's model card |

Voice cloning (Chatterbox voice clips): only use recordings of people who agreed to it.

## Online services (optional, with your own account)

OpenAI, Google (Gemini), Anthropic, OpenRouter (and the models it routes to), Groq, ElevenLabs, Microsoft Azure Speech, Cloudflare Workers AI, Pollinations and Higgsfield. Using them is subject to their own terms of service, usage policies and pricing, including what you may do with generated text, voices, pictures and video. Check them before commercial use.

## Fonts

Earful uses fonts installed on your system (e.g. Apple's system fonts, Noto, DejaVu); none are included in this repository.

## Music

Music in episodes and videos is synthesised by Earful's own code (`earful/music.py`); no samples or recordings are used.
