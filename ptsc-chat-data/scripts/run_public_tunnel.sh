#!/bin/bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RUNTIME_DIR="$ROOT_DIR/.demo-runtime"
CLOUDFLARED_BIN="${CLOUDFLARED_BIN:-$ROOT_DIR/.local/bin/cloudflared}"

mkdir -p "$RUNTIME_DIR"

source "$ROOT_DIR/scripts/load_demo_env.sh"
load_demo_env "$ROOT_DIR" "public-demo"

FRONTEND_PORT="${FRONTEND_PORT:-5173}"

if [[ ! -x "$CLOUDFLARED_BIN" ]]; then
  echo "cloudflared is not installed at $CLOUDFLARED_BIN."
  exit 1
fi

cd "$ROOT_DIR"
exec "$CLOUDFLARED_BIN" tunnel --url "http://127.0.0.1:${FRONTEND_PORT}" --no-autoupdate
