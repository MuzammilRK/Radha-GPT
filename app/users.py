"""Per-user accounts, sessions and the survey they answered.

Passwords are stored as PBKDF2-SHA256 with a per-user salt; session tokens are
random, stored only as a SHA-256 hash, and expire. Nothing here touches device
privileges or the admin gate — signing in personalises the assistant, it does
not grant extra power over the machine.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from app import audit, survey
from app.db import session
from schemas.models import utcnow

_ITERATIONS = 200_000
_SESSION_DAYS = 30
_USERNAME = re.compile(r"^[A-Za-z0-9._-]{3,32}$")


class AuthError(RuntimeError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------------- crypto


def _hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), _ITERATIONS
    ).hex()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _loads(value: str | None) -> dict[str, Any]:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _public(row: Any) -> dict[str, Any]:
    traits = _loads(row["traits"])
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"] or row["username"],
        "survey": _loads(row["survey"]),
        "traits": traits.get("survey") or {},
        "survey_done": bool(_loads(row["survey"])),
        "created_at": row["created_at"],
        "last_seen": row["last_seen"],
    }


# ------------------------------------------------------------------------- accounts


def create(
    username: str, password: str, display_name: str = ""
) -> dict[str, Any]:
    username = (username or "").strip().lower()
    if not _USERNAME.match(username):
        raise AuthError("Use 3–32 letters, numbers, dots, dashes or underscores.")
    if len(password or "") < 6:
        raise AuthError("Choose a password with at least 6 characters.")
    user_id = uuid.uuid4().hex[:12]
    salt = secrets.token_hex(16)
    now = utcnow()
    with session() as conn:
        exists = conn.execute(
            "SELECT 1 FROM users WHERE username = ?", (username,)
        ).fetchone()
        if exists:
            raise AuthError("That username is taken. Try another.", status=409)
        conn.execute(
            "INSERT INTO users (id, username, display_name, password_hash, salt, "
            "survey, traits, created_at, last_seen) VALUES (?, ?, ?, ?, ?, '{}', '{}', ?, ?)",
            (
                user_id,
                username,
                (display_name or username)[:40],
                _hash_password(password, salt),
                salt,
                now,
                now,
            ),
        )
    audit.log("user.created", f"{username}", actor="user")
    return {"token": _issue(user_id), "user": me(user_id)}


def authenticate(username: str, password: str) -> dict[str, Any]:
    username = (username or "").strip().lower()
    with session() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
    if row is None or not secrets.compare_digest(
        row["password_hash"], _hash_password(password or "", row["salt"])
    ):
        raise AuthError("That username and password don't match.", status=401)
    with session() as conn:
        conn.execute("UPDATE users SET last_seen = ? WHERE id = ?", (utcnow(), row["id"]))
    audit.log("user.login", username, actor="user")
    return {"token": _issue(row["id"]), "user": _public(row)}


def _issue(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(days=_SESSION_DAYS)
    with session() as conn:
        conn.execute(
            "INSERT INTO user_sessions (token_hash, user_id, created_at, expires_at) "
            "VALUES (?, ?, ?, ?)",
            (_hash_token(token), user_id, utcnow(), expires.isoformat(timespec="seconds")),
        )
    return token


def verify(token: str | None) -> dict[str, Any] | None:
    """The signed-in user for a session token, or ``None``."""
    if not token:
        return None
    with session() as conn:
        row = conn.execute(
            "SELECT u.*, s.expires_at AS session_expires FROM user_sessions s "
            "JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?",
            (_hash_token(token),),
        ).fetchone()
    if row is None:
        return None
    expires = datetime.fromisoformat(row["session_expires"])
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < datetime.now(timezone.utc):
        logout(token)
        return None
    return _public(row)


def require(token: str | None) -> dict[str, Any]:
    user = verify(token)
    if user is None:
        raise AuthError("Sign in to use this.", status=401)
    return user


def logout(token: str | None) -> dict[str, Any]:
    if token:
        with session() as conn:
            conn.execute("DELETE FROM user_sessions WHERE token_hash = ?", (_hash_token(token),))
    return {"ok": True}


def me(user_id: str) -> dict[str, Any] | None:
    with session() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _public(row) if row else None


# --------------------------------------------------------------------------- survey


def save_survey(user_id: str, answers: dict[str, Any]) -> dict[str, Any]:
    traits = survey.derive(answers)
    with session() as conn:
        row = conn.execute("SELECT survey FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise AuthError("Unknown user.", status=404)
        conn.execute(
            "UPDATE users SET survey = ?, traits = ? WHERE id = ?",
            (json.dumps(dict(answers or {}), ensure_ascii=False), json.dumps({"survey": traits}), user_id),
        )
    audit.log("user.survey", f"{len(answers or {})} answers", actor="user")
    return me(user_id) or {}


def set_display_name(user_id: str, name: str) -> None:
    name = (name or "").strip()[:40]
    if not name:
        return
    with session() as conn:
        conn.execute("UPDATE users SET display_name = ? WHERE id = ?", (name, user_id))


# ---------------------------------------------------------------------- twin state


def traits(user_id: str) -> dict[str, Any]:
    with session() as conn:
        row = conn.execute("SELECT traits FROM users WHERE id = ?", (user_id,)).fetchone()
    return _loads(row["traits"]) if row else {}


def set_traits(user_id: str, traits: dict[str, Any]) -> None:
    with session() as conn:
        conn.execute(
            "UPDATE users SET traits = ? WHERE id = ?",
            (json.dumps(traits, ensure_ascii=False), user_id),
        )
