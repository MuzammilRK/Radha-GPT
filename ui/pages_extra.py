"""Two pages for what RADHA can now reach: the agent packs on disk, and the
computer and internet she is allowed to touch.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from ui import api_client as api, theme

MODE_HELP = {
    "off": "No device access at all. Web search still works.",
    "read": "Inspect CPU, memory, disk, battery and processes. Nothing changes.",
    "control": "Also open allowlisted apps, open paths, and run commands — each one audited.",
}


def _call(fn, *args, **kwargs) -> Any:
    try:
        return fn(*args, **kwargs)
    except api.ApiError as exc:
        st.error(str(exc))
        return None


# ------------------------------------------------------------------- agent packs


def page_packs() -> None:
    packs = _call(api.get, "/packs") or []
    adopted = [pack for pack in packs if pack.get("adopted")]
    runnable = [pack for pack in adopted if (pack.get("entry") or {}).get("command")]
    languages = sorted({(pack.get("language") or "—") for pack in packs})

    theme.header(
        "Agent packs",
        "The frameworks in “user ai agents” are catalogued here. Adopting one registers it as an "
        "agent with a scoped capability and writes a manifest; nothing runs on its own, and a "
        "declared command line needs control mode plus an audit entry.",
        eyebrow="integration",
        badges=[
            (f"{len(packs)} discovered", "info"),
            (f"{len(adopted)} adopted", "ok" if adopted else "idle"),
            (f"{len(runnable)} runnable", "ok" if runnable else "idle"),
        ],
    )
    theme.kpis(
        [
            ("Packs found", str(len(packs)), "folders under user ai agents"),
            ("Adopted", str(len(adopted)), "registered as agents"),
            ("Runnable", str(len(runnable)), "declare a command"),
            ("Languages", str(len(languages)), ", ".join(languages[:4]) or "—"),
        ]
    )

    if not packs:
        theme.empty("No packs found. Put the frameworks in `user ai agents/` and press rescan.")
    if st.button("Rescan the folder"):
        _call(api.post, "/packs/scan")
        st.rerun()

    theme.section("Catalogue", "adopt to register")
    for pack in packs:
        tags = [
            pack.get("kind") or "framework",
            pack.get("language") or "mixed",
            pack.get("license") or "license unknown",
            f"{pack.get('files', 0)} files",
        ]
        with st.container(border=True):
            head = st.columns([3, 1])
            with head[0]:
                st.markdown(f"**{pack.get('name', pack['slug'])}**")
                st.caption(" · ".join(str(tag) for tag in tags))
                if pack.get("description"):
                    st.write(pack["description"][:420])
                if pack.get("capabilities"):
                    st.caption("capabilities · " + ", ".join(pack["capabilities"]))
                if pack.get("requirements"):
                    st.caption("needs · " + ", ".join(pack["requirements"]))
            with head[1]:
                st.caption("adopted" if pack.get("adopted") else "not adopted")
                if pack.get("adopted"):
                    if st.button("Release", key=f"rel-{pack['slug']}"):
                        _call(api.post, f"/packs/{pack['slug']}/adopt", {"adopted": False})
                        st.rerun()
                else:
                    if st.button("Adopt", key=f"adopt-{pack['slug']}", type="primary"):
                        result = _call(api.post, f"/packs/{pack['slug']}/adopt", {"adopted": True})
                        if result:
                            agent = (result.get("agent") or {}).get("name", "agent")
                            st.success(f"Registered as {agent}. It stays in testing until you enable it.")
                            st.rerun()
            with st.expander("Manifest"):
                manifest = _call(api.get, f"/packs/{pack['slug']}/manifest")
                if manifest:
                    st.json(manifest)
                entry = (pack.get("entry") or {}).get("command")
                if entry:
                    with st.form(f"run-{pack['slug']}"):
                        brief = st.text_area("Brief passed on stdin", height=80)
                        timeout = st.slider("Timeout (seconds)", 10, 600, 60, 10)
                        if st.form_submit_button("Run this pack"):
                            result = _call(
                                api.post,
                                f"/packs/{pack['slug']}/run",
                                {"brief": brief, "timeout": timeout},
                            )
                            if result:
                                st.code(
                                    f"exit {result['exit_code']}\n\n{result['stdout'][-3000:]}\n{result['stderr'][-1500:]}",
                                    language="text",
                                )


# ------------------------------------------------------------------- device & web


def page_device() -> None:
    status = _call(api.get, "/privileges") or {}
    mode = status.get("mode", "read")
    theme.header(
        "Device & web",
        "What RADHA may touch on this computer, and what she may read from the internet. "
        "Read-only inspection is always safe; anything that changes the machine is audited.",
        eyebrow="privileges",
        badges=[
            (f"mode {mode}", "ok" if mode != "off" else "warn"),
            ("elevated" if status.get("elevated") else "standard user",
             "ok" if status.get("elevated") else "idle"),
            ("web on" if (status.get("web", True)) else "web off", "info"),
        ],
    )

    tab_pc, tab_web = st.tabs(["This computer", "Internet"])

    with tab_pc:
        picked = st.radio(
            "Device mode",
            ["off", "read", "control"],
            index=["off", "read", "control"].index(mode),
            horizontal=True,
            help="Control lets RADHA open allowlisted apps and run commands, always audited.",
        )
        st.caption(MODE_HELP.get(picked, ""))
        if picked != mode and st.button("Apply mode", type="primary"):
            _call(api.post, f"/privileges/mode?mode={picked}")
            st.rerun()

        info = _call(api.get, "/device/info") or {}
        if not info:
            st.warning("Device inspection is off. Raise the mode to read above.")
        memory = info.get("memory") or {}
        disk = info.get("disk") or {}
        battery = info.get("battery") or {}
        theme.kpis(
            [
                ("CPU", f"{info.get('cpu_count', '—')} cores", info.get("platform", "")[:40]),
                ("Memory", f"{memory.get('percent', 0):.0f}%", f"{memory.get('used', 0) / 1024 ** 3:.1f} GB used"),
                ("Disk free", f"{disk.get('free', 0) / 1024 ** 3:.0f} GB", f"of {disk.get('total', 0) / 1024 ** 3:.0f} GB"),
                ("Battery", f"{battery['percent']:.0f}%" if battery.get("percent") is not None else "—",
                 "plugged in" if battery.get("plugged") else "on battery"),
            ]
        )
        st.caption(f"Host · {info.get('hostname', '—')} · user {info.get('user', '—')}")

        cols = st.columns(2, gap="large")
        with cols[0]:
            with st.container(border=True):
                st.markdown("**Applications**")
                apps = status.get("apps") or []
                if apps:
                    choice = st.selectbox("Allowlisted app", apps, key="device-app")
                    if st.button("Open it"):
                        _call(api.post, "/device/open-app", {"name": choice})
                else:
                    st.caption("Start the API with the launcher to see the allowlist.")
                path = st.text_input("Open a folder or file", placeholder="C:/Users/…/Documents")
                if st.button("Open path") and path.strip():
                    _call(api.post, "/device/open-path", {"path": path.strip()})
        with cols[1]:
            with st.container(border=True):
                st.markdown("**Run a command**")
                st.caption(
                    "Destructive patterns are refused and every command is written to the audit log. "
                    "Requires control mode."
                )
                command = st.text_input("Command", placeholder="ipconfig /all")
                confirm = st.checkbox("I understand this runs on this computer", key="device-confirm")
                if st.button("Run", type="primary", disabled=not confirm) and command.strip():
                    result = _call(api.post, "/device/command", {"command": command.strip()})
                    if result:
                        st.code(
                            f"exit {result.get('exit_code')}\n\n{(result.get('stdout') or '')[-2500:]}\n{(result.get('stderr') or '')[-1200:]}",
                            language="text",
                        )
                st.divider()
                st.markdown("**Administrator rights**")
                st.caption(
                    "RADHA never elevates silently. This asks Windows for consent and relaunches "
                    "the desktop shell through the UAC prompt."
                )
                if status.get("elevated"):
                    st.success("This session is already elevated.")
                elif st.button("Restart with administrator rights"):
                    result = _call(api.post, "/device/elevate")
                    if result:
                        st.info(result.get("message") or str(result))

        theme.section("Processes", "busiest first")
        procs = (_call(api.get, "/device/processes", limit=12) or {}).get("processes", [])
        if procs:
            st.dataframe(procs, use_container_width=True, hide_index=True)
        else:
            st.caption("Process inspection needs read mode or higher.")

    with tab_web:
        query = st.text_input("Search the web", placeholder="latest on AI agent frameworks")
        if st.button("Search", type="primary") and query.strip():
            st.session_state["web_results"] = _call(api.post, "/web/search", {"query": query, "limit": 6})
        results = st.session_state.get("web_results") or {}
        if results and not results.get("ok"):
            st.warning(results.get("error", "no results"))
        for item in (results.get("results") or []):
            with st.container(border=True):
                st.markdown(f"**[{item['title']}]({item['url']})**")
                if item.get("snippet"):
                    st.caption(item["snippet"][:300])
                if st.button("Read this page", key=f"read-{abs(hash(item['url'])) % 10**8}"):
                    page = _call(api.post, "/web/fetch", {"url": item["url"], "max_chars": 3000})
                    if page and page.get("ok"):
                        st.text(page.get("text", "")[:3000])
                    elif page:
                        st.warning(page.get("error", "could not read that page"))
        if results.get("ok"):
            st.caption(f"Provider · {results.get('provider', '—')} · {len(results.get('results') or [])} results")
