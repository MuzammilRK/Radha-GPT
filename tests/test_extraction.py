from __future__ import annotations

from app import repo
from app.extraction import extract_all, extract_goal, find_dates, read_upload
from tests.helpers import OFFER_TEXT, make_pdf


def test_reads_text_file_and_finds_dates():
    kind, text = read_upload("offer.txt", OFFER_TEXT.encode())
    assert kind == "text"
    assert "Ananya" in text
    assert find_dates(text) == {"2026-12-10", "2026-12-08"}


def test_reads_pdf_text():
    kind, text = read_upload("offer.pdf", make_pdf("Joining date 2026-12-10 Email ananya@example.edu"))
    assert kind == "pdf"
    assert "2026-12-10" in text
    assert "ananya@example.edu" in text


def test_goal_extraction_flags_tone_format_and_vague_goal():
    extracted = extract_goal("write a formal checklist for the joining formalities")
    assert extracted.value("tone") == "formal"
    assert extracted.value("format") == "checklist"

    vague = extract_goal("help me")
    assert vague.unclear, "a vague goal should trigger a clarifying question"


def test_combines_goal_and_files_and_flags_unreadable_image(db):
    run_id = repo.create_run("schedule the joining formalities")
    repo.save_input(run_id, "offer.txt", "text", OFFER_TEXT)
    repo.save_input(run_id, "scan.png", "image", "")

    extracted = extract_all(run_id, "schedule the joining formalities")
    dates = extracted.value("all_dates") or []
    assert "2026-12-10" in dates
    assert any("scan.png" in reason for reason in extracted.unclear)
    assert extracted.passages
