from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field

AnimeStyle = Literal[
    "shonen_vibrant",
    "dark_seinen",
    "ghibli_warm",
    "cyberpunk_neon",
    "original",
]

CameraMove = Literal[
    "push_in",
    "pull_out",
    "pan_left",
    "pan_right",
    "vertical_reveal",
    "webtoon_pan_down",
    "action_shake",
    "punch_zoom_shake",
    "dramatic_zoom",
    "static",
]

TransitionType = Literal["cut", "crossfade", "flash_white", "dip_to_black"]

VfxOverlay = Literal["none", "speed_lines", "impact_flash", "vignette", "letterbox"]

AmbientVfx = Literal["none", "embers", "rain", "sakura", "snow", "speed_pulse"]

AmbientAudio = Literal[
    "auto",
    "none",
    "rain",
    "clock_tick",
    "gala_crowd",
    "wind",
    "fireplace",
    "night_crickets",
]

SfxCue = Literal[
    "auto",
    "none",
    "sword_slash",
    "heavy_impact",
    "whoosh",
    "dramatic_boom",
    "monster_roar",
    "sparkle_chime",
    "heartbeat",
]

AspectRatio = Literal["16:9", "9:16"]

ResolutionPreset = Literal["1080p", "4k"]

SubtitleStyle = Literal["manga_ink", "anime_clean", "retro_gold"]

VoiceEngine = Literal["local", "chatterbox", "gemini", "elevenlabs"]

BgmMood = Literal["auto", "shonen_action", "dark_fantasy", "emotional_piano", "none"]

VoicePresetId = Literal[
    "protagonist",
    "male",
    "male_deep",
    "male_calm",
    "mentor",
    "rival",
    "female_lead",
    "female",
    "female_mature",
    "female_soft",
    "little_boy",
    "little_girl",
    "sidekick",
    "monster",
    "narrator",
]


class Shot(BaseModel):
    id: str
    image_filename: str
    image_url: str
    duration_sec: float = Field(default=4.0, ge=1.0, le=60.0)
    camera_move: CameraMove = "push_in"
    transition: TransitionType = "cut"
    vfx: VfxOverlay = "none"
    ambient_vfx: AmbientVfx = "none"
    ambient_audio: AmbientAudio = "auto"
    parallax_25d: bool = False
    sfx: SfxCue = "auto"
    speaker_name: str = ""
    voice_preset: VoicePresetId = "narrator"
    dialogue: str = ""
    pause_after_sec: float = Field(default=0.6, ge=0.0, le=5.0)
    chapter_marker: str = ""


class Episode(BaseModel):
    id: str
    number: int
    title: str
    anime_style: AnimeStyle = "shonen_vibrant"
    aspect_ratio: AspectRatio = "16:9"
    resolution: ResolutionPreset = "1080p"
    fps: Literal[24, 30] = 24
    burn_subtitles: bool = False
    word_captions: bool = False
    subtitle_style: SubtitleStyle = "manga_ink"
    voice_engine: VoiceEngine = "local"
    bgm_mood: BgmMood = "auto"
    bgm_filename: Optional[str] = None
    bgm_volume: float = Field(default=0.18, ge=0.0, le=1.0)
    auto_emotion_pacing: bool = True
    speaker_focus: bool = True
    use_hw_accel: bool = True
    thumbnail_shot_id: Optional[str] = None
    shots: list[Shot] = Field(default_factory=list)
    last_render_video_url: Optional[str] = None
    last_render_srt_url: Optional[str] = None
    last_render_thumb_url: Optional[str] = None
    last_render_path: Optional[str] = None
    last_thumb_path: Optional[str] = None
    last_srt_path: Optional[str] = None
    last_render_elapsed_sec: Optional[float] = None
    last_shorts_video_url: Optional[str] = None
    last_shorts_path: Optional[str] = None


class CustomVoiceAnchor(BaseModel):
    filename: str
    audio_url: str
    ref_text: str = ""
    duration_sec: float = 0.0


class CharacterPortrait(BaseModel):
    filename: str
    image_url: str
    visual_notes: str = ""


class SeriesProject(BaseModel):
    id: str = "default-series"
    title: str = "Untitled Manhwa Adaptation"
    description: str = "2D Anime adaptation produced with AniForge Studio."
    vision_model: str = "auto"
    voice_bible: dict[str, VoicePresetId] = Field(default_factory=dict)
    character_aliases: dict[str, str] = Field(default_factory=dict)
    custom_voice_anchors: dict[str, CustomVoiceAnchor] = Field(default_factory=dict)
    character_portraits: dict[str, CharacterPortrait] = Field(default_factory=dict)
    episodes: list[Episode] = Field(default_factory=list)


class RenderStatus(BaseModel):
    job_id: str
    episode_id: str
    status: Literal["queued", "rendering", "completed", "failed"]
    progress: int = 0
    stage: str = "Queued"
    elapsed_sec: float = 0.0
    error: Optional[str] = None
    video_url: Optional[str] = None
    srt_url: Optional[str] = None
    thumbnail_url: Optional[str] = None


class YouTubeDeployRequest(BaseModel):
    title: str
    description: str
    tags: list[str] = Field(default_factory=list)
    privacy_status: Literal["private", "unlisted", "public"] = "private"
    category_id: str = "1"  # Film & Animation
    mode: Literal["bundle", "direct_upload"] = "bundle"


class VoicePreviewRequest(BaseModel):
    text: str
    voice_preset: VoicePresetId = "narrator"
    voice_engine: VoiceEngine = "local"
    speaker_name: str = ""


class SfxPreviewRequest(BaseModel):
    sfx: SfxCue = "sword_slash"


class AmbientAudioPreviewRequest(BaseModel):
    ambient_audio: AmbientAudio = "rain"


class ThumbnailSelectRequest(BaseModel):
    shot_id: str


class ShortsRenderRequest(BaseModel):
    max_panels: int = Field(default=5, ge=1, le=12)
    burn_captions: bool = True
