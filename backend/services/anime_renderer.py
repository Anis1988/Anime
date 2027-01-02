from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import textwrap
import wave
from pathlib import Path
from typing import Any, Callable, Optional

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from models import (
    AmbientVfx,
    AnimeStyle,
    BgmMood,
    CameraMove,
    Episode,
    Shot,
    SubtitleStyle,
    VfxOverlay,
    VoicePresetId,
)
from services.ocr_engine import strip_scene_headers_from_text
from services.parallax_25d import split_foreground_background_25d
from services.sound_fx import generate_scene_ambient_audio, generate_scene_sfx
from services.vfx_particles import get_or_build_ambient_overlay
from services.voice_engine import (
    build_subtitles,
    detect_scene_mood,
    extract_line_emotion,
    get_emotion_pause_sec,
    parse_dialogue_turns_detailed,
    probe_audio_duration,
    strip_voice_tags_for_display,
    synthesize_sync,
)
from services.voice_guardian import audit_and_enforce_episode_voices

_AAC_ENCODER_CACHE: Optional[str] = None
_HW_VIDEO_ENCODER_CACHE: Optional[bool] = None

SHOT_CACHE_DIR = Path(__file__).resolve().parent.parent / "storage" / "shot_cache"
SHOT_CACHE_VERSION = "v5_ambient_focus"


def _ffmpeg_encoders_output() -> str:
    try:
        res = subprocess.run(
            ["ffmpeg", "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            check=False,
        )
        return res.stdout or ""
    except OSError:
        return ""


def _select_aac_encoder() -> str:
    """Prefer macOS Apple AudioToolbox AAC (aac_at) for broadcast-grade YouTube audio."""
    global _AAC_ENCODER_CACHE
    if _AAC_ENCODER_CACHE is not None:
        return _AAC_ENCODER_CACHE
    _AAC_ENCODER_CACHE = "aac_at" if "aac_at" in _ffmpeg_encoders_output() else "aac"
    return _AAC_ENCODER_CACHE


def _has_videotoolbox() -> bool:
    """Detect Apple Silicon / macOS VideoToolbox hardware H.264 acceleration."""
    global _HW_VIDEO_ENCODER_CACHE
    if _HW_VIDEO_ENCODER_CACHE is not None:
        return _HW_VIDEO_ENCODER_CACHE
    _HW_VIDEO_ENCODER_CACHE = "h264_videotoolbox" in _ffmpeg_encoders_output()
    return _HW_VIDEO_ENCODER_CACHE


def _video_encode_args(
    use_hw_accel: bool,
    target_w: int,
    fast_preview: bool = False,
) -> list[list[str]]:
    """
    Return ordered candidate FFmpeg video encoder arg lists.
    Tries Apple Silicon `h264_videotoolbox` first when enabled and available,
    falling back seamlessly to software `libx264`.
    """
    sw_args = (
        ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "21", "-pix_fmt", "yuv420p"]
        if fast_preview
        else ["-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p"]
    )
    if use_hw_accel and _has_videotoolbox():
        # Quality-targeted VBR prevents dark-scene banding and encodes faster on Apple Silicon
        qv = "68" if target_w >= 3000 else ("58" if fast_preview else "64")
        hw_args = [
            "-c:v",
            "h264_videotoolbox",
            "-q:v",
            qv,
            "-allow_sw",
            "1",
            "-pix_fmt",
            "yuv420p",
        ]
        return [hw_args, sw_args]
    return [sw_args]


def _run_ffmpeg_with_video_fallback(
    base_cmd: list[str],
    tail_args: list[str],
    out_path: Path,
    use_hw_accel: bool,
    target_w: int,
    fast_preview: bool = False,
) -> None:
    """Execute an FFmpeg command, falling back from VideoToolbox to libx264 if needed."""
    last_err = ""
    for v_args in _video_encode_args(use_hw_accel, target_w, fast_preview=fast_preview):
        cmd = [*base_cmd, *v_args, *tail_args, str(out_path)]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0 and out_path.exists() and out_path.stat().st_size > 1024:
            return
        last_err = res.stderr[-500:]
        out_path.unlink(missing_ok=True)
    raise RuntimeError(f"FFmpeg video encode failed: {last_err}")


def _run_ffmpeg_piped_with_video_fallback(
    base_cmd: list[str],
    tail_args: list[str],
    out_path: Path,
    frame_producer: Callable[[], Any],
    use_hw_accel: bool,
    target_w: int,
    fast_preview: bool = False,
) -> None:
    """Stream raw BGR24 frames into FFmpeg stdin with VideoToolbox -> libx264 fallback."""
    last_err = ""
    for v_args in _video_encode_args(use_hw_accel, target_w, fast_preview=fast_preview):
        cmd = [*base_cmd, *v_args, *tail_args, str(out_path)]
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        assert proc.stdin is not None
        try:
            for frame_bytes in frame_producer():
                try:
                    proc.stdin.write(frame_bytes)
                except BrokenPipeError:
                    break
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass
        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        if proc.stderr:
            proc.stderr.close()
        rc = proc.wait()
        if rc == 0 and out_path.exists() and out_path.stat().st_size > 1024:
            return
        last_err = stderr_bytes.decode("utf-8", errors="replace")[-500:]
        out_path.unlink(missing_ok=True)
    raise RuntimeError(f"FFmpeg piped video encode failed: {last_err}")


def get_target_dimensions(episode: Episode) -> tuple[int, int]:
    if episode.aspect_ratio == "9:16":
        return (2160, 3840) if episode.resolution == "4k" else (1080, 1920)
    return (3840, 2160) if episode.resolution == "4k" else (1920, 1080)


def apply_2d_anime_style(img: np.ndarray, style: AnimeStyle) -> np.ndarray:
    """
    Apply 2D anime cel-shading, crisp ink line-art reinforcement,
    and anime palette color grading to a manhwa panel.
    """
    if style == "original":
        return img

    # Edge-preserving bilateral cel-shading pass
    smooth = cv2.bilateralFilter(img, d=7, sigmaColor=55, sigmaSpace=55)
    smooth = cv2.bilateralFilter(smooth, d=5, sigmaColor=35, sigmaSpace=35)

    # Crisp anime ink outline mask
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray_blur = cv2.medianBlur(gray, 5)
    edges = cv2.adaptiveThreshold(
        gray_blur,
        255,
        cv2.ADAPTIVE_THRESH_MEAN_C,
        cv2.THRESH_BINARY,
        9,
        6,
    )
    edges_bgr = cv2.cvtColor(edges, cv2.COLOR_GRAY2BGR)
    cel = cv2.bitwise_and(smooth, edges_bgr)
    blended = cv2.addWeighted(smooth, 0.72, cel, 0.28, 0)

    hsv = cv2.cvtColor(blended, cv2.COLOR_BGR2HSV).astype(np.float32)

    if style == "shonen_vibrant":
        hsv[:, :, 1] = np.clip(hsv[:, :, 1] * 1.28, 0, 255)
        hsv[:, :, 2] = np.clip(hsv[:, :, 2] * 1.06, 0, 255)
        out = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
        out = cv2.convertScaleAbs(out, alpha=1.08, beta=4)
    elif style == "dark_seinen":
        hsv[:, :, 1] = np.clip(hsv[:, :, 1] * 0.78, 0, 255)
        hsv[:, :, 2] = np.clip(hsv[:, :, 2] * 0.90, 0, 255)
        out = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
        out[:, :, 0] = np.clip(out[:, :, 0].astype(np.int16) + 12, 0, 255).astype(np.uint8)
        out = cv2.convertScaleAbs(out, alpha=1.18, beta=-10)
    elif style == "ghibli_warm":
        hsv[:, :, 1] = np.clip(hsv[:, :, 1] * 1.12, 0, 255)
        out = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
        out[:, :, 2] = np.clip(out[:, :, 2].astype(np.int16) + 14, 0, 255).astype(np.uint8)
        out[:, :, 1] = np.clip(out[:, :, 1].astype(np.int16) + 6, 0, 255).astype(np.uint8)
    elif style == "cyberpunk_neon":
        hsv[:, :, 1] = np.clip(hsv[:, :, 1] * 1.38, 0, 255)
        out = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
        out[:, :, 0] = np.clip(out[:, :, 0].astype(np.int16) + 18, 0, 255).astype(np.uint8)
        out[:, :, 2] = np.clip(out[:, :, 2].astype(np.int16) + 10, 0, 255).astype(np.uint8)
        out = cv2.convertScaleAbs(out, alpha=1.14, beta=-6)
    else:
        out = blended

    # Subtle unsharp mask recovers razor-sharp ink lines & speech-bubble text at 4K
    soft = cv2.GaussianBlur(out, (0, 0), 1.2)
    return cv2.addWeighted(out, 1.22, soft, -0.22, 0)


def apply_vfx_overlay(canvas: np.ndarray, vfx: VfxOverlay) -> np.ndarray:
    """Apply stylized 2D anime visual overlays onto a framed canvas."""
    h, w = canvas.shape[:2]

    if vfx == "speed_lines":
        overlay = canvas.copy()
        cx, cy = w // 2, h // 2
        outer_r = int(math.hypot(w, h) * 0.6)
        inner_r = int(min(w, h) * 0.34)
        for deg in range(0, 360, 4):
            rad = math.radians(deg)
            jitter = (deg * 17) % 55
            x1 = int(cx + math.cos(rad) * (inner_r + jitter))
            y1 = int(cy + math.sin(rad) * (inner_r + jitter))
            x2 = int(cx + math.cos(rad) * outer_r)
            y2 = int(cy + math.sin(rad) * outer_r)
            thickness = 2 if deg % 8 == 0 else 1
            cv2.line(overlay, (x1, y1), (x2, y2), (245, 245, 255), thickness, cv2.LINE_AA)
        return cv2.addWeighted(canvas, 0.72, overlay, 0.28, 0)

    if vfx == "vignette":
        y_idx, x_idx = np.ogrid[:h, :w]
        norm_x = (x_idx - w / 2.0) / (w / 2.0)
        norm_y = (y_idx - h / 2.0) / (h / 2.0)
        dist = np.sqrt(norm_x**2 + norm_y**2)
        mask = np.clip(1.15 - 0.55 * (dist**2), 0.35, 1.0).astype(np.float32)
        return np.clip(canvas.astype(np.float32) * mask[:, :, None], 0, 255).astype(np.uint8)

    if vfx == "letterbox":
        out = canvas.copy()
        bar_h = int(h * 0.11)
        out[:bar_h, :] = (10, 10, 14)
        out[h - bar_h :, :] = (10, 10, 14)
        return out

    return canvas


def prepare_styled_frame(
    panel_path: Path,
    out_path: Optional[Path],
    target_w: int,
    target_h: int,
    style: AnimeStyle,
    vfx: VfxOverlay,
    write_to_disk: bool = True,
) -> tuple[Optional[Path], np.ndarray]:
    """
    Create an oversampled canvas (1.25x target resolution) with a blurred
    ambient anime backdrop + sharp centered/fitted 2D-styled panel so camera
    moves never show black borders. Skips PNG disk write when `write_to_disk=False`.
    """
    img = cv2.imread(str(panel_path))
    if img is None:
        raise ValueError(f"Missing panel image: {panel_path}")

    styled = apply_2d_anime_style(img, style)

    cw, ch = int(target_w * 1.25), int(target_h * 1.25)

    bg = cv2.resize(styled, (cw, ch), interpolation=cv2.INTER_AREA)
    bg = cv2.GaussianBlur(bg, (65, 65), 0)
    bg = cv2.convertScaleAbs(bg, alpha=0.45, beta=0)

    ih, iw = styled.shape[:2]
    scale = min(cw / iw, ch / ih)
    nw, nh = max(2, int(iw * scale)), max(2, int(ih * scale))
    fg = cv2.resize(styled, (nw, nh), interpolation=cv2.INTER_LANCZOS4)

    x_off = (cw - nw) // 2
    y_off = (ch - nh) // 2
    bg[y_off : y_off + nh, x_off : x_off + nw] = fg

    final_frame = apply_vfx_overlay(bg, vfx)
    if write_to_disk and out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out_path), final_frame)
        return out_path, final_frame
    return None, final_frame


def _detect_speaker_focus_anchors(
    styled_bgr: np.ndarray,
    num_turns: int,
) -> list[tuple[float, float]]:
    """
    Locate normalized (cx, cy) focus points for speech bubbles / speakers in natural
    reading order (top-to-bottom, left-to-right). Falls back cleanly to balanced
    left/right character framing when fewer bubbles than turns are detected.
    """
    if num_turns <= 1:
        return [(0.5, 0.48)]

    h, w = styled_bgr.shape[:2]
    small_w = 320
    small_h = max(120, int(round(h * (small_w / float(max(w, 1))))))
    small = cv2.resize(styled_bgr, (small_w, small_h), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)

    _, thresh = cv2.threshold(gray, 218, 255, cv2.THRESH_BINARY)
    contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    frame_area = float(small_w * small_h)
    bubbles: list[tuple[float, float, float]] = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < frame_area * 0.006 or area > frame_area * 0.22:
            continue
        bx, by, bw, bh = cv2.boundingRect(cnt)
        aspect = bw / float(max(bh, 1))
        if aspect < 0.45 or aspect > 4.2:
            continue
        cx = (bx + bw * 0.5) / float(small_w)
        cy = (by + bh * 0.5) / float(small_h)
        if cy < 0.12 or cy > 0.88 or cx < 0.10 or cx > 0.90:
            continue
        bubbles.append((cx, cy, area))

    bubbles.sort(key=lambda b: (int(b[1] / 0.18), b[0]))

    anchors: list[tuple[float, float]] = []
    for cx, cy, _ in bubbles[:num_turns]:
        anchors.append((max(0.22, min(0.78, cx)), max(0.24, min(0.76, cy))))

    defaults = [(0.30, 0.46), (0.70, 0.46), (0.34, 0.52), (0.66, 0.52)]
    while len(anchors) < num_turns:
        anchors.append(defaults[len(anchors) % len(defaults)])
    return anchors


def _compute_speaker_focus_schedule(
    shot: Shot,
    speech_duration: float,
    effective_duration: float,
    styled_bgr: np.ndarray,
    enabled: bool = True,
) -> list[tuple[float, float, float, float]]:
    """
    Build timed active-speaker focus windows `[(t_start, t_end, fx, fy), ...]`
    for multi-speaker panels so the camera and soft spotlight follow whoever is
    currently talking. Returns an empty list for single-speaker panels or when disabled.
    """
    if not enabled or not shot.dialogue.strip():
        return []
    turns = parse_dialogue_turns_detailed(
        shot.dialogue, shot.voice_preset, default_speaker=shot.speaker_name
    )
    if len(turns) < 2:
        return []

    anchors = _detect_speaker_focus_anchors(styled_bgr, len(turns))
    weights: list[float] = []
    pauses: list[float] = []
    for _, _, body in turns:
        emo, clean = extract_line_emotion(body)
        weights.append(float(max(6, len(clean.strip()))))
        pauses.append(get_emotion_pause_sec(emo))

    total_pauses = sum(pauses[:-1]) if len(pauses) > 1 else 0.0
    spoken_budget = max(0.6, speech_duration - total_pauses)
    total_w = sum(weights) or 1.0

    schedule: list[tuple[float, float, float, float]] = []
    cur = 0.0
    for idx, w_val in enumerate(weights):
        turn_dur = spoken_budget * (w_val / total_w)
        t_end = effective_duration if idx == len(weights) - 1 else (cur + turn_dur + pauses[idx])
        fx, fy = anchors[idx]
        schedule.append((cur, min(effective_duration, t_end), fx, fy))
        cur = t_end
    return schedule


def _sample_focus_at_time(
    schedule: list[tuple[float, float, float, float]],
    t_sec: float,
) -> tuple[float, float]:
    """Smoothly interpolate active speaker focus `(fx, fy)` with a 0.35s cosine glide."""
    if not schedule:
        return 0.5, 0.5
    blend_sec = 0.35
    for idx, (t0, t1, fx, fy) in enumerate(schedule):
        if t_sec <= t1 or idx == len(schedule) - 1:
            if idx > 0 and (t_sec - t0) < blend_sec:
                prev_fx, prev_fy = schedule[idx - 1][2], schedule[idx - 1][3]
                alpha = max(0.0, min(1.0, (t_sec - t0) / blend_sec))
                ease = 0.5 - 0.5 * math.cos(math.pi * alpha)
                return (
                    prev_fx + (fx - prev_fx) * ease,
                    prev_fy + (fy - prev_fy) * ease,
                )
            return fx, fy
    return schedule[-1][2], schedule[-1][3]


def _apply_speaker_spotlight(
    frame_bgr: np.ndarray,
    fx: float,
    fy: float,
    grid_x: np.ndarray,
    grid_y: np.ndarray,
) -> np.ndarray:
    """
    Apply a subtle, broadcast-clean radial spotlight centered on the active speaker
    and speech bubble: keeps the active region at 100% crispness while gently
    dimming the far inactive side by ~18% (fast low-res mask upscaled via C++).
    """
    dx = (grid_x - fx) / 0.58
    dy = (grid_y - fy) / 0.68
    dist2 = dx * dx + dy * dy
    small_mask = np.clip(1.0 - 0.18 * np.minimum(dist2, 1.0), 0.82, 1.0).astype(np.float32)
    h, w = frame_bgr.shape[:2]
    mask = cv2.resize(small_mask, (w, h), interpolation=cv2.INTER_LINEAR)
    out = np.empty_like(frame_bgr)
    cv2.multiply(
        frame_bgr,
        cv2.merge([mask, mask, mask]),
        dst=out,
        dtype=cv2.CV_8U,
    )
    return out


def _iter_fast_camera_frames(
    styled_bgr: np.ndarray,
    move: CameraMove,
    frames: int,
    target_w: int,
    target_h: int,
    fps: int = 24,
    focus_schedule: Optional[list[tuple[float, float, float, float]]] = None,
):
    """
    Fast SIMD/NEON OpenCV camera motion generator replacing slow CPU FFmpeg zoompan:
    - Constant-zoom moves (`static`, `pan_*`, `vertical_reveal`, `webtoon_pan_down`,
      `action_shake`) pre-scale ONCE and emit zero-resize NumPy slices.
    - Zooming moves (`push_in`, `pull_out`, `dramatic_zoom`, `punch_zoom_shake`)
      crop and resize with OpenCV's multi-threaded C++ INTER_LINEAR.
    - When `focus_schedule` has 2+ speaker turns, smoothly biases framing and
      applies a subtle radial spotlight onto the active speaker / speech bubble.
    """
    ch, cw = styled_bgr.shape[:2]
    f = max(frames, 1)
    use_focus = bool(focus_schedule and len(focus_schedule) >= 2)
    if use_focus:
        gy, gx = np.mgrid[0:90, 0:160].astype(np.float32)
        grid_x = gx / 159.0
        grid_y = gy / 89.0
    else:
        grid_x = grid_y = None

    # Zero-resize fast path for constant-zoom moves
    const_zoom_map: dict[str, float] = {
        "static": 1.02,
        "pan_left": 1.16,
        "pan_right": 1.16,
        "vertical_reveal": 1.18,
        "webtoon_pan_down": 1.30,
        "action_shake": 1.12,
    }
    if move in const_zoom_map:
        z_val = max(const_zoom_map[move], 1.08) if use_focus else const_zoom_map[move]
        sw = max(target_w, int(round(target_w * z_val)))
        sh = max(target_h, int(round(target_h * z_val)))
        interp = cv2.INTER_AREA if (sw < cw and sh < ch) else cv2.INTER_LINEAR
        scaled = cv2.resize(styled_bgr, (sw, sh), interpolation=interp)
        max_x = max(0, sw - target_w)
        max_y = max(0, sh - target_h)

        if move == "static" and not use_focus:
            x0 = max_x // 2
            y0 = max_y // 2
            frame_bytes = np.ascontiguousarray(scaled[y0 : y0 + target_h, x0 : x0 + target_w]).tobytes()
            for _ in range(f):
                yield frame_bytes
            return

        for on in range(f):
            t = on / float(f)
            if move == "static":
                x0 = max_x // 2
                y0 = max_y // 2
            elif move == "pan_left":
                x0 = int(round(max_x * (1.0 - t)))
                y0 = max_y // 2
            elif move == "pan_right":
                x0 = int(round(max_x * t))
                y0 = max_y // 2
            elif move in ("vertical_reveal", "webtoon_pan_down"):
                x0 = max_x // 2
                y0 = int(round(max_y * t))
            else:  # action_shake
                scale_amp = target_w / 1920.0
                dx = int(round(10.0 * scale_amp * math.sin(on * 1.9)))
                dy = int(round(8.0 * scale_amp * math.cos(on * 2.3)))
                x0 = max(0, min(max_x, (max_x // 2) + dx))
                y0 = max(0, min(max_y, (max_y // 2) + dy))

            fx, fy = 0.5, 0.5
            if use_focus and focus_schedule is not None:
                fx, fy = _sample_focus_at_time(focus_schedule, on / float(max(fps, 1)))
                x0 += int(round((fx - 0.5) * max_x * 0.75))
                y0 += int(round((fy - 0.5) * max_y * 0.45))

            x0 = max(0, min(max_x, x0))
            y0 = max(0, min(max_y, y0))
            frame = np.ascontiguousarray(scaled[y0 : y0 + target_h, x0 : x0 + target_w])
            if use_focus and grid_x is not None and grid_y is not None:
                frame = _apply_speaker_spotlight(frame, fx, fy, grid_x, grid_y)
            yield frame.tobytes()
        return

    # Dynamic zoom moves: crop exact sub-window + SIMD OpenCV resize
    for on in range(f):
        t = on / float(f)
        dx = 0.0
        dy = 0.0
        if move == "push_in":
            z = min(1.0 + 0.18 * t, 1.22)
        elif move == "pull_out":
            z = max(1.20 - 0.18 * t, 1.0)
        elif move == "dramatic_zoom":
            z = min(1.0 + 0.30 * (t ** 0.65), 1.35)
        elif move == "punch_zoom_shake":
            z = min(1.0 + 0.32 * (t ** 0.45), 1.36)
            decay = math.exp(-on / 12.0)
            dx = 14.0 * (cw / 1920.0) * math.sin(on * 2.5) * decay
            dy = 10.0 * (ch / 1080.0) * math.cos(on * 2.8) * decay
        else:
            z = 1.02

        if use_focus:
            z = max(z, 1.06)

        crop_w = max(2, min(cw, int(round(cw / z))))
        crop_h = max(2, min(ch, int(round(ch / z))))
        focus_bias_x = 0.0
        focus_bias_y = 0.0
        fx, fy = 0.5, 0.5
        if use_focus and focus_schedule is not None:
            fx, fy = _sample_focus_at_time(focus_schedule, on / float(max(fps, 1)))
            focus_bias_x = (fx - 0.5) * (cw - crop_w) * 0.70
            focus_bias_y = (fy - 0.5) * (ch - crop_h) * 0.45

        x0 = int(round((cw - crop_w) / 2.0 + dx + focus_bias_x))
        y0 = int(round((ch - crop_h) / 2.0 + dy + focus_bias_y))
        x0 = max(0, min(cw - crop_w, x0))
        y0 = max(0, min(ch - crop_h, y0))
        crop = styled_bgr[y0 : y0 + crop_h, x0 : x0 + crop_w]
        frame = cv2.resize(crop, (target_w, target_h), interpolation=cv2.INTER_LINEAR)
        if use_focus and grid_x is not None and grid_y is not None:
            frame = _apply_speaker_spotlight(frame, fx, fy, grid_x, grid_y)
        yield frame.tobytes()


def _camera_zoompan_expr(
    move: CameraMove,
    frames: int,
    w: int,
    h: int,
    fps: int,
    depth_scale: float = 1.0,
) -> str:
    """
    Build an FFmpeg zoompan expression for the requested camera move.
    `depth_scale` (< 1.0 for background, > 1.0 for foreground) drives 2.5D parallax.
    """
    f = max(frames, 1)
    ds = max(0.35, min(depth_scale, 1.65))

    if move == "push_in":
        delta = 0.18 * ds
        z = f"min(1.0+{delta:.3f}*on/{f}\\,{1.04 + delta:.3f})"
        x = "iw/2-(iw/zoom/2)"
        y = "ih/2-(ih/zoom/2)"
    elif move == "pull_out":
        delta = 0.18 * ds
        start_z = 1.02 + delta
        z = f"max({start_z:.3f}-{delta:.3f}*on/{f}\\,1.0)"
        x = "iw/2-(iw/zoom/2)"
        y = "ih/2-(ih/zoom/2)"
    elif move == "dramatic_zoom":
        delta = 0.30 * ds
        z = f"min(1.0+{delta:.3f}*pow(on/{f}\\,0.65)\\,{1.05 + delta:.3f})"
        x = "iw/2-(iw/zoom/2)"
        y = "ih/2-(ih/zoom/2)"
    elif move == "pan_left":
        z_val = 1.08 + 0.08 * ds
        z = f"{z_val:.3f}"
        x = f"(iw-iw/zoom)*(1-on/{f})"
        y = "ih/2-(ih/zoom/2)"
    elif move == "pan_right":
        z_val = 1.08 + 0.08 * ds
        z = f"{z_val:.3f}"
        x = f"(iw-iw/zoom)*(on/{f})"
        y = "ih/2-(ih/zoom/2)"
    elif move == "vertical_reveal":
        z_val = 1.10 + 0.08 * ds
        z = f"{z_val:.3f}"
        x = "iw/2-(iw/zoom/2)"
        y = f"(ih-ih/zoom)*(on/{f})"
    elif move == "webtoon_pan_down":
        z_val = 1.16 + 0.14 * ds
        z = f"{z_val:.3f}"
        x = "iw/2-(iw/zoom/2)"
        y = f"(ih-ih/zoom)*(on/{f})"
    elif move == "action_shake":
        amp_x = 10.0 * ds
        amp_y = 8.0 * ds
        z = f"{1.06 + 0.06 * ds:.3f}"
        x = f"iw/2-(iw/zoom/2)+{amp_x:.1f}*sin(on*1.9)"
        y = f"ih/2-(ih/zoom/2)+{amp_y:.1f}*cos(on*2.3)"
    elif move == "punch_zoom_shake":
        delta = 0.32 * ds
        amp_x = 14.0 * ds
        amp_y = 10.0 * ds
        z = f"min(1.0+{delta:.3f}*pow(on/{f}\\,0.45)\\,{1.04 + delta:.3f})"
        x = f"iw/2-(iw/zoom/2)+{amp_x:.1f}*sin(on*2.5)*exp(-on/12)"
        y = f"ih/2-(ih/zoom/2)+{amp_y:.1f}*cos(on*2.8)*exp(-on/12)"
    else:  # static (gentle breathing parallax if 2.5D enabled)
        if abs(ds - 1.0) > 0.05:
            delta = 0.06 * ds
            z = f"min(1.0+{delta:.3f}*on/{f}\\,{1.02 + delta:.3f})"
        else:
            z = "1.02"
        x = "iw/2-(iw/zoom/2)"
        y = "ih/2-(ih/zoom/2)"

    return f"zoompan=z='{z}':x='{x}':y='{y}':d={f}:s={w}x{h}:fps={fps}"


def _resolve_bgm_mood(bgm_mood: BgmMood, anime_style: AnimeStyle) -> BgmMood:
    if bgm_mood != "auto":
        return bgm_mood
    if anime_style in ("dark_seinen", "cyberpunk_neon"):
        return "dark_fantasy"
    if anime_style == "ghibli_warm":
        return "emotional_piano"
    return "shonen_action"


def _generate_mood_bgm(
    bgm_mood: BgmMood,
    anime_style: AnimeStyle,
    duration_sec: float,
    out_path: Path,
) -> Optional[Path]:
    """
    Synthesize a musical, loopable 48 kHz stereo anime BGM bed matching the chosen mood:
    - `shonen_action`: rhythmic low pulse + heroic minor-pentatonic swells
    - `dark_fantasy`: moody D-minor strings + deep sub-cello progression
    - `emotional_piano`: gentle arpeggiated warm piano/bell chords
    - `none`: returns None (voices & SFX only)
    """
    mood = _resolve_bgm_mood(bgm_mood, anime_style)
    if mood == "none":
        return None

    sr = 48000
    dur = 16.0 if duration_sec >= 8.0 else max(4.0, duration_sec + 1.0)
    n_samples = int(sr * dur)
    t = np.linspace(0.0, dur, n_samples, endpoint=False, dtype=np.float32)
    left = np.zeros(n_samples, dtype=np.float32)
    right = np.zeros(n_samples, dtype=np.float32)

    if mood == "shonen_action":
        chords = [
            (82.41, 164.81, 246.94, 329.63, 392.00),
            (65.41, 130.81, 196.00, 261.63, 329.63),
            (73.42, 146.83, 220.00, 293.66, 369.99),
            (61.74, 123.47, 185.00, 246.94, 369.99),
        ]
        seg_len = n_samples // len(chords)
        for ci, notes in enumerate(chords):
            s0 = ci * seg_len
            s1 = n_samples if ci == len(chords) - 1 else (ci + 1) * seg_len
            tt = t[s0:s1] - t[s0]
            env = np.maximum(0.0, np.sin(np.pi * np.clip(tt / max(tt[-1], 0.1), 0.0, 1.0))) ** 0.35
            pulse = 0.72 + 0.28 * np.sin(2.0 * np.pi * 2.0 * tt) ** 2
            seg = np.zeros(s1 - s0, dtype=np.float32)
            for ni, f in enumerate(notes):
                amp = 0.22 / (1.0 + ni * 0.45)
                seg += amp * (np.sin(2.0 * np.pi * f * tt) + 0.25 * np.sin(4.0 * np.pi * f * tt))
            seg *= env * pulse
            left[s0:s1] += seg
            right[s0:s1] += np.roll(seg, int(sr * 0.009))
    elif mood == "emotional_piano":
        chords = [
            (130.81, 196.00, 246.94, 293.66, 329.63),
            (110.00, 164.81, 196.00, 261.63, 329.63),
            (87.31, 130.81, 174.61, 220.00, 329.63),
            (98.00, 146.83, 196.00, 246.94, 329.63),
        ]
        seg_len = n_samples // len(chords)
        for ci, notes in enumerate(chords):
            s0 = ci * seg_len
            s1 = n_samples if ci == len(chords) - 1 else (ci + 1) * seg_len
            tt = t[s0:s1] - t[s0]
            seg_l = np.zeros(s1 - s0, dtype=np.float32)
            seg_r = np.zeros(s1 - s0, dtype=np.float32)
            for ni, f in enumerate(notes):
                pad_env = np.maximum(0.0, np.sin(np.pi * np.clip(tt / max(tt[-1], 0.1), 0.0, 1.0))) ** 0.5
                tone = 0.08 * pad_env * np.sin(2.0 * np.pi * f * tt)
                seg_l += tone
                seg_r += tone
                onset = ni * 0.45
                rel_t = np.maximum(0.0, tt - onset)
                active = (tt >= onset).astype(np.float32)
                pluck = active * np.minimum(1.0, rel_t / 0.015) * np.exp(-1.35 * rel_t)
                note_sig = 0.16 * pluck * (np.sin(2.0 * np.pi * f * 2.0 * rel_t) + 0.2 * np.sin(4.0 * np.pi * f * 2.0 * rel_t))
                pan = 0.35 + 0.3 * (ni / max(len(notes) - 1, 1))
                seg_l += note_sig * (1.0 - pan)
                seg_r += note_sig * pan
            left[s0:s1] += seg_l
            right[s0:s1] += seg_r
    else:
        chords = [
            (73.42, 146.83, 220.00, 261.63, 349.23),
            (58.27, 116.54, 174.61, 233.08, 293.66),
            (49.00, 98.00, 146.83, 233.08, 293.66),
            (55.00, 110.00, 164.81, 220.00, 277.18),
        ]
        seg_len = n_samples // len(chords)
        for ci, notes in enumerate(chords):
            s0 = ci * seg_len
            s1 = n_samples if ci == len(chords) - 1 else (ci + 1) * seg_len
            tt = t[s0:s1] - t[s0]
            env = np.maximum(0.0, np.sin(np.pi * np.clip(tt / max(tt[-1], 0.1), 0.0, 1.0))) ** 0.45
            seg = np.zeros(s1 - s0, dtype=np.float32)
            for ni, f in enumerate(notes):
                lfo = 0.72 + 0.28 * np.sin(2.0 * np.pi * (0.14 + ni * 0.04) * tt + ni)
                amp = 0.20 / (1.0 + ni * 0.4)
                seg += amp * lfo * (np.sin(2.0 * np.pi * f * tt) + 0.18 * np.sin(3.0 * np.pi * f * tt))
            seg *= env
            left[s0:s1] += seg
            right[s0:s1] += np.roll(seg, int(sr * 0.015))

    fade = min(int(sr * 0.8), n_samples // 4)
    if fade > 0:
        ramp_in = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        ramp_out = np.linspace(1.0, 0.0, fade, dtype=np.float32)
        left[:fade] *= ramp_in
        right[:fade] *= ramp_in
        left[-fade:] *= ramp_out
        right[-fade:] *= ramp_out

    peak = max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-6)
    left = (left / peak) * 0.36
    right = (right / peak) * 0.36
    stereo = np.stack([left, right], axis=1)
    pcm = np.clip(stereo * 32767.0, -32768, 32767).astype(np.int16)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return out_path


def _load_subtitle_font(subtitle_style: SubtitleStyle, font_size: int) -> tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, list[str]]:
    if subtitle_style == "manga_ink":
        candidates = [
            "/System/Library/Fonts/Supplemental/Comic Sans MS Bold.ttf",
            "/System/Library/Fonts/Supplemental/ChalkboardSE.ttc",
            "/System/Library/Fonts/Supplemental/Arial Black.ttf",
        ]
    elif subtitle_style == "retro_gold":
        candidates = [
            "/System/Library/Fonts/Supplemental/Trebuchet MS Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        ]
    else:
        candidates = [
            "/System/Library/Fonts/Supplemental/Trebuchet MS Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Rounded Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        ]
    for fp in candidates:
        try:
            return ImageFont.truetype(fp, font_size), candidates
        except OSError:
            continue
    return ImageFont.load_default(), candidates


def render_subtitle_overlay_png(
    speaker: str,
    dialogue: str,
    width: int,
    height: int,
    out_path: Path,
    subtitle_style: SubtitleStyle = "manga_ink",
) -> Path:
    """
    Render a transparent, background-free RGBA PNG subtitle overlay.
    Supports manga_ink, anime_clean, and retro_gold.
    """
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    clean_dialogue = strip_voice_tags_for_display(dialogue)
    clean_dialogue = strip_scene_headers_from_text(clean_dialogue)
    if not clean_dialogue:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(out_path), format="PNG")
        return out_path

    if subtitle_style == "manga_ink":
        font_size = max(38, int(height * 0.046))
        text_fill = (255, 255, 255, 255)
        speaker_fill = (255, 214, 70, 255)
        stroke_w = max(5, int(font_size * 0.14))
        shadow_offset = max(4, int(font_size * 0.09))
        body_text = clean_dialogue.upper()
        max_chars = 32 if height > width else 50
    elif subtitle_style == "retro_gold":
        font_size = max(36, int(height * 0.044))
        text_fill = (255, 228, 94, 255)
        speaker_fill = (255, 255, 255, 255)
        stroke_w = max(4, int(font_size * 0.12))
        shadow_offset = max(3, int(font_size * 0.07))
        body_text = clean_dialogue
        max_chars = 34 if height > width else 54
    else:
        font_size = max(36, int(height * 0.044))
        text_fill = (255, 255, 255, 255)
        speaker_fill = (255, 214, 70, 255)
        stroke_w = max(4, int(font_size * 0.11))
        shadow_offset = max(3, int(font_size * 0.07))
        body_text = clean_dialogue
        max_chars = 34 if height > width else 54

    font, font_candidates = _load_subtitle_font(subtitle_style, font_size)

    speaker_label = (
        speaker.strip().upper()
        if (speaker.strip() and subtitle_style == "manga_ink")
        else speaker.strip()
    )
    lines = textwrap.wrap(body_text, width=max_chars)[:3]

    line_h = int(font_size * 1.26)
    speaker_h = int(font_size * 1.05) if speaker_label else 0
    block_h = speaker_h + len(lines) * line_h
    bottom_margin = int(height * 0.06)
    top_y = height - bottom_margin - block_h

    if speaker_label:
        sp_font_size = max(24, int(font_size * 0.72))
        try:
            sp_font = ImageFont.truetype(font_candidates[0], sp_font_size)
        except OSError:
            sp_font = font
        sp_stroke = max(3, int(stroke_w * 0.75))
        sp_bbox = draw.textbbox((0, 0), speaker_label, font=sp_font, stroke_width=sp_stroke)
        sp_w = sp_bbox[2] - sp_bbox[0]
        sp_x = (width - sp_w) // 2
        draw.text(
            (sp_x + shadow_offset // 2, top_y + shadow_offset // 2),
            speaker_label,
            fill=(0, 0, 0, 210),
            font=sp_font,
            stroke_width=sp_stroke,
            stroke_fill=(0, 0, 0, 210),
        )
        draw.text(
            (sp_x, top_y),
            speaker_label,
            fill=speaker_fill,
            font=sp_font,
            stroke_width=sp_stroke,
            stroke_fill=(0, 0, 0, 255),
        )

    for i, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font, stroke_width=stroke_w)
        lw = bbox[2] - bbox[0]
        tx = (width - lw) // 2
        ty = top_y + speaker_h + i * line_h
        draw.text(
            (tx + shadow_offset, ty + shadow_offset),
            line,
            fill=(0, 0, 0, 220),
            font=font,
            stroke_width=stroke_w,
            stroke_fill=(0, 0, 0, 220),
        )
        draw.text(
            (tx, ty),
            line,
            fill=text_fill,
            font=font,
            stroke_width=stroke_w,
            stroke_fill=(0, 0, 0, 255),
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(out_path), format="PNG")
    return out_path


def render_word_caption_overlays(
    speaker: str,
    dialogue: str,
    width: int,
    height: int,
    speech_duration: float,
    out_dir: Path,
    prefix: str,
    subtitle_style: SubtitleStyle = "manga_ink",
) -> list[tuple[Path, float, float]]:
    """
    Generate timed CapCut/YouTube-Shorts-style word-by-word karaoke pop caption
    RGBA PNG overlays in 3-word windows where the active spoken word glows gold
    and slightly pops in scale.
    Returns list of `(png_path, start_sec, end_sec)`.
    """
    clean_dialogue = strip_voice_tags_for_display(dialogue)
    clean_dialogue = strip_scene_headers_from_text(clean_dialogue)
    words = clean_dialogue.split()
    if not words:
        return []

    is_vertical = height > width
    base_font_size = max(44, int(height * (0.044 if is_vertical else 0.052)))
    pop_font_size = int(base_font_size * 1.14)
    base_font, font_candidates = _load_subtitle_font(subtitle_style, base_font_size)
    pop_font, _ = _load_subtitle_font(subtitle_style, pop_font_size)

    stroke_w = max(5, int(base_font_size * 0.14))
    shadow_offset = max(4, int(base_font_size * 0.09))
    highlight_fill = (255, 224, 64, 255)
    normal_fill = (255, 255, 255, 255)
    speaker_fill = (165, 180, 252, 255)

    # Group into 3-word windows; keep total PNG overlays <= 14 per shot for fast FFmpeg graphs
    win_size = 3
    if len(words) > 14:
        # Step through words in pairs when dialogue is long
        step = max(2, math.ceil(len(words) / 14.0))
    else:
        step = 1

    active_dur = max(0.6, speech_duration)
    # Weight each word duration slightly by character length for natural speech sync
    weights = [max(2, len(w)) for w in words]
    total_w = float(sum(weights))
    word_times: list[tuple[float, float]] = []
    cur = 0.0
    for w_len in weights:
        dur = active_dur * (w_len / total_w)
        word_times.append((cur, cur + dur))
        cur += dur

    speaker_label = speaker.strip().upper() if speaker.strip() else ""
    sp_font_size = max(24, int(base_font_size * 0.62))
    try:
        sp_font = ImageFont.truetype(font_candidates[0], sp_font_size)
    except OSError:
        sp_font = base_font

    out_dir.mkdir(parents=True, exist_ok=True)
    overlays: list[tuple[Path, float, float]] = []
    indices = list(range(0, len(words), step))

    for k, word_idx in enumerate(indices):
        win_idx = word_idx // win_size
        w_start = win_idx * win_size
        w_end = min(len(words), w_start + win_size)
        window_words = words[w_start:w_end]
        active_rel_start = word_idx - w_start
        active_rel_end = min(len(window_words) - 1, active_rel_start + step - 1)

        t_start = word_times[word_idx][0]
        next_word_idx = indices[k + 1] if k + 1 < len(indices) else len(words)
        t_end = word_times[next_word_idx - 1][1]

        img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        display_words = [
            w.upper() if subtitle_style == "manga_ink" else w for w in window_words
        ]
        gap = max(14, int(base_font_size * 0.34))

        widths: list[int] = []
        heights: list[int] = []
        for wi, dw in enumerate(display_words):
            is_hi = active_rel_start <= wi <= active_rel_end
            fnt = pop_font if is_hi else base_font
            bb = draw.textbbox((0, 0), dw, font=fnt, stroke_width=stroke_w)
            widths.append(bb[2] - bb[0])
            heights.append(bb[3] - bb[1])

        total_line_w = sum(widths) + gap * max(0, len(display_words) - 1)
        max_h = max(heights) if heights else base_font_size
        y_center = int(height * (0.76 if is_vertical else 0.84))

        if speaker_label:
            sp_stroke = max(3, int(stroke_w * 0.7))
            sp_bb = draw.textbbox((0, 0), speaker_label, font=sp_font, stroke_width=sp_stroke)
            sp_w = sp_bb[2] - sp_bb[0]
            sp_x = (width - sp_w) // 2
            sp_y = y_center - max_h // 2 - int(sp_font_size * 1.45)
            draw.text(
                (sp_x + 2, sp_y + 2),
                speaker_label,
                fill=(0, 0, 0, 210),
                font=sp_font,
                stroke_width=sp_stroke,
                stroke_fill=(0, 0, 0, 210),
            )
            draw.text(
                (sp_x, sp_y),
                speaker_label,
                fill=speaker_fill,
                font=sp_font,
                stroke_width=sp_stroke,
                stroke_fill=(0, 0, 0, 255),
            )

        x_cur = (width - total_line_w) // 2
        for wi, dw in enumerate(display_words):
            is_hi = active_rel_start <= wi <= active_rel_end
            fnt = pop_font if is_hi else base_font
            fill = highlight_fill if is_hi else normal_fill
            ty = y_center - heights[wi] // 2 - (4 if is_hi else 0)
            draw.text(
                (x_cur + shadow_offset, ty + shadow_offset),
                dw,
                fill=(0, 0, 0, 225),
                font=fnt,
                stroke_width=stroke_w,
                stroke_fill=(0, 0, 0, 225),
            )
            draw.text(
                (x_cur, ty),
                dw,
                fill=fill,
                font=fnt,
                stroke_width=stroke_w,
                stroke_fill=(0, 0, 0, 255),
            )
            x_cur += widths[wi] + gap

        png_path = out_dir / f"{prefix}_w{k:02d}.png"
        img.save(str(png_path), format="PNG")
        overlays.append((png_path, t_start, t_end))

    return overlays


def _compute_shot_cache_key(
    panel_src: Path,
    voice_path: Optional[Path],
    sfx_path: Optional[Path],
    shot: Shot,
    episode: Episode,
    target_w: int,
    target_h: int,
    effective_duration: float,
    use_xfade: bool,
    ambient_audio_path: Optional[Path] = None,
) -> str:
    h = hashlib.sha256()
    meta = {
        "v": SHOT_CACHE_VERSION,
        "w": target_w,
        "h": target_h,
        "fps": episode.fps,
        "style": episode.anime_style,
        "sub_style": episode.subtitle_style,
        "burn_sub": episode.burn_subtitles,
        "word_cap": episode.word_captions,
        "hw": episode.use_hw_accel,
        "speaker_focus": episode.speaker_focus,
        "vfx": shot.vfx,
        "ambient_vfx": shot.ambient_vfx,
        "ambient_audio": shot.ambient_audio,
        "parallax_25d": shot.parallax_25d,
        "camera_move": shot.camera_move,
        "transition": shot.transition,
        "speaker": shot.speaker_name,
        "dialogue": shot.dialogue,
        "dur": round(effective_duration, 3),
        "xfade": use_xfade,
    }
    h.update(json.dumps(meta, sort_keys=True).encode("utf-8"))
    for fp in (panel_src, voice_path, sfx_path, ambient_audio_path):
        if fp and fp.exists():
            h.update(fp.read_bytes())
        else:
            h.update(b"NONE")
    return h.hexdigest()[:24]


def _build_shot_video_filtergraph(
    shot: Shot,
    styled_frame: Optional[Path],
    styled_bgr: np.ndarray,
    work_dir: Path,
    prefix: str,
    target_w: int,
    target_h: int,
    fps: int,
    effective_duration: float,
    speech_duration: float,
    burn_subtitles: bool,
    word_captions: bool,
    subtitle_style: SubtitleStyle,
    skip_transition_fades: bool,
    cmd: list[str],
    next_idx: int,
    use_fast_pipe: bool = False,
) -> tuple[str, int, list[Path]]:
    """
    Build the video portion of the FFmpeg filtergraph for a single shot:
    - Fast OpenCV-piped 2D camera stream OR legacy zoompan OR 2.5D depth parallax
    - Optional animated ambient particle overlay (screen blend)
    - Optional static subtitle OR timed word-by-word pop captions
    Returns `(video_filter_str_producing_[vout], updated_next_idx, temp_files_to_clean)`.
    """
    temp_files: list[Path] = []
    frames = max(int(round(effective_duration * fps)), fps)
    v_steps: list[str] = []

    if shot.parallax_25d:
        bg_path = work_dir / f"{prefix}_bg25d.png"
        fg_path = work_dir / f"{prefix}_fg25d.png"
        split_foreground_background_25d(styled_bgr, bg_path, fg_path)
        temp_files.extend([bg_path, fg_path])

        bg_idx = next_idx
        fg_idx = next_idx + 1
        next_idx += 2
        cmd.extend(["-i", str(bg_path), "-i", str(fg_path)])

        bg_zp = _camera_zoompan_expr(shot.camera_move, frames, target_w, target_h, fps, depth_scale=0.60)
        fg_zp = _camera_zoompan_expr(shot.camera_move, frames, target_w, target_h, fps, depth_scale=1.35)
        v_steps.append(
            f"[{bg_idx}:v]{bg_zp},format=rgba[p_bg];"
            f"[{fg_idx}:v]split[fg_c][fg_a];"
            f"[fg_c]{fg_zp},format=rgba[p_fg_c];"
            f"[fg_a]alphaextract,{fg_zp},format=gray[p_fg_a];"
            f"[p_fg_c][p_fg_a]alphamerge[p_fg];"
            f"[p_bg][p_fg]overlay=0:0:shortest=1[v_cam]"
        )
        cur_label = "[v_cam]"
    elif use_fast_pipe:
        # Input [0:v] is already exact target_w x target_h BGR24 frames with camera motion applied
        cur_label = "[0:v]"
    else:
        zp = _camera_zoompan_expr(shot.camera_move, frames, target_w, target_h, fps)
        v_steps.append(f"[0:v]{zp}[v_cam]")
        cur_label = "[v_cam]"

    # Transition & impact fades (skip fade-in when overlapping xfade handles the boundary)
    fade_filters: list[str] = []
    if not skip_transition_fades:
        if shot.transition == "dip_to_black":
            fade_out_start = max(0.0, effective_duration - 0.35)
            fade_filters.append(f"fade=t=in:st=0:d=0.3,fade=t=out:st={fade_out_start:.2f}:d=0.35")
        elif shot.transition == "flash_white":
            fade_filters.append("fade=t=in:st=0:d=0.20:color=white")
        elif shot.transition == "crossfade":
            fade_filters.append("fade=t=in:st=0:d=0.28")
    if shot.vfx == "impact_flash" or shot.camera_move == "punch_zoom_shake":
        if not any("color=white" in f for f in fade_filters):
            fade_filters.append("fade=t=in:st=0:d=0.18:color=white")

    if fade_filters:
        v_steps.append(f"{cur_label}{','.join(fade_filters)}[v_fade]")
        cur_label = "[v_fade]"

    # Animated ambient VFX particles (screen-blended loop)
    if shot.ambient_vfx != "none":
        vfx_mp4 = get_or_build_ambient_overlay(shot.ambient_vfx, target_w, target_h, fps=fps)
        if vfx_mp4 and vfx_mp4.exists():
            vfx_idx = next_idx
            next_idx += 1
            cmd.extend(["-stream_loop", "-1", "-i", str(vfx_mp4)])
            v_steps.append(
                f"[{vfx_idx}:v]trim=duration={effective_duration:.3f},setpts=PTS-STARTPTS,"
                f"scale={target_w}:{target_h},format=yuv420p[vfx_s];"
                f"{cur_label}format=yuv420p[v_pre_fx];"
                f"[v_pre_fx][vfx_s]blend=all_mode=screen:shortest=1[v_fx]"
            )
            cur_label = "[v_fx]"

    # Subtitles: dynamic word-by-word pop captions OR static ink subtitle overlay
    if burn_subtitles and shot.dialogue.strip():
        if word_captions:
            word_overlays = render_word_caption_overlays(
                shot.speaker_name,
                shot.dialogue,
                target_w,
                target_h,
                speech_duration,
                work_dir,
                prefix,
                subtitle_style=subtitle_style,
            )
            for wi, (w_png, t0, t1) in enumerate(word_overlays):
                temp_files.append(w_png)
                w_idx = next_idx
                next_idx += 1
                cmd.extend(["-i", str(w_png)])
                next_lbl = f"[v_w{wi}]"
                v_steps.append(
                    f"{cur_label}[{w_idx}:v]overlay=0:0:enable='between(t,{t0:.3f},{t1:.3f})'{next_lbl}"
                )
                cur_label = next_lbl
        else:
            sub_png = render_subtitle_overlay_png(
                shot.speaker_name,
                shot.dialogue,
                target_w,
                target_h,
                work_dir / f"{prefix}_sub.png",
                subtitle_style=subtitle_style,
            )
            temp_files.append(sub_png)
            sub_idx = next_idx
            next_idx += 1
            cmd.extend(["-i", str(sub_png)])
            v_steps.append(f"{cur_label}[{sub_idx}:v]overlay=0:0[v_sub]")
            cur_label = "[v_sub]"

    v_steps.append(f"{cur_label}format=yuv420p[vout]")
    return ";".join(v_steps), next_idx, temp_files


def _xfade_chunk(
    clips: list[Path],
    transitions: list[str],
    durations: list[float],
    out_mov: Path,
    use_hw_accel: bool,
    target_w: int,
) -> tuple[list[float], float]:
    """
    Blend a single chunk (2..15 clips) with overlapping video xfade + audio acrossfade.
    Returns `(local_starts, total_chunk_duration)`.
    """
    n = len(clips)
    if n == 1:
        shutil.copy2(clips[0], out_mov)
        return [0.0], durations[0]

    cmd = ["ffmpeg", "-y"]
    for clip in clips:
        cmd.extend(["-i", str(clip)])

    v_chain: list[str] = []
    a_chain: list[str] = []
    starts = [0.0]
    running_dur = durations[0]
    v_prev = "[0:v]"
    a_prev = "[0:a]"

    for i in range(1, n):
        tr = transitions[i]
        if tr == "flash_white":
            xf_name = "fadewhite"
            raw_d = 0.28
        elif tr == "dip_to_black":
            xf_name = "fadeblack"
            raw_d = 0.36
        elif tr == "crossfade":
            xf_name = "fade"
            raw_d = 0.34
        else:
            xf_name = "fade"
            raw_d = 0.04

        max_safe = min(durations[i - 1], durations[i]) * 0.32
        d = max(0.03, min(raw_d, max_safe))
        offset = max(0.0, running_dur - d)
        starts.append(offset)

        v_out = "[vout]" if i == n - 1 else f"[vx{i}]"
        a_out = "[aout]" if i == n - 1 else f"[ax{i}]"
        v_chain.append(
            f"{v_prev}[{i}:v]xfade=transition={xf_name}:duration={d:.3f}:offset={offset:.3f}{v_out}"
        )
        a_chain.append(f"{a_prev}[{i}:a]acrossfade=d={d:.3f}:c1=tri:c2=tri{a_out}")

        v_prev = v_out
        a_prev = a_out
        running_dur = offset + durations[i]

    fc = ";".join(v_chain + a_chain)
    base_cmd = [*cmd, "-filter_complex", fc, "-map", "[vout]", "-map", "[aout]"]
    tail_args = ["-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2"]
    _run_ffmpeg_with_video_fallback(
        base_cmd,
        tail_args,
        out_mov,
        use_hw_accel=use_hw_accel,
        target_w=target_w,
    )
    return starts, running_dur


def _assemble_clips_with_xfade(
    shot_clips: list[Path],
    shots: list[Shot],
    durations: list[float],
    work_dir: Path,
    out_mov: Path,
    use_hw_accel: bool,
    target_w: int,
) -> list[float]:
    """
    Assemble shot clips with true overlapping video `xfade` + audio `acrossfade`
    for ANY episode length (chunked in groups of 12 when >15 shots so 30-100+
    panel episodes keep smooth overlapping transitions without FFmpeg graph limits).
    Returns the exact overlap-adjusted start time (seconds) for each shot.
    """
    n = len(shot_clips)
    has_transitions = n >= 2 and any(s.transition != "cut" for s in shots[1:])

    if not has_transitions:
        concat_list = work_dir / "concat.txt"
        concat_list.write_text(
            "\n".join(f"file '{clip.resolve()}'" for clip in shot_clips),
            encoding="utf-8",
        )
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-c",
                "copy",
                str(out_mov),
            ],
            check=True,
            capture_output=True,
        )
        starts: list[float] = []
        cur = 0.0
        for d in durations:
            starts.append(cur)
            cur += d
        return starts

    transitions = [s.transition for s in shots]
    if n <= 15:
        starts, _ = _xfade_chunk(
            shot_clips, transitions, durations, out_mov, use_hw_accel, target_w
        )
        return starts

    # Hierarchical chunked xfade for long episodes (16..200+ shots)
    chunk_size = 12
    chunk_clips: list[Path] = []
    chunk_durs: list[float] = []
    chunk_boundary_transitions: list[str] = []
    chunk_local_starts: list[list[float]] = []

    for c_idx, start_i in enumerate(range(0, n, chunk_size)):
        end_i = min(n, start_i + chunk_size)
        c_out = work_dir / f"xfade_chunk_{c_idx:03d}.mov"
        c_starts, c_dur = _xfade_chunk(
            shot_clips[start_i:end_i],
            transitions[start_i:end_i],
            durations[start_i:end_i],
            c_out,
            use_hw_accel,
            target_w,
        )
        chunk_clips.append(c_out)
        chunk_durs.append(c_dur)
        chunk_boundary_transitions.append(transitions[start_i])
        chunk_local_starts.append(c_starts)

    try:
        if len(chunk_clips) <= 15:
            chunk_offsets, _ = _xfade_chunk(
                chunk_clips,
                chunk_boundary_transitions,
                chunk_durs,
                out_mov,
                use_hw_accel,
                target_w,
            )
        else:
            concat_list = work_dir / "chunk_concat.txt"
            concat_list.write_text(
                "\n".join(f"file '{clip.resolve()}'" for clip in chunk_clips),
                encoding="utf-8",
            )
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(concat_list),
                    "-c",
                    "copy",
                    str(out_mov),
                ],
                check=True,
                capture_output=True,
            )
            chunk_offsets = []
            cur = 0.0
            for cd in chunk_durs:
                chunk_offsets.append(cur)
                cur += cd
    finally:
        for c_out in chunk_clips:
            c_out.unlink(missing_ok=True)

    all_starts: list[float] = []
    for c_offset, local_starts in zip(chunk_offsets, chunk_local_starts):
        for ls in local_starts:
            all_starts.append(c_offset + ls)
    return all_starts


def render_episode(
    episode: Episode,
    panels_dir: Path,
    bgm_dir: Path,
    work_dir: Path,
    output_dir: Path,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    voice_bible: Optional[dict[str, VoicePresetId]] = None,
    character_aliases: Optional[dict[str, str]] = None,
    custom_voice_anchors: Optional[dict[str, Any]] = None,
) -> dict[str, Path]:
    """
    Full 2D Anime Episode Renderer:
    0. Runs AI + Deterministic Voice Guardian to lock every character to their exact voice (zero exceptions).
    1. Synthesizes/loads cached lossless WAV voice audio per shot (parallel for cloud TTS).
    2. Renders styled 2D/2.5D anime shot clips in parallel with SHA-256 shot caching
       and Apple Silicon VideoToolbox hardware acceleration.
    3. Assembles timeline with true overlapping video xfade + audio acrossfade transitions,
       mixes mood/custom BGM with sidechain ducking, and masters to YouTube -14 LUFS MP4.
    """
    if not episode.shots:
        raise ValueError("Cannot render an episode with zero panels.")

    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    SHOT_CACHE_DIR.mkdir(parents=True, exist_ok=True)

    if progress_cb:
        progress_cb(2, "Voice Guardian: verifying character voice bindings...")
    audit_and_enforce_episode_voices(
        episode,
        voice_bible=voice_bible,
        character_aliases=character_aliases,
        use_ai=True,
        strict=True,
    )

    target_w, target_h = get_target_dimensions(episode)
    fps = episode.fps
    total_shots = len(episode.shots)
    use_xfade = total_shots >= 2 and any(s.transition != "cut" for s in episode.shots[1:])

    if progress_cb:
        progress_cb(5, "Synthesizing locked character dialogue voices...")

    # Phase 1: Prepare voice tracks (cached lossless WAV), SFX, and exact shot durations
    # Run 3x parallel for cloud TTS engines (Gemini/ElevenLabs); keep local Qwen3 sequential
    def _prepare_shot_audio(idx_shot: tuple[int, Shot]) -> dict:
        idx, shot = idx_shot
        scene_mood = detect_scene_mood(
            shot.dialogue,
            shot.voice_preset,
            vfx=shot.vfx,
            camera_move=shot.camera_move,
        )
        voice_path: Optional[Path] = None
        if shot.dialogue.strip():
            voice_out = work_dir / f"voice_{idx:04d}.wav"
            voice_path = synthesize_sync(
                shot.dialogue,
                shot.voice_preset,
                voice_out,
                vfx=shot.vfx,
                camera_move=shot.camera_move,
                voice_engine=episode.voice_engine,
                speaker_name=shot.speaker_name,
                custom_voice_anchors=custom_voice_anchors,
                character_aliases=character_aliases,
            )

        sfx_path = generate_scene_sfx(
            scene_mood,
            work_dir / f"sfx_{idx:04d}.wav",
            sfx=shot.sfx,
            dialogue=shot.dialogue,
        )

        pause_sec = shot.pause_after_sec
        base_dur = shot.duration_sec
        tail_pad = 0.35
        if episode.auto_emotion_pacing:
            last_emo = ""
            if shot.dialogue.strip():
                parsed_turns = parse_dialogue_turns_detailed(shot.dialogue, shot.voice_preset, shot.speaker_name)
                if parsed_turns:
                    last_emo, _ = extract_line_emotion(parsed_turns[-1][2])
            if last_emo in ("angry", "excited") or scene_mood in ("battle", "monster") or shot.camera_move in ("action_shake", "punch_zoom_shake"):
                pause_sec = max(0.15, shot.pause_after_sec * 0.55)
                base_dur = min(shot.duration_sec, 2.8)
                tail_pad = 0.20
            elif last_emo in ("heartbroken", "dramatic", "whisper") or scene_mood in ("emotional", "dramatic"):
                pause_sec = shot.pause_after_sec + (0.35 if last_emo in ("heartbroken", "dramatic") else 0.25)
                tail_pad = 0.48

        effective_duration = base_dur
        speech_duration = base_dur * 0.85
        if voice_path and voice_path.exists():
            audio_dur = probe_audio_duration(voice_path)
            speech_duration = max(0.5, audio_dur)
            effective_duration = max(base_dur, audio_dur + pause_sec + tail_pad)

        ambient_audio_path = generate_scene_ambient_audio(
            work_dir / f"amb_{idx:04d}.wav",
            duration_sec=effective_duration,
            ambient_audio=shot.ambient_audio,
            ambient_vfx=shot.ambient_vfx,
            dialogue=shot.dialogue,
            chapter_marker=shot.chapter_marker,
            image_filename=shot.image_filename,
        )

        return {
            "idx": idx,
            "shot": shot,
            "scene_mood": scene_mood,
            "voice_path": voice_path,
            "sfx_path": sfx_path,
            "ambient_audio_path": ambient_audio_path,
            "effective_duration": effective_duration,
            "speech_duration": speech_duration,
        }

    # Phase 1 + Phase 2 pipelined: submit each shot to the fast OpenCV-piped 4K
    # video renderer the instant its voice WAV finishes, overlapping TTS with encoding.
    def _render_single_shot(job: dict) -> tuple[int, Path, bool]:
        idx: int = job["idx"]
        shot: Shot = job["shot"]
        scene_mood = job["scene_mood"]
        voice_path: Optional[Path] = job["voice_path"]
        sfx_path: Optional[Path] = job["sfx_path"]
        ambient_audio_path: Optional[Path] = job["ambient_audio_path"]
        effective_duration: float = job["effective_duration"]
        speech_duration: float = job["speech_duration"]

        panel_src = panels_dir / shot.image_filename
        cache_key = _compute_shot_cache_key(
            panel_src,
            voice_path,
            sfx_path,
            shot,
            episode,
            target_w,
            target_h,
            effective_duration,
            use_xfade,
            ambient_audio_path=ambient_audio_path,
        )
        cache_clip = SHOT_CACHE_DIR / f"{cache_key}.mov"
        if cache_clip.exists() and cache_clip.stat().st_size > 2048:
            if voice_path:
                voice_path.unlink(missing_ok=True)
            if sfx_path:
                sfx_path.unlink(missing_ok=True)
            if ambient_audio_path:
                ambient_audio_path.unlink(missing_ok=True)
            return idx, cache_clip, True

        use_fast_pipe = not shot.parallax_25d
        styled_frame = None if use_fast_pipe else (work_dir / f"styled_{idx:04d}.png")
        _, styled_bgr = prepare_styled_frame(
            panel_src,
            styled_frame,
            target_w,
            target_h,
            episode.anime_style,
            shot.vfx,
            write_to_disk=not use_fast_pipe,
        )

        clip_path = work_dir / f"clip_{idx:04d}.mov"
        frames = max(int(round(effective_duration * fps)), fps)
        if use_fast_pipe:
            cmd = [
                "ffmpeg",
                "-y",
                "-f",
                "rawvideo",
                "-pixel_format",
                "bgr24",
                "-video_size",
                f"{target_w}x{target_h}",
                "-framerate",
                str(fps),
                "-i",
                "pipe:0",
            ]
        else:
            cmd = ["ffmpeg", "-y", "-i", str(styled_frame)]

        has_voice = bool(voice_path and voice_path.exists())
        if has_voice:
            cmd.extend(["-i", str(voice_path)])
        else:
            cmd.extend(["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"])

        next_idx = 2
        audio_inputs: list[str] = []
        af_steps: list[str] = []
        if has_voice:
            af_steps.append(f"[1:a]apad=whole_dur={effective_duration:.3f}[vox]")
            audio_inputs.append("[vox]")

        if sfx_path and sfx_path.exists():
            sfx_idx = next_idx
            next_idx += 1
            cmd.extend(["-i", str(sfx_path)])
            sfx_vol = 0.34 if scene_mood == "monster" else 0.26
            af_steps.append(
                f"[{sfx_idx}:a]volume={sfx_vol:.2f},apad=whole_dur={effective_duration:.3f}[sfx]"
            )
            audio_inputs.append("[sfx]")

        if ambient_audio_path and ambient_audio_path.exists():
            amb_idx = next_idx
            next_idx += 1
            cmd.extend(["-i", str(ambient_audio_path)])
            amb_vol = 0.14 if has_voice else 0.24
            af_steps.append(
                f"[{amb_idx}:a]volume={amb_vol:.2f},apad=whole_dur={effective_duration:.3f}[amb]"
            )
            audio_inputs.append("[amb]")

        if not audio_inputs:
            af_part = "[1:a]anull[aout]"
        elif len(audio_inputs) == 1:
            af_part = ";".join(af_steps + [f"{audio_inputs[0]}anull[aout]"])
        else:
            af_part = ";".join(
                af_steps
                + [f"{''.join(audio_inputs)}amix=inputs={len(audio_inputs)}:duration=first:normalize=0[aout]"]
            )

        vf_part, next_idx, temp_files = _build_shot_video_filtergraph(
            shot=shot,
            styled_frame=styled_frame,
            styled_bgr=styled_bgr,
            work_dir=work_dir,
            prefix=f"shot_{idx:04d}",
            target_w=target_w,
            target_h=target_h,
            fps=fps,
            effective_duration=effective_duration,
            speech_duration=speech_duration,
            burn_subtitles=episode.burn_subtitles,
            word_captions=episode.word_captions,
            subtitle_style=episode.subtitle_style,
            skip_transition_fades=use_xfade,
            cmd=cmd,
            next_idx=next_idx,
            use_fast_pipe=use_fast_pipe,
        )

        focus_schedule = (
            _compute_speaker_focus_schedule(
                shot,
                speech_duration,
                effective_duration,
                styled_bgr,
                enabled=episode.speaker_focus,
            )
            if use_fast_pipe
            else []
        )

        fc = f"{vf_part};{af_part}"
        base_cmd = [
            *cmd,
            "-filter_complex",
            fc,
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-t",
            f"{effective_duration:.3f}",
        ]
        tail_args = ["-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2"]

        try:
            if use_fast_pipe:
                _run_ffmpeg_piped_with_video_fallback(
                    base_cmd,
                    tail_args,
                    clip_path,
                    frame_producer=lambda: _iter_fast_camera_frames(
                        styled_bgr,
                        shot.camera_move,
                        frames,
                        target_w,
                        target_h,
                        fps=fps,
                        focus_schedule=focus_schedule,
                    ),
                    use_hw_accel=episode.use_hw_accel,
                    target_w=target_w,
                )
            else:
                _run_ffmpeg_with_video_fallback(
                    base_cmd,
                    tail_args,
                    clip_path,
                    use_hw_accel=episode.use_hw_accel,
                    target_w=target_w,
                )
            # Atomically store rendered shot in persistent cache for instant future re-renders
            tmp_cache = SHOT_CACHE_DIR / f".tmp_{cache_key}_{os.getpid()}.mov"
            shutil.copy2(clip_path, tmp_cache)
            tmp_cache.replace(cache_clip)
        finally:
            if styled_frame is not None:
                styled_frame.unlink(missing_ok=True)
            for tf in temp_files:
                tf.unlink(missing_ok=True)
            if voice_path:
                voice_path.unlink(missing_ok=True)
            if sfx_path:
                sfx_path.unlink(missing_ok=True)
            if ambient_audio_path:
                ambient_audio_path.unlink(missing_ok=True)

        return idx, clip_path, False

    tts_workers = 3 if episode.voice_engine in ("gemini", "elevenlabs") else 1
    max_workers = min(4, max(1, (os.cpu_count() or 4) // 2), total_shots)
    prepared_by_idx: dict[int, dict] = {}
    rendered_by_idx: dict[int, Path] = {}
    completed = 0
    cache_hits = 0

    with ThreadPoolExecutor(max_workers=max_workers) as rpool:
        render_futures = []
        if tts_workers > 1 and total_shots > 1:
            done_voices = 0
            with ThreadPoolExecutor(max_workers=tts_workers) as vpool:
                vfuts = [vpool.submit(_prepare_shot_audio, (i, s)) for i, s in enumerate(episode.shots)]
                for vfut in as_completed(vfuts):
                    res_job = vfut.result()
                    prepared_by_idx[res_job["idx"]] = res_job
                    render_futures.append(rpool.submit(_render_single_shot, res_job))
                    done_voices += 1
                    if progress_cb:
                        pct = 5 + int((done_voices / max(total_shots, 1)) * 20)
                        progress_cb(
                            pct,
                            f"Prepared voice {done_voices}/{total_shots} & rendering shots in parallel...",
                        )
        else:
            for idx, shot in enumerate(episode.shots):
                if progress_cb:
                    pct = 5 + int((idx / max(total_shots, 1)) * 20)
                    progress_cb(
                        pct,
                        f"Preparing voice {idx + 1}/{total_shots} (rendering completed shots in background)...",
                    )
                res_job = _prepare_shot_audio((idx, shot))
                prepared_by_idx[idx] = res_job
                render_futures.append(rpool.submit(_render_single_shot, res_job))

        for rfut in as_completed(render_futures):
            idx, clip_path, was_cached = rfut.result()
            rendered_by_idx[idx] = clip_path
            completed += 1
            if was_cached:
                cache_hits += 1
            if progress_cb:
                pct = 25 + int((completed / max(total_shots, 1)) * 53)
                cache_note = f", {cache_hits} cached" if cache_hits else ""
                progress_cb(
                    pct,
                    f"Rendered {completed}/{total_shots} shots (fast 4K pipe, {max_workers}x parallel{cache_note})...",
                )

    durations: list[float] = [prepared_by_idx[i]["effective_duration"] for i in range(total_shots)]
    shot_clips = [rendered_by_idx[i] for i in range(total_shots)]

    # 3. Assemble timeline (true overlapping xfade + acrossfade, or lossless concat)
    if progress_cb:
        msg = (
            "Blending overlapping crossfades & mastering broadcast audio..."
            if use_xfade
            else "Assembling episode timeline & mastering broadcast audio..."
        )
        progress_cb(82, msg)

    raw_concat = work_dir / "raw_concat.mov"
    adjusted_starts = _assemble_clips_with_xfade(
        shot_clips=shot_clips,
        shots=episode.shots,
        durations=durations,
        work_dir=work_dir,
        out_mov=raw_concat,
        use_hw_accel=episode.use_hw_accel,
        target_w=target_w,
    )

    timeline_entries: list[tuple[Shot, float, float]] = [
        (episode.shots[i], adjusted_starts[i], adjusted_starts[i] + durations[i])
        for i in range(total_shots)
    ]
    total_timeline_sec = timeline_entries[-1][2] if timeline_entries else 0.0

    # 4. Subtitles (.SRT + .ASS) aligned to exact overlap-adjusted timeline
    if progress_cb:
        progress_cb(87, "Generating synced YouTube captions...")

    ep_slug = f"episode_{episode.number:02d}_{episode.id[:6]}"
    srt_path = output_dir / f"{ep_slug}_subtitles.srt"
    ass_path = work_dir / f"{ep_slug}_subtitles.ass"
    build_subtitles(timeline_entries, srt_path, ass_path, target_w, target_h)

    # 5. Final YouTube master pass (chosen mood/custom BGM or voices-only + 2-pass -14 LUFS + Apple AAC 256k)
    final_mp4 = output_dir / f"{ep_slug}_{episode.resolution}.mp4"
    bgm_vol = max(0.0, min(episode.bgm_volume, 0.8))
    bgm_path: Optional[Path] = (bgm_dir / episode.bgm_filename) if episode.bgm_filename else None
    has_custom_bgm = bool(bgm_path and bgm_path.exists())
    if not has_custom_bgm:
        if bgm_vol <= 0.005:
            bgm_path = None
        else:
            bgm_path = _generate_mood_bgm(
                episode.bgm_mood,
                episode.anime_style,
                total_timeline_sec,
                work_dir / "mood_bgm.wav",
            )
    elif bgm_vol <= 0.005:
        bgm_path = None

    use_bgm = bool(bgm_path and bgm_path.exists())
    if use_bgm:
        input_args = ["-i", str(raw_concat), "-stream_loop", "-1", "-i", str(bgm_path)]
        mix_prefix = (
            f"[0:a]asplit=2[vox_mix][vox_sc];"
            f"[1:a]volume={bgm_vol:.2f}[bgm_raw];"
            f"[bgm_raw][vox_sc]sidechaincompress=threshold=0.025:ratio=3.2:attack=25:release=450[bgm_ducked];"
            f"[vox_mix][bgm_ducked]amix=inputs=2:duration=first:normalize=0"
        )
    else:
        input_args = ["-i", str(raw_concat)]
        mix_prefix = "[0:a]anull"

    loudnorm_filter = "loudnorm=I=-14:TP=-1.5:LRA=11"
    pass1 = subprocess.run(
        [
            "ffmpeg",
            "-y",
            *input_args,
            "-filter_complex",
            f"{mix_prefix},loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json[aout]",
            "-map",
            "[aout]",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    if pass1.returncode == 0:
        m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", pass1.stderr, re.DOTALL)
        if m:
            try:
                stats = json.loads(m.group(0))
                if stats.get("input_i") not in (None, "-inf", "inf"):
                    loudnorm_filter = (
                        f"loudnorm=I=-14:TP=-1.5:LRA=11:linear=true"
                        f":measured_I={stats['input_i']}"
                        f":measured_TP={stats['input_tp']}"
                        f":measured_LRA={stats['input_lra']}"
                        f":measured_thresh={stats['input_thresh']}"
                        f":offset={stats['target_offset']}"
                    )
            except (ValueError, KeyError):
                pass

    aac_encoder = _select_aac_encoder()
    encoders_to_try = [aac_encoder, "aac"] if aac_encoder != "aac" else ["aac"]
    last_err = ""
    for enc in encoders_to_try:
        cmd = [
            "ffmpeg",
            "-y",
            *input_args,
            "-filter_complex",
            f"{mix_prefix},{loudnorm_filter},aresample=48000[aout]",
            "-map",
            "0:v",
            "-map",
            "[aout]",
            "-c:v",
            "copy",
            "-movflags",
            "+faststart",
            "-c:a",
            enc,
            "-b:a",
            "256k",
            "-ar",
            "48000",
            "-ac",
            "2",
            str(final_mp4),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0 and final_mp4.exists() and final_mp4.stat().st_size > 1024:
            break
        last_err = res.stderr[-500:]
    else:
        raise RuntimeError(f"FFmpeg master pass failed: {last_err}")

    chapters_text = build_youtube_chapters(timeline_entries)
    chapters_path = output_dir / f"{ep_slug}_chapters.txt"
    chapters_path.write_text(chapters_text, encoding="utf-8")

    if progress_cb:
        progress_cb(96, "Generating YouTube 1280x720 anime thumbnail...")

    return {
        "video_path": final_mp4,
        "srt_path": srt_path,
        "chapters_path": chapters_path,
    }


def build_youtube_chapters(timeline_entries: list[tuple[Shot, float, float]]) -> str:
    """Format chapter markers into YouTube-compatible 00:00 timestamps."""
    lines = ["00:00 Opening"]
    for idx, (shot, start_s, _) in enumerate(timeline_entries):
        marker = shot.chapter_marker.strip()
        if marker:
            mins, secs = divmod(int(start_s), 60)
            stamp = f"{mins:02d}:{secs:02d}"
            if idx == 0:
                lines[0] = f"00:00 {marker}"
            else:
                lines.append(f"{stamp} {marker}")
    return "\n".join(lines)


def render_shot_preview(
    episode: Episode,
    shot: Shot,
    panels_dir: Path,
    bgm_dir: Path,
    work_dir: Path,
    out_mp4: Path,
    custom_voice_anchors: Optional[dict[str, Any]] = None,
    character_aliases: Optional[dict[str, str]] = None,
) -> Path:
    """
    Fast single-panel instant preview (~1-2s at 720p): renders the selected shot
    with its exact anime style, camera move, 2.5D parallax, ambient particles,
    VFX, voice, SFX, BGM mood, and static/word-pop subtitles.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    target_w, target_h = (720, 1280) if episode.aspect_ratio == "9:16" else (1280, 720)
    fps = episode.fps

    scene_mood = detect_scene_mood(
        shot.dialogue,
        shot.voice_preset,
        vfx=shot.vfx,
        camera_move=shot.camera_move,
    )
    voice_path: Optional[Path] = None
    if shot.dialogue.strip():
        voice_path = synthesize_sync(
            shot.dialogue,
            shot.voice_preset,
            work_dir / "preview_voice.wav",
            vfx=shot.vfx,
            camera_move=shot.camera_move,
            voice_engine=episode.voice_engine,
            speaker_name=shot.speaker_name,
            custom_voice_anchors=custom_voice_anchors,
            character_aliases=character_aliases,
        )

    sfx_path = generate_scene_sfx(
        scene_mood,
        work_dir / "preview_sfx.wav",
        sfx=shot.sfx,
        dialogue=shot.dialogue,
    )

    pause_sec = shot.pause_after_sec
    base_dur = shot.duration_sec
    tail_pad = 0.35
    if episode.auto_emotion_pacing:
        last_emo = ""
        if shot.dialogue.strip():
            parsed_turns = parse_dialogue_turns_detailed(shot.dialogue, shot.voice_preset, shot.speaker_name)
            if parsed_turns:
                last_emo, _ = extract_line_emotion(parsed_turns[-1][2])
        if last_emo in ("angry", "excited") or scene_mood in ("battle", "monster") or shot.camera_move in ("action_shake", "punch_zoom_shake"):
            pause_sec = max(0.15, shot.pause_after_sec * 0.55)
            base_dur = min(shot.duration_sec, 2.8)
            tail_pad = 0.20
        elif last_emo in ("heartbroken", "dramatic", "whisper") or scene_mood in ("emotional", "dramatic"):
            pause_sec = shot.pause_after_sec + (0.35 if last_emo in ("heartbroken", "dramatic") else 0.25)
            tail_pad = 0.48

    effective_duration = base_dur
    speech_duration = base_dur * 0.85
    if voice_path and voice_path.exists():
        audio_dur = probe_audio_duration(voice_path)
        speech_duration = max(0.5, audio_dur)
        effective_duration = max(base_dur, audio_dur + pause_sec + tail_pad)

    ambient_audio_path = generate_scene_ambient_audio(
        work_dir / "preview_amb.wav",
        duration_sec=effective_duration,
        ambient_audio=shot.ambient_audio,
        ambient_vfx=shot.ambient_vfx,
        dialogue=shot.dialogue,
        chapter_marker=shot.chapter_marker,
        image_filename=shot.image_filename,
    )

    use_fast_pipe = not shot.parallax_25d
    styled_frame = None if use_fast_pipe else (work_dir / "preview_styled.png")
    _, styled_bgr = prepare_styled_frame(
        panels_dir / shot.image_filename,
        styled_frame,
        target_w,
        target_h,
        episode.anime_style,
        shot.vfx,
        write_to_disk=not use_fast_pipe,
    )

    bgm_vol = max(0.0, min(episode.bgm_volume, 0.8))
    bgm_path: Optional[Path] = (bgm_dir / episode.bgm_filename) if episode.bgm_filename else None
    if not (bgm_path and bgm_path.exists()):
        bgm_path = (
            _generate_mood_bgm(episode.bgm_mood, episode.anime_style, effective_duration, work_dir / "preview_bgm.wav")
            if bgm_vol > 0.005
            else None
        )
    elif bgm_vol <= 0.005:
        bgm_path = None

    frames = max(int(round(effective_duration * fps)), fps)
    if use_fast_pipe:
        cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "rawvideo",
            "-pixel_format",
            "bgr24",
            "-video_size",
            f"{target_w}x{target_h}",
            "-framerate",
            str(fps),
            "-i",
            "pipe:0",
        ]
    else:
        cmd = ["ffmpeg", "-y", "-i", str(styled_frame)]
    has_voice = bool(voice_path and voice_path.exists())
    if has_voice:
        cmd.extend(["-i", str(voice_path)])
    else:
        cmd.extend(["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"])

    next_idx = 2
    audio_inputs = []
    af_steps = []
    if has_voice:
        af_steps.append(f"[1:a]apad=whole_dur={effective_duration:.3f}[vox]")
        audio_inputs.append("[vox]")
    else:
        af_steps.append(f"[1:a]atrim=duration={effective_duration:.3f}[sil]")
        audio_inputs.append("[sil]")

    if sfx_path and sfx_path.exists():
        sfx_idx = next_idx
        next_idx += 1
        cmd.extend(["-i", str(sfx_path)])
        sfx_vol = 0.34 if scene_mood == "monster" else 0.28
        af_steps.append(f"[{sfx_idx}:a]volume={sfx_vol:.2f},apad=whole_dur={effective_duration:.3f}[sfx]")
        audio_inputs.append("[sfx]")

    if ambient_audio_path and ambient_audio_path.exists():
        amb_idx = next_idx
        next_idx += 1
        cmd.extend(["-i", str(ambient_audio_path)])
        amb_vol = 0.14 if has_voice else 0.24
        af_steps.append(f"[{amb_idx}:a]volume={amb_vol:.2f},apad=whole_dur={effective_duration:.3f}[amb]")
        audio_inputs.append("[amb]")

    if bgm_path and bgm_path.exists():
        bgm_idx = next_idx
        next_idx += 1
        cmd.extend(["-stream_loop", "-1", "-i", str(bgm_path)])
        af_steps.append(f"[{bgm_idx}:a]volume={bgm_vol * 0.75:.2f},atrim=duration={effective_duration:.3f}[bgm]")
        audio_inputs.append("[bgm]")

    if len(audio_inputs) > 1:
        af_steps.append(f"{''.join(audio_inputs)}amix=inputs={len(audio_inputs)}:duration=first:normalize=0[aout]")
    else:
        af_steps.append(f"{audio_inputs[0]}anull[aout]")

    vf_part, next_idx, temp_files = _build_shot_video_filtergraph(
        shot=shot,
        styled_frame=styled_frame,
        styled_bgr=styled_bgr,
        work_dir=work_dir,
        prefix="preview",
        target_w=target_w,
        target_h=target_h,
        fps=fps,
        effective_duration=effective_duration,
        speech_duration=speech_duration,
        burn_subtitles=episode.burn_subtitles,
        word_captions=episode.word_captions,
        subtitle_style=episode.subtitle_style,
        skip_transition_fades=False,
        cmd=cmd,
        next_idx=next_idx,
        use_fast_pipe=use_fast_pipe,
    )

    focus_schedule = (
        _compute_speaker_focus_schedule(
            shot,
            speech_duration,
            effective_duration,
            styled_bgr,
            enabled=episode.speaker_focus,
        )
        if use_fast_pipe
        else []
    )

    fc = f"{vf_part};{';'.join(af_steps)}"
    base_cmd = [
        *cmd,
        "-filter_complex",
        fc,
        "-map",
        "[vout]",
        "-map",
        "[aout]",
        "-t",
        f"{effective_duration:.3f}",
    ]
    tail_args = ["-movflags", "+faststart", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
    try:
        if use_fast_pipe:
            _run_ffmpeg_piped_with_video_fallback(
                base_cmd,
                tail_args,
                out_mp4,
                frame_producer=lambda: _iter_fast_camera_frames(
                    styled_bgr,
                    shot.camera_move,
                    frames,
                    target_w,
                    target_h,
                    fps=fps,
                    focus_schedule=focus_schedule,
                ),
                use_hw_accel=episode.use_hw_accel,
                target_w=target_w,
                fast_preview=True,
            )
        else:
            _run_ffmpeg_with_video_fallback(
                base_cmd,
                tail_args,
                out_mp4,
                use_hw_accel=episode.use_hw_accel,
                target_w=target_w,
                fast_preview=True,
            )
    finally:
        if styled_frame is not None:
            styled_frame.unlink(missing_ok=True)
        for tf in temp_files:
            tf.unlink(missing_ok=True)
        if ambient_audio_path:
            ambient_audio_path.unlink(missing_ok=True)
    return out_mp4


def render_shorts_hook(
    episode: Episode,
    panels_dir: Path,
    bgm_dir: Path,
    work_dir: Path,
    output_dir: Path,
    max_panels: int = 5,
    burn_captions: bool = True,
    voice_bible: Optional[dict[str, VoicePresetId]] = None,
    character_aliases: Optional[dict[str, str]] = None,
    custom_voice_anchors: Optional[dict[str, Any]] = None,
) -> Path:
    """
    One-click YouTube Shorts (9:16 vertical 1080x1920) hook renderer:
    Picks up to max_panels high-impact panels from the episode, turns on bold
    word-by-word pop captions if requested, and masters a punchy vertical Shorts MP4.
    """
    if not episode.shots:
        raise ValueError("Add at least one panel before creating a Shorts hook.")

    dialogue_shots = [s for s in episode.shots if s.dialogue.strip()]
    picked = (dialogue_shots[:max_panels] if len(dialogue_shots) >= 2 else episode.shots[:max_panels])
    shorts_ep = episode.model_copy(
        update={
            "aspect_ratio": "9:16",
            "resolution": "1080p",
            "burn_subtitles": burn_captions,
            "word_captions": burn_captions,
            "shots": picked,
        }
    )
    outputs = render_episode(
        episode=shorts_ep,
        panels_dir=panels_dir,
        bgm_dir=bgm_dir,
        work_dir=work_dir,
        output_dir=work_dir,
        voice_bible=voice_bible,
        character_aliases=character_aliases,
        custom_voice_anchors=custom_voice_anchors,
    )
    target_mp4 = output_dir / f"episode_{episode.number:02d}_{episode.id[:6]}_shorts_9x16.mp4"
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs["video_path"].replace(target_mp4)
    return target_mp4
