"""Communication agent: sends the drafted message (with approval)."""

from __future__ import annotations

import re
from typing import Any

from agents.base import AgentContext
from schemas.models import RunState, Task


def run(task: Task, state: RunState, ctx: AgentContext) -> dict[str, Any]:
    upstream = task.input.get("upstream", {})
    drafts = [
        str(output["body"])
        for output in upstream.values()
        if isinstance(output, dict) and output.get("body")
    ]
    if not drafts:
        drafts = [
            str(output["summary"])
            for output in upstream.values()
            if isinstance(output, dict) and output.get("summary")
        ]
    draft = max(drafts, key=len) if drafts else state.goal

    emails = [e for field in state.extracted.fields if "email" in field.name
              for e in (field.value if isinstance(field.value, list) else [field.value])]
    emails = [str(e) for e in emails if isinstance(e, str) and re.match(r"^[^@\s]+@[^@\s]+$", str(e))]
    to_addr = emails[0] if emails else "student@example.edu"

    subject = "Joining formalities" if "join" in state.goal.lower() else "Update from RADHA GPT"
    result: dict[str, Any] = {
        "to": to_addr,
        "subject": subject,
        "body": draft,
        "recipient_source": "document" if emails else "default",
        "dates": sorted(set(re.findall(r"\d{4}-\d{2}-\d{2}", draft))),
    }
    if task.capability == "message.send":
        sent = ctx.tool("email", "send", to=to_addr, subject=subject, body=draft)
        result["status"] = sent.get("status", "sent")
        result["outbox_id"] = sent.get("outbox_id")
    return result
