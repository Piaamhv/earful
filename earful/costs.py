"""What an episode cost: every AI-writer call and every online voice line is counted while the episode is
made, then priced from the providers' public list prices (OpenRouter tells us its exact cost).

It's an estimate: free tiers, credits, plan allowances and discounts aren't known to Earful. Voices and
writers that run on your Mac cost nothing. Prices checked 2026-12-06; update PRICES when they change."""
from __future__ import annotations

import threading
from datetime import datetime

PRICES_CHECKED = "2026-12-06"

# AI writers: model name prefix -> (USD per 1M input tokens, USD per 1M output tokens). Longest prefix wins.
LLM_PRICES = {
    "claude-opus-5": (4.0, 20.0), "claude-sonnet-5": (2.0, 10.0), "claude-haiku-4": (1.0, 5.0),
    "anthropic/claude-opus-5": (4.0, 20.0), "anthropic/claude-sonnet-5": (2.0, 10.0),
    "gemini-3.8-flash": (0.75, 3.75), "gemini-3.5-flash": (0.75, 4.5), "gemini-2.5-flash": (0.30, 2.50),
    "gpt-4o-mini": (0.15, 0.60), "gpt-4o": (2.50, 10.0),
    "llama-3.3-70b": (0.59, 0.79),
}
FREE_PROVIDERS = {"ollama", "lmstudio", "openrouter_free"}

# Online voices.
GEMINI_TTS = (0.50, 9.00)          # USD per 1M text tokens in, per 1M audio tokens out (Gemini 3.8 Flash TTS, 2026)
GEMINI_AUDIO_TOKENS_PER_SEC = 25   # used only when Google doesn't report the tokens
OPENAI_TTS_PER_MIN = 0.015         # gpt-4o-mini-tts, OpenAI's own per-minute estimate
ELEVEN_PER_1K_CHARS = {"eleven_v3": 0.08, "eleven_v4": 0.08, "eleven_multilingual": 0.08, "default": 0.04}
AZURE_PER_1M_CHARS = 15.0          # Neural voices (0.5M characters free each month aren't counted)

_local = threading.local()


def begin() -> None:
    """Start counting for this thread (one job)."""
    _local.items = []


def end() -> list[dict]:
    items = getattr(_local, "items", None) or []
    _local.items = None
    return items


def _add(item: dict) -> None:
    items = getattr(_local, "items", None)
    if items is not None:
        items.append(item)


def _llm_price(model: str) -> tuple[float, float] | None:
    m = (model or "").lower()
    best = None
    for prefix, price in LLM_PRICES.items():
        if m.startswith(prefix) and (best is None or len(prefix) > len(best[0])):
            best = (prefix, price)
    return best[1] if best else None


def writer(provider: str, label: str, model: str, tokens_in: int, tokens_out: int, usd: float | None = None) -> None:
    """One AI-writer call. usd: the provider's own figure, when it gives one (OpenRouter)."""
    if usd is None:
        if provider in FREE_PROVIDERS or (model or "").endswith(":free") or model == "openrouter/free":
            usd = 0.0
        else:
            price = _llm_price(model)
            usd = (tokens_in * price[0] + tokens_out * price[1]) / 1e6 if price else None
    _add({"kind": "writer", "service": label, "model": model, "in": int(tokens_in or 0), "out": int(tokens_out or 0), "usd": usd})


def voice(service: str, label: str, model: str, chars: int = 0, seconds: float = 0.0,
          tokens_in: int | None = None, tokens_out: int | None = None) -> None:
    """One spoken line from an online voice service."""
    usd = None
    if service == "gemini":
        t_in = tokens_in if tokens_in is not None else chars / 4
        t_out = tokens_out if tokens_out is not None else seconds * GEMINI_AUDIO_TOKENS_PER_SEC
        usd = (t_in * GEMINI_TTS[0] + t_out * GEMINI_TTS[1]) / 1e6
    elif service == "openai":
        usd = seconds / 60 * OPENAI_TTS_PER_MIN
    elif service == "elevenlabs":
        rate = next((v for k, v in ELEVEN_PER_1K_CHARS.items() if (model or "").startswith(k)), ELEVEN_PER_1K_CHARS["default"])
        usd = chars / 1000 * rate
    elif service == "azure":
        usd = chars / 1e6 * AZURE_PER_1M_CHARS
    _add({"kind": "voice", "service": label, "model": model or "", "chars": int(chars), "seconds": round(seconds, 2), "usd": usd})


IMAGE_PRICES = {"pollinations": 0.0, "cloudflare": 0.0, "gemini": 0.039, "openai": 0.042, "designer": 0.0}  # USD per picture


def image(service: str, label: str, model: str) -> None:
    """One picture for a video. Cloudflare: within its free daily allowance."""
    _add({"kind": "image", "service": label, "model": model or "", "usd": IMAGE_PRICES.get(service)})


# Picture-to-video clips, USD per second of clip (Higgsfield's published list prices, checked 2026-12-07).
# Models not listed here show as "price unknown" (a "+" on the total) rather than a guess.
CLIP_PRICES = {"ltx-2.5-pro": 0.17, "ltx/2.5/pro": 0.17, "pixverse-6": 0.115, "pixverse/6": 0.115, "grok-imagine-video-1.5": 0.25}


def clip(service: str, label: str, model: str, seconds: float) -> None:
    """One animated clip for a video."""
    rate = next((v for k, v in CLIP_PRICES.items() if k in (model or "").lower()), None)
    _add({"kind": "clip", "service": label, "model": model or "", "seconds": round(seconds, 2),
          "usd": None if rate is None else round(rate * seconds, 4)})


def summarize(items: list[dict], what: str) -> dict:
    """Group the counted calls into one cost record ("run") for an episode."""
    groups: dict[tuple, dict] = {}
    for it in items:
        key = (it["kind"], it["service"], it.get("model", ""))
        g = groups.setdefault(key, {"kind": it["kind"], "service": it["service"], "model": it.get("model", ""),
                                     "calls": 0, "in": 0, "out": 0, "chars": 0, "seconds": 0.0, "usd": 0.0, "unknown": False})
        g["calls"] += 1
        for f in ("in", "out", "chars", "seconds"):
            g[f] += it.get(f, 0) or 0
        if it["usd"] is None:
            g["unknown"] = True
        else:
            g["usd"] += it["usd"]
    lines = list(groups.values())
    for g in lines:
        g["usd"] = round(g["usd"], 5)
        g["seconds"] = round(g["seconds"], 1)
    return {"what": what, "when": datetime.now().isoformat(timespec="seconds"),
            "total_usd": round(sum(g["usd"] for g in lines), 5), "complete": not any(g["unknown"] for g in lines),
            "lines": lines, "prices_checked": PRICES_CHECKED}
