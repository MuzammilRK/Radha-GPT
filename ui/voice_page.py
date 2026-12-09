"""Voice console: speak, hear, and see the tone RADHA is using.

The recorder is our own component rather than ``st.audio_input`` because the
built-in one fails silently when a browser blocks the microphone. Here the
browser reports the real reason, the level meter proves the mic is live, and a
pause ends the turn without another click.
"""

from __future__ import annotations

import base64
from typing import Any

import streamlit as st

from ui import api_client as api
from ui import profile_page, recorder, theme, three_orb

TONE_COLOUR = {
    "calm": "#22d3ee",
    "warm": "#ff5ca8",
    "playful": "#fbbf24",
    "focused": "#a855f7",
    "empathetic": "#7c5cff",
}
TONE_LABEL = {
    "calm": "calm",
    "warm": "warm",
    "playful": "playful",
    "focused": "focused",
    "empathetic": "gentle",
}


def _settings() -> dict[str, Any]:
    try:
        return api.get("/settings")
    except api.ApiError:
        return {}


def _opts() -> dict[str, Any]:
    voice = _settings().get("voice") or {}
    return st.session_state.setdefault(
        "voice_opts",
        {
            "voice_id": voice.get("voice_id", ""),
            "model": voice.get("model", "eleven_turbo_v2_5"),
            "manual": False,
            "stability": 0.45,
            "similarity": 0.8,
            "style": 0.32,
            "speed": 1.0,
        },
    )


def _ask(message: str) -> None:
    opts = _opts()
    payload: dict[str, Any] = {
        "message": message,
        "session_id": st.session_state.setdefault("voice_session", "main"),
        "speak": True,
    }
    if opts["voice_id"]:
        payload["voice_id"] = opts["voice_id"]
    if opts["manual"]:
        payload["settings"] = {
            "stability": opts["stability"],
            "similarity_boost": opts["similarity"],
            "style": opts["style"],
            "speed": opts["speed"],
            "use_speaker_boost": True,
        }
    with st.spinner("RADHA is thinking…"):
        try:
            result = api.post("/voice/chat", payload, headers=profile_page.headers())
        except api.ApiError as exc:
            st.error(str(exc))
            return
    st.session_state["voice_last"] = result
    st.session_state["voice_fresh"] = True
    st.session_state["voice_chain"] = st.session_state.get("voice_chain", 0) + 1
    if result.get("error"):
        st.warning(f"Spoken reply unavailable: {result['error']}")
    st.rerun()


def _listen(key: str) -> None:
    """Take one recorded turn: transcribe it, answer it, speak it."""
    autostart = bool(st.session_state.get("voice_autostart"))
    st.session_state["voice_autostart"] = False
    clip = recorder.recorder(key=key, autostart=autostart)
    if not clip:
        return
    data = base64.b64decode(clip["audio_b64"])
    digest = base64.b64encode(data[:64]).decode("ascii") + str(len(data))
    if digest == st.session_state.get("voice_audio_digest"):
        return
    st.session_state["voice_audio_digest"] = digest
    with st.spinner("Listening…"):
        try:
            heard = api.transcribe(clip.get("filename", "speech.webm"), data, clip.get("mime", "audio/webm"))
        except api.ApiError as exc:
            st.error(f"Transcription failed: {exc}")
            return
    said = (heard or {}).get("text", "").strip()
    if not said:
        st.caption("I didn't catch any words in that clip. Try again a little closer to the mic.")
        return
    st.session_state["voice_heard"] = said
    _ask(said)


def _tone_chip(emotion: str) -> str:
    colour = TONE_COLOUR.get(emotion, "#22d3ee")
    label = TONE_LABEL.get(emotion, emotion)
    return (
        f"<span style='display:inline-flex;align-items:center;gap:6px;padding:3px 10px;"
        f"border-radius:999px;border:1px solid {colour}55;background:{colour}18;"
        f"color:{colour};font:600 11px/1.4 Inter,sans-serif;text-transform:lowercase'>"
        f"<span style='width:6px;height:6px;border-radius:50%;background:{colour};"
        f"box-shadow:0 0 8px {colour}'></span>{label}</span>"
    )


def _last_reply() -> dict[str, Any] | None:
    return st.session_state.get("voice_last")


def page_voice() -> None:
    try:
        status = api.get("/voice/status")
    except api.ApiError:
        status = {}
    ready = bool(status.get("configured"))
    audio = ((_last_reply() or {}).get("audio") or {}).get("audio_base64")
    last = _last_reply()
    orb_state = "speaking" if last and last.get("audio") else "idle"

    theme.header(
        "Voice console",
        "Speak normally. RADHA stops when you pause, answers from live state, and changes her "
        "tone to match the moment — calm for facts, warm for small talk, playful for a joke.",
        eyebrow="voice link",
        badges=[
            ("elevenlabs connected" if ready else "voice key missing", "ok" if ready else "warn"),
            (f"voice {str(status.get('voice_id', ''))[:8]}", "info"),
            (f"brain {status.get('brain', 'local')}", "info"),
            (f"{status.get('seconds_cached', 0)}s cached", "idle"),
        ],
    )
    if not ready:
        st.error(
            "No ElevenLabs key is configured, so speech in and out are disabled. "
            "Add ELEVENLABS_API_KEY to .env and restart the API."
        )

    left, right = st.columns([1.3, 1], gap="large")

    with left:
        three_orb.render(orb_state, height=230, label="radha voice core", audio_b64=audio)

        chain = st.session_state.get("voice_chain", 0)
        _listen(f"mic-{chain}")

        heard = st.session_state.get("voice_heard")
        if heard:
            st.caption(f"Heard · “{heard}”")

        cols = st.columns([1, 1])
        if cols[0].button("Speak again", type="primary", use_container_width=True):
            st.session_state["voice_autostart"] = True
            st.rerun()
        if cols[1].button("Stop playback", use_container_width=True):
            st.session_state.pop("voice_last", None)
            st.rerun()

        with st.expander("Upload a recording instead"):
            upload = st.file_uploader("Audio file", type=["webm", "wav", "mp3", "m4a", "ogg"])
            if upload is not None:
                if st.button("Transcribe this file", key="upload-transcribe"):
                    with st.spinner("Listening…"):
                        try:
                            heard_file = api.transcribe(
                                upload.name, upload.getvalue(), upload.type or "audio/wav"
                            )
                        except api.ApiError as exc:
                            st.error(str(exc))
                            heard_file = None
                    if heard_file and heard_file.get("text"):
                        st.session_state["voice_heard"] = heard_file["text"]
                        _ask(heard_file["text"])

        with st.form("voice-type", clear_on_submit=True):
            typed = st.text_input(
                "Type instead",
                placeholder="What is waiting for my approval?",
                label_visibility="collapsed",
            )
            sent = st.form_submit_button("Send", type="primary")
        if sent and typed.strip():
            _ask(typed.strip())

        quick = st.columns(4)
        prompts = [
            ("Status", "Give me a status"),
            ("Battery", "How is my battery?"),
            ("Open browser", "open browser"),
            ("Look up", "Search for the latest on AI agents"),
        ]
        for col, (label, prompt) in zip(quick, prompts):
            if col.button(label, key=f"quick-{label}"):
                _ask(prompt)

        if last:
            tone = last.get("emotion", "warm")
            st.markdown(_tone_chip(tone), unsafe_allow_html=True)
            st.markdown(
                f"<div class='radha-msg radha' style='margin-top:.45rem'>"
                f"<div class='who'>R</div><div class='bubble'>{last.get('text', '')}"
                f"<div class='meta'>intent · {last.get('intent', '')} · tone · {tone} · "
                f"{last.get('latency_ms', 0)}ms</div></div></div>",
                unsafe_allow_html=True,
            )
            action = last.get("action") or {}
            if action:
                st.caption(
                    f"Action · {'done' if action.get('ok') else 'blocked'} · "
                    f"{action.get('label') or action.get('kind', '')}"
                )
            if last.get("sources"):
                st.caption("Sources · " + " · ".join(last["sources"][:3]))
            if last.get("predictions"):
                st.caption(
                    "Likely next · "
                    + " · ".join(
                        f"{item.get('label')} ({round(float(item.get('confidence', 0)) * 100)}%)"
                        for item in last["predictions"][:2]
                    )
                )
            if last.get("audio"):
                fresh = st.session_state.pop("voice_fresh", False)
                from ui import audio as audio_player
                audio_player.play_audio_b64(last["audio"]["audio_base64"], autoplay=fresh)
                st.caption(
                    f"{last['audio']['seconds']}s · {last['audio']['characters']} characters"
                )
            st.caption(
                "Say a command and it runs — open browser, open notepad, open downloads. "
                "Only sentences that start with search, what or tell go to the web."
            )
            st.caption(
                "Mic blocked? Allow microphone access for 127.0.0.1 in the browser's site "
                "settings — the recorder will tell you if something else is wrong."
            )

    with right:
        with st.container(border=True):
            st.markdown("**Voice & audio**")
            opts = _opts()
            st.caption(f"Voice · {opts.get('voice_id', '')[:12] or 'default'} · {opts.get('model', '')}")
            st.caption("Change voice, model and tuning in Settings.")
            st.toggle(
                "Manual tuning",
                key="voice_manual_ui",
                value=opts["manual"],
                help="Off lets RADHA pick stability, style and pace from the emotion of the turn.",
                on_change=lambda: opts.__setitem__("manual", st.session_state["voice_manual_ui"]),
            )
            if opts["manual"]:
                opts["stability"] = st.slider("Stability", 0.0, 1.0, float(opts["stability"]), 0.05)
                opts["style"] = st.slider("Expressiveness", 0.0, 1.0, float(opts["style"]), 0.05)
                opts["similarity"] = st.slider("Clarity", 0.0, 1.0, float(opts["similarity"]), 0.05)
                opts["speed"] = st.slider("Pace", 0.8, 1.2, float(opts.get("speed", 1.0)), 0.02)

        with st.container(border=True):
            st.markdown("**Conversation**")
            session = st.session_state.get("voice_session", "main")
            try:
                turns = api.get("/voice/turns", session_id=session)
            except api.ApiError:
                turns = []
            st.caption(f"{len(turns)} turns stored · session {session}")
            if st.button("Clear this conversation"):
                try:
                    api.post(f"/voice/session/clear?session_id={session}")
                except api.ApiError as exc:
                    st.error(str(exc))
                st.session_state.pop("voice_last", None)
                st.session_state.pop("voice_heard", None)
                st.rerun()
            st.caption(
                "Spoken commands read approvals but never approve one. "
                "Set RADHA_VOICE_APPROVALS=true to allow voice approval."
            )

    theme.section("Transcript", "newest last")
    if not turns:
        theme.empty("Say something to begin. The transcript is stored in SQLite and survives reloads.")
    for turn in turns[-16:]:
        meta = turn.get("created_at", "")
        if turn.get("latency_ms"):
            meta += f" · {round(turn['latency_ms'])}ms"
        theme.chat_message(turn["role"], turn["text"], meta)

    with st.expander("All voice conversations"):
        try:
            all_turns = api.get("/voice/turns", all_sessions=True, limit=100)
        except api.ApiError:
            all_turns = []
        st.caption(f"{len(all_turns)} turns across all sessions")
        for turn in all_turns[-40:]:
            meta = f"{turn.get('session_id', '')} · {turn.get('created_at', '')}"
            if turn.get("latency_ms"):
                meta += f" · {round(turn['latency_ms'])}ms"
            theme.chat_message(turn["role"], turn["text"], meta)
