#!/bin/bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RUNTIME_DIR="$ROOT_DIR/.demo-runtime"
PYTHON_BIN="${PYTHON_BIN:-$ROOT_DIR/.venv/bin/python}"

mkdir -p "$RUNTIME_DIR"

source "$ROOT_DIR/scripts/load_demo_env.sh"
load_demo_env "$ROOT_DIR" "public-demo"

BACKEND_PORT="${BACKEND_PORT:-8010}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"

cd "$ROOT_DIR/frontend"
VITE_API_BASE_URL="${VITE_API_BASE_URL:-}" \
VITE_PUBLIC_DEMO_MODE="${VITE_PUBLIC_DEMO_MODE:-true}" \
npm run build >"$RUNTIME_DIR/frontend-build.log" 2>&1

cd "$ROOT_DIR"
exec "$PYTHON_BIN" scripts/serve_public_demo.py --host 127.0.0.1 --port "$FRONTEND_PORT" --backend-host 127.0.0.1 --backend-port "$BACKEND_PORT"
