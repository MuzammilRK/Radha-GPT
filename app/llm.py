"""LLM access with an offline deterministic fallback.

The app never depends on the model being available: when no API key is set,
callers fall back to rule-based logic. When a key is configured, responses are
cached in SQLite so repeated demo runs do not pay twice.
"""

from __future__ import annotations

import hashlib

import httpx

from app import config, repo


class LLMUnavailable(RuntimeError):
    """Raised when the model cannot be reached and no cached answer exists."""


def available() -> bool:
    return bool(config.llm_api_key())


def complete(system: str, user: str, *, temperature: float = 0.2, json_mode: bool = False) -> str:
    if not available():
        raise LLMUnavailable("no OPENAI_API_KEY configured")

    key = hashlib.sha256(
        f"{config.llm_model()}|{system}|{user}|{temperature}|{json_mode}".encode()
    ).hexdigest()
    cached = repo.cache_get(key)
    if cached is not None:
        return cached

    payload: dict = {
        "model": config.llm_model(),
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    try:
        response = httpx.post(
            f"{config.llm_base_url()}/chat/completions",
            headers={
                "Authorization": f"Bearer {config.llm_api_key()}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=config.llm_timeout(),
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
    except (httpx.HTTPError, KeyError, IndexError) as exc:
        raise LLMUnavailable(str(exc)) from exc

    repo.cache_put(key, content)
    return content
