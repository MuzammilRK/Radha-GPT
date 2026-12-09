"""RADHA GPT interface.

Run with:  streamlit run ui/streamlit_app.py
The API must be running:  python -m app
"""

from __future__ import annotations

import base64
import hashlib
import sys
from pathlib import Path
from typing import Any

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ui import api_client as api  # noqa: E402
from ui import pages_extra, profile_page, theme, three_orb, voice_page  # noqa: E402

st.set_page_config(
    page_title="RADHA GPT",
    page_icon="✦",
    layout="wide",
    initial_sidebar_state="auto",
)

SIMPLE_PAGES = [
    "Voice console",
    "My twin",
    "New run",
    "Settings",
]
ADVANCED_PAGES = [
    "Live monitor",
    "Plan preview",
    "Approvals",
    "Agent manager",
    "Agent nexus",
    "Agent packs",
    "Device & web",
    "Computer control",
    "Obsidian vault",
    "History & templates",
    "Audit log",
    "Evaluation",
    "Admin console",
]


def _pages() -> list[str]:
    pages = list(SIMPLE_PAGES)
    if st.session_state.get("advanced_mode", False):
        pages = pages + ADVANCED_PAGES
    return pages

STATUS_DOT = {
    "passed": "●",
    "completed": "●",
    "failed": "▲",
    "needs_review": "◆",
    "running": "◉",
    "awaiting_approval": "◆",
    "awaiting_plan_approval": "◆",
    "pending": "○",
    "ready": "◉",
    "skipped": "○",
    "cancelled": "○",
    "blocked": "▲",
    "draft": "○",
}


# ------------------------------------------------------------------------- helpers


def call(fn, *args, **kwargs) -> Any:
    try:
        return fn(*args, **kwargs)
    except api.ApiError as exc:
        st.error(str(exc))
        return None


@st.cache_data(ttl=4, show_spinner=False)
def cached_agents() -> list[dict]:
    return api.get("/agents")


@st.cache_data(ttl=6, show_spinner=False)
def cached_settings() -> dict:
    return api.get("/settings")


@st.cache_data(ttl=3, show_spinner=False)
def cached_runs() -> list[dict]:
    return api.get("/runs")


def refresh() -> None:
    cached_agents.clear()
    cached_runs.clear()
    cached_settings.clear()


def runs_index() -> list[dict]:
    try:
        return cached_runs()
    except api.ApiError as exc:
        st.error(str(exc))
        return []


def run_label(run: dict) -> str:
    dot = STATUS_DOT.get(run["status"], "○")
    return f"{dot} {run['id']} · {run['goal'][:58]} · {run['status'].replace('_', ' ')}"


def state_of(run: dict) -> str:
    status = run.get("status", "")
    if status in {"running", "verifying", "recovering"}:
        return "thinking"
    if status in {"awaiting_approval", "awaiting_plan_approval"}:
        return "approval"
    if status in {"failed", "blocked"}:
        return "error"
    return "idle"


def task_rows(tasks: list[dict]) -> list[dict]:
    return [
        {
            "task": task["id"],
            "capability": task["capability"],
            "agent": task.get("agent") or "—",
            "status": f"{STATUS_DOT.get(task['status'], '○')} {task['status'].replace('_', ' ')}",
            "attempts": task.get("attempts", 0),
            "depends on": ", ".join(task.get("depends_on") or []) or "—",
            "detail": (task.get("error") or "")[:110],
        }
        for task in tasks
    ]


def run_picker(key: str, statuses: list[str] | None = None, label: str = "Run") -> dict | None:
    runs = runs_index()
    if not runs:
        theme.empty("No runs yet. Start one from New run.")
        return None
    options = [run for run in runs if not statuses or run["status"] in statuses] or runs
    return st.selectbox(label, options, format_func=run_label, key=key)


def show_extraction(view: dict) -> None:
    extracted = view.get("extracted") or {}
    if not extracted:
        return
    unclear = extracted.get("unclear") or []
    if unclear:
        st.warning(
            "The app needs one clarification before it can plan:\n\n"
            + "\n".join(f"- {item}" for item in unclear)
        )
        run_id = view["run"]["id"]
        with st.form(f"clarify-{run_id}"):
            answer = st.text_input("Your answer")
            if st.form_submit_button("Send clarification") and answer.strip():
                result = call(api.post, f"/runs/{run_id}/clarify", {"answer": answer})
                if result:
                    refresh()
                    st.rerun()

    fields = extracted.get("fields") or []
    if fields:
        theme.section("Extracted data", f"{len(fields)} fields")
        st.dataframe(
            [
                {
                    "field": field.get("name"),
                    "value": str(field.get("value"))[:150],
                    "confidence": field.get("confidence"),
                    "source": field.get("source"),
                    "uncertain": field.get("uncertain"),
                }
                for field in fields
            ],
            use_container_width=True,
            hide_index=True,
        )
    inputs = view.get("inputs") or []
    if inputs:
        theme.section("Files", f"{len(inputs)} attached")
        st.dataframe(inputs, use_container_width=True, hide_index=True)


# ---------------------------------------------------------------------- new run


def page_new_run() -> None:
    settings = cached_settings_safe()
    voice_on = (settings.get("voice") or {}).get("configured")
    theme.header(
        "Start a run",
        "Describe the outcome you want in plain language. RADHA GPT extracts the facts, "
        "drafts a dependent task plan, routes each step to a specialist agent, then verifies "
        "the result before anything downstream trusts it.",
        eyebrow="mission control",
        badges=[
            ("engine online", "ok"),
            ("voice ready" if voice_on else "voice text-only", "ok" if voice_on else "warn"),
            ("approval gate armed", "info"),
        ],
    )
    left, right = st.columns([1.45, 1], gap="large")

    with left:
        with st.form("new-run"):
            goal = st.text_area(
                "Goal",
                value="schedule the joining formalities and email the student the checklist",
                height=120,
                help="One or two sentences is enough. Mention dates, names and recipients.",
            )
            files = st.file_uploader(
                "Files (text, PDF, image)",
                accept_multiple_files=True,
                type=["txt", "md", "csv", "json", "pdf", "png", "jpg", "jpeg", "webp"],
            )
            with st.expander("Advanced", expanded=False):
                col1, col2 = st.columns(2)
                retry_limit = col1.number_input("Retry limit", min_value=0, max_value=5, value=2)
                inject = col2.text_input(
                    "Demo fault injection",
                    placeholder="capability:text.write or any",
                    help="Forces the first attempt of the matching task to produce wrong output.",
                )
            submitted = st.form_submit_button("Create run", type="primary")

        if submitted:
            view = call(
                api.post,
                "/runs",
                {
                    "goal": goal,
                    "retry_limit": int(retry_limit),
                    "inject_failure": inject.strip() or None,
                },
            )
            if view:
                run_id = view["run"]["id"]
                for upload in files or []:
                    call(api.upload, run_id, upload.name, upload.getvalue())
                    view = call(api.get, f"/runs/{run_id}") or view
                refresh()
                st.success(f"Run {run_id} prepared. Review the plan, then approve it.")
                show_extraction(view)

    with right:
        three_orb.render(
            "idle",
            height=320,
            label="radha core",
            satellites=["Extractor", "Planner", "Document", "Writer", "Scheduler",
                        "Data", "Communication", "Verifier", "Recovery"],
        )
        with st.container(border=True):
            st.markdown("**What happens next**")
            st.markdown(
                "1. **Extract** — facts and dates are pulled from the goal and files.\n"
                "2. **Plan** — dependent tasks, each naming a capability, not an agent.\n"
                "3. **Route & run** — the best enabled agent is chosen per capability.\n"
                "4. **Verify** — every result is checked before it is trusted.\n"
                "5. **Approve** — email, calendar and record changes wait for you."
            )
        runs = runs_index()[:4]
        if runs:
            theme.section("Recent", "last few")
            for run in runs:
                st.caption(f"{STATUS_DOT.get(run['status'], '○')} **{run['id']}** — {run['goal'][:64]}")


def cached_settings_safe() -> dict:
    try:
        return cached_settings()
    except api.ApiError as exc:
        st.error(str(exc))
        return {}


# ------------------------------------------------------------------ plan preview


def page_plan_preview() -> None:
    theme.header(
        "Plan preview",
        "Edit the plan before a single step runs. Tasks name a capability; the router picks the "
        "agent. Dependencies decide what may run in parallel.",
        eyebrow="human in the loop",
    )
    runs = runs_index()
    if not runs:
        theme.empty("No runs yet. Start one from New run.")
        return
    editable = [run for run in runs if run["status"] in ("awaiting_plan_approval", "draft")]
    if not editable:
        st.info("No run is waiting for plan approval — showing recent plans in read-only form.")
    selected = st.selectbox("Run", editable or runs, format_func=run_label, key="plan-run")
    run_id = selected["id"]
    plan = call(api.get, f"/runs/{run_id}/plan")
    if plan is None:
        return
    if not plan["tasks"]:
        view = call(api.get, f"/runs/{run_id}")
        if view:
            show_extraction(view)
        theme.empty("No plan yet — answer the clarification above.")
        return

    st.caption(f"Goal · {plan['goal']}")
    agents = cached_agents_safe()
    capabilities = sorted(
        {cap for agent in agents if agent["status"] == "enabled" for cap in agent["capabilities"]}
    )
    rows = [
        {
            "task": task["id"],
            "description": task["description"],
            "capability": task["capability"],
            "depends on": ", ".join(task["depends_on"]),
            "success criterion": task["success_criterion"],
            "remove": False,
        }
        for task in plan["tasks"]
    ]
    edited = st.data_editor(
        rows,
        use_container_width=True,
        hide_index=True,
        disabled=["task", "depends on"] if editable else ["task", "depends on", "description",
                                                          "capability", "success criterion"],
        column_config={
            "remove": st.column_config.CheckboxColumn("Remove"),
            "description": st.column_config.TextColumn(width="large"),
            "success criterion": st.column_config.TextColumn(width="large"),
        },
        key=f"plan-editor-{run_id}",
    )

    if editable:
        with st.expander("Add a task"):
            with st.form(f"add-task-{run_id}"):
                new_desc = st.text_input("Description")
                new_cap = st.selectbox("Capability", capabilities or ["text.write"])
                new_deps = st.multiselect("Depends on", [row["task"] for row in edited])
                if st.form_submit_button("Add") and new_desc:
                    call(
                        api.put,
                        f"/runs/{run_id}/plan",
                        {
                            "tasks": [
                                {
                                    "id": row["task"],
                                    "description": row["description"],
                                    "capability": row["capability"],
                                    "depends_on": [d.strip() for d in row["depends on"].split(",") if d.strip()],
                                    "success_criterion": row["success criterion"],
                                }
                                for row in edited
                            ]
                            + [{
                                "id": f"t{len(edited) + 1:02d}-custom",
                                "description": new_desc,
                                "capability": new_cap,
                                "depends_on": new_deps,
                                "success_criterion": "The output is non-empty and matches the source.",
                            }],
                        },
                    )
                    refresh()
                    st.rerun()

    col1, col2 = st.columns(2)
    if editable and col1.button("Save plan edits"):
        tasks = _edited_tasks(edited)
        if call(api.put, f"/runs/{run_id}/plan", {"tasks": tasks}):
            refresh()
            st.success("Plan saved.")
    if editable and col2.button("Approve plan and run", type="primary"):
        if call(api.post, f"/runs/{run_id}/plan/approve", {"tasks": _edited_tasks(edited)}):
            refresh()
            st.success("Plan approved — follow it on Live monitor.")

    theme.section("Dependency graph", "execution order")
    _graph(plan["tasks"])


def cached_agents_safe() -> list[dict]:
    try:
        return cached_agents()
    except api.ApiError as exc:
        st.error(str(exc))
        return []


def _edited_tasks(edited) -> list[dict]:
    return [
        {
            "id": row["task"],
            "description": row["description"],
            "capability": row["capability"],
            "depends_on": [d.strip() for d in row["depends on"].split(",") if d.strip()],
            "success_criterion": row["success criterion"],
        }
        for row in edited
        if not row["remove"]
    ]


def _graph(tasks: list[dict]) -> None:
    levels: dict[str, int] = {}
    for _ in range(len(tasks) + 2):
        changed = False
        for task in tasks:
            depth = 0
            for dep in task["depends_on"]:
                depth = max(depth, levels.get(dep, 0) + 1)
            if levels.get(task["id"]) != depth:
                levels[task["id"]] = depth
                changed = True
        if not changed:
            break
    columns: dict[int, list[dict]] = {}
    for task in tasks:
        columns.setdefault(levels.get(task["id"], 0), []).append(task)
    cols = st.columns(max(1, len(columns)))
    for index, col in sorted(columns.items()):
        with cols[index]:
            st.caption(f"Wave {index + 1}")
            for task in col:
                st.markdown(
                    f'<div class="radha-kpi" style="margin-bottom:.5rem">'
                    f'<div class="k">{task["id"]}</div>'
                    f'<div style="font-size:.8rem;margin:.2rem 0">{task["description"][:80]}</div>'
                    f'<div class="n">{task["capability"]}</div></div>',
                    unsafe_allow_html=True,
                )


# ------------------------------------------------------------------- live monitor


def page_live_monitor() -> None:
    theme.header(
        "Live monitor",
        "Watch routed agents work, read the evidence behind each verdict, and approve sensitive "
        "actions without leaving the page.",
        eyebrow="telemetry",
    )
    runs = runs_index()
    if not runs:
        theme.empty("No runs yet. Start one from New run.")
        return
    selected = st.selectbox("Run", runs, format_func=run_label, key="monitor-run")
    run_id = selected["id"]

    if selected["status"] in ("running", "verifying", "recovering"):
        if st.button("Read this run aloud", key="narrate"):
            narrate = call(api.get, f"/runs/{run_id}/narrate")
            if narrate and narrate.get("audio"):
                from ui import audio as audio_player
                audio_player.play_audio_b64(narrate["audio"]["audio_base64"], autoplay=True)
                st.caption(narrate["text"])

    placeholder = st.empty()

    def draw() -> None:
        view = call(api.get, f"/runs/{run_id}")
        if not view:
            return
        run = view["run"]
        counts = {
            "passed": sum(1 for t in view["tasks"] if t["status"] == "passed"),
            "failed": sum(1 for t in view["tasks"] if t["status"] == "failed"),
            "pending": sum(1 for a in view["approvals"] if a["decision"] == "pending"),
        }
        with placeholder.container():
            theme.kpis([
                ("Status", run["status"].replace("_", " "), f"run {run_id}"),
                ("Tasks", str(len(view["tasks"])), f"{counts['passed']} verified"),
                ("Failures", str(counts["failed"]), "recovery is scoped"),
                ("Approvals", str(counts["pending"]), "waiting on you"),
            ])
            theme.badge_row([
                (run["status"].replace("_", " "), theme.tone_for(run["status"])),
                ("fault injected" if run.get("inject_failure") else "clean run",
                 "warn" if run.get("inject_failure") else "ok"),
            ])
            if run.get("clarification"):
                st.warning(run["clarification"])

            theme.section("Tasks", "routed, verified")
            st.dataframe(task_rows(view["tasks"]), use_container_width=True, hide_index=True)

            pending = [a for a in view["approvals"] if a["decision"] == "pending"]
            if pending:
                theme.section("Sensitive actions", "blocked until approved")
                for approval in pending:
                    with st.container(border=True):
                        st.markdown(f"**{approval['agent']}** wants to **{approval['action'].replace('_', ' ')}**")
                        payload = approval.get("payload") or {}
                        st.json(payload, expanded=False)
                        c1, c2 = st.columns(2)
                        if c1.button("Approve", key=f"approve-inline-{approval['id']}", type="primary"):
                            call(api.post, f"/approvals/{approval['id']}", {"decision": "approved"})
                            refresh()
                            st.rerun()
                        if c2.button("Deny", key=f"deny-inline-{approval['id']}"):
                            call(api.post, f"/approvals/{approval['id']}", {"decision": "denied"})
                            refresh()
                            st.rerun()

            with st.expander("Evidence", expanded=False):
                if not view["evidence"]:
                    st.write("No evidence yet.")
                for item in view["evidence"]:
                    st.markdown(
                        f"**{item['task_id']}** — {item['verdict']} · attempt {item['attempt']}\n\n"
                        f"{item['reason']}"
                    )
                    st.dataframe(item["checks"], use_container_width=True, hide_index=True)

            col1, col2 = st.columns(2)
            with col1, st.expander("Outbox", expanded=False):
                st.dataframe(view["outbox"], use_container_width=True, hide_index=True)
            with col2, st.expander("Run log", expanded=False):
                log = call(api.get, "/audit", run_id=run_id, limit=120) or []
                st.dataframe(
                    [{k: row[k] for k in ("created_at", "event", "detail")} for row in log],
                    use_container_width=True,
                    hide_index=True,
                )

            if run["status"] in ("blocked", "failed"):
                if st.button("Retry this run", type="primary"):
                    call(api.post, f"/runs/{run_id}/retry")
                    refresh()
                    st.rerun()

    if hasattr(st, "fragment"):
        st.fragment(run_every=2 if selected["status"] in ("running", "verifying", "recovering") else None)(draw)()
    else:  # pragma: no cover - older Streamlit
        draw()
        if st.button("Refresh"):
            st.rerun()

    three_orb.render(state_of(selected), height=200, label=selected["status"].replace("_", " "))


# --------------------------------------------------------------------- approvals


def page_approvals() -> None:
    theme.header(
        "Approvals",
        "Nothing sensitive happens without you. Email sends, calendar entries and record updates "
        "stop here, with the exact payload attached.",
        eyebrow="consent gate",
    )
    pending = call(api.get, "/approvals", pending=True) or []
    if not pending:
        st.success("Nothing is waiting for approval. The gate is clear.")
        three_orb.render("idle", height=220, label="clear")
    for approval in pending:
        with st.container(border=True):
            cols = st.columns([3, 1])
            with cols[0]:
                st.subheader(f"{approval['agent']} wants to {approval['action'].replace('_', ' ')}")
                st.caption(f"Run {approval['run_id']} · task {approval.get('task_id')} · {approval['created_at']}")
                st.json(approval.get("payload") or {}, expanded=True)
            with cols[1]:
                theirs = (approval.get("payload") or {}).get("args") or {}
                if theirs.get("to"):
                    st.caption(f"To · {theirs.get('to')}")
                if theirs.get("subject"):
                    st.caption(f"Subject · {theirs.get('subject')}")
                if st.button("Approve", key=f"a-{approval['id']}", type="primary"):
                    call(api.post, f"/approvals/{approval['id']}", {"decision": "approved"})
                    refresh()
                    st.rerun()
                if st.button("Deny", key=f"d-{approval['id']}"):
                    call(api.post, f"/approvals/{approval['id']}", {"decision": "denied"})
                    refresh()
                    st.rerun()

    theme.section("All approvals", "audit trail")
    every = call(api.get, "/approvals") or []
    st.dataframe(
        [
            {
                "id": item["id"],
                "run": item["run_id"],
                "agent": item["agent"],
                "action": item["action"],
                "decision": f"{STATUS_DOT.get(item['decision'], '○')} {item['decision']}",
                "requested": item["created_at"],
                "decided": item.get("decided_at"),
            }
            for item in every
        ],
        use_container_width=True,
        hide_index=True,
    )


# ------------------------------------------------------------------ agent manager


def page_agents() -> None:
    theme.header(
        "Agent manager",
        "Nine specialists, each with its own tools, timeout and verification rules. Changes bump a "
        "version so every run records exactly which agent produced what.",
        eyebrow="registry",
    )
    agents = call(api.get, "/agents") or []
    if not agents:
        return
    theme.kpis([
        ("Agents", str(len(agents)), "in the registry"),
        ("Enabled", str(sum(1 for a in agents if a["status"] == "enabled")), "routable now"),
        ("Avg pass rate",
         f"{sum(a['stats']['pass_rate'] for a in agents) / max(1, len(agents)):.0%}", "across routed tasks"),
        ("Timeouts", str(sum(a["stats"]["timeouts"] for a in agents)), "bounded by spec"),
    ])
    st.dataframe(
        [
            {
                "agent": agent["name"],
                "version": agent["version"],
                "status": f"{STATUS_DOT.get(agent['status'], '○')} {agent['status']}",
                "capabilities": ", ".join(agent["capabilities"]),
                "tools": ", ".join(agent["allowed_tools"]) or "—",
                "sensitive": ", ".join(agent["sensitive_actions"]) or "—",
                "tasks": agent["stats"]["tasks"],
                "pass rate": f"{agent['stats']['pass_rate']:.0%}",
                "avg attempts": round(agent["stats"]["avg_attempts"], 2),
            }
            for agent in agents
        ],
        use_container_width=True,
        hide_index=True,
    )

    left, right = st.columns([1.2, 1], gap="large")
    with left:
        selected = st.selectbox("Manage", agents, format_func=lambda a: f"{a['name']} ({a['version']})")
        with st.form("agent-form"):
            status = st.selectbox(
                "Status",
                ["draft", "testing", "enabled", "disabled", "retired"],
                index=["draft", "testing", "enabled", "disabled", "retired"].index(selected["status"]),
            )
            timeout = st.slider("Timeout (seconds)", 5, 300, int(selected["timeout_seconds"]))
            retries = st.slider("Max retries", 0, 5, int(selected["max_retries"]))
            priority = st.slider("Priority", -10, 50, int(selected["priority"]))
            if st.form_submit_button("Save changes", type="primary"):
                call(
                    api.patch,
                    f"/agents/{selected['name']}",
                    {"status": status, "timeout_seconds": timeout, "max_retries": retries,
                     "priority": priority},
                )
                refresh()
                st.success("Agent updated — version bumped and mirrored to Obsidian.")

    with right:
        test_name = st.selectbox("Test an agent", [agent["name"] for agent in agents], key="test-agent")
        if st.button("Run test task", type="primary"):
            result = call(api.post, f"/agents/{test_name}/test")
            if result:
                theme.badge_row([
                    ("passed" if result["ok"] else "failed", "ok" if result["ok"] else "bad"),
                    (f"{result.get('duration_ms')} ms", "idle"),
                    (f"tools {len(result.get('tools_used') or [])}", "info"),
                ])
                if result.get("requires_approval"):
                    st.warning(f"This agent would ask for approval: {result['requires_approval']}")
                if result.get("blocked_tools"):
                    st.caption(f"Correctly blocked · {', '.join(result['blocked_tools'])}")
                st.json(result.get("output"), expanded=False)
        st.divider()
        st.caption("Mirror the registry into Obsidian so agents live as notes you can edit.")
        if st.button("Sync agents to vault"):
            if call(api.post, "/vault/sync", {"runs": 0, "import_agents": True}):
                st.success("Vault updated.")


# ------------------------------------------------------------------ agent nexus


def page_agent_nexus() -> None:
    theme.header(
        "Agent nexus",
        "Every specialist linked to the RADHA core, vibrating with live status. Agents feed "
        "results into one another through the shared run state, so the plan, the documents "
        "and the verification stay in sync.",
        eyebrow="network",
    )
    agents = call(api.get, "/agents") or []
    if not agents:
        theme.empty("No agents registered yet.")
        return
    names = [a["name"].replace("agent-", "") for a in agents]
    three_orb.render(
        "thinking" if any(a["status"] == "enabled" for a in agents) else "idle",
        height=360,
        label="nexus",
        satellites=names[:12],
    )
    theme.kpis([
        ("Agents", str(len(agents)), "in the registry"),
        ("Enabled", str(sum(1 for a in agents if a["status"] == "enabled")), "routable now"),
        ("Working", str(sum(1 for a in agents if a["status"] in ("enabled", "testing"))), "active"),
        ("Avg pass", f"{sum(a['stats']['pass_rate'] for a in agents) / max(1, len(agents)):.0%}", "across tasks"),
    ])
    for a in agents:
        with st.container(border=True):
            cols = st.columns([2, 1, 1, 1])
            cols[0].markdown(f"**{a['name']}** · v{a['version']}")
            cols[0].caption(", ".join(a["capabilities"]) or "—")
            cols[1].metric("status", a["status"])
            cols[2].metric("tasks", a["stats"]["tasks"])
            cols[3].metric("pass", f"{a['stats']['pass_rate']:.0%}")
            if a.get("description"):
                st.caption(a["description"][:200])


# ------------------------------------------------------------------ obsidian vault


def page_vault() -> None:
    status = call(api.get, "/vault/status") or {}
    theme.header(
        "Obsidian vault",
        "Every agent, run, verdict and approval mirrored as linked markdown. Point "
        "RADHA_OBSIDIAN_VAULT at your own vault and it becomes the second brain behind the app.",
        eyebrow="knowledge graph",
        badges=[
            ("vault linked", "ok"),
            (f"{status.get('notes', 0)} notes", "info"),
            (status.get("last_sync") or "never synced", "idle"),
        ],
    )
    if status.get("last_sync") is None:
        st.info("Nothing has been mirrored yet. Run a sync to create the vault structure.")

    theme.kpis([
        ("Notes", str(status.get("notes", 0)), "indexed"),
        ("Agents", str(status.get("agents", 0)), "one note each"),
        ("Runs", str(status.get("runs", 0)), "with full evidence"),
        ("Files", str(status.get("files", 0)), "markdown on disk"),
    ])
    st.caption(f"Vault path · {status.get('vault')}")

    with st.form("vault-sync"):
        c1, c2 = st.columns([1, 1])
        runs = c1.slider("Runs to mirror", 0, 100, 25, 5)
        import_agents = c2.checkbox(
            "Import agent edits back from the vault", value=True,
            help="Reads status, timeout, retries and priority out of each agent note's front matter.",
        )
        if st.form_submit_button("Sync vault", type="primary"):
            result = call(api.post, "/vault/sync", {"runs": int(runs), "import_agents": import_agents})
            if result:
                st.success(
                    f"Synced {result['agents']} agent notes and {result['runs']} run notes "
                    f"({result['notes']} total)."
                )
                if result.get("imported"):
                    st.caption(f"Imported from Obsidian · {', '.join(result['imported'])}")
                refresh()

    theme.section("Notes", "click to read")
    notes = call(api.get, "/vault/notes") or []
    if not notes:
        theme.empty("The vault is empty. Run a sync above to build [[Index]], agents and run notes.")
        return
    st.dataframe(
        [
            {
                "kind": note["kind"],
                "title": note["title"],
                "path": note["path"],
                "updated": note["updated_at"],
                "on disk": note["exists"],
            }
            for note in notes
        ],
        use_container_width=True,
        hide_index=True,
    )
    choice = st.selectbox("Open note", notes, format_func=lambda n: f"{n['kind']} · {n['path']}")
    note = call(api.get, "/vault/note", params={"path": choice["path"]})
    if note:
        with st.container(border=True):
            st.markdown(note["content"])
        st.download_button(
            "Download markdown", note["content"], file_name=Path(choice["path"]).name,
            mime="text/markdown",
        )


# ------------------------------------------------------------------------- history


def page_history() -> None:
    theme.header(
        "History & templates",
        "Every run is reproducible: same goal, same plan, same agent versions. Save a plan as a "
        "template and start from it next time.",
        eyebrow="archive",
    )
    runs = runs_index()
    if not runs:
        theme.empty("No runs yet.")
        return
    st.dataframe(
        [
            {
                "run": run["id"],
                "goal": run["goal"][:70],
                "status": f"{STATUS_DOT.get(run['status'], '○')} {run['status']}",
                "tasks": run.get("task_count", 0),
                "passed": run.get("passed_count", 0),
                "created": run["created_at"],
            }
            for run in runs
        ],
        use_container_width=True,
        hide_index=True,
    )

    selected = st.selectbox("Open a run", runs, format_func=run_label, key="history-run")
    view = call(api.get, f"/runs/{selected['id']}")
    if view:
        st.dataframe(task_rows(view["tasks"]), use_container_width=True, hide_index=True)
        if view["evidence"]:
            st.dataframe(
                [
                    {"task": item["task_id"], "attempt": item["attempt"], "verdict": item["verdict"],
                     "reason": item["reason"][:150]}
                    for item in view["evidence"]
                ],
                use_container_width=True,
                hide_index=True,
            )

    c1, c2 = st.columns(2)
    if c1.button("Re-run this goal", type="primary"):
        created = call(api.post, "/runs", {"goal": selected["goal"]})
        if created:
            refresh()
            c1.success(f"Created {created['run']['id']} — approve its plan to run it.")
    with c2.form("save-template"):
        name = st.text_input("Template name")
        if st.form_submit_button("Save plan as template") and name:
            if call(api.post, "/templates", {"name": name, "run_id": selected["id"]}):
                st.success("Template saved.")

    theme.section("Templates", "reusable plans")
    templates = call(api.get, "/templates") or []
    if not templates:
        theme.empty("No templates yet.")
        return
    st.dataframe(
        [
            {"id": t["id"], "name": t["name"], "goal": t["goal"][:70],
             "tasks": len(t["graph"].get("tasks", [])), "created": t["created_at"]}
            for t in templates
        ],
        use_container_width=True,
        hide_index=True,
    )
    chosen = st.selectbox("Use a template", templates, format_func=lambda t: f"{t['id']} · {t['name']}")
    if st.button("Create a run from this template", type="primary"):
        created = call(api.post, "/runs", {"goal": chosen["goal"]})
        if not created:
            return
        run_id = created["run"]["id"]
        tasks = [
            {key: task[key] for key in ("id", "description", "capability", "depends_on",
                                        "success_criterion")}
            for task in chosen["graph"].get("tasks", [])
        ]
        if tasks:
            call(api.put, f"/runs/{run_id}/plan", {"tasks": tasks})
            call(api.post, f"/runs/{run_id}/plan/approve", {"tasks": tasks})
            refresh()
            st.success(f"Run {run_id} created from the template and started.")


# ----------------------------------------------------------------------- audit


def page_audit() -> None:
    theme.header(
        "Audit log",
        "Every plan, action, verdict, retry, approval and admin command, in order, with the actor "
        "that caused it.",
        eyebrow="accountability",
    )
    runs = runs_index()
    run_ids = ["all"] + [run["id"] for run in runs]
    c1, c2, c3 = st.columns(3)
    run_id = c1.selectbox("Run", run_ids)
    event = c2.text_input("Event filter", placeholder="e.g. task, approval, admin")
    limit = c3.number_input("Limit", min_value=10, max_value=2000, value=300, step=10)

    params: dict[str, Any] = {"limit": int(limit)}
    if run_id != "all":
        params["run_id"] = run_id
    if event.strip():
        params["event"] = event.strip()
    entries = call(api.get, "/audit", **params) or []
    st.dataframe(
        [{k: row[k] for k in ("id", "created_at", "run_id", "event", "actor", "detail")}
         for row in entries],
        use_container_width=True,
        hide_index=True,
    )
    csv_text = call(api.get_text, "/audit", format="csv", **params)
    if csv_text:
        st.download_button("Export CSV", csv_text, file_name="radha-audit.csv", mime="text/csv")


# -------------------------------------------------------------------- evaluation


def page_evaluation() -> None:
    theme.header(
        "Evaluation",
        "The numbers come from stored runs, not from opinion: success, verification, recovery and "
        "how much re-execution recovery avoided.",
        eyebrow="scorecard",
    )
    data = call(api.get, "/metrics")
    if not data:
        return
    summary = data["summary"]
    theme.kpis([
        ("Task success", f"{summary['task_success_rate']:.0%}",
         f"{summary['runs_completed']}/{summary['runs_attempted']} runs"),
        ("Verification", f"{summary['verification_rate']:.0%}",
         f"{summary['tasks_passed']}/{summary['tasks_total']} tasks"),
        ("Recovery", f"{summary['recovery_rate']:.0%}", "failed tasks retried"),
        ("Not re-run", f"{summary['reexecution_saving']:.0%}", "saved by scoped retries"),
        ("Permissions", f"{summary['permission_compliance']:.0%}", "sensitive actions gated"),
        ("Accuracy", f"{summary['verification_accuracy']:.0%}", "vs manual checks"),
    ])

    theme.section("Manual check", "close the loop")
    runs = runs_index()
    if runs:
        selected = st.selectbox("Run", runs, format_func=run_label, key="eval-run")
        view = call(api.get, f"/runs/{selected['id']}")
        if view:
            with st.form("manual-check"):
                task_id = st.selectbox("Task", [task["id"] for task in view["tasks"]])
                verdict = st.selectbox("Your verdict", ["passed", "failed", "needs_review"])
                note = st.text_input("Note")
                if st.form_submit_button("Save manual verdict"):
                    call(api.post, "/metrics/manual",
                         {"run_id": selected["id"], "task_id": task_id, "verdict": verdict, "note": note})
                    st.rerun()

    theme.section("Runs", "per run")
    st.dataframe(data["runs"], use_container_width=True, hide_index=True)
    theme.section("Agents", "per agent")
    st.dataframe(
        [{"agent": name, **stats} for name, stats in data["agents"].items()],
        use_container_width=True,
        hide_index=True,
    )


# ------------------------------------------------------------------------ admin


def _admin_headers() -> dict[str, str]:
    return {"X-Radha-Admin": st.session_state.get("admin_token", "")}


def page_admin() -> None:
    theme.header(
        "Admin console",
        "Application-level control: roles, sessions, telemetry and maintenance for RADHA's own "
        "database, vault and caches. It never grants operating-system administrator rights, and "
        "every action is written to the audit log.",
        eyebrow="restricted",
    )
    token = st.session_state.get("admin_token")
    if not token:
        # Ensure a key exists so the console is usable without manual .env edits.
        boot = call(api.post, "/admin/bootstrap")
        if boot and boot.get("created"):
            st.info(f"Generated a new admin key and saved it to .env: {boot['key']}")
        auto_key = (boot or {}).get("key", "")
        left, right = st.columns([1, 1.1], gap="large")
        with left, st.form("admin-login"):
            key = st.text_input("Admin key", type="password", value=auto_key)
            label = st.text_input("Label", value="local operator")
            if st.form_submit_button("Sign in", type="primary"):
                try:
                    result = api.post("/admin/login", {"key": key, "label": label})
                except api.ApiError as exc:
                    st.error(str(exc))
                else:
                    st.session_state["admin_token"] = result["token"]
                    st.session_state["admin_role"] = result["role"]
                    st.session_state["admin_expires"] = result["expires_at"]
                    st.rerun()
        # Auto-sign-in when a key is available so the console opens directly.
        if auto_key and not st.session_state.get("admin_token"):
            try:
                result = api.post("/admin/login", {"key": auto_key, "label": "local operator"})
                st.session_state["admin_token"] = result["token"]
                st.session_state["admin_role"] = result["role"]
                st.session_state["admin_expires"] = result["expires_at"]
                st.rerun()
            except Exception:  # noqa: BLE001
                pass
        with right:
            three_orb.render("approval", height=240, label="restricted")
            st.caption(
                "The key is stored in .env as RADHA_ADMIN_KEY. Sessions expire and can be revoked "
                "from this console."
            )
        return

    overview = call(api.get, "/admin/overview", headers=_admin_headers())
    if not overview:
        if st.button("Sign out"):
            st.session_state.pop("admin_token", None)
            st.rerun()
        return

    system = overview["system"]
    counts = overview["counts"]
    theme.kpis([
        ("Runs", str(counts["runs"]), f"{counts['running']} running"),
        ("Approvals", str(counts["pending_approvals"]), "pending"),
        ("Agents", str(counts["enabled_agents"]), f"of {counts['agents']} registered"),
        ("Database", f"{system['db_bytes'] / 1024 / 1024:.1f} MB", f"{counts['audit_entries']} audit entries"),
        ("Voice clips", f"{system['voice_bytes'] / 1024 / 1024:.1f} MB", f"{counts['voice_turns']} turns"),
        ("Uptime", f"{system['uptime_seconds'] / 60:.0f} min", system["python"]),
    ])

    col1, col2 = st.columns(2, gap="large")
    with col1:
        with st.container(border=True):
            st.markdown("**System**")
            st.dataframe(
                [
                    {"key": "Platform", "value": system["platform"]},
                    {"key": "CPU cores", "value": system["cpu_count"]},
                    {"key": "Disk free", "value": f"{system['disk']['free'] / 1024 ** 3:.1f} GB"},
                    {"key": "Data directory", "value": f"{system['data_bytes'] / 1024 ** 2:.1f} MB"},
                    {"key": "Vault", "value": f"{system['vault_bytes'] / 1024 ** 2:.1f} MB"},
                ],
                use_container_width=True,
                hide_index=True,
            )
        with st.container(border=True):
            st.markdown("**Accessibility**")
            st.caption("Persisted here and applied to the interface on every page.")
            flags = call(api.get, "/settings")["accessibility"]
            with st.form("a11y"):
                values: dict[str, Any] = {}
                values["a11y_contrast"] = st.toggle(
                    "High contrast", value=flags.get("a11y_contrast") == "true")
                values["a11y_large_text"] = st.toggle(
                    "Larger text", value=flags.get("a11y_large_text") == "true")
                values["a11y_reduce_motion"] = st.toggle(
                    "Reduce motion", value=flags.get("a11y_reduce_motion") == "true")
                values["a11y_screen_reader"] = st.toggle(
                    "Screen-reader labels", value=flags.get("a11y_screen_reader") == "true")
                if st.form_submit_button("Save accessibility"):
                    result = call(api.put, "/admin/accessibility", {"values": values},
                                  headers=_admin_headers())
                    if result:
                        for key, value in result.items():
                            st.session_state[key] = value
                        refresh()
                        st.success("Saved. The interface will reflect this immediately.")

    with col2:
        with st.container(border=True):
            st.markdown("**Maintenance**")
            st.caption("Scoped to RADHA's own files. Nothing here touches other applications.")
            actions = [
                ("Sync Obsidian vault", "sync_vault"),
                ("Check agent implementations", "registry_check"),
                ("Clear LLM cache", "clear_llm_cache"),
                ("Clear voice cache", "clear_voice_cache"),
                ("Export audit bundle", "export_bundle"),
            ]
            for label, action in actions:
                if st.button(label, key=f"maint-{action}"):
                    result = call(api.post, "/admin/maintenance", {"action": action},
                                  headers=_admin_headers())
                    if result:
                        st.success(f"{label} · {result['result']}")
            if st.button("Vacuum database"):
                result = call(api.post, "/admin/maintenance", {"action": "vacuum_db"},
                              headers=_admin_headers())
                if result:
                    st.success("Database compacted.")
        with st.container(border=True):
            st.markdown("**Sessions**")
            st.dataframe(overview["sessions"], use_container_width=True, hide_index=True)
            c1, c2 = st.columns(2)
            if c1.button("Sign out"):
                call(api.post, "/admin/logout", headers=_admin_headers())
                st.session_state.pop("admin_token", None)
                st.rerun()
            if c2.button("Revoke all"):
                call(api.post, "/admin/maintenance", {"action": "revoke_sessions"},
                     headers=_admin_headers())
                st.session_state.pop("admin_token", None)
                st.rerun()

    theme.section("Tool matrix", "what each agent may touch")
    rows = []
    for agent in overview["agents"]:
        for tool in overview["tools"]:
            rows.append({
                "agent": agent["name"],
                "tool": tool["name"],
                "allowed": tool["name"] in agent["allowed_tools"],
                "sensitive": ", ".join(tool["sensitive_actions"]) or "—",
            })
    st.dataframe([row for row in rows if row["allowed"]], use_container_width=True, hide_index=True)

    theme.section("Recent events", "last ten")
    st.dataframe(
        [{k: row[k] for k in ("created_at", "event", "actor", "detail")}
         for row in overview["recent"]],
        use_container_width=True,
        hide_index=True,
    )


# ---------------------------------------------------------------------- settings


def page_settings() -> None:
    theme.header(
        "Settings",
        "Runtime behaviour, appearance and learned preferences. Secrets stay in .env so they never "
        "reach the database.",
        eyebrow="configuration",
    )
    data = call(api.get, "/settings")
    if data:
        values = data["values"]
        voice = data.get("voice") or {}
        vault = data.get("vault") or {}
        theme.badge_row([
            (f"LLM · {data['llm_model']}" if data["llm_configured"] else "LLM · offline deterministic",
             "ok" if data["llm_configured"] else "warn"),
            (f"voice · {voice.get('engine', 'off')}", "ok" if voice.get("configured") else "warn"),
            (f"vault · {vault.get('notes', 0)} notes", "info"),
        ])
        with st.form("settings"):
            c1, c2 = st.columns(2)
            retry_limit = c1.number_input("Retry limit", 0, 5, int(values.get("retry_limit", 2)))
            parallel = c2.number_input("Max parallel tasks", 1, 8, int(values.get("max_parallel_tasks", 3)))
            permission = st.selectbox(
                "Permission level",
                ["strict", "standard"],
                index=0 if values.get("permission_level", "strict") == "strict" else 1,
            )
            model = st.text_input("Model", value=values.get("llm_model", ""))
            if st.form_submit_button("Save settings", type="primary"):
                call(api.put, "/settings", {"values": {
                    "retry_limit": str(int(retry_limit)),
                    "max_parallel_tasks": str(int(parallel)),
                    "permission_level": permission,
                    "llm_model": model,
                }})
                refresh()
                st.success("Settings saved.")

        theme.section("Voice & audio", "spoken replies")
        opts = st.session_state.setdefault("voice_opts", {
            "voice_id": "", "model": "eleven_turbo_v2_5", "manual": False,
            "stability": 0.45, "similarity": 0.8, "style": 0.32, "speed": 1.0,
        })
        try:
            voices = api.get("/voice/voices")
        except api.ApiError:
            voices = []
        names = [f"{v['name']} · {v['voice_id'][:6]}" for v in voices] or ["default"]
        ids = [v["voice_id"] for v in voices] or [""]
        index = ids.index(opts["voice_id"]) if opts["voice_id"] in ids else 0
        chosen = st.selectbox("Voice", names, index=index, key="settings-voice-pick")
        opts["voice_id"] = ids[names.index(chosen)] if voices else opts["voice_id"]
        models = ["eleven_turbo_v2_5", "eleven_multilingual_v2", "eleven_flash_v2_5"]
        opts["model"] = st.selectbox(
            "Model", models, index=models.index(opts.get("model", models[0]))
            if opts.get("model") in models else 0, key="settings-voice-model",
        )
        opts["manual"] = st.toggle("Manual tuning", value=opts.get("manual", False), key="settings-voice-manual")
        if opts["manual"]:
            opts["stability"] = st.slider("Stability", 0.0, 1.0, float(opts["stability"]), 0.05, key="sv-stab")
            opts["style"] = st.slider("Expressiveness", 0.0, 1.0, float(opts["style"]), 0.05, key="sv-style")
            opts["similarity"] = st.slider("Clarity", 0.0, 1.0, float(opts["similarity"]), 0.05, key="sv-sim")
            opts["speed"] = st.slider("Pace", 0.8, 1.2, float(opts.get("speed", 1.0)), 0.02, key="sv-speed")
        st.session_state["voice_opts"] = opts

        theme.section("Appearance", "this session")
        st.caption("Persisted accessibility lives in the Admin console.")
        flags = data.get("accessibility") or {}
        c1, c2, c3, c4 = st.columns(4)
        st.session_state["a11y_contrast"] = c1.toggle(
            "High contrast", value=flags.get("a11y_contrast") == "true", key="set-contrast")
        st.session_state["a11y_large_text"] = c2.toggle(
            "Larger text", value=flags.get("a11y_large_text") == "true", key="set-large")
        st.session_state["a11y_reduce_motion"] = c3.toggle(
            "Reduce motion", value=flags.get("a11y_reduce_motion") == "true", key="set-motion")
        st.session_state["a11y_screen_reader"] = c4.toggle(
            "Screen-reader labels", value=flags.get("a11y_screen_reader") == "true", key="set-sr")

        st.caption(
            "Keys are read from .env or the environment: ELEVENLABS_API_KEY, OPENAI_API_KEY, "
            "RADHA_ADMIN_KEY, RADHA_OBSIDIAN_VAULT."
        )

    theme.section("Preferences", "only approved ones apply")
    preferences = call(api.get, "/preferences") or []
    if not preferences:
        theme.empty("No suggestions yet. Complete a run and RADHA GPT will suggest preferences.")
    for pref in preferences:
        with st.container(border=True):
            st.write(f"**{pref['key']} = {pref['value']}** — {pref['state']}")
            st.caption(pref.get("rationale", ""))
            if pref["state"] == "suggested":
                c1, c2 = st.columns(2)
                if c1.button("Approve", key=f"p-a-{pref['id']}", type="primary"):
                    call(api.post, f"/preferences/{pref['id']}/approve", {"decision": "approved"})
                    st.rerun()
                if c2.button("Reject", key=f"p-r-{pref['id']}"):
                    call(api.post, f"/preferences/{pref['id']}/approve", {"decision": "rejected"})
                    st.rerun()


# -------------------------------------------------------------------------- shell

try:
    initial_settings = cached_settings()
except api.ApiError as exc:
    st.error(str(exc))
    st.stop()

_FLAGS = dict(initial_settings.get("accessibility") or {})
for _key in ("a11y_contrast", "a11y_large_text", "a11y_reduce_motion", "a11y_screen_reader"):
    if _key in st.session_state:
        _FLAGS[_key] = "true" if st.session_state[_key] else "false"

theme.inject(_FLAGS)

with st.sidebar:
    theme.brand()
    st.write("")
    st.toggle("Show advanced tools", key="advanced_mode")
    with st.form("command-bar", clear_on_submit=True):
        _command = st.text_input(
            "Command",
            placeholder="open browser · open youtube · search AI news",
            label_visibility="collapsed",
        )
        _run_command = st.form_submit_button(
            "Run command", type="primary", use_container_width=True
        )
    if _run_command and _command.strip():
        try:
            _outcome = api.post(
                "/actions/run",
                {"text": _command.strip()},
                headers=profile_page.headers(),
            )
            st.success(_outcome.get("text", "Done."))
        except api.ApiError as exc:
            st.warning(str(exc))
    page = st.radio("Navigate", _pages(), label_visibility="collapsed")
    st.divider()
    profile_page.account_box()
    st.divider()
    _voice = initial_settings.get("voice") or {}
    _vault = initial_settings.get("vault") or {}
    theme.badge_row([
        ("api linked", "ok"),
        ("voice live" if _voice.get("configured") else "voice offline",
         "ok" if _voice.get("configured") else "warn"),
        (f"vault {_vault.get('notes', 0)}", "info"),
    ])
    st.caption("Goal → plan → agents → verified result")
    st.caption(f"API · {api.BASE_URL}")
    if _vault.get("last_sync"):
        st.caption(f"Vault synced · {_vault['last_sync'][:16]}")

{
    "New run": page_new_run,
    "Live monitor": page_live_monitor,
    "Voice console": voice_page.page_voice,
    "My twin": profile_page.page_profile,
    "Plan preview": page_plan_preview,
    "Approvals": page_approvals,
    "Agent manager": page_agents,
    "Agent nexus": page_agent_nexus,
    "Agent packs": pages_extra.page_packs,
    "Device & web": pages_extra.page_device,
    "Computer control": pages_extra.page_device,
    "Obsidian vault": page_vault,
    "History & templates": page_history,
    "Audit log": page_audit,
    "Evaluation": page_evaluation,
    "Admin console": page_admin,
    "Settings": page_settings,
}[page]()
