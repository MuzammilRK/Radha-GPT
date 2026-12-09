"""Web, device, persona and pack integration.

No network is used: the internet providers are exercised through their guards
and pure helpers, and the device/persona tests read this machine.
"""

from __future__ import annotations

import json

import pytest

from app import persona, privileges, voice
from tools import system as web_tools


# ------------------------------------------------------------------------ web


def test_search_is_blocked_when_web_is_off(monkeypatch):
    monkeypatch.setenv("RADHA_WEB", "off")
    result = web_tools.search("anything")
    assert result["ok"] is False
    assert "disabled" in result["error"]
    assert result["results"] == []


def test_search_needs_a_query():
    assert web_tools.search("   ")["ok"] is False


def test_private_and_non_http_urls_are_not_fetchable():
    assert web_tools._public_url("file:///C:/Windows/win.ini") is False
    assert web_tools._public_url("http://127.0.0.1:8000/health") is False
    assert web_tools._public_url("http://localhost/") is False
    assert web_tools.fetch("http://127.0.0.1:8000/health")["ok"] is False


def test_result_helpers_unwrap_and_strip():
    wrapped = "//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa&rut=1"
    assert web_tools._unwrap(wrapped) == "https://example.com/a"
    cleaned = web_tools._strip_html("<p>Hello <b>there</b></p><script>bad()</script>")
    assert cleaned == "Hello there"
    assert "bad()" not in cleaned


# --------------------------------------------------------------------- device


def test_device_info_is_refused_when_mode_is_off(monkeypatch):
    monkeypatch.setenv("RADHA_DEVICE_MODE", "off")
    with pytest.raises(privileges.DevicePermissionError):
        privileges.info()
    result = web_tools._device({}, "run", "info")
    assert result["ok"] is False and result["blocked"] is True


def test_device_info_reports_this_machine(monkeypatch):
    monkeypatch.setenv("RADHA_DEVICE_MODE", "read")
    info = privileges.info()
    assert info["cpu_count"] >= 1
    assert 0 <= info["memory"]["percent"] <= 100
    assert info["disk"]["free"] > 0
    assert "apps" in privileges.status()


def test_unknown_app_is_refused(monkeypatch):
    monkeypatch.setenv("RADHA_DEVICE_MODE", "control")
    with pytest.raises(privileges.DevicePermissionError):
        privileges.open_app("definitely-not-allowlisted")


def test_destructive_commands_are_refused(monkeypatch):
    monkeypatch.setenv("RADHA_DEVICE_MODE", "control")
    with pytest.raises(privileges.DevicePermissionError):
        privileges.run_command("rm -rf /")
    with pytest.raises(privileges.DevicePermissionError):
        privileges.run_command("format C:")


# -------------------------------------------------------------------- persona


def test_emotion_follows_the_message():
    assert persona.detect_emotion("I'm exhausted and worried") == "empathetic"
    assert persona.detect_emotion("haha that's funny!") == "playful"
    assert persona.detect_emotion("thank you for that") == "warm"
    assert persona.detect_emotion("check the status report") == "focused"


def test_voice_settings_shift_with_emotion():
    playful = voice.settings_for("playful")
    gentle = voice.settings_for("empathetic")
    assert playful["style"] > gentle["style"]
    assert playful["speed"] > gentle["speed"]
    assert 0 <= gentle["stability"] <= 1


def test_small_talk_and_memory(db):
    greeting = persona.answer("hey")
    assert greeting["intent"] == "greeting"
    assert "nothing has run" not in greeting["text"].lower()

    remembered = persona.answer("call me Aarav")
    assert remembered["intent"] == "memory"
    assert "Aarav" in remembered["text"]
    assert persona.answer("hello")["text"].count("Aarav") == 1

    assert persona.answer("tell me a joke")["emotion"] == "playful"


def test_persona_reads_the_battery_without_a_model(db):
    answer = persona.answer("what's my battery at?")
    assert answer["intent"] == "device"
    assert "percent" in answer["text"]


def test_web_request_is_routed_to_search(db, monkeypatch):
    calls: list[str] = []

    def fake_search(query, limit=4):
        calls.append(query)
        return {
            "ok": True,
            "provider": "test",
            "results": [{"title": "T", "url": "https://example.com", "snippet": "It is a thing."}],
        }

    monkeypatch.setattr(persona.web_tools, "search", fake_search)
    answer = persona.answer("search for agent frameworks")
    assert answer["intent"] == "web_search"
    assert calls == ["agent frameworks"]
    assert answer["sources"] == ["https://example.com"]


def test_status_reads_live_runs(db):
    answer = persona.answer("give me a status")
    assert answer["intent"] == "status"
    assert "Nothing has run yet" in answer["text"]


# ----------------------------------------------------------------------- packs


def _write_pack(root, name: str, readme: str) -> None:
    folder = root / name / "src"
    folder.mkdir(parents=True)
    (folder / "README.md").write_text(readme, encoding="utf-8")


def test_packs_are_discovered_adopted_and_manifested(db, tmp_path, monkeypatch):
    from app import packs, repo

    root = tmp_path / "packs"
    root.mkdir()
    _write_pack(root, "demo-agent-main", "# Demo Agent\n\nRuns browser tasks with python.\n")
    monkeypatch.setenv("RADHA_PACKS_DIR", str(root))

    found = packs.scan()
    assert [pack["slug"] for pack in found] == ["demo-agent"]
    assert packs.sync()["count"] == 1

    adopted = packs.adopt("demo-agent")
    assert adopted["agent"]["name"] == "pack-demo-agent"
    assert repo.get_agent("pack-demo-agent").status == "testing"

    manifest_path = db / "pack-manifests" / "demo-agent.json"
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["slug"] == "demo-agent"
    assert repo.get_pack("demo-agent")["adopted"] == "pack-demo-agent"

    repo.set_pack_adopted("demo-agent", None)
    assert repo.get_pack("demo-agent")["adopted"] is None
