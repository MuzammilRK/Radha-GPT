"""Microphone component for the voice console.

Streamlit's built-in audio input is a black box: when a browser blocks the mic
it simply returns nothing, which is exactly the "speech recognition is not
working" symptom. This component is explicit instead — it asks for the mic,
shows a level meter, reports the actual error (blocked, missing device, no
API), and stops itself after a pause so a turn is one tap.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit.components.v1 as components

_COMPONENT = components.declare_component(
    "radha_recorder",
    path=str(Path(__file__).parent / "components" / "recorder"),
)


def recorder(key: str = "radha-mic", *, autostart: bool = False) -> dict[str, Any] | None:
    """Return {audio_b64, mime, duration_ms, peak, filename} or None.

    ``autostart`` opens the microphone as soon as the component mounts, which is
    what makes a second spoken turn a single click instead of a hunt for the mic.
    """
    value = _COMPONENT(key=key, default=None, autostart=autostart)
    return value if isinstance(value, dict) and value.get("audio_b64") else None
