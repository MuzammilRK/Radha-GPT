"""Vapi as an optional voice brain.

The server key talks to ``api.vapi.ai`` (assistants, chat); the public client
key is what a browser SDK uses to join a call. Both are configured in ``.env``.

Vapi needs a payment method for chat and calls. When the account refuses a
request, the failure is cached for a few minutes so the caller falls back to
the local model instead of paying that latency on every turn.
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from app import config, repo

_COOLDOWN = 300.0
_FAILED_AT = 0.0
_FAILED_REASON = ""


class VapiUnavailable(RuntimeError):
    """Vapi is not configured, or the account refused the request."""


def available() -> bool:
    return bool(config.vapi_api_key())


def _cooldown_active() -> bool:
    return bool(_FAILED_REASON) and (time.time() - _FAILED_AT) < _COOLDOWN


def _fail(message: str) -> None:
    global _FAILED_AT, _FAILED_REASON
    _FAILED_AT = time.time()
    _FAILED_REASON = message[:300]
    raise VapiUnavailable(_FAILED_REASON)


def _request(method: str, path: str, **kwargs: Any) -> httpx.Response:
    return httpx.request(
        method,
        f"{config.vapi_base_url()}{path}",
        headers={
            "Authorization": f"Bearer {config.vapi_api_key()}",
            "Content-Type": "application/json",
        },
        **kwargs,
    )


def _assistant_id() -> str:
    """The stored choice, else the configured one, else the account's first."""
    for candidate in (
        repo.get_settings().get("vapi_assistant_id", ""),
        config.vapi_assistant_id(),
    ):
        if str(candidate or "").strip():
            return str(candidate).strip()
    try:
        response = _request("GET", "/assistant?limit=1", timeout=15.0)
        response.raise_for_status()
        items = response.json() or []
    except (httpx.HTTPError, ValueError) as exc:
        _fail(f"could not list Vapi assistants: {exc}")
    if not items:
        _fail("this Vapi account has no assistant yet; create one in the Vapi dashboard")
    assistant_id = str(items[0].get("id"))
    repo.set_setting("vapi_assistant_id", assistant_id)
    return assistant_id


def chat(system_prompt: str, message: str) -> str:
    """One turn through Vapi's chat API, with RADHA's prompt in place."""
    if not available():
        raise VapiUnavailable("VAPI_API_KEY is not set")
    if _cooldown_active():
        raise VapiUnavailable(_FAILED_REASON)

    payload = {
        "assistantId": _assistant_id(),
        "assistantOverrides": {
            "firstMessage": None,
            "model": {
                "provider": "openai",
                "model": config.vapi_model(),
                "temperature": 0.6,
                "messages": [{"role": "system", "content": system_prompt}],
            },
        },
        "input": [{"role": "user", "content": message}],
    }
    try:
        response = _request("POST", "/chat", json=payload, timeout=config.vapi_timeout())
    except httpx.HTTPError as exc:
        _fail(f"Vapi is unreachable: {exc}")

    if response.status_code >= 400:
        try:
            body = response.json()
            detail = str(body.get("message") or body.get("error") or "")
        except ValueError:
            detail = (response.text or "")[:200]
        _fail(f"Vapi returned HTTP {response.status_code}: {detail}".strip())

    try:
        text = (response.json().get("output") or "").strip()
    except ValueError as exc:
        _fail(f"Vapi sent an unreadable reply: {exc}")
    if not text:
        _fail("Vapi returned an empty reply")
    return text


def status() -> dict[str, Any]:
    """What the UI should say about the Vapi link, without spending credits."""
    return {
        "configured": available(),
        "public_key_set": bool(config.vapi_public_key()),
        "assistant_id": config.vapi_assistant_id()
        or str(repo.get_settings().get("vapi_assistant_id", "") or ""),
        "model": config.vapi_model(),
        "reachable": available() and not _cooldown_active(),
        "error": _FAILED_REASON if _cooldown_active() else "",
    }
