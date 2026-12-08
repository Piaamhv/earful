"""Several API keys per service, used in order: every request tries key 1 first, and only when it
fails (wrong key, over its limit, service busy) does Earful try key 2 for that request, then key 3…

Keys live in settings["api_keys"][slot] as a list. A slot is an AI-writer provider id ("openai",
"gemini", …) or "azure". Gemini voices share the "gemini" slot with the Gemini AI writer."""
from __future__ import annotations

AZURE = "azure"


def keys_for(settings: dict, slot: str) -> list[str]:
    raw = (settings.get("api_keys") or {}).get(slot)
    if slot == AZURE and not raw:
        raw = settings.get("azure_key")  # saved by Earful 0.7 and older
    if isinstance(raw, str):
        raw = [raw]
    out = []
    for k in raw or []:
        k = (k or "").strip()
        if k and k not in out:
            out.append(k)
    return out


def set_keys(settings: dict, slot: str, keys: list[str]) -> None:
    clean = []
    for k in keys:
        k = (k or "").strip()
        if k and k not in clean:
            clean.append(k)
    settings.setdefault("api_keys", {})[slot] = clean
    if slot == AZURE:
        settings.pop("azure_key", None)


def add_key(settings: dict, slot: str, key: str) -> None:
    set_keys(settings, slot, keys_for(settings, slot) + [key])


def remove_key(settings: dict, slot: str, index: int) -> None:
    keys = keys_for(settings, slot)
    if 0 <= index < len(keys):
        keys.pop(index)
    set_keys(settings, slot, keys)


def replace_key(settings: dict, slot: str, index: int, key: str) -> None:
    keys = keys_for(settings, slot)
    if 0 <= index < len(keys) and (key or "").strip():
        keys[index] = key.strip()
    set_keys(settings, slot, keys)


def move_up(settings: dict, slot: str, index: int) -> None:
    keys = keys_for(settings, slot)
    if 0 < index < len(keys):
        keys[index - 1], keys[index] = keys[index], keys[index - 1]
    set_keys(settings, slot, keys)


def hint(key: str) -> str:
    """What the app shows for a saved key: never the key itself, only its last 4 characters."""
    return f"…{key[-4:]}" if len(key) > 8 else "…"


def hints(settings: dict) -> dict[str, list[str]]:
    slots = set((settings.get("api_keys") or {}).keys()) | {AZURE}
    return {slot: [hint(k) for k in keys_for(settings, slot)] for slot in slots}


def key_problem(status: int | None, text: str = "") -> bool:
    """True when another key could succeed where this one failed: the key is wrong, blocked or out of
    quota, or the service is busy for this key. False for a broken request (another key won't help)."""
    if status is None:  # couldn't reach the service at all: the next key won't help either
        return False
    if status in (401, 402, 403, 429) or status >= 500:
        return True
    low = (text or "").lower()
    return status == 400 and any(w in low for w in ("api key", "api_key", "apikey", "quota", "billing", "credit"))


def label(index: int, total: int) -> str:
    return f"key {index + 1}" if total > 1 else "your key"


_SECRET_PATTERNS = None


def redact(text: str) -> str:
    """Mask anything that looks like an API key or token, so it can't end up in a log, an error or the page."""
    import re

    global _SECRET_PATTERNS
    if _SECRET_PATTERNS is None:
        _SECRET_PATTERNS = [re.compile(p) for p in (
            r"sk-[A-Za-z0-9_\-]{12,}", r"AIza[0-9A-Za-z_\-]{20,}", r"gh[pousr]_[A-Za-z0-9]{20,}", r"xox[baprs]-[A-Za-z0-9-]{10,}",
            r"(?i)(key|token|secret|password|authorization)([\"'=:\s]+)(Bearer\s+|Key\s+)?[A-Za-z0-9_\-.:]{16,}")]
    for p in _SECRET_PATTERNS:
        text = p.sub(lambda m: (m.group(1) + m.group(2) + "•••") if m.lastindex and m.lastindex >= 2 else "•••", text)
    return text
