"""Task planner (F5): turn a goal into a task graph over registry capabilities.

The planner never names an agent. It names a capability and the router picks
who runs it. A deterministic plan is always available; when an LLM key is set
the model is asked first and its answer is validated against the registry.
"""

from __future__ import annotations

import json
import re

from app import llm
from schemas.models import ExtractedData, Task, TaskGraph

CRITERIA = {
    "document.read": "The summary cites at least one passage from the source; every date in the output appears in the source.",
    "document.summarize": "The summary cites at least one passage from the source; every date in the output appears in the source.",
    "schedule.plan": "Each step has an owner and a date; every date in the schedule appears in the source.",
    "schedule.create": "The calendar entries match the planned dates.",
    "text.write": "The draft is at least 40 characters and covers every requirement found in the source.",
    "message.send": "The message has a recipient, a subject and a body; no date appears in it that is missing from the source.",
    "data.query": "The table has at least one row and the totals equal the sum of the rows.",
    "data.update": "The record update names the record and the changed fields.",
}

KEYWORDS = {
    "document": (
        "document", "pdf", "offer letter", "contract", "attachment", "file",
        "summar", "extract", "read the", "letter",
    ),
    "schedule": (
        "schedule", "calendar", "deadline", "join", "joining", "appointment",
        "slot", "onboarding", "timetable", "session", "interview", "date",
    ),
    "email": ("email", "e-mail", "mail", "send", "notify", "message"),
    "write": (
        "write", "draft", "checklist", "report", "notice", "marketing",
        "campaign", "post", "letter", "prepare", "list", "summary",
    ),
    "data": (
        "data", "table", "record", "database", "calculate", "count", "budget",
        "ticket", "student list", "update status", "update the",
    ),
    "calendar_create": ("create calendar", "add to calendar", "book", "calendar entry", "calendar entries", "invite"),
    "data_update": ("update the record", "update record", "change the record", "update status", "mark"),
}


def detect_intents(text: str) -> set[str]:
    lower = text.lower()
    intents = {
        intent
        for intent, words in KEYWORDS.items()
        if any(re.search(rf"\b{re.escape(word)}", lower) for word in words)
    }
    return intents


def _has_files(extracted: ExtractedData) -> bool:
    return bool(extracted.passages) or any(
        field.name.startswith("file_") or ":" in field.name
        for field in extracted.fields
    )


def build_plan(
    goal: str,
    extracted: ExtractedData,
    available: set[str],
    preferences: dict[str, str] | None = None,
) -> TaskGraph:
    """Deterministic plan builder used directly and as the LLM fallback."""
    prefs = preferences or {}
    text = f"{goal}\n{extracted.summary}"
    intents = detect_intents(text)
    has_files = _has_files(extracted)
    tone = prefs.get("tone") or extracted.value("tone") or "neutral"
    fmt = prefs.get("format") or extracted.value("format") or "text"

    tasks: list[Task] = []

    def add(
        capability: str,
        description: str,
        depends: list[str] | None = None,
        intent: str = "",
    ) -> str | None:
        if capability not in available:
            return None
        depends = [dep for dep in (depends or []) if dep]
        task_id = f"t{len(tasks) + 1:02d}-{capability.split('.')[-1]}"
        tasks.append(
            Task(
                id=task_id,
                description=description,
                capability=capability,
                depends_on=depends,
                success_criterion=CRITERIA.get(capability, "The output is non-empty."),
                input={"tone": tone, "format": fmt, "intent": intent},
            )
        )
        return task_id

    read_id = None
    if has_files or "document" in intents:
        read_id = add(
            "document.read",
            "Read the source documents and pull out the dates, contacts and requirements.",
            intent="document",
        )

    schedule_id = None
    if "schedule" in intents:
        schedule_id = add(
            "schedule.plan",
            "Build a dated plan for the joining formalities from the extracted dates.",
            [read_id] if read_id else [],
            intent="schedule",
        )

    data_id = None
    if "data" in intents:
        # The data agent works from the extracted fields, not from the document
        # agent's output, so it can run side by side with the document read.
        data_id = add(
            "data.query",
            "Build a table of the extracted data and check its totals.",
            [],
            intent="data",
        )

    content_deps = [dep for dep in (schedule_id, data_id, read_id) if dep]
    write_id = None
    if intents & {"write", "email"} or content_deps:
        write_id = add(
            "text.write",
            "Draft the checklist or message in the user's preferred tone.",
            content_deps,
            intent="write",
        )

    if "email" in intents:
        add(
            "message.send",
            "Send the drafted message to the recipient found in the source.",
            [write_id] if write_id else content_deps,
            intent="email",
        )

    if "calendar_create" in intents:
        add(
            "schedule.create",
            "Create calendar entries for the planned dates.",
            [schedule_id] if schedule_id else content_deps,
            intent="calendar",
        )

    if "data_update" in intents:
        add(
            "data.update",
            "Update the record with the outcome of this run.",
            [data_id] if data_id else content_deps,
            intent="data_update",
        )

    if not tasks:
        add(
            "text.write",
            f"Produce the result the user asked for: {goal.strip()}",
            intent="write",
        )

    return TaskGraph(goal=goal, tasks=tasks, notes="Deterministic plan.")


def _llm_plan(
    goal: str,
    extracted: ExtractedData,
    available: set[str],
    preferences: dict[str, str],
) -> TaskGraph | None:
    if not llm.available():
        return None
    prompt = (
        "Plan the work as dependent tasks. Reply with JSON only:\n"
        '{"tasks":[{"id":"t1","description":"...","capability":"...",'
        '"depends_on":[], "success_criterion":"..."}]}\n'
        f"Available capabilities: {sorted(available)}\n"
        f"Preferences: {preferences}\n"
        f"Goal: {goal}\n"
        f"Extracted data: {json.dumps(extracted.as_dict(), default=str)[:1500]}\n"
        "Use only the listed capabilities. Keep four tasks or fewer."
    )
    try:
        raw = llm.complete("You are a careful task planner.", prompt, json_mode=True)
        data = json.loads(raw)
        tasks = [
            Task(
                id=str(item["id"]),
                description=str(item["description"]),
                capability=str(item["capability"]),
                depends_on=[str(dep) for dep in item.get("depends_on", [])],
                success_criterion=str(
                    item.get("success_criterion")
                    or CRITERIA.get(str(item["capability"]), "The output is non-empty.")
                ),
                input={"tone": preferences.get("tone", "neutral"),
                       "format": preferences.get("format", "text")},
            )
            for item in data["tasks"]
        ]
        if not tasks or any(task.capability not in available for task in tasks):
            return None
        return TaskGraph(goal=goal, tasks=tasks, notes="LLM plan.")
    except Exception:  # noqa: BLE001 - any bad plan falls back to deterministic
        return None


def plan(
    goal: str,
    extracted: ExtractedData,
    available: set[str],
    preferences: dict[str, str] | None = None,
) -> TaskGraph:
    prefs = preferences or {}
    graph = _llm_plan(goal, extracted, available, prefs)
    if graph and graph.tasks:
        return graph
    return build_plan(goal, extracted, available, prefs)
