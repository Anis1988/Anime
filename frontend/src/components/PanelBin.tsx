import React, { useRef, useState } from "react";
import { ArrowDown, ArrowUp, Copy, ScanText, Scissors, Trash2, Upload } from "lucide-react";
import type { Shot } from "../types";

interface PanelBinProps {
  shots: Shot[];
  selectedShotId: string | null;
  uploading: boolean;
  onSelectShot: (id: string) => void;
  onUploadPanels: (files: FileList, autoSlice: boolean, autoOcr: boolean) => void;
  onMoveShot: (index: number, direction: -1 | 1) => void;
  onDuplicateShot: (index: number) => void;
  onDeleteShot: (id: string) => void;
}

export const PanelBin: React.FC<PanelBinProps> = ({
  shots,
  selectedShotId,
  uploading,
  onSelectShot,
  onUploadPanels,
  onMoveShot,
  onDuplicateShot,
  onDeleteShot,
}) => {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [autoSlice, setAutoSlice] = useState(true);
  const [autoOcr, setAutoOcr] = useState(true);

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      onUploadPanels(e.target.files, autoSlice, autoOcr);
      e.target.value = "";
    }
  };

  return (
    <aside className="flex h-full w-72 shrink-0 flex-col border-r bg-studio-surface">
      <div className="border-b p-4">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="font-display text-sm font-semibold text-studio-ink">
            Manhwa Panels
          </h2>
          <span className="font-mono text-xs text-studio-muted">{shots.length} shots</span>
        </div>

        <input
          ref={inputRef}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          multiple
          onChange={handleFileChange}
          className="hidden"
        />

        <button
          type="button"
          disabled={uploading}
          onClick={() => inputRef.current?.click()}
          className="flex w-full items-center justify-center gap-2 rounded-md bg-studio-elevated px-3 py-2.5 text-sm font-medium text-studio-ink transition hover:bg-studio-border disabled:opacity-50"
        >
          <Upload className="h-4 w-4 text-studio-vermilion" />
          {uploading ? "Slicing & reading bubbles..." : "Import manhwa / comic pages"}
        </button>

        <label className="mt-3 flex cursor-pointer items-center gap-2 text-xs text-studio-muted">
          <input
            type="checkbox"
            checked={autoSlice}
            onChange={(e) => setAutoSlice(e.target.checked)}
            className="rounded border-studio-border bg-studio-canvas accent-studio-vermilion"
          />
          <Scissors className="h-3.5 w-3.5 text-studio-cobalt" />
          Auto-slice strips &amp; comic pages
        </label>

        <label className="mt-2 flex cursor-pointer items-center gap-2 text-xs text-studio-muted">
          <input
            type="checkbox"
            checked={autoOcr}
            onChange={(e) => setAutoOcr(e.target.checked)}
            className="rounded border-studio-border bg-studio-canvas accent-studio-vermilion"
          />
          <ScanText className="h-3.5 w-3.5 text-studio-vermilion" />
          Auto-read speech bubbles (OCR)
        </label>
      </div>

      <div className="flex-1 space-y-2 overflow-y-auto p-3">
        {shots.length === 0 ? (
          <div className="rounded-lg border border-dashed p-5 text-center text-xs leading-relaxed text-studio-muted">
            Drop vertical manhwa strips or individual panels here. Tall chapter strips are
            automatically split along white or black gutters into animated shots.
          </div>
        ) : (
          shots.map((shot, idx) => {
            const active = shot.id === selectedShotId;
            return (
              <div
                key={shot.id}
                onClick={() => onSelectShot(shot.id)}
                className={`group cursor-pointer rounded-lg border p-2 transition ${
                  active
                    ? "border-studio-cobalt bg-studio-elevated"
                    : "border-transparent bg-studio-canvas/60 hover:border-studio-border"
                }`}
              >
                <div className="flex gap-2.5">
                  <div className="relative h-16 w-20 shrink-0 overflow-hidden rounded bg-black">
                    <img
                      src={shot.image_url}
                      alt={`Shot ${idx + 1}`}
                      className="h-full w-full object-cover"
                    />
                    <span className="absolute left-1 top-1 rounded bg-black/75 px-1.5 py-0.5 font-mono text-[10px] text-studio-ink">
                      #{idx + 1}
                    </span>
                  </div>

                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-1">
                      <span className="truncate text-xs font-medium text-studio-ink">
                        {shot.speaker_name || shot.voice_preset}
                      </span>
                      <span className="font-mono text-[11px] text-studio-muted">
                        {shot.duration_sec.toFixed(1)}s
                      </span>
                    </div>

                    <p className="mt-1 line-clamp-2 text-[11px] text-studio-muted">
                      {shot.dialogue || "Silent visual beat"}
                    </p>

                    <div className="mt-1.5 flex items-center justify-between">
                      <span className="rounded bg-studio-surface px-1.5 py-0.5 font-mono text-[10px] text-studio-cobalt">
                        {shot.camera_move.replace("_", " ")}
                      </span>

                      <div
                        className="flex items-center gap-0.5 opacity-0 transition group-hover:opacity-100"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <button
                          type="button"
                          title="Move up"
                          disabled={idx === 0}
                          onClick={() => onMoveShot(idx, -1)}
                          className="rounded p-1 text-studio-muted hover:bg-studio-surface hover:text-studio-ink disabled:opacity-30"
                        >
                          <ArrowUp className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          title="Move down"
                          disabled={idx === shots.length - 1}
                          onClick={() => onMoveShot(idx, 1)}
                          className="rounded p-1 text-studio-muted hover:bg-studio-surface hover:text-studio-ink disabled:opacity-30"
                        >
                          <ArrowDown className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          title="Duplicate shot"
                          onClick={() => onDuplicateShot(idx)}
                          className="rounded p-1 text-studio-muted hover:bg-studio-surface hover:text-studio-ink"
                        >
                          <Copy className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          title="Delete shot"
                          onClick={() => onDeleteShot(shot.id)}
                          className="rounded p-1 text-studio-muted hover:bg-studio-surface hover:text-studio-vermilion"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
};
