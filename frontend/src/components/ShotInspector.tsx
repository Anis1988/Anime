import React, { useState } from "react";
import { ScanText, Volume2 } from "lucide-react";
import { api } from "../api";
import type {
  CameraMove,
  Shot,
  TransitionType,
  VfxOverlay,
  VoiceOption,
  VoicePresetId,
} from "../types";

interface ShotInspectorProps {
  episodeId: string;
  shot: Shot | null;
  voices: VoiceOption[];
  onChange: (updated: Shot) => void;
}

const CAMERA_OPTIONS: { value: CameraMove; label: string }[] = [
  { value: "push_in", label: "Slow Push-In" },
  { value: "pull_out", label: "Pull Out" },
  { value: "dramatic_zoom", label: "Dramatic Zoom" },
  { value: "pan_left", label: "Pan Left" },
  { value: "pan_right", label: "Pan Right" },
  { value: "vertical_reveal", label: "Vertical Reveal" },
  { value: "action_shake", label: "Action Impact Shake" },
  { value: "static", label: "Static Frame" },
];

const TRANSITION_OPTIONS: { value: TransitionType; label: string }[] = [
  { value: "cut", label: "Anime Hard Cut" },
  { value: "crossfade", label: "Crossfade" },
  { value: "flash_white", label: "White Flash" },
  { value: "dip_to_black", label: "Dip to Black" },
];

const VFX_OPTIONS: { value: VfxOverlay; label: string }[] = [
  { value: "none", label: "None" },
  { value: "speed_lines", label: "Anime Speed Lines" },
  { value: "impact_flash", label: "Impact Flash" },
  { value: "vignette", label: "Dramatic Vignette" },
  { value: "letterbox", label: "Cinema Letterbox" },
];

export const ShotInspector: React.FC<ShotInspectorProps> = ({
  episodeId,
  shot,
  voices,
  onChange,
}) => {
  const [previewing, setPreviewing] = useState(false);
  const [readingOcr, setReadingOcr] = useState(false);

  if (!shot) {
    return (
      <aside className="flex h-full w-80 shrink-0 items-center justify-center border-l bg-studio-surface p-6 text-center text-xs text-studio-muted">
        Select a panel from the left bin to direct its camera move, anime VFX, and character
        voice acting.
      </aside>
    );
  }

  const update = <K extends keyof Shot>(key: K, value: Shot[K]) => {
    onChange({ ...shot, [key]: value });
  };

  const handlePreviewVoice = async () => {
    if (!shot.dialogue.trim()) return;
    setPreviewing(true);
    try {
      const blob = await api.previewVoice(shot.dialogue, shot.voice_preset);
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
      const updated = await api.ocrShot(episodeId, shot.id);
      onChange(updated);
    } catch (err) {
      alert(err instanceof Error ? err.message : "Speech-bubble OCR failed");
    } finally {
      setReadingOcr(false);
    }
  };

  return (
    <aside className="flex h-full w-80 shrink-0 flex-col overflow-y-auto border-l bg-studio-surface p-4">
      <h2 className="font-display text-sm font-semibold text-studio-ink">Shot Director</h2>

      <div className="mt-4 space-y-4">
        <div>
          <label className="mb-1 block text-xs text-studio-muted">Camera choreography</label>
          <select
            value={shot.camera_move}
            onChange={(e) => update("camera_move", e.target.value as CameraMove)}
            className="w-full rounded-md border bg-studio-canvas px-2.5 py-2 text-xs text-studio-ink"
          >
            {CAMERA_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </div>

        <div className="grid grid-cols-2 gap-2.5">
          <div>
            <label className="mb-1 block text-xs text-studio-muted">Transition</label>
            <select
              value={shot.transition}
              onChange={(e) => update("transition", e.target.value as TransitionType)}
              className="w-full rounded-md border bg-studio-canvas px-2.5 py-2 text-xs text-studio-ink"
            >
              {TRANSITION_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="mb-1 block text-xs text-studio-muted">2D Anime VFX</label>
            <select
              value={shot.vfx}
              onChange={(e) => update("vfx", e.target.value as VfxOverlay)}
              className="w-full rounded-md border bg-studio-canvas px-2.5 py-2 text-xs text-studio-ink"
            >
              {VFX_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2.5">
          <div>
            <label className="mb-1 block text-xs text-studio-muted">
              Min duration ({shot.duration_sec.toFixed(1)}s)
            </label>
            <input
              type="range"
              min={1.5}
              max={15}
              step={0.5}
              value={shot.duration_sec}
              onChange={(e) => update("duration_sec", parseFloat(e.target.value))}
              className="w-full accent-studio-cobalt"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs text-studio-muted">
              Beat pause ({shot.pause_after_sec.toFixed(1)}s)
            </label>
            <input
              type="range"
              min={0}
              max={3}
              step={0.2}
              value={shot.pause_after_sec}
              onChange={(e) => update("pause_after_sec", parseFloat(e.target.value))}
              className="w-full accent-studio-cobalt"
            />
          </div>
        </div>

        <div className="border-t pt-4">
          <h3 className="mb-3 font-display text-xs font-semibold text-studio-ink">
            Voice Acting &amp; Dialogue
          </h3>

          <div className="space-y-3">
            <div>
              <label className="mb-1 block text-xs text-studio-muted">Character name</label>
              <input
                type="text"
                placeholder="e.g. Sung Jin-Woo, Narrator"
                value={shot.speaker_name}
                onChange={(e) => update("speaker_name", e.target.value)}
                className="w-full rounded-md border bg-studio-canvas px-2.5 py-1.5 text-xs text-studio-ink placeholder:text-studio-muted/50"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs text-studio-muted">Voice actor preset</label>
              <select
                value={shot.voice_preset}
                onChange={(e) => update("voice_preset", e.target.value as VoicePresetId)}
                className="w-full rounded-md border bg-studio-canvas px-2.5 py-2 text-xs text-studio-ink"
              >
                {voices.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <div className="mb-1 flex items-center justify-between gap-2">
                <label className="text-xs text-studio-muted">Dialogue / narration</label>
                <div className="flex items-center gap-2.5">
                  <button
                    type="button"
                    disabled={readingOcr}
                    onClick={handleReadBubble}
                    title="Auto-read speech bubbles from this panel using OCR"
                    className="flex items-center gap-1 text-[11px] font-medium text-studio-vermilion hover:underline disabled:opacity-40"
                  >
                    <ScanText className="h-3.5 w-3.5" />
                    {readingOcr ? "Reading..." : "Read bubble"}
                  </button>
                  <button
                    type="button"
                    disabled={previewing || !shot.dialogue.trim()}
                    onClick={handlePreviewVoice}
                    className="flex items-center gap-1 text-[11px] font-medium text-studio-cobalt hover:underline disabled:opacity-40"
                  >
                    <Volume2 className="h-3.5 w-3.5" />
                    {previewing ? "Synthesizing..." : "Preview voice"}
                  </button>
                </div>
              </div>
              <textarea
                rows={4}
                placeholder="Write the spoken line for this panel. Shot duration auto-expands to fit voice audio."
                value={shot.dialogue}
                onChange={(e) => update("dialogue", e.target.value)}
                className="w-full rounded-md border bg-studio-canvas p-2.5 text-xs leading-relaxed text-studio-ink placeholder:text-studio-muted/50"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs text-studio-muted">
                YouTube chapter marker (optional)
              </label>
              <input
                type="text"
                placeholder="e.g. Act II: The Dungeon Gate"
                value={shot.chapter_marker}
                onChange={(e) => update("chapter_marker", e.target.value)}
                className="w-full rounded-md border bg-studio-canvas px-2.5 py-1.5 text-xs text-studio-ink placeholder:text-studio-muted/50"
              />
            </div>
          </div>
        </div>
      </div>
    </aside>
  );
};
