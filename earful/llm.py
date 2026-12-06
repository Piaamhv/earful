"""One small client for every LLM Earful can use: OpenAI-style APIs and Anthropic."""
from __future__ import annotations

import json
import re
import time

import requests

from . import jobctl
from .config import PROVIDER_PRESETS, key_slot
from .keys import key_problem, keys_for, label


FREE_ROUTER = "openrouter/free"


class LLMError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status

    @property
    def retryable(self) -> bool:
        return self.status == 429 or (self.status is not None and self.status >= 500)

    @property
    def wrong_key(self) -> bool:
        return self.status in (401, 403) or (self.status == 400 and not self.retryable and key_problem(400, str(self)))


class LLM:
    def __init__(self, settings: dict):
        preset = PROVIDER_PRESETS.get(settings.get("provider", "custom"), PROVIDER_PRESETS["custom"])
        self.kind = preset["kind"]
        self.base_url = (settings.get("base_url") or preset["base_url"]).rstrip("/")
        self.model = settings.get("model") or preset["model"]
        self.keys = keys_for(settings, key_slot(settings.get("provider", "custom")))  # tried in order, key 1 first
        self.free = bool(preset.get("free"))
        self.api_key = self.keys[0] if self.keys else ""
        self.temperature = float(settings.get("temperature", 0.8))
        if not self.base_url:
            raise LLMError("No API address set. Open Settings and pick a provider.")
        if not self.model:
            raise LLMError("No model set. Open Settings and type a model name.")
        if preset["needs_key"] and not self.api_key:
            raise LLMError(f"No API key for {preset['label']}. Open Settings and paste your key.")

    def chat(self, system: str, user: str, max_tokens: int = 4096) -> str:
        """Every call starts with key 1. Only if it fails (wrong key, over its limit, busy) is key 2 tried,
        then key 3… If every key is busy, wait and go round again (3 rounds)."""
        keys = self.keys or [""]
        last_error = None
        for attempt in range(3):
            all_wrong = True
            for i, key in enumerate(keys):
                self.api_key = key
                try:
                    if self.kind == "anthropic":
                        return self._anthropic(system, user, max_tokens)
                    return self._openai(system, user, max_tokens)
                except requests.RequestException as exc:  # network blip: no point trying other keys now
                    last_error, all_wrong = exc, False
                    break
                except LLMError as exc:
                    if not (exc.retryable or exc.wrong_key or key_problem(exc.status, str(exc))):
                        raise  # a broken request: another key won't help
                    last_error = exc
                    all_wrong = all_wrong and exc.wrong_key
                    if i + 1 < len(keys):
                        why = "was not accepted" if exc.wrong_key else "is over its limit or busy"
                        print(f"(AI writer: {label(i, len(keys))} {why}; trying key {i + 2}.)")
                        jobctl.status(f"· AI writer {label(i, len(keys))} {why}, trying key {i + 2}…")
            if all_wrong:  # every key was refused: waiting won't fix that
                which = "None of your keys was" if len(keys) > 1 else "Your key wasn't"
                raise LLMError(f"{which} accepted. Check the API keys in Settings. ({last_error})", getattr(last_error, "status", None))
            jobctl.wait(2 * (attempt + 1))
        self.api_key = keys[0]
        tried = f" with {len(keys)} keys" if len(keys) > 1 else ""
        raise LLMError(f"The LLM did not answer after 3 tries{tried}: {last_error}")

    def _openai(self, system: str, user: str, max_tokens: int) -> str:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": self.temperature,
            "max_tokens": max_tokens,
        }
        if self.free and self.model != FREE_ROUTER:
            # A chosen free model can be busy or retired: let OpenRouter fall back to any other free model.
            body["models"] = [self.model, FREE_ROUTER]
        r = requests.post(f"{self.base_url}/chat/completions", headers=headers, json=body, timeout=300)
        if r.status_code >= 400:
            if self.free and r.status_code == 429:
                raise LLMError("OpenRouter's free models are over their limit for now (free accounts get about 50 requests "
                               f"a day, 20 a minute). Try again later, or pick another provider. ({r.text[:200]})", 429)
            raise LLMError(f"HTTP {r.status_code} from {self.base_url}: {r.text[:400]}", r.status_code)
        try:
            return r.json()["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, ValueError) as exc:
            raise LLMError(f"Unexpected answer from the LLM: {r.text[:400]}") from exc

    def _anthropic(self, system: str, user: str, max_tokens: int) -> str:
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        body = {
            "model": self.model,
            "system": system,
            "max_tokens": max_tokens,
            "temperature": min(self.temperature, 1.0),
            "messages": [{"role": "user", "content": user}],
        }
        r = requests.post(f"{self.base_url}/messages", headers=headers, json=body, timeout=300)
        if r.status_code >= 400:
            raise LLMError(f"HTTP {r.status_code} from Anthropic: {r.text[:400]}", r.status_code)
        data = r.json()
        return "".join(block.get("text", "") for block in data.get("content", []) if block.get("type") == "text")

    def chat_json(self, system: str, user: str, max_tokens: int = 4096) -> dict:
        """Ask for JSON; if the reply isn't valid JSON, ask once more to fix it."""
        text = self.chat(system, user, max_tokens)
        try:
            return parse_json(text)
        except ValueError:
            fix = self.chat(
                "You repair broken JSON. Reply with valid JSON only, no commentary.",
                f"Make this valid JSON, keeping its content:\n\n{text}",
                max_tokens,
            )
            return parse_json(fix)


def parse_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)  # strip code fences
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            pass
    raise ValueError("No valid JSON in the reply")
