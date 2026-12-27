"""
Persistent local Kokoro-82M ONNX neural TTS worker.
Runs inside backend/.tts_venv (Python 3.12) and reads newline-delimited JSON
requests from stdin, writing JSON responses to stdout so the 310 MB model loads
once and synthesizes studio-grade human speech in ~0.25s per line.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro


def main() -> None:
    if len(sys.argv) < 3:
        sys.stderr.write("Usage: kokoro_worker.py <model.onnx> <voices.bin>\n")
        sys.exit(2)

    model_path = sys.argv[1]
    voices_path = sys.argv[2]

    kokoro = Kokoro(model_path, voices_path)
    available = set(kokoro.get_voices())

    # Signal ready
    sys.stdout.write(json.dumps({"ready": True, "voices": len(available)}) + "\n")
    sys.stdout.flush()

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            text = str(req.get("text", "")).strip()
            voice = str(req.get("voice", "af_heart"))
            blend_voice = req.get("blend_voice")
            blend_weight = float(req.get("blend_weight", 0.3))
            speed = float(req.get("speed", 1.0))
            lang = str(req.get("lang", "en-us"))
            out_path = Path(str(req["out_path"]))

            if not text:
                sys.stdout.write(json.dumps({"ok": False, "error": "empty_text"}) + "\n")
                sys.stdout.flush()
                continue

            if voice not in available:
                voice = "af_heart"

            # Optional natural voice blending (e.g., blending two Kokoro voice embeddings)
            voice_arg = voice
            if blend_voice and blend_voice in available and 0.05 <= blend_weight <= 0.95:
                v1 = kokoro.get_voice_style(voice)
                v2 = kokoro.get_voice_style(blend_voice)
                voice_arg = v1 * (1.0 - blend_weight) + v2 * blend_weight

            samples, sample_rate = kokoro.create(
                text,
                voice=voice_arg,
                speed=max(0.7, min(1.35, speed)),
                lang=lang,
            )

            # Trim excessive silence while keeping natural breath headroom
            samples = np.asarray(samples, dtype=np.float32)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            sf.write(str(out_path), samples, sample_rate, subtype="PCM_16")

            sys.stdout.write(
                json.dumps(
                    {
                        "ok": True,
                        "out_path": str(out_path),
                        "sample_rate": int(sample_rate),
                        "duration": round(len(samples) / float(sample_rate), 3),
                    }
                )
                + "\n"
            )
            sys.stdout.flush()
        except Exception as exc:
            sys.stdout.write(json.dumps({"ok": False, "error": str(exc)}) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
