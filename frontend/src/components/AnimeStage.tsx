import React, { useEffect, useRef, useState } from "react";
import {
  Clock,
  Film,
  Loader2,
  Play,
  RefreshCw,
  RotateCcw,
  SkipBack,
  SkipForward,
  Sparkles,
  Volume2,
  X,
  Zap,
} from "lucide-react";
import { api } from "../api";
import type { AnimeStyle, Episode, RenderStatus, Shot } from "../types";

interface AnimeStageProps {
  episode: Episode;
  selectedShot: Shot | null;
  selectedIndex: number;
  stageMode: "video" | "live";
  renderVersion: number;
  hasUnsavedEdits: boolean;
  renderStatus: RenderStatus | null;
  onChangeStageMode: (mode: "video" | "live") => void;
  onSelectShotIndex: (idx: number) => void;
  onRender: () => void;
}

const STYLE_CSS_FILTERS: Record<AnimeStyle, string> = {
  shonen_vibrant: "contrast(1.12) saturate(1.32) brightness(1.04)",
  dark_seinen: "contrast(1.24) saturate(0.78) brightness(0.88) hue-rotate(6deg)",
  ghibli_warm: "contrast(1.04) saturate(1.15) sepia(0.14) brightness(1.04)",
  cyberpunk_neon: "contrast(1.18) saturate(1.45) hue-rotate(-10deg)",
  original: "none",
};

export const AnimeStage: React.FC<AnimeStageProps> = ({
  episode,
  selectedShot,
  selectedIndex,
  stageMode,
  renderVersion,
  hasUnsavedEdits,
  renderStatus,
  onChangeStageMode,
  onSelectShotIndex,
  onRender,
}) => {
  const [replayKey, setReplayKey] = useState(0);
  const [speaking, setSpeaking] = useState(false);
  const [previewingPanel, setPreviewingPanel] = useState(false);
  const [panelPreviewUrl, setPanelPreviewUrl] = useState<string | null>(null);
  const [panelPreviewSec, setPanelPreviewSec] = useState<number | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  const isRendering =
    renderStatus?.status === "queued" || renderStatus?.status === "rendering";

  const formatElapsed = (sec: number): string => {
    if (sec < 60) return `${sec.toFixed(1)}s`;
    const total = Math.round(sec);
    const mins = Math.floor(total / 60);
    const rem = total % 60;
    return `${mins}m ${rem}s`;
  };

  const finalElapsedSec =
    renderStatus?.status === "completed" && typeof renderStatus.elapsed_sec === "number"
      ? renderStatus.elapsed_sec
      : episode.last_render_elapsed_sec ?? null;

  const videoUrl = episode.last_render_video_url || renderStatus?.video_url || null;
  const cacheBustedVideoUrl = videoUrl ? `${videoUrl}?v=${renderVersion}` : null;

  useEffect(() => {
    setReplayKey((k) => k + 1);
    setPanelPreviewUrl(null);
    setPanelPreviewSec(null);
  }, [selectedShot?.id, selectedShot?.camera_move, selectedShot?.vfx, episode.anime_style]);

  const handleInstantPanelPreview = async () => {
    if (!selectedShot) return;
    setPreviewingPanel(true);
    try {
      const res = await api.previewShot(episode.id, selectedShot.id);
      setPanelPreviewUrl(res.video_url);
      setPanelPreviewSec(res.elapsed_sec);
      onChangeStageMode("live");
    } catch (err) {
      alert(err instanceof Error ? err.message : "Panel preview failed");
    } finally {
      setPreviewingPanel(false);
    }
  };

  const handlePlayRenderedVideo = () => {
    if (!cacheBustedVideoUrl) {
      onRender();
      return;
    }
    onChangeStageMode("video");
    window.setTimeout(() => {
      if (videoRef.current) {
        videoRef.current.currentTime = 0;
        void videoRef.current.play().catch(() => {});
      }
    }, 60);
  };

  const handleSpeakShot = async () => {
    if (!selectedShot || !selectedShot.dialogue.trim()) return;
    setSpeaking(true);
    try {
      const blob = await api.previewVoice(
        selectedShot.dialogue,
        selectedShot.voice_preset,
        episode.voice_engine ?? "local"
      );
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      audio.onended = () => URL.revokeObjectURL(url);
      await audio.play();
    } catch {
      // ignore preview error
    } finally {
      setSpeaking(false);
    }
  };

  const isVertical = episode.aspect_ratio === "9:16";
  const cssFilter = STYLE_CSS_FILTERS[episode.anime_style];

  return (
    <div className="flex min-w-0 flex-1 flex-col items-center justify-between bg-studio-canvas p-3">
      {/* Top Mode Switcher & Render Progress */}
      <div className="flex w-full items-center justify-between gap-2">
        <div className="flex items-center gap-1 rounded-lg border bg-studio-surface p-0.5 text-xs">
          <button
            type="button"
            onClick={() => onChangeStageMode("video")}
            className={`flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition ${
              stageMode === "video"
                ? "bg-studio-vermilion text-white"
                : "text-studio-muted hover:text-studio-ink"
            }`}
          >
            <Film className="h-3.5 w-3.5" />
            Rendered Video
          </button>
          <button
            type="button"
            onClick={() => onChangeStageMode("live")}
            className={`flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition ${
              stageMode === "live"
                ? "bg-studio-cobalt text-white"
                : "text-studio-muted hover:text-studio-ink"
            }`}
          >
            <Sparkles className="h-3.5 w-3.5" />
            Live Panel Edit
          </button>
        </div>

        {isRendering ? (
          <div className="flex items-center gap-2 text-xs">
            <span className="truncate text-studio-muted">{renderStatus?.stage}</span>
            <div className="h-1.5 w-24 overflow-hidden rounded-full bg-studio-surface">
              <div
                className="h-full bg-studio-cobalt transition-all"
                style={{ width: `${renderStatus?.progress ?? 0}%` }}
              />
            </div>
            <span className="font-mono text-[11px] text-studio-ink">
              {renderStatus?.progress ?? 0}%
            </span>
            {typeof renderStatus?.elapsed_sec === "number" && (
              <span className="flex items-center gap-1 rounded bg-studio-surface px-1.5 py-0.5 font-mono text-[11px] text-studio-cobalt">
                <Clock className="h-3 w-3" />
                {formatElapsed(renderStatus.elapsed_sec)}
              </span>
            )}
          </div>
        ) : hasUnsavedEdits ? (
          <button
            type="button"
            onClick={onRender}
            className="flex items-center gap-1.5 rounded-md bg-amber-500 px-3 py-1 text-xs font-semibold text-black hover:brightness-110"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Apply Edits to Video
          </button>
        ) : (
          <div className="flex items-center gap-2 font-mono text-[11px] text-studio-muted">
            {finalElapsedSec !== null && (
              <span className="flex items-center gap-1 rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 text-emerald-300">
                <Clock className="h-3 w-3" />
                Rendered in {formatElapsed(finalElapsedSec)}
              </span>
            )}
            <span>
              {episode.aspect_ratio} · {episode.resolution.toUpperCase()}
            </span>
          </div>
        )}
      </div>

      {/* Main Stage Area */}
      <div className="my-2 flex min-h-0 w-full flex-1 items-center justify-center overflow-hidden">
        <div
          className={`relative overflow-hidden rounded-lg border border-studio-border bg-black shadow-2xl ${
            isVertical ? "aspect-[9/16] h-full max-h-[520px]" : "aspect-video w-full max-w-4xl"
          }`}
        >
          {stageMode === "video" && cacheBustedVideoUrl ? (
            <video
              ref={videoRef}
              key={cacheBustedVideoUrl}
              src={cacheBustedVideoUrl}
              controls
              playsInline
              className="h-full w-full bg-black object-contain"
            />
          ) : panelPreviewUrl ? (
            <div className="relative h-full w-full bg-black">
              <video
                key={panelPreviewUrl}
                src={panelPreviewUrl}
                controls
                autoPlay
                playsInline
                className="h-full w-full object-contain"
              />
              <div className="absolute right-3 top-3 flex items-center gap-1.5 rounded-full border border-emerald-500/40 bg-black/80 px-2.5 py-1 text-[11px] font-medium text-emerald-300">
                <Zap className="h-3 w-3" />
                Panel Preview{panelPreviewSec !== null ? ` (${panelPreviewSec.toFixed(1)}s)` : ""}
                <button
                  type="button"
                  onClick={() => setPanelPreviewUrl(null)}
                  className="ml-1 rounded p-0.5 text-studio-muted hover:text-white"
                  title="Back to live panel view"
                >
                  <X className="h-3 w-3" />
                </button>
              </div>
            </div>
          ) : selectedShot ? (
            <>
              <img
                src={selectedShot.image_url}
                alt=""
                aria-hidden
                style={{ filter: `${cssFilter} blur(26px) brightness(0.45)` }}
                className="absolute inset-0 h-full w-full scale-110 object-cover"
              />

              <div
                key={`${selectedShot.id}-${replayKey}`}
                style={{ "--shot-dur": `${selectedShot.duration_sec}s` } as React.CSSProperties}
                className={`relative flex h-full w-full items-center justify-center motion-${selectedShot.camera_move}`}
              >
                <img
                  src={selectedShot.image_url}
                  alt={`Panel ${selectedIndex + 1}`}
                  style={{ filter: cssFilter }}
                  className="max-h-full max-w-full object-contain"
                />
              </div>

              {/* Live VFX Overlays */}
              {selectedShot.vfx === "speed_lines" && (
                <div className="anime-speed-lines pointer-events-none absolute inset-0" />
              )}
              {selectedShot.vfx === "vignette" && (
                <div
                  className="pointer-events-none absolute inset-0"
                  style={{
                    background:
                      "radial-gradient(circle, transparent 48%, rgba(0,0,0,0.72) 100%)",
                  }}
                />
              )}
              {selectedShot.vfx === "letterbox" && (
                <>
                  <div className="pointer-events-none absolute inset-x-0 top-0 h-[11%] bg-black" />
                  <div className="pointer-events-none absolute inset-x-0 bottom-0 h-[11%] bg-black" />
                </>
              )}

              {/* Live Background-Free Manga / Anime Subtitle Preview */}
              {episode.burn_subtitles &&
                selectedShot.dialogue.trim() &&
                (() => {
                  const subStyle = episode.subtitle_style ?? "manga_ink";
                  const isManga = subStyle === "manga_ink";
                  const isGold = subStyle === "retro_gold";
                  const cleanText = selectedShot.dialogue
                    .split(/\r?\n/)
                    .map((ln) =>
                      ln
                        .replace(
                          /^\s*\[(female_lead|female_mature|female_soft|female|male_deep|male_calm|male|protagonist|mentor|rival|monster|little_girl|little_boy|sidekick|narrator|excited|angry|shout|battle|whisper|sad|calm|epic|dramatic)\]\s*/i,
                          ""
                        )
                        .trim()
                    )
                    .filter(Boolean)
                    .join(" ");
                  return (
                    <div className="pointer-events-none absolute inset-x-6 bottom-5 flex flex-col items-center">
                      {selectedShot.speaker_name && (
                        <div
                          className="mb-0.5 text-xs font-extrabold tracking-wider text-amber-300"
                          style={{
                            fontFamily: isManga
                              ? "'Comic Sans MS', 'Chalkboard SE', sans-serif"
                              : undefined,
                            textShadow:
                              "-2px -2px 0 #000, 2px -2px 0 #000, -2px 2px 0 #000, 2px 2px 0 #000, 0 3px 4px #000",
                          }}
                        >
                          {isManga
                            ? selectedShot.speaker_name.toUpperCase()
                            : selectedShot.speaker_name}
                        </div>
                      )}
                      <div
                        className={`max-w-2xl px-2 text-center text-lg font-extrabold leading-snug tracking-wide ${
                          isGold ? "text-amber-200" : "text-white"
                        } ${isManga ? "uppercase" : ""}`}
                        style={{
                          fontFamily: isManga
                            ? "'Comic Sans MS', 'Chalkboard SE', sans-serif"
                            : "'Trebuchet MS', sans-serif",
                          textShadow:
                            "-2.5px -2.5px 0 #000, 2.5px -2.5px 0 #000, -2.5px 2.5px 0 #000, 2.5px 2.5px 0 #000, 0 4px 5px rgba(0,0,0,0.95)",
                        }}
                      >
                        {cleanText}
                      </div>
                    </div>
                  );
                })()}
            </>
          ) : (
            <div className="flex h-full w-full flex-col items-center justify-center gap-2 text-studio-muted">
              <Film className="h-8 w-8 opacity-40" />
              <p className="text-xs">Add panels on the left to start editing</p>
            </div>
          )}
        </div>
      </div>

      {/* Bottom Simple Controls */}
      <div className="flex flex-wrap items-center justify-center gap-2 rounded-lg border bg-studio-surface px-3 py-1.5">
        <button
          type="button"
          disabled={selectedIndex <= 0}
          onClick={() => {
            onChangeStageMode("live");
            onSelectShotIndex(Math.max(0, selectedIndex - 1));
          }}
          className="rounded p-1.5 text-studio-muted hover:bg-studio-elevated hover:text-studio-ink disabled:opacity-30"
          title="Previous panel"
        >
          <SkipBack className="h-4 w-4" />
        </button>

        <button
          type="button"
          disabled={isRendering || episode.shots.length === 0}
          onClick={handlePlayRenderedVideo}
          className="flex items-center gap-1.5 rounded bg-studio-vermilion px-3.5 py-1.5 text-xs font-semibold text-white hover:brightness-110 disabled:opacity-40"
        >
          <Play className="h-3.5 w-3.5" />
          {cacheBustedVideoUrl ? "Play Video" : "Render & Play Video"}
        </button>

        <button
          type="button"
          disabled={selectedIndex >= episode.shots.length - 1}
          onClick={() => {
            onChangeStageMode("live");
            onSelectShotIndex(Math.min(episode.shots.length - 1, selectedIndex + 1));
          }}
          className="rounded p-1.5 text-studio-muted hover:bg-studio-elevated hover:text-studio-ink disabled:opacity-30"
          title="Next panel"
        >
          <SkipForward className="h-4 w-4" />
        </button>

        {stageMode === "live" && selectedShot && (
          <>
            <div className="h-4 w-px bg-studio-border" />
            <button
              type="button"
              disabled={previewingPanel}
              onClick={handleInstantPanelPreview}
              className="flex items-center gap-1 rounded border border-emerald-500/40 bg-emerald-600/20 px-2.5 py-1 text-xs font-semibold text-emerald-300 hover:bg-emerald-600/30 disabled:opacity-40"
              title="Render & play just this single panel (voice + SFX + BGM + motion) in 1-2s"
            >
              {previewingPanel ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Zap className="h-3.5 w-3.5" />
              )}
              {previewingPanel ? "Previewing..." : "Preview Panel"}
            </button>
            <button
              type="button"
              onClick={() => {
                setPanelPreviewUrl(null);
                setReplayKey((k) => k + 1);
              }}
              className="flex items-center gap-1 rounded px-2 py-1 text-xs text-studio-muted hover:bg-studio-elevated hover:text-studio-ink"
              title="Replay camera motion"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Motion
            </button>
            <button
              type="button"
              disabled={speaking || !selectedShot.dialogue.trim()}
              onClick={handleSpeakShot}
              className="flex items-center gap-1 rounded px-2 py-1 text-xs text-studio-cobalt hover:bg-studio-elevated disabled:opacity-40"
              title="Hear this panel's voice live"
            >
              <Volume2 className="h-3.5 w-3.5" />
              {speaking ? "Speaking..." : "Hear Voice"}
            </button>
          </>
        )}
      </div>
    </div>
  );
};
