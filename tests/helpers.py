"""Sample data and helpers shared by the tests."""

from __future__ import annotations

import time

from app import repo

OFFER_TEXT = """INTERNSHIP OFFER LETTER
Candidate: Ananya Sharma
Email: ananya.sharma@example.edu
Joining date: 2026-12-10
Report to the HR desk at 09:30.
Requirements:
- Submit a signed copy of this offer letter
- Bring a government photo ID
- Complete the onboarding form before 2026-12-08
"""

GOAL = "schedule the joining formalities and email the student the checklist"


def wait_for_status(run_id: str, statuses: set[str], timeout: float = 30.0) -> dict:
    deadline = time.time() + timeout
    run = repo.get_run(run_id) or {}
    while time.time() < deadline:
        run = repo.get_run(run_id) or {}
        if run.get("status") in statuses:
            return run
        time.sleep(0.1)
    return run


def make_pdf(text: str) -> bytes:
    """A minimal single-page PDF with one line of Helvetica text."""
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        "/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for index, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{index} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return out
