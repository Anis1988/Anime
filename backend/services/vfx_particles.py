"""
Procedural animated anime particle overlays (floating fire embers, falling rain,
drifting sakura petals, falling snow, pulsing manga speed lines).
Generates seamless 3-second loopable overlays cached in backend/storage/vfx_cache/
so each effect is built once and composited at full speed via FFmpeg screen blend.
"""
from __future__ import annotations

import math
import subprocess
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from models import AmbientVfx

VFX_CACHE_DIR = Path(__file__).resolve().parent.parent / "storage" / "vfx_cache"


def get_or_build_ambient_overlay(
    ambient_vfx: AmbientVfx,
    width: int,
    height: int,
    fps: int = 24,
) -> Optional[Path]:
    """Return a cached seamless 3-second black-background particle loop MP4 for screen blending."""
    if ambient_vfx == "none":
        return None

    VFX_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    # Render particles at half-res (fast generation & smooth soft glow) and scale in FFmpeg
    pw = max(320, (width // 2) // 2 * 2)
    ph = max(320, (height // 2) // 2 * 2)
    cache_path = VFX_CACHE_DIR / f"{ambient_vfx}_{pw}x{ph}_{fps}fps.mp4"
    if cache_path.exists() and cache_path.stat().st_size > 2048:
        return cache_path

    dur_sec = 3.0
    n_frames = int(round(dur_sec * fps))
    rng = np.random.default_rng(1337)

    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{pw}x{ph}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        str(cache_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    if ambient_vfx == "embers":
        count = 65
        xs = rng.uniform(0, pw, count)
        ys = rng.uniform(0, ph, count)
        speeds_y = rng.uniform(ph * 0.25, ph * 0.7, count)
        drifts = rng.uniform(-35, 35, count)
        radii = rng.integers(2, 6, count)
        phases = rng.uniform(0, 2 * math.pi, count)
        for fi in range(n_frames):
            t = fi / float(n_frames)
            frame = np.zeros((ph, pw, 3), dtype=np.uint8)
            for i in range(count):
                cy = int((ys[i] - speeds_y[i] * t * dur_sec) % ph)
                cx = int((xs[i] + math.sin(2 * math.pi * t + phases[i]) * drifts[i]) % pw)
                glow = 0.65 + 0.35 * math.sin(4 * math.pi * t + phases[i])
                color = (
                    int(30 * glow),
                    int(135 * glow),
                    int(255 * glow),
                )  # BGR fiery orange-gold
                cv2.circle(frame, (cx, cy), int(radii[i] + 2), (10, 45, 110), -1, cv2.LINE_AA)
                cv2.circle(frame, (cx, cy), int(radii[i]), color, -1, cv2.LINE_AA)
            frame = cv2.GaussianBlur(frame, (5, 5), 0)
            proc.stdin.write(frame.tobytes())

    elif ambient_vfx == "rain":
        count = 110
        xs = rng.uniform(0, pw, count)
        ys = rng.uniform(0, ph, count)
        lengths = rng.integers(18, 42, count)
        speeds = rng.uniform(ph * 1.1, ph * 1.9, count)
        for fi in range(n_frames):
            t = fi / float(n_frames)
            frame = np.zeros((ph, pw, 3), dtype=np.uint8)
            for i in range(count):
                y0 = int((ys[i] + speeds[i] * t * dur_sec) % ph)
                x0 = int((xs[i] - speeds[i] * 0.14 * t * dur_sec) % pw)
                x1 = x0 - int(lengths[i] * 0.16)
                y1 = y0 + int(lengths[i])
                cv2.line(frame, (x0, y0), (x1, y1), (200, 185, 165), 1, cv2.LINE_AA)
            proc.stdin.write(frame.tobytes())

    elif ambient_vfx == "sakura":
        count = 45
        xs = rng.uniform(0, pw, count)
        ys = rng.uniform(0, ph, count)
        speeds_y = rng.uniform(ph * 0.22, ph * 0.55, count)
        speeds_x = rng.uniform(pw * 0.12, pw * 0.35, count)
        sizes = rng.integers(4, 9, count)
        phases = rng.uniform(0, 2 * math.pi, count)
        for fi in range(n_frames):
            t = fi / float(n_frames)
            frame = np.zeros((ph, pw, 3), dtype=np.uint8)
            for i in range(count):
                cy = int((ys[i] + speeds_y[i] * t * dur_sec) % ph)
                cx = int((xs[i] + speeds_x[i] * t * dur_sec + math.sin(2 * math.pi * t + phases[i]) * 26) % pw)
                ang = (t * 360.0 + phases[i] * 50.0) % 360.0
                cv2.ellipse(
                    frame,
                    (cx, cy),
                    (int(sizes[i]), max(2, int(sizes[i] * 0.55))),
                    ang,
                    0,
                    360,
                    (195, 155, 255),  # BGR sakura pink
                    -1,
                    cv2.LINE_AA,
                )
            frame = cv2.GaussianBlur(frame, (3, 3), 0)
            proc.stdin.write(frame.tobytes())

    elif ambient_vfx == "snow":
        count = 85
        xs = rng.uniform(0, pw, count)
        ys = rng.uniform(0, ph, count)
        speeds_y = rng.uniform(ph * 0.18, ph * 0.45, count)
        radii = rng.integers(2, 5, count)
        phases = rng.uniform(0, 2 * math.pi, count)
        for fi in range(n_frames):
            t = fi / float(n_frames)
            frame = np.zeros((ph, pw, 3), dtype=np.uint8)
            for i in range(count):
                cy = int((ys[i] + speeds_y[i] * t * dur_sec) % ph)
                cx = int((xs[i] + math.sin(2 * math.pi * t + phases[i]) * 22) % pw)
                cv2.circle(frame, (cx, cy), int(radii[i]), (215, 220, 230), -1, cv2.LINE_AA)
            frame = cv2.GaussianBlur(frame, (5, 5), 0)
            proc.stdin.write(frame.tobytes())

    elif ambient_vfx == "speed_pulse":
        cx, cy = pw // 2, ph // 2
        outer_r = int(math.hypot(pw, ph) * 0.65)
        inner_r = int(min(pw, ph) * 0.34)
        for fi in range(n_frames):
            frame = np.zeros((ph, pw, 3), dtype=np.uint8)
            angle_offset = (fi * 7) % 360
            for deg in range(0, 360, 5):
                rad = math.radians(deg + angle_offset)
                jitter = ((deg * 13 + fi * 29) % 45)
                x1 = int(cx + math.cos(rad) * (inner_r + jitter))
                y1 = int(cy + math.sin(rad) * (inner_r + jitter))
                x2 = int(cx + math.cos(rad) * outer_r)
                y2 = int(cy + math.sin(rad) * outer_r)
                bright = 150 if (deg + fi) % 2 == 0 else 95
                cv2.line(frame, (x1, y1), (x2, y2), (bright, bright, min(255, bright + 20)), 1, cv2.LINE_AA)
            proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    _, stderr = proc.communicate()
    if proc.returncode != 0 or not cache_path.exists():
        cache_path.unlink(missing_ok=True)
        raise RuntimeError(f"Failed to build ambient VFX {ambient_vfx}: {stderr.decode(errors='ignore')[-300:]}")
    return cache_path
