"""Writer agent: drafts emails, notices, reports and marketing copy."""

from __future__ import annotations

import re
from typing import Any

from agents.base import AgentContext
from schemas.models import RunState, Task


def _requirements(state: RunState) -> list[str]:
    items = [
        field.value
        for field in state.extracted.fields
        if field.name.startswith("requirement:") and isinstance(field.value, str)
    ]
    if not items:
        items = state.extracted.value("requirements") or []
    return [str(item) for item in items][:12]


def _dates(state: RunState) -> list[str]:
    return sorted(set(state.extracted.value("all_dates") or []) | set(state.extracted.value("dates") or []))


def _greeting(tone: str) -> str:
    return {"friendly": "Hi there,", "formal": "Dear Student,", "neutral": "Hello,"}.get(
        tone, "Hello,"
    )


def _signoff(tone: str) -> str:
    return {"friendly": "Best,\nRADHA GPT", "formal": "Sincerely,\nRADHA GPT", "neutral": "Regards,\nRADHA GPT"}.get(
        tone, "Regards,\nRADHA GPT"
    )


def run(task: Task, state: RunState, ctx: AgentContext) -> dict[str, Any]:
    goal = state.goal.strip()
    lower = goal.lower()
    tone = str(task.input.get("tone") or "neutral")
    dates = _dates(state)
    requirements = _requirements(state)
    upstream = task.input.get("upstream", {})
    schedule_steps: list[str] = []
    for output in upstream.values():
        if isinstance(output, dict):
            for step in output.get("schedule", []) or []:
                if isinstance(step, dict):
                    schedule_steps.append(
                        f"{step.get('date', 'TBD')} — {step.get('step', 'task')}"
                    )

    is_email = any(word in lower for word in ("email", "e-mail", "mail", "notify"))
    is_marketing = any(word in lower for word in ("marketing", "campaign", "promotion", "post"))
    is_checklist = "checklist" in lower or bool(schedule_steps)

    if is_email:
        title = "Message to the student" if "student" in lower else "Message"
    elif is_marketing:
        title = "Campaign copy"
    elif is_checklist:
        title = "Joining formalities checklist" if "join" in lower else "Checklist"
    else:
        title = "Draft result"

    lines: list[str] = []
    if is_email:
        lines.append(_greeting(tone))
        lines.append("")
        lines.append("Here is the checklist for your joining formalities.")
    else:
        lines.append(f"{title}: {goal}")

    if schedule_steps:
        lines.append("")
        lines.append("Schedule")
        for step in schedule_steps:
            lines.append(f"- {step}")
    elif dates:
        lines.append("")
        lines.append("Dates to remember")
        for date in dates:
            lines.append(f"- {date}")

    if requirements:
        lines.append("")
        lines.append("What you need to do")
        for requirement in requirements:
            lines.append(f"- {requirement}")
    elif is_checklist:
        lines.append("")
        lines.append("What you need to do")
        lines.append("- Confirm the dates with the office")
        lines.append("- Submit the required documents")
        lines.append("- Reply once each step is complete")

    if not requirements and not dates and not schedule_steps:
        lines.append("")
        lines.append(
            "No dated commitments were found in the source, so confirm the details "
            "before acting on this draft."
        )

    if is_email:
        lines.append("")
        lines.append(_signoff(tone))

    body = "\n".join(lines).strip()
    if len(body) < 40:
        body = (body + "\n\n" + goal).strip()

    dates_in_body = sorted(set(re.findall(r"\d{4}-\d{2}-\d{2}", body)))
    return {
        "title": title,
        "body": body,
        "tone": tone,
        "format": task.input.get("format", "text"),
        "dates": dates_in_body,
        "requires_approval": is_email,
    }
