"""Where Earful keeps its settings, models and episodes, and how settings are saved."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _data_dir() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "Earful"


DATA_DIR = _data_dir()
MODELS_DIR = DATA_DIR / "models"
SETTINGS_FILE = DATA_DIR / "settings.json"
DEFAULT_EPISODES_DIR = Path.home() / "Music" / "Earful"

KOKORO_MODEL_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx"
KOKORO_VOICES_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin"
KOKORO_MODEL = MODELS_DIR / "kokoro-v1.0.onnx"
KOKORO_VOICES = MODELS_DIR / "voices-v1.0.bin"

# Ready-made LLM connections. Every "openai" kind speaks the OpenAI chat API,
# which OpenRouter, Gemini, Groq, Ollama and LM Studio all offer too.
PROVIDER_PRESETS = {
    "openai": {"label": "OpenAI", "kind": "openai", "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini", "needs_key": True},
    "anthropic": {"label": "Anthropic (Claude)", "kind": "anthropic", "base_url": "https://api.anthropic.com/v1", "model": "claude-sonnet-5-5", "needs_key": True},
    "openrouter": {"label": "OpenRouter", "kind": "openai", "base_url": "https://openrouter.ai/api/v1", "model": "anthropic/claude-sonnet-5.5", "needs_key": True},
    # Free models on OpenRouter, $0 per request. "openrouter/free" picks a free model for each request.
    # Same keys as "openrouter" (it's the same account).
    "openrouter_free": {"label": "OpenRouter, free models", "kind": "openai", "base_url": "https://openrouter.ai/api/v1",
                        "model": "openrouter/free", "needs_key": True, "key_slot": "openrouter", "free": True},
    "gemini": {"label": "Google Gemini", "kind": "openai", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "model": "gemini-2.5-flash", "needs_key": True},
    "groq": {"label": "Groq", "kind": "openai", "base_url": "https://api.groq.com/openai/v1", "model": "llama-3.3-70b-versatile", "needs_key": True},
    "ollama": {"label": "Ollama (local)", "kind": "openai", "base_url": "http://localhost:11434/v1", "model": "llama3.1:8b", "needs_key": False},
    "lmstudio": {"label": "LM Studio (local)", "kind": "openai", "base_url": "http://localhost:1234/v1", "model": "local-model", "needs_key": False},
    "custom": {"label": "Custom (OpenAI-compatible)", "kind": "openai", "base_url": "", "model": "", "needs_key": False},
}

DEFAULT_SETTINGS = {
    "provider": "openai",
    "base_url": PROVIDER_PRESETS["openai"]["base_url"],
    "model": PROVIDER_PRESETS["openai"]["model"],
    "api_keys": {},  # a list of keys per provider (tried in order), so switching back and forth keeps them
    "temperature": 0.8,
    "episodes_dir": str(DEFAULT_EPISODES_DIR),
    "custom_styles": [],
    "last": {},  # the form as it was last used, so the app opens where you left off
}


def load_settings() -> dict:
    settings = json.loads(json.dumps(DEFAULT_SETTINGS))
    if SETTINGS_FILE.exists():
        try:
            settings.update(json.loads(SETTINGS_FILE.read_text()))
        except (OSError, json.JSONDecodeError):
            pass
    return settings


def save_settings(settings: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings, indent=2))
    os.chmod(tmp, 0o600)  # API keys live here: readable by you only
    tmp.replace(SETTINGS_FILE)


def api_key_for(settings: dict) -> str:
    """The first key for the chosen provider (see keys.py for the full list and failover)."""
    from .keys import keys_for

    keys = keys_for(settings, key_slot(settings.get("provider", "")))
    return keys[0] if keys else ""


def key_slot(provider: str) -> str:
    """Which saved key list a provider uses (OpenRouter's free option shares OpenRouter's keys)."""
    return PROVIDER_PRESETS.get(provider, {}).get("key_slot") or provider


def episodes_dir(settings: dict) -> Path:
    path = Path(os.path.expanduser(settings.get("episodes_dir") or DEFAULT_EPISODES_DIR))
    path.mkdir(parents=True, exist_ok=True)
    return path
