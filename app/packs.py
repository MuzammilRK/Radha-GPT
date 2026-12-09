"""Agent packs: discover and integrate the agent projects in ``user ai agents``.

The folder holds complete frameworks (AutoGPT, browser-use, Firecrawl, LangChain,
Hermes, the NVIDIA stacks and a handful of coding-agent skill collections), not
drop-in modules. Integrating them honestly means three things:

1. **Discover** — read each project's real metadata (README title and summary,
   language, license, entry point, what it needs to run) and keep it in SQLite.
2. **Adopt** — turn a pack into a registry entry with its own capability tag, in
   ``testing`` state, so it is visible, documented and versioned next to the
   built-in agents without ever being routed before it can actually run.
3. **Bridge** — run a pack through a manifest command in its own folder, with a
   timeout, a device-mode check and its output captured, for the packs that
   expose a CLI. Packs that are not installed report exactly what is missing.

Nothing is vendored, imported or installed automatically: a pack runs only when
the user asks it to, from its own directory, inside the device permission model.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from app import audit, config, repo
from schemas.models import AgentSpec, utcnow

PACK_FOLDER = "user ai agents"

CAPABILITY_RULES: list[tuple[str, str]] = [
    ("web.browse", r"browser|playwright|selenium|chrome devtools|cdp|navigate the web"),
    ("web.crawl", r"crawl|scrape|firecrawl|spider|extract (?:data|content) from (?:the )?web"),
    ("code.edit", r"coding agent|claude code|codex|cursor|pull request|refactor|repo(?:sitory)? work"),
    ("code.review", r"review|qa|diff|test suite|production bugs"),
    ("plan.orchestrate", r"orchestrat|multi-agent|workflow|planner|coordinate"),
    ("memory.rag", r"memory|vector|rag|retrieval"),
    ("voice.speak", r"\bvoice\b|speech|text-to-speech|tts"),
    ("vision.read", r"vision|image understanding|ocr"),
    ("device.sandbox", r"sandbox|isolation|container|shell access"),
    ("telemetry.trace", r"observab|tracing|telemetry|monitor(?:ing)? agent"),
    ("network.ran", r"\bran\b|5g|radio access|telecom"),
    ("skill.library", r"\bskills?\b|plugins?|commands? for"),
]

KIND_RULES: list[tuple[str, str]] = [
    ("collection", r"awesome|collection|curated"),
    ("skills", r"skill|superpowers|plugin|methodology"),
    ("infrastructure", r"nvidia|ran|sandbox|kubernetes"),
    ("framework", r"framework|harness|platform|library|sdk"),
]

_REQUIREMENT_FILES = {
    "python": ("pyproject.toml", "requirements.txt", "setup.py", "setup.cfg"),
    "node": ("package.json",),
    "rust": ("Cargo.toml",),
    "go": ("go.mod",),
    "docker": ("Dockerfile", "docker-compose.yml", "compose.yaml"),
}


class PackError(RuntimeError):
    pass


# ------------------------------------------------------------------ discovery


def packs_root() -> Path:
    override = config.packs_dir()
    return override if override.is_dir() else config.PROJECT_ROOT / PACK_FOLDER


def _content_root(folder: Path) -> Path:
    """Archives are often extracted one level too deep (``x/x/README.md``)."""
    current = folder
    for _ in range(3):
        files = [item for item in current.iterdir() if item.is_file()]
        dirs = [item for item in current.iterdir() if item.is_dir()]
        if files or len(dirs) != 1:
            return current
        hidden = {"__MACOSX", ".git"}
        if dirs[0].name in hidden:
            return current
        current = dirs[0]
    return current


def _readme(root: Path) -> Path | None:
    for name in ("README.md", "readme.md", "Readme.md", "README.rst", "README.txt"):
        candidate = root / name
        if candidate.exists():
            return candidate
    return None


def _clean_markdown(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[*_`#>|]", " ", text)
    text = text.replace("\u00b7", " ").replace("\u2122", "")
    return re.sub(r"\s+", " ", text).strip()


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "pack"


def _capabilities(text: str) -> list[str]:
    lowered = text.lower()
    found = [cap for cap, pattern in CAPABILITY_RULES if re.search(pattern, lowered)]
    return found or ["assist.general"]


def _kind(name: str, text: str) -> str:
    lowered = f"{name} {text}".lower()
    for kind, pattern in KIND_RULES:
        if re.search(pattern, lowered):
            return kind
    return "library"


def _requirements(root: Path, text: str) -> list[str]:
    needs = [name for name, files in _REQUIREMENT_FILES.items() if any((root / f).exists() for f in files)]
    lowered = text.lower()
    if re.search(r"\bcuda\b|gpu", lowered):
        needs.append("cuda")
    if re.search(r"api[ _-]?key|openrouter|openai_api", lowered):
        needs.append("api-key")
    return needs


def _entry(root: Path) -> dict[str, Any]:
    """Best-effort description of how to start the project, never guessed."""
    entry: dict[str, Any] = {"command": None, "kind": None}
    package = root / "package.json"
    if package.exists():
        try:
            data = json.loads(package.read_text(encoding="utf-8", errors="ignore"))
        except ValueError:
            data = {}
        if isinstance(data.get("bin"), dict) and data["bin"]:
            first = next(iter(data["bin"].values()))
            entry.update(command=["node", str(first)], kind="node-bin")
        elif data.get("scripts", {}).get("start"):
            entry.update(command=["npm", "start"], kind="npm-script")
    if entry["command"] is None:
        pyproject = root / "pyproject.toml"
        if pyproject.exists():
            text = pyproject.read_text(encoding="utf-8", errors="ignore")
            match = re.search(r"\[project\.scripts\]\s*(?:\n\s*([A-Za-z0-9_.-]+)\s*=)", text)
            if match:
                entry.update(command=[match.group(1)], kind="python-script")
    if entry["command"] is None:
        for candidate in ("main.py", "cli.py", "app.py", "run.py"):
            if (root / candidate).exists():
                entry.update(command=["python", candidate], kind="python-file")
                break
    return entry


def scan() -> list[dict[str, Any]]:
    """Read every folder under ``user ai agents`` without modifying anything."""
    root = packs_root()
    if not root.is_dir():
        return []
    packs: list[dict[str, Any]] = []
    for folder in sorted(root.iterdir()):
        if not folder.is_dir() or folder.name.startswith("."):
            continue
        content = _content_root(folder)
        readme = _readme(content)
        raw = readme.read_text(encoding="utf-8", errors="ignore")[:8000] if readme else ""
        cleaned = _clean_markdown(raw)
        title = folder.name
        for line in raw.splitlines():
            if line.strip().startswith("#"):
                title = _clean_markdown(line.lstrip("# ").strip()) or folder.name
                break
        summary = cleaned[:400]
        license_name = next(
            (item.name for item in content.iterdir() if item.name.upper().startswith("LICENSE")),
            "",
        )
        packs.append(
            {
                "slug": _slug(folder.name.replace("-main", "").replace("-master", "")),
                "name": title or folder.name,
                "source": folder.name,
                "path": str(content),
                "summary": summary,
                "kind": _kind(folder.name, cleaned),
                "language": ", ".join(
                    [name for name, files in _REQUIREMENT_FILES.items()
                     if name in {"python", "node", "rust", "go"} and any((content / f).exists() for f in files)]
                ),
                "license": license_name,
                "capabilities": _capabilities(cleaned),
                "requirements": _requirements(content, cleaned),
                "entry": _entry(content),
                "adopted": None,
                "updated_at": utcnow(),
            }
        )
    return packs


def sync() -> dict[str, Any]:
    packs = scan()
    for pack in packs:
        existing = repo.get_pack(pack["slug"])
        if existing:
            pack["adopted"] = existing["adopted"]
        repo.save_pack(pack)
    audit.log("packs.synced", f"{len(packs)} packs discovered", actor="system")
    return {"count": len(packs), "packs": [pack["slug"] for pack in packs]}


def ensure_synced() -> list[dict[str, Any]]:
    packs = repo.list_packs()
    if not packs:
        sync()
        packs = repo.list_packs()
    return packs


def list_packs() -> list[dict[str, Any]]:
    return ensure_synced()


# ---------------------------------------------------------------------- adopt


def adopt(slug: str) -> dict[str, Any]:
    pack = repo.get_pack(slug)
    if pack is None:
        raise PackError(f"unknown pack '{slug}'")
    agent_name = f"pack-{slug}"[:44]
    spec = repo.get_agent(agent_name) or AgentSpec(
        name=agent_name,
        version="1.0.0",
        description=f"{pack['name']} — {pack['summary'][:220]}",
        capabilities=[f"pack.{slug}"],
        input_schema="PackRequest",
        output_schema="PackOutput",
        allowed_tools=[],
        verification_criteria=["the pack returns a non-empty result for the brief"],
        timeout_seconds=120,
        priority=5,
        status="testing",
    )
    spec = spec.model_copy(
        update={
            "description": f"{pack['name']} — {pack['summary'][:220]}",
            "capabilities": [f"pack.{slug}"],
        }
    )
    repo.save_agent(spec)
    repo.set_pack_adopted(slug, agent_name)
    manifest = _manifest(pack)
    manifest_path = config.data_dir() / "pack-manifests" / f"{slug}.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    audit.log("pack.adopted", f"{slug} -> {agent_name}", actor="user")
    return {
        "slug": slug,
        "agent": spec.model_dump(),
        "manifest": str(manifest_path),
        "runnable": bool(pack["entry"].get("command")),
    }


def _manifest(pack: dict[str, Any]) -> dict[str, Any]:
    return {
        "slug": pack["slug"],
        "name": pack["name"],
        "path": pack["path"],
        "command": pack["entry"].get("command"),
        "entry_kind": pack["entry"].get("kind"),
        "requirements": pack["requirements"],
        "capabilities": pack["capabilities"],
        "input": "stdin-json",
        "timeout_seconds": 120,
        "notes": (
            "RADHA GPT runs this command inside the pack folder with a brief on stdin "
            "and reads stdout back. Install the pack's own dependencies and keys first."
        ),
    }


def manifest(slug: str) -> dict[str, Any]:
    pack = repo.get_pack(slug)
    if pack is None:
        raise PackError(f"unknown pack '{slug}'")
    return _manifest(pack)


def _missing(requirements: list[str]) -> list[str]:
    missing = []
    if "python" in requirements and not shutil.which("python") and not shutil.which("python3"):
        missing.append("python")
    if "node" in requirements and not shutil.which("node"):
        missing.append("node")
    if "docker" in requirements and not shutil.which("docker"):
        missing.append("docker")
    if "rust" in requirements and not shutil.which("cargo"):
        missing.append("cargo")
    return missing


def run(slug: str, brief: str, timeout: int = 60) -> dict[str, Any]:
    """Run an adopted pack's declared command. Explicit, bounded, audited."""
    from app import privileges

    privileges.require("control", reason=f"run pack {slug}")
    pack = repo.get_pack(slug)
    if pack is None:
        raise PackError(f"unknown pack '{slug}'")
    command = pack["entry"].get("command")
    if not command:
        raise PackError(
            "This pack does not declare a command line entry point. Open it in its own "
            "environment, or add a command to its manifest."
        )
    missing = _missing(pack["requirements"])
    if missing:
        raise PackError(f"This pack needs {', '.join(missing)} installed before it can run.")
    program = shutil.which(command[0])
    if program is None:
        raise PackError(
            f"'{command[0]}' is not available on PATH. Install the pack's runtime first."
        )
    args = [program, *command[1:]]
    started = utcnow()
    try:
        completed = subprocess.run(  # noqa: S603 - explicit user action, fixed args
            args,
            cwd=pack["path"],
            input=brief,
            capture_output=True,
            timeout=timeout,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired as exc:
        audit.log("pack.timeout", f"{slug} after {timeout}s", actor="user")
        raise PackError(f"{pack['name']} did not finish within {timeout}s.") from exc
    except OSError as exc:
        raise PackError(f"Could not start {pack['name']}: {exc}") from exc
    audit.log(
        "pack.run",
        f"{slug} exit={completed.returncode} ({len(completed.stdout)} chars)",
        actor="user",
    )
    return {
        "slug": slug,
        "command": " ".join(command),
        "exit_code": completed.returncode,
        "stdout": completed.stdout[-8000:],
        "stderr": completed.stderr[-4000:],
        "started_at": started,
    }
