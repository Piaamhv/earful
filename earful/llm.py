"""One small client for every LLM Earful can use: OpenAI-style APIs and Anthropic."""
from __future__ import annotations

import json
import re
import time

import requests

from .config import PROVIDER_PRESETS, api_key_for


class LLMError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status

    @property
    def retryable(self) -> bool:
        return self.status == 429 or (self.status is not None and self.status >= 500)


class LLM:
    def __init__(self, settings: dict):
        preset = PROVIDER_PRESETS.get(settings.get("provider", "custom"), PROVIDER_PRESETS["custom"])
        self.kind = preset["kind"]
        self.base_url = (settings.get("base_url") or preset["base_url"]).rstrip("/")
        self.model = settings.get("model") or preset["model"]
        self.api_key = api_key_for(settings)
        self.temperature = float(settings.get("temperature", 0.8))
        if not self.base_url:
            raise LLMError("No API address set. Open Settings and pick a provider.")
        if not self.model:
            raise LLMError("No model set. Open Settings and type a model name.")
        if preset["needs_key"] and not self.api_key:
            raise LLMError(f"No API key for {preset['label']}. Open Settings and paste your key.")

    def chat(self, system: str, user: str, max_tokens: int = 4096) -> str:
        last_error = None
        for attempt in range(3):
            try:
                if self.kind == "anthropic":
                    return self._anthropic(system, user, max_tokens)
                return self._openai(system, user, max_tokens)
            except requests.RequestException as exc:  # network blips: try again
                last_error = exc
            except LLMError as exc:
                if not exc.retryable:
                    raise
                last_error = exc
            time.sleep(2 * (attempt + 1))
        raise LLMError(f"The LLM did not answer after 3 tries: {last_error}")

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
        r = requests.post(f"{self.base_url}/chat/completions", headers=headers, json=body, timeout=300)
        if r.status_code >= 400:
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
