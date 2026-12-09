"""Sign in, the survey, and the digital twin's learned profile.

Signing in is optional: RADHA answers as a guest. A signed-in user gets the
survey, a personal prompt, and a page that shows exactly what has been learned
from their messages — with buttons to export or erase it.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from ui import api_client as api
from ui import theme


# --------------------------------------------------------------------- session


def token() -> str:
    return str(st.session_state.get("user_token") or "")


def headers() -> dict[str, str]:
    value = token()
    return {"X-Radha-User": value} if value else {}


def signed_in() -> bool:
    return bool(st.session_state.get("user"))


def _remember(payload: dict[str, Any]) -> None:
    st.session_state["user_token"] = payload.get("token", "")
    st.session_state["user"] = payload.get("user", {})
    st.session_state["user_survey_seen"] = False


def sign_out() -> None:
    try:
        api.post("/auth/logout", headers=headers())
    except api.ApiError:
        pass
    for key in ("user_token", "user", "user_survey_seen"):
        st.session_state.pop(key, None)


def _login_form(prefix: str) -> None:
    with st.form(f"{prefix}-login"):
        username = st.text_input("Username", key=f"{prefix}-login-user")
        password = st.text_input("Password", type="password", key=f"{prefix}-login-pass")
        submitted = st.form_submit_button("Sign in", type="primary", use_container_width=True)
    if not submitted:
        return
    if not username.strip() or not password:
        st.warning("Enter your username and password.")
        return
    try:
        _remember(api.post("/auth/login", {"username": username.strip(), "password": password}))
    except api.ApiError as exc:
        st.error(str(exc))
        return
    st.rerun()


def _register_form(prefix: str) -> None:
    with st.form(f"{prefix}-register"):
        name = st.text_input("What should I call you?", key=f"{prefix}-reg-name")
        username = st.text_input("Username", key=f"{prefix}-reg-user")
        password = st.text_input(
            "Password", type="password", key=f"{prefix}-reg-pass", help="At least 6 characters."
        )
        submitted = st.form_submit_button(
            "Create account", type="primary", use_container_width=True
        )
    if not submitted:
        return
    try:
        _remember(
            api.post(
                "/auth/register",
                {
                    "username": username.strip(),
                    "password": password,
                    "display_name": name.strip(),
                },
            )
        )
    except api.ApiError as exc:
        st.error(str(exc))
        return
    st.rerun()


# ---------------------------------------------------------------------- sidebar


def account_box() -> None:
    user = st.session_state.get("user") or {}
    if user:
        st.caption(f"Signed in · **{user.get('display_name') or user.get('username')}**")
        if not user.get("survey_done"):
            st.caption("Finish the survey in *My twin* to personalise RADHA.")
        if st.button("Sign out", key="sidebar-signout", use_container_width=True):
            sign_out()
            st.rerun()
        return
    with st.expander("Sign in · keep RADHA yours"):
        tab_in, tab_new = st.tabs(["Sign in", "Create account"])
        with tab_in:
            _login_form("side")
        with tab_new:
            _register_form("side")


# ----------------------------------------------------------------------- survey


def _survey_form(answers: dict[str, Any], questions: list[dict[str, Any]], key: str) -> None:
    with st.form(key):
        collected: dict[str, Any] = {}
        for question in questions:
            qid = question["id"]
            current = answers.get(qid, "")
            kind = question.get("kind")
            if kind == "multi":
                options = question["options"]
                saved = current if isinstance(current, list) else []
                collected[qid] = st.multiselect(
                    question["prompt"],
                    options,
                    default=[item for item in saved if item in options],
                    help=question.get("help"),
                )
            elif kind == "choice":
                options = question["options"]
                index = options.index(current) if current in options else 0
                collected[qid] = st.radio(
                    question["prompt"],
                    options,
                    index=index,
                    horizontal=True,
                    help=question.get("help"),
                )
            else:
                collected[qid] = st.text_input(
                    question["prompt"],
                    value=str(current or ""),
                    placeholder=question.get("placeholder", ""),
                    help=question.get("help"),
                )
        submitted = st.form_submit_button(
            "Save and personalise RADHA", type="primary", use_container_width=True
        )
    if not submitted:
        return
    try:
        user = api.post("/auth/survey", {"answers": collected}, headers=headers())
    except api.ApiError as exc:
        st.error(str(exc))
        return
    st.session_state["user"] = user
    st.session_state["user_survey_seen"] = True
    st.success("Saved. RADHA will use this from the next reply.")
    st.rerun()


# --------------------------------------------------------------------- the page


def _twin_dashboard(data: dict[str, Any]) -> None:
    twin = data.get("twin") or {}
    style = twin.get("style") or {}
    theme.kpis(
        [
            ("Messages learned", str(twin.get("messages", 0)), "the more, the sharper"),
            ("Average message", f"{style.get('avg_words', 0)} words", "your natural length"),
            ("Formality", f"{round(float(style.get('formality', 0)) * 100)}%", "learned, not asked"),
            ("Confidence", f"{round(float(twin.get('confidence', 0)) * 100)}%", "how well I know you"),
        ]
    )
    if twin.get("summary"):
        st.info(twin["summary"])

    left, right = st.columns(2, gap="large")
    with left:
        with st.container(border=True):
            st.markdown("**How you write**")
            rows = [
                ("Words per message", style.get("avg_words", 0)),
                ("Sentences per message", style.get("sentences_per_message", 0)),
                ("Starts lowercase", f"{round(float(style.get('lowercase_start', 0)) * 100)}%"),
                ("Phrased as a question", f"{round(float(style.get('questions', 0)) * 100)}%"),
                ("Contractions per message", style.get("contractions_per_message", 0)),
                ("Emoji per message", style.get("emoji_per_message", 0)),
                ("Usual time", twin.get("habit") or "not enough yet"),
            ]
            st.table(
                {
                    "pattern": [row[0] for row in rows],
                    "value": [str(row[1]) for row in rows],
                }
            )
            words = [term for term, _ in twin.get("top_words", [])]
            phrases = [term for term, _ in twin.get("top_phrases", [])]
            if words:
                st.caption("Words you reach for · " + ", ".join(words))
            if phrases:
                st.caption("Phrases · " + ", ".join(phrases))
            if twin.get("topics"):
                st.caption("Topics · " + ", ".join(twin["topics"]))
    with right:
        with st.container(border=True):
            st.markdown("**What I expect next**")
            predictions = twin.get("predictions") or []
            if not predictions:
                st.caption("A few more messages and patterns will show up here.")
            for item in predictions:
                confidence = round(float(item.get("confidence", 0)) * 100)
                st.caption(f"· {item.get('label')} — {confidence}% ({item.get('basis')})")
            st.caption("Suggestions only. Nothing runs without you asking.")
        with st.container(border=True):
            st.markdown("**Declared preferences**")
            declared = twin.get("declared") or {}
            if declared:
                st.caption(
                    " · ".join(f"{key}: {value}" for key, value in declared.items() if value)
                )
            else:
                st.caption("No survey saved yet.")
            commands = [term for term, _ in twin.get("top_commands", [])]
            if commands:
                st.caption("Commands you repeat · " + ", ".join(commands))

    theme.section("Recent observations", "newest first")
    recent = data.get("recent") or []
    if not recent:
        theme.empty("Nothing observed yet. Say something in the voice console.")
    for item in recent:
        intent = f" · {item['intent']}" if item.get("intent") else ""
        st.caption(f"{item.get('created_at', '')[:19]} · {item.get('kind')}{intent}")
        st.write(item.get("text", "")[:280])

    with st.expander("Download or erase what was learned"):
        try:
            dump = api.get_text("/twin/export", headers=headers())
        except api.ApiError:
            dump = ""
        if dump:
            st.download_button(
                "Download my twin (JSON)",
                data=dump,
                file_name="radha-twin.json",
                mime="application/json",
            )
        st.caption("Erasing observations keeps your account and survey answers.")
        if st.button("Forget what I observed", key="twin-forget"):
            try:
                api.post("/twin/forget", headers=headers())
            except api.ApiError as exc:
                st.error(str(exc))
                return
            st.success("Erased. I'll start learning again from the next message.")
            st.rerun()


def page_profile() -> None:
    user = st.session_state.get("user") or {}
    theme.header(
        "My twin",
        "Sign in, answer a dozen questions, and RADHA adapts to you — then keeps learning how "
        "you write, what you ask for, and what you'll want next.",
        eyebrow="personal layer",
        badges=[
            ("signed in" if user else "guest", "ok" if user else "idle"),
            (user.get("display_name") or "no account", "info") if user else ("sign in to start", "info"),
            ("survey saved" if user.get("survey_done") else "survey pending", "ok" if user.get("survey_done") else "warn"),
        ],
    )

    if not user:
        st.caption(
            "Signing in is optional. Without an account RADHA still works, but it cannot "
            "remember your style, your survey or your habits between sessions."
        )
        tab_in, tab_new = st.tabs(["Sign in", "Create account"])
        with tab_in:
            _login_form("page")
        with tab_new:
            _register_form("page")
        return

    try:
        data = api.get("/auth/me", headers=headers())
    except api.ApiError as exc:
        st.error(str(exc))
        return
    st.session_state["user"] = data.get("user", user)
    user = st.session_state["user"]

    try:
        survey = api.get("/auth/survey", headers=headers())
    except api.ApiError:
        survey = {"questions": [], "answers": {}, "done": False}

    if not user.get("survey_done") and not st.session_state.get("user_survey_seen"):
        st.markdown("**A dozen questions, and I'll speak your language.**")
        st.caption("Answers change the prompt, the tone, the length and the suggestions. You can edit them any time.")
        _survey_form(survey.get("answers", {}), survey.get("questions", []), "survey-first")
        return

    _twin_dashboard(data)
    theme.section("Survey", "edit any time")
    with st.expander("Retake the personalisation survey"):
        _survey_form(survey.get("answers", {}), survey.get("questions", []), "survey-edit")
