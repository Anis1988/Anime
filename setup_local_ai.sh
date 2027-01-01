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
echo "[2/3] Installing & starting local Ollama..."
if ! command -v ollama >/dev/null 2>&1; then
  brew install ollama
fi
brew services start ollama >/dev/null 2>&1 || true
sleep 2

echo ""
echo "[3/3] Pulling Local Vision Casting model (qwen3-vl:8b, ~6.2 GB)..."
ollama pull qwen3-vl:8b

echo ""
echo "============================================================"
echo " READY! 100% Local AI is active (zero API keys needed):"
echo "   • Character Voice Lock: Qwen3-TTS 1.7B Base (MLX 8-bit)"
echo "   • Visual Voice Casting: Ollama qwen3-vl:8b"
echo "============================================================"
ollama list
