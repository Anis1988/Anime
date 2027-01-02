export type AnimeStyle =
  | "shonen_vibrant"
  | "dark_seinen"
  | "ghibli_warm"
  | "cyberpunk_neon"
  | "original";

export type CameraMove =
  | "push_in"
  | "pull_out"
  | "pan_left"
  | "pan_right"
  | "vertical_reveal"
  | "webtoon_pan_down"
  | "action_shake"
  | "punch_zoom_shake"
  | "dramatic_zoom"
  | "static";

export type TransitionType = "cut" | "crossfade" | "flash_white" | "dip_to_black";

export type VfxOverlay = "none" | "speed_lines" | "impact_flash" | "vignette" | "letterbox";

export type AmbientVfx = "none" | "embers" | "rain" | "sakura" | "snow" | "speed_pulse";

export type AmbientAudio =
  | "auto"
  | "none"
  | "rain"
  | "clock_tick"
  | "gala_crowd"
  | "wind"
  | "fireplace"
  | "night_crickets";

export type SfxCue =
  | "auto"
  | "none"
  | "sword_slash"
  | "heavy_impact"
  | "whoosh"
  | "dramatic_boom"
  | "monster_roar"
  | "sparkle_chime"
  | "heartbeat";

export type AspectRatio = "16:9" | "9:16";

export type ResolutionPreset = "1080p" | "4k";

export type SubtitleStyle = "manga_ink" | "anime_clean" | "retro_gold";

export type VoiceEngine = "local" | "chatterbox" | "gemini" | "elevenlabs";

export type LineEmotion =
  | ""
  | "calm"
  | "whisper"
  | "angry"
  | "heartbroken"
  | "sarcastic"
  | "excited"
  | "dramatic";

export interface CustomVoiceAnchor {
  filename: string;
  audio_url: string;
  ref_text: string;
  duration_sec: number;
}

export interface CharacterPortrait {
  filename: string;
  image_url: string;
  visual_notes: string;
}

export type BgmMood = "auto" | "shonen_action" | "dark_fantasy" | "emotional_piano" | "none";

export type VoicePresetId =
  | "protagonist"
  | "male"
  | "male_deep"
  | "male_calm"
  | "mentor"
  | "rival"
  | "female_lead"
  | "female"
  | "female_mature"
  | "female_soft"
  | "little_boy"
  | "little_girl"
  | "sidekick"
  | "monster"
  | "narrator";

export interface Shot {
  id: string;
  image_filename: string;
  image_url: string;
  duration_sec: number;
  camera_move: CameraMove;
  transition: TransitionType;
  vfx: VfxOverlay;
  ambient_vfx?: AmbientVfx;
  ambient_audio?: AmbientAudio;
  parallax_25d?: boolean;
  sfx?: SfxCue;
  speaker_name: string;
  voice_preset: VoicePresetId;
  dialogue: string;
  pause_after_sec: number;
  chapter_marker: string;
}

export interface Episode {
  id: string;
  number: number;
  title: string;
  anime_style: AnimeStyle;
  aspect_ratio: AspectRatio;
  resolution: ResolutionPreset;
  fps: 24 | 30;
  burn_subtitles: boolean;
  word_captions?: boolean;
  subtitle_style?: SubtitleStyle;
  voice_engine?: VoiceEngine;
  bgm_mood?: BgmMood;
  bgm_filename: string | null;
  bgm_volume: number;
  auto_emotion_pacing?: boolean;
  speaker_focus?: boolean;
  use_hw_accel?: boolean;
  thumbnail_shot_id?: string | null;
  shots: Shot[];
  last_render_video_url: string | null;
  last_render_srt_url: string | null;
  last_render_thumb_url: string | null;
  last_render_elapsed_sec?: number | null;
  last_shorts_video_url?: string | null;
}

export interface RecommendedVisionModel {
  id: string;
  label: string;
  size_hint: string;
  installed?: boolean;
}

export interface VisionModelsInfo {
  ollama_running: boolean;
  installed_vision_models: string[];
  active_vision_model: string | null;
  recommended_vision_models: RecommendedVisionModel[];
}

export interface SeriesProject {
  id: string;
  title: string;
  description: string;
  vision_model?: string;
  voice_bible?: Record<string, VoicePresetId>;
  character_aliases?: Record<string, string>;
  custom_voice_anchors?: Record<string, CustomVoiceAnchor>;
  character_portraits?: Record<string, CharacterPortrait>;
  episodes: Episode[];
}

export interface RenderStatus {
  job_id: string;
  episode_id: string;
  status: "queued" | "rendering" | "completed" | "failed";
  progress: number;
  stage: string;
  elapsed_sec?: number;
  error: string | null;
  video_url: string | null;
  srt_url: string | null;
  thumbnail_url: string | null;
}

export interface VoiceOption {
  id: VoicePresetId;
  label: string;
  category?: string;
  edge_voice: string;
}

export interface SfxOption {
  id: SfxCue;
  label: string;
}

export interface AmbientAudioOption {
  id: AmbientAudio;
  label: string;
}

export interface YouTubePackage {
  title: string;
  description: string;
  tags: string[];
  chapters: string;
  estimated_duration_sec: number;
}

export interface HealthInfo {
  status: string;
  youtube_oauth_configured: boolean;
  qwen3_voice_lock_available?: boolean;
  chatterbox_configured?: boolean;
  gemini_tts_configured?: boolean;
  elevenlabs_configured?: boolean;
  ollama_running?: boolean;
  installed_vision_models?: string[];
  active_vision_model?: string | null;
  recommended_vision_models?: RecommendedVisionModel[];
  voices: VoiceOption[];
  sfx_options?: SfxOption[];
  ambient_audio_options?: AmbientAudioOption[];
}
