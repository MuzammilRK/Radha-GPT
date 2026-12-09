"""The digital twin: what it observes, predicts, and forgets."""

from __future__ import annotations

from app import twin, users


def _user() -> dict:
    return users.create("dev", "secret123", "Dev")["user"]


def test_twin_learns_style_words_and_commands(db):
    user = _user()
    for _ in range(3):
        twin.observe(user["id"], "open youtube", kind="command", intent="device_action")
    twin.observe(user["id"], "hey radha whats up lol", intent="greeting")
    twin.observe(user["id"], "open youtube please", intent="device_action")

    profile = twin.profile(user["id"])
    assert profile["messages"] == 5
    assert profile["style"]["avg_words"] > 0
    assert profile["style"]["lowercase_start"] == 1.0
    words = dict(profile["top_words"])
    assert "youtube" in words
    assert profile["top_commands"][0][0].startswith("open youtube")
    assert profile["summary"].startswith("From 5 messages")
    assert profile["confidence"] <= 1.0


def test_twin_predicts_from_the_last_intent(db):
    user = _user()
    for _ in range(2):
        twin.observe(user["id"], "open youtube", kind="command", intent="device_action")
        twin.observe(user["id"], "hi", intent="greeting")
    twin.observe(user["id"], "open youtube", kind="command", intent="device_action")

    predictions = twin.predict(user["id"])
    assert predictions[0]["intent"] == "greeting"
    assert predictions[0]["confidence"] > 0
    assert "hi" not in [p["label"].lower() for p in predictions]


def test_brief_only_appears_after_observation(db):
    user = _user()
    assert twin.brief(user["id"]) == ""
    for _ in range(3):
        twin.observe(user["id"], "search for python decorators", intent="web_search")
    brief = twin.brief(user["id"])
    assert "Words they reach for" in brief or "Phrases they use" in brief
    assert "python" in brief


def test_forget_clears_observations_but_keeps_the_survey(db):
    user = _user()
    users.save_survey(user["id"], {"name": "Dev", "tone": "Playful"})
    twin.observe(user["id"], "open notepad", kind="command", intent="device_action")
    assert twin.profile(user["id"])["messages"] == 1

    twin.forget(user["id"])
    assert twin.profile(user["id"])["messages"] == 0
    assert users.me(user["id"])["traits"]["address_as"] == "Dev"
