"""Admin console tests: the key gate, session expiry, maintenance and a11y."""

from __future__ import annotations

import pytest

from app import admin


@pytest.fixture()
def admin_key(db, monkeypatch):
    monkeypatch.setenv("RADHA_ADMIN_KEY", "correct-horse-battery-staple")
    return "correct-horse-battery-staple"


def test_login_rejects_a_wrong_key(admin_key):
    with pytest.raises(admin.AdminError) as excinfo:
        admin.login("nope")
    assert excinfo.value.status == 401


def test_login_without_a_configured_key_is_unavailable(db, monkeypatch):
    monkeypatch.delenv("RADHA_ADMIN_KEY", raising=False)
    with pytest.raises(admin.AdminError) as excinfo:
        admin.login("anything")
    assert excinfo.value.status == 503
    assert "RADHA_ADMIN_KEY" in str(excinfo.value)


def test_session_round_trip_and_logout(admin_key):
    token = admin.login(admin_key, "test")["token"]
    assert admin.verify(token)["role"] == "admin"
    admin.logout(token)
    with pytest.raises(admin.AdminError):
        admin.verify(token)


def test_expired_session_is_rejected(admin_key):
    from app.db import session
    from schemas.models import utcnow

    token = admin.login(admin_key)["token"]
    with session() as conn:
        conn.execute(
            "UPDATE admin_sessions SET expires_at = ?", ("2000-01-01T00:00:00+00:00",)
        )
    with pytest.raises(admin.AdminError) as excinfo:
        admin.verify(token)
    assert "expired" in str(excinfo.value)
    assert utcnow()


def test_unknown_role_action_is_refused(admin_key):
    token = admin.login(admin_key)["token"]
    with pytest.raises(admin.AdminError):
        admin.maintenance("definitely-not-an-action", token)


def test_maintenance_registry_check(admin_key):
    token = admin.login(admin_key)["token"]
    result = admin.maintenance("registry_check", token)
    assert result["ok"] is True
    assert result["result"]["enabled"] > 0
    assert result["result"]["missing_implementations"] == []


def test_maintenance_requires_a_session(admin_key):
    with pytest.raises(admin.AdminError):
        admin.maintenance("registry_check", None)


def test_accessibility_round_trip(admin_key):
    assert admin.accessibility()["a11y_contrast"] == "false"
    updated = admin.set_accessibility({"a11y_contrast": True, "a11y_large_text": "yes"})
    assert updated["a11y_contrast"] == "true"
    assert updated["a11y_large_text"] == "true"
    with pytest.raises(admin.AdminError):
        admin.set_accessibility({"made_up": True})


def test_overview_reports_the_voice_and_vault(admin_key, tmp_path, monkeypatch):
    monkeypatch.setenv("RADHA_OBSIDIAN_VAULT", str(tmp_path / "vault"))
    token = admin.login(admin_key)["token"]
    overview = admin.overview()
    assert overview["counts"]["agents"] > 0
    assert "engine" in overview["voice"]
    assert "vault" in overview["vault"]
    assert admin.require(token)["role"] == "admin"
