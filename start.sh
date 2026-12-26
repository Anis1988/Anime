#!/usr/bin/env bash
set -e

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"
BACKEND_PORT=8005
FRONTEND_PORT=5175

echo "=================================================="
echo "  AniForge Studio — Manhwa to 2D Anime & YouTube  "
echo "=================================================="

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "Error: ffmpeg is not installed. Install it with: brew install ffmpeg"
  exit 1
fi

echo "[1/3] Setting up Python backend..."
cd "$BACKEND_DIR"
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi
source .venv/bin/activate
pip install --quiet -r requirements.txt

echo "[2/3] Setting up React frontend..."
cd "$FRONTEND_DIR"
if [ ! -d "node_modules" ]; then
  npm install
fi

echo "[3/3] Starting Backend (port $BACKEND_PORT) & Frontend (port $FRONTEND_PORT)..."
cd "$BACKEND_DIR"
source .venv/bin/activate
uvicorn main:app --host localhost --port "$BACKEND_PORT" --reload &
BACKEND_PID=$!

# Wait for backend to be ready
for i in $(seq 1 20); do
  if curl -sf "http://localhost:$BACKEND_PORT/api/health" >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

cd "$FRONTEND_DIR"
npm run dev -- --host --port "$FRONTEND_PORT" &
FRONTEND_PID=$!

trap "echo 'Shutting down AniForge Studio...'; kill $BACKEND_PID $FRONTEND_PID 2>/dev/null || true" EXIT INT TERM

echo ""
echo "Studio UI:   http://localhost:$FRONTEND_PORT"
echo "Backend API: http://localhost:$BACKEND_PORT/docs"
echo "Press Ctrl+C to stop."
wait
