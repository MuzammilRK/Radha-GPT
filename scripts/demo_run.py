"""End-to-end demo without the web interface.

Creates a run from the internship scenario, attaches a sample offer letter,
approves the plan, handles the email approval and prints the result.

    python scripts/demo_run.py
    python scripts/demo_run.py --inject capability:text.write
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import audit, coordinator, repo  # noqa: E402
from app.db import init_db  # noqa: E402

GOAL = "schedule the joining formalities and email the student the checklist"
OFFER = """INTERNSHIP OFFER LETTER
Candidate: Ananya Sharma
Email: ananya.sharma@example.edu
Company: Sunrise Technologies
Joining date: 2026-12-10
Report to the HR desk at 09:30.
Requirements:
- Submit a signed copy of this offer letter
- Bring a government photo ID
- Complete the onboarding form before 2026-12-08
- Provide bank account details for stipend payment
Stipend: Rs 25,000 per month
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inject", default="", help="failure injection marker, e.g. capability:text.write")
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args()

    init_db()
    run_id = repo.create_run(GOAL, inject_failure=args.inject or None)
    audit.log("run.created", GOAL, run_id, actor="user")
    repo.save_input(run_id, "internship_offer.pdf", "pdf", OFFER)
    audit.log("input.file", "internship_offer.pdf", run_id, actor="user")

    phase = coordinator.prepare(run_id)
    print(f"run {run_id}: {phase}")
    for task in repo.list_tasks(run_id):
        print(f"  {task.id:<18} {task.capability:<18} depends on {task.depends_on}")

    coordinator.approve_plan(run_id)

    deadline = time.time() + args.timeout
    handled: set[int] = set()
    while time.time() < deadline:
        run = repo.get_run(run_id)
        for approval in repo.list_approvals(run_id):
            if approval["decision"] == "pending" and approval["id"] not in handled:
                handled.add(approval["id"])
                print(f"approval {approval['id']}: {approval['action']} -> approving")
                coordinator.decide_approval(approval["id"], "approved")
        if run["status"] in ("completed", "blocked", "failed", "cancelled"):
            break
        time.sleep(0.4)

    run = repo.get_run(run_id)
    print(f"\nstatus: {run['status']}")
    for task in repo.list_tasks(run_id):
        print(f"  {task.id:<18} {task.status:<14} agent={task.agent} attempts={task.attempts}")
    for evidence in repo.list_evidence(run_id):
        print(f"  evidence {evidence['task_id']}: {evidence['verdict']} - {evidence['reason'][:90]}")
    for message in repo.list_outbox(run_id):
        print(f"  email to {message['to_addr']}: {message['subject']} [{message['status']}]")
    if run["clarification"]:
        print(f"\nquestion: {run['clarification']}")
    return 0 if run["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
