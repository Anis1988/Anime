import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Clapperboard,
  Download,
  Music,
  Plus,
  Save,
  SlidersHorizontal,
  Sparkles,
  Wand2,
  Youtube,
} from "lucide-react";
import { api } from "./api";
import { AnimeStage } from "./components/AnimeStage";
import { PanelBin } from "./components/PanelBin";
import { ShotInspector } from "./components/ShotInspector";
import { SimpleCreator } from "./components/SimpleCreator";
import { YouTubeModal } from "./components/YouTubeModal";
import type {
  AnimeStyle,
  AspectRatio,
  Episode,
  RenderStatus,
  ResolutionPreset,
  SeriesProject,
  Shot,
  SubtitleStyle,
  VoiceOption,
} from "./types";

function formatRuntime(totalSeconds: number): string {
  const mins = Math.floor(totalSeconds / 60);
  const secs = Math.floor(totalSeconds % 60);
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export const App: React.FC = () => {
  const [mode, setMode] = useState<"simple" | "studio">("simple");
  const [project, setProject] = useState<SeriesProject | null>(null);
  const [voices, setVoices] = useState<VoiceOption[]>([]);
  const [oauthConfigured, setOauthConfigured] = useState(false);
  const [activeEpisodeId, setActiveEpisodeId] = useState<string | null>(null);
  const [selectedShotId, setSelectedShotId] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [quickGenerating, setQuickGenerating] = useState(false);
  const [uploadProgressText, setUploadProgressText] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [renderStatus, setRenderStatus] = useState<RenderStatus | null>(null);
  const [showYouTubeModal, setShowYouTubeModal] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const bgmInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    Promise.all([api.getProject(), api.getHealth()])
      .then(([proj, health]) => {
        setProject(proj);
        setVoices(health.voices);
        setOauthConfigured(health.youtube_oauth_configured);
        if (proj.episodes.length > 0) {
          setActiveEpisodeId(proj.episodes[0].id);
          if (proj.episodes[0].shots.length > 0) {
            setSelectedShotId(proj.episodes[0].shots[0].id);
          }
        }
      })
      .catch((err) => {
        setErrorBanner(
          err instanceof Error
            ? `Backend connection error: ${err.message}`
            : "Could not reach backend API on port 8005."
        );
      });
  }, []);

  // Poll render status while rendering
  useEffect(() => {
    if (!renderStatus || renderStatus.status === "completed" || renderStatus.status === "failed") {
      return;
    }
    const timer = window.setInterval(async () => {
      try {
        const next = await api.getRenderStatus(renderStatus.job_id);
        setRenderStatus(next);
        if (next.status === "completed") {
          const fresh = await api.getProject();
          setProject(fresh);
        }
      } catch {
        // ignore transient poll error
      }
    }, 1200);
    return () => window.clearInterval(timer);
  }, [renderStatus]);

  const activeEpisode = useMemo<Episode | null>(() => {
    if (!project || !activeEpisodeId) return null;
    return project.episodes.find((e) => e.id === activeEpisodeId) ?? project.episodes[0] ?? null;
  }, [project, activeEpisodeId]);

  const selectedShotIndex = useMemo(() => {
    if (!activeEpisode || !selectedShotId) return -1;
    return activeEpisode.shots.findIndex((s) => s.id === selectedShotId);
  }, [activeEpisode, selectedShotId]);

  const selectedShot =
    activeEpisode && selectedShotIndex >= 0 ? activeEpisode.shots[selectedShotIndex] : null;

  const totalRuntime = useMemo(() => {
    if (!activeEpisode) return 0;
    return activeEpisode.shots.reduce((acc, s) => acc + s.duration_sec, 0);
  }, [activeEpisode]);

  const persistProject = async (updated: SeriesProject) => {
    setProject(updated);
    setSaving(true);
    try {
      await api.saveProject(updated);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to save project");
    } finally {
      setSaving(false);
    }
  };

  const updateActiveEpisode = (patch: Partial<Episode>) => {
    if (!project || !activeEpisode) return;
    const updated: SeriesProject = {
      ...project,
      episodes: project.episodes.map((ep) =>
        ep.id === activeEpisode.id ? { ...ep, ...patch } : ep
      ),
    };
    void persistProject(updated);
  };

  const handleAddEpisode = async () => {
    if (!project) return;
    try {
      const ep = await api.createEpisode(`Episode ${project.episodes.length + 1}`);
      const next: SeriesProject = { ...project, episodes: [...project.episodes, ep] };
      setProject(next);
      setActiveEpisodeId(ep.id);
      setSelectedShotId(null);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Could not add episode");
    }
  };

  const handleUploadPanels = async (
    files: FileList,
    autoSlice: boolean,
    autoOcr: boolean
  ) => {
    if (!project || !activeEpisode) return;
    setUploading(true);
    setErrorBanner(null);
    try {
      const updatedEp = await api.uploadPanels(activeEpisode.id, files, autoSlice, autoOcr);
      const next: SeriesProject = {
        ...project,
        episodes: project.episodes.map((e) => (e.id === updatedEp.id ? updatedEp : e)),
      };
      setProject(next);
      if (!selectedShotId && updatedEp.shots.length > 0) {
        setSelectedShotId(updatedEp.shots[0].id);
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Panel upload failed");
    } finally {
      setUploading(false);
    }
  };

  const handleUploadBgm = async (e: React.ChangeEvent<HTMLInputElement>) => {
    if (!project || !activeEpisode || !e.target.files?.[0]) return;
    try {
      const updatedEp = await api.uploadBgm(activeEpisode.id, e.target.files[0]);
      setProject({
        ...project,
        episodes: project.episodes.map((ep) => (ep.id === updatedEp.id ? updatedEp : ep)),
      });
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "BGM upload failed");
    } finally {
      e.target.value = "";
    }
  };

  const handleUpdateShot = (updatedShot: Shot) => {
    if (!activeEpisode) return;
    updateActiveEpisode({
      shots: activeEpisode.shots.map((s) => (s.id === updatedShot.id ? updatedShot : s)),
    });
  };

  const handleMoveShot = (index: number, direction: -1 | 1) => {
    if (!activeEpisode) return;
    const target = index + direction;
    if (target < 0 || target >= activeEpisode.shots.length) return;
    const copy = [...activeEpisode.shots];
    [copy[index], copy[target]] = [copy[target], copy[index]];
    updateActiveEpisode({ shots: copy });
  };

  const handleDuplicateShot = (index: number) => {
    if (!activeEpisode) return;
    const src = activeEpisode.shots[index];
    const clone: Shot = { ...src, id: `${src.id}_copy_${Date.now().toString(36)}` };
    const copy = [...activeEpisode.shots];
    copy.splice(index + 1, 0, clone);
    updateActiveEpisode({ shots: copy });
    setSelectedShotId(clone.id);
  };

  const handleDeleteShot = (shotId: string) => {
    if (!activeEpisode) return;
    const remaining = activeEpisode.shots.filter((s) => s.id !== shotId);
    updateActiveEpisode({ shots: remaining });
    if (selectedShotId === shotId) {
      setSelectedShotId(remaining[0]?.id ?? null);
    }
  };

  const handleRender = async () => {
    if (!activeEpisode) return;
    setErrorBanner(null);
    try {
      const job = await api.startRender(activeEpisode.id);
      setRenderStatus(job);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to start render");
    }
  };

  const handleQuickGenerate = async (files: File[]) => {
    if (!project || !activeEpisode || files.length === 0) return;
    setQuickGenerating(true);
    setUploadProgressText("Preparing high-quality episode...");
    setErrorBanner(null);
    try {
      // Chunked upload batches (max 8 files or 20 MB per request) so 1-2 GB manhwa chapters upload cleanly
      const batches: File[][] = [];
      let currentBatch: File[] = [];
      let currentBytes = 0;
      const MAX_BATCH_BYTES = 20 * 1024 * 1024;
      const MAX_BATCH_FILES = 8;

      for (const file of files) {
        if (
          currentBatch.length > 0 &&
          (currentBatch.length >= MAX_BATCH_FILES || currentBytes + file.size > MAX_BATCH_BYTES)
        ) {
          batches.push(currentBatch);
          currentBatch = [];
          currentBytes = 0;
        }
        currentBatch.push(file);
        currentBytes += file.size;
      }
      if (currentBatch.length > 0) batches.push(currentBatch);

      let latestEp = await api.resetEpisodeShots(activeEpisode.id);
      for (let i = 0; i < batches.length; i++) {
        setUploadProgressText(
          `Uploading, slicing & reading bubbles (batch ${i + 1}/${batches.length})...`
        );
        latestEp = await api.uploadPanels(activeEpisode.id, batches[i], true, true);
      }

      setProject({
        ...project,
        episodes: project.episodes.map((e) => (e.id === latestEp.id ? latestEp : e)),
      });
      setSelectedShotId(latestEp.shots[0]?.id ?? null);

      setUploadProgressText("Starting high-quality video render...");
      const job = await api.startRender(activeEpisode.id);
      setRenderStatus(job);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Quick video generation failed");
    } finally {
      setQuickGenerating(false);
      setUploadProgressText(null);
    }
  };

  if (!project || !activeEpisode) {
    return (
      <div className="flex h-screen items-center justify-center bg-studio-canvas text-sm text-studio-muted">
        {errorBanner || "Loading AniForge Studio..."}
      </div>
    );
  }

  const isRendering =
    renderStatus?.status === "queued" || renderStatus?.status === "rendering";

  if (mode === "simple") {
    return (
      <div className="flex h-screen flex-col overflow-hidden bg-studio-canvas text-studio-ink">
        <header className="flex h-14 shrink-0 items-center justify-between border-b bg-studio-surface px-5">
          <div className="flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-md bg-studio-vermilion text-white">
              <Clapperboard className="h-4 w-4" />
            </div>
            <span className="font-display text-sm font-bold tracking-tight">
              AniForge Studio
            </span>
          </div>

          <div className="flex items-center gap-1 rounded-lg border bg-studio-canvas p-1">
            <button
              type="button"
              onClick={() => setMode("simple")}
              className="flex items-center gap-1.5 rounded-md bg-studio-elevated px-3 py-1 text-xs font-semibold text-studio-ink"
            >
              <Wand2 className="h-3.5 w-3.5 text-studio-vermilion" />
              Simple
            </button>
            <button
              type="button"
              onClick={() => setMode("studio")}
              className="flex items-center gap-1.5 rounded-md px-3 py-1 text-xs font-medium text-studio-muted hover:text-studio-ink"
            >
              <SlidersHorizontal className="h-3.5 w-3.5" />
              Tune &amp; Direct
            </button>
          </div>
        </header>

        {errorBanner && (
          <div className="flex items-center justify-between border-b border-studio-vermilion/40 bg-studio-vermilion/15 px-4 py-2 text-xs text-red-200">
            <span>{errorBanner}</span>
            <button
              type="button"
              onClick={() => setErrorBanner(null)}
              className="underline hover:text-white"
            >
              Dismiss
            </button>
          </div>
        )}

        <SimpleCreator
          episode={activeEpisode}
          renderStatus={renderStatus}
          generating={quickGenerating}
          uploadProgressText={uploadProgressText}
          onQuickGenerate={handleQuickGenerate}
          onOpenTuneMode={() => setMode("studio")}
        />
      </div>
    );
  }

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-studio-canvas text-studio-ink">
      {/* Top Studio Bar */}
      <header className="flex h-14 shrink-0 items-center justify-between border-b bg-studio-surface px-4">
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-md bg-studio-vermilion text-white">
              <Clapperboard className="h-4 w-4" />
            </div>
            <span className="font-display text-sm font-bold tracking-tight">
              AniForge Studio
            </span>
          </div>

          <button
            type="button"
            onClick={() => setMode("simple")}
            className="flex items-center gap-1 rounded-md border bg-studio-canvas px-2.5 py-1 text-xs font-medium text-studio-muted hover:text-studio-ink"
            title="Switch back to Simple 1-click mode"
          >
            <Wand2 className="h-3.5 w-3.5 text-studio-vermilion" />
            Simple
          </button>

          <div className="h-5 w-px bg-studio-border" />

          {/* Episode Switcher (up to 12 episodes) */}
          <div className="flex items-center gap-1.5">
            <select
              value={activeEpisode.id}
              onChange={(e) => {
                const ep = project.episodes.find((x) => x.id === e.target.value);
                if (ep) {
                  setActiveEpisodeId(ep.id);
                  setSelectedShotId(ep.shots[0]?.id ?? null);
                }
              }}
              className="rounded-md border bg-studio-canvas px-2.5 py-1.5 text-xs font-medium text-studio-ink"
            >
              {project.episodes.map((ep) => (
                <option key={ep.id} value={ep.id}>
                  Ep {ep.number}: {ep.title}
                </option>
              ))}
            </select>

            <button
              type="button"
              disabled={project.episodes.length >= 12}
              onClick={handleAddEpisode}
              title="Add episode (up to 12)"
              className="flex items-center gap-1 rounded-md border bg-studio-elevated px-2 py-1.5 text-xs text-studio-ink hover:bg-studio-border disabled:opacity-35"
            >
              <Plus className="h-3.5 w-3.5" />
              Ep
            </button>
          </div>
        </div>

        {/* Center 2D Anime Style & Output Controls */}
        <div className="flex items-center gap-2">
          <select
            value={activeEpisode.anime_style}
            onChange={(e) => updateActiveEpisode({ anime_style: e.target.value as AnimeStyle })}
            className="rounded-md border bg-studio-canvas px-2.5 py-1.5 text-xs text-studio-ink"
            title="2D Anime Cel-Shading Style"
          >
            <option value="shonen_vibrant">2D Shonen Vibrant</option>
            <option value="dark_seinen">2D Dark Seinen</option>
            <option value="ghibli_warm">2D Ghibli Warm</option>
            <option value="cyberpunk_neon">2D Cyberpunk Neon</option>
            <option value="original">Original Manhwa</option>
          </select>

          <select
            value={activeEpisode.aspect_ratio}
            onChange={(e) =>
              updateActiveEpisode({ aspect_ratio: e.target.value as AspectRatio })
            }
            className="rounded-md border bg-studio-canvas px-2.5 py-1.5 text-xs text-studio-ink"
          >
            <option value="16:9">16:9 YouTube</option>
            <option value="9:16">9:16 Shorts</option>
          </select>

          <select
            value={activeEpisode.resolution}
            onChange={(e) =>
              updateActiveEpisode({ resolution: e.target.value as ResolutionPreset })
            }
            className="rounded-md border bg-studio-canvas px-2.5 py-1.5 text-xs text-studio-ink"
          >
            <option value="1080p">1080p HD</option>
            <option value="4k">4K UHD</option>
          </select>

          <input
            ref={bgmInputRef}
            type="file"
            accept="audio/mpeg,audio/wav,audio/mp3"
            onChange={handleUploadBgm}
            className="hidden"
          />
          <button
            type="button"
            onClick={() => bgmInputRef.current?.click()}
            className="flex items-center gap-1.5 rounded-md border bg-studio-elevated px-2.5 py-1.5 text-xs text-studio-ink hover:bg-studio-border"
            title={activeEpisode.bgm_filename ? `BGM: ${activeEpisode.bgm_filename}` : "Upload BGM"}
          >
            <Music className="h-3.5 w-3.5 text-studio-cobalt" />
            {activeEpisode.bgm_filename ? "BGM Ready" : "Add BGM"}
          </button>
        </div>

        {/* Right Render, Download & YouTube Deploy Actions */}
        <div className="flex items-center gap-2">
          <span className="flex items-center gap-1 text-[11px] text-studio-muted">
            <Save className="h-3 w-3" />
            {saving ? "Saving..." : "Saved"}
          </span>

          <button
            type="button"
            disabled={isRendering || activeEpisode.shots.length === 0}
            onClick={handleRender}
            className="flex items-center gap-1.5 rounded-md bg-studio-cobalt px-3.5 py-1.5 text-xs font-semibold text-white hover:brightness-110 disabled:opacity-40"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {isRendering ? `Rendering ${renderStatus?.progress ?? 0}%` : "Render Episode"}
          </button>

          {(activeEpisode.last_render_video_url || renderStatus?.video_url) && !isRendering && (
            <a
              href={api.getDownloadUrl(activeEpisode.id)}
              download
              title="Download high-quality MP4 (also saved locally in video_generated/)"
              className="flex items-center gap-1.5 rounded-md border bg-studio-elevated px-3 py-1.5 text-xs font-semibold text-studio-ink hover:bg-studio-border"
            >
              <Download className="h-3.5 w-3.5 text-emerald-400" />
              Download Video
            </a>
          )}

          <button
            type="button"
            onClick={() => setShowYouTubeModal(true)}
            className="flex items-center gap-1.5 rounded-md bg-studio-vermilion px-3.5 py-1.5 text-xs font-semibold text-white hover:brightness-110"
          >
            <Youtube className="h-4 w-4" />
            Deploy to YouTube
          </button>
        </div>
      </header>

      {errorBanner && (
        <div className="flex items-center justify-between border-b border-studio-vermilion/40 bg-studio-vermilion/15 px-4 py-2 text-xs text-red-200">
          <span>{errorBanner}</span>
          <button
            type="button"
            onClick={() => setErrorBanner(null)}
            className="underline hover:text-white"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Main 3-Pane Studio Workspace */}
      <main className="flex min-h-0 flex-1 overflow-hidden">
        <PanelBin
          shots={activeEpisode.shots}
          selectedShotId={selectedShotId}
          uploading={uploading}
          onSelectShot={setSelectedShotId}
          onUploadPanels={handleUploadPanels}
          onMoveShot={handleMoveShot}
          onDuplicateShot={handleDuplicateShot}
          onDeleteShot={handleDeleteShot}
        />

        <AnimeStage
          episode={activeEpisode}
          selectedShot={selectedShot}
          selectedIndex={selectedShotIndex}
          onSelectShotIndex={(idx) => {
            const target = activeEpisode.shots[idx];
            if (target) setSelectedShotId(target.id);
          }}
        />

        <ShotInspector
          episodeId={activeEpisode.id}
          shot={selectedShot}
          voices={voices}
          onChange={handleUpdateShot}
        />
      </main>

      {/* Bottom Episode Storyboard Timeline & Render Status */}
      <footer className="flex h-24 shrink-0 flex-col border-t bg-studio-surface px-4 py-2">
        <div className="mb-1.5 flex items-center justify-between text-xs">
          <div className="flex items-center gap-4">
            <span className="font-mono text-studio-ink">
              Episode Runtime: {formatRuntime(totalRuntime)}
            </span>
            <label className="flex cursor-pointer items-center gap-1.5 text-studio-muted">
              <input
                type="checkbox"
                checked={activeEpisode.burn_subtitles}
                onChange={(e) => updateActiveEpisode({ burn_subtitles: e.target.checked })}
                className="accent-studio-vermilion"
              />
              Burn subtitles
            </label>
            {activeEpisode.burn_subtitles && (
              <select
                value={activeEpisode.subtitle_style ?? "manga_ink"}
                onChange={(e) =>
                  updateActiveEpisode({ subtitle_style: e.target.value as SubtitleStyle })
                }
                title="Subtitle Style (No Background)"
                className="rounded border bg-studio-canvas px-2 py-0.5 text-[11px] text-studio-ink"
              >
                <option value="manga_ink">Manga Style (No BG)</option>
                <option value="anime_clean">Anime Clean (No BG)</option>
                <option value="retro_gold">Retro Gold (No BG)</option>
              </select>
            )}
          </div>

          {renderStatus && (
            <div className="flex items-center gap-3">
              <span className="text-studio-muted">{renderStatus.stage}</span>
              <div className="h-1.5 w-36 overflow-hidden rounded-full bg-studio-canvas">
                <div
                  className={`h-full transition-all ${
                    renderStatus.status === "failed"
                      ? "bg-studio-vermilion"
                      : "bg-studio-cobalt"
                  }`}
                  style={{ width: `${renderStatus.progress}%` }}
                />
              </div>
              <span className="font-mono text-[11px] text-studio-ink">
                {renderStatus.progress}%
              </span>
            </div>
          )}
        </div>

        <div className="flex flex-1 items-center gap-1.5 overflow-x-auto pb-1">
          {activeEpisode.shots.map((shot, idx) => {
            const active = shot.id === selectedShotId;
            return (
              <button
                key={shot.id}
                type="button"
                onClick={() => setSelectedShotId(shot.id)}
                style={{ width: `${Math.max(72, shot.duration_sec * 18)}px` }}
                className={`relative flex h-11 shrink-0 items-center gap-2 overflow-hidden rounded border px-2 text-left transition ${
                  active
                    ? "border-studio-cobalt bg-studio-cobalt/20"
                    : "border-studio-border bg-studio-canvas hover:border-studio-muted"
                }`}
              >
                <img
                  src={shot.image_url}
                  alt=""
                  className="h-7 w-7 shrink-0 rounded object-cover"
                />
                <div className="min-w-0">
                  <div className="truncate font-mono text-[10px] text-studio-ink">
                    #{idx + 1} · {shot.duration_sec.toFixed(1)}s
                  </div>
                  <div className="truncate text-[10px] text-studio-muted">
                    {shot.chapter_marker || shot.camera_move}
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      </footer>

      {showYouTubeModal && (
        <YouTubeModal
          episode={activeEpisode}
          seriesTitle={project.title}
          oauthConfigured={oauthConfigured}
          onClose={() => setShowYouTubeModal(false)}
        />
      )}
    </div>
  );
};
