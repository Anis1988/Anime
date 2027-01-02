from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
import wave
from pathlib import Path
from typing import Any, Optional

from models import Shot, VoiceEngine, VoicePresetId
from services.ocr_engine import strip_scene_headers_from_text
from services.sound_fx import SceneMood

BACKEND_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_ROOT.parent
TTS_PYTHON = BACKEND_ROOT / ".tts_venv" / "bin" / "python"
QWEN3_WORKER = Path(__file__).resolve().parent / "qwen3_worker.py"
QWEN3_MODEL_DIR = BACKEND_ROOT / "storage" / "qwen3_tts_voicedesign_8bit"
QWEN3_BASE_MODEL_DIR = BACKEND_ROOT / "storage" / "qwen3_tts_base_8bit"
CHATTERBOX_WORKER = Path(__file__).resolve().parent / "chatterbox_worker.py"
CHATTERBOX_MODEL_DIR = BACKEND_ROOT / "storage" / "chatterbox_mlx"
VOICE_ANCHOR_DIR = BACKEND_ROOT / "storage" / "voice_anchors"
KOKORO_WORKER = Path(__file__).resolve().parent / "kokoro_worker.py"
KOKORO_MODEL = BACKEND_ROOT / "storage" / "kokoro_models" / "kokoro-v1.0.onnx"
KOKORO_VOICES = BACKEND_ROOT / "storage" / "kokoro_models" / "voices-v1.0.bin"
VOICE_CACHE_DIR = BACKEND_ROOT / "storage" / "voice_cache"
VOICE_CACHE_VERSION = "v6_emotion_director"

# Studio-grade Kokoro-82M human voices (100% local on Apple Silicon)
# paired with scene-aware alternate voices + Edge-TTS fallback.
VOICE_MAP: dict[VoicePresetId, dict[str, str]] = {
    "protagonist": {
        "category": "Male (Adult & Heroes)",
        "kokoro_voice": "am_fenrir",
        "kokoro_battle_voice": "am_onyx",
        "kokoro_speed": "0.98",
        "edge_voice": "en-US-ChristopherNeural",
        "fallback_voice": "en-US-SteffanNeural",
        "mac_voice": "Daniel",
        "mac_pitch_factor": "0.95",
        "label": "Shonen Hero (Bold Deep Male)",
    },
    "male": {
        "category": "Male (Adult & Heroes)",
        "kokoro_voice": "am_fenrir",
        "kokoro_battle_voice": "am_onyx",
        "kokoro_speed": "0.95",
        "edge_voice": "en-US-ChristopherNeural",
        "fallback_voice": "en-US-BrianMultilingualNeural",
        "mac_voice": "Daniel",
        "mac_pitch_factor": "0.95",
        "label": "Male Adult (Rich Baritone)",
    },
    "male_deep": {
        "category": "Male (Adult & Heroes)",
        "kokoro_voice": "am_onyx",
        "kokoro_battle_voice": "am_onyx",
        "kokoro_speed": "0.91",
        "edge_voice": "en-US-ChristopherNeural",
        "fallback_voice": "en-GB-RyanNeural",
        "mac_voice": "Daniel",
        "mac_pitch_factor": "0.88",
        "label": "Male Titan (Ultra-Deep Bass)",
    },
    "male_calm": {
        "category": "Male (Adult & Heroes)",
        "kokoro_voice": "am_michael",
        "kokoro_battle_voice": "am_fenrir",
        "kokoro_speed": "0.96",
        "edge_voice": "en-US-BrianMultilingualNeural",
        "fallback_voice": "en-US-SteffanNeural",
        "mac_voice": "Daniel",
        "mac_pitch_factor": "0.98",
        "label": "Male Noble (Smooth & Calm)",
    },
    "mentor": {
        "category": "Elder, Villain & Monster",
        "kokoro_voice": "am_onyx",
        "kokoro_battle_voice": "am_onyx",
        "kokoro_speed": "0.88",
        "edge_voice": "en-US-ChristopherNeural",
        "fallback_voice": "en-GB-RyanNeural",
        "mac_voice": "Daniel",
        "mac_pitch_factor": "0.90",
        "label": "Old Man / Elder (Gruff Veteran)",
    },
    "rival": {
        "category": "Elder, Villain & Monster",
        "kokoro_voice": "bm_george",
        "kokoro_battle_voice": "am_onyx",
        "kokoro_speed": "0.92",
        "edge_voice": "en-GB-RyanNeural",
        "fallback_voice": "en-US-ChristopherNeural",
        "mac_voice": "Oliver",
        "mac_pitch_factor": "0.94",
        "label": "Villain / Rival (Cold Deep)",
    },
    "female_lead": {
        "category": "Female (Adult & Heroines)",
        "kokoro_voice": "af_bella",
        "kokoro_battle_voice": "af_bella",
        "kokoro_speed": "1.00",
        "edge_voice": "en-US-EmmaMultilingualNeural",
        "fallback_voice": "en-US-AvaMultilingualNeural",
        "mac_voice": "Samantha",
        "mac_pitch_factor": "1.0",
        "label": "Female Heroine (Strong & Clear)",
    },
    "female": {
        "category": "Female (Adult & Heroines)",
        "kokoro_voice": "af_heart",
        "kokoro_battle_voice": "af_bella",
        "kokoro_speed": "0.98",
        "edge_voice": "en-US-AvaMultilingualNeural",
        "fallback_voice": "en-US-EmmaMultilingualNeural",
        "mac_voice": "Samantha",
        "mac_pitch_factor": "1.0",
        "label": "Female Adult (Warm Natural)",
    },
    "female_mature": {
        "category": "Female (Adult & Heroines)",
        "kokoro_voice": "bf_emma",
        "kokoro_battle_voice": "af_bella",
        "kokoro_speed": "0.94",
        "edge_voice": "en-GB-SoniaNeural",
        "fallback_voice": "en-US-AvaMultilingualNeural",
        "mac_voice": "Samantha",
        "mac_pitch_factor": "0.94",
        "label": "Female Queen / Mature (Poised)",
    },
    "female_soft": {
        "category": "Female (Adult & Heroines)",
        "kokoro_voice": "af_sarah",
        "kokoro_battle_voice": "af_heart",
        "kokoro_speed": "0.96",
        "edge_voice": "en-US-JennyNeural",
        "fallback_voice": "en-US-AvaMultilingualNeural",
        "mac_voice": "Samantha",
        "mac_pitch_factor": "1.02",
        "label": "Female Gentle (Soft & Emotional)",
    },
    "little_boy": {
        "category": "Young & Kids",
        "kokoro_voice": "am_puck",
        "kokoro_battle_voice": "am_puck",
        "kokoro_speed": "1.05",
        "edge_voice": "en-GB-MaisieNeural",
        "fallback_voice": "en-US-AnaNeural",
        "mac_voice": "Junior",
        "mac_pitch_factor": "1.10",
        "label": "Young Boy (Energetic Kid)",
    },
    "little_girl": {
        "category": "Young & Kids",
        "kokoro_voice": "af_sky",
        "kokoro_battle_voice": "af_nova",
        "kokoro_speed": "1.04",
        "edge_voice": "en-US-AnaNeural",
        "fallback_voice": "en-GB-MaisieNeural",
        "mac_voice": "Samantha",
        "mac_pitch_factor": "1.18",
        "label": "Young Girl (Bright Kid)",
    },
    "sidekick": {
        "category": "Young & Kids",
        "kokoro_voice": "af_nova",
        "kokoro_battle_voice": "af_nova",
        "kokoro_speed": "1.05",
        "edge_voice": "en-US-AriaNeural",
        "fallback_voice": "en-US-JennyNeural",
        "mac_voice": "Samantha",
        "mac_pitch_factor": "1.04",
        "label": "Teen Sidekick (Lively Youth)",
    },
    "monster": {
        "category": "Elder, Villain & Monster",
        "kokoro_voice": "am_onyx",
        "kokoro_battle_voice": "am_onyx",
        "kokoro_speed": "0.84",
        "edge_voice": "en-GB-RyanNeural",
        "fallback_voice": "en-US-ChristopherNeural",
        "mac_voice": "Daniel",
        "mac_pitch_factor": "0.68",
        "label": "Monster / Demon / Beast (FX)",
    },
    "narrator": {
        "category": "Elder, Villain & Monster",
        "kokoro_voice": "am_onyx",
        "kokoro_battle_voice": "am_onyx",
        "kokoro_speed": "0.92",
        "edge_voice": "en-US-ChristopherNeural",
        "fallback_voice": "en-US-BrianMultilingualNeural",
        "mac_voice": "Daniel",
        "mac_pitch_factor": "0.94",
        "label": "Narrator (Epic Storyteller)",
    },
}

_MONSTER_RE = re.compile(
    r"\b(monster|beast|demon|dragon|leviathan|goblin|orc|titan|kaiju|creature|shadow\s+beast|fiend|golem|hydra|roar|growl|devour|flesh)\b",
    re.IGNORECASE,
)
_ELDER_RE = re.compile(
    r"\b(old\s+man|elder|grandfather|grandpa|sage|veteran|archmage|wise\s+man|old\s+warrior|mentor|commander|general|old\s+bones|my\s+boy|young\s+one|foolish\s+child|in\s+my\s+youth|years\s+of\s+war)\b",
    re.IGNORECASE,
)
_LITTLE_GIRL_RE = re.compile(
    r"\b(little\s+girl|young\s+girl|baby\s+girl|daughter|little\s+sister|schoolgirl|pepper|mina)\b",
    re.IGNORECASE,
)
_LITTLE_BOY_RE = re.compile(
    r"\b(little\s+boy|young\s+boy|baby\s+boy|son|little\s+brother|schoolboy|kiddo|kaito)\b",
    re.IGNORECASE,
)
_RIVAL_RE = re.compile(
    r"\b(vael|villain|overlord|antagonist|demon\s+lord|dark\s+lord|boss|rival)\b",
    re.IGNORECASE,
)
_FEMALE_RE = re.compile(
    r"\b(female|woman|girl|lady|queen|princess|witch|sister|mother|mom|mama|miss|mrs|ms|madam|goddess|heroine|sora|emma|hana|yuki|sakura|soyeon|jiyeon|alice|anna|emily|sarah|lisa|chloe|luna|elara|lyra|aria)\b",
    re.IGNORECASE,
)
_MALE_RE = re.compile(
    r"\b(male|man|guy|gentleman|king|prince|brother|father|dad|papa|sir|lord|master|mr|hero|warrior|jin|sung|kenji|ren|haru|minho|taehyung|alex|john|david|marcus|leo|kai|cassian|kael|darius|garrick|thorne)\b",
    re.IGNORECASE,
)

DIRECTOR_EMOTIONS = (
    "calm",
    "whisper",
    "angry",
    "heartbroken",
    "sarcastic",
    "excited",
    "dramatic",
)

_EMOTION_TAG_RE = re.compile(
    r"^\s*\[(excited|angry|shout|battle|whisper|sad|heartbroken|sarcastic|calm|epic|dramatic|monster)\]\s*",
    re.IGNORECASE,
)

_EMOTION_CANON_MAP: dict[str, str] = {
    "shout": "angry",
    "battle": "angry",
    "sad": "heartbroken",
    "epic": "dramatic",
}

_EMOTION_PAUSE_SEC: dict[str, float] = {
    "heartbroken": 0.42,
    "dramatic": 0.38,
    "whisper": 0.32,
    "monster": 0.30,
    "sarcastic": 0.26,
    "calm": 0.24,
    "angry": 0.12,
    "excited": 0.12,
}


def extract_line_emotion(text: str) -> tuple[str, str]:
    """Extract a leading `[emotion]` tag, returning `(canonical_emotion, remaining_text)`."""
    raw = (text or "").strip()
    m = _EMOTION_TAG_RE.match(raw)
    if not m:
        return "", raw
    raw_tag = m.group(1).lower()
    canon = _EMOTION_CANON_MAP.get(raw_tag, raw_tag)
    return canon, raw[m.end() :].strip()


def get_emotion_pause_sec(emotion: str, default_pause: float = 0.18) -> float:
    """Return natural dramatic beat pause (seconds) following a line with `emotion`."""
    return _EMOTION_PAUSE_SEC.get((emotion or "").strip().lower(), default_pause)
_BATTLE_WORDS_RE = re.compile(
    r"\b(look out|watch out|run|impossible|hold on|strike|bind|sever|now|hurry|stop|eclipse fang|dawnbreak|crimson seal|tidal cleave|attack|die|destroy)\b",
    re.IGNORECASE,
)
_EMOTIONAL_WORDS_RE = re.compile(
    r"\b(thank you|it is over|we did it|going home|please|sorry|forgive|never turn red|heart for it|dawn belongs|finally ended)\b",
    re.IGNORECASE,
)
_DRAMATIC_WORDS_RE = re.compile(
    r"\b(ten years ago|stay close|silence|throne|abyss|darkness|eternal night|something far older|last seal|no turning back)\b",
    re.IGNORECASE,
)


class _Qwen3Client:
    """Thread-safe persistent Apple Silicon MLX client for Qwen3-TTS 1.7B (VoiceDesign & Base Cloning)."""

    def __init__(self, model_dir: Path) -> None:
        self._model_dir = model_dir
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[str]] = None
        self._disabled = False

    def available(self) -> bool:
        return (
            not self._disabled
            and TTS_PYTHON.exists()
            and QWEN3_WORKER.exists()
            and (self._model_dir / "model.safetensors").exists()
        )

    def _ensure_started(self) -> bool:
        if not self.available():
            return False
        if self._proc is not None and self._proc.poll() is None:
            return True
        try:
            self._proc = subprocess.Popen(
                [str(TTS_PYTHON), str(QWEN3_WORKER), str(self._model_dir)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
            ready_line = self._proc.stdout.readline() if self._proc.stdout else ""
            data = json.loads(ready_line) if ready_line.strip() else {}
            if not data.get("ready"):
                err = str(data.get("error", "")).lower()
                if "metal" in err:
                    self._disabled = True
                self._proc = None
                return False
            return True
        except Exception:
            self._proc = None
            return False

    def _send(self, payload: dict, out_wav: Path) -> bool:
        with self._lock:
            if not self._ensure_started() or not self._proc or not self._proc.stdin or not self._proc.stdout:
                return False
            try:
                self._proc.stdin.write(json.dumps(payload) + "\n")
                self._proc.stdin.flush()
                resp_line = self._proc.stdout.readline()
                if not resp_line:
                    self._proc = None
                    return False
                resp = json.loads(resp_line)
                return bool(resp.get("ok")) and out_wav.exists() and out_wav.stat().st_size > 1024
            except Exception:
                self._proc = None
                return False

    def synthesize(self, text: str, instruct: str, out_wav: Path, temperature: float = 0.85) -> bool:
        return self._send(
            {
                "text": text,
                "instruct": instruct,
                "language": "English",
                "temperature": temperature,
                "out_path": str(out_wav),
            },
            out_wav,
        )

    def clone(
        self,
        text: str,
        ref_audio: Path,
        ref_text: str,
        out_wav: Path,
        temperature: float = 0.78,
    ) -> bool:
        return self._send(
            {
                "text": text,
                "ref_audio": str(ref_audio),
                "ref_text": ref_text,
                "language": "English",
                "temperature": temperature,
                "out_path": str(out_wav),
            },
            out_wav,
        )


class _ChatterboxClient:
    """Thread-safe persistent Apple Silicon MLX client for Chatterbox Expressive TTS."""

    def __init__(self, model_dir: Path) -> None:
        self._model_dir = model_dir
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[str]] = None
        self._disabled = False

    def available(self) -> bool:
        return (
            not self._disabled
            and TTS_PYTHON.exists()
            and CHATTERBOX_WORKER.exists()
            and (self._model_dir / "model.safetensors").exists()
        )

    def _ensure_started(self) -> bool:
        if not self.available():
            return False
        if self._proc is not None and self._proc.poll() is None:
            return True
        try:
            self._proc = subprocess.Popen(
                [str(TTS_PYTHON), str(CHATTERBOX_WORKER), str(self._model_dir)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
            ready_line = self._proc.stdout.readline() if self._proc.stdout else ""
            data = json.loads(ready_line) if ready_line.strip() else {}
            if not data.get("ready"):
                err = str(data.get("error", "")).lower()
                if "metal" in err:
                    self._disabled = True
                self._proc = None
                return False
            return True
        except Exception:
            self._proc = None
            return False

    def synthesize(
        self,
        text: str,
        ref_audio: Optional[Path],
        out_wav: Path,
        exaggeration: float = 0.50,
        cfg_weight: float = 0.50,
        temperature: float = 0.75,
    ) -> bool:
        with self._lock:
            if not self._ensure_started() or not self._proc or not self._proc.stdin or not self._proc.stdout:
                return False
            payload: dict[str, Any] = {
                "text": text,
                "exaggeration": exaggeration,
                "cfg_weight": cfg_weight,
                "temperature": temperature,
                "lang_code": "en",
                "out_path": str(out_wav),
            }
            if ref_audio is not None:
                payload["ref_audio"] = str(ref_audio)
            try:
                self._proc.stdin.write(json.dumps(payload) + "\n")
                self._proc.stdin.flush()
                resp_line = self._proc.stdout.readline()
                if not resp_line:
                    self._proc = None
                    return False
                resp = json.loads(resp_line)
                return bool(resp.get("ok")) and out_wav.exists() and out_wav.stat().st_size > 1024
            except Exception:
                self._proc = None
                return False


_QWEN3 = _Qwen3Client(QWEN3_MODEL_DIR)
_QWEN3_BASE = _Qwen3Client(QWEN3_BASE_MODEL_DIR)
_CHATTERBOX = _ChatterboxClient(CHATTERBOX_MODEL_DIR)
_ANCHOR_LOCK = threading.Lock()

_VOICE_ANCHOR_LINES: dict[VoicePresetId, str] = {
    "female": "Listen closely to what I am saying. Every choice we make tonight will change everything.",
    "female_lead": "Do not look away now. I promised I would stand beside you until the very end.",
    "female_mature": "Control your temper and observe the room. Power belongs to those who stay composed.",
    "female_soft": "Please stay just a little longer. I am still afraid of losing this quiet moment.",
    "male": "Stand your ground and keep your eyes forward. We finish what we started tonight.",
    "male_deep": "You think steel alone can stop me. Step forward and witness true strength.",
    "male_calm": "There is no need to rush. Every move on this board has already been decided.",
    "protagonist": "I will not back down from anyone. Watch me break through every single wall ahead.",
    "little_girl": "Look over there! The lights are glowing brighter than I have ever seen before!",
    "little_boy": "Hey, wait up for me! I can run just as fast as the rest of you!",
    "rival": "How pathetic. You really believed you could challenge my throne with that resolve.",
    "mentor": "Remember your breathing, young one. A calm mind cuts deeper than any reckless blade.",
    "sidekick": "No way, did you actually pull that off?! That was the coolest thing ever!",
    "monster": "Tremble before the abyss. Your fragile world will crumble into shadow and ash.",
    "narrator": "In the silence before dawn, a single forgotten promise began to reshape the kingdom.",
}


def is_qwen3_voice_lock_available() -> bool:
    return _QWEN3_BASE.available()


def is_chatterbox_configured() -> bool:
    return _CHATTERBOX.available()


def resolve_custom_voice_anchor(
    speaker_name: str,
    custom_voice_anchors: Optional[dict[str, Any]] = None,
    character_aliases: Optional[dict[str, str]] = None,
    voice_preset: VoicePresetId = "male",
) -> Optional[tuple[Path, str, str]]:
    """
    Resolve a user-uploaded custom reference voice clip for `speaker_name` (honoring
    `character_aliases` so 'Mr Kang' finds 'Julian's uploaded clip).
    Returns `(wav_path, ref_text, cache_salt)` or None if no valid custom clip exists.
    """
    if not speaker_name or not custom_voice_anchors:
        return None
    cleaned = re.sub(r"\s*\([^)]*\)", "", speaker_name).strip()
    if not cleaned:
        return None

    def _norm_key(val: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", val.lower()).strip()

    cleaned_norm = _norm_key(cleaned)
    candidates = [cleaned_norm]
    if character_aliases:
        alias_norm = {
            _norm_key(k): _norm_key(v)
            for k, v in character_aliases.items()
            if k.strip() and v.strip()
        }
        mapped = alias_norm.get(cleaned_norm)
        if mapped and mapped != cleaned_norm:
            candidates.insert(0, mapped)

    anchor_norm: dict[str, Any] = {
        _norm_key(k): v for k, v in custom_voice_anchors.items() if k.strip()
    }
    entry = None
    for cand in candidates:
        entry = anchor_norm.get(cand)
        if entry is not None:
            break
    if entry is None:
        return None

    filename = entry.get("filename", "") if isinstance(entry, dict) else getattr(entry, "filename", "")
    ref_text = entry.get("ref_text", "") if isinstance(entry, dict) else getattr(entry, "ref_text", "")
    if not filename:
        return None

    wav_path = VOICE_ANCHOR_DIR / Path(str(filename)).name
    if not wav_path.exists() or wav_path.stat().st_size <= 4096:
        return None

    stat = wav_path.stat()
    final_ref_text = str(ref_text or "").strip() or _VOICE_ANCHOR_LINES.get(
        voice_preset, _VOICE_ANCHOR_LINES["male"]
    )
    cache_salt = f"custom:{wav_path.name}:{int(stat.st_mtime)}:{stat.st_size}:{hashlib.sha1(final_ref_text.encode('utf-8')).hexdigest()[:8]}"
    return wav_path, final_ref_text, cache_salt


def _canonical_anchor_speaker(speaker_name: str) -> str:
    """Strip emotion parentheticals and punctuation so one character always maps to one anchor."""
    base = re.sub(r"\s*\([^)]*\)", "", speaker_name or "").strip()
    base = re.sub(r"\s*[-:]\s*.*$", "", base).strip()
    return re.sub(r"[^a-z0-9]+", "_", base.lower()).strip("_")


def _ensure_voice_anchor(
    voice_preset: VoicePresetId,
    speaker_name: str = "",
) -> Optional[tuple[Path, str]]:
    """
    Return ONE persistent 3-5 second master reference clip `(wav_path, ref_text)` per
    `voice_preset` so every line assigned to that preset (regardless of alias like
    'Julian' vs 'Mr Kang' vs unnamed) clones from the EXACT same vocal anchor with
    zero timbre drift across the entire manhwa.
    """
    slug = f"preset_{voice_preset}"
    VOICE_ANCHOR_DIR.mkdir(parents=True, exist_ok=True)
    anchor_wav = VOICE_ANCHOR_DIR / f"{slug}.wav"
    anchor_meta = VOICE_ANCHOR_DIR / f"{slug}.json"

    with _ANCHOR_LOCK:
        if anchor_wav.exists() and anchor_wav.stat().st_size > 4096 and anchor_meta.exists():
            try:
                meta = json.loads(anchor_meta.read_text(encoding="utf-8"))
                ref_text = str(meta.get("ref_text", "")).strip()
                if ref_text:
                    return anchor_wav, ref_text
            except (OSError, ValueError):
                pass

        if not _QWEN3.available():
            return None

        ref_text = _VOICE_ANCHOR_LINES.get(voice_preset, _VOICE_ANCHOR_LINES["male"])
        instruct = _build_voice_design_instruct(voice_preset, "normal")
        tmp_wav = anchor_wav.with_suffix(".tmp.wav")
        ok = _QWEN3.synthesize(ref_text, instruct, tmp_wav, temperature=0.72)
        if ok and tmp_wav.exists() and tmp_wav.stat().st_size > 4096:
            tmp_wav.replace(anchor_wav)
            anchor_meta.write_text(
                json.dumps(
                    {
                        "ref_text": ref_text,
                        "voice_preset": voice_preset,
                        "speaker_name": speaker_name.strip(),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            return anchor_wav, ref_text
        tmp_wav.unlink(missing_ok=True)
        return None


def _build_voice_design_instruct(
    voice_preset: VoicePresetId,
    mood: SceneMood,
    emotion: str = "",
) -> str:
    """Craft a cinematic English anime voice-acting direction for Qwen3-TTS VoiceDesign."""
    if voice_preset == "monster" or mood == "monster" or emotion == "monster":
        return (
            "A terrifying, monstrous, ultra-deep guttural demon beast growling slowly with a raspy, "
            "gravelly, inhuman menacing voice from the dark abyss, heavy breathing and dark power."
        )

    emotion_dir = {
        "whisper": "speaking in a hushed, intimate, breathy whisper with quiet tension and close-mic softness",
        "angry": "speaking with fierce anger, sharp intensity, raised voice projection, and raw anime confrontation energy",
        "heartbroken": "speaking with a fragile, heartbroken, tear-choked voice filled with quiet grief and trembling vulnerability",
        "sarcastic": "speaking with dry, cool, cutting sarcasm, mocking composure, and subtle biting emphasis",
        "calm": "speaking in a steady, relaxed, unhurried, deeply composed voice with calm assurance",
        "excited": "speaking with bright, rapid, breathless excitement and lively anime enthusiasm",
        "dramatic": "speaking with heavy, commanding theatrical weight, deliberate pacing, and tense standoff gravity",
    }.get((emotion or "").lower(), "")

    mood_dir = emotion_dir or {
        "battle": "delivering lines with fierce battle-hardened intensity, bold heroic projection, and gritty shonen anime dub power",
        "dramatic": "speaking with low, commanding dramatic weight, steel-nerved composure, and tense anime standoff energy",
        "emotional": "speaking with deep, restrained sincerity, warm resonant tone, and natural human emotion",
        "normal": "speaking with strong, confident, natural anime dubbing cadence, rich chest projection, and crisp studio clarity",
    }.get(mood, "speaking with strong, natural anime dubbing cadence and clear studio quality")

    base_map: dict[VoicePresetId, str] = {
        "female": "A realistic young adult woman in her twenties with a warm, expressive, natural American English anime dub voice",
        "female_lead": "A realistic young adult anime heroine with a clear, charismatic, emotionally expressive American English voice",
        "female_mature": "A commanding, poised mature woman in her late thirties with a rich, smooth, regal contralto anime dub voice",
        "female_soft": "A gentle, tender young woman with a soft, warm, deeply emotional anime voice and delicate breath",
        "male": "A bold, deeply masculine anime hero man in his late twenties with a rich, low baritone voice, strong chest resonance, slight rugged grit, and commanding English anime dub charisma",
        "male_deep": "A towering, ultra-deep masculine warrior with a booming bass-baritone chest voice, heavy gravitas, and intimidating shonen anime power",
        "male_calm": "A smooth, composed, deeply masculine noble swordsman with a calm, resonant baritone voice and effortless cool authority",
        "protagonist": "A fierce, deeply masculine shonen manga hero with a powerful, resonant low-baritone chest voice, heroic grit, sharp confidence, and iconic English anime dub lead intensity",
        "little_girl": "A realistic young girl around 9 years old with a bright, natural, genuine childlike voice",
        "little_boy": "A realistic young boy around 10 years old with a lively, authentic, natural childlike boy voice",
        "rival": "A cold, deeply masculine dark anime antagonist with a low, resonant bass-baritone voice, razor-sharp composure, and menacing aristocratic power",
        "mentor": "A rugged, deeply masculine weathered veteran warrior in his sixties with a booming bass-baritone voice, heavy gravelly rasp, and commanding elder anime mentor authority",
        "sidekick": "A lively, cheerful teenager with bright natural energy and expressive tone",
        "narrator": "A deep, resonant masculine cinematic anime narrator with a rich low-baritone voice and epic dark-fantasy storytelling gravity",
    }
    base = base_map.get(voice_preset, base_map["male"])
    return f"{base}, {mood_dir}."


class _KokoroClient:
    """Thread-safe persistent subprocess client for local Kokoro-82M synthesis."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[str]] = None

    def available(self) -> bool:
        return (
            TTS_PYTHON.exists()
            and KOKORO_WORKER.exists()
            and KOKORO_MODEL.exists()
            and KOKORO_VOICES.exists()
        )

    def _ensure_started(self) -> bool:
        if not self.available():
            return False
        if self._proc is not None and self._proc.poll() is None:
            return True
        try:
            self._proc = subprocess.Popen(
                [str(TTS_PYTHON), str(KOKORO_WORKER), str(KOKORO_MODEL), str(KOKORO_VOICES)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
            ready_line = self._proc.stdout.readline() if self._proc.stdout else ""
            data = json.loads(ready_line) if ready_line.strip() else {}
            return bool(data.get("ready"))
        except Exception:
            self._proc = None
            return False

    def synthesize(
        self,
        text: str,
        voice: str,
        speed: float,
        out_wav: Path,
        blend_voice: Optional[str] = None,
        blend_weight: float = 0.0,
    ) -> bool:
        with self._lock:
            if not self._ensure_started() or not self._proc or not self._proc.stdin or not self._proc.stdout:
                return False
            payload = {
                "text": text,
                "voice": voice,
                "speed": speed,
                "out_path": str(out_wav),
            }
            if blend_voice and blend_weight > 0.0:
                payload["blend_voice"] = blend_voice
                payload["blend_weight"] = blend_weight
            try:
                self._proc.stdin.write(json.dumps(payload) + "\n")
                self._proc.stdin.flush()
                resp_line = self._proc.stdout.readline()
                if not resp_line:
                    self._proc = None
                    return False
                resp = json.loads(resp_line)
                return bool(resp.get("ok")) and out_wav.exists() and out_wav.stat().st_size > 1024
            except Exception:
                self._proc = None
                return False


_KOKORO = _KokoroClient()


def detect_scene_mood(
    dialogue: str = "",
    voice_preset: VoicePresetId = "narrator",
    vfx: str = "none",
    camera_move: str = "push_in",
) -> SceneMood:
    """Automatically infer the scene's dramatic mood from dialogue, voice role, and visuals."""
    raw = dialogue.strip()
    emotion, _ = extract_line_emotion(raw)
    if emotion:
        if emotion == "monster":
            return "monster"
        if emotion in ("excited", "angry"):
            return "battle"
        if emotion in ("heartbroken", "calm", "whisper"):
            return "emotional"
        if emotion in ("dramatic", "sarcastic"):
            return "dramatic"

    if voice_preset == "monster":
        return "monster"
    if vfx in ("speed_lines", "impact_flash") or camera_move == "action_shake":
        return "battle"
    if raw.count("!") >= 2 or _BATTLE_WORDS_RE.search(raw):
        return "battle"
    if _EMOTIONAL_WORDS_RE.search(raw):
        return "emotional"
    if voice_preset == "rival" or vfx == "vignette" or camera_move == "dramatic_zoom" or _DRAMATIC_WORDS_RE.search(raw):
        return "dramatic"
    return "normal"


def normalize_dialogue_for_speech(text: str) -> tuple[str, float]:
    """
    Strip non-spoken Chapter/Scene headers, convert ALL-CAPS comic bubbles into
    natural sentence-cased English with breathing pauses so neural TTS delivers
    authentic human acting cadence.
    Returns (cleaned_text, speed_multiplier_delta).
    """
    raw = text.strip()
    if not raw:
        return "", 0.0

    speed_delta = 0.0
    emotion, stripped = extract_line_emotion(raw)
    if emotion:
        raw = stripped
        speed_delta = {
            "excited": 0.08,
            "angry": 0.08,
            "whisper": -0.09,
            "heartbroken": -0.09,
            "calm": -0.05,
            "sarcastic": -0.04,
            "dramatic": -0.08,
            "monster": -0.09,
        }.get(emotion, 0.0)

    raw = strip_scene_headers_from_text(raw)
    if not raw:
        return "", 0.0

    cleaned = re.sub(r"\s+", " ", raw)
    cleaned = cleaned.replace("...", ", ... ")
    cleaned = re.sub(r"\s+([,.!?])", r"\1", cleaned)

    # Convert ALL-CAPS comic bubbles to natural sentence case
    letters = [ch for ch in cleaned if ch.isalpha()]
    if letters and (sum(1 for ch in letters if ch.isupper()) / len(letters)) > 0.72:
        lower = cleaned.lower()
        parts = re.split(r"([.!?]+\s+)", lower)
        cased_parts: list[str] = []
        for idx, part in enumerate(parts):
            if idx % 2 == 0 and part:
                m = re.search(r"[a-z]", part)
                if m:
                    i = m.start()
                    part = part[:i] + part[i].upper() + part[i + 1 :]
            cased_parts.append(part)
        cleaned = "".join(cased_parts)
        cleaned = re.sub(r"\bi(?=(?:'[a-z]+)?\b)", "I", cleaned)
        for name in ("Ren", "Sora", "Mina", "Kaito", "Vael", "Lord Vael"):
            cleaned = re.sub(rf"\b{name.lower()}\b", name, cleaned)

    return cleaned.strip(), speed_delta


def _audio_encode_args(out_path: Path) -> list[str]:
    """Use lossless 48 kHz stereo PCM for .wav intermediates, 192k MP3 for browser previews."""
    if out_path.suffix.lower() == ".wav":
        return ["-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2"]
    return ["-c:a", "libmp3lame", "-b:a", "192k", "-ar", "48000", "-ac", "2"]


def _export_cached_audio(cache_wav: Path, output_path: Path) -> Path:
    """Materialize a cached lossless WAV into the requested destination (.wav copy or .mp3)."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.suffix.lower() == ".wav":
        if cache_wav != output_path:
            shutil.copyfile(cache_wav, output_path)
        return output_path
    if shutil.which("ffmpeg"):
        res = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(cache_wav),
                *_audio_encode_args(output_path),
                str(output_path),
            ],
            capture_output=True,
        )
        if res.returncode == 0 and output_path.exists() and output_path.stat().st_size > 1024:
            return output_path
    shutil.copyfile(cache_wav, output_path)
    return output_path


def _emotion_post_filters(emotion: str) -> str:
    """Subtle per-line acoustic shaping for explicit director emotion tags."""
    e = (emotion or "").lower()
    if e == "whisper":
        return "highpass=f=145,equalizer=f=4500:t=q:w=1.3:g=2.2,atempo=0.94,volume=0.72"
    if e == "heartbroken":
        return "equalizer=f=220:t=q:w=1.2:g=1.6,atempo=0.94,volume=0.92"
    if e == "sarcastic":
        return "equalizer=f=2800:t=q:w=1.4:g=1.6,atempo=0.96"
    if e == "angry":
        return "equalizer=f=3000:t=q:w=1.3:g=2.0,atempo=1.04,volume=1.06"
    if e == "excited":
        return "equalizer=f=3400:t=q:w=1.4:g=1.8,atempo=1.05,volume=1.04"
    if e == "calm":
        return "atempo=0.96,volume=0.95"
    if e == "dramatic":
        return "equalizer=f=150:t=q:w=1.2:g=1.4,atempo=0.95"
    return ""


def _master_voice_clip(
    raw_audio: Path,
    mastered_out: Path,
    voice_preset: VoicePresetId,
    mood: SceneMood,
    emotion: str = "",
) -> Path:
    """
    Apply studio-clean anime-dub vocal mastering via FFmpeg:
    - Trims leading/trailing dead air & adds 15ms de-click fade-in for crisp anime dub pacing.
    - Applies subtle per-line emotion delivery shaping (`whisper`, `angry`, `heartbroken`, etc.).
    - Keeps human voices studio-dry (no artificial metallic echo) with gentle EQ, de-essing,
      and smooth dynamics.
    - Applies dual-layer demonic pitch + cavern reverb FX strictly on `monster` (and subtle
      dark air on `rival`).
    - Outputs lossless 48 kHz PCM WAV when `mastered_out` is `.wav` (zero generation loss).
    """
    if not shutil.which("ffmpeg"):
        if raw_audio != mastered_out:
            shutil.copyfile(raw_audio, mastered_out)
        return mastered_out

    trim_and_declick = (
        "silenceremove=start_periods=1:start_duration=0.02:start_threshold=-45dB:detection=peak,"
        "areverse,"
        "silenceremove=start_periods=1:start_duration=0.02:start_threshold=-45dB:detection=peak,"
        "areverse,"
        "afade=t=in:st=0:d=0.015,"
        "apad=pad_dur=0.04"
    )
    emo_fx = _emotion_post_filters(emotion)
    emo_suffix = f",{emo_fx}" if emo_fx else ""
    enc = _audio_encode_args(mastered_out)

    if voice_preset == "monster" or mood == "monster" or emotion == "monster":
        # Dual-layer cinematic anime monster / demon voice FX
        fc = (
            f"[0:a]aresample=48000,{trim_and_declick},asplit=2[m1][m2];"
            "[m1]asetrate=48000*0.76,aresample=48000,atempo=1.315,"
            "equalizer=f=110:t=q:w=1.1:g=5.5,equalizer=f=2400:t=q:w=1.3:g=2.5[core];"
            "[m2]asetrate=48000*0.58,aresample=48000,atempo=1.724,"
            "lowpass=f=320,volume=0.40[sub];"
            "[core][sub]amix=inputs=2:normalize=0,"
            "aecho=0.85:0.75:45|95:0.30|0.16,"
            "acompressor=threshold=-18dB:ratio=2.8:attack=10:release=120:makeup=2.5,"
            "alimiter=limit=0.95[aout]"
        )
        cmd = ["ffmpeg", "-y", "-i", str(raw_audio), "-filter_complex", fc, "-map", "[aout]", *enc, str(mastered_out)]
    elif voice_preset == "rival":
        # Deep dramatic villain with clean dark presence and very subtle hall air
        af = (
            f"{trim_and_declick},"
            "highpass=f=70,"
            "equalizer=f=165:t=q:w=1.2:g=2.4,"
            "equalizer=f=2800:t=q:w=1.4:g=1.8,"
            "equalizer=f=7200:t=q:w=1.5:g=-1.6,"
            "aecho=0.92:0.88:28:0.08,"
            "acompressor=threshold=-20dB:ratio=2.2:attack=14:release=130:makeup=1.8"
            f"{emo_suffix},"
            "alimiter=limit=0.95"
        )
        cmd = ["ffmpeg", "-y", "-i", str(raw_audio), "-af", af, *enc, str(mastered_out)]
    elif voice_preset in ("male", "male_deep", "male_calm", "protagonist", "mentor", "narrator"):
        # Studio-dry masculine anime dubbing-booth mastering (rich chest + crisp clarity, zero echo)
        presence_gain = 2.2 if mood == "battle" else 1.6
        chest_gain = 3.0 if voice_preset in ("mentor", "male_deep") else 2.2
        af = (
            f"{trim_and_declick},"
            "highpass=f=65,"
            f"equalizer=f=135:t=q:w=1.1:g={chest_gain:.1f},"
            "equalizer=f=280:t=q:w=1.2:g=0.8,"
            f"equalizer=f=2900:t=q:w=1.3:g={presence_gain:.1f},"
            "equalizer=f=7200:t=q:w=1.5:g=-1.6,"
            "acompressor=threshold=-20dB:ratio=2.1:attack=14:release=130:makeup=1.8"
            f"{emo_suffix},"
            "alimiter=limit=0.95"
        )
        cmd = ["ffmpeg", "-y", "-i", str(raw_audio), "-af", af, *enc, str(mastered_out)]
    else:
        # Studio-dry warm female / youth anime dubbing-booth mastering (zero echo)
        presence_gain = 2.0 if mood == "battle" else 1.4
        warmth_gain = 1.6 if mood == "emotional" else 1.1
        af = (
            f"{trim_and_declick},"
            "highpass=f=85,"
            f"equalizer=f=240:t=q:w=1.2:g={warmth_gain:.1f},"
            f"equalizer=f=3100:t=q:w=1.4:g={presence_gain:.1f},"
            "equalizer=f=7400:t=q:w=1.5:g=-1.6,"
            "acompressor=threshold=-20dB:ratio=2.0:attack=15:release=135:makeup=1.6"
            f"{emo_suffix},"
            "alimiter=limit=0.95"
        )
        cmd = ["ffmpeg", "-y", "-i", str(raw_audio), "-af", af, *enc, str(mastered_out)]

    res = subprocess.run(cmd, capture_output=True)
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
    Automatically pick an appropriate voice preset based on speaker name, filename,
    or unambiguous dialogue cues (never mis-gendering a speaker because they say 'she/her').
    """
    clean_hint = re.sub(r"[_\-\.]+", " ", filename_hint)
    combined = f"{speaker_name} {clean_hint} {dialogue}".strip()
    if not combined:
        return "male"

    primary = f"{speaker_name} {clean_hint}".strip()
    if primary:
        if _MONSTER_RE.search(primary):
            return "monster"
        if _ELDER_RE.search(primary):
            return "mentor"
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

    # From dialogue alone, only infer clear non-gender-ambiguous archetypes
    if _MONSTER_RE.search(dialogue):
        return "monster"
    if _ELDER_RE.search(dialogue):
        return "mentor"
    if _RIVAL_RE.search(dialogue):
        return "rival"

    return "male"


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


# Curated Google AI Studio Gemini TTS prebuilt studio voices (override via backend/.env)
GEMINI_VOICE_MAP: dict[VoicePresetId, str] = {
    "protagonist": "Fenrir",   # Passionate, bold shonen manga hero
    "male": "Orus",            # Firm, deep masculine anime hero
    "male_deep": "Charon",     # Ultra-deep resonant bass warrior
    "male_calm": "Algieba",    # Smooth, poised noble swordsman
    "mentor": "Algenib",       # Gravelly, deep weathered elder
    "rival": "Charon",         # Low, cold commanding antagonist
    "female_lead": "Kore",     # Strong, firm anime heroine
    "female": "Aoede",         # Natural expressive woman
    "female_mature": "Gacrux", # Mature, poised queen/commander
    "female_soft": "Vindemiatrix", # Soft, gentle emotional woman
    "little_boy": "Puck",      # Lively youthful boy
    "little_girl": "Leda",     # Bright youthful girl
    "sidekick": "Zephyr",      # Bright energetic youth
    "monster": "Algenib",      # Gravelly base -> dual-layer demonic monster FX
    "narrator": "Rasalgethi",  # Cinematic deep storyteller
}

# Curated ElevenLabs premade Voice IDs per character archetype (override via backend/.env)
ELEVENLABS_VOICE_MAP: dict[VoicePresetId, str] = {
    "protagonist": "TxGEqnHWrfWFTfGW9XjX",   # Josh (deep resonant shonen hero)
    "male": "pNInz6obpgDQGcFmaJgB",          # Adam (deep masculine baritone)
    "male_deep": "N2lVS1w4EtoT3dr4eOWO",     # Callum (hoarse, intense deep male)
    "male_calm": "nPczCjzI2devNBz1zQrb",     # Brian (smooth resonant deep male)
    "mentor": "2EiwWnXFnvU5JabPnv8n",        # Clyde (deep raspy war-veteran elder)
    "rival": "onwK4e9ZLuTAKqWW03F9",         # Daniel (commanding aristocratic villain)
    "female_lead": "21m00Tcm4TlvDq8ikWAM",   # Rachel (expressive anime heroine)
    "female": "EXAVITQu4vr4xnSDxMaL",        # Sarah (warm natural woman)
    "female_mature": "XB0fDUnXU5powFXDhCwa", # Charlotte (mature poised female)
    "female_soft": "MF3mGyEYCl7XYWbV9V6O",   # Elli (soft emotional young woman)
    "little_boy": "TX3LPaxmHKxFdv7VOQHJ",    # Liam (youthful boy)
    "little_girl": "jBpfuIE2acCO8z3wKNLl",   # Gigi (bright childlike)
    "sidekick": "AZnzlk1XvdvUeBnXmlld",      # Domi (lively energetic youth)
    "monster": "2EiwWnXFnvU5JabPnv8n",       # Clyde raspy base -> dual-layer demonic monster FX
    "narrator": "pNInz6obpgDQGcFmaJgB",      # Adam (deep cinematic storyteller)
}


def _read_env_value(key: str) -> str:
    """Read a config key from os.environ or backend/.env (or project-root .env) live."""
    val = os.environ.get(key, "").strip()
    if val:
        return val
    for env_file in (BACKEND_ROOT / ".env", PROJECT_ROOT / ".env"):
        if not env_file.exists():
            continue
        try:
            for raw_line in env_file.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == key:
                    cleaned = v.strip().strip('"').strip("'")
                    if cleaned:
                        return cleaned
        except OSError:
            continue
    return ""


def is_gemini_tts_configured() -> bool:
    return bool(_read_env_value("GEMINI_API_KEY"))


def is_elevenlabs_configured() -> bool:
    return bool(_read_env_value("ELEVENLABS_API_KEY"))


def _try_gemini_tts_sync(
    text: str,
    voice_preset: VoicePresetId,
    mood: SceneMood,
    raw_out: Path,
) -> bool:
    api_key = _read_env_value("GEMINI_API_KEY")
    if not api_key:
        return False

    override_key = f"GEMINI_VOICE_{voice_preset.upper()}"
    voice_name = _read_env_value(override_key) or GEMINI_VOICE_MAP.get(
        voice_preset, GEMINI_VOICE_MAP["male"]
    )
    custom_model = _read_env_value("GEMINI_TTS_MODEL")
    candidate_models = (
        [custom_model]
        if custom_model
        else ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
    )

    payload = json.dumps(
        {
            "contents": [{"parts": [{"text": text}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {"voiceName": voice_name}
                    }
                },
            },
        }
    ).encode("utf-8")

    for model_id in candidate_models:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_id}:generateContent?key={api_key}"
        )
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            continue

        parts = (
            body.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [])
        )
        for part in parts:
            inline = part.get("inlineData") or part.get("inline_data")
            if not inline or not inline.get("data"):
                continue
            audio_bytes = base64.b64decode(inline["data"])
            if len(audio_bytes) <= 1024:
                continue
            mime = str(inline.get("mimeType") or inline.get("mime_type") or "").lower()
            if "l16" in mime or "pcm" in mime:
                rate_match = re.search(r"rate=(\d+)", mime)
                sr = int(rate_match.group(1)) if rate_match else 24000
                with wave.open(str(raw_out), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(sr)
                    wf.writeframes(audio_bytes)
            else:
                raw_out.write_bytes(audio_bytes)
            if raw_out.exists() and raw_out.stat().st_size > 1024:
                return True
    raw_out.unlink(missing_ok=True)
    return False


def _try_elevenlabs_tts_sync(
    text: str,
    voice_preset: VoicePresetId,
    mood: SceneMood,
    raw_out: Path,
) -> bool:
    api_key = _read_env_value("ELEVENLABS_API_KEY")
    if not api_key:
        return False

    override_key = f"ELEVENLABS_VOICE_{voice_preset.upper()}"
    voice_id = _read_env_value(override_key) or ELEVENLABS_VOICE_MAP.get(
        voice_preset, ELEVENLABS_VOICE_MAP["male"]
    )
    model_id = _read_env_value("ELEVENLABS_MODEL_ID") or "eleven_multilingual_v2"

    settings_by_mood: dict[str, dict[str, float | bool]] = {
        "battle": {"stability": 0.32, "similarity_boost": 0.80, "style": 0.65, "use_speaker_boost": True},
        "dramatic": {"stability": 0.45, "similarity_boost": 0.82, "style": 0.45, "use_speaker_boost": True},
        "emotional": {"stability": 0.38, "similarity_boost": 0.80, "style": 0.50, "use_speaker_boost": True},
        "monster": {"stability": 0.30, "similarity_boost": 0.75, "style": 0.70, "use_speaker_boost": True},
        "normal": {"stability": 0.48, "similarity_boost": 0.80, "style": 0.35, "use_speaker_boost": True},
    }
    payload = json.dumps(
        {
            "text": text,
            "model_id": model_id,
            "voice_settings": settings_by_mood.get(mood, settings_by_mood["normal"]),
        }
    ).encode("utf-8")

    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}?output_format=mp3_44100_128"
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "xi-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            audio_bytes = resp.read()
            if len(audio_bytes) > 1024:
                raw_out.write_bytes(audio_bytes)
                return True
    except (urllib.error.URLError, TimeoutError, OSError):
        raw_out.unlink(missing_ok=True)
    return False


async def _try_edge_tts(text: str, voice: str, rate_str: str, raw_out: Path) -> bool:
    import edge_tts

    kwargs: dict[str, str] = {"voice": voice}
    if rate_str != "+0%":
        kwargs["rate"] = rate_str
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
                await asyncio.sleep(0.3)
    return False


_PRESET_CHOICES = (
    "female_lead|female_mature|female_soft|female|"
    "male_deep|male_calm|male|protagonist|mentor|rival|"
    "monster|little_girl|little_boy|sidekick|narrator"
)
_PRESET_TURN_RE = re.compile(
    rf"^\s*\[(?:(?P<speaker>[^\]|]+?)\s*\|\s*)?(?P<preset>{_PRESET_CHOICES})\]\s*(?P<body>.+)$",
    re.IGNORECASE,
)


def parse_dialogue_turns_detailed(
    text: str,
    default_preset: VoicePresetId,
    default_speaker: str = "",
) -> list[tuple[VoicePresetId, str, str]]:
    """
    Parse single- or multi-speaker dialogue lines formatted as either
    `[SpeakerName|preset] dialogue` or `[preset] dialogue`.
    Returns a list of `(voice_preset, speaker_name, line_text)` tuples.
    """
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    has_preset_tags = any(_PRESET_TURN_RE.match(ln) for ln in lines)
    if not has_preset_tags:
        return [(default_preset, default_speaker.strip(), text.strip())]

    turns: list[tuple[VoicePresetId, str, str]] = []
    for ln in lines:
        m = _PRESET_TURN_RE.match(ln)
        if m:
            preset = m.group("preset").lower()
            sp = (m.group("speaker") or "").strip()
            if not sp and preset == default_preset:
                sp = default_speaker.strip()
            body = m.group("body").strip()
            if body:
                turns.append((preset, sp, body))  # type: ignore[arg-type]
        else:
            turns.append((default_preset, default_speaker.strip(), ln))
    return turns


def parse_dialogue_turns(
    text: str,
    default_preset: VoicePresetId,
) -> list[tuple[VoicePresetId, str]]:
    """
    Parse optional multi-speaker lines formatted as `[Speaker|preset] dialogue` or
    `[preset] dialogue` into `(voice_preset, line_text)` tuples.
    """
    return [(p, body) for p, _, body in parse_dialogue_turns_detailed(text, default_preset)]


def strip_preset_tags_preserve_emotion(text: str) -> str:
    """Strip `[Speaker|preset]` and `[preset]` tags while preserving `[emotion]` director tags."""
    out_lines: list[str] = []
    for raw_ln in text.splitlines():
        ln = raw_ln.strip()
        if not ln:
            continue
        m = _PRESET_TURN_RE.match(ln)
        if m:
            ln = m.group("body").strip()
        if ln:
            out_lines.append(ln)
    return " ".join(out_lines)


def strip_voice_tags_for_display(text: str) -> str:
    """Strip inline `[Speaker|preset]`, `[preset]`, and `[emotion]` tags cleanly for subtitles."""
    out_lines: list[str] = []
    for raw_ln in text.splitlines():
        ln = raw_ln.strip()
        if not ln:
            continue
        m = _PRESET_TURN_RE.match(ln)
        if m:
            ln = m.group("body").strip()
        ln = _EMOTION_TAG_RE.sub("", ln).strip()
        if ln:
            out_lines.append(ln)
    return " ".join(out_lines)


def _stitch_turn_clips(
    turn_paths: list[Path],
    output_path: Path,
    pause_sec: float = 0.18,
    pause_secs: Optional[list[float]] = None,
) -> Optional[Path]:
    """Concatenate multi-character voice turns with emotion-aware dramatic breath pauses."""
    if not turn_paths:
        return None
    if len(turn_paths) == 1:
        return _export_cached_audio(turn_paths[0], output_path)
    if not shutil.which("ffmpeg"):
        shutil.copyfile(turn_paths[0], output_path)
        return output_path

    cmd = ["ffmpeg", "-y"]
    for tp in turn_paths:
        cmd.extend(["-i", str(tp)])

    filter_parts: list[str] = []
    concat_inputs: list[str] = []
    for idx in range(len(turn_paths)):
        if idx < len(turn_paths) - 1:
            p_dur = (
                pause_secs[idx]
                if (pause_secs is not None and idx < len(pause_secs))
                else pause_sec
            )
            filter_parts.append(f"[{idx}:a]apad=pad_dur={max(0.05, p_dur):.2f}[t{idx}]")
            concat_inputs.append(f"[t{idx}]")
        else:
            concat_inputs.append(f"[{idx}:a]")
    fc = ";".join(filter_parts) + (";" if filter_parts else "") + f"{''.join(concat_inputs)}concat=n={len(turn_paths)}:v=0:a=1[aout]"
    cmd.extend(
        [
            "-filter_complex",
            fc,
            "-map",
            "[aout]",
            *_audio_encode_args(output_path),
            str(output_path),
        ]
    )
    res = subprocess.run(cmd, capture_output=True)
    if res.returncode == 0 and output_path.exists() and output_path.stat().st_size > 1024:
        return output_path
    shutil.copyfile(turn_paths[0], output_path)
    return output_path


async def synthesize_speech(
    text: str,
    voice_preset: VoicePresetId,
    output_path: Path,
    vfx: str = "none",
    camera_move: str = "push_in",
    voice_engine: VoiceEngine = "local",
    speaker_name: str = "",
    custom_voice_anchors: Optional[dict[str, Any]] = None,
    character_aliases: Optional[dict[str, str]] = None,
) -> Optional[Path]:
    """
    Synthesize genuinely natural, scene-aware human & monster anime dialogue
    (including multi-character `[preset] line` panels) across Chatterbox Expressive,
    Gemini TTS, ElevenLabs, Qwen3-TTS 1.7B Voice Lock (Base ICL), Qwen3-TTS VoiceDesign,
    Kokoro-82M, and Edge-TTS.
    """
    turns = parse_dialogue_turns_detailed(text, voice_preset, default_speaker=speaker_name)
    if not turns:
        return None
    if len(turns) == 1:
        turn_preset, turn_speaker, turn_text = turns[0]
        return await _synthesize_single_turn(
            turn_text,
            turn_preset,
            output_path,
            vfx=vfx,
            camera_move=camera_move,
            voice_engine=voice_engine,
            speaker_name=turn_speaker or speaker_name,
            custom_voice_anchors=custom_voice_anchors,
            character_aliases=character_aliases,
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    turn_files: list[Path] = []
    turn_pauses: list[float] = []
    try:
        for idx, (turn_preset, turn_speaker, turn_text) in enumerate(turns):
            # Keep per-turn intermediates lossless WAV so stitching has zero generation loss
            turn_out = output_path.with_name(f"{output_path.stem}_turn{idx:02d}.wav")
            resolved_speaker = turn_speaker or (speaker_name if turn_preset == voice_preset else "")
            turn_emotion, _ = extract_line_emotion(turn_text)
            res = await _synthesize_single_turn(
                turn_text,
                turn_preset,
                turn_out,
                vfx=vfx,
                camera_move=camera_move,
                voice_engine=voice_engine,
                speaker_name=resolved_speaker,
                custom_voice_anchors=custom_voice_anchors,
                character_aliases=character_aliases,
            )
            if res and res.exists():
                turn_files.append(res)
                turn_pauses.append(get_emotion_pause_sec(turn_emotion))
        return _stitch_turn_clips(turn_files, output_path, pause_secs=turn_pauses)
    finally:
        for tf in turn_files:
            if tf != output_path:
                tf.unlink(missing_ok=True)


async def _synthesize_single_turn(
    text: str,
    voice_preset: VoicePresetId,
    output_path: Path,
    vfx: str = "none",
    camera_move: str = "push_in",
    voice_engine: VoiceEngine = "local",
    speaker_name: str = "",
    custom_voice_anchors: Optional[dict[str, Any]] = None,
    character_aliases: Optional[dict[str, str]] = None,
) -> Optional[Path]:
    emotion, _ = extract_line_emotion(text)
    spoken_text, tag_speed_delta = normalize_dialogue_for_speech(text)
    if not spoken_text:
        return None

    mood = detect_scene_mood(text, voice_preset, vfx=vfx, camera_move=camera_move)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cfg = VOICE_MAP.get(voice_preset, VOICE_MAP["narrator"])

    custom_anchor = resolve_custom_voice_anchor(
        speaker_name,
        custom_voice_anchors=custom_voice_anchors,
        character_aliases=character_aliases,
        voice_preset=voice_preset,
    )
    anchor_salt = custom_anchor[2] if custom_anchor else "default"

    # Persistent lossless WAV voice cache: skips TTS & saves API credits on unchanged panels
    VOICE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if voice_engine == "chatterbox" and _CHATTERBOX.available():
        lock_tag = "chatterbox"
    elif voice_engine in ("local", "chatterbox") and _QWEN3_BASE.available():
        lock_tag = "lock"
    else:
        lock_tag = "std"
    cache_key = hashlib.sha256(
        f"{VOICE_CACHE_VERSION}|{lock_tag}|{voice_engine}|{voice_preset}|{anchor_salt}|{mood}|{emotion}|{spoken_text}".encode("utf-8")
    ).hexdigest()[:24]
    cache_wav = VOICE_CACHE_DIR / f"{cache_key}.wav"
    if cache_wav.exists() and cache_wav.stat().st_size > 4096:
        return _export_cached_audio(cache_wav, output_path)

    def _finalize_cached(raw_file: Path) -> Optional[Path]:
        tmp_wav = cache_wav.with_suffix(".tmp.wav")
        _master_voice_clip(raw_file, tmp_wav, voice_preset, mood, emotion=emotion)
        raw_file.unlink(missing_ok=True)
        if tmp_wav.exists() and tmp_wav.stat().st_size > 4096:
            tmp_wav.replace(cache_wav)
            return _export_cached_audio(cache_wav, output_path)
        tmp_wav.unlink(missing_ok=True)
        return None

    # Compute natural scene-aware speed
    base_speed = float(cfg.get("kokoro_speed", "1.0"))
    mood_delta = 0.0
    if tag_speed_delta != 0.0:
        mood_delta = tag_speed_delta
    elif mood == "battle":
        mood_delta = 0.06
    elif mood == "dramatic":
        mood_delta = -0.06
    elif mood == "emotional":
        mood_delta = -0.05
    elif mood == "monster":
        mood_delta = -0.08
    final_speed = max(0.75, min(1.22, base_speed + mood_delta))

    # 0a. Optional Cloud Studio: Google AI Studio Gemini TTS (auto-falls back to Qwen3)
    if voice_engine == "gemini" and is_gemini_tts_configured():
        gem_wav = output_path.with_suffix(".gemini.wav")
        ok = await asyncio.to_thread(
            _try_gemini_tts_sync,
            spoken_text,
            voice_preset,
            mood,
            gem_wav,
        )
        if ok:
            done = _finalize_cached(gem_wav)
            if done:
                return done
        gem_wav.unlink(missing_ok=True)

    # 0b. Optional Cloud Studio: ElevenLabs (auto-falls back to Qwen3 if key missing/error)
    if voice_engine == "elevenlabs" and is_elevenlabs_configured():
        el_mp3 = output_path.with_suffix(".elevenlabs.mp3")
        ok = await asyncio.to_thread(
            _try_elevenlabs_tts_sync,
            spoken_text,
            voice_preset,
            mood,
            el_mp3,
        )
        if ok:
            done = _finalize_cached(el_mp3)
            if done:
                return done
        el_mp3.unlink(missing_ok=True)

    # 0c. Expressive Local MLX: Chatterbox (clones custom clip or locked preset anchor; falls back to Qwen3)
    if voice_engine == "chatterbox" and _CHATTERBOX.available():
        cb_wav = output_path.with_suffix(".chatterbox.wav")
        ref_wav_for_cb: Optional[Path] = custom_anchor[0] if custom_anchor else None
        if ref_wav_for_cb is None:
            preset_anchor = await asyncio.to_thread(_ensure_voice_anchor, voice_preset, speaker_name)
            if preset_anchor is not None:
                ref_wav_for_cb = preset_anchor[0]
        emotion_cb_params: dict[str, tuple[float, float, float]] = {
            "angry": (0.84, 0.42, 0.82),
            "excited": (0.78, 0.45, 0.80),
            "heartbroken": (0.68, 0.38, 0.72),
            "dramatic": (0.64, 0.46, 0.74),
            "sarcastic": (0.56, 0.50, 0.75),
            "calm": (0.36, 0.58, 0.66),
            "whisper": (0.34, 0.62, 0.64),
            "monster": (0.82, 0.42, 0.80),
        }
        if emotion in emotion_cb_params:
            cb_exag, cb_cfg, cb_temp = emotion_cb_params[emotion]
        else:
            exag_map = {"battle": 0.74, "monster": 0.78, "dramatic": 0.62, "emotional": 0.58, "normal": 0.48}
            cb_exag = exag_map.get(mood, 0.48)
            cb_cfg = 0.50
            cb_temp = 0.78 if mood in ("battle", "monster") else 0.72
        ok = await asyncio.to_thread(
            _CHATTERBOX.synthesize,
            spoken_text,
            ref_wav_for_cb,
            cb_wav,
            cb_exag,
            cb_cfg,
            cb_temp,
        )
        if ok:
            done = _finalize_cached(cb_wav)
            if done:
                return done
        cb_wav.unlink(missing_ok=True)

    # 1a. Primary: Local Qwen3-TTS 1.7B Base Voice Cloning Lock (100% consistent character voice)
    qwen_wav = output_path.with_suffix(".qwen3.wav")
    if _QWEN3_BASE.available():
        if custom_anchor is not None:
            ref_wav, ref_text = custom_anchor[0], custom_anchor[1]
        else:
            anchor = await asyncio.to_thread(_ensure_voice_anchor, voice_preset, speaker_name)
            ref_wav, ref_text = anchor if anchor is not None else (None, "")
        if ref_wav is not None and ref_text:
            qwen_temp = {
                "angry": 0.72,
                "excited": 0.72,
                "heartbroken": 0.64,
                "whisper": 0.56,
                "calm": 0.58,
                "sarcastic": 0.66,
                "dramatic": 0.66,
            }.get(emotion, 0.68 if mood in ("battle", "monster") else 0.62)
            ok = await asyncio.to_thread(
                _QWEN3_BASE.clone,
                spoken_text,
                ref_wav,
                ref_text,
                qwen_wav,
                qwen_temp,
            )
            if ok:
                done = _finalize_cached(qwen_wav)
                if done:
                    return done
            qwen_wav.unlink(missing_ok=True)

    # 1b. Secondary Qwen3: Local Qwen3-TTS 1.7B VoiceDesign on Apple Silicon Metal GPU
    if _QWEN3.available():
        instruct = _build_voice_design_instruct(voice_preset, mood, emotion=emotion)
        ok = await asyncio.to_thread(
            _QWEN3.synthesize,
            spoken_text,
            instruct,
            qwen_wav,
            0.85 if mood in ("battle", "monster") else 0.78,
        )
        if ok:
            done = _finalize_cached(qwen_wav)
            if done:
                return done
        qwen_wav.unlink(missing_ok=True)

    # 2. Secondary: Local Kokoro-82M Neural Voice Acting (fast CPU fallback)
    # NEVER swap voice actor on battle/intense mood — keep exact same actor locked all episode!
    kokoro_voice = cfg["kokoro_voice"]
    raw_wav = output_path.with_suffix(".kokoro.wav")
    if _KOKORO.available():
        ok = await asyncio.to_thread(
            _KOKORO.synthesize,
            spoken_text,
            kokoro_voice,
            final_speed,
            raw_wav,
        )
        if ok:
            done = _finalize_cached(raw_wav)
            if done:
                return done
        raw_wav.unlink(missing_ok=True)

    # 3. Fallback: Verified Edge-TTS Neural voices
    raw_mp3 = output_path.with_suffix(".raw.mp3")
    rate_pct = int(round((final_speed - 1.0) * 100))
    rate_str = f"{max(-15, min(15, rate_pct)):+d}%"
    for voice_name in (cfg["edge_voice"], cfg.get("fallback_voice", "en-US-JennyNeural")):
        if await _try_edge_tts(spoken_text, voice_name, rate_str, raw_mp3):
            done = _finalize_cached(raw_mp3)
            if done:
                return done
    raw_mp3.unlink(missing_ok=True)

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
    srt_lines: list[str] = []
    ass_events: list[str] = []
    sub_idx = 1

    for shot, start_s, end_s in timeline_entries:
        dialogue = strip_voice_tags_for_display(shot.dialogue)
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


def synthesize_sync(
    text: str,
    voice_preset: VoicePresetId,
    output_path: Path,
    vfx: str = "none",
    camera_move: str = "push_in",
    voice_engine: VoiceEngine = "local",
    speaker_name: str = "",
    custom_voice_anchors: Optional[dict[str, Any]] = None,
    character_aliases: Optional[dict[str, str]] = None,
) -> Optional[Path]:
    return asyncio.run(
        synthesize_speech(
            text,
            voice_preset,
            output_path,
            vfx=vfx,
            camera_move=camera_move,
            voice_engine=voice_engine,
            speaker_name=speaker_name,
            custom_voice_anchors=custom_voice_anchors,
            character_aliases=character_aliases,
        )
    )
