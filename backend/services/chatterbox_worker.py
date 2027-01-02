"""
Persistent local Chatterbox Expressive MLX worker process.
Runs inside backend/.tts_venv on Apple Silicon Metal GPU so the Chatterbox model
and per-character reference voice conditionals stay warm in unified memory across shots.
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

    sample_rate = int(getattr(model, "sample_rate", 24000))
    real_stdout.write(
        json.dumps(
            {
                "ready": True,
                "model_type": "chatterbox",
                "sample_rate": sample_rate,
            }
        )
        + "\n"
    )
    real_stdout.flush()

    # Cache prepared speaker conditionals in memory keyed by (ref_audio_path, mtime, exag)
    conds_cache: dict[tuple[str, float, float], object] = {}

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
            ref_audio = str(req.get("ref_audio") or "").strip()
            exaggeration = float(req.get("exaggeration", 0.50))
            cfg_weight = float(req.get("cfg_weight", 0.50))
            temperature = float(req.get("temperature", 0.75))
            lang_code = str(req.get("lang_code", "en"))

            conds = None
            if ref_audio:
                ref_path = Path(ref_audio)
                if ref_path.exists():
                    cache_key = (str(ref_path), round(ref_path.stat().st_mtime, 2), round(exaggeration, 2))
                    conds = conds_cache.get(cache_key)
                    if conds is None:
                        with contextlib.redirect_stdout(sys.stderr):
                            conds = model.prepare_conditionals(
                                str(ref_path),
                                sample_rate,
                                exaggeration=exaggeration,
                            )
                        # Keep cache bounded
                        if len(conds_cache) >= 24:
                            conds_cache.pop(next(iter(conds_cache)))
                        conds_cache[cache_key] = conds

            with contextlib.redirect_stdout(sys.stderr):
                gen_kwargs = {
                    "text": text,
                    "exaggeration": exaggeration,
                    "cfg_weight": cfg_weight,
                    "temperature": temperature,
                    "lang_code": lang_code,
                    "verbose": False,
                }
                if conds is not None:
                    gen_kwargs["conds"] = conds
                elif ref_audio:
                    gen_kwargs["ref_audio"] = ref_audio
                results = list(model.generate(**gen_kwargs))

            if not results:
                raise RuntimeError("Chatterbox returned no audio chunks")

            chunks = [np.array(r.audio, dtype=np.float32).reshape(-1) for r in results]
            audio = np.concatenate(chunks) if len(chunks) > 1 else chunks[0]
            sr = int(getattr(results[0], "sample_rate", None) or sample_rate)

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
