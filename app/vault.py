"""Obsidian integration: the agent registry and every run mirrored as notes.

The vault is an ordinary folder of markdown files, so RADHA GPT works with a
real Obsidian vault (point ``RADHA_OBSIDIAN_VAULT`` at it) or the local one in
``data/obsidian-vault``. Notes carry YAML front matter with Dataview-friendly
fields, wikilinks between runs and agents, and a map-of-content index.

Writes are idempotent: syncing twice touches the same files instead of piling
up duplicates, and every note is still a normal markdown file the user can edit
or read without the app.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app import config, repo
from schemas.models import AgentSpec, utcnow

ROOT = "RADHA GPT"
AGENT_DIR = f"{ROOT}/Agents"
RUN_DIR = f"{ROOT}/Runs"
INDEX = f"{ROOT}/Index.md"


class VaultError(RuntimeError):
    pass


# ------------------------------------------------------------------ file helpers


def _yaml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_yaml_value(item) for item in value) + "]"
    text = str(value).replace("\n", " ")
    if not text or re.search(r"[:#\[\]{},&*!|>'\"%@`]", text) or text.strip() != text:
        return json.dumps(text, ensure_ascii=False)
    return text


def _frontmatter(fields: dict[str, Any]) -> str:
    lines = ["---"]
    for key, value in fields.items():
        if value is None:
            continue
        lines.append(f"{key}: {_yaml_value(value)}")
    lines.append("---")
    return "\n".join(lines)


def _safe_name(value: str) -> str:
    cleaned = re.sub(r"[^\w\- ]+", "", value or "note").strip()
    return (cleaned or "note")[:80]


def _path(relative: str) -> Path:
    root = config.vault_dir().resolve()
    target = (root / relative).resolve()
    if root != target and root not in target.parents:
        raise VaultError("refusing to write outside the vault")
    return target


def _write(relative: str, kind: str, title: str, fields: dict[str, Any], body: str) -> str:
    target = _path(relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    content = f"{_frontmatter(fields)}\n\n{body.strip()}\n"
    if not target.exists() or target.read_text(encoding="utf-8") != content:
        target.write_text(content, encoding="utf-8")
    repo.vault_note_touch(relative, kind, title)
    return relative


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")


# --------------------------------------------------------------------- one agent


def write_agent(spec: AgentSpec, stats: dict[str, Any] | None = None) -> str:
    stats = stats or {}
    fields = {
        "type": "agent",
        "name": spec.name,
        "version": spec.version,
        "status": spec.status,
        "capabilities": spec.capabilities,
        "allowed_tools": spec.allowed_tools,
        "sensitive_actions": spec.sensitive_actions,
        "timeout_seconds": spec.timeout_seconds,
        "max_retries": spec.max_retries,
        "priority": spec.priority,
        "fallback": spec.fallback,
        "updated": _stamp(),
        "tags": ["radha/agent", f"radha/agent/{spec.name}"],
    }
    criteria = "\n".join(f"- {item}" for item in spec.verification_criteria) or "- _none_"
    tools = ", ".join(f"`{tool}`" for tool in spec.allowed_tools) or "_no tools_"
    body = f"""# {spec.name}

> {spec.description}

| | |
|---|---|
| Version | {spec.version} |
| Status | **{spec.status}** |
| Capabilities | {", ".join(spec.capabilities) or "—"} |
| Tools | {tools} |
| Sensitive actions | {", ".join(spec.sensitive_actions) or "—"} |
| Timeout | {spec.timeout_seconds}s |
| Retries | {spec.max_retries} |
| Fallback | {"[[" + spec.fallback + "]]" if spec.fallback else "—"} |

## Verification criteria

{criteria}

## Performance

| Metric | Value |
|---|---|
| Tasks routed | {stats.get("tasks", 0)} |
| Passed | {stats.get("passed", 0)} |
| Pass rate | {float(stats.get("pass_rate", 0.0)):.0%} |
| Avg attempts | {float(stats.get("avg_attempts", 0.0)):.2f} |
| Timeouts | {stats.get("timeouts", 0)} |

---
Back to [[Index]] · [[Agents]]
"""
    filename = f"{AGENT_DIR}/{_safe_name(spec.name)}.md"
    return _write(filename, "agent", spec.name, fields, body)


def write_agents() -> dict[str, Any]:
    stats = repo.task_agent_stats()
    written = [write_agent(spec, stats.get(spec.name)) for spec in repo.list_agents()]
    _write_agents_moc()
    return {"count": len(written), "notes": written}


def _write_agents_moc() -> str:
    agents = repo.list_agents()
    rows = "\n".join(
        f"| [[{spec.name}]] | {spec.status} | {', '.join(spec.capabilities)} | "
        f"{'yes' if spec.sensitive_actions else 'no'} |"
        for spec in sorted(agents, key=lambda item: item.name)
    )
    by_status: dict[str, int] = {}
    for spec in agents:
        by_status[spec.status] = by_status.get(spec.status, 0) + 1
    summary = " · ".join(f"{key}: {value}" for key, value in sorted(by_status.items()))
    body = f"""# Agents

{summary}

| Agent | Status | Capabilities | Sensitive |
|---|---|---|---|
{rows or "| _none yet_ | | | |"}

Every agent is one note. Change the front matter and run *Sync vault* with
*import* enabled to push `status`, `timeout_seconds`, `max_retries` and
`priority` back into the registry.

Back to [[Index]]
"""
    return _write(f"{ROOT}/Agents.md", "moc", "Agents", {
        "type": "moc",
        "section": "agents",
        "updated": _stamp(),
        "tags": ["radha/moc"],
    }, body)


# ----------------------------------------------------------------------- one run


def write_run(run_id: str) -> str:
    run = repo.get_run(run_id)
    if run is None:
        raise VaultError(f"unknown run {run_id}")
    graph = repo.load_graph(run_id)
    evidence = repo.list_evidence(run_id)
    approvals = repo.list_approvals(run_id)
    outbox = repo.list_outbox(run_id)
    counts = repo.run_task_counts(run_id)

    fields = {
        "type": "run",
        "run_id": run_id,
        "status": run["status"],
        "created": run["created_at"],
        "ended": run.get("ended_at"),
        "tasks": len(graph.tasks),
        "passed": counts["passed"],
        "failed": counts["failed"],
        "agents": sorted({task.agent for task in graph.tasks if task.agent}),
        "updated": _stamp(),
        "tags": ["radha/run", f"radha/run/{run_id}"],
    }

    task_rows = "\n".join(
        f"| {task.id} | {task.description[:90]} | "
        f"{'[[' + task.agent + ']]' if task.agent else '—'} | {task.status} | {task.attempts} |"
        for task in graph.tasks
    )
    verdicts = "\n".join(
        f"- **{item['task_id']}** attempt {item['attempt']} — {item['verdict']}: "
        f"{item['reason'][:220]}"
        for item in evidence
    ) or "- _no verdicts yet_"
    approval_rows = "\n".join(
        f"- {item['agent']} → `{item['action']}` — {item['decision']} ({item['created_at']})"
        for item in approvals
    ) or "- _none_"
    sent = "\n".join(
        f"- to {item['to_addr']} — {item['subject']}" for item in outbox
    ) or "- _nothing sent_"
    extracted = next(
        (item["extracted"] for item in repo.list_inputs(run_id) if item["kind"] == "aggregate"),
        {},
    )
    fields_rows = "\n".join(
        f"- **{field.get('name')}**: {str(field.get('value'))[:120]} "
        f"({'uncertain' if field.get('uncertain') else 'ok'})"
        for field in (extracted.get("fields") or [])
    ) or "- _nothing extracted_"

    body = f"""# Run {run_id}

> {run["goal"]}

| | |
|---|---|
| Status | **{run["status"]}** |
| Created | {run["created_at"]} |
| Tasks | {counts["total"]} ({counts["passed"]} verified, {counts["failed"]} failed) |
| Retry limit | {run["retry_limit"]} |

## Extracted data

{fields_rows}

## Tasks

| Task | Description | Agent | Status | Attempts |
|---|---|---|---|---|
{task_rows or "| _none_ | | | | |"}

## Evidence

{verdicts}

## Approvals

{approval_rows}

## Outbox

{sent}

---
Back to [[Index]] · [[Agents]]
"""
    return _write(f"{RUN_DIR}/{run_id}.md", "run", run_id, fields, body)


def write_runs(limit: int = 25) -> dict[str, Any]:
    written = [write_run(run["id"]) for run in repo.list_runs(limit)]
    return {"count": len(written), "notes": written}


# ------------------------------------------------------------------------- index


def write_index() -> str:
    runs = repo.list_runs(12)
    agents = repo.list_agents()
    metrics = repo.compute_metrics()
    run_rows = "\n".join(
        f"| [[{run['id']}]] | {run['goal'][:70]} | {run['status']} | {run['created_at'][:10]} |"
        for run in runs
    ) or "| _none yet_ | | | |"
    agent_links = " · ".join(f"[[{spec.name}]]" for spec in agents) or "_no agents_"
    body = f"""# RADHA GPT

```dataview
TABLE status, passed, failed FROM #radha/run SORT created DESC LIMIT 10
```

| | |
|---|---|
| Runs (all time) | {metrics.runs_attempted} |
| Completed | {metrics.runs_completed} |
| Task success | {metrics.task_success_rate:.0%} |
| Verification rate | {metrics.verification_rate:.0%} |
| Recovery rate | {metrics.recovery_rate:.0%} |

## Recent runs

| Run | Goal | Status | Created |
|---|---|---|---|
{run_rows}

## Agents

{agent_links}

## Sections

- [[Agents]] — the registry, one note per agent
- [[RADHA GPT/Runs]] — every run, linked to the agents that worked on it

Synced {_stamp()} · [[Index]]
"""
    return _write(INDEX, "index", "Index", {
        "type": "index",
        "updated": _stamp(),
        "tags": ["radha/index"],
    }, body)


# ----------------------------------------------------------------------- public


def sync_all(runs: int = 25, import_agents: bool = False) -> dict[str, Any]:
    agents = write_agents()
    run_notes = write_runs(runs)
    index = write_index()
    imported = import_from_vault() if import_agents else {"updated": []}
    return {
        "vault": str(config.vault_dir()),
        "agents": agents["count"],
        "runs": run_notes["count"],
        "index": index,
        "imported": imported["updated"],
        "notes": status()["notes"],
    }


def status() -> dict[str, Any]:
    notes = repo.list_vault_notes()
    root = config.vault_dir()
    files = list(root.rglob("*.md"))
    return {
        "vault": str(root),
        "notes": len(notes),
        "files": len(files),
        "indexed": sum(1 for note in notes if note["kind"] == "index"),
        "agents": sum(1 for note in notes if note["kind"] == "agent"),
        "runs": sum(1 for note in notes if note["kind"] == "run"),
        "last_sync": max((note["updated_at"] for note in notes), default=None),
    }


def list_notes() -> list[dict[str, Any]]:
    notes = repo.list_vault_notes()
    for note in notes:
        note["exists"] = _path(note["path"]).exists()
    return notes


def read_note(relative: str, limit: int = 20_000) -> dict[str, Any]:
    target = _path(relative)
    if not target.exists() or target.suffix != ".md":
        raise VaultError(f"no note at {relative}")
    text = target.read_text(encoding="utf-8")
    return {"path": relative, "content": text[:limit], "characters": len(text)}


# ------------------------------------------------------------ vault -> registry


def _parse_frontmatter(text: str) -> dict[str, str]:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    fields: dict[str, str] = {}
    for line in text[3:end].strip().splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            try:
                value = json.loads(value)
            except ValueError:
                value = value[1:-1]
        fields[key.strip()] = value
    return fields


def import_from_vault() -> dict[str, Any]:
    """Read agent front matter back into the registry (Obsidian as the source)."""
    updated: list[str] = []
    root = config.vault_dir() / AGENT_DIR
    if not root.exists():
        return {"updated": updated}
    for path in root.glob("*.md"):
        fields = _parse_frontmatter(path.read_text(encoding="utf-8"))
        name = fields.get("name")
        if not name:
            continue
        spec = repo.get_agent(name)
        if spec is None:
            continue
        patch: dict[str, Any] = {}
        if fields.get("status") in {"draft", "testing", "enabled", "disabled", "retired"}:
            patch["status"] = fields["status"]
        for key, caster in (("timeout_seconds", int), ("max_retries", int), ("priority", int)):
            if fields.get(key):
                try:
                    patch[key] = max(0, caster(fields[key]))
                except ValueError:
                    continue
        if patch and any(getattr(spec, key) != value for key, value in patch.items()):
            patch["version"] = _bump(spec.version)
            repo.save_agent(spec.model_copy(update=patch))
            updated.append(name)
    if updated:
        repo.add_audit_entry_simple(
            "vault.imported", f"updated from Obsidian: {', '.join(updated)}"
        )
    return {"updated": updated}


def _bump(version: str) -> str:
    parts = version.split(".")
    try:
        parts[-1] = str(int(parts[-1]) + 1)
    except (IndexError, ValueError):
        return "1.0.1"
    return ".".join(parts)
