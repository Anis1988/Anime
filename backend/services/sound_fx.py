"""
Procedural broadcast-grade anime Sound Effects (SFX) synthesizer.
Generates crisp stereo 48 kHz WAV cues (sword slash, heavy impact, whoosh,
dramatic boom, monster roar, sparkle chime, heartbeat) so every anime scene
feels alive with zero external copyrighted SFX packs.
"""
from __future__ import annotations

import wave
from pathlib import Path
from typing import Literal

import numpy as np

from models import SfxCue

SceneMood = Literal["normal", "battle", "dramatic", "emotional", "monster"]

SFX_CATALOG: list[dict[str, str]] = [
    {"id": "auto", "label": "Auto (Match Scene)"},
    {"id": "none", "label": "None (Off)"},
    {"id": "sword_slash", "label": "Sword Slash"},
    {"id": "heavy_impact", "label": "Heavy Impact Hit"},
    {"id": "whoosh", "label": "Fast Anime Whoosh"},
    {"id": "dramatic_boom", "label": "Dramatic Tension Boom"},
    {"id": "monster_roar", "label": "Monster Sub-Growl"},
    {"id": "sparkle_chime", "label": "Magic Sparkle Chime"},
    {"id": "heartbeat", "label": "Suspense Heartbeat"},
]

_MOOD_TO_SFX: dict[SceneMood, SfxCue] = {
    "normal": "none",
    "emotional": "none",
    "battle": "sword_slash",
    "monster": "monster_roar",
    "dramatic": "dramatic_boom",
}


def resolve_sfx_cue(sfx: SfxCue, mood: SceneMood, dialogue: str = "") -> SfxCue:
    """Resolve 'auto' SFX using explicit dialogue/action keywords first, then scene mood."""
    if sfx != "auto":
        return sfx
    low = dialogue.lower()
    if any(k in low for k in ("slash", "blade", "sword", "cut", "slice")):
        return "sword_slash"
    if any(k in low for k in ("boom", "crash", "smash", "punch", "explosion", "bang", "hit")):
        return "heavy_impact"
    if any(k in low for k in ("magic", "heal", "glow", "light", "shimmer", "sparkle", "spell")):
        return "sparkle_chime"
    if any(k in low for k in ("heartbeat", "pulse", "fear", "scared", "breath", "panic")):
        return "heartbeat"
    if any(k in low for k in ("dash", "dodge", "fast", "speed", "jump", "whoosh")):
        return "whoosh"
    return _MOOD_TO_SFX.get(mood, "none")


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


def generate_sfx_cue(cue: SfxCue, out_path: Path) -> Path | None:
    """Synthesize a specific broadcast-grade 48 kHz stereo anime SFX cue."""
    if cue in ("none", "auto"):
        return None

    sr = 48000
    rng = np.random.default_rng(42)

    if cue == "sword_slash":
        dur = 0.65
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
        noise = rng.standard_normal(n).astype(np.float32)
        kernel = np.hanning(31).astype(np.float32)
        kernel /= kernel.sum()
        whoosh = np.convolve(noise, kernel, mode="same")
        env = np.maximum(0.0, np.sin(np.pi * np.clip(t / dur, 0.0, 1.0))) ** 1.6
        freq = 2200.0 * np.exp(-3.5 * t) + 210.0
        phase = 2.0 * np.pi * np.cumsum(freq) / sr
        blade = 0.28 * np.sin(phase) * np.exp(-4.8 * t)
        sig = (0.38 * whoosh * env + blade) * 0.58
        pan = np.linspace(0.25, 0.92, n, dtype=np.float32)
        return _write_stereo_wav(out_path, sig * (1.2 - pan), sig * pan, sr)

    if cue == "heavy_impact":
        dur = 0.85
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
        # Punchy sub drop (140 Hz -> 36 Hz) + crisp crunch transient
        freq = 140.0 * np.exp(-9.0 * t) + 36.0
        phase = 2.0 * np.pi * np.cumsum(freq) / sr
        thump = np.tanh(1.8 * np.sin(phase)) * np.minimum(1.0, t / 0.008) * np.exp(-3.8 * t)
        noise = rng.standard_normal(n).astype(np.float32)
        kernel = np.hanning(17).astype(np.float32)
        kernel /= kernel.sum()
        crunch = np.convolve(noise, kernel, mode="same") * np.exp(-14.0 * t)
        sig = (0.58 * thump + 0.42 * crunch) * 0.72
        right = np.roll(sig, int(sr * 0.004))
        return _write_stereo_wav(out_path, sig, right, sr)

    if cue == "whoosh":
        dur = 0.55
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
        noise = rng.standard_normal(n).astype(np.float32)
        kernel = np.hanning(41).astype(np.float32)
        kernel /= kernel.sum()
        air = np.convolve(noise, kernel, mode="same")
        env = np.maximum(0.0, np.sin(np.pi * np.clip(t / dur, 0.0, 1.0))) ** 1.4
        sig = air * env * 0.65
        pan = np.linspace(0.15, 0.95, n, dtype=np.float32)
        return _write_stereo_wav(out_path, sig * (1.15 - pan), sig * pan, sr)

    if cue == "monster_roar":
        dur = 1.2
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
        growl_lfo = 0.55 + 0.45 * np.sin(2.0 * np.pi * 19.0 * t)
        freq = 72.0 * np.exp(-1.1 * t) + 32.0
        phase = 2.0 * np.pi * np.cumsum(freq) / sr
        sub = np.tanh(2.2 * np.sin(phase) * growl_lfo)
        noise = rng.standard_normal(n).astype(np.float32)
        kernel = np.hanning(91).astype(np.float32)
        kernel /= kernel.sum()
        breath = np.convolve(noise, kernel, mode="same")
        env = np.minimum(1.0, t / 0.12) * np.exp(-1.6 * np.maximum(0.0, t - 0.15))
        sig = (0.45 * sub + 0.35 * breath) * env * 0.6
        right = np.roll(sig, int(sr * 0.018))
        return _write_stereo_wav(out_path, sig, right, sr)

    if cue == "dramatic_boom":
        dur = 0.95
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
        freq = 95.0 * np.exp(-2.8 * t) + 42.0
        phase = 2.0 * np.pi * np.cumsum(freq) / sr
        boom = np.sin(phase) * np.minimum(1.0, t / 0.02) * np.exp(-2.4 * t)
        sig = boom * 0.56
        right = np.roll(sig, int(sr * 0.008))
        return _write_stereo_wav(out_path, sig, right, sr)

    if cue == "sparkle_chime":
        dur = 0.95
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
        notes = (1046.50, 1318.51, 1567.98, 2093.00, 2637.02)
        left = np.zeros(n, dtype=np.float32)
        right = np.zeros(n, dtype=np.float32)
        for i, freq in enumerate(notes):
            onset = i * 0.075
            rel = np.maximum(0.0, t - onset)
            active = (t >= onset).astype(np.float32)
            env = active * np.minimum(1.0, rel / 0.01) * np.exp(-3.4 * rel)
            bell = 0.24 * env * (np.sin(2.0 * np.pi * freq * rel) + 0.3 * np.sin(4.0 * np.pi * freq * rel))
            pan = 0.2 + 0.6 * (i / max(len(notes) - 1, 1))
            left += bell * (1.0 - pan)
            right += bell * pan
        return _write_stereo_wav(out_path, left, right, sr)

    if cue == "heartbeat":
        dur = 1.25
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
        sig = np.zeros(n, dtype=np.float32)
        for onset, amp in ((0.05, 0.72), (0.30, 0.48), (0.78, 0.65)):
            rel = np.maximum(0.0, t - onset)
            active = (t >= onset).astype(np.float32)
            env = active * np.minimum(1.0, rel / 0.015) * np.exp(-12.0 * rel)
            sig += amp * env * np.sin(2.0 * np.pi * 54.0 * rel)
        right = np.roll(sig, int(sr * 0.005))
        return _write_stereo_wav(out_path, sig, right, sr)

    return None


def generate_scene_sfx(
    mood: SceneMood,
    out_path: Path,
    sfx: SfxCue = "auto",
    dialogue: str = "",
) -> Path | None:
    """Synthesize a short, tasteful anime SFX stinger using explicit cue or scene mood."""
    resolved = resolve_sfx_cue(sfx, mood, dialogue=dialogue)
    return generate_sfx_cue(resolved, out_path)
