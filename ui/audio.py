"""Play audio without the native control bar.

Streamlit's ``st.audio`` shows a full player (play, scrub, volume, menu) which
clutters the interface. This helper injects a hidden ``<audio autoplay>`` element
so speech just plays, but only when ``autoplay`` is true: on ordinary reruns the
clip is not replayed.
"""

from __future__ import annotations

import streamlit.components.v1 as components


def play_audio_b64(audio_b64: str, mime: str = "audio/mpeg", autoplay: bool = True) -> None:
    if not audio_b64 or not autoplay:
        return
    src = f"data:{mime};base64,{audio_b64}"
    components.html(
        f"""
        <audio autoplay style="display:none">
          <source src="{src}" type="{mime}">
        </audio>
        """,
        height=0,
    )
