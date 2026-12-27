"""
Persistent local Qwen3-TTS 1.7B VoiceDesign MLX worker process.
Runs inside backend/.tts_venv on Apple Silicon Metal GPU so the 2B-parameter
expressive voice-acting model stays warm in unified memory across shots.

Protocol: newline-delimited JSON on stdin -> newline-delimited JSON on stdout.
All library stdout logs are redirected to stderr to keep the JSON pipe clean.
"""
from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path


def main() -> int:
    real_stdout = sys.stdout
    sys.stdout = sys.stderr

    if len(sys.argv) < 2:
        real_stdout.write(json.dumps({"ready": False, "error": "Missing model_dir argument"}) + "\n")
        real_stdout.flush()
        return 1

    model_dir = Path(sys.argv[1])
    if not (model_dir / "model.safetensors").exists():
        real_stdout.write(json.dumps({"ready": False, "error": f"Model weights not found in {model_dir}"}) + "\n")
        real_stdout.flush()
        return 1

    try:
        import mlx.core as mx
        import numpy as np
        import soundfile as sf
        from mlx_audio.tts.utils import load_model

        if not mx.metal.is_available():
            raise RuntimeError("Apple Metal GPU is not available in this session")

        with contextlib.redirect_stdout(sys.stderr):
            model = load_model(str(model_dir))
    except Exception as exc:
        real_stdout.write(json.dumps({"ready": False, "error": str(exc)}) + "\n")
        real_stdout.flush()
        return 1

    real_stdout.write(json.dumps({"ready": True, "sample_rate": int(getattr(model, "sample_rate", 24000))}) + "\n")
    real_stdout.flush()

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            if req.get("cmd") == "quit":
                break

            text = str(req["text"]).strip()
            instruct = str(req["instruct"]).strip()
            out_path = Path(req["out_path"])
            language = str(req.get("language", "English"))
            temperature = float(req.get("temperature", 0.85))
            max_tokens = int(req.get("max_tokens", 1024))

            with contextlib.redirect_stdout(sys.stderr):
                results = list(
                    model.generate_voice_design(
                        text=text,
                        instruct=instruct,
                        language=language,
                        temperature=temperature,
                        max_tokens=max_tokens,
                    )
                )

            if not results:
                raise RuntimeError("Qwen3-TTS returned no audio chunks")

            chunks = [np.array(r.audio, dtype=np.float32).reshape(-1) for r in results]
            audio = np.concatenate(chunks) if len(chunks) > 1 else chunks[0]
            sr = int(getattr(results[0], "sample_rate", None) or getattr(model, "sample_rate", 24000))

            # Trim excessive trailing silence while keeping natural breath tail
            if audio.size > int(sr * 0.2):
                peak = float(np.max(np.abs(audio))) or 1.0
                if peak > 0.98:
                    audio = (audio / peak) * 0.95

            out_path.parent.mkdir(parents=True, exist_ok=True)
            sf.write(str(out_path), audio, sr)
            real_stdout.write(json.dumps({"ok": True, "sr": sr, "samples": int(audio.size)}) + "\n")
            real_stdout.flush()
        except Exception as exc:
            real_stdout.write(json.dumps({"ok": False, "error": str(exc)}) + "\n")
            real_stdout.flush()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
