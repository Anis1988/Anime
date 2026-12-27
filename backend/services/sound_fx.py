"""
Procedural broadcast-grade anime Sound Effects (SFX) synthesizer.
Generates crisp stereo 48 kHz WAV cues (battle whoosh/slash, monster sub-bass
growl, dramatic tension boom) so every anime scene feels alive without any
external copyrighted SFX packs.
"""
from __future__ import annotations

import wave
from pathlib import Path
from typing import Literal

import numpy as np

SceneMood = Literal["normal", "battle", "dramatic", "emotional", "monster"]


def _write_stereo_wav(path: Path, left: np.ndarray, right: np.ndarray, sr: int = 48000) -> Path:
    stereo = np.stack([left, right], axis=1)
    peak = float(np.max(np.abs(stereo))) or 1.0
    if peak > 0.95:
        stereo = (stereo / peak) * 0.95
    pcm = np.clip(stereo * 32767.0, -32768, 32767).astype(np.int16)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


def generate_scene_sfx(mood: SceneMood, out_path: Path) -> Path | None:
    """Synthesize a short, tasteful anime SFX stinger matching the scene mood."""
    if mood in ("normal", "emotional"):
        return None

    sr = 48000
    rng = np.random.default_rng(42)

    if mood == "battle":
        # Crisp anime sword/energy whoosh + subtle impact transient (~0.65s)
        dur = 0.65
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
        # Sweeping filtered noise whoosh
        noise = rng.standard_normal(n).astype(np.float32)
        # Simple moving-average smoothing for band-limited air whoosh
        kernel = np.hanning(31).astype(np.float32)
        kernel /= kernel.sum()
        whoosh = np.convolve(noise, kernel, mode="same")
        env = np.sin(np.pi * np.clip(t / dur, 0.0, 1.0)) ** 1.6
        # Metallic shimmer sweep (1800 Hz -> 420 Hz)
        freq = 1800.0 * np.exp(-3.2 * t) + 180.0
        phase = 2.0 * np.pi * np.cumsum(freq) / sr
        blade = 0.22 * np.sin(phase) * np.exp(-5.0 * t)
        sig = (0.38 * whoosh * env + blade) * 0.55
        # Subtle stereo pan sweep left -> right
        pan = np.linspace(0.3, 0.9, n, dtype=np.float32)
        return _write_stereo_wav(out_path, sig * (1.2 - pan), sig * pan, sr)

    if mood == "monster":
        # Deep terrifying monster sub-bass rumble + guttural growl (~1.2s)
        dur = 1.2
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
        # Sub-bass drop (72 Hz -> 34 Hz) modulated by gnarly 19 Hz growl LFO
        growl_lfo = 0.55 + 0.45 * np.sin(2.0 * np.pi * 19.0 * t)
        freq = 72.0 * np.exp(-1.1 * t) + 32.0
        phase = 2.0 * np.pi * np.cumsum(freq) / sr
        sub = np.tanh(2.2 * np.sin(phase) * growl_lfo)
        # Low-passed noise breath
        noise = rng.standard_normal(n).astype(np.float32)
        kernel = np.hanning(91).astype(np.float32)
        kernel /= kernel.sum()
        breath = np.convolve(noise, kernel, mode="same")
        env = np.minimum(1.0, t / 0.12) * np.exp(-1.6 * np.maximum(0.0, t - 0.15))
        sig = (0.45 * sub + 0.35 * breath) * env * 0.6
        right = np.roll(sig, int(sr * 0.018))
        return _write_stereo_wav(out_path, sig, right, sr)

    if mood == "dramatic":
        # Deep anime cinematic tension boom (~0.95s)
        dur = 0.95
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
        freq = 95.0 * np.exp(-2.8 * t) + 42.0
        phase = 2.0 * np.pi * np.cumsum(freq) / sr
        boom = np.sin(phase) * np.minimum(1.0, t / 0.02) * np.exp(-2.4 * t)
        sig = boom * 0.52
        right = np.roll(sig, int(sr * 0.008))
        return _write_stereo_wav(out_path, sig, right, sr)

    return None
