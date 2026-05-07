#!/bin/bash
set -e

echo "Setting up PTSC Chat-to-Data Prototype..."

cd "$(dirname "$0")"

if [ -f .env ]; then
	set -a
	source .env
	set +a
fi

BACKEND_PORT=${BACKEND_PORT:-8000}
FRONTEND_PORT=${FRONTEND_PORT:-5173}

if [ -z "$OPENAI_API_KEY" ]; then
	echo "WARNING: OPENAI_API_KEY is not set. LLM-powered queries will fail until it is configured."
fi

# Setup Backend
echo ">>> Setting up backend virtual environment..."
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Setup Frontend
echo ">>> Setting up frontend..."
cd frontend
npm install
cd ..

# Start Services
echo ">>> Starting backend server..."
source .venv/bin/activate
cd backend
python -m uvicorn main:app --host 0.0.0.0 --port "$BACKEND_PORT" &
BACKEND_PID=$!

echo ">>> Starting frontend dev server..."
cd ../frontend
VITE_API_BASE_URL=${VITE_API_BASE_URL:-"http://localhost:${BACKEND_PORT}/api"} npm run dev -- --host 0.0.0.0 --port "$FRONTEND_PORT" &
FRONTEND_PID=$!

echo "App running at http://localhost:${FRONTEND_PORT}"
echo "Press Ctrl+C to stop both servers."

trap "kill $BACKEND_PID $FRONTEND_PID" SIGINT
wait
