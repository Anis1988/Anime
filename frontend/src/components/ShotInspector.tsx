import React, { useState } from "react";
import { RefreshCw, ScanText, Volume2 } from "lucide-react";
import { api } from "../api";
import type {
  CameraMove,
  Episode,
  Shot,
  SubtitleStyle,
  TransitionType,
  VfxOverlay,
  VoiceOption,
  VoicePresetId,
} from "../types";

interface ShotInspectorProps {
  episode: Episode;
  shot: Shot | null;
  voices: VoiceOption[];
  hasUnsavedEdits: boolean;
  isRendering: boolean;
  onChangeShot: (updated: Shot) => void;
  onUpdateEpisode: (patch: Partial<Episode>) => void;
  onRender: () => void;
}

const CAMERA_OPTIONS: { value: CameraMove; label: string }[] = [
  { value: "push_in", label: "Slow Push-In" },
  { value: "pull_out", label: "Pull Out" },
  { value: "dramatic_zoom", label: "Dramatic Zoom" },
  { value: "pan_left", label: "Pan Left" },
  { value: "pan_right", label: "Pan Right" },
  { value: "vertical_reveal", label: "Vertical Reveal" },
  { value: "action_shake", label: "Impact Shake" },
  { value: "static", label: "Static" },
];

const VFX_OPTIONS: { value: VfxOverlay; label: string }[] = [
  { value: "none", label: "None" },
  { value: "speed_lines", label: "Speed Lines" },
  { value: "vignette", label: "Vignette" },
  { value: "letterbox", label: "Letterbox" },
  { value: "impact_flash", label: "Flash" },
];

const TRANSITION_OPTIONS: { value: TransitionType; label: string }[] = [
  { value: "cut", label: "Hard Cut" },
  { value: "crossfade", label: "Crossfade" },
  { value: "flash_white", label: "White Flash" },
  { value: "dip_to_black", label: "Dip to Black" },
];

export const ShotInspector: React.FC<ShotInspectorProps> = ({
  episode,
  shot,
  voices,
  hasUnsavedEdits,
  isRendering,
  onChangeShot,
  onUpdateEpisode,
  onRender,
}) => {
  const [previewing, setPreviewing] = useState(false);
  const [readingOcr, setReadingOcr] = useState(false);

  if (!shot) {
    return (
      <aside className="flex h-full w-64 shrink-0 items-center justify-center border-l bg-studio-surface p-5 text-center text-xs text-studio-muted">
        Click any panel on the left to edit its dialogue, voice, and effects.
      </aside>
    );
  }

  const update = <K extends keyof Shot>(key: K, value: Shot[K]) => {
    onChangeShot({ ...shot, [key]: value });
  };

  const handlePreviewVoice = async () => {
    if (!shot.dialogue.trim()) return;
    setPreviewing(true);
    try {
      const blob = await api.previewVoice(
        shot.dialogue,
        shot.voice_preset,
        episode.voice_engine ?? "local"
      );
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      audio.onended = () => URL.revokeObjectURL(url);
      await audio.play();
    } catch (err) {
      alert(err instanceof Error ? err.message : "Voice preview failed");
    } finally {
      setPreviewing(false);
    }
  };

  const handleReadBubble = async () => {
    setReadingOcr(true);
    try {
      const updated = await api.ocrShot(episode.id, shot.id);
      onChangeShot(updated);
    } catch (err) {
      alert(err instanceof Error ? err.message : "OCR failed");
    } finally {
      setReadingOcr(false);
    }
  };

  return (
    <aside className="flex h-full w-64 shrink-0 flex-col border-l bg-studio-surface">
      <div className="flex-1 space-y-3.5 overflow-y-auto p-3">
        {/* 1. Bubble Dialogue (Right at the top!) */}
        <div>
          <div className="mb-1 flex items-center justify-between">
            <label className="text-xs font-semibold text-studio-ink">Bubble Dialogue</label>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={readingOcr}
                onClick={handleReadBubble}
                className="flex items-center gap-0.5 text-[11px] text-studio-vermilion hover:underline disabled:opacity-40"
              >
                <ScanText className="h-3 w-3" />
                {readingOcr ? "..." : "OCR"}
              </button>
              <button
                type="button"
                disabled={previewing || !shot.dialogue.trim()}
                onClick={handlePreviewVoice}
                className="flex items-center gap-0.5 text-[11px] text-studio-cobalt hover:underline disabled:opacity-40"
              >
                <Volume2 className="h-3 w-3" />
                {previewing ? "..." : "Hear"}
              </button>
            </div>
          </div>
          <textarea
            rows={4}
            placeholder="Edit bubble text (updates live on preview)..."
            value={shot.dialogue}
            onChange={(e) => update("dialogue", e.target.value)}
            className="w-full rounded-md border bg-studio-canvas p-2 text-xs leading-relaxed text-studio-ink placeholder:text-studio-muted/50"
          />
        </div>

        {/* 2. Character Voice & Name */}
        <div className="space-y-2">
          <div>
            <label className="mb-1 block text-[11px] text-studio-muted">Character Voice</label>
            <select
              value={shot.voice_preset}
              onChange={(e) => update("voice_preset", e.target.value as VoicePresetId)}
              className="w-full rounded-md border bg-studio-canvas px-2 py-1.5 text-xs text-studio-ink"
            >
              {voices.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-[11px] text-studio-muted">Speaker Name</label>
            <input
              type="text"
              placeholder="Optional (e.g. Ren, Sora)"
              value={shot.speaker_name}
              onChange={(e) => update("speaker_name", e.target.value)}
              className="w-full rounded-md border bg-studio-canvas px-2 py-1.5 text-xs text-studio-ink placeholder:text-studio-muted/50"
            />
          </div>
        </div>

        {/* 3. Effects (1-Click Pills) */}
        <div className="border-t pt-3">
          <label className="mb-1.5 block text-[11px] font-semibold text-studio-ink">
            Panel Effect
          </label>
          <div className="flex flex-wrap gap-1">
            {VFX_OPTIONS.map((opt) => {
              const active = shot.vfx === opt.value;
              return (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => update("vfx", opt.value)}
                  className={`rounded px-2 py-1 text-[11px] font-medium transition ${
                    active
                      ? "bg-studio-cobalt text-white"
                      : "border bg-studio-canvas text-studio-muted hover:text-studio-ink"
                  }`}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>
        </div>

        {/* 4. Camera & Transition */}
        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="mb-1 block text-[11px] text-studio-muted">Camera</label>
            <select
              value={shot.camera_move}
              onChange={(e) => update("camera_move", e.target.value as CameraMove)}
              className="w-full rounded-md border bg-studio-canvas px-1.5 py-1.5 text-[11px] text-studio-ink"
            >
              {CAMERA_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-[11px] text-studio-muted">Transition</label>
            <select
              value={shot.transition}
              onChange={(e) => update("transition", e.target.value as TransitionType)}
              className="w-full rounded-md border bg-studio-canvas px-1.5 py-1.5 text-[11px] text-studio-ink"
            >
              {TRANSITION_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* 5. Subtitle Style */}
        <div className="border-t pt-3">
          <div className="mb-1.5 flex items-center justify-between">
            <label className="text-[11px] font-semibold text-studio-ink">Subtitles</label>
            <label className="flex cursor-pointer items-center gap-1 text-[11px] text-studio-muted">
              <input
                type="checkbox"
                checked={episode.burn_subtitles}
                onChange={(e) => onUpdateEpisode({ burn_subtitles: e.target.checked })}
                className="accent-studio-vermilion"
              />
              Show
            </label>
          </div>
          {episode.burn_subtitles && (
            <select
              value={episode.subtitle_style ?? "manga_ink"}
              onChange={(e) =>
                onUpdateEpisode({ subtitle_style: e.target.value as SubtitleStyle })
              }
              className="w-full rounded-md border bg-studio-canvas px-2 py-1.5 text-xs text-studio-ink"
            >
              <option value="manga_ink">Manga Style (No BG)</option>
              <option value="anime_clean">Anime Clean (No BG)</option>
              <option value="retro_gold">Retro Gold (No BG)</option>
            </select>
          )}
        </div>
      </div>

      {/* Sticky Apply & Update Video Button */}
      <div className="border-t p-3">
        <button
          type="button"
          disabled={isRendering || episode.shots.length === 0}
          onClick={onRender}
          className={`flex w-full items-center justify-center gap-1.5 rounded-md px-3 py-2 text-xs font-semibold transition disabled:opacity-40 ${
            hasUnsavedEdits
              ? "bg-amber-500 text-black hover:brightness-110"
              : "bg-studio-cobalt text-white hover:brightness-110"
          }`}
        >
          <RefreshCw className={`h-3.5 w-3.5 ${isRendering ? "animate-spin" : ""}`} />
          {isRendering
            ? "Updating Video..."
            : hasUnsavedEdits
              ? "Apply Edits to Video"
              : "Re-Render Video"}
        </button>
      </div>
    </aside>
  );
};
