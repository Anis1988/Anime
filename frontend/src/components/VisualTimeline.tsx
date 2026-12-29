import React, { useMemo, useState } from "react";
import { Clock, GripVertical, Layers, Minus, Plus, Sparkles } from "lucide-react";
import type { Shot } from "../types";

interface VisualTimelineProps {
  shots: Shot[];
  selectedShotId: string | null;
  onSelectShot: (shotId: string) => void;
  onReorderShots: (fromIndex: number, toIndex: number) => void;
  onTrimShotDuration: (shotId: string, deltaSec: number) => void;
}

function formatTotalRuntime(totalSec: number): string {
  const rounded = Math.max(0, Math.round(totalSec));
  const mins = Math.floor(rounded / 60);
  const secs = rounded % 60;
  return `${mins}:${secs.toString().padStart(2, "0")}`;
}

export const VisualTimeline: React.FC<VisualTimelineProps> = ({
  shots,
  selectedShotId,
  onSelectShot,
  onReorderShots,
  onTrimShotDuration,
}) => {
  const [dragIndex, setDragIndex] = useState<number | null>(null);
  const [dropIndex, setDropIndex] = useState<number | null>(null);

  const totalSec = useMemo(
    () => shots.reduce((sum, s) => sum + Math.max(1, s.duration_sec || 3.5), 0),
    [shots]
  );

  if (shots.length === 0) return null;

  return (
    <section
      aria-label="Visual Storyboard Timeline"
      className="flex h-[84px] shrink-0 items-center gap-2 border-t bg-studio-surface px-3 py-1.5"
    >
      {/* Left Runtime Summary */}
      <div className="flex w-28 shrink-0 flex-col justify-center rounded-md border bg-studio-canvas px-2.5 py-1.5">
        <div className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wide text-studio-muted">
          <Clock className="h-3 w-3 text-studio-cobalt" />
          Timeline
        </div>
        <div className="mt-0.5 flex items-baseline gap-1.5">
          <span className="font-mono text-sm font-bold text-studio-ink">
            {formatTotalRuntime(totalSec)}
          </span>
          <span className="text-[10px] text-studio-muted">{shots.length} shots</span>
        </div>
      </div>

      {/* Horizontal Scrollable Proportional Blocks */}
      <div className="flex min-w-0 flex-1 items-center gap-1.5 overflow-x-auto pb-0.5">
        {shots.map((shot, idx) => {
          const isSelected = shot.id === selectedShotId;
          const isDragTarget = dropIndex === idx && dragIndex !== null && dragIndex !== idx;
          const dur = Math.max(1, Number(shot.duration_sec || 3.5));
          const widthPx = Math.min(220, Math.max(116, Math.round(dur * 34)));
          const hasParticles = Boolean(shot.ambient_vfx && shot.ambient_vfx !== "none");

          return (
            <div
              key={shot.id}
              draggable
              onDragStart={(e) => {
                setDragIndex(idx);
                e.dataTransfer.effectAllowed = "move";
                e.dataTransfer.setData("text/plain", String(idx));
              }}
              onDragOver={(e) => {
                e.preventDefault();
                e.dataTransfer.dropEffect = "move";
                if (dropIndex !== idx) setDropIndex(idx);
              }}
              onDragLeave={() => {
                if (dropIndex === idx) setDropIndex(null);
              }}
              onDrop={(e) => {
                e.preventDefault();
                const from = dragIndex ?? Number(e.dataTransfer.getData("text/plain"));
                if (!Number.isNaN(from) && from !== idx) {
                  onReorderShots(from, idx);
                }
                setDragIndex(null);
                setDropIndex(null);
              }}
              onDragEnd={() => {
                setDragIndex(null);
                setDropIndex(null);
              }}
              onClick={() => onSelectShot(shot.id)}
              style={{ width: `${widthPx}px` }}
              className={`group relative flex h-[64px] shrink-0 cursor-pointer flex-col justify-between rounded-md border p-1.5 transition ${
                isSelected
                  ? "border-studio-cobalt bg-studio-cobalt/15 ring-1 ring-studio-cobalt/50"
                  : "border-studio-border bg-studio-canvas hover:border-studio-muted/60"
              } ${isDragTarget ? "border-l-2 border-l-amber-400" : ""} ${
                dragIndex === idx ? "opacity-45" : ""
              }`}
              title="Drag to reorder panel, or click +/- to trim duration"
            >
              {/* Top Row: Grip + Thumb + Label + Badges */}
              <div className="flex items-center gap-1.5 overflow-hidden">
                <GripVertical className="h-3 w-3 shrink-0 text-studio-muted/60 group-hover:text-studio-ink" />
                <img
                  src={shot.image_url}
                  alt={`Shot ${idx + 1}`}
                  className="h-7 w-7 shrink-0 rounded object-cover"
                  draggable={false}
                />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1">
                    <span className="text-[10px] font-bold text-studio-ink">#{idx + 1}</span>
                    {shot.parallax_25d && (
                      <span
                        title="2.5D Depth Parallax enabled"
                        className="flex items-center rounded bg-indigo-500/25 px-1 text-[9px] font-semibold text-indigo-300"
                      >
                        <Layers className="mr-0.5 h-2.5 w-2.5" />
                        2.5D
                      </span>
                    )}
                    {hasParticles && (
                      <span
                        title={`Particles: ${shot.ambient_vfx}`}
                        className="rounded bg-amber-500/20 px-1 text-[9px] text-amber-300"
                      >
                        <Sparkles className="h-2.5 w-2.5" />
                      </span>
                    )}
                  </div>
                  <div className="truncate text-[10px] text-studio-muted">
                    {shot.speaker_name.trim() || shot.voice_preset}
                  </div>
                </div>
              </div>

              {/* Bottom Row: Transition Pill + Quick +/- Duration Trim */}
              <div className="flex items-center justify-between gap-1">
                <span className="truncate text-[9px] uppercase tracking-wider text-studio-muted/80">
                  {shot.transition === "cut" ? "cut" : shot.transition.replace("_", " ")}
                </span>
                <div
                  className="flex items-center gap-0.5"
                  onClick={(e) => e.stopPropagation()}
                >
                  <button
                    type="button"
                    onClick={() => onTrimShotDuration(shot.id, -0.5)}
                    className="rounded bg-studio-elevated p-0.5 text-studio-muted hover:text-studio-ink"
                    title="Shorten panel by 0.5s"
                  >
                    <Minus className="h-2.5 w-2.5" />
                  </button>
                  <span className="w-7 text-center font-mono text-[10px] font-semibold text-studio-ink">
                    {dur.toFixed(1)}s
                  </span>
                  <button
                    type="button"
                    onClick={() => onTrimShotDuration(shot.id, 0.5)}
                    className="rounded bg-studio-elevated p-0.5 text-studio-muted hover:text-studio-ink"
                    title="Extend panel by 0.5s"
                  >
                    <Plus className="h-2.5 w-2.5" />
                  </button>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
};
