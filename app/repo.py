"""Repository layer: every read and write of RADHA GPT state."""

from __future__ import annotations

import json
from pathlib import Path
import uuid
from typing import Any

from app import config
from app.db import session
from schemas.models import (
    AgentSpec,
    Approval,
    AuditEntry,
    Evidence,
    ExtractedData,
    Metrics,
    Preference,
    Task,
    TaskGraph,
    utcnow,
)


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _loads(value: str | None, default: Any = None) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


# --------------------------------------------------------------------------- runs


def create_run(goal: str, retry_limit: int | None = None, inject_failure: str | None = None) -> str:
    run_id = uuid.uuid4().hex[:12]
    with session() as conn:
        conn.execute(
            "INSERT INTO runs (id, goal, status, inject_failure, retry_limit, created_at) "
            "VALUES (?, ?, 'draft', ?, ?, ?)",
            (
                run_id,
                goal,
                inject_failure,
                retry_limit if retry_limit is not None else config.default_retry_limit(),
                utcnow(),
            ),
        )
    return run_id


def get_run(run_id: str) -> dict | None:
    with session() as conn:
        row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        return None
    run = dict(row)
    run["agent_versions"] = _loads(row["agent_versions"], {})
    return run


def list_runs(limit: int = 50) -> list[dict]:
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM runs ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)
        ).fetchall()
    results = []
    for row in rows:
        run = dict(row)
        run["agent_versions"] = _loads(row["agent_versions"], {})
        results.append(run)
    return results


def update_run(run_id: str, **fields: Any) -> None:
    if not fields:
        return
    if "agent_versions" in fields:
        fields["agent_versions"] = _dumps(fields["agent_versions"])
    columns = ", ".join(f"{key} = ?" for key in fields)
    with session() as conn:
        conn.execute(
            f"UPDATE runs SET {columns} WHERE id = ?", (*fields.values(), run_id)
        )


def set_run_status(run_id: str, status: str) -> None:
    fields: dict[str, Any] = {"status": status}
    if status == "running":
        fields["started_at"] = utcnow()
    if status in {"completed", "failed", "blocked", "cancelled"}:
        fields["ended_at"] = utcnow()
    update_run(run_id, **fields)


# ------------------------------------------------------------------- inputs / extraction


def save_input(
    run_id: str,
    filename: str,
    kind: str,
    text: str,
    extracted: ExtractedData | None = None,
) -> int:
    with session() as conn:
        cursor = conn.execute(
            "INSERT INTO inputs (run_id, filename, kind, text, extracted, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                run_id,
                filename,
                kind,
                text,
                _dumps(extracted.model_dump() if extracted else {}),
                utcnow(),
            ),
        )
        return int(cursor.lastrowid)


def list_inputs(run_id: str) -> list[dict]:
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM inputs WHERE run_id = ? ORDER BY id", (run_id,)
        ).fetchall()
    results = []
    for row in rows:
        item = dict(row)
        item["extracted"] = _loads(row["extracted"], {})
        results.append(item)
    return results


def save_extracted_state(run_id: str, extracted: ExtractedData) -> None:
    with session() as conn:
        conn.execute(
            "DELETE FROM inputs WHERE run_id = ? AND kind = 'aggregate'", (run_id,)
        )
        conn.execute(
            "INSERT INTO inputs (run_id, filename, kind, text, extracted, created_at) "
            "VALUES (?, '__aggregate__', 'aggregate', ?, ?, ?)",
            (run_id, extracted.summary, _dumps(extracted.model_dump()), utcnow()),
        )


# ----------------------------------------------------------------------------- tasks


def save_graph(run_id: str, graph: TaskGraph) -> None:
    with session() as conn:
        conn.execute("DELETE FROM task_dependencies WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM tasks WHERE run_id = ?", (run_id,))
        for task in graph.tasks:
            conn.execute(
                "INSERT INTO tasks (run_id, id, description, capability, depends_on, "
                "success_criterion, agent, agent_version, status, attempts, input, output, "
                "error, failure_kind, tools_used) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    task.id,
                    task.description,
                    task.capability,
                    _dumps(task.depends_on),
                    task.success_criterion,
                    task.agent,
                    task.agent_version,
                    task.status,
                    task.attempts,
                    _dumps(task.input),
                    _dumps(task.output) if task.output is not None else None,
                    task.error,
                    task.failure_kind,
                    _dumps(task.tools_used),
                ),
            )
            for dep in task.depends_on:
                conn.execute(
                    "INSERT OR IGNORE INTO task_dependencies (run_id, task_id, depends_on) "
                    "VALUES (?, ?, ?)",
                    (run_id, task.id, dep),
                )


def load_graph(run_id: str) -> TaskGraph:
    run = get_run(run_id)
    goal = run["goal"] if run else ""
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM tasks WHERE run_id = ? ORDER BY rowid", (run_id,)
        ).fetchall()
    tasks = []
    for row in rows:
        tasks.append(
            Task(
                id=row["id"],
                description=row["description"],
                capability=row["capability"],
                depends_on=_loads(row["depends_on"], []),
                success_criterion=row["success_criterion"],
                agent=row["agent"],
                agent_version=row["agent_version"],
                status=row["status"],
                attempts=row["attempts"],
                input=_loads(row["input"], {}),
                output=_loads(row["output"], None),
                error=row["error"],
                failure_kind=row["failure_kind"],
                tools_used=_loads(row["tools_used"], []),
            )
        )
    return TaskGraph(goal=goal, tasks=tasks)


def update_task(run_id: str, task: Task) -> None:
    with session() as conn:
        conn.execute(
            "UPDATE tasks SET description = ?, capability = ?, depends_on = ?, "
            "success_criterion = ?, agent = ?, agent_version = ?, status = ?, attempts = ?, "
            "input = ?, output = ?, error = ?, failure_kind = ?, tools_used = ? "
            "WHERE run_id = ? AND id = ?",
            (
                task.description,
                task.capability,
                _dumps(task.depends_on),
                task.success_criterion,
                task.agent,
                task.agent_version,
                task.status,
                task.attempts,
                _dumps(task.input),
                _dumps(task.output) if task.output is not None else None,
                task.error,
                task.failure_kind,
                _dumps(task.tools_used),
                run_id,
                task.id,
            ),
        )


def list_tasks(run_id: str) -> list[Task]:
    return load_graph(run_id).tasks


def task_agent_stats() -> dict[str, dict[str, Any]]:
    """Per-agent task counts and pass rates, computed from stored tasks."""
    with session() as conn:
        rows = conn.execute(
            "SELECT agent, COUNT(*) AS tasks, "
            "SUM(CASE WHEN status = 'passed' THEN 1 ELSE 0 END) AS passed, "
            "AVG(attempts) AS avg_attempts "
            "FROM tasks WHERE agent IS NOT NULL GROUP BY agent"
        ).fetchall()
        timeouts = conn.execute(
            "SELECT agent, COUNT(*) AS n FROM tasks WHERE failure_kind = 'timeout' "
            "AND agent IS NOT NULL GROUP BY agent"
        ).fetchall()
    stats = {
        row["agent"]: {
            "tasks": row["tasks"],
            "passed": row["passed"] or 0,
            "pass_rate": (row["passed"] or 0) / row["tasks"] if row["tasks"] else 0.0,
            "avg_attempts": row["avg_attempts"] or 0.0,
            "timeouts": 0,
        }
        for row in rows
    }
    for row in timeouts:
        stats.setdefault(row["agent"], {"tasks": 0, "passed": 0, "pass_rate": 0.0,
                                       "avg_attempts": 0.0, "timeouts": 0})
        stats[row["agent"]]["timeouts"] = row["n"]
    return stats


# -------------------------------------------------------------------------- evidence


def save_evidence(run_id: str, evidence: Evidence, attempt: int = 1) -> int:
    with session() as conn:
        cursor = conn.execute(
            "INSERT INTO evidence (run_id, task_id, attempt, verdict, checks, "
            "source_passages, reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                run_id,
                evidence.task_id,
                attempt,
                evidence.verdict,
                _dumps(evidence.checks),
                _dumps(evidence.source_passages),
                evidence.reason,
                evidence.created_at,
            ),
        )
        return int(cursor.lastrowid)


def list_evidence(run_id: str) -> list[dict]:
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM evidence WHERE run_id = ? ORDER BY id", (run_id,)
        ).fetchall()
    results = []
    for row in rows:
        item = dict(row)
        item["checks"] = _loads(row["checks"], [])
        item["source_passages"] = _loads(row["source_passages"], [])
        results.append(item)
    return results


# ---------------------------------------------------------------------------- agents


def save_agent(spec: AgentSpec) -> None:
    with session() as conn:
        conn.execute(
            "INSERT INTO agents (name, spec, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(name) DO UPDATE SET spec = excluded.spec, updated_at = excluded.updated_at",
            (spec.name, _dumps(spec.model_dump()), utcnow()),
        )


def get_agent(name: str) -> AgentSpec | None:
    with session() as conn:
        row = conn.execute("SELECT spec FROM agents WHERE name = ?", (name,)).fetchone()
    if row is None:
        return None
    return AgentSpec(**_loads(row["spec"], {}))


def list_agents() -> list[AgentSpec]:
    with session() as conn:
        rows = conn.execute("SELECT spec FROM agents ORDER BY name").fetchall()
    return [AgentSpec(**_loads(row["spec"], {})) for row in rows]


# ------------------------------------------------------------------------- approvals


def create_approval(
    run_id: str,
    task_id: str | None,
    agent: str,
    action: str,
    payload: dict[str, Any],
) -> int:
    with session() as conn:
        cursor = conn.execute(
            "INSERT INTO approvals (run_id, task_id, agent, action, payload, decision, "
            "created_at) VALUES (?, ?, ?, ?, ?, 'pending', ?)",
            (run_id, task_id, agent, action, _dumps(payload), utcnow()),
        )
        return int(cursor.lastrowid)


def get_approval(approval_id: int) -> Approval | None:
    with session() as conn:
        row = conn.execute(
            "SELECT * FROM approvals WHERE id = ?", (approval_id,)
        ).fetchone()
    if row is None:
        return None
    return Approval(
        id=row["id"],
        run_id=row["run_id"],
        task_id=row["task_id"],
        agent=row["agent"],
        action=row["action"],
        payload=_loads(row["payload"], {}),
        decision=row["decision"],
        created_at=row["created_at"],
        decided_at=row["decided_at"],
    )


def list_approvals(run_id: str | None = None, pending_only: bool = False) -> list[dict]:
    query = "SELECT * FROM approvals"
    clauses = []
    args: list[Any] = []
    if run_id:
        clauses.append("run_id = ?")
        args.append(run_id)
    if pending_only:
        clauses.append("decision = 'pending'")
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY id"
    with session() as conn:
        rows = conn.execute(query, args).fetchall()
    results = []
    for row in rows:
        item = dict(row)
        item["payload"] = _loads(row["payload"], {})
        results.append(item)
    return results


def decide_approval(approval_id: int, decision: str) -> Approval | None:
    with session() as conn:
        conn.execute(
            "UPDATE approvals SET decision = ?, decided_at = ? WHERE id = ?",
            (decision, utcnow(), approval_id),
        )
    return get_approval(approval_id)


def task_approved_actions(run_id: str, task_id: str) -> set[str]:
    """Actions already approved for a task, so a resumed run does not ask twice."""
    with session() as conn:
        rows = conn.execute(
            "SELECT action FROM approvals WHERE run_id = ? AND task_id = ? "
            "AND decision = 'approved'",
            (run_id, task_id),
        ).fetchall()
    return {row["action"] for row in rows}


# ------------------------------------------------------------------------ preferences


def add_preference(key: str, value: str, rationale: str = "", state: str = "suggested") -> int:
    with session() as conn:
        existing = conn.execute(
            "SELECT id FROM preferences WHERE key = ? AND value = ?", (key, value)
        ).fetchone()
        if existing:
            return int(existing["id"])
        cursor = conn.execute(
            "INSERT INTO preferences (key, value, state, rationale, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (key, value, state, rationale, utcnow()),
        )
        return int(cursor.lastrowid)


def list_preferences(state: str | None = None) -> list[Preference]:
    query = "SELECT * FROM preferences"
    args: list[Any] = []
    if state:
        query += " WHERE state = ?"
        args.append(state)
    query += " ORDER BY id"
    with session() as conn:
        rows = conn.execute(query, args).fetchall()
    return [Preference(**dict(row)) for row in rows]


def set_preference_state(preference_id: int, state: str) -> Preference | None:
    with session() as conn:
        conn.execute(
            "UPDATE preferences SET state = ? WHERE id = ?", (state, preference_id)
        )
        row = conn.execute(
            "SELECT * FROM preferences WHERE id = ?", (preference_id,)
        ).fetchone()
    return Preference(**dict(row)) if row else None


def approved_preferences() -> dict[str, str]:
    return {p.key: p.value for p in list_preferences("approved")}


# -------------------------------------------------------------------------- templates


def save_template(name: str, goal: str, graph: TaskGraph) -> int:
    with session() as conn:
        cursor = conn.execute(
            "INSERT INTO templates (name, goal, graph, created_at) VALUES (?, ?, ?, ?)",
            (name, goal, _dumps(graph.model_dump()), utcnow()),
        )
        return int(cursor.lastrowid)


def list_templates() -> list[dict]:
    with session() as conn:
        rows = conn.execute("SELECT * FROM templates ORDER BY id DESC").fetchall()
    results = []
    for row in rows:
        item = dict(row)
        item["graph"] = _loads(row["graph"], {})
        results.append(item)
    return results


# ------------------------------------------------------------------------------ audit


def add_audit(entry: AuditEntry) -> int:
    with session() as conn:
        cursor = conn.execute(
            "INSERT INTO audit_log (run_id, event, detail, actor, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (entry.run_id, entry.event, entry.detail, entry.actor, entry.created_at),
        )
        return int(cursor.lastrowid)


def list_audit(
    run_id: str | None = None,
    event: str | None = None,
    limit: int = 500,
) -> list[dict]:
    clauses = []
    args: list[Any] = []
    if run_id:
        clauses.append("run_id = ?")
        args.append(run_id)
    if event:
        clauses.append("event LIKE ?")
        args.append(f"%{event}%")
    query = "SELECT * FROM audit_log"
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    with session() as conn:
        rows = conn.execute(query, args).fetchall()
    return [dict(row) for row in rows]


# ------------------------------------------------------------------ records / outbox


def record_upsert(run_id: str | None, kind: str, key: str, value: dict[str, Any]) -> int:
    with session() as conn:
        existing = conn.execute(
            "SELECT id FROM records WHERE kind = ? AND key = ?", (kind, key)
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE records SET value = ?, run_id = ?, updated_at = ? WHERE id = ?",
                (_dumps(value), run_id, utcnow(), existing["id"]),
            )
            return int(existing["id"])
        cursor = conn.execute(
            "INSERT INTO records (run_id, kind, key, value, updated_at) VALUES (?, ?, ?, ?, ?)",
            (run_id, kind, key, _dumps(value), utcnow()),
        )
        return int(cursor.lastrowid)


def record_query(kind: str) -> list[dict]:
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM records WHERE kind = ? ORDER BY id", (kind,)
        ).fetchall()
    results = []
    for row in rows:
        item = dict(row)
        item["value"] = _loads(row["value"], {})
        results.append(item)
    return results


def add_outbox(run_id: str, to_addr: str, subject: str, body: str, status: str = "sent") -> int:
    with session() as conn:
        cursor = conn.execute(
            "INSERT INTO outbox (run_id, to_addr, subject, body, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, to_addr, subject, body, status, utcnow()),
        )
        return int(cursor.lastrowid)


def list_outbox(run_id: str | None = None) -> list[dict]:
    query = "SELECT * FROM outbox"
    args: list[Any] = []
    if run_id:
        query += " WHERE run_id = ?"
        args.append(run_id)
    query += " ORDER BY id"
    with session() as conn:
        rows = conn.execute(query, args).fetchall()
    return [dict(row) for row in rows]


# --------------------------------------------------------------------------- settings


DEFAULT_SETTINGS = {
    "retry_limit": str(config.default_retry_limit()),
    "max_parallel_tasks": str(config.max_parallel_tasks()),
    "permission_level": "strict",  # strict | standard
    "llm_model": config.llm_model(),
}


def get_settings() -> dict[str, str]:
    with session() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    settings = dict(DEFAULT_SETTINGS)
    settings.update({row["key"]: row["value"] for row in rows})
    return settings


def set_setting(key: str, value: str) -> None:
    with session() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


# ---------------------------------------------------------------------------- metrics


def compute_metrics() -> Metrics:
    with session() as conn:
        runs = conn.execute(
            "SELECT COUNT(*) AS total, "
            "SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed, "
            "SUM(CASE WHEN status = 'blocked' THEN 1 ELSE 0 END) AS blocked "
            "FROM runs"
        ).fetchone()
        tasks = conn.execute(
            "SELECT COUNT(*) AS total, "
            "SUM(CASE WHEN status = 'passed' THEN 1 ELSE 0 END) AS passed "
            "FROM tasks"
        ).fetchone()
        verdicts = conn.execute("SELECT COUNT(*) AS n FROM evidence").fetchone()
        recovery_rows = conn.execute(
            "SELECT detail FROM audit_log WHERE event = 'recovery.rerun'"
        ).fetchall()
        recovered_ok = conn.execute(
            "SELECT COUNT(*) AS n FROM audit_log WHERE event = 'recovery.succeeded'"
        ).fetchone()
        approvals = conn.execute("SELECT COUNT(*) AS n FROM approvals").fetchone()
        checks = conn.execute("SELECT COUNT(*) AS n FROM manual_checks").fetchone()
        matches = conn.execute(
            "SELECT COUNT(*) AS n FROM manual_checks mc JOIN evidence e "
            "ON e.run_id = mc.run_id AND e.task_id = mc.task_id AND e.verdict = mc.verdict"
        ).fetchone()

    skipped = 0
    full = 0
    for row in recovery_rows:
        detail = _loads(row["detail"], {})
        skipped += int(detail.get("skipped", 0))
        full += int(detail.get("full_replan", 0))

    metrics = Metrics(
        runs_attempted=runs["total"] or 0,
        runs_completed=runs["completed"] or 0,
        tasks_total=tasks["total"] or 0,
        tasks_passed=tasks["passed"] or 0,
        verdicts_checked=verdicts["n"] or 0,
        recovery_attempts=len(recovery_rows),
        recovery_successes=recovered_ok["n"] or 0,
        tasks_skipped_on_recovery=skipped,
        tasks_in_full_replans=full,
        approvals_total=approvals["n"] or 0,
        approvals_gated=approvals["n"] or 0,
        manual_checks=checks["n"] or 0,
        manual_matches=matches["n"] or 0,
    )
    return metrics


def save_manual_check(run_id: str, task_id: str, verdict: str, note: str = "") -> None:
    with session() as conn:
        conn.execute(
            "INSERT INTO manual_checks (run_id, task_id, verdict, note, created_at) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(run_id, task_id) DO UPDATE SET verdict = excluded.verdict, "
            "note = excluded.note, created_at = excluded.created_at",
            (run_id, task_id, verdict, note, utcnow()),
        )


# ------------------------------------------------------------------------ llm cache


def cache_get(key: str) -> str | None:
    with session() as conn:
        row = conn.execute("SELECT response FROM llm_cache WHERE key = ?", (key,)).fetchone()
    return row["response"] if row else None


def cache_put(key: str, response: str) -> None:
    with session() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO llm_cache (key, response, created_at) VALUES (?, ?, ?)",
            (key, response, utcnow()),
        )


# ------------------------------------------------------------------ run summaries


def run_task_counts(run_id: str) -> dict[str, Any]:
    with session() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS total, "
            "COALESCE(SUM(CASE WHEN status = 'passed' THEN 1 ELSE 0 END), 0) AS passed, "
            "COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed "
            "FROM tasks WHERE run_id = ?",
            (run_id,),
        ).fetchone()
    total = int(row["total"] or 0)
    passed = int(row["passed"] or 0)
    return {
        "total": total,
        "passed": passed,
        "failed": int(row["failed"] or 0),
        "progress": (passed / total) if total else 0.0,
    }


def runs_overview(limit: int = 50) -> list[dict]:
    """Runs with their task counts in a single query.

    The API used to call ``list_tasks`` per run, which is one query per row on
    the history page. This joins once and keeps the same response shape.
    """
    with session() as conn:
        rows = conn.execute(
            "SELECT r.*, COUNT(t.id) AS task_count, "
            "COALESCE(SUM(CASE WHEN t.status = 'passed' THEN 1 ELSE 0 END), 0) AS passed_count, "
            "COALESCE(SUM(CASE WHEN t.status = 'failed' THEN 1 ELSE 0 END), 0) AS failed_count "
            "FROM runs r LEFT JOIN tasks t ON t.run_id = r.id "
            "GROUP BY r.id ORDER BY r.created_at DESC, r.rowid DESC LIMIT ?",
            (limit,),
        ).fetchall()
    results = []
    for row in rows:
        run = dict(row)
        run["agent_versions"] = _loads(row["agent_versions"], {})
        results.append(run)
    return results


def count(table: str) -> int:
    if table not in {"audit_log", "voice_turns", "tasks", "runs", "approvals", "evidence"}:
        raise ValueError(f"unknown table {table}")
    with session() as conn:
        row = conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
    return int(row["n"])


def add_audit_entry_simple(event: str, detail: str = "", actor: str = "admin") -> int:
    return add_audit(AuditEntry(event=event, detail=detail, actor=actor, created_at=utcnow()))


def clear_llm_cache() -> int:
    with session() as conn:
        row = conn.execute("SELECT COUNT(*) AS n FROM llm_cache").fetchone()
        conn.execute("DELETE FROM llm_cache")
    return int(row["n"])


def list_tools_public() -> list[dict]:
    from tools import all_tools

    return all_tools()


# --------------------------------------------------------------------------- voice


def voice_clip_get(key: str) -> dict | None:
    with session() as conn:
        row = conn.execute("SELECT * FROM voice_clips WHERE key = ?", (key,)).fetchone()
    return dict(row) if row else None


def voice_clip_put(key: str, text: str, path: str, voice_id: str, model: str) -> None:
    with session() as conn:
        conn.execute(
            "INSERT INTO voice_clips (key, text, path, voice_id, model, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET "
            "path = excluded.path, voice_id = excluded.voice_id, model = excluded.model",
            (key, text, path, voice_id, model, utcnow()),
        )


def voice_clip_stats() -> dict[str, int]:
    with session() as conn:
        rows = conn.execute("SELECT path FROM voice_clips").fetchall()
    total = 0
    for row in rows:
        try:
            total += Path(row["path"]).stat().st_size
        except OSError:
            continue
    return {"clips": len(rows), "bytes": total}


def voice_clip_clear() -> None:
    with session() as conn:
        conn.execute("DELETE FROM voice_clips")


def voice_clip_prune() -> int:
    with session() as conn:
        rows = conn.execute("SELECT key, path FROM voice_clips").fetchall()
        missing = [row["key"] for row in rows if not Path(row["path"]).exists()]
        for key in missing:
            conn.execute("DELETE FROM voice_clips WHERE key = ?", (key,))
    return len(missing)


def add_voice_turn(
    session_id: str,
    role: str,
    text: str,
    audio_key: str | None = None,
    latency_ms: float | None = None,
) -> int:
    with session() as conn:
        cursor = conn.execute(
            "INSERT INTO voice_turns (session_id, role, text, audio_key, latency_ms, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, role, text[:4000], audio_key, latency_ms, utcnow()),
        )
        return int(cursor.lastrowid)


def list_voice_turns(session_id: str | None = None, limit: int = 50) -> list[dict]:
    with session() as conn:
        if session_id:
            rows = conn.execute(
                "SELECT * FROM voice_turns WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                (session_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM voice_turns ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
    return [dict(row) for row in reversed(rows)]


def clear_voice_turns(session_id: str | None = None) -> int:
    with session() as conn:
        if session_id:
            cursor = conn.execute("DELETE FROM voice_turns WHERE session_id = ?", (session_id,))
        else:
            cursor = conn.execute("DELETE FROM voice_turns")
    return int(cursor.rowcount or 0)


# --------------------------------------------------------------------------- vault


def vault_note_touch(path: str, kind: str, title: str) -> None:
    with session() as conn:
        conn.execute(
            "INSERT INTO vault_notes (path, kind, title, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(path) DO UPDATE SET kind = excluded.kind, title = excluded.title, "
            "updated_at = excluded.updated_at",
            (path, kind, title, utcnow()),
        )


def list_vault_notes() -> list[dict]:
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM vault_notes ORDER BY kind, path"
        ).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------- packs


def save_pack(pack: dict) -> None:
    with session() as conn:
        conn.execute(
            "INSERT INTO agent_packs (slug, name, source, path, summary, kind, language, license, "
            "capabilities, requirements, entry, adopted, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(slug) DO UPDATE SET name = excluded.name, source = excluded.source, "
            "path = excluded.path, summary = excluded.summary, kind = excluded.kind, "
            "language = excluded.language, license = excluded.license, "
            "capabilities = excluded.capabilities, requirements = excluded.requirements, "
            "entry = excluded.entry, updated_at = excluded.updated_at",
            (
                pack["slug"],
                pack["name"],
                pack.get("source", ""),
                pack.get("path", ""),
                pack.get("summary", "")[:600],
                pack.get("kind", "library"),
                pack.get("language", ""),
                pack.get("license", ""),
                _dumps(pack.get("capabilities", [])),
                _dumps(pack.get("requirements", [])),
                _dumps(pack.get("entry", {})),
                pack.get("adopted"),
                pack.get("updated_at") or utcnow(),
            ),
        )


def _pack_row(row) -> dict:
    item = dict(row)
    for key in ("capabilities", "requirements", "entry"):
        item[key] = _loads(row[key], [] if key != "entry" else {})
    return item


def get_pack(slug: str) -> dict | None:
    with session() as conn:
        row = conn.execute("SELECT * FROM agent_packs WHERE slug = ?", (slug,)).fetchone()
    return _pack_row(row) if row else None


def list_packs() -> list[dict]:
    with session() as conn:
        rows = conn.execute("SELECT * FROM agent_packs ORDER BY name").fetchall()
    return [_pack_row(row) for row in rows]


def set_pack_adopted(slug: str, agent_name: str | None) -> None:
    with session() as conn:
        conn.execute(
            "UPDATE agent_packs SET adopted = ?, updated_at = ? WHERE slug = ?",
            (agent_name, utcnow(), slug),
        )
