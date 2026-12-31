import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Clock,
  Download,
  Film,
  FolderCheck,
  ImagePlus,
  Loader2,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { api } from "../api";
import type { Episode, RenderStatus } from "../types";

interface SimpleCreatorProps {
  episode: Episode;
  renderStatus: RenderStatus | null;
  renderVersion: number;
  generating: boolean;
  uploadProgressText: string | null;
  onQuickGenerate: (files: File[]) => void;
  onOpenTuneMode: () => void;
}

function formatBytes(bytes: number): string {
  if (bytes >= 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function formatElapsed(sec: number): string {
  if (sec < 60) return `${sec.toFixed(1)}s`;
  const total = Math.round(sec);
  const hrs = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const rem = total % 60;
  if (hrs > 0) return `${hrs}h ${mins}m ${rem}s`;
  return `${mins}m ${rem}s`;
}

export const SimpleCreator: React.FC<SimpleCreatorProps> = ({
  episode,
  renderStatus,
  renderVersion,
  generating,
  uploadProgressText,
  onQuickGenerate,
  onOpenTuneMode,
}) => {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);

  // Only create thumbnail object URLs for the first 30 files so 1-2 GB (hundreds of pages) stays snappy
  const previews = useMemo(
    () =>
      selectedFiles.slice(0, 30).map((file) => ({
        file,
        url: URL.createObjectURL(file),
      })),
    [selectedFiles]
  );

  const totalBytes = useMemo(
    () => selectedFiles.reduce((acc, f) => acc + f.size, 0),
    [selectedFiles]
  );

  useEffect(() => {
    return () => {
      previews.forEach((p) => URL.revokeObjectURL(p.url));
    };
  }, [previews]);

  const addFiles = (list: FileList | File[]) => {
    const incoming = Array.from(list).filter((f) => f.type.startsWith("image/"));
    if (incoming.length === 0) return;
    setSelectedFiles((prev) => [...prev, ...incoming]);
  };

  const removeFile = (idx: number) => {
    setSelectedFiles((prev) => prev.filter((_, i) => i !== idx));
  };

  const isRendering =
    generating ||
    renderStatus?.status === "queued" ||
    renderStatus?.status === "rendering";

  const [liveElapsed, setLiveElapsed] = useState(0);
  const startTimeRef = useRef<number | null>(null);

  useEffect(() => {
    if (isRendering) {
      if (startTimeRef.current === null) {
        const seedSec =
          !generating && typeof renderStatus?.elapsed_sec === "number"
            ? renderStatus.elapsed_sec
            : 0;
        startTimeRef.current = Date.now() - seedSec * 1000;
        setLiveElapsed(seedSec);
      }
      const timer = window.setInterval(() => {
        if (startTimeRef.current !== null) {
          setLiveElapsed((Date.now() - startTimeRef.current) / 1000);
        }
      }, 250);
      return () => window.clearInterval(timer);
    } else {
      startTimeRef.current = null;
    }
  }, [isRendering, generating, renderStatus?.elapsed_sec]);

  const displayedLiveElapsed = Math.max(
    liveElapsed,
    typeof renderStatus?.elapsed_sec === "number" ? renderStatus.elapsed_sec : 0
  );

  const readyVideoUrl =
    renderStatus?.status === "completed" && renderStatus.video_url
      ? renderStatus.video_url
      : episode.last_render_video_url;

  const finalElapsedSec =
    renderStatus?.status === "completed" && typeof renderStatus.elapsed_sec === "number"
      ? renderStatus.elapsed_sec
      : episode.last_render_elapsed_sec ?? null;

  return (
    <main className="flex flex-1 flex-col items-center overflow-y-auto px-4 py-10">
      <div className="w-full max-w-2xl space-y-6">
        {/* Clean Minimal Title */}
        <div className="text-center">
          <h1 className="font-display text-3xl font-bold tracking-tight text-studio-ink">
            Manhwa to Video
          </h1>
          <p className="mt-2 text-sm text-studio-muted">
            Drop 1 picture or a full 1–2 GB manhwa chapter. Auto-slices panels, reads speech
            bubbles, picks matching character voices, and saves one high-quality MP4 locally in{" "}
            <code className="rounded bg-studio-elevated px-1.5 py-0.5 text-xs text-studio-ink">
              video_generated/
            </code>
            .
          </p>
        </div>

        {/* Upload Card */}
        <section className="rounded-2xl border bg-studio-surface p-6 shadow-xl">
          <input
            ref={inputRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            multiple
            onChange={(e) => {
              if (e.target.files) addFiles(e.target.files);
              e.target.value = "";
            }}
            className="hidden"
          />

          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              if (e.dataTransfer.files) addFiles(e.dataTransfer.files);
            }}
            onClick={() => !isRendering && inputRef.current?.click()}
            className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-10 text-center transition ${
              dragging
                ? "border-studio-vermilion bg-studio-vermilion/10"
                : "border-studio-border bg-studio-canvas/60 hover:border-studio-cobalt"
            } ${isRendering ? "pointer-events-none opacity-60" : ""}`}
          >
            <div className="flex h-12 w-12 items-center justify-center rounded-full bg-studio-elevated text-studio-vermilion">
              <ImagePlus className="h-6 w-6" />
            </div>
            <p className="mt-3 text-sm font-medium text-studio-ink">
              Click to choose manhwa / comic pictures, or drag &amp; drop here
            </p>
            <p className="mt-1 text-xs text-studio-muted">
              PNG, JPG, or WebP · Supports single panels, A4 pages, or full 1–2 GB chapters
            </p>
          </div>

          {/* Selected Pictures Strip */}
          {selectedFiles.length > 0 && (
            <div className="mt-5">
              <div className="mb-2 flex items-center justify-between text-xs text-studio-muted">
                <span>
                  {selectedFiles.length}{" "}
                  {selectedFiles.length === 1 ? "picture" : "pictures"} ready (
                  {formatBytes(totalBytes)})
                </span>
                <button
                  type="button"
                  disabled={isRendering}
                  onClick={() => setSelectedFiles([])}
                  className="flex items-center gap-1 text-studio-muted hover:text-studio-vermilion disabled:opacity-40"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Clear
                </button>
              </div>

              <div className="flex gap-2.5 overflow-x-auto pb-2">
                {previews.map((item, idx) => (
                  <div
                    key={`${item.file.name}-${idx}`}
                    className="group relative h-24 w-20 shrink-0 overflow-hidden rounded-lg border bg-black"
                  >
                    <img
                      src={item.url}
                      alt={item.file.name}
                      className="h-full w-full object-cover"
                    />
                    <span className="absolute bottom-1 left-1 rounded bg-black/75 px-1.5 py-0.5 font-mono text-[10px] text-white">
                      {idx + 1}
                    </span>
                    {!isRendering && (
                      <button
                        type="button"
                        onClick={() => removeFile(idx)}
                        className="absolute right-1 top-1 rounded-full bg-black/80 p-0.5 text-white opacity-0 transition group-hover:opacity-100 hover:bg-studio-vermilion"
                        title="Remove picture"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    )}
                  </div>
                ))}
                {selectedFiles.length > 30 && (
                  <div className="flex h-24 w-24 shrink-0 items-center justify-center rounded-lg border border-dashed bg-studio-canvas px-2 text-center font-mono text-xs text-studio-muted">
                    +{selectedFiles.length - 30} more
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Primary One-Click Action Button */}
          <div className="mt-6 flex flex-col gap-3">
            <button
              type="button"
              disabled={selectedFiles.length === 0 || isRendering}
              onClick={() => onQuickGenerate(selectedFiles)}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-studio-vermilion px-5 py-3.5 text-sm font-semibold text-white shadow-lg transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-40"
            >
              {isRendering ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  {generating
                    ? uploadProgressText || "Uploading, slicing & reading speech bubbles..."
                    : `${renderStatus?.stage || "Rendering high-quality video..."} (${renderStatus?.progress ?? 0}%)`}
                  <span className="ml-1 rounded bg-black/25 px-1.5 py-0.5 font-mono text-xs">
                    {formatElapsed(displayedLiveElapsed)}
                  </span>
                </>
              ) : (
                <>
                  <Sparkles className="h-4 w-4" />
                  Generate High-Quality Video
                </>
              )}
            </button>

            {isRendering && (
              <div className="h-2 w-full overflow-hidden rounded-full bg-studio-canvas">
                <div
                  className="h-full bg-studio-cobalt transition-all duration-300"
                  style={{ width: `${generating ? 12 : Math.max(12, renderStatus?.progress ?? 12)}%` }}
                />
              </div>
            )}

            {renderStatus?.status === "failed" && renderStatus.error && (
              <p className="rounded-lg border border-studio-vermilion/40 bg-studio-vermilion/10 px-3 py-2 text-xs text-red-200">
                {renderStatus.error}
              </p>
            )}
          </div>
        </section>

        {/* Rendered Video Player & Tune Shortcut */}
        {readyVideoUrl && !isRendering && (
          <section className="rounded-2xl border bg-studio-surface p-5 shadow-xl">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Film className="h-4 w-4 text-studio-cobalt" />
                <h2 className="font-display text-sm font-semibold text-studio-ink">
                  Your High-Quality Video is Ready
                </h2>
              </div>
              <div className="flex flex-wrap items-center gap-2 font-mono text-xs text-studio-muted">
                {finalElapsedSec !== null && (
                  <span className="flex items-center gap-1 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-emerald-300">
                    <Clock className="h-3 w-3" />
                    Produced in {formatElapsed(finalElapsedSec)}
                  </span>
                )}
                <span className="flex items-center gap-1.5">
                  <FolderCheck className="h-3.5 w-3.5 text-emerald-400" />
                  video_generated/ · {episode.shots.length} shots ·{" "}
                  {episode.resolution.toUpperCase()}
                </span>
              </div>
            </div>

            <video
              key={`${readyVideoUrl}-${renderVersion}`}
              src={`${readyVideoUrl}?v=${renderVersion}`}
              controls
              playsInline
              className="aspect-video w-full rounded-xl border bg-black"
            />

            <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
              <a
                href={api.getDownloadUrl(episode.id)}
                download
                className="flex items-center gap-2 rounded-lg bg-studio-cobalt px-4 py-2 text-xs font-semibold text-white transition hover:brightness-110"
              >
                <Download className="h-4 w-4" />
                Download Video (MP4)
              </a>

              <button
                type="button"
                onClick={onOpenTuneMode}
                className="flex items-center gap-2 rounded-lg border bg-studio-elevated px-4 py-2 text-xs font-medium text-studio-ink transition hover:bg-studio-border"
              >
                <SlidersHorizontal className="h-3.5 w-3.5 text-studio-vermilion" />
                Tune voices, style &amp; quality
              </button>
            </div>
          </section>
        )}
      </div>
    </main>
  );
};
