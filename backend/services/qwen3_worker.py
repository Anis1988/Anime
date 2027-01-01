"""
Persistent local Qwen3-TTS 1.7B MLX worker process.
Supports BOTH:
  - VoiceDesign (`qwen3_tts_voicedesign_8bit`): designs a new voice from text description
  - Base Voice Cloning (`qwen3_tts_base_8bit`): locks & clones a character's exact voice
    across the whole manhwa using ICL reference audio (`ref_audio` + `ref_text`)

Runs inside backend/.tts_venv on Apple Silicon Metal GPU so the 1.7B model stays
warm in unified memory across shots.
Protocol: newline-delimited JSON on stdin -> newline-delimited JSON on stdout.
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

    tts_model_type = str(getattr(getattr(model, "config", None), "tts_model_type", "voice_design"))
    real_stdout.write(
        json.dumps(
            {
                "ready": True,
                "model_type": tts_model_type,
                "sample_rate": int(getattr(model, "sample_rate", 24000)),
            }
        )
        + "\n"
    )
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
            out_path = Path(req["out_path"])
            language = str(req.get("language", "English"))
            temperature = float(req.get("temperature", 0.80))
            max_tokens = int(req.get("max_tokens", 1024))
            ref_audio = req.get("ref_audio")
            ref_text = req.get("ref_text")

            with contextlib.redirect_stdout(sys.stderr):
                if ref_audio and ref_text and tts_model_type == "base":
                    results = list(
                        model.generate(
                            text=text,
                            lang_code=language,
                            ref_audio=str(ref_audio),
                            ref_text=str(ref_text),
                            temperature=temperature,
                            max_tokens=max_tokens,
                        )
                    )
                else:
                    instruct = str(req.get("instruct", "")).strip()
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
