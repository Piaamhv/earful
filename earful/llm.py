"""One small client for every LLM Earful can use: OpenAI-style APIs and Anthropic."""
from __future__ import annotations

import json
import re

import requests

from . import costs, jobctl
from .config import PROVIDER_PRESETS
from .connections import usable_writer, writers


FREE_ROUTER = "openrouter/free"


class LLMError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status

    @property
    def retryable(self) -> bool:
        return self.status == 429 or (self.status is not None and self.status >= 500)


def _label(conn: dict) -> str:
    return PROVIDER_PRESETS[conn["provider"]]["label"]


class LLM:
    """Your AI writers, tried in order: connection 1 for every request, the next only when it fails."""

    def __init__(self, settings: dict, only: dict | None = None):
        self.temperature = float(settings.get("temperature", 0.8))
        found = [only] if only else writers(settings)
        self.conns = [c for c in found if usable_writer(c) and c.get("base_url") and c.get("model")]
        if not self.conns:
            first = found[0] if found else None
            if first and not first.get("model"):
                raise LLMError("No model set for the AI writer. Open Settings and type a model name.")
            if first and not first.get("base_url"):
                raise LLMError("No API address set for the AI writer. Open Settings and pick a provider.")
            label = _label(first) if first else "the AI writer"
            raise LLMError(f"No API key for {label}. Open Settings and paste your key.")
        self.conn = self.conns[0]

    def chat(self, system: str, user: str, max_tokens: int = 4096) -> str:
        """Every call starts with writer 1. Only if it fails is writer 2 tried, then 3… If they all
        failed because they were busy, wait and go round again (3 rounds)."""
        errors: list[str] = []
        for attempt in range(3):
            errors, any_busy = [], False
            for i, conn in enumerate(self.conns):
                self.conn = conn
                try:
                    if PROVIDER_PRESETS[conn["provider"]]["kind"] == "anthropic":
                        return self._anthropic(conn, system, user, max_tokens)
                    return self._openai(conn, system, user, max_tokens)
                except requests.RequestException as exc:  # couldn't reach it: another provider may work
                    why, busy = f"couldn't connect ({exc.__class__.__name__})", True
                except LLMError as exc:
                    why, busy = str(exc), exc.retryable or exc.status is None
                any_busy = any_busy or busy
                name = f"{i + 1} ({_label(conn)})" if len(self.conns) > 1 else _label(conn)
                errors.append(f"{name}: {why[:300]}")
                print(f"(AI writer {name} failed: {why[:200]})")
                if i + 1 < len(self.conns):
                    jobctl.status(f"· AI writer {i + 1} ({_label(conn)}) failed, trying {i + 2} ({_label(self.conns[i + 1])})…")
            if not any_busy:  # every writer refused for good (wrong key, missing model…): waiting won't help
                break
            jobctl.wait(2 * (attempt + 1))
        self.conn = self.conns[0]
        if len(self.conns) == 1:
            raise LLMError(f"The AI writer failed: {errors[-1] if errors else 'no answer'}")
        raise LLMError("None of your AI writers worked:\n" + "\n".join(errors))

    def _openai(self, conn: dict, system: str, user: str, max_tokens: int) -> str:
        headers = {"Content-Type": "application/json"}
        if conn.get("key"):
            headers["Authorization"] = f"Bearer {conn['key']}"
        body = {
            "model": conn["model"],
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": self.temperature,
            "max_tokens": max_tokens,
        }
        free = PROVIDER_PRESETS[conn["provider"]].get("free")
        if conn["provider"].startswith("openrouter"):
            body["usage"] = {"include": True}  # OpenRouter then reports the exact cost of the call
        if free and conn["model"] != FREE_ROUTER:
            # A chosen free model can be busy or retired: let OpenRouter fall back to any other free model.
            body["models"] = [conn["model"], FREE_ROUTER]
        base = conn["base_url"].rstrip("/")
        r = requests.post(f"{base}/chat/completions", headers=headers, json=body, timeout=300)
        if r.status_code >= 400:
            if free and r.status_code == 429:
                raise LLMError("OpenRouter's free models are over their limit for now (free accounts get about 50 requests "
                               f"a day, 20 a minute). ({r.text[:200]})", 429)
            raise LLMError(f"HTTP {r.status_code} from {base}: {r.text[:400]}", r.status_code)
        try:
            data = r.json()
            text = data["choices"][0]["message"]["content"] or ""
            usage = data.get("usage") or {}
            costs.writer(conn["provider"], _label(conn), data.get("model") or conn["model"], usage.get("prompt_tokens", 0),
                         usage.get("completion_tokens", 0), usage.get("cost") if conn["provider"].startswith("openrouter") else None)
            return text
        except (KeyError, IndexError, ValueError) as exc:
            raise LLMError(f"Unexpected answer from the LLM: {r.text[:400]}", 502) from exc

    def _anthropic(self, conn: dict, system: str, user: str, max_tokens: int) -> str:
        headers = {
            "x-api-key": conn.get("key", ""),
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        body = {
            "model": conn["model"],
            "system": system,
            "max_tokens": max_tokens,
            "temperature": min(self.temperature, 1.0),
            "messages": [{"role": "user", "content": user}],
        }
        r = requests.post(f"{conn['base_url'].rstrip('/')}/messages", headers=headers, json=body, timeout=300)
        if r.status_code >= 400:
            raise LLMError(f"HTTP {r.status_code} from Anthropic: {r.text[:400]}", r.status_code)
        data = r.json()
        usage = data.get("usage") or {}
        costs.writer(conn["provider"], _label(conn), conn["model"], usage.get("input_tokens", 0), usage.get("output_tokens", 0))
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
