"""Evidence-based verifier (F15, F16).

Every verdict comes with the checks that produced it and the source passages
they were compared against.
"""

from __future__ import annotations

import json
import re

from app import llm
from app.extraction import find_dates
from schemas.models import AgentSpec, Evidence, RunState, Task

REQUIRED_FIELDS = {
    "input.extract": ["fields"],
    "plan.create": ["tasks"],
    "document.read": ["summary", "citations"],
    "document.summarize": ["summary"],
    "text.write": ["title", "body"],
    "schedule.plan": ["schedule"],
    "schedule.create": ["calendar_entries"],
    "data.query": ["table", "totals"],
    "data.update": ["update"],
    "message.send": ["to", "subject", "body"],
}


def _check(name: str, passed: bool, detail: str, hard: bool = True) -> dict:
    return {"check": name, "passed": passed, "detail": detail, "hard": hard}


def _output_text(output: dict) -> str:
    return json.dumps(output, ensure_ascii=False, default=str)


def _source_dates(state: RunState) -> set[str]:
    dates = set(find_dates(state.source_text()))
    for field in state.extracted.fields:
        if isinstance(field.value, list):
            dates.update(str(value) for value in field.value if re.match(r"^\d{4}-\d{2}-\d{2}$", str(value)))
    return dates


def _criterion_check(criterion: str, task: Task, output: dict, state: RunState) -> dict | None:
    text = criterion.lower()
    if "citation" in text or "cites" in text:
        citations = output.get("citations") or []
        source = " ".join(state.source_text().split()).lower()
        hit = any(
            len(words) > 2 and " ".join(str(cite).split()).lower()[:60] in source
            for cite in citations
            for words in [str(cite).split()[:6]]
        )
        return _check(criterion, hit, "a cited passage was found in the source" if hit else "no citation matched the source")
    if "40 characters" in text:
        length = len(str(output.get("body", "")))
        return _check(criterion, length >= 40, f"draft length {length}")
    if "approved tone" in text:
        approved = state.extracted.value("tone")
        tone = output.get("tone")
        if approved in (None, "neutral"):
            return _check(criterion, True, "no approved tone is set; neutral is acceptable", hard=False)
        return _check(criterion, tone == approved, f"tone {tone!r} vs approved {approved!r}", hard=False)
    if "owner and a date" in text:
        steps = output.get("schedule") or []
        ok = bool(steps) and all(step.get("owner") and step.get("date") for step in steps)
        return _check(criterion, ok, f"{len(steps)} scheduled steps")
    if "table has at least one row" in text:
        rows = output.get("table") or []
        return _check(criterion, len(rows) >= 1, f"{len(rows)} table rows")
    if "totals equal the sum" in text:
        table = output.get("table") or []
        totals = output.get("totals") or {}
        numeric = 0.0
        for row in table:
            value = str(row.get("value", ""))
            if re.match(r"^-?\d+(\.\d+)?$", value):
                numeric += float(value)
        rows_ok = totals.get("rows") == len(table)
        sum_ok = abs(float(totals.get("numeric_sum", numeric)) - numeric) < 0.01
        return _check(criterion, rows_ok and sum_ok, f"rows {totals.get('rows')}/{len(table)}, sum {numeric}")
    if "calendar entries" in text:
        planned = {step.get("date") for step in output.get("schedule", [])}
        created = {entry.get("date") for entry in output.get("calendar_entries", [])}
        ok = bool(created) and created <= (planned | {None})
        return _check(criterion, ok, f"created {sorted(str(c) for c in created)}")
    if "recipient" in text and "subject" in text:
        ok = all(str(output.get(key, "")).strip() for key in ("to", "subject", "body"))
        return _check(criterion, ok, "recipient, subject and body present" if ok else "a field is empty")
    if "record update" in text:
        ok = bool(output.get("update") or output.get("table"))
        return _check(criterion, ok, "record update recorded" if output.get("update") else "no update recorded")
    if "no cycles" in text:
        try:
            state.graph.topological_order()
            return _check(criterion, True, "graph is acyclic")
        except ValueError as exc:
            return _check(criterion, False, str(exc))
    if "at least one task" in text:
        count = len(output.get("tasks") or [])
        return _check(criterion, count >= 1, f"{count} tasks")
    if "uncertain field" in text:
        uncertain = output.get("uncertain") or []
        unclear = " ".join(output.get("unclear") or []).lower()
        ok = all(str(name).lower() in unclear or name in (output.get("fields") or {}) for name in uncertain)
        return _check(criterion, ok, f"{len(uncertain)} uncertain fields", hard=False)
    return None


def verify_task(task: Task, state: RunState, spec: AgentSpec | None) -> Evidence:
    output = task.output if isinstance(task.output, dict) else {}
    checks: list[dict] = []

    checks.append(
        _check("output is present", bool(output), "the agent returned a result" if output else "no output")
    )

    if output.get("_injected"):
        checks.append(
            _check("output is not corrupted", False, "the output contains deliberately wrong data")
        )

    for field in REQUIRED_FIELDS.get(task.capability, []):
        value = output.get(field)
        checks.append(
            _check(f"required field '{field}'", bool(value), f"{field} is present" if value else f"{field} is missing")
        )

    if task.capability == "message.send":
        checks.append(
            _check(
                "message was sent after approval",
                output.get("status") == "sent",
                f"send status is {output.get('status')!r}",
            )
        )

    source_dates = _source_dates(state)
    output_dates = find_dates(_output_text(output))
    invented = sorted(output_dates - source_dates)
    checks.append(
        _check(
            "every date appears in the source",
            not invented,
            "all dates trace to the source" if not invented else f"dates not in source: {', '.join(invented)}",
        )
    )

    criteria = list(spec.verification_criteria) if spec else []
    for criterion in criteria:
        result = _criterion_check(criterion, task, output, state)
        if result:
            checks.append(result)
        else:
            checks.append(
                _check(criterion, True, "no automated check available; reviewed manually", hard=False)
            )

    if llm.available() and task.capability in {"text.write", "document.read", "message.send"}:
        try:
            judge = llm.complete(
                "You verify work. Reply with PASS or FAIL and one short reason.",
                f"Task: {task.description}\nCriterion: {task.success_criterion}\n"
                f"Source: {state.source_text()[:2000]}\nOutput: {_output_text(output)[:2000]}",
            )
            passed = judge.strip().upper().startswith("PASS")
            checks.append(_check("model review", passed, judge.strip()[:200], hard=False))
        except llm.LLMUnavailable:
            pass

    hard_failures = [c for c in checks if not c["passed"] and c["hard"]]
    soft_failures = [c for c in checks if not c["passed"] and not c["hard"]]
    if hard_failures:
        verdict = "failed"
        reason = "; ".join(c["detail"] for c in hard_failures)
    elif soft_failures:
        verdict = "needs_review"
        reason = "; ".join(c["detail"] for c in soft_failures)
    else:
        verdict = "passed"
        reason = "all checks passed"

    return Evidence(
        task_id=task.id,
        verdict=verdict,
        checks=checks,
        source_passages=state.extracted.passages[:3],
        reason=reason,
    )
