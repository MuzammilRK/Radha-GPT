"""Document agent: summarize files and pull out fields with citations."""

from __future__ import annotations

import re
from typing import Any

from agents.base import AgentContext
from schemas.models import RunState, Task


def _sentences(text: str, limit: int = 4) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n{2,}", text)
    clean = [" ".join(part.split()) for part in parts if len(part.strip()) > 30]
    return clean[:limit]


def run(task: Task, state: RunState, ctx: AgentContext) -> dict[str, Any]:
    files = ctx.tool("file_reader", "read")
    source = files["text"] or state.extracted.summary or state.goal
    key_points = _sentences(source)
    citations = key_points[:2] or [" ".join(source.split())[:200]]

    if not files["text"]:
        notes = ["No uploaded file text; summarized the goal and extracted hints instead."]
    else:
        notes = []

    fields = state.extracted.as_dict()
    dates = state.extracted.value("all_dates") or state.extracted.value("dates") or files["dates"]

    summary = " ".join(key_points) if key_points else source[:400]
    if ctx.spec.capabilities and task.capability == "document.summarize":
        summary = summary or "The document could not be summarized."

    return {
        "summary": summary,
        "key_points": key_points,
        "fields": fields,
        "dates": sorted(dates or []),
        "citations": citations,
        "source_characters": len(source),
        "notes": notes,
    }
