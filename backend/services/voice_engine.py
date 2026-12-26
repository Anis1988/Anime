from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from models import Shot, VoicePresetId

VOICE_MAP: dict[VoicePresetId, dict[str, str]] = {
    "narrator": {
        "edge_voice": "en-US-AndrewMultilingualNeural",
        "rate": "-4%",
        "pitch": "-2Hz",
        "mac_voice": "Daniel",
        "label": "Narrator (Deep & Cinematic)",
    },
    "protagonist": {
        "edge_voice": "en-US-GuyNeural",
        "rate": "+4%",
        "pitch": "+2Hz",
        "mac_voice": "Alex",
        "label": "Protagonist (Energetic Male)",
    },
    "female_lead": {
        "edge_voice": "en-US-AvaMultilingualNeural",
        "rate": "+2%",
        "pitch": "+3Hz",
        "mac_voice": "Samantha",
        "label": "Female Lead (Expressive)",
    },
    "rival": {
        "edge_voice": "en-GB-RyanNeural",
        "rate": "-2%",
        "pitch": "-5Hz",
        "mac_voice": "Oliver",
        "label": "Rival / Antagonist (Intense)",
    },
    "mentor": {
        "edge_voice": "en-US-ChristopherNeural",
        "rate": "-8%",
        "pitch": "-4Hz",
        "mac_voice": "Fred",
        "label": "Mentor / Elder (Authoritative)",
    },
    "sidekick": {
        "edge_voice": "en-US-BrianNeural",
        "rate": "+8%",
        "pitch": "+5Hz",
        "mac_voice": "Albert",
        "label": "Comic Relief / Sidekick (Bright)",
    },
}


def probe_audio_duration(audio_path: Path) -> float:
    """Return duration in seconds using ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    try:
        return max(0.2, float(result.stdout.strip()))
    except ValueError:
        return 2.0


async def synthesize_speech(
    text: str,
    voice_preset: VoicePresetId,
    output_path: Path,
) -> Optional[Path]:
    """
    Synthesize dialogue using edge-tts, falling back to macOS `say` + ffmpeg
    if offline or if edge-tts is unavailable.
    """
    clean_text = text.strip()
    if not clean_text:
        return None

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cfg = VOICE_MAP.get(voice_preset, VOICE_MAP["narrator"])

    # Primary: Neural Edge-TTS
    try:
        import edge_tts

        communicate = edge_tts.Communicate(
            clean_text,
            voice=cfg["edge_voice"],
            rate=cfg["rate"],
            pitch=cfg["pitch"],
        )
        await communicate.save(str(output_path))
        if output_path.exists() and output_path.stat().st_size > 1024:
            return output_path
        output_path.unlink(missing_ok=True)
    except Exception:
        output_path.unlink(missing_ok=True)

    # Fallback: macOS local `say` -> mp3 via ffmpeg
    if shutil.which("say") and shutil.which("ffmpeg"):
        aiff_path = output_path.with_suffix(".aiff")
        try:
            say_res = subprocess.run(
                ["say", "-v", cfg["mac_voice"], "-o", str(aiff_path), clean_text],
                capture_output=True,
            )
            if say_res.returncode != 0 or not aiff_path.exists():
                subprocess.run(
                    ["say", "-o", str(aiff_path), clean_text],
                    check=True,
                    capture_output=True,
                )
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(aiff_path),
                    "-acodec",
                    "libmp3lame",
                    "-b:a",
                    "160k",
                    str(output_path),
                ],
                check=True,
                capture_output=True,
            )
            aiff_path.unlink(missing_ok=True)
            if output_path.exists() and output_path.stat().st_size > 1024:
                return output_path
            output_path.unlink(missing_ok=True)
        except Exception:
            aiff_path.unlink(missing_ok=True)
            output_path.unlink(missing_ok=True)

    return None


def _fmt_srt_time(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    hrs, rem = divmod(ms, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{millis:03d}"


def _fmt_ass_time(seconds: float) -> str:
    cs = int(round(seconds * 100))
    hrs, rem = divmod(cs, 360_000)
    mins, rem = divmod(rem, 6_000)
    secs, centis = divmod(rem, 100)
    return f"{hrs:d}:{mins:02d}:{secs:02d}.{centis:02d}"


def build_subtitles(
    timeline_entries: list[tuple[Shot, float, float]],
    srt_path: Path,
    ass_path: Path,
    width: int,
    height: int,
) -> None:
    """
    Generate both YouTube-ready .SRT captions and anime-styled .ASS subtitles
    for optional burn-in.
    """
    srt_lines: list[str] = []
    ass_events: list[str] = []
    sub_idx = 1

    for shot, start_s, end_s in timeline_entries:
        dialogue = shot.dialogue.strip()
        if not dialogue:
            continue

        speaker_prefix = f"{shot.speaker_name.strip()}: " if shot.speaker_name.strip() else ""
        full_text = f"{speaker_prefix}{dialogue}"
        sub_end = max(start_s + 0.5, end_s - min(shot.pause_after_sec, 0.35))

        srt_lines.append(
            f"{sub_idx}\n{_fmt_srt_time(start_s)} --> {_fmt_srt_time(sub_end)}\n{full_text}\n"
        )
        safe_ass_text = full_text.replace("\n", "\\N")
        ass_events.append(
            f"Dialogue: 0,{_fmt_ass_time(start_s)},{_fmt_ass_time(sub_end)},AnimeSub,,0,0,0,,{safe_ass_text}"
        )
        sub_idx += 1

    srt_path.write_text("\n".join(srt_lines), encoding="utf-8")

    font_size = max(36, int(height * 0.044))
    margin_v = max(48, int(height * 0.06))
    ass_header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: AnimeSub,Arial,{font_size},&H00FFFFFF,&H000000FF,&H00121212,&H80000000,-1,0,0,0,100,100,0,0,1,3.5,1.5,2,60,60,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ass_path.write_text(ass_header + "\n".join(ass_events) + "\n", encoding="utf-8")


def synthesize_sync(text: str, voice_preset: VoicePresetId, output_path: Path) -> Optional[Path]:
    return asyncio.run(synthesize_speech(text, voice_preset, output_path))
