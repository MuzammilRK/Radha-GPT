"""System agent: inspect this computer, or open something for the user.

Reads are always allowed inside device mode ``read``. Anything that changes the
machine (opening an app, running a command) is a sensitive action, so the
coordinator pauses for approval before this code is ever reached.
"""

from __future__ import annotations

import re
from typing import Any

from agents.base import AgentContext
from app import privileges
from schemas.models import RunState, Task


def _gigabytes(value: Any) -> str:
    try:
        return f"{float(value) / 1024 ** 3:.1f} GB"
    except (TypeError, ValueError):
        return "unknown"


def _infer_action(text: str) -> tuple[str, dict[str, Any]]:
    lowered = text.lower()
    if re.search(r"\bopen\b", lowered):
        match = re.search(r"open\s+(?:the\s+)?([a-z0-9 .+-]+?)(?:\s+app)?$", lowered.strip())
        name = (match.group(1).strip() if match else "").replace(" app", "")
        if name in privileges.APPS:
            return "open_app", {"name": name}
    if re.search(r"process|cpu usage|what.?s running|task", lowered):
        return "processes", {"limit": 15}
    if re.search(r"battery|power", lowered):
        return "info", {}
    return "info", {}


def run(task: Task, state: RunState, ctx: AgentContext) -> dict[str, Any]:
    action = str(task.input.get("action") or "").strip()
    args: dict[str, Any] = dict(task.input.get("args") or {})
    if not action:
        action, inferred = _infer_action(f"{task.description} {state.goal}")
        args = {**inferred, **args}

    if action == "open_app":
        result = ctx.tool("device", "open_app", name=args.get("name", ""))
        return {
            "action": "open_app",
            "ok": result.get("ok", False),
            "app": result.get("app"),
            "summary": (
                f"Opened {result.get('app')}." if result.get("ok") else result.get("error", "Could not open it.")
            ),
        }

    if action == "processes":
        result = ctx.tool("device", "processes", limit=int(args.get("limit", 15)))
        rows = result.get("processes", [])
        return {
            "action": "processes",
            "processes": rows,
            "summary": f"{len(rows)} processes sampled; the busiest are listed.",
        }

    info = ctx.tool("device", "info")
    memory = info.get("memory") or {}
    disk = info.get("disk") or {}
    battery = info.get("battery") or {}
    summary_bits = [
        f"{info.get('hostname', 'this machine')} on {info.get('platform', '')}.",
        f"CPU cores: {info.get('cpu_count')}.",
    ]
    if memory:
        summary_bits.append(f"Memory {memory.get('percent', 0)}% used.")
    if disk:
        summary_bits.append(f"Disk {_gigabytes(disk.get('free'))} free.")
    if battery.get("percent") is not None:
        summary_bits.append(f"Battery {battery['percent']}%.")
    return {
        "action": "info",
        "info": info,
        "summary": " ".join(summary_bits),
        "elevated": privileges.is_elevated(),
        "mode": privileges.mode(),
    }
