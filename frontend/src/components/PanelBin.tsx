import React, { useRef } from "react";
import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import type { Shot } from "../types";

interface PanelBinProps {
  shots: Shot[];
  selectedShotId: string | null;
  uploading: boolean;
  onSelectShot: (id: string) => void;
  onUploadPanels: (files: FileList, autoSlice: boolean, autoOcr: boolean) => void;
  onMoveShot: (index: number, direction: -1 | 1) => void;
  onDeleteShot: (id: string) => void;
  onDeleteAllShots: () => void;
}

export const PanelBin: React.FC<PanelBinProps> = ({
  shots,
  selectedShotId,
  uploading,
  onSelectShot,
  onUploadPanels,
  onMoveShot,
  onDeleteShot,
  onDeleteAllShots,
}) => {
  const inputRef = useRef<HTMLInputElement | null>(null);

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      onUploadPanels(e.target.files, true, true);
      e.target.value = "";
    }
  };

  return (
    <aside className="flex h-full w-52 shrink-0 flex-col border-r bg-studio-surface">
      <div className="flex items-center justify-between border-b px-3 py-2.5">
        <span className="font-display text-xs font-semibold text-studio-ink">
          Panels ({shots.length})
        </span>
        <input
          ref={inputRef}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          multiple
          onChange={handleFileChange}
          className="hidden"
        />
        <div className="flex items-center gap-1">
          {shots.length > 0 && (
            <button
              type="button"
              title="Delete all panels in this episode"
              onClick={() => {
                if (window.confirm(`Delete all ${shots.length} panels in this episode?`)) {
                  onDeleteAllShots();
                }
              }}
              className="rounded bg-studio-elevated p-1 text-studio-muted hover:bg-studio-vermilion/20 hover:text-studio-vermilion"
            >
              <Trash2 className="h-3 w-3" />
            </button>
          )}
          <button
            type="button"
            disabled={uploading}
            onClick={() => inputRef.current?.click()}
            className="flex items-center gap-1 rounded bg-studio-elevated px-2 py-1 text-[11px] font-medium text-studio-ink hover:bg-studio-border disabled:opacity-50"
          >
            <Plus className="h-3 w-3 text-studio-vermilion" />
            {uploading ? "Adding..." : "Add"}
          </button>
        </div>
      </div>

      <div className="flex-1 space-y-1.5 overflow-y-auto p-2">
        {shots.length === 0 ? (
          <div className="rounded-lg border border-dashed p-4 text-center text-[11px] text-studio-muted">
            Click <strong>+ Add</strong> to load manhwa or anime panels.
          </div>
        ) : (
          shots.map((shot, idx) => {
            const active = shot.id === selectedShotId;
            return (
              <div
                key={shot.id}
                onClick={() => onSelectShot(shot.id)}
                className={`group cursor-pointer rounded-md border p-1.5 transition ${
                  active
                    ? "border-studio-cobalt bg-studio-elevated"
                    : "border-transparent bg-studio-canvas/60 hover:border-studio-border"
                }`}
              >
                <div className="flex items-center gap-2">
                  <div className="relative h-12 w-16 shrink-0 overflow-hidden rounded bg-black">
                    <img
                      src={shot.image_url}
                      alt={`Panel ${idx + 1}`}
                      className="h-full w-full object-cover"
                    />
                    <span className="absolute left-0.5 top-0.5 rounded bg-black/80 px-1 font-mono text-[9px] text-white">
                      #{idx + 1}
                    </span>
                  </div>

                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between">
                      <span className="truncate text-[11px] font-semibold text-studio-ink">
                        {shot.speaker_name || shot.voice_preset}
                      </span>
                      <div
                        className="flex items-center opacity-0 transition group-hover:opacity-100"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <button
                          type="button"
                          title="Move up"
                          disabled={idx === 0}
                          onClick={() => onMoveShot(idx, -1)}
                          className="rounded p-0.5 text-studio-muted hover:text-studio-ink disabled:opacity-25"
                        >
                          <ArrowUp className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          title="Move down"
                          disabled={idx === shots.length - 1}
                          onClick={() => onMoveShot(idx, 1)}
                          className="rounded p-0.5 text-studio-muted hover:text-studio-ink disabled:opacity-25"
                        >
                          <ArrowDown className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          title="Delete"
                          onClick={() => onDeleteShot(shot.id)}
                          className="rounded p-0.5 text-studio-muted hover:text-studio-vermilion"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                    <p className="mt-0.5 line-clamp-2 text-[10px] leading-tight text-studio-muted">
                      {shot.dialogue || "No dialogue"}
                    </p>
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
