#!/bin/bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RUNTIME_DIR="$ROOT_DIR/.demo-runtime"

source "$ROOT_DIR/scripts/load_demo_env.sh"
load_demo_env "$ROOT_DIR" "public-demo"

BACKEND_PORT="${BACKEND_PORT:-8010}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"
TUNNEL_LOG="$RUNTIME_DIR/tunnel.log"
PUBLIC_URL_FILE="$RUNTIME_DIR/public-url.txt"

mkdir -p "$RUNTIME_DIR"
rm -f "$PUBLIC_URL_FILE" "$TUNNEL_LOG"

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

wait_for_port() {
  local port="$1"
  local attempts="$2"
  for ((i=0; i<attempts; i++)); do
    if [[ -n "$(find_listen_pid "$port")" ]]; then
      return 0
    fi
    sleep 1
  done
  return 1
}

wait_for_url() {
  local attempts="$1"
  local url=""
  for ((i=0; i<attempts; i++)); do
    if [[ -f "$TUNNEL_LOG" ]]; then
      url="$(grep -Eo 'https://[-a-z0-9]+\.trycloudflare\.com' "$TUNNEL_LOG" | tail -1 || true)"
      if [[ -n "$url" ]]; then
        printf '%s\n' "$url" >"$PUBLIC_URL_FILE"
        printf '%s\n' "$url"
        return 0
      fi
    fi
    sleep 1
  done
  return 1
}

quit_screen orca-backend
quit_screen orca-frontend
quit_screen orca-tunnel
quit_screen orca-public-tunnel
kill_port "$BACKEND_PORT"
kill_port "$FRONTEND_PORT"

screen -dmS orca-backend bash -lc "cd \"$ROOT_DIR\" && exec bash scripts/run_public_backend.sh > \"$RUNTIME_DIR/backend.log\" 2>&1"
if ! wait_for_port "$BACKEND_PORT" 20; then
  echo "Backend did not become ready." >&2
  exit 1
fi

screen -dmS orca-frontend bash -lc "cd \"$ROOT_DIR\" && exec bash scripts/run_public_frontend.sh > \"$RUNTIME_DIR/frontend.log\" 2>&1"
if ! wait_for_port "$FRONTEND_PORT" 30; then
  echo "Frontend did not become ready." >&2
  exit 1
fi

screen -dmS orca-tunnel bash -lc "cd \"$ROOT_DIR\" && exec bash scripts/run_public_tunnel.sh > \"$TUNNEL_LOG\" 2>&1"
URL="$(wait_for_url 45 || true)"
if [[ -z "${URL:-}" ]]; then
  echo "Tunnel started but no public URL was detected yet." >&2
  exit 1
fi

echo "Public demo link:"
echo "$URL"
