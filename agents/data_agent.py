"""Data agent: tables, calculations and record updates (with approval)."""

from __future__ import annotations

from typing import Any

from agents.base import AgentContext
from schemas.models import RunState, Task


def run(task: Task, state: RunState, ctx: AgentContext) -> dict[str, Any]:
    values = state.extracted.as_dict()
    dates = sorted(set(state.extracted.value("all_dates") or []) | set(state.extracted.value("dates") or []))

    table: list[dict[str, Any]] = []
    for name, value in values.items():
        if name in {"format", "tone"}:
            continue
        if isinstance(value, list):
            value = ", ".join(str(item) for item in value)
        table.append({"field": name, "value": value})

    kinds = sorted({
        field.name.split(":", 1)[0]
        for field in state.extracted.fields
        if ":" in field.name
    })
    kind = kinds[0] if kinds else "student"
    existing = ctx.tool("records", "query", kind=kind)
    total_numeric = 0.0
    for row in table:
        text = str(row["value"])
        if text.replace(".", "", 1).isdigit():
            total_numeric += float(text)

    result: dict[str, Any] = {
        "table": table,
        "rows": len(table),
        "totals": {"rows": len(table), "numeric_sum": round(total_numeric, 2)},
        "records_found": existing.get("count", 0),
        "dates": dates,
        "kind": kind,
    }

    if task.capability == "data.update":
        key = str(state.extracted.value("people") or state.extracted.value("emails") or "run")
        if isinstance(key, list):
            key = key[0] if key else "run"
        updated = ctx.tool(
            "records",
            "update",
            kind=kind,
            key=str(key),
            value={"goal": state.goal, "dates": dates, "rows": len(table)},
        )
        result["update"] = updated

    return result
