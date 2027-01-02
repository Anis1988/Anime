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

export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

OLLAMA_PID=""
if command -v ollama >/dev/null 2>&1; then
  if ! nc -z 127.0.0.1 11434 >/dev/null 2>&1; then
    echo "[2.5/3] Starting local Ollama server..."
    ollama serve >/dev/null 2>&1 &
    OLLAMA_PID=$!
    for i in $(seq 1 15); do
      if nc -z 127.0.0.1 11434 >/dev/null 2>&1; then
        break
      fi
      sleep 0.4
    done
  else
    echo "[2.5/3] Local Ollama server already running."
  fi
fi

echo "[3/3] Starting Backend (port $BACKEND_PORT) & Frontend (port $FRONTEND_PORT)..."
cd "$BACKEND_DIR"
source .venv/bin/activate
uvicorn main:app --host localhost --port "$BACKEND_PORT" --reload &
BACKEND_PID=$!

# Wait for backend to be ready
for i in $(seq 1 20); do
  if nc -z 127.0.0.1 "$BACKEND_PORT" >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

cd "$FRONTEND_DIR"
npm run dev -- --host --port "$FRONTEND_PORT" &
FRONTEND_PID=$!

_CLEANED_UP=0
cleanup() {
  if [ "$_CLEANED_UP" -eq 1 ]; then
    return
  fi
  _CLEANED_UP=1
  echo ""
  echo "Shutting down AniForge Studio and all background services..."
  kill "$BACKEND_PID" "$FRONTEND_PID" 2>/dev/null || true
  if [ -n "$OLLAMA_PID" ]; then
    kill "$OLLAMA_PID" 2>/dev/null || true
  fi
  if command -v brew >/dev/null 2>&1; then
    brew services stop ollama >/dev/null 2>&1 || true
  fi
  pkill -f "ollama serve" >/dev/null 2>&1 || true
  pkill -f "qwen3_worker.py" >/dev/null 2>&1 || true
  pkill -f "chatterbox_worker.py" >/dev/null 2>&1 || true
  pkill -f "kokoro_worker.py" >/dev/null 2>&1 || true
  wait 2>/dev/null || true
  echo "All AniForge Studio & Ollama background services stopped."
}

trap cleanup EXIT INT TERM

echo ""
echo "Studio UI:   localhost:$FRONTEND_PORT"
echo "Backend API: localhost:$BACKEND_PORT/docs"
echo "Press Ctrl+C to stop (also stops Ollama & all background workers)."
wait
