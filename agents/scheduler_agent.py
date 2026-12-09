"""Scheduler agent: builds schedules and creates calendar entries (with approval)."""

from __future__ import annotations

from typing import Any

from agents.base import AgentContext
from schemas.models import RunState, Task


def run(task: Task, state: RunState, ctx: AgentContext) -> dict[str, Any]:
    dates = sorted(set(state.extracted.value("all_dates") or []) | set(state.extracted.value("dates") or []))
    requirements = [
        field.value
        for field in state.extracted.fields
        if field.name.startswith("requirement:")
    ][:6]

    schedule: list[dict[str, str]] = []
    for index, date in enumerate(dates):
        step = requirements[index] if index < len(requirements) else f"Joining step {index + 1}"
        schedule.append({"step": str(step), "date": date, "owner": "student"})
    if not dates:
        schedule.append(
            {
                "step": "Confirm the joining date with the office",
                "date": "TBD",
                "owner": "student",
            }
        )

    slots = ctx.tool("calendar", "find_slots", dates=dates)
    result: dict[str, Any] = {
        "schedule": schedule,
        "dates": dates,
        "slots": slots.get("slots", []),
        "note": "" if dates else "No dates were found in the source.",
    }

    if task.capability == "schedule.create" and dates:
        created = ctx.tool(
            "calendar",
            "create_event",
            title="Joining formalities",
            dates=dates,
        )
        result["calendar_entries"] = created.get("created", [])

    return result
