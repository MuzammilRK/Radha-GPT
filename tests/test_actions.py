"""Command layer tests: what is a command, what is a search, what runs."""

from __future__ import annotations

import pytest

from app import actions, persona, privileges
from tools import system as web_tools


@pytest.fixture()
def control(monkeypatch):
    monkeypatch.setenv("RADHA_DEVICE_MODE", "control")
    monkeypatch.setenv("RADHA_AUTONOMY", "on")


def test_only_explicit_questions_search():
    assert actions.search_query("search for python tutorials") == "python tutorials"
    assert actions.search_query("What is a black hole?") == "a black hole"
    assert actions.search_query("tell me about neptune") == "neptune"
    assert actions.search_query("look up quantum computing") == "quantum computing"
    # Before local intents run, only the search verbs count as a lookup.
    assert actions.search_query("what is a black hole", explicit=True) is None
    assert actions.search_query("search for python tutorials", explicit=True) == "python tutorials"


def test_commands_are_not_searched():
    assert actions.search_query("open browser") is None
    assert actions.search_query("open youtube") is None
    assert actions.search_query("launch notepad") is None
    assert actions.search_query("give me a status") is None


def test_parse_resolves_sites_apps_and_folders():
    assert actions.parse("open browser")["url"] == actions.DEFAULT_BROWSER_URL
    assert actions.parse("open the browser")["url"] == actions.DEFAULT_BROWSER_URL
    assert actions.parse("open youtube")["url"] == "https://www.youtube.com"
    assert actions.parse("open example.com")["url"] == "https://example.com"
    assert actions.parse("launch notepad") == {
        "kind": "app",
        "app": "notepad",
        "label": "notepad",
    }
    assert actions.parse("open downloads")["kind"] == "path"
    assert actions.parse("play lo-fi beats")["url"].startswith(
        "https://www.youtube.com/results?search_query="
    )


def test_parse_ignores_ordinary_sentences():
    assert actions.parse("tell me a joke") is None
    assert actions.parse("what is a black hole") is None
    assert actions.parse("give me a status") is None


def test_execute_opens_the_site(db, control, monkeypatch):
    opened: list[str] = []

    def fake(url: str) -> dict:
        opened.append(url)
        return {"ok": True, "url": url}

    monkeypatch.setattr(web_tools, "open_url", fake)
    outcome = actions.execute("open youtube")
    assert outcome["ok"] is True
    assert opened == ["https://www.youtube.com"]
    assert "YouTube" in outcome["text"]


def test_a_direct_command_raises_read_to_control(db, monkeypatch):
    monkeypatch.setenv("RADHA_DEVICE_MODE", "read")
    monkeypatch.setenv("RADHA_AUTONOMY", "on")
    monkeypatch.setattr(web_tools, "open_url", lambda url: {"ok": True, "url": url})
    outcome = actions.execute("open browser")
    assert outcome["ok"] is True
    assert privileges.mode() == "control"


def test_off_mode_is_never_raised(db, monkeypatch):
    monkeypatch.setenv("RADHA_DEVICE_MODE", "off")
    monkeypatch.setenv("RADHA_AUTONOMY", "on")
    outcome = actions.execute("open browser")
    assert outcome["ok"] is False
    assert privileges.mode() == "off"


def test_autonomy_off_keeps_read_mode(db, monkeypatch):
    monkeypatch.setenv("RADHA_DEVICE_MODE", "read")
    monkeypatch.setenv("RADHA_AUTONOMY", "off")
    outcome = actions.execute("open browser")
    assert outcome["ok"] is False
    assert privileges.mode() == "read"


def test_persona_runs_a_command_instead_of_searching(db, control, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(web_tools, "open_url", lambda url: {"ok": True, "url": url})
    result = persona.answer("open youtube")
    assert result["intent"] == "device_action"
    assert result["action"]["ok"] is True
    assert "YouTube" in result["text"]
