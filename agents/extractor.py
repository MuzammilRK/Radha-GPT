"""Extractor agent: text, documents, PDFs and images into structured data."""

from __future__ import annotations

from typing import Any

from agents.base import AgentContext
from app.extraction import extract_all
from app.extraction import find_dates
from schemas.models import RunState, Task


def run(task: Task, state: RunState, ctx: AgentContext) -> dict[str, Any]:
    extracted = extract_all(ctx.run_id, state.goal)
    files = ctx.tool("file_reader", "read")
    notes: list[str] = []
    if not files["text"]:
        notes.append("no readable file text; extracting from the goal only")
    if any(item["kind"] == "image" for item in _inputs(ctx.run_id)):
        vision = ctx.tool("vision", "describe")
        if not vision.get("ok"):
            notes.append("image text unavailable without a vision model")

    values = extracted.as_dict()
    dates = sorted(
        set(extracted.value("all_dates") or [])
        | set(extracted.value("dates") or [])
        | find_dates(files["text"] or "")
    )
    values["dates"] = dates
    return {
        "summary": extracted.summary,
        "fields": values,
        "uncertain": [field.name for field in extracted.uncertain_fields()],
        "unclear": extracted.unclear,
        "files": files["filenames"],
        "notes": notes,
    }


def _inputs(run_id: str) -> list[dict]:
    from app import repo

    return repo.list_inputs(run_id)
