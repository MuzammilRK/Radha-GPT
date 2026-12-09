"""One audit function every module calls.

Build step 4: the audit log exists before any feature that needs it, so every
plan, action, verdict, retry and approval is recorded from the start.
"""

from __future__ import annotations

from app import repo
from schemas.models import AuditEntry, utcnow


def log(event: str, detail: str = "", run_id: str | None = None, actor: str = "system") -> int:
    entry = AuditEntry(
        run_id=run_id, event=event, detail=detail, actor=actor, created_at=utcnow()
    )
    return repo.add_audit(entry)
