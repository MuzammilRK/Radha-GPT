from __future__ import annotations

from app import repo, verifier
from schemas.models import ExtractedData, RunState, Task

SOURCE = (
    "Joining date 2026-12-10. Email ananya@example.edu. "
    "Bring a photo ID and submit the signed offer letter."
)


def _state() -> RunState:
    return RunState(
        run_id="v",
        goal="summarize the offer",
        extracted=ExtractedData(summary=SOURCE, passages=[SOURCE]),
    )


def _task(output: dict) -> Task:
    return Task(
        id="t1",
        description="Summarize the offer",
        capability="document.read",
        success_criterion="the summary cites a passage",
        agent="document",
        output=output,
    )


def test_correct_result_passes_with_evidence(db):
    spec = repo.get_agent("document")
    task = _task(
        {
            "summary": "The joining date is 2026-12-10.",
            "citations": [SOURCE],
            "dates": ["2026-12-10"],
        }
    )
    evidence = verifier.verify_task(task, _state(), spec)
    assert evidence.verdict == "passed"
    assert evidence.checks
    assert evidence.source_passages


def test_invented_date_fails_with_reason(db):
    spec = repo.get_agent("document")
    task = _task(
        {
            "summary": "The joining date is 1999-01-01.",
            "citations": [SOURCE],
            "dates": ["1999-01-01"],
        }
    )
    evidence = verifier.verify_task(task, _state(), spec)
    assert evidence.verdict == "failed"
    assert "1999-01-01" in evidence.reason


def test_draft_that_was_never_sent_fails(db):
    spec = repo.get_agent("communication")
    task = Task(
        id="t2",
        description="Send the message",
        capability="message.send",
        agent="communication",
        output={
            "to": "ananya@example.edu",
            "subject": "Hello",
            "body": "Joining date 2026-12-10",
            "status": "draft",
        },
    )
    evidence = verifier.verify_task(task, _state(), spec)
    assert evidence.verdict == "failed"
    assert "send status" in evidence.reason


def test_injected_corruption_is_caught(db):
    spec = repo.get_agent("document")
    task = _task({"summary": "ok", "citations": [SOURCE], "_injected": "wrong_output"})
    evidence = verifier.verify_task(task, _state(), spec)
    assert evidence.verdict == "failed"
