"""Camera-based hand gesture control (scroll / click) for RADHA.

Renders a self-contained component that opens the webcam, runs MediaPipe Hands
in the browser, and scrolls the page when the index finger moves. Nothing is
uploaded; everything stays local.
"""

from __future__ import annotations

from pathlib import Path

import streamlit.components.v1 as components

_HTML = (Path(__file__).resolve().parent / "components" / "gesture" / "index.html").read_text(encoding="utf-8")


def render(height: int = 260) -> None:
    components.html(_HTML, height=height, scrolling=False)