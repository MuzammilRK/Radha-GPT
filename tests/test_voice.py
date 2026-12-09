"""Voice layer tests: spoken formatting, ElevenLabs calls and the persona.

No network is used: every HTTP call goes through ``voice._http_post``, which is
replaced with a fake. The cache must be exercised for real, since that is what
keeps repeated replies instant.
"""

from __future__ import annotations

import httpx
import pytest

from app import config, repo, voice


class FakeResponse:
    def __init__(self, *, content: bytes = b"ID3fake-mp3", data=None, status: int = 200):
        self.content = content
        self._data = data or {}
        self.status_code = status
        self.text = str(self._data)

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("bad", request=None, response=None)


@pytest.fixture()
def key(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    return "test-key"


def test_normalize_expands_dates_and_strips_markdown():
    spoken = voice.normalize_for_speech("**Done** — 2026-12-10 at 14:30, 3 tasks.")
    assert "*" not in spoken
    assert "December 10th, 2026" in spoken
    assert "2:30 PM" in spoken
    assert "—" not in spoken


def test_normalize_cuts_on_a_sentence_boundary():
    text = ("This is a complete sentence about the run. " * 60).strip()
    spoken = voice.normalize_for_speech(text, limit=200)
    assert len(spoken) <= 201
    assert spoken.endswith(".")


def test_status_reports_text_only_without_a_key(db, monkeypatch):
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.delenv("RADHA_ELEVENLABS_KEY", raising=False)
    assert voice.available() is False
    assert voice.status()["engine"] == "text-only"


def test_synthesize_caches_and_reuses_the_clip(db, key, monkeypatch):
    calls: list[dict] = []

    def fake_post(url, **kwargs):
        calls.append({"url": url, **kwargs})
        return FakeResponse(content=b"fake-mp3-bytes")

    monkeypatch.setattr(voice, "_http_post", fake_post)
    first = voice.synthesize("The run is complete.")
    second = voice.synthesize("The run is complete.")

    assert first["cached"] is False
    assert second["cached"] is True
    assert len(calls) == 1
    assert calls[0]["json"]["model_id"] == config.elevenlabs_model()
    assert "text-to-speech" in calls[0]["url"]
    assert voice.clip_bytes(first["key"]) == b"fake-mp3-bytes"


def test_synthesize_surfaces_api_errors(db, key, monkeypatch):
    monkeypatch.setattr(
        voice,
        "_http_post",
        lambda url, **kwargs: FakeResponse(status=401, data={"detail": {"message": "bad key"}}),
    )
    with pytest.raises(voice.VoiceUnavailable) as excinfo:
        voice.synthesize("hello")
    assert "bad key" in str(excinfo.value)


def test_transcribe_returns_text_and_language(db, key, monkeypatch):
    monkeypatch.setattr(
        voice,
        "_http_post",
        lambda url, **kwargs: FakeResponse(
            data={"text": "what is waiting for approval", "language_code": "eng"}
        ),
    )
    result = voice.transcribe(b"audio-bytes")
    assert result["text"] == "what is waiting for approval"
    assert result["language"] == "eng"


def test_transcribe_rejects_empty_audio(db, key):
    with pytest.raises(voice.VoiceUnavailable):
        voice.transcribe(b"")


def test_persona_greets_and_counts_runs(db, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    repo.create_run("schedule the joining formalities")
    result = voice.reply("hey there", speak=False)
    assert result["intent"] == "greeting"
    assert "1 run" in result["text"]
    assert repo.list_voice_turns("main")  # turns persisted for the transcript


def test_persona_reports_pending_approvals(db, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    run_id = repo.create_run("email the student")
    repo.create_approval(run_id, "t01", "communication", "send", {"to": "student@example.edu"})
    result = voice.reply("what is waiting for approval?", speak=False)
    assert result["intent"] == "approvals"
    assert "communication" in result["text"]
    assert "send" in result["text"]


def test_persona_answers_status_without_a_run(db, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    result = voice.reply("give me a status", speak=False)
    assert "Nothing has run yet" in result["text"]


def test_estimate_seconds_is_bounded():
    assert voice.estimate_seconds("") >= 0.8
    assert voice.estimate_seconds(" ".join(["word"] * 54)) == 20.0
