"""Obsidian integration tests: real markdown files, front matter and links."""

from __future__ import annotations

from pathlib import Path

import pytest

from app import repo, vault


@pytest.fixture()
def vault_path(db, tmp_path, monkeypatch):
    target = tmp_path / "vault"
    monkeypatch.setenv("RADHA_OBSIDIAN_VAULT", str(target))
    return target


def test_sync_writes_agents_index_and_frontmatter(vault_path):
    result = vault.sync_all(runs=0)
    assert result["agents"] == len(repo.list_agents())
    assert result["index"] == "RADHA GPT/Index.md"

    index = vault_path / "RADHA GPT" / "Index.md"
    agent_note = vault_path / "RADHA GPT" / "Agents" / "writer.md"
    assert index.exists() and agent_note.exists()

    text = agent_note.read_text(encoding="utf-8")
    assert text.startswith("---")
    assert "type: agent" in text
    assert "capabilities: [text.write]" in text
    assert "[[Index]]" in text
    assert "**enabled**" in text


def test_sync_is_idempotent_and_records_notes(vault_path):
    first = vault.sync_all(runs=0)
    second = vault.sync_all(runs=0)
    assert first["notes"] == second["notes"]
    files = list((vault_path / "RADHA GPT" / "Agents").glob("*.md"))
    assert len(files) == len(repo.list_agents())


def test_run_note_links_agents_and_lists_evidence(vault_path):
    run_id = repo.create_run("schedule the joining formalities and email the checklist")
    from schemas.models import Task, TaskGraph

    repo.save_graph(
        run_id,
        TaskGraph(
            goal="email the checklist",
            tasks=[
                Task(id="t01", description="Read the offer", capability="document.read"),
                Task(id="t02", description="Draft the email", capability="text.write",
                     depends_on=["t01"]),
            ],
        ),
    )
    path = vault.write_run(run_id)
    text = (vault_path / path).read_text(encoding="utf-8")
    assert f"run_id: {run_id}" in text
    assert "[[Index]]" in text
    assert "Draft the email" in text


def test_read_note_refuses_to_escape_the_vault(vault_path):
    vault.sync_all(runs=0)
    with pytest.raises(vault.VaultError):
        vault.read_note("../../outside.md")


def test_import_reads_agent_edits_back(vault_path):
    vault.sync_all(runs=0)
    note = vault_path / "RADHA GPT" / "Agents" / "writer.md"
    text = note.read_text(encoding="utf-8").replace("status: enabled", "status: testing")
    note.write_text(text, encoding="utf-8")

    result = vault.import_from_vault()
    assert "writer" in result["updated"]
    assert repo.get_agent("writer").status == "testing"


def test_status_counts_kinds(vault_path):
    vault.sync_all(runs=0)
    status = vault.status()
    assert status["agents"] == len(repo.list_agents())
    assert status["notes"] >= status["agents"]
    assert status["last_sync"]
