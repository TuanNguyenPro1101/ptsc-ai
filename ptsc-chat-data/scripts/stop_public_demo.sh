#!/bin/bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RUNTIME_DIR="$ROOT_DIR/.demo-runtime"

source "$ROOT_DIR/scripts/load_demo_env.sh"
load_demo_env "$ROOT_DIR" "public-demo"

BACKEND_PORT="${BACKEND_PORT:-8010}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"

find_listen_pid() {
  local port="$1"
  lsof -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null | head -n 1 || true
}

kill_port() {
  local port="$1"
  local pid
  pid="$(find_listen_pid "$port")"
  if [[ -n "$pid" ]]; then
    kill "$pid" >/dev/null 2>&1 || true
  fi
}

quit_screen() {
  local name="$1"
  screen -S "$name" -X quit >/dev/null 2>&1 || true
}

quit_screen orca-tunnel
quit_screen orca-public-tunnel
rm -f "$RUNTIME_DIR/public-url.txt" "$RUNTIME_DIR/tunnel.log"

if [[ "${1:-}" == "--all" ]]; then
  quit_screen orca-frontend
  quit_screen orca-backend
  kill_port "$FRONTEND_PORT"
  kill_port "$BACKEND_PORT"
fi

echo "Public demo link is down."
