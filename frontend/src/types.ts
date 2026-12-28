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
  | "action_shake"
  | "dramatic_zoom"
  | "static";

export type TransitionType = "cut" | "crossfade" | "flash_white" | "dip_to_black";

export type VfxOverlay = "none" | "speed_lines" | "impact_flash" | "vignette" | "letterbox";

export type AspectRatio = "16:9" | "9:16";

export type ResolutionPreset = "1080p" | "4k";

export type SubtitleStyle = "manga_ink" | "anime_clean" | "retro_gold";

export type VoiceEngine = "local" | "gemini" | "elevenlabs";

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
  subtitle_style?: SubtitleStyle;
  voice_engine?: VoiceEngine;
  bgm_mood?: BgmMood;
  bgm_filename: string | null;
  bgm_volume: number;
  shots: Shot[];
  last_render_video_url: string | null;
  last_render_srt_url: string | null;
  last_render_thumb_url: string | null;
  last_render_elapsed_sec?: number | null;
}

export interface SeriesProject {
  id: string;
  title: string;
  description: string;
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

export interface HealthInfo {
  status: string;
  youtube_oauth_configured: boolean;
  gemini_tts_configured?: boolean;
  elevenlabs_configured?: boolean;
  voices: VoiceOption[];
}
