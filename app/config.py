"""Configuration for RADHA GPT.

Every setting can be overridden with an environment variable so the same code
runs for development, tests and a demo machine. Nothing is read at import time
that tests need to change, so fixtures can point RADHA_DB_PATH at a temp file.

A local ``.env`` file is loaded once, without overriding variables that the
shell already exports, so keys never need to be repeated on the command line.
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_env_file() -> None:
    path = PROJECT_ROOT / ".env"
    if not path.exists():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


_load_env_file()


def data_dir() -> Path:
    override = os.environ.get("RADHA_DATA_DIR")
    path = Path(override) if override else PROJECT_ROOT / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    override = os.environ.get("RADHA_DB_PATH")
    if override:
        path = Path(override)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path
    return data_dir() / "radha.db"


def api_base() -> str:
    return os.environ.get("RADHA_API_BASE", "http://127.0.0.1:8000").rstrip("/")


def llm_api_key() -> str:
    return os.environ.get("OPENAI_API_KEY", "").strip()


def llm_base_url() -> str:
    return os.environ.get("RADHA_LLM_BASE_URL", "https://freebuff.com/api/v1/paid").rstrip("/")


def llm_model() -> str:
    return os.environ.get("RADHA_LLM_MODEL", "gpt-4o-mini")


def llm_timeout() -> float:
    try:
        return float(os.environ.get("RADHA_LLM_TIMEOUT", "45"))
    except ValueError:
        return 45.0


def offline_mode() -> bool:
    """True when no LLM key is configured: agents use deterministic logic."""
    return not llm_api_key()


def default_retry_limit() -> int:
    try:
        return int(os.environ.get("RADHA_RETRY_LIMIT", "2"))
    except ValueError:
        return 2


def max_parallel_tasks() -> int:
    try:
        return max(1, int(os.environ.get("RADHA_MAX_PARALLEL", "3")))
    except ValueError:
        return 3


# ---------------------------------------------------------------------- voice

# Aria: a warm, neutral voice that suits a calm assistant. Override per install.
_DEFAULT_VOICE = "EXAVITQu4vr4xnSDxMaL"


def elevenlabs_api_key() -> str:
    return (
        os.environ.get("ELEVENLABS_API_KEY", "").strip()
        or os.environ.get("RADHA_ELEVENLABS_KEY", "").strip()
    )


def elevenlabs_base_url() -> str:
    return os.environ.get("RADHA_ELEVENLABS_URL", "https://api.elevenlabs.io/v1").rstrip("/")


def elevenlabs_voice_id() -> str:
    return os.environ.get("RADHA_VOICE_ID", _DEFAULT_VOICE).strip() or _DEFAULT_VOICE


def elevenlabs_model() -> str:
    # turbo v2.5 keeps latency low enough for a spoken back-and-forth.
    return os.environ.get("RADHA_VOICE_MODEL", "eleven_turbo_v2_5").strip()


def elevenlabs_stt_model() -> str:
    return os.environ.get("RADHA_STT_MODEL", "scribe_v1").strip()


def elevenlabs_timeout() -> float:
    try:
        return float(os.environ.get("RADHA_VOICE_TIMEOUT", "60"))
    except ValueError:
        return 60.0


def voice_dir() -> Path:
    path = data_dir() / "voice"
    path.mkdir(parents=True, exist_ok=True)
    return path


def voice_approvals_enabled() -> bool:
    """Voice may *ask* for approvals; acting on one needs this explicit opt-in."""
    return os.environ.get("RADHA_VOICE_APPROVALS", "").strip().lower() in {"1", "true", "yes"}


# ------------------------------------------------------------------- voice style


def voice_emotion() -> str:
    """Default emotional register: calm, warm or playful."""
    return os.environ.get("RADHA_VOICE_EMOTION", "warm").strip().lower()


def voice_speed() -> float:
    try:
        return min(1.2, max(0.7, float(os.environ.get("RADHA_VOICE_SPEED", "1.0"))))
    except ValueError:
        return 1.0


# ------------------------------------------------------------------- vapi voice


def vapi_api_key() -> str:
    """Server key: assistants and chat on api.vapi.ai."""
    return os.environ.get("VAPI_API_KEY", "").strip()


def vapi_public_key() -> str:
    """Public client key: what a browser SDK uses to join a call."""
    return os.environ.get("VAPI_PUBLIC_KEY", "").strip()


def vapi_base_url() -> str:
    return os.environ.get("RADHA_VAPI_URL", "https://api.vapi.ai").rstrip("/")


def vapi_assistant_id() -> str:
    return os.environ.get("RADHA_VAPI_ASSISTANT_ID", "").strip()


def vapi_model() -> str:
    return os.environ.get("RADHA_VAPI_MODEL", "gpt-4o-mini").strip()


def vapi_timeout() -> float:
    try:
        return float(os.environ.get("RADHA_VAPI_TIMEOUT", "40"))
    except ValueError:
        return 40.0


# ------------------------------------------------------------------ packs / device


def packs_dir() -> Path:
    override = os.environ.get("RADHA_PACKS_DIR", "").strip()
    return Path(override).expanduser() if override else PROJECT_ROOT / "user ai agents"


def device_mode() -> str:
    return os.environ.get("RADHA_DEVICE_MODE", "read").strip().lower()


def web_enabled() -> bool:
    return os.environ.get("RADHA_WEB", "on").strip().lower() not in {"0", "off", "false"}


def autonomy_enabled() -> bool:
    """A direct command may raise read mode to control. ``off`` never raises."""
    return os.environ.get("RADHA_AUTONOMY", "on").strip().lower() not in {"0", "off", "false", "no"}


# ---------------------------------------------------------------------- vault


def vault_dir() -> Path:
    override = os.environ.get("RADHA_OBSIDIAN_VAULT", "").strip()
    path = Path(override).expanduser() if override else data_dir() / "obsidian-vault"
    path.mkdir(parents=True, exist_ok=True)
    return path


# ---------------------------------------------------------------------- admin


def admin_key() -> str:
    return os.environ.get("RADHA_ADMIN_KEY", "").strip()


def admin_session_hours() -> float:
    try:
        return max(0.25, float(os.environ.get("RADHA_ADMIN_SESSION_HOURS", "8")))
    except ValueError:
        return 8.0
