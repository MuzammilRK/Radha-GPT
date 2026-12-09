"""Approved preferences (F19).

Preferences are only ever *suggested* automatically. Nothing is saved as a
preference until the user approves it.
"""

from __future__ import annotations

from app import audit, repo
from schemas.models import RunState


def suggest_from_run(run_id: str, state: RunState) -> list[int]:
    created: list[int] = []
    tone = state.extracted.value("tone")
    if tone in {"formal", "friendly"}:
        before = {p.id for p in repo.list_preferences()}
        pref_id = repo.add_preference("tone", tone, f"You asked for a {tone} tone in this run.")
        if pref_id not in before:
            created.append(pref_id)
            audit.log("preference.suggested", f"tone={tone}", run_id=run_id)

    fmt = state.extracted.value("format")
    if fmt in {"checklist", "table", "text"}:
        before = {p.id for p in repo.list_preferences()}
        pref_id = repo.add_preference("format", fmt, f"You asked for a {fmt} result in this run.")
        if pref_id not in before:
            created.append(pref_id)
            audit.log("preference.suggested", f"format={fmt}", run_id=run_id)
    return created


def approved() -> dict[str, str]:
    return repo.approved_preferences()
