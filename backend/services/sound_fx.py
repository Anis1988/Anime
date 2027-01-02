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

from models import AmbientAudio, AmbientVfx, SfxCue

SceneMood = Literal["normal", "battle", "dramatic", "emotional", "monster"]

AMBIENT_AUDIO_CATALOG: list[dict[str, str]] = [
    {"id": "auto", "label": "Auto (Match Scene)"},
    {"id": "none", "label": "None (Off)"},
    {"id": "rain", "label": "Gentle Rain & Window"},
    {"id": "clock_tick", "label": "Clockmaker Tick-Tock"},
    {"id": "gala_crowd", "label": "Gala / Hall Murmur"},
    {"id": "wind", "label": "Night Wind & Rooftop"},
    {"id": "fireplace", "label": "Warm Hearth Crackle"},
    {"id": "night_crickets", "label": "Quiet Night Crickets"},
]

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


def resolve_ambient_audio(
    ambient_audio: AmbientAudio = "auto",
    ambient_vfx: AmbientVfx = "none",
    dialogue: str = "",
    chapter_marker: str = "",
    image_filename: str = "",
) -> AmbientAudio:
    """Resolve 'auto' ambient audio bed from visual particles, dialogue, and scene hints."""
    if ambient_audio != "auto":
        return ambient_audio
    if ambient_vfx == "rain":
        return "rain"
    if ambient_vfx == "embers":
        return "fireplace"
    if ambient_vfx in ("snow", "sakura"):
        return "wind"

    ctx = f"{chapter_marker} {image_filename} {dialogue}".lower()
    if any(k in ctx for k in ("rain", "storm", "umbrella", "downpour", "drizzle", "thunder")):
        return "rain"
    if any(k in ctx for k in ("clock", "clockmaker", "watchmaker", "pendulum", "tick", "pocket watch", "workshop")):
        return "clock_tick"
    if any(k in ctx for k in ("gala", "ballroom", "banquet", "party", "crowd", "chandelier", "stage", "guest", "applause")):
        return "gala_crowd"
    if any(k in ctx for k in ("fireplace", "hearth", "campfire", "candle", "tavern", "ember")):
        return "fireplace"
    if any(k in ctx for k in ("rooftop", "cliff", "wind", "breeze", "winter", "snow", "hill")):
        return "wind"
    if any(k in ctx for k in ("midnight", "courtyard", "garden", "cricket", "moonlight")):
        return "night_crickets"
    return "none"


def generate_ambient_audio_bed(
    cue: AmbientAudio,
    out_path: Path,
    duration_sec: float = 4.5,
) -> Path | None:
    """Synthesize a soft, cinematic 48 kHz stereo ambient audio bed for a scene."""
    if cue in ("none", "auto"):
        return None

    sr = 48000
    dur = max(2.0, min(float(duration_sec), 18.0))
    n = int(sr * dur)
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
    rng = np.random.default_rng(137)
    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)

    if cue == "rain":
        # Soft pink-ish rain wash + gentle stereo window droplets
        white_l = rng.standard_normal(n).astype(np.float32)
        white_r = rng.standard_normal(n).astype(np.float32)
        k_wash = np.hanning(19).astype(np.float32)
        k_wash /= k_wash.sum()
        wash_l = np.convolve(white_l, k_wash, mode="same") * 0.22
        wash_r = np.convolve(white_r, k_wash, mode="same") * 0.22
        swell = 0.82 + 0.18 * np.sin(2.0 * np.pi * 0.22 * t)
        left = wash_l * swell
        right = wash_r * (0.82 + 0.18 * np.cos(2.0 * np.pi * 0.19 * t))
        # Subtle raindrop taps
        n_drops = max(6, int(dur * 7))
        drop_times = rng.uniform(0.05, dur - 0.05, size=n_drops)
        for dt in drop_times:
            i0 = int(dt * sr)
            dlen = min(int(sr * 0.025), n - i0)
            if dlen <= 4:
                continue
            tt = np.arange(dlen, dtype=np.float32) / sr
            freq = float(rng.uniform(1400.0, 3200.0))
            drop = 0.09 * np.sin(2.0 * np.pi * freq * tt) * np.exp(-160.0 * tt)
            pan = float(rng.uniform(0.15, 0.85))
            left[i0 : i0 + dlen] += drop * (1.0 - pan)
            right[i0 : i0 + dlen] += drop * pan
    elif cue == "clock_tick":
        # Warm mechanical escapement tick-tock every 0.5s + subtle wooden room tone
        room = rng.standard_normal(n).astype(np.float32)
        k_room = np.hanning(121).astype(np.float32)
        k_room /= k_room.sum()
        base = np.convolve(room, k_room, mode="same") * 0.04
        left += base
        right += np.roll(base, int(sr * 0.011))
        step = 0.5
        idx_tick = 0
        cur_t = 0.18
        while cur_t < dur - 0.05:
            i0 = int(cur_t * sr)
            tlen = min(int(sr * 0.045), n - i0)
            if tlen > 8:
                tt = np.arange(tlen, dtype=np.float32) / sr
                is_tick = (idx_tick % 2 == 0)
                f_main = 2150.0 if is_tick else 1680.0
                f_body = 520.0 if is_tick else 430.0
                click = (
                    0.28 * np.sin(2.0 * np.pi * f_main * tt) * np.exp(-190.0 * tt)
                    + 0.16 * np.sin(2.0 * np.pi * f_body * tt) * np.exp(-95.0 * tt)
                )
                left[i0 : i0 + tlen] += click * (0.58 if is_tick else 0.45)
                right[i0 : i0 + tlen] += click * (0.45 if is_tick else 0.58)
            idx_tick += 1
            cur_t += step
    elif cue == "gala_crowd":
        # Warm distant ballroom murmur + occasional soft crystal glass clink
        w_l = rng.standard_normal(n).astype(np.float32)
        w_r = rng.standard_normal(n).astype(np.float32)
        k_mur = np.hanning(95).astype(np.float32)
        k_mur /= k_mur.sum()
        mur_l = np.convolve(w_l, k_mur, mode="same")
        mur_r = np.convolve(w_r, k_mur, mode="same")
        # Modulate with overlapping speech-like cadence
        mod_l = 0.65 + 0.35 * np.sin(2.0 * np.pi * 0.7 * t) * np.cos(2.0 * np.pi * 1.9 * t)
        mod_r = 0.65 + 0.35 * np.cos(2.0 * np.pi * 0.6 * t) * np.sin(2.0 * np.pi * 1.6 * t)
        left = mur_l * mod_l * 0.34
        right = mur_r * mod_r * 0.34
        # Subtle distant crystal clinks
        for ct in np.linspace(0.7, max(0.9, dur - 0.6), max(1, int(dur // 2.8))):
            i0 = int(ct * sr)
            clen = min(int(sr * 0.18), n - i0)
            if clen > 10:
                tt = np.arange(clen, dtype=np.float32) / sr
                clink = 0.055 * (np.sin(2.0 * np.pi * 3120.0 * tt) + 0.5 * np.sin(2.0 * np.pi * 4680.0 * tt)) * np.exp(-26.0 * tt)
                left[i0 : i0 + clen] += clink * 0.6
                right[i0 : i0 + clen] += clink * 0.4
    elif cue == "wind":
        # Slow sweeping night wind gusts
        w_l = rng.standard_normal(n).astype(np.float32)
        w_r = rng.standard_normal(n).astype(np.float32)
        k_wind = np.hanning(141).astype(np.float32)
        k_wind /= k_wind.sum()
        gust_l = 0.45 + 0.55 * (0.5 + 0.5 * np.sin(2.0 * np.pi * 0.18 * t))
        gust_r = 0.45 + 0.55 * (0.5 + 0.5 * np.sin(2.0 * np.pi * 0.15 * t + 1.1))
        whistle = 0.028 * np.sin(2.0 * np.pi * (340.0 + 55.0 * np.sin(2.0 * np.pi * 0.21 * t)) * t) * gust_l
        left = np.convolve(w_l, k_wind, mode="same") * gust_l * 0.42 + whistle
        right = np.convolve(w_r, k_wind, mode="same") * gust_r * 0.42 + np.roll(whistle, int(sr * 0.02))
    elif cue == "fireplace":
        # Warm low hearth rumble + soft organic wood crackles
        w_l = rng.standard_normal(n).astype(np.float32)
        k_rum = np.hanning(161).astype(np.float32)
        k_rum /= k_rum.sum()
        rumble = np.convolve(w_l, k_rum, mode="same") * 0.28
        left = rumble.copy()
        right = np.roll(rumble, int(sr * 0.012))
        n_pops = max(5, int(dur * 5))
        for pt in rng.uniform(0.08, dur - 0.05, size=n_pops):
            i0 = int(pt * sr)
            plen = min(int(sr * 0.016), n - i0)
            if plen > 4:
                tt = np.arange(plen, dtype=np.float32) / sr
                pop = rng.standard_normal(plen).astype(np.float32) * 0.22 * np.exp(-240.0 * tt)
                pan = float(rng.uniform(0.25, 0.75))
                left[i0 : i0 + plen] += pop * (1.0 - pan)
                right[i0 : i0 + plen] += pop * pan
    elif cue == "night_crickets":
        # Gentle night air + rhythmic soft stereo cricket chirps
        air = rng.standard_normal(n).astype(np.float32)
        k_air = np.hanning(121).astype(np.float32)
        k_air /= k_air.sum()
        base = np.convolve(air, k_air, mode="same") * 0.05
        left += base
        right += np.roll(base, int(sr * 0.015))
        chirp_env = np.maximum(0.0, np.sin(2.0 * np.pi * 1.4 * t)) ** 6 * (0.5 + 0.5 * np.sin(2.0 * np.pi * 18.0 * t))
        chirp_l = 0.065 * chirp_env * np.sin(2.0 * np.pi * 4350.0 * t)
        chirp_r = 0.055 * np.roll(chirp_env, int(sr * 0.35)) * np.sin(2.0 * np.pi * 4520.0 * t)
        left += chirp_l
        right += chirp_r

    fade = min(int(sr * 0.35), n // 4)
    if fade > 0:
        left[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
        right[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
        left[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        right[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)

    peak = max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)
    left = (left / peak) * 0.42
    right = (right / peak) * 0.42
    return _write_stereo_wav(out_path, left, right, sr)


def generate_scene_ambient_audio(
    out_path: Path,
    duration_sec: float,
    ambient_audio: AmbientAudio = "auto",
    ambient_vfx: AmbientVfx = "none",
    dialogue: str = "",
    chapter_marker: str = "",
    image_filename: str = "",
) -> Path | None:
    """Resolve and synthesize a scene-aware ambient audio bed WAV, or None if silent."""
    resolved = resolve_ambient_audio(
        ambient_audio=ambient_audio,
        ambient_vfx=ambient_vfx,
        dialogue=dialogue,
        chapter_marker=chapter_marker,
        image_filename=image_filename,
    )
    return generate_ambient_audio_bed(resolved, out_path, duration_sec=duration_sec)
