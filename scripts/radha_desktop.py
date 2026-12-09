"""RADHA GPT desktop shell.

Starts the API and the interface if they are not already running, opens them in
a chromeless app window, and shuts down only the processes it started when the
window closes.

    python scripts/radha_desktop.py              # normal desktop session
    python scripts/radha_desktop.py --takeover   # replace a running stack (UAC path)
    python scripts/radha_desktop.py --no-window  # services only

Administrator rights are never assumed. ``--takeover`` is used by the UAC flow:
Windows asks the user, and only an approved launch reaches this script with an
elevated token. The app's own device controls still check their mode and audit
every action.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DATA = ROOT / "data"
LOGS = DATA / "logs"
API_URL = "http://127.0.0.1:8000"
UI_URL = "http://127.0.0.1:8501"
WINDOW_PROFILE = Path(tempfile.gettempdir()) / "radha-desktop-window"


def log(message: str) -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    line = f"[{time.strftime('%H:%M:%S')}] {message}"
    print(line, flush=True)
    with (LOGS / "desktop.log").open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def healthy(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            return 200 <= response.status < 500
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def wait_for(url: str, seconds: float = 45.0) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if healthy(url):
            return True
        time.sleep(0.5)
    return False


def stop_pid_file(name: str) -> None:
    path = DATA / name
    if not path.exists():
        return
    try:
        pid = int(path.read_text(encoding="utf-8").strip())
    except (ValueError, OSError):
        return
    log(f"stopping {name} (pid {pid})")
    subprocess.run(
        ["taskkill", "/PID", str(pid), "/T", "/F"],
        capture_output=True,
        check=False,
    )
    path.unlink(missing_ok=True)


def spawn(name: str, args: list[str], env: dict[str, str]) -> subprocess.Popen:
    LOGS.mkdir(parents=True, exist_ok=True)
    handle = (LOGS / f"{name}.log").open("a", encoding="utf-8")
    creation = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    process = subprocess.Popen(
        args,
        cwd=str(ROOT),
        stdout=handle,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        env=env,
        creationflags=creation,
    )
    (DATA / f"{name}.pid").write_text(str(process.pid), encoding="utf-8")
    log(f"started {name} (pid {process.pid})")
    return process


def find_browser() -> str | None:
    candidates = [
        shutil.which("msedge"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        shutil.which("chrome"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return str(candidate)
    return None


def open_window(url: str) -> int:
    """Open a chromeless app window and block until it is closed."""
    WINDOW_PROFILE.mkdir(parents=True, exist_ok=True)
    browser = find_browser()
    if browser is None:
        log("no Edge or Chrome found; opening the default browser instead")
        import webbrowser

        webbrowser.open(url)
        input("Press Enter to stop RADHA and close the services…")
        return 0
    log(f"opening app window with {Path(browser).name}")
    window = subprocess.Popen(
        [
            browser,
            f"--app={url}",
            f"--user-data-dir={WINDOW_PROFILE}",
            "--window-size=1480,960",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=Translate",
        ],
        cwd=str(ROOT),
    )
    try:
        window.wait()
    except KeyboardInterrupt:
        window.terminate()
    return window.returncode or 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Start RADHA GPT as a desktop app")
    parser.add_argument("--takeover", action="store_true", help="stop a running stack first")
    parser.add_argument("--no-window", action="store_true", help="start services only")
    args = parser.parse_args()

    LOGS.mkdir(parents=True, exist_ok=True)
    log(f"desktop launch (elevated={_is_admin()}, takeover={args.takeover})")

    started: list[subprocess.Popen] = []
    env = dict(os.environ)

    if args.takeover:
        log("waiting for the current session to hand over…")
        time.sleep(2.0)
        stop_pid_file("ui.pid")
        stop_pid_file("api.pid")
        for _ in range(20):
            if not healthy(API_URL) and not healthy(f"{UI_URL}/_stcore/health"):
                break
            time.sleep(0.5)

    if healthy(API_URL):
        log("API already running; reusing it")
    else:
        started.append(spawn("api", [sys.executable, "-m", "app"], env))
        if not wait_for(f"{API_URL}/health"):
            log("API did not become healthy; see data/logs/api.log")
            return 1

    if healthy(f"{UI_URL}/_stcore/health"):
        log("interface already running; reusing it")
    else:
        started.append(
            spawn(
                "ui",
                [
                    sys.executable,
                    "-m",
                    "streamlit",
                    "run",
                    "ui/streamlit_app.py",
                    "--server.port",
                    "8501",
                    "--server.address",
                    "127.0.0.1",
                    "--server.headless",
                    "true",
                    "--browser.gatherUsageStats",
                    "false",
                ],
                env,
            )
        )
        if not wait_for(f"{UI_URL}/_stcore/health"):
            log("interface did not become healthy; see data/logs/ui.log")
            return 1

    if args.no_window:
        log("services are running; leaving them up")
        return 0

    log(f"ready at {UI_URL}")
    code = open_window(UI_URL)
    log("window closed")
    for process in started:
        if process.poll() is None:
            log(f"stopping pid {process.pid}")
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                check=False,
            )
    return code


def _is_admin() -> bool:
    if os.name != "nt":
        return os.geteuid() == 0
    import ctypes

    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


if __name__ == "__main__":
    raise SystemExit(main())
