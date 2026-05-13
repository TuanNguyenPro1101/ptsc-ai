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

find_screen_pid() {
  local name="$1"
  screen -ls 2>/dev/null | grep -E "[0-9]+\\.${name}[[:space:]]" | sed -E 's/[[:space:]]*([0-9]+)\..*/\1/' | head -n 1 || true
}

print_state() {
  local name="$1"
  local pid="$2"
  if [[ -n "$pid" ]]; then
    echo "$name: running (pid $pid)"
  else
    echo "$name: stopped"
  fi
}

print_state "backend" "$(find_listen_pid "$BACKEND_PORT")"
print_state "frontend" "$(find_listen_pid "$FRONTEND_PORT")"
print_state "tunnel" "$(find_screen_pid orca-tunnel)"

if [[ -f "$RUNTIME_DIR/public-url.txt" ]]; then
  echo "public_url: $(cat "$RUNTIME_DIR/public-url.txt")"
fi
