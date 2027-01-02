#!/usr/bin/env bash
set -euo pipefail

export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "============================================================"
echo " AniForge Studio — 100% Local AI Voice & Vision Setup (M5)"
echo "============================================================"
echo ""

echo "[1/3] Downloading Qwen3-TTS 1.7B Base 8-bit MLX (~3.1 GB) for Zero-Drift Voice Lock..."
"$ROOT_DIR/backend/.tts_venv/bin/python" - << 'PYEOF'
from huggingface_hub import snapshot_download
import os

target = os.path.join(os.getcwd(), "backend", "storage", "qwen3_tts_base_8bit")
path = snapshot_download(
    repo_id="mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit",
    local_dir=target,
)
print("  ✓ Qwen3-TTS Base Voice Cloning model ready at:", path)
PYEOF

echo ""
echo "[2/3] Installing local Ollama (on-demand — managed by ./start.sh)..."
if ! command -v ollama >/dev/null 2>&1; then
  brew install ollama
fi
# Stop any permanent Homebrew background daemon so Ollama only runs when AniForge runs
brew services stop ollama >/dev/null 2>&1 || true

TEMP_OLLAMA_PID=""
cleanup_setup() {
  if [ -n "$TEMP_OLLAMA_PID" ]; then
    kill "$TEMP_OLLAMA_PID" 2>/dev/null || true
  fi
}
trap cleanup_setup EXIT INT TERM

if ! nc -z 127.0.0.1 11434 >/dev/null 2>&1; then
  ollama serve >/dev/null 2>&1 &
  TEMP_OLLAMA_PID=$!
  for i in $(seq 1 15); do
    if nc -z 127.0.0.1 11434 >/dev/null 2>&1; then
      break
    fi
    sleep 0.4
  done
fi

echo ""
echo "[3/3] Pulling Local Vision Casting model (qwen3-vl:8b, ~6.2 GB)..."
ollama pull qwen3-vl:8b

if [[ "${1:-}" == "--chatterbox" ]]; then
  echo ""
  echo "[Optional] Downloading Chatterbox Expressive 8-bit MLX (~1.2 GB) + S3TokenizerV2..."
  "$ROOT_DIR/backend/.tts_venv/bin/python" - << 'PYEOF'
from huggingface_hub import snapshot_download
import os

target = os.path.join(os.getcwd(), "backend", "storage", "chatterbox_mlx")
path = snapshot_download(
    repo_id="mlx-community/chatterbox-8bit",
    local_dir=target,
)
snapshot_download(
    repo_id="mlx-community/S3TokenizerV2",
    allow_patterns=["model.safetensors", "config.json"],
)
print("  ✓ Chatterbox Expressive MLX ready at:", path)
PYEOF
fi

echo ""
echo "============================================================"
echo " READY! 100% Local AI is active (zero API keys needed):"
echo "   • Character Voice Lock: Qwen3-TTS 1.7B Base (MLX 8-bit)"
echo "   • Expressive Voice Engine (optional): ./setup_local_ai.sh --chatterbox"
echo "   • Visual Voice Casting: Ollama qwen3-vl:8b"
echo "   • Ollama starts/stops automatically with ./start.sh"
echo "============================================================"
ollama list
