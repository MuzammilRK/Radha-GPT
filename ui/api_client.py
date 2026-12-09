"""Thin HTTP client used by the Streamlit interface."""

from __future__ import annotations

import os
from typing import Any

import requests

BASE_URL = os.environ.get("RADHA_API_BASE", "http://127.0.0.1:8000").rstrip("/")


class ApiError(RuntimeError):
    pass


def _request(method: str, path: str, **kwargs: Any) -> requests.Response:
    try:
        response = requests.request(method, f"{BASE_URL}{path}", timeout=120, **kwargs)
    except requests.RequestException as exc:
        raise ApiError(
            f"Could not reach the API at {BASE_URL}. Start it with `python -m app` "
            f"in another terminal. ({exc})"
        ) from exc
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        raise ApiError(str(detail))
    return response


def get(
    path: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    **query: Any,
) -> Any:
    return _request(
        "GET", path, params={**(params or {}), **query}, headers=headers
    ).json()


def get_text(
    path: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    **query: Any,
) -> str:
    return _request(
        "GET", path, params={**(params or {}), **query}, headers=headers
    ).text


def post(
    path: str,
    json: Any | None = None,
    *,
    headers: dict[str, str] | None = None,
    files: dict[str, Any] | None = None,
) -> Any:
    return _request(
        "POST",
        path,
        json=json if json is not None else ({} if files is None else None),
        headers=headers,
        files=files,
    ).json()


def put(path: str, json: Any | None = None, *, headers: dict[str, str] | None = None) -> Any:
    return _request("PUT", path, json=json if json is not None else {}, headers=headers).json()


def patch(path: str, json: Any | None = None, *, headers: dict[str, str] | None = None) -> Any:
    return _request("PATCH", path, json=json if json is not None else {}, headers=headers).json()


def upload(run_id: str, filename: str, data: bytes) -> Any:
    files = {"file": (filename, data)}
    return _request("POST", f"/runs/{run_id}/files", files=files).json()


def transcribe(filename: str, data: bytes, content_type: str = "audio/wav") -> Any:
    files = {"file": (filename, data, content_type)}
    return _request("POST", "/voice/transcribe", files=files).json()
