import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  BookMarked,
  Clapperboard,
  Download,
  Music,
  Plus,
  RefreshCw,
  SlidersHorizontal,
  Trash2,
  Wand2,
  Youtube,
} from "lucide-react";
import { api } from "./api";
import { AnimeStage } from "./components/AnimeStage";
import { ShotInspector } from "./components/ShotInspector";
import { SimpleCreator } from "./components/SimpleCreator";
import { VisualTimeline } from "./components/VisualTimeline";
import { VoiceBibleModal } from "./components/VoiceBibleModal";
import { YouTubeModal } from "./components/YouTubeModal";
import type {
  AmbientAudioOption,
  AnimeStyle,
  AspectRatio,
  CharacterPortrait,
  CustomVoiceAnchor,
  Episode,
  RecommendedVisionModel,
  RenderStatus,
  ResolutionPreset,
  SeriesProject,
  SfxOption,
  Shot,
  VoiceEngine,
  VoiceOption,
  VoicePresetId,
} from "./types";

export const App: React.FC = () => {
  const [mode, setMode] = useState<"simple" | "studio">("simple");
  const [stageMode, setStageMode] = useState<"video" | "live">("video");
  const [project, setProject] = useState<SeriesProject | null>(null);
  const [voices, setVoices] = useState<VoiceOption[]>([]);
  const [sfxOptions, setSfxOptions] = useState<SfxOption[]>([]);
  const [ambientAudioOptions, setAmbientAudioOptions] = useState<AmbientAudioOption[]>([]);
  const [oauthConfigured, setOauthConfigured] = useState(false);
  const [chatterboxConfigured, setChatterboxConfigured] = useState(false);
  const [geminiConfigured, setGeminiConfigured] = useState(false);
  const [elevenlabsConfigured, setElevenlabsConfigured] = useState(false);
  const [ollamaRunning, setOllamaRunning] = useState(false);
  const [installedVisionModels, setInstalledVisionModels] = useState<string[]>([]);
  const [activeVisionModel, setActiveVisionModel] = useState<string | null>(null);
  const [recommendedVisionModels, setRecommendedVisionModels] = useState<RecommendedVisionModel[]>([]);
  const [activeEpisodeId, setActiveEpisodeId] = useState<string | null>(null);
  const [selectedShotId, setSelectedShotId] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [autoCasting, setAutoCasting] = useState(false);
  const [quickGenerating, setQuickGenerating] = useState(false);
  const [uploadProgressText, setUploadProgressText] = useState<string | null>(null);
  const [renderStatus, setRenderStatus] = useState<RenderStatus | null>(null);
  const [renderVersion, setRenderVersion] = useState(1);
  const [hasUnsavedEdits, setHasUnsavedEdits] = useState(false);
  const [showYouTubeModal, setShowYouTubeModal] = useState(false);
  const [showVoiceBibleModal, setShowVoiceBibleModal] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const bgmInputRef = useRef<HTMLInputElement | null>(null);

  const refreshVisionModels = async () => {
    try {
      const info = await api.getVisionModels();
      setOllamaRunning(Boolean(info.ollama_running));
      setInstalledVisionModels(info.installed_vision_models ?? []);
      setActiveVisionModel(info.active_vision_model ?? null);
      setRecommendedVisionModels(info.recommended_vision_models ?? []);
    } catch {
      // keep existing state on transient error
    }
  };

  useEffect(() => {
    Promise.all([api.getProject(), api.getHealth()])
      .then(([proj, health]) => {
        setProject(proj);
        setVoices(health.voices);
        setSfxOptions(health.sfx_options ?? []);
        setAmbientAudioOptions(health.ambient_audio_options ?? []);
        setOauthConfigured(health.youtube_oauth_configured);
        setChatterboxConfigured(Boolean(health.chatterbox_configured));
        setGeminiConfigured(Boolean(health.gemini_tts_configured));
        setElevenlabsConfigured(Boolean(health.elevenlabs_configured));
        setOllamaRunning(Boolean(health.ollama_running));
        setInstalledVisionModels(health.installed_vision_models ?? []);
        setActiveVisionModel(health.active_vision_model ?? null);
        setRecommendedVisionModels(health.recommended_vision_models ?? []);
        if (proj.episodes.length > 0) {
          const ep = proj.episodes[0];
          setActiveEpisodeId(ep.id);
          if (ep.shots.length > 0) {
            setSelectedShotId(ep.shots[0].id);
          }
          setStageMode(ep.last_render_video_url ? "video" : "live");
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

  // Poll render status while rendering; auto-switch to Rendered Video on finish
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
          setHasUnsavedEdits(false);
          setRenderVersion((v) => v + 1);
          setStageMode("video");
        }
      } catch {
        // ignore transient poll error
      }
    }, 1000);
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

  const persistProject = async (updated: SeriesProject, syncFromServer = false) => {
    setProject(updated);
    try {
      const saved = await api.saveProject(updated);
      if (syncFromServer) {
        setProject(saved);
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to save project");
    }
  };

  const handleSelectVisionModel = async (nextModel: string) => {
    if (!project) return;
    await persistProject({ ...project, vision_model: nextModel });
    await refreshVisionModels();
  };

  const updateActiveEpisode = (patch: Partial<Episode>) => {
    if (!project || !activeEpisode) return;
    setHasUnsavedEdits(true);
    setStageMode("live");
    const updated: SeriesProject = {
      ...project,
      episodes: project.episodes.map((ep) =>
        ep.id === activeEpisode.id ? { ...ep, ...patch } : ep
      ),
    };
    void persistProject(updated);
  };

  const replaceEpisodeInProject = (updatedEp: Episode) => {
    if (!project) return;
    setProject({
      ...project,
      episodes: project.episodes.map((ep) => (ep.id === updatedEp.id ? updatedEp : ep)),
    });
  };

const PRESET_TAG_LINE_RE =
  /^\s*\[(?:([^\]|]+?)\s*\|\s*)?(female_lead|female_mature|female_soft|female|male_deep|male_calm|male|protagonist|mentor|rival|monster|little_girl|little_boy|sidekick|narrator)\]\s*(.*)$/i;

function formatTurnLine(speaker: string, preset: VoicePresetId, text: string): string {
  return speaker.trim() ? `[${speaker.trim()}|${preset}] ${text}` : `[${preset}] ${text}`;
}

function rewriteDialogueVoiceTags(
  dialogue: string,
  newPreset: VoicePresetId,
  onlyReplacePreset?: VoicePresetId,
  onlyMatchSpeaker?: string
): string {
  const rawLines = dialogue.split(/\r?\n/).filter((l) => l.trim().length > 0);
  if (rawLines.length === 0) return dialogue;
  const hasAnyTag = rawLines.some((l) => PRESET_TAG_LINE_RE.test(l));
  if (!hasAnyTag) return dialogue;

  const targetSpLower = (onlyMatchSpeaker ?? "").trim().toLowerCase();

  const mapped = rawLines.map((ln) => {
    const m = ln.match(PRESET_TAG_LINE_RE);
    if (!m) {
      return { speaker: "", preset: newPreset, text: ln.trim() };
    }
    const speaker = (m[1] ?? "").trim();
    const cur = m[2].toLowerCase() as VoicePresetId;
    const text = m[3].trim();
    if (targetSpLower) {
      if (speaker.toLowerCase() === targetSpLower) {
        return { speaker, preset: newPreset, text };
      }
      return { speaker, preset: cur, text };
    }
    if (!onlyReplacePreset || cur === onlyReplacePreset) {
      return { speaker, preset: newPreset, text };
    }
    return { speaker, preset: cur, text };
  });

  const uniquePresets = new Set(mapped.map((t) => t.preset));
  const uniqueSpeakers = new Set(mapped.map((t) => t.speaker.toLowerCase()).filter(Boolean));
  if (uniquePresets.size === 1 && uniqueSpeakers.size <= 1) {
    return mapped.map((t) => t.text).join(" ").trim();
  }
  return mapped.map((t) => formatTurnLine(t.speaker, t.preset, t.text)).join("\n");
}


  const handleBindCharacterVoice = (
    shotId: string,
    turnIdx: number,
    characterName: string,
    newPreset: VoicePresetId,
    oldPreset: VoicePresetId,
    syncAcrossManhwa: boolean
  ): number => {
    if (!project) return 0;
    const cleanName = characterName.trim();
    const cleanLower = cleanName.toLowerCase();

    // 1. Update Series Voice Bible atomically when binding any named character
    const nextBible: Record<string, VoicePresetId> = { ...(project.voice_bible ?? {}) };
    if (cleanName) {
      for (const k of Object.keys(nextBible)) {
        if (k.trim().toLowerCase() === cleanLower) delete nextBible[k];
      }
      nextBible[cleanName] = newPreset;
    }

    // 2. Update target panel + all matching character panels across ALL episodes in ONE atomic save
    let updatedCount = 0;
    const nextEpisodes = project.episodes.map((ep) => ({
      ...ep,
      shots: ep.shots.map((s) => {
        if (s.id === shotId) {
          updatedCount += 1;
          const rawLines = s.dialogue.split(/\r?\n/).filter((l) => l.trim().length > 0);
          const hasTags = rawLines.some((l) => PRESET_TAG_LINE_RE.test(l));
          if (!hasTags) {
            return { ...s, voice_preset: newPreset };
          }
          const turns = rawLines.map((ln) => {
            const m = ln.match(PRESET_TAG_LINE_RE);
            return m
              ? {
                  speaker: (m[1] ?? "").trim(),
                  preset: m[2].toLowerCase() as VoicePresetId,
                  text: m[3].trim(),
                }
              : { speaker: s.speaker_name.trim(), preset: s.voice_preset, text: ln.trim() };
          });
          const mapped = turns.map((t, i) => {
            if (i === turnIdx) return { ...t, preset: newPreset };
            if (syncAcrossManhwa && cleanLower && t.speaker.toLowerCase() === cleanLower) {
              return { ...t, preset: newPreset };
            }
            if (syncAcrossManhwa && !cleanLower && t.preset === oldPreset) {
              return { ...t, preset: newPreset };
            }
            return t;
          });
          const uniquePresets = new Set(mapped.map((t) => t.preset));
          const uniqueSpeakers = new Set(mapped.map((t) => t.speaker.toLowerCase()).filter(Boolean));
          const nextDialogue =
            uniquePresets.size === 1 && uniqueSpeakers.size <= 1
              ? mapped.map((t) => t.text).join(" ").trim()
              : mapped.map((t) => formatTurnLine(t.speaker, t.preset, t.text)).join("\n");
          return {
            ...s,
            voice_preset: mapped[0]?.preset ?? newPreset,
            dialogue: nextDialogue,
          };
        }

        if (!syncAcrossManhwa) return s;

        // If a character name is set, match EVERY single-speaker AND multi-speaker panel with that character
        if (cleanName) {
          if (s.speaker_name.trim().toLowerCase() === cleanLower) {
            updatedCount += 1;
            return {
              ...s,
              voice_preset: newPreset,
              dialogue: rewriteDialogueVoiceTags(s.dialogue, newPreset),
            };
          }
          const nextDlg = rewriteDialogueVoiceTags(s.dialogue, newPreset, undefined, cleanName);
          if (nextDlg !== s.dialogue) {
            updatedCount += 1;
            const firstMatch = nextDlg.match(PRESET_TAG_LINE_RE);
            return {
              ...s,
              voice_preset: firstMatch
                ? (firstMatch[2].toLowerCase() as VoicePresetId)
                : s.voice_preset,
              dialogue: nextDlg,
            };
          }
          return s;
        }

        // Unnamed speaker fallback: sync unnamed shots across the manhwa that used oldPreset
        if (!s.speaker_name.trim()) {
          const nextDlg = rewriteDialogueVoiceTags(s.dialogue, newPreset, oldPreset);
          if (s.voice_preset === oldPreset || nextDlg !== s.dialogue) {
            updatedCount += 1;
            const firstMatch = nextDlg.match(PRESET_TAG_LINE_RE);
            return {
              ...s,
              voice_preset: firstMatch
                ? (firstMatch[2].toLowerCase() as VoicePresetId)
                : newPreset,
              dialogue: nextDlg,
            };
          }
        }
        return s;
      }),
    }));

    setHasUnsavedEdits(true);
    setStageMode("live");
    void persistProject({ ...project, voice_bible: nextBible, episodes: nextEpisodes });
    return updatedCount;
  };

  const handleSaveVoiceBibleModal = (
    nextBible: Record<string, VoicePresetId>,
    nextAliases: Record<string, string>,
    nextCustomAnchors: Record<string, CustomVoiceAnchor>,
    nextCharacterPortraits: Record<string, CharacterPortrait>,
    applyAllEpisodes: boolean
  ) => {
    if (!project) return;
    if (applyAllEpisodes) {
      setHasUnsavedEdits(true);
      setStageMode("live");
    }
    void persistProject(
      {
        ...project,
        voice_bible: nextBible,
        character_aliases: nextAliases,
        custom_voice_anchors: nextCustomAnchors,
        character_portraits: nextCharacterPortraits,
      },
      applyAllEpisodes
    );
  };

  const handleAddEpisode = async () => {
    if (!project) return;
    try {
      const ep = await api.createEpisode(`Episode ${project.episodes.length + 1}`);
      const next: SeriesProject = { ...project, episodes: [...project.episodes, ep] };
      setProject(next);
      setActiveEpisodeId(ep.id);
      setSelectedShotId(null);
      setHasUnsavedEdits(false);
      setStageMode("live");
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Could not add episode");
    }
  };

  const handleDeleteAllEpisodes = async () => {
    if (!project) return;
    const confirmed = window.confirm(
      `Delete ALL ${project.episodes.length} episode(s) and every panel inside them? This resets to a fresh empty Episode 1.`
    );
    if (!confirmed) return;
    setErrorBanner(null);
    try {
      const fresh = await api.deleteAllEpisodes();
      setProject(fresh);
      setActiveEpisodeId(fresh.episodes[0]?.id ?? null);
      setSelectedShotId(null);
      setRenderStatus(null);
      setHasUnsavedEdits(false);
      setStageMode("live");
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Could not delete all episodes");
    }
  };

  const handleDeleteAllShots = async () => {
    if (!project || !activeEpisode) return;
    setErrorBanner(null);
    try {
      const clearedEp = await api.resetEpisodeShots(activeEpisode.id);
      setProject({
        ...project,
        episodes: project.episodes.map((ep) => (ep.id === clearedEp.id ? clearedEp : ep)),
      });
      setSelectedShotId(null);
      setRenderStatus(null);
      setHasUnsavedEdits(false);
      setStageMode("live");
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Could not delete all panels");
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
      setHasUnsavedEdits(true);
      setStageMode("live");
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
      setHasUnsavedEdits(true);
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


  const handleReorderShots = (fromIndex: number, toIndex: number) => {
    if (!activeEpisode || fromIndex === toIndex) return;
    if (
      fromIndex < 0 ||
      toIndex < 0 ||
      fromIndex >= activeEpisode.shots.length ||
      toIndex >= activeEpisode.shots.length
    ) {
      return;
    }
    const copy = [...activeEpisode.shots];
    const [moved] = copy.splice(fromIndex, 1);
    copy.splice(toIndex, 0, moved);
    updateActiveEpisode({ shots: copy });
  };

  const handleTrimShotDuration = (shotId: string, deltaSec: number) => {
    if (!activeEpisode) return;
    const nextShots = activeEpisode.shots.map((s) => {
      if (s.id !== shotId) return s;
      const nextDur = Math.max(1.0, Math.min(20.0, Number((s.duration_sec + deltaSec).toFixed(1))));
      return { ...s, duration_sec: nextDur };
    });
    updateActiveEpisode({ shots: nextShots });
  };

  const handleDeleteShot = (shotId: string) => {
    if (!activeEpisode) return;
    const remaining = activeEpisode.shots.filter((s) => s.id !== shotId);
    updateActiveEpisode({ shots: remaining });
    if (selectedShotId === shotId) {
      setSelectedShotId(remaining[0]?.id ?? null);
    }
  };

  const handleAutoCast = async () => {
    if (!project || !activeEpisode) return;
    setAutoCasting(true);
    setErrorBanner(null);
    try {
      const updatedEp = await api.autoCastEpisode(activeEpisode.id);
      setProject({
        ...project,
        episodes: project.episodes.map((e) => (e.id === updatedEp.id ? updatedEp : e)),
      });
      setHasUnsavedEdits(true);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Auto-cast failed");
    } finally {
      setAutoCasting(false);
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
    const flowStartedMs = Date.now();
    setQuickGenerating(true);
    setUploadProgressText("Preparing high-quality episode...");
    setErrorBanner(null);
    try {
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
      const prepElapsedSec = Math.max(0, (Date.now() - flowStartedMs) / 1000);
      const job = await api.startRender(activeEpisode.id, prepElapsedSec);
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
        <header className="flex h-12 shrink-0 items-center justify-between border-b bg-studio-surface px-4">
          <div className="flex items-center gap-2">
            <div className="flex h-7 w-7 items-center justify-center rounded-md bg-studio-vermilion text-white">
              <Clapperboard className="h-4 w-4" />
            </div>
            <span className="font-display text-sm font-bold tracking-tight">
              AniForge Studio
            </span>
          </div>

          <div className="flex items-center gap-2">
            <div
              className="flex items-center gap-0.5 rounded-lg border bg-studio-canvas p-0.5"
              title={
                elevenlabsConfigured
                  ? "Choose local Qwen3-TTS (free) or ElevenLabs Cloud Studio"
                  : "Add ELEVENLABS_API_KEY to backend/.env to enable ElevenLabs (auto-falls back to Qwen3)"
              }
            >
              <button
                type="button"
                onClick={() => updateActiveEpisode({ voice_engine: "local" })}
                className={`rounded-md px-2 py-1 text-[11px] font-medium transition ${
                  (activeEpisode.voice_engine ?? "local") === "local"
                    ? "bg-studio-elevated text-studio-ink"
                    : "text-studio-muted hover:text-studio-ink"
                }`}
              >
                Qwen3 Local
              </button>
              <button
                type="button"
                onClick={() => updateActiveEpisode({ voice_engine: "chatterbox" })}
                title={
                  chatterboxConfigured
                    ? "Chatterbox Expressive Local MLX (Ready — high emotion & custom voice cloning)"
                    : "Run ./setup_local_ai.sh --chatterbox to download Chatterbox MLX (falls back to Qwen3)"
                }
                className={`flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium transition ${
                  activeEpisode.voice_engine === "chatterbox"
                    ? "bg-studio-cobalt text-white"
                    : "text-studio-muted hover:text-studio-ink"
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    chatterboxConfigured ? "bg-emerald-400" : "bg-amber-400"
                  }`}
                />
                Chatterbox
              </button>
              <button
                type="button"
                onClick={() => updateActiveEpisode({ voice_engine: "gemini" })}
                title={
                  geminiConfigured
                    ? "Google AI Studio Gemini TTS (Ready)"
                    : "Add GEMINI_API_KEY to backend/.env (falls back to Qwen3)"
                }
                className={`flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium transition ${
                  activeEpisode.voice_engine === "gemini"
                    ? "bg-studio-cobalt text-white"
                    : "text-studio-muted hover:text-studio-ink"
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    geminiConfigured ? "bg-emerald-400" : "bg-amber-400"
                  }`}
                />
                Gemini TTS
              </button>
              <button
                type="button"
                onClick={() => updateActiveEpisode({ voice_engine: "elevenlabs" })}
                title={
                  elevenlabsConfigured
                    ? "ElevenLabs Cloud Studio (Ready)"
                    : "Add ELEVENLABS_API_KEY to backend/.env (falls back to Qwen3)"
                }
                className={`flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium transition ${
                  activeEpisode.voice_engine === "elevenlabs"
                    ? "bg-studio-cobalt text-white"
                    : "text-studio-muted hover:text-studio-ink"
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    elevenlabsConfigured ? "bg-emerald-400" : "bg-amber-400"
                  }`}
                />
                ElevenLabs
              </button>
            </div>

            <div
              className="flex items-center gap-1.5 rounded-lg border bg-studio-canvas px-2 py-1"
              title={
                ollamaRunning
                  ? `Local Ollama Vision (${activeVisionModel ?? "no vision model pulled"}) — switch models or pull gemma4:26b / qwen3-vl:32b`
                  : "Ollama is offline — start the app or run 'ollama serve' for local Vision casting"
              }
            >
              <span
                className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                  ollamaRunning && installedVisionModels.length > 0
                    ? "bg-emerald-400"
                    : "bg-amber-400"
                }`}
              />
              <select
                value={project.vision_model ?? "auto"}
                onChange={(e) => void handleSelectVisionModel(e.target.value)}
                onFocus={() => void refreshVisionModels()}
                className="bg-transparent text-[11px] font-medium text-studio-ink focus:outline-none"
                aria-label="Local Vision Model"
              >
                <option value="auto">
                  Vision: Auto{activeVisionModel ? ` (${activeVisionModel})` : ""}
                </option>
                {installedVisionModels.map((m) => (
                  <option key={m} value={m}>
                    Vision: {m}
                  </option>
                ))}
                {recommendedVisionModels
                  .filter((r) => !r.installed && !installedVisionModels.includes(r.id))
                  .map((r) => (
                    <option key={r.id} value={r.id} disabled>
                      {r.label} (ollama pull {r.id})
                    </option>
                  ))}
              </select>
            </div>

            <div className="flex items-center gap-1 rounded-lg border bg-studio-canvas p-0.5">
              <button
                type="button"
                onClick={() => setMode("simple")}
                className="flex items-center gap-1 rounded-md bg-studio-elevated px-2.5 py-1 text-xs font-semibold text-studio-ink"
              >
                <Wand2 className="h-3.5 w-3.5 text-studio-vermilion" />
                Simple
              </button>
              <button
                type="button"
                onClick={() => {
                  setMode("studio");
                  setStageMode(activeEpisode.last_render_video_url ? "video" : "live");
                }}
                className="flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium text-studio-muted hover:text-studio-ink"
              >
                <SlidersHorizontal className="h-3.5 w-3.5" />
                Edit &amp; Tune
              </button>
            </div>
          </div>
        </header>

        {errorBanner && (
          <div className="flex items-center justify-between border-b border-studio-vermilion/40 bg-studio-vermilion/15 px-4 py-1.5 text-xs text-red-200">
            <span>{errorBanner}</span>
            <button type="button" onClick={() => setErrorBanner(null)} className="underline">
              Dismiss
            </button>
          </div>
        )}

        <SimpleCreator
          episode={activeEpisode}
          renderStatus={renderStatus}
          renderVersion={renderVersion}
          generating={quickGenerating}
          uploadProgressText={uploadProgressText}
          onQuickGenerate={handleQuickGenerate}
          onOpenTuneMode={() => {
            setMode("studio");
            setStageMode(activeEpisode.last_render_video_url ? "video" : "live");
          }}
        />
      </div>
    );
  }

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-studio-canvas text-studio-ink">
      {/* Compact Non-Overflowing Top Bar */}
      <header className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b bg-studio-surface px-3 py-2">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setMode("simple")}
            className="flex items-center gap-1 rounded-md border bg-studio-canvas px-2 py-1 text-xs font-medium text-studio-ink hover:bg-studio-elevated"
            title="Back to Simple 1-click mode"
          >
            <Wand2 className="h-3.5 w-3.5 text-studio-vermilion" />
            Simple
          </button>

          <select
            value={activeEpisode.id}
            onChange={(e) => {
              const ep = project.episodes.find((x) => x.id === e.target.value);
              if (ep) {
                setActiveEpisodeId(ep.id);
                setSelectedShotId(ep.shots[0]?.id ?? null);
                setHasUnsavedEdits(false);
                setStageMode(ep.last_render_video_url ? "video" : "live");
              }
            }}
            className="rounded-md border bg-studio-canvas px-2 py-1 text-xs font-medium text-studio-ink"
          >
            {project.episodes.map((ep) => (
              <option key={ep.id} value={ep.id}>
                Ep {ep.number}
              </option>
            ))}
          </select>

          <button
            type="button"
            disabled={project.episodes.length >= 12}
            onClick={handleAddEpisode}
            title="New Episode"
            className="rounded-md border bg-studio-elevated p-1 text-studio-ink hover:bg-studio-border disabled:opacity-35"
          >
            <Plus className="h-3.5 w-3.5" />
          </button>

          <button
            type="button"
            onClick={handleDeleteAllEpisodes}
            title="Delete ALL episodes at once"
            className="flex items-center gap-1 rounded-md border border-red-500/30 bg-red-500/10 px-1.5 py-1 text-[11px] font-medium text-red-300 hover:bg-red-500/20"
          >
            <Trash2 className="h-3 w-3" />
            All Eps
          </button>

          <select
            value={activeEpisode.anime_style}
            onChange={(e) => updateActiveEpisode({ anime_style: e.target.value as AnimeStyle })}
            className="rounded-md border bg-studio-canvas px-2 py-1 text-xs text-studio-ink"
            title="Anime Style"
          >
            <option value="shonen_vibrant">Shonen</option>
            <option value="dark_seinen">Seinen</option>
            <option value="ghibli_warm">Ghibli</option>
            <option value="cyberpunk_neon">Neon</option>
            <option value="original">Original</option>
          </select>

          <select
            value={activeEpisode.aspect_ratio}
            onChange={(e) =>
              updateActiveEpisode({ aspect_ratio: e.target.value as AspectRatio })
            }
            className="rounded-md border bg-studio-canvas px-2 py-1 text-xs text-studio-ink"
          >
            <option value="16:9">16:9</option>
            <option value="9:16">9:16</option>
          </select>

          <select
            value={activeEpisode.resolution}
            onChange={(e) =>
              updateActiveEpisode({ resolution: e.target.value as ResolutionPreset })
            }
            className="rounded-md border bg-studio-canvas px-2 py-1 text-xs text-studio-ink"
          >
            <option value="1080p">1080p</option>
            <option value="4k">4K</option>
          </select>

          <select
            value={activeEpisode.voice_engine ?? "local"}
            onChange={(e) =>
              updateActiveEpisode({ voice_engine: e.target.value as VoiceEngine })
            }
            title={
              elevenlabsConfigured
                ? "Voice Engine: Qwen3 Local (Free) or ElevenLabs Cloud"
                : "Add ELEVENLABS_API_KEY in backend/.env to use ElevenLabs (falls back to Qwen3)"
            }
            className="rounded-md border bg-studio-canvas px-2 py-1 text-xs text-studio-ink"
          >
            <option value="local">Voice: Qwen3 Local</option>
            <option value="chatterbox">
              {chatterboxConfigured
                ? "Voice: Chatterbox Expressive (Ready)"
                : "Voice: Chatterbox Expressive (Run Setup)"}
            </option>
            <option value="gemini">
              {geminiConfigured ? "Voice: Gemini TTS (Ready)" : "Voice: Gemini TTS (Add Key)"}
            </option>
            <option value="elevenlabs">
              {elevenlabsConfigured ? "Voice: ElevenLabs (Ready)" : "Voice: ElevenLabs (Add Key)"}
            </option>
          </select>

          <select
            value={project.vision_model ?? "auto"}
            onChange={(e) => void handleSelectVisionModel(e.target.value)}
            onFocus={() => void refreshVisionModels()}
            title={
              ollamaRunning
                ? `Local Ollama Vision (${activeVisionModel ?? "no vision model installed"})`
                : "Ollama is offline — start Ollama for local Vision casting"
            }
            className="rounded-md border bg-studio-canvas px-2 py-1 text-xs text-studio-ink"
          >
            <option value="auto">
              Vision: Auto{activeVisionModel ? ` (${activeVisionModel})` : ""}
            </option>
            {installedVisionModels.map((m) => (
              <option key={m} value={m}>
                Vision: {m}
              </option>
            ))}
            {recommendedVisionModels
              .filter((r) => !r.installed && !installedVisionModels.includes(r.id))
              .map((r) => (
                <option key={r.id} value={r.id} disabled>
                  {r.label} (ollama pull {r.id})
                </option>
              ))}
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
            className="flex items-center gap-1 rounded-md border bg-studio-elevated px-2 py-1 text-xs text-studio-ink hover:bg-studio-border"
            title="Upload custom BGM"
          >
            <Music className="h-3.5 w-3.5 text-studio-cobalt" />
            BGM
          </button>

          <button
            type="button"
            disabled={autoCasting || activeEpisode.shots.length === 0}
            onClick={handleAutoCast}
            className="flex items-center gap-1 rounded-md border bg-studio-elevated px-2 py-1 text-xs text-studio-ink hover:bg-studio-border disabled:opacity-40"
            title="Inspect every panel and auto-assign exact female/male/old man/monster voices per speech bubble"
          >
            <Wand2 className={`h-3.5 w-3.5 text-amber-400 ${autoCasting ? "animate-spin" : ""}`} />
            {autoCasting ? "Casting..." : "Auto-Cast"}
          </button>

          <button
            type="button"
            onClick={() => setShowVoiceBibleModal(true)}
            className="flex items-center gap-1 rounded-md border bg-studio-elevated px-2 py-1 text-xs text-studio-ink hover:bg-studio-border"
            title="Manage series-wide Character Voice Bible across all episodes"
          >
            <BookMarked className="h-3.5 w-3.5 text-emerald-400" />
            Bible
            {Object.keys(project.voice_bible ?? {}).length > 0 && (
              <span className="rounded bg-emerald-500/20 px-1 text-[10px] font-bold text-emerald-300">
                {Object.keys(project.voice_bible ?? {}).length}
              </span>
            )}
          </button>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            disabled={isRendering || activeEpisode.shots.length === 0}
            onClick={handleRender}
            className={`flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-semibold transition disabled:opacity-40 ${
              hasUnsavedEdits
                ? "bg-amber-500 text-black hover:brightness-110"
                : "bg-studio-cobalt text-white hover:brightness-110"
            }`}
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isRendering ? "animate-spin" : ""}`} />
            {isRendering
              ? `${renderStatus?.progress ?? 0}%`
              : hasUnsavedEdits
                ? "Update Video"
                : "Render"}
          </button>

          {(activeEpisode.last_render_video_url || renderStatus?.video_url) && !isRendering && (
            <a
              href={api.getDownloadUrl(activeEpisode.id)}
              download
              className="flex items-center gap-1 rounded-md border bg-studio-elevated px-2.5 py-1 text-xs font-semibold text-studio-ink hover:bg-studio-border"
            >
              <Download className="h-3.5 w-3.5 text-emerald-400" />
              Download
            </a>
          )}

          <button
            type="button"
            onClick={() => setShowYouTubeModal(true)}
            className="flex items-center gap-1 rounded-md bg-studio-vermilion px-2.5 py-1 text-xs font-semibold text-white hover:brightness-110"
          >
            <Youtube className="h-3.5 w-3.5" />
            YouTube
          </button>
        </div>
      </header>

      {errorBanner && (
        <div className="flex items-center justify-between border-b border-studio-vermilion/40 bg-studio-vermilion/15 px-4 py-1.5 text-xs text-red-200">
          <span>{errorBanner}</span>
          <button type="button" onClick={() => setErrorBanner(null)} className="underline">
            Dismiss
          </button>
        </div>
      )}

      {/* Clean 2-Pane Studio Workspace + Bottom Timeline */}
      <main className="flex min-h-0 flex-1 overflow-hidden">
        <AnimeStage
          episode={activeEpisode}
          selectedShot={selectedShot}
          selectedIndex={selectedShotIndex}
          stageMode={stageMode}
          renderVersion={renderVersion}
          hasUnsavedEdits={hasUnsavedEdits}
          renderStatus={renderStatus}
          onChangeStageMode={setStageMode}
          onSelectShotIndex={(idx) => {
            const target = activeEpisode.shots[idx];
            if (target) setSelectedShotId(target.id);
          }}
          onRender={handleRender}
        />

        <ShotInspector
          episode={activeEpisode}
          shot={selectedShot}
          voices={voices}
          sfxOptions={sfxOptions}
          ambientAudioOptions={ambientAudioOptions}
          onChangeShot={handleUpdateShot}
          onUpdateEpisode={updateActiveEpisode}
          onBindCharacterVoice={handleBindCharacterVoice}
          onEpisodeReplaced={(updatedEp) => {
            replaceEpisodeInProject(updatedEp);
            setHasUnsavedEdits(true);
            if (updatedEp.shots.length > 0) {
              setSelectedShotId(updatedEp.shots[0].id);
            }
          }}
        />
      </main>

      <VisualTimeline
        shots={activeEpisode.shots}
        selectedShotId={selectedShotId}
        uploading={uploading}
        onSelectShot={(id) => {
          setSelectedShotId(id);
          setStageMode("live");
        }}
        onUploadPanels={handleUploadPanels}
        onReorderShots={handleReorderShots}
        onTrimShotDuration={handleTrimShotDuration}
        onDeleteShot={handleDeleteShot}
        onDeleteAllShots={handleDeleteAllShots}
      />

      {showYouTubeModal && (
        <YouTubeModal
          episode={activeEpisode}
          seriesTitle={project.title}
          oauthConfigured={oauthConfigured}
          onEpisodeUpdated={replaceEpisodeInProject}
          onClose={() => setShowYouTubeModal(false)}
        />
      )}

      {showVoiceBibleModal && (
        <VoiceBibleModal
          voiceBible={project.voice_bible ?? {}}
          characterAliases={project.character_aliases ?? {}}
          customVoiceAnchors={project.custom_voice_anchors ?? {}}
          characterPortraits={project.character_portraits ?? {}}
          voices={voices}
          onSave={handleSaveVoiceBibleModal}
          onProjectUpdated={setProject}
          onClose={() => setShowVoiceBibleModal(false)}
        />
      )}
    </div>
  );
};
