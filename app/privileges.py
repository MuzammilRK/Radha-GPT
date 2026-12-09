"""Device and OS privileges for the desktop edition.

The model is explicit and small:

``off``      no device access at all
``read``     inspect the machine (CPU, memory, disk, battery, processes)
``control``  read **plus** launch applications and open paths, each audited

Default is ``read``. ``RADHA_DEVICE_MODE`` raises it; nothing escalates silently.
Running the app "as administrator" is a separate, deliberate choice: the launcher
asks Windows for elevation through UAC, and ``is_elevated()`` only reports what
Windows already decided. Every device action goes through the audit log.
"""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from app import audit, config

MODES = {"off": 0, "read": 1, "control": 2}


class DevicePermissionError(PermissionError):
    def __init__(self, message: str, status: int = 403):
        super().__init__(message)
        self.status = status


def mode() -> str:
    value = (os.environ.get("RADHA_DEVICE_MODE", "read") or "read").strip().lower()
    return value if value in MODES else "read"


def enabled() -> bool:
    return mode() != "off"


def is_elevated() -> bool:
    if os.name != "nt":
        return hasattr(os, "geteuid") and os.geteuid() == 0
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001 - probing must never crash
        return False


def require(level: str = "read", reason: str = "") -> None:
    need = MODES.get(level, 1)
    have = MODES.get(mode(), 1)
    if have < need:
        raise DevicePermissionError(
            f"Device mode is '{mode()}', this needs '{level}'. Set RADHA_DEVICE_MODE={level} "
            "in .env and restart, or raise it from the Admin console."
        )
    if reason:
        audit.log("device.permitted", f"{level}: {reason}", actor="user")


def set_mode(value: str) -> str:
    """Set the runtime mode, and remember it so a restart keeps the choice."""
    value = (value or "").strip().lower()
    if value not in MODES:
        raise ValueError("mode must be off, read or control")
    os.environ["RADHA_DEVICE_MODE"] = value
    try:
        from app import repo

        repo.set_setting("device_mode", value)
    except Exception:  # noqa: BLE001 - persistence is best effort
        pass
    return value


def ensure_control(reason: str = "") -> bool:
    """Allow a command the user just gave to run.

    A deliberate ``off`` is respected: nothing is raised from it. From ``read``
    an explicit, incumbent command can raise control (the autonomy setting),
    and the raise is audited like every other device action.
    """
    if MODES.get(mode(), 0) >= MODES["control"]:
        return True
    if mode() != "read" or not config.autonomy_enabled():
        return False
    set_mode("control")
    audit.log(
        "privileges.auto_control",
        (reason or "a direct command")[:160],
        actor="user",
    )
    return True


def status() -> dict[str, Any]:
    return {
        "mode": mode(),
        "enabled": enabled(),
        "elevated": is_elevated(),
        "platform": platform.platform(),
        "hostname": platform.node(),
        "user": os.environ.get("USERNAME") or os.environ.get("USER") or "",
        "apps": sorted(APPS),
        "web": config.web_enabled(),
    }


# ------------------------------------------------------------------- inspection


def _memory() -> dict[str, Any]:
    try:
        import psutil  # type: ignore

        vm = psutil.virtual_memory()
        return {"total": vm.total, "available": vm.available, "used": vm.total - vm.available, "percent": vm.percent}
    except Exception:  # noqa: BLE001
        pass
    if os.name == "nt":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            return {
                "total": stat.ullTotalPhys,
                "available": stat.ullAvailPhys,
                "used": stat.ullTotalPhys - stat.ullAvailPhys,
                "percent": stat.dwMemoryLoad,
            }
    return {}


def _battery() -> dict[str, Any]:
    try:
        import psutil  # type: ignore

        battery = psutil.sensors_battery()
        if battery:
            return {"percent": round(battery.percent, 1), "plugged": battery.power_plugged}
    except Exception:  # noqa: BLE001
        pass
    if os.name != "nt":
        return {}
    try:
        output = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Battery | Select-Object -First 1).EstimatedChargeRemaining"],
            capture_output=True, text=True, timeout=8,
        ).stdout.strip()
        if output.isdigit():
            return {"percent": int(output)}
    except (OSError, subprocess.SubprocessError):
        pass
    return {}


def _processes(limit: int = 15) -> list[dict[str, Any]]:
    try:
        import psutil  # type: ignore

        rows = []
        for proc in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
            info = proc.info
            rows.append(
                {
                    "pid": info.get("pid"),
                    "name": info.get("name") or "",
                    "cpu": round(info.get("cpu_percent") or 0.0, 1),
                    "memory": round(info.get("memory_percent") or 0.0, 1),
                }
            )
        return sorted(rows, key=lambda row: (row["cpu"], row["memory"]), reverse=True)[:limit]
    except Exception:  # noqa: BLE001
        if os.name != "nt":
            return []
        try:
            output = subprocess.run(
                ["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=10
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        rows = []
        for line in output.splitlines()[:limit]:
            parts = [part.strip('"') for part in line.split('","')]
            if len(parts) >= 5:
                rows.append({"pid": parts[1], "name": parts[0], "cpu": 0.0, "memory": 0.0})
        return rows


def info() -> dict[str, Any]:
    require("read", "system info")
    usage = shutil.disk_usage(Path.home())
    return {
        **status(),
        "cpu_count": os.cpu_count(),
        "memory": _memory(),
        "disk": {
            "total": usage.total,
            "used": usage.used,
            "free": usage.free,
            "percent": round(usage.used / usage.total * 100, 1) if usage.total else 0.0,
        },
        "battery": _battery(),
        "python": sys.version.split()[0],
        "data_dir": str(config.data_dir()),
    }


def processes(limit: int = 15) -> list[dict[str, Any]]:
    require("read", "process list")
    return _processes(limit)


# --------------------------------------------------------------------- control

# A small allowlist keeps the common "open this for me" requests safe and quick.
APPS: dict[str, list[str]] = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "explorer": ["explorer.exe"],
    "paint": ["mspaint.exe"],
    "settings": ["cmd.exe", "/c", "start", "ms-settings:"],
    "task manager": ["taskmgr.exe"],
    "chrome": ["chrome.exe"],
    "edge": ["msedge.exe"],
    "vscode": ["code"],
    "terminal": ["wt.exe"],
    "cmd": ["cmd.exe"],
    "powershell": ["powershell.exe"],
    "spotify": ["spotify.exe"],
    "word": ["winword.exe"],
    "excel": ["excel.exe"],
    "vlc": ["vlc.exe"],
}

SENSITIVE_COMMAND_TOKENS = (
    "rm ", "del ", "format ", "shutdown", "restart-computer", "remove-item",
    "reg delete", "diskpart", "bcdedit", "net user", "takeown", "icacls",
)


# Browsers and players install off PATH on Windows; look where they usually live.
WINDOWS_CANDIDATES: dict[str, list[str]] = {
    "chrome.exe": [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ],
    "msedge.exe": [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ],
    "spotify.exe": [
        str(Path.home() / "AppData/Roaming/Spotify/Spotify.exe"),
    ],
    "code": [
        str(Path.home() / "AppData/Local/Programs/Microsoft VS Code/Code.exe"),
    ],
    "vlc.exe": [
        r"C:\Program Files\VideoLAN\VLC\vlc.exe",
        r"C:\Program Files (x86)\VideoLAN\VLC\vlc.exe",
    ],
    "wt.exe": [str(Path.home() / "AppData/Local/Microsoft/WindowsApps/wt.exe")],
}


def _executable(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    for candidate in WINDOWS_CANDIDATES.get(name.lower(), []):
        if Path(candidate).exists():
            return candidate
    return name


def open_app(name: str) -> dict[str, Any]:
    require("control", f"open {name}")
    key = (name or "").strip().lower()
    command = APPS.get(key)
    if command is None:
        raise DevicePermissionError(
            f"'{name}' is not in the app allowlist. Known apps: {', '.join(sorted(APPS))}."
        )
    executable = _executable(command[0])
    try:
        subprocess.Popen(  # noqa: S603 - allowlisted, no shell
            [executable, *command[1:]],
            shell=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise DevicePermissionError(f"Could not start {name}: {exc}") from exc
    audit.log("device.open_app", key, actor="user")
    return {"ok": True, "app": key, "command": " ".join(command)}


def open_path(target: str) -> dict[str, Any]:
    require("control", f"open path {target}")
    path = Path(target).expanduser()
    if not path.exists():
        raise DevicePermissionError(f"No such file or folder: {target}")
    try:
        if os.name == "nt":
            os.startfile(str(path))  # noqa: S606 - user asked to open this path
        else:
            subprocess.Popen(["xdg-open", str(path)])  # noqa: S603
    except OSError as exc:
        raise DevicePermissionError(f"Could not open {target}: {exc}") from exc
    audit.log("device.open_path", str(path), actor="user")
    return {"ok": True, "path": str(path)}


def run_command(command: str, timeout: int = 30) -> dict[str, Any]:
    """Run a shell command after an explicit approval. Destructive tokens are refused."""
    require("control", "shell command")
    lowered = f" {command.lower()} "
    blocked = [token for token in SENSITIVE_COMMAND_TOKENS if f" {token}" in lowered]
    if blocked:
        raise DevicePermissionError(
            "Refusing a destructive command token: " + ", ".join(item.strip() for item in blocked)
        )
    try:
        completed = subprocess.run(  # noqa: S602 - approved by the user, destructive tokens blocked
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired as exc:
        raise DevicePermissionError(f"Command timed out after {timeout}s.") from exc
    audit.log("device.command", f"{command[:160]} exit={completed.returncode}", actor="user")
    return {
        "ok": completed.returncode == 0,
        "exit_code": completed.returncode,
        "stdout": completed.stdout[-4000:],
        "stderr": completed.stderr[-2000:],
    }


def elevate() -> dict[str, Any]:
    """Ask Windows for administrator rights through UAC, for a new app window."""
    if os.name != "nt":
        return {"ok": False, "reason": "elevation is only implemented for Windows"}
    if is_elevated():
        return {"ok": True, "already": True}
    launcher = config.PROJECT_ROOT / "scripts" / "radha_desktop.py"
    if not launcher.exists():
        return {"ok": False, "reason": "desktop launcher is missing"}
    params = f'"{launcher}" --takeover'
    try:
        result = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, params, str(config.PROJECT_ROOT), 1
        )
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "reason": str(exc)}
    granted = int(result) > 32
    audit.log(
        "device.elevation",
        "granted" if granted else f"refused (code {result})",
        actor="user",
    )
    return {
        "ok": granted,
        "elevated": is_elevated(),
        "reason": None if granted else "UAC prompt was declined",
    }
