"""Accounts, sessions and the survey that personalises the assistant."""

from __future__ import annotations

import pytest

from app import persona, survey, users


def test_register_login_and_sessions(db):
    created = users.create("Aarav", "secret123", "Aarav S")
    assert created["token"]
    assert created["user"]["username"] == "aarav"
    assert created["user"]["display_name"] == "Aarav S"
    assert created["user"]["survey_done"] is False

    assert users.verify(created["token"])["display_name"] == "Aarav S"
    with pytest.raises(users.AuthError):
        users.authenticate("aarav", "wrong-password")

    login = users.authenticate("aarav", "secret123")
    assert users.verify(login["token"]) is not None
    users.logout(login["token"])
    assert users.verify(login["token"]) is None

    with pytest.raises(users.AuthError):
        users.create("aa", "secret123")  # username too short
    with pytest.raises(users.AuthError):
        users.create("aarav", "another1")  # taken


def test_survey_derives_traits_and_writes_the_prompt(db):
    user = users.create("mira", "secret123")["user"]
    users.save_survey(
        user["id"],
        {
            "name": "Mira",
            "tone": "Direct and efficient",
            "length": "One line",
            "formality": "Casual",
            "emoji": "Never",
            "focus": ["Coding"],
            "apps": "VS Code, GitHub",
            "words": "yaar",
        },
    )
    saved = users.me(user["id"])
    traits = saved["traits"]
    assert saved["survey_done"] is True
    assert traits["tone"] == "direct"
    assert traits["address_as"] == "Mira"
    assert traits["apps"] == ["VS Code", "GitHub"]

    text = survey.brief(traits)
    assert "one short sentence" in text
    assert "Never use emoji" in text
    assert "VS Code, GitHub" in text


def test_persona_uses_the_signed_in_name_and_learns(db):
    user = users.create("ravi", "secret123", "Ravi")["user"]
    reply = persona.answer("hey", user=user)
    assert "Ravi" in reply["text"]

    from app import twin

    learned = twin.profile(user["id"])
    assert learned["messages"] == 1
    assert learned["style"]["avg_words"] >= 1
