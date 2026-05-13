#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import plistlib
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]
RUNTIME_DIR = ROOT_DIR / ".demo-runtime"
AGENT_DIR = Path.home() / "Library" / "LaunchAgents"
UID = str(os.getuid())

BACKEND_LABEL = "com.orca.public-demo.backend"
FRONTEND_LABEL = "com.orca.public-demo.frontend"
TUNNEL_LABEL = "com.orca.public-demo.tunnel"

BACKEND_PLIST = AGENT_DIR / f"{BACKEND_LABEL}.plist"
FRONTEND_PLIST = AGENT_DIR / f"{FRONTEND_LABEL}.plist"
TUNNEL_PLIST = AGENT_DIR / f"{TUNNEL_LABEL}.plist"


def load_env() -> dict[str, str]:
    env_path = ROOT_DIR / ".env"
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


ENV = load_env()
BACKEND_PORT = int(ENV.get("BACKEND_PORT", "8010") or 8010)
FRONTEND_PORT = int(ENV.get("FRONTEND_PORT", "5173") or 5173)
PYTHON_BIN = str(ROOT_DIR / ".venv" / "bin" / "python")
CLOUDFLARED_BIN = str(ROOT_DIR / ".local" / "bin" / "cloudflared")
PUBLIC_URL_FILE = RUNTIME_DIR / "public-url.txt"
TUNNEL_LOG_FILE = RUNTIME_DIR / "tunnel.log"


def launchctl(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["launchctl", *args],
        check=check,
        text=True,
        capture_output=True,
    )


def write_plist(path: Path, payload: dict) -> None:
    AGENT_DIR.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plistlib.dumps(payload))


def service_payload(label: str, program: str, stdout_path: Path, stderr_path: Path) -> dict:
    return {
        "Label": label,
        "ProgramArguments": ["/bin/bash", program],
        "WorkingDirectory": str(ROOT_DIR),
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": str(stdout_path),
        "StandardErrorPath": str(stderr_path),
        "EnvironmentVariables": {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin"),
            "PYTHON_BIN": PYTHON_BIN,
            "CLOUDFLARED_BIN": CLOUDFLARED_BIN,
        },
    }


def ensure_launch_agents() -> None:
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    payloads = {
        BACKEND_PLIST: service_payload(
            BACKEND_LABEL,
            str(ROOT_DIR / "scripts" / "run_public_backend.sh"),
            RUNTIME_DIR / "backend.log",
            RUNTIME_DIR / "backend.err.log",
        ),
        FRONTEND_PLIST: service_payload(
            FRONTEND_LABEL,
            str(ROOT_DIR / "scripts" / "run_public_frontend.sh"),
            RUNTIME_DIR / "frontend.log",
            RUNTIME_DIR / "frontend.err.log",
        ),
        TUNNEL_PLIST: service_payload(
            TUNNEL_LABEL,
            str(ROOT_DIR / "scripts" / "run_public_tunnel.sh"),
            RUNTIME_DIR / "tunnel.log",
            RUNTIME_DIR / "tunnel.err.log",
        ),
    }
    for path, payload in payloads.items():
        write_plist(path, payload)


def bootout(path: Path) -> None:
    launchctl("bootout", f"gui/{UID}", str(path), check=False)


def bootstrap(path: Path) -> None:
    bootout(path)
    launchctl("bootstrap", f"gui/{UID}", str(path))


def kickstart(label: str) -> None:
    launchctl("kickstart", "-k", f"gui/{UID}/{label}", check=False)


def port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def wait_for_port(port: int, timeout: float) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if port_open(port):
            return True
        time.sleep(0.5)
    return False


def extract_url_from_log() -> str:
    if not TUNNEL_LOG_FILE.exists():
        return ""
    matches = re.findall(r"https://[-a-z0-9]+\.trycloudflare\.com", TUNNEL_LOG_FILE.read_text(encoding="utf-8"))
    return matches[-1] if matches else ""


def wait_for_public_url(timeout: float) -> str:
    deadline = time.time() + timeout
    while time.time() < deadline:
        url = extract_url_from_log()
        if url:
            PUBLIC_URL_FILE.write_text(f"{url}\n", encoding="utf-8")
            return url
        time.sleep(1)
    return ""


def kill_listen_port(port: int) -> None:
    lsof = shutil.which("lsof")
    if not lsof:
        return
    proc = subprocess.run([lsof, "-tiTCP:" + str(port), "-sTCP:LISTEN"], text=True, capture_output=True)
    for raw_pid in proc.stdout.splitlines():
        raw_pid = raw_pid.strip()
        if not raw_pid:
            continue
        try:
            os.kill(int(raw_pid), signal.SIGTERM)
        except OSError:
            pass


def kill_tunnel_processes() -> None:
    proc = subprocess.run(["pgrep", "-f", f"{CLOUDFLARED_BIN} tunnel --url http://127.0.0.1:{FRONTEND_PORT}"], text=True, capture_output=True)
    for raw_pid in proc.stdout.splitlines():
        raw_pid = raw_pid.strip()
        if not raw_pid:
            continue
        try:
            os.kill(int(raw_pid), signal.SIGTERM)
        except OSError:
            pass


def service_pid(label: str) -> str:
    proc = launchctl("print", f"gui/{UID}/{label}", check=False)
    if proc.returncode != 0:
        return ""
    match = re.search(r"\bpid = (\d+)\b", proc.stdout)
    return match.group(1) if match else ""


def status_lines() -> list[str]:
    backend_pid = service_pid(BACKEND_LABEL)
    frontend_pid = service_pid(FRONTEND_LABEL)
    tunnel_pid = service_pid(TUNNEL_LABEL)
    lines = [
        f"backend: {'running (pid ' + backend_pid + ')' if backend_pid else 'stopped'}",
        f"frontend: {'running (pid ' + frontend_pid + ')' if frontend_pid else 'stopped'}",
        f"tunnel: {'running (pid ' + tunnel_pid + ')' if tunnel_pid else 'stopped'}",
    ]
    if PUBLIC_URL_FILE.exists():
        lines.append(f"public_url: {PUBLIC_URL_FILE.read_text(encoding='utf-8').strip()}")
    return lines


def start() -> int:
    ensure_launch_agents()
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    PUBLIC_URL_FILE.unlink(missing_ok=True)
    TUNNEL_LOG_FILE.unlink(missing_ok=True)
    (RUNTIME_DIR / "tunnel.err.log").unlink(missing_ok=True)

    kill_tunnel_processes()
    kill_listen_port(FRONTEND_PORT)
    kill_listen_port(BACKEND_PORT)

    bootstrap(BACKEND_PLIST)
    kickstart(BACKEND_LABEL)
    if not wait_for_port(BACKEND_PORT, 20):
        print("Backend did not become ready.", file=sys.stderr)
        return 1

    bootstrap(FRONTEND_PLIST)
    kickstart(FRONTEND_LABEL)
    if not wait_for_port(FRONTEND_PORT, 30):
        print("Frontend did not become ready.", file=sys.stderr)
        return 1

    bootstrap(TUNNEL_PLIST)
    kickstart(TUNNEL_LABEL)
    url = wait_for_public_url(45)
    if not url:
        print("Tunnel started but no public URL was detected yet.", file=sys.stderr)
        return 1

    print("Public demo link:")
    print(url)
    return 0


def stop(stop_all: bool) -> int:
    bootout(TUNNEL_PLIST)
    bootout(FRONTEND_PLIST)
    if stop_all:
        bootout(BACKEND_PLIST)
    kill_tunnel_processes()
    if stop_all:
        kill_listen_port(FRONTEND_PORT)
        kill_listen_port(BACKEND_PORT)
    PUBLIC_URL_FILE.unlink(missing_ok=True)
    print("Public demo link is down.")
    return 0


def status() -> int:
    for line in status_lines():
        print(line)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage ORCA public demo LaunchAgents.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("start")
    stop_parser = subparsers.add_parser("stop")
    stop_parser.add_argument("--all", action="store_true")
    subparsers.add_parser("status")
    args = parser.parse_args()

    if args.command == "start":
        return start()
    if args.command == "stop":
        return stop(args.all)
    if args.command == "status":
        return status()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
