"""In-app administration: roles, sessions, telemetry and maintenance.

Scope, stated plainly: this is administration of RADHA GPT itself — its
database, vault, caches and agent registry. It deliberately does *not* raise
the process to operating-system administrator rights. Every action here is
scoped to the project folder, requires an explicit admin session, and is
written to the audit log so nothing happens quietly.

Roles
-----
``viewer``   read the console and telemetry
``operator`` viewer + maintenance actions (vault sync, cache clearing)
``admin``    operator + session revocation and database maintenance
"""

from __future__ import annotations

import hashlib
import os
import platform
import secrets
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app import config, repo, vault, voice
from app.db import session
from schemas.models import utcnow

ROLES = {"viewer": 0, "operator": 1, "admin": 2}
_STARTED = time.time()

A11Y_DEFAULTS = {
    "a11y_contrast": "false",
    "a11y_large_text": "false",
    "a11y_reduce_motion": "false",
    "a11y_screen_reader": "false",
}


class AdminError(PermissionError):
    def __init__(self, message: str, status: int = 403):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------------- tokens


def configured() -> bool:
    return bool(config.admin_key())


def bootstrap_key() -> tuple[str, bool]:
    """Ensure an admin key exists, generating and persisting one if needed.

    Returns (key, created). The key is written to .env and the process env so
    the gate works without a manual edit or restart.
    """
    existing = config.admin_key()
    if existing:
        return existing, False
    key = secrets.token_urlsafe(24)
    env_path = config.PROJECT_ROOT / ".env"
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    except OSError:
        lines = []
    lines = [ln for ln in lines if not ln.strip().startswith("RADHA_ADMIN_KEY=")]
    lines.append("RADHA_ADMIN_KEY=" + key)
    try:
        env_path.write_text(chr(10).join(lines) + chr(10), encoding="utf-8")
    except OSError:
        pass
    os.environ["RADHA_ADMIN_KEY"] = key
    return key, True


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def login(key: str, label: str = "operator") -> dict[str, Any]:
    if not configured():
        raise AdminError(
            "No admin key is configured. Set RADHA_ADMIN_KEY in .env (or the "
            "environment) and restart the API.",
            status=503,
        )
    if not key or not secrets.compare_digest(key.strip(), config.admin_key()):
        raise AdminError("That admin key is not correct.", status=401)
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(hours=config.admin_session_hours())
    with session() as conn:
        conn.execute(
            "INSERT INTO admin_sessions (token_hash, role, label, created_at, expires_at) "
            "VALUES (?, 'admin', ?, ?, ?)",
            (_hash(token), (label or "admin")[:60], utcnow(), expires.isoformat(timespec="seconds")),
        )
    repo.add_audit_entry_simple("admin.login", f"session started ({label or 'admin'})")
    return {"token": token, "role": "admin", "expires_at": expires.isoformat(timespec="seconds")}


def verify(token: str | None) -> dict[str, Any]:
    if not token:
        raise AdminError("Sign in to the admin console first.", status=401)
    with session() as conn:
        row = conn.execute(
            "SELECT * FROM admin_sessions WHERE token_hash = ?", (_hash(token),)
        ).fetchone()
    if row is None:
        raise AdminError("This admin session is not valid.", status=401)
    expires = datetime.fromisoformat(row["expires_at"])
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < datetime.now(timezone.utc):
        logout(token)
        raise AdminError("This admin session expired. Sign in again.", status=401)
    return {"role": row["role"], "label": row["label"], "expires_at": row["expires_at"]}


def require(token: str | None, minimum: str = "operator") -> dict[str, Any]:
    session_info = verify(token)
    if ROLES.get(session_info["role"], -1) < ROLES[minimum]:
        raise AdminError(f"This action needs the {minimum} role.")
    return session_info


def logout(token: str | None) -> dict[str, Any]:
    if token:
        with session() as conn:
            conn.execute("DELETE FROM admin_sessions WHERE token_hash = ?", (_hash(token),))
    return {"ok": True}


def active_sessions() -> list[dict[str, Any]]:
    with session() as conn:
        rows = conn.execute(
            "SELECT role, label, created_at, expires_at FROM admin_sessions ORDER BY created_at DESC"
        ).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------- telemetry


def _dir_size(path: Path) -> int:
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                continue
    return total


def system_snapshot() -> dict[str, Any]:
    db_file = config.db_path()
    usage = shutil.disk_usage(config.data_dir())
    memory: dict[str, Any] = {}
    try:  # psutil is optional; stdlib has no memory API on Windows.
        import psutil  # type: ignore

        vm = psutil.virtual_memory()
        memory = {"total": vm.total, "available": vm.available, "percent": vm.percent}
    except Exception:  # noqa: BLE001 - purely informational
        memory = {}
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": sys.version.split()[0],
        "cpu_count": os.cpu_count(),
        "memory": memory,
        "disk": {"total": usage.total, "free": usage.free, "used": usage.used},
        "db_path": str(db_file),
        "db_bytes": db_file.stat().st_size if db_file.exists() else 0,
        "wal_bytes": db_file.with_suffix(".db-wal").stat().st_size
        if db_file.with_suffix(".db-wal").exists()
        else 0,
        "data_bytes": _dir_size(config.data_dir()),
        "voice_bytes": _dir_size(config.voice_dir()),
        "vault_bytes": _dir_size(config.vault_dir()),
        "uptime_seconds": round(time.time() - _STARTED, 1),
        "admin_configured": configured(),
    }


def overview() -> dict[str, Any]:
    runs = repo.list_runs(200)
    agents = repo.list_agents()
    tools = repo.list_tools_public()
    pending = repo.list_approvals(pending_only=True)
    return {
        "system": system_snapshot(),
        "counts": {
            "runs": len(runs),
            "running": sum(1 for run in runs if run["status"] == "running"),
            "awaiting_approval": sum(1 for run in runs if run["status"] == "awaiting_approval"),
            "pending_approvals": len(pending),
            "agents": len(agents),
            "enabled_agents": sum(1 for spec in agents if spec.status == "enabled"),
            "audit_entries": repo.count("audit_log"),
            "voice_turns": repo.count("voice_turns"),
            "tasks": repo.count("tasks"),
        },
        "voice": voice.status(),
        "vault": vault.status(),
        "llm": {
            "configured": bool(config.llm_api_key()),
            "model": config.llm_model(),
            "offline_mode": config.offline_mode(),
        },
        "sessions": active_sessions(),
        "tools": tools,
        "agents": [
            {
                "name": spec.name,
                "status": spec.status,
                "allowed_tools": spec.allowed_tools,
                "sensitive_actions": spec.sensitive_actions,
            }
            for spec in agents
        ],
        "recent": repo.list_audit(limit=10),
    }


# -------------------------------------------------------------------- maintenance


def maintenance(action: str, token: str | None) -> dict[str, Any]:
    info = require(token, "operator" if action != "vacuum_db" else "admin")
    action = (action or "").strip()
    if action == "sync_vault":
        result = vault.sync_all(import_agents=True)
    elif action == "clear_llm_cache":
        result = {"cleared": repo.clear_llm_cache()}
    elif action == "clear_voice_cache":
        result = voice.clear_cache()
    elif action == "vacuum_db":
        with session() as conn:
            conn.execute("VACUUM")
        result = {"vacuumed": True}
    elif action == "registry_check":
        enabled = [spec for spec in repo.list_agents() if spec.status == "enabled"]
        missing = [spec.name for spec in enabled if not _has_runner(spec.name)]
        result = {"enabled": len(enabled), "missing_implementations": missing}
    elif action == "export_bundle":
        result = _export_bundle()
    elif action == "revoke_sessions":
        if ROLES[info["role"]] < ROLES["admin"]:
            raise AdminError("Only an admin can revoke sessions.")
        with session() as conn:
            conn.execute("DELETE FROM admin_sessions")
        result = {"revoked": True}
    else:
        raise AdminError(f"unknown maintenance action {action}", status=422)

    repo.add_audit_entry_simple(
        f"admin.{action}", f"by {info['label']}: {str(result)[:300]}"
    )
    return {"ok": True, "action": action, "result": result}


def _has_runner(name: str) -> bool:
    from agents import runner_for

    return runner_for(name) is not None


def _export_bundle() -> dict[str, Any]:
    import json

    target = config.data_dir() / "exports"
    target.mkdir(parents=True, exist_ok=True)
    path = target / f"radha-bundle-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    payload = {
        "exported_at": utcnow(),
        "runs": repo.list_runs(500),
        "agents": [spec.model_dump() for spec in repo.list_agents()],
        "audit": repo.list_audit(limit=5000),
        "settings": repo.get_settings(),
        "metrics": repo.compute_metrics().model_dump(),
    }
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return {"path": str(path), "bytes": path.stat().st_size}


# ------------------------------------------------------------------ accessibility


def accessibility() -> dict[str, str]:
    stored = repo.get_settings()
    return {key: stored.get(key, default) for key, default in A11Y_DEFAULTS.items()}


def set_accessibility(values: dict[str, Any]) -> dict[str, str]:
    allowed = set(A11Y_DEFAULTS)
    for key, value in values.items():
        if key not in allowed:
            raise AdminError(f"unknown accessibility setting {key}", status=422)
        repo.set_setting(key, "true" if str(value).lower() in {"1", "true", "yes", "on"} else "false")
    repo.add_audit_entry_simple("admin.accessibility", ", ".join(sorted(values)))
    return accessibility()
