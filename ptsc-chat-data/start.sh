#!/bin/bash
set -e

echo "Setting up PTSC Chat-to-Data Prototype..."

cd "$(dirname "$0")"

FRONTEND_ENV_FILE="frontend/.env"
FRONTEND_ENV_EXAMPLE="frontend/.env.example"

if [ -f .env ]; then
	set -a
	source .env
	set +a
fi

BACKEND_PORT=${BACKEND_PORT:-8010}
FRONTEND_PORT=${FRONTEND_PORT:-5173}

if [ -z "$OPENAI_API_KEY" ]; then
	echo "ERROR: OPENAI_API_KEY is not set. Configure it in ptsc-chat-data/.env"
	exit 1
fi

if [[ "$OPENAI_API_KEY" != sk-* ]]; then
	echo "ERROR: OPENAI_API_KEY in ptsc-chat-data/.env must start with 'sk-'"
	exit 1
fi

if [ ! -f "$FRONTEND_ENV_FILE" ] && [ -f "$FRONTEND_ENV_EXAMPLE" ]; then
	cp "$FRONTEND_ENV_EXAMPLE" "$FRONTEND_ENV_FILE"
	echo ">>> Created frontend/.env from frontend/.env.example"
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
VITE_API_BASE_URL=${VITE_API_BASE_URL:-"http://127.0.0.1:${BACKEND_PORT}/api"} npm run dev -- --host 0.0.0.0 --port "$FRONTEND_PORT" &
FRONTEND_PID=$!

cd ..

echo "App running at http://localhost:${FRONTEND_PORT}"
echo "Backend health: http://127.0.0.1:${BACKEND_PORT}/api/health"
echo "Tip: run 'python scripts/verify_demo_9q_local.py' once in another terminal to warm cache before a lead demo."
if [ -t 0 ]; then
	read -r -p ">>> Warm cache now with verify_demo_9q_local.py? [y/N] " WARM_CACHE
	if [[ "$WARM_CACHE" =~ ^[Yy]$ ]]; then
		source .venv/bin/activate
		python scripts/verify_demo_9q_local.py || echo ">>> Cache warmup failed. Continue manually after checking backend logs."
	fi
fi
echo "Press Ctrl+C to stop both servers."

trap "kill $BACKEND_PID $FRONTEND_PID" SIGINT
wait
