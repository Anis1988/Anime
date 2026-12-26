from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from models import Shot, VoicePresetId

# Verified ultra-natural Neural / Multilingual voices (zero artificial pitch warping
# that causes metallic/robotic phase artifacts; paired with verified neural fallbacks).
VOICE_MAP: dict[VoicePresetId, dict[str, str]] = {
    "female": {
        "edge_voice": "en-US-AvaMultilingualNeural",
        "fallback_voice": "en-US-EmmaMultilingualNeural",
        "base_rate": "0",
        "pitch": "+0Hz",
        "mac_voice": "Samantha",
        "mac_pitch_factor": "1.0",
        "label": "Female (Natural Expressive Woman)",
    },
    "male": {
        "edge_voice": "en-US-BrianMultilingualNeural",
        "fallback_voice": "en-US-SteffanNeural",
        "base_rate": "0",
        "pitch": "+0Hz",
        "mac_voice": "Daniel",
        "mac_pitch_factor": "1.0",
        "label": "Male (Natural Expressive Man)",
    },
    "little_girl": {
        "edge_voice": "en-US-AnaNeural",
        "fallback_voice": "en-GB-MaisieNeural",
        "base_rate": "2",
        "pitch": "+0Hz",
        "mac_voice": "Samantha",
        "mac_pitch_factor": "1.18",
        "label": "Little Girl (Natural Child Female)",
    },
    "little_boy": {
        "edge_voice": "en-GB-MaisieNeural",
        "fallback_voice": "en-US-AnaNeural",
        "base_rate": "2",
        "pitch": "-2Hz",
        "mac_voice": "Junior",
        "mac_pitch_factor": "1.10",
        "label": "Little Boy (Natural Child Male)",
    },
    "narrator": {
        "edge_voice": "en-US-ChristopherNeural",
        "fallback_voice": "en-US-BrianMultilingualNeural",
        "base_rate": "-5",
        "pitch": "+0Hz",
        "mac_voice": "Daniel",
        "mac_pitch_factor": "0.96",
        "label": "Narrator (Warm & Cinematic)",
    },
    "protagonist": {
        "edge_voice": "en-US-SteffanNeural",
        "fallback_voice": "en-US-BrianMultilingualNeural",
        "base_rate": "2",
        "pitch": "+0Hz",
        "mac_voice": "Alex",
        "mac_pitch_factor": "1.0",
        "label": "Protagonist (Energetic Male)",
    },
    "female_lead": {
        "edge_voice": "en-US-EmmaMultilingualNeural",
        "fallback_voice": "en-US-AvaMultilingualNeural",
        "base_rate": "0",
        "pitch": "+0Hz",
        "mac_voice": "Samantha",
        "mac_pitch_factor": "1.0",
        "label": "Female Lead (Warm & Expressive)",
    },
    "rival": {
        "edge_voice": "en-GB-RyanNeural",
        "fallback_voice": "en-US-ChristopherNeural",
        "base_rate": "-4",
        "pitch": "-2Hz",
        "mac_voice": "Oliver",
        "mac_pitch_factor": "0.94",
        "label": "Rival / Antagonist (Deep & Intense)",
    },
    "mentor": {
        "edge_voice": "en-US-ChristopherNeural",
        "fallback_voice": "en-GB-RyanNeural",
        "base_rate": "-7",
        "pitch": "-2Hz",
        "mac_voice": "Daniel",
        "mac_pitch_factor": "0.92",
        "label": "Mentor / Elder (Authoritative)",
    },
    "sidekick": {
        "edge_voice": "en-US-AriaNeural",
        "fallback_voice": "en-US-JennyNeural",
        "base_rate": "4",
        "pitch": "+0Hz",
        "mac_voice": "Samantha",
        "mac_pitch_factor": "1.04",
        "label": "Comic Relief / Sidekick (Bright)",
    },
}

_LITTLE_GIRL_RE = re.compile(
    r"\b(little\s+girl|young\s+girl|baby\s+girl|daughter|little\s+sister|schoolgirl|mommy|daddy|pepper|mina)\b",
    re.IGNORECASE,
)
_LITTLE_BOY_RE = re.compile(
    r"\b(little\s+boy|young\s+boy|baby\s+boy|son|little\s+brother|schoolboy|kiddo|kaito|boy)\b",
    re.IGNORECASE,
)
_RIVAL_RE = re.compile(
    r"\b(vael|villain|overlord|antagonist|demon\s+lord|dark\s+lord|boss|rival)\b",
    re.IGNORECASE,
)
_FEMALE_RE = re.compile(
    r"\b(female|woman|girl|lady|queen|princess|witch|sister|mother|mom|mama|miss|mrs|ms|madam|goddess|heroine|she|her|herself|sora|emma|hana|yuki|sakura|soyeon|jiyeon|alice|anna|emily|sarah|lisa|chloe|luna)\b",
    re.IGNORECASE,
)
_MALE_RE = re.compile(
    r"\b(male|man|guy|gentleman|king|prince|brother|father|dad|papa|sir|lord|master|mr|hero|warrior|he|him|himself|jin|sung|kenji|ren|haru|minho|taehyung|alex|john|david|marcus|leo|kai)\b",
    re.IGNORECASE,
)

# Optional manual emotion tags users can type in dialogue (stripped before speaking)
_EMOTION_TAG_RE = re.compile(
    r"^\s*\[(excited|angry|shout|battle|whisper|sad|calm|epic|dramatic)\]\s*",
    re.IGNORECASE,
)
_URGENT_WORDS_RE = re.compile(
    r"\b(look out|watch out|run|please|impossible|hold on|strike|bind|sever|now|hurry|stop|wait|eclipse fang|dawnbreak|crimson seal)\b",
    re.IGNORECASE,
)
_CALM_WORDS_RE = re.compile(
    r"\b(ten years ago|it is over|finally|forever|remember|quiet|whisper|stay close|dawn belongs|silence)\b",
    re.IGNORECASE,
)


def normalize_dialogue_for_speech(text: str) -> tuple[str, int]:
    """
    Convert ALL-CAPS comic/anime speech bubble OCR into natural sentence-cased
    English so neural TTS uses human phrasing and breath cadence instead of
    flat robotic shouting. Also returns a gentle speaking-rate delta (%)
    inferred from punctuation, emotion keywords, or optional [emotion] tags.
    """
    raw = text.strip()
    if not raw:
        return "", 0

    rate_delta = 0

    # 1. Optional explicit emotion tag like [whisper] or [battle]
    tag_match = _EMOTION_TAG_RE.match(raw)
    if tag_match:
        tag = tag_match.group(1).lower()
        raw = raw[tag_match.end() :].strip()
        if tag in ("excited", "angry", "shout", "battle"):
            rate_delta = 6
        elif tag in ("whisper", "sad", "calm", "dramatic"):
            rate_delta = -7
        elif tag == "epic":
            rate_delta = -4

    # 2. Clean stray OCR noise & normalize pauses
    cleaned = re.sub(r"\s+", " ", raw)
    cleaned = cleaned.replace("...", ", ... ")
    cleaned = re.sub(r"\s+([,.!?])", r"\1", cleaned)

    # 3. Convert ALL-CAPS comic bubbles to natural sentence case
    letters = [ch for ch in cleaned if ch.isalpha()]
    if letters and (sum(1 for ch in letters if ch.isupper()) / len(letters)) > 0.72:
        lower = cleaned.lower()
        # Capitalize start of string and after sentence punctuation
        parts = re.split(r"([.!?]+\s+)", lower)
        cased_parts: list[str] = []
        for idx, part in enumerate(parts):
            if idx % 2 == 0 and part:
                # Capitalize first alphabetic char
                m = re.search(r"[a-z]", part)
                if m:
                    i = m.start()
                    part = part[:i] + part[i].upper() + part[i + 1 :]
            cased_parts.append(part)
        cleaned = "".join(cased_parts)

        # Restore standalone pronoun "I" and contractions (I'm, I'll, I've, I'd)
        cleaned = re.sub(r"\bi(?=(?:'[a-z]+)?\b)", "I", cleaned)
        # Restore common proper nouns in our anime cast
        for name in ("Ren", "Sora", "Mina", "Kaito", "Vael", "Lord Vael"):
            cleaned = re.sub(rf"\b{name.lower()}\b", name, cleaned)

    # 4. Infer natural anime pacing from punctuation & context if no explicit tag
    if rate_delta == 0:
        exclamations = cleaned.count("!")
        if exclamations >= 2 or _URGENT_WORDS_RE.search(cleaned):
            rate_delta = 4
        elif "..." in cleaned or _CALM_WORDS_RE.search(cleaned):
            rate_delta = -5

    return cleaned.strip(), rate_delta


def _master_voice_clip(raw_audio: Path, mastered_out: Path) -> Path:
    """
    Apply subtle anime-dub studio vocal mastering via FFmpeg:
    - High-pass at 85 Hz to remove mud
    - Warm low-mid body (+1.5 dB @ 240 Hz)
    - Crisp vocal presence (+2.0 dB @ 3.2 kHz)
    - Gentle de-essing (-1.5 dB @ 7.5 kHz) to remove digital TTS harshness
    - Smooth broadcast vocal compression so speech sits naturally over BGM
    """
    if not shutil.which("ffmpeg"):
        if raw_audio != mastered_out:
            shutil.copyfile(raw_audio, mastered_out)
        return mastered_out

    af_chain = (
        "highpass=f=85,"
        "equalizer=f=240:t=q:w=1.2:g=1.5,"
        "equalizer=f=3200:t=q:w=1.4:g=2.0,"
        "equalizer=f=7500:t=q:w=1.5:g=-1.5,"
        "acompressor=threshold=-20dB:ratio=2.4:attack=15:release=120:makeup=2,"
        "alimiter=limit=0.95"
    )
    res = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(raw_audio),
            "-af",
            af_chain,
            "-acodec",
            "libmp3lame",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            str(mastered_out),
        ],
        capture_output=True,
    )
    if res.returncode == 0 and mastered_out.exists() and mastered_out.stat().st_size > 1024:
        return mastered_out
    if raw_audio != mastered_out and raw_audio.exists():
        shutil.copyfile(raw_audio, mastered_out)
    return mastered_out


def infer_character_voice(
    dialogue: str = "",
    speaker_name: str = "",
    filename_hint: str = "",
) -> VoicePresetId:
    """
    Automatically pick an appropriate female, male, little_girl, little_boy, or rival voice
    based on speaker name, filename/series context, or dialogue cues.
    """
    clean_hint = re.sub(r"[_\-\.]+", " ", filename_hint)
    combined = f"{speaker_name} {clean_hint} {dialogue}".strip()
    if not combined:
        return "narrator"

    # Priority 1: Explicit speaker name & filename cues
    primary = f"{speaker_name} {clean_hint}".strip()
    if primary:
        if _RIVAL_RE.search(primary):
            return "rival"
        if _LITTLE_GIRL_RE.search(primary):
            return "little_girl"
        if _LITTLE_BOY_RE.search(primary):
            return "little_boy"
        if _FEMALE_RE.search(primary):
            return "female"
        if _MALE_RE.search(primary):
            return "male"

    # Priority 2: Dialogue cues
    if _LITTLE_GIRL_RE.search(dialogue):
        return "little_girl"
    if _LITTLE_BOY_RE.search(dialogue):
        return "little_boy"
    if _FEMALE_RE.search(dialogue):
        return "female"
    if _MALE_RE.search(dialogue):
        return "male"

    return "narrator"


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


async def _try_edge_tts(
    text: str,
    voice: str,
    rate_str: str,
    pitch_str: str,
    raw_out: Path,
) -> bool:
    import edge_tts

    kwargs: dict[str, str] = {"voice": voice}
    if rate_str != "+0%":
        kwargs["rate"] = rate_str
    # MultilingualNeural voices sound most natural without pitch overrides
    if "Multilingual" not in voice and pitch_str != "+0Hz":
        kwargs["pitch"] = pitch_str

    for attempt in range(2):
        try:
            communicate = edge_tts.Communicate(text, **kwargs)
            await communicate.save(str(raw_out))
            if raw_out.exists() and raw_out.stat().st_size > 1024:
                return True
            raw_out.unlink(missing_ok=True)
        except Exception:
            raw_out.unlink(missing_ok=True)
            if attempt == 0:
                await asyncio.sleep(0.35)
    return False


async def synthesize_speech(
    text: str,
    voice_preset: VoicePresetId,
    output_path: Path,
) -> Optional[Path]:
    """
    Synthesize natural, studio-mastered anime dialogue using verified Neural
    Edge-TTS voices with sentence-case normalization, automatic emotion pacing,
    neural voice fallback (avoiding robotic macOS `say` unless offline), and
    FFmpeg studio vocal mastering.
    """
    spoken_text, rate_delta = normalize_dialogue_for_speech(text)
    if not spoken_text:
        return None

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cfg = VOICE_MAP.get(voice_preset, VOICE_MAP["narrator"])

    base_rate = int(cfg.get("base_rate", "0"))
    final_rate = max(-15, min(15, base_rate + rate_delta))
    rate_str = f"{final_rate:+d}%"
    pitch_str = cfg.get("pitch", "+0Hz")

    raw_mp3 = output_path.with_suffix(".raw.mp3")

    # Primary & Secondary Neural Edge-TTS voices (never fall back to robotic `say` on a single glitch)
    for voice_name in (cfg["edge_voice"], cfg.get("fallback_voice", "en-US-JennyNeural")):
        if await _try_edge_tts(spoken_text, voice_name, rate_str, pitch_str, raw_mp3):
            _master_voice_clip(raw_mp3, output_path)
            raw_mp3.unlink(missing_ok=True)
            if output_path.exists() and output_path.stat().st_size > 1024:
                return output_path

    raw_mp3.unlink(missing_ok=True)

    # Last-resort offline fallback: macOS local `say` -> studio-mastered mp3
    if shutil.which("say") and shutil.which("ffmpeg"):
        aiff_path = output_path.with_suffix(".aiff")
        try:
            say_res = subprocess.run(
                ["say", "-v", cfg["mac_voice"], "-o", str(aiff_path), spoken_text],
                capture_output=True,
            )
            if say_res.returncode != 0 or not aiff_path.exists():
                subprocess.run(
                    ["say", "-o", str(aiff_path), spoken_text],
                    check=True,
                    capture_output=True,
                )

            pitch_factor = float(cfg.get("mac_pitch_factor", "1.0"))
            ff_cmd = ["ffmpeg", "-y", "-i", str(aiff_path)]
            if abs(pitch_factor - 1.0) > 0.02:
                inv_tempo = max(0.5, min(2.0, 1.0 / pitch_factor))
                ff_cmd.extend(
                    [
                        "-af",
                        f"asetrate=22050*{pitch_factor:.3f},aresample=48000,atempo={inv_tempo:.3f}",
                    ]
                )
            ff_cmd.extend(["-acodec", "libmp3lame", "-b:a", "192k", str(raw_mp3)])
            subprocess.run(ff_cmd, check=True, capture_output=True)
            aiff_path.unlink(missing_ok=True)
            if raw_mp3.exists() and raw_mp3.stat().st_size > 1024:
                _master_voice_clip(raw_mp3, output_path)
                raw_mp3.unlink(missing_ok=True)
                return output_path
            raw_mp3.unlink(missing_ok=True)
        except Exception:
            aiff_path.unlink(missing_ok=True)
            raw_mp3.unlink(missing_ok=True)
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
        dialogue = _EMOTION_TAG_RE.sub("", shot.dialogue.strip()).strip()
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
