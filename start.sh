#!/usr/bin/env bash
set -e

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"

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

echo "[3/3] Starting Backend (port 8000) & Frontend (port 5173)..."
cd "$BACKEND_DIR"
source .venv/bin/activate
uvicorn main:app --host 0.0.0.0 --port 8000 --reload &
BACKEND_PID=$!

cd "$FRONTEND_DIR"
npm run dev -- --port 5173 &
FRONTEND_PID=$!

trap "echo 'Shutting down AniForge Studio...'; kill $BACKEND_PID $FRONTEND_PID 2>/dev/null || true" EXIT INT TERM

echo ""
echo "Studio UI:   http://localhost:5173"
echo "Backend API: http://localhost:8000/docs"
echo "Press Ctrl+C to stop."
wait
