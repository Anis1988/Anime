import React, { useEffect, useState } from "react";
import { Film, Pause, Play, RotateCcw, SkipBack, SkipForward } from "lucide-react";
import type { AnimeStyle, Episode, Shot } from "../types";

interface AnimeStageProps {
  episode: Episode;
  selectedShot: Shot | null;
  selectedIndex: number;
  onSelectShotIndex: (idx: number) => void;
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
  onSelectShotIndex,
}) => {
  const [isPlaying, setIsPlaying] = useState(false);
  const [replayKey, setReplayKey] = useState(0);

  useEffect(() => {
    setReplayKey((k) => k + 1);
  }, [selectedShot?.id, selectedShot?.camera_move]);

  useEffect(() => {
    if (!isPlaying || !selectedShot) return;
    const timer = window.setTimeout(() => {
      if (selectedIndex < episode.shots.length - 1) {
        onSelectShotIndex(selectedIndex + 1);
      } else {
        setIsPlaying(false);
      }
    }, Math.max(1200, selectedShot.duration_sec * 1000));
    return () => window.clearTimeout(timer);
  }, [isPlaying, selectedShot, selectedIndex, episode.shots.length, onSelectShotIndex]);

  const isVertical = episode.aspect_ratio === "9:16";
  const cssFilter = STYLE_CSS_FILTERS[episode.anime_style];

  return (
    <div className="flex flex-1 flex-col items-center justify-between bg-studio-canvas p-5">
      <div className="flex w-full items-center justify-between text-xs text-studio-muted">
        <div className="flex items-center gap-3">
          <span className="font-mono text-studio-ink">
            {episode.aspect_ratio} · {episode.resolution.toUpperCase()} · {episode.fps}fps
          </span>
          <span>Style: {episode.anime_style.replace("_", " ")}</span>
        </div>
        {episode.last_render_video_url && (
          <a
            href={episode.last_render_video_url}
            target="_blank"
            rel="noreferrer"
            className="flex items-center gap-1.5 rounded bg-studio-elevated px-2.5 py-1 font-medium text-studio-ink hover:bg-studio-border"
          >
            <Film className="h-3.5 w-3.5 text-studio-vermilion" />
            Open latest MP4 render
          </a>
        )}
      </div>

      {/* Main 2D Anime Light-Table Stage */}
      <div className="my-4 flex flex-1 w-full items-center justify-center overflow-hidden">
        <div
          className={`relative overflow-hidden rounded-lg border border-studio-border bg-black shadow-2xl ${
            isVertical ? "aspect-[9/16] h-full max-h-[540px]" : "aspect-video w-full max-w-4xl"
          }`}
        >
          {selectedShot ? (
            <>
              {/* Ambient blurred anime backdrop */}
              <img
                src={selectedShot.image_url}
                alt=""
                aria-hidden
                style={{ filter: `${cssFilter} blur(26px) brightness(0.45)` }}
                className="absolute inset-0 h-full w-full scale-110 object-cover"
              />

              {/* Animated 2D foreground panel */}
              <div
                key={`${selectedShot.id}-${replayKey}`}
                style={
                  {
                    "--shot-dur": `${selectedShot.duration_sec}s`,
                  } as React.CSSProperties
                }
                className={`relative flex h-full w-full items-center justify-center motion-${selectedShot.camera_move}`}
              >
                <img
                  src={selectedShot.image_url}
                  alt={`Shot ${selectedIndex + 1}`}
                  style={{ filter: cssFilter }}
                  className="max-h-full max-w-full object-contain"
                />
              </div>

              {/* VFX Overlays */}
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

              {/* Burned-in Manga / Anime Subtitle Preview (No Background Box) */}
              {episode.burn_subtitles && selectedShot.dialogue.trim() && (() => {
                const subStyle = episode.subtitle_style ?? "manga_ink";
                const isManga = subStyle === "manga_ink";
                const isGold = subStyle === "retro_gold";
                const cleanText = selectedShot.dialogue
                  .replace(/^\s*\[(excited|angry|shout|battle|whisper|sad|calm|epic|dramatic)\]\s*/i, "")
                  .trim();
                return (
                  <div className="pointer-events-none absolute inset-x-8 bottom-6 flex flex-col items-center">
                    {selectedShot.speaker_name && (
                      <div
                        className="mb-0.5 text-xs font-extrabold tracking-wider text-amber-300"
                        style={{
                          fontFamily: isManga ? "'Comic Sans MS', 'Chalkboard SE', sans-serif" : undefined,
                          textShadow:
                            "-2px -2px 0 #000, 2px -2px 0 #000, -2px 2px 0 #000, 2px 2px 0 #000, 0 3px 4px #000",
                        }}
                      >
                        {isManga ? selectedShot.speaker_name.toUpperCase() : selectedShot.speaker_name}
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
              <Film className="h-9 w-9 opacity-40" />
              <p className="text-sm">Import manhwa strips to preview your 2D anime episode</p>
            </div>
          )}
        </div>
      </div>

      {/* Transport Controls */}
      <div className="flex items-center gap-2 rounded-lg border bg-studio-surface px-3 py-1.5">
        <button
          type="button"
          disabled={selectedIndex <= 0}
          onClick={() => onSelectShotIndex(Math.max(0, selectedIndex - 1))}
          className="rounded p-1.5 text-studio-muted hover:bg-studio-elevated hover:text-studio-ink disabled:opacity-30"
          title="Previous shot"
        >
          <SkipBack className="h-4 w-4" />
        </button>

        <button
          type="button"
          disabled={episode.shots.length === 0}
          onClick={() => setIsPlaying((p) => !p)}
          className="flex items-center gap-1.5 rounded bg-studio-vermilion px-3 py-1.5 text-xs font-semibold text-white hover:brightness-110 disabled:opacity-40"
        >
          {isPlaying ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
          {isPlaying ? "Pause sequence" : "Play preview"}
        </button>

        <button
          type="button"
          disabled={selectedIndex >= episode.shots.length - 1}
          onClick={() =>
            onSelectShotIndex(Math.min(episode.shots.length - 1, selectedIndex + 1))
          }
          className="rounded p-1.5 text-studio-muted hover:bg-studio-elevated hover:text-studio-ink disabled:opacity-30"
          title="Next shot"
        >
          <SkipForward className="h-4 w-4" />
        </button>

        <button
          type="button"
          disabled={!selectedShot}
          onClick={() => setReplayKey((k) => k + 1)}
          className="rounded p-1.5 text-studio-muted hover:bg-studio-elevated hover:text-studio-ink disabled:opacity-30"
          title="Replay shot motion"
        >
          <RotateCcw className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
};
