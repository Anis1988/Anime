import type {
  AmbientAudio,
  CharacterPortrait,
  CustomVoiceAnchor,
  Episode,
  HealthInfo,
  RenderStatus,
  SeriesProject,
  SfxCue,
  VisionModelsInfo,
  VoiceEngine,
  VoicePresetId,
  YouTubePackage,
} from "./types";

async function checkJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const errText = await res.text();
    let msg = errText;
    try {
      const parsed = JSON.parse(errText);
      if (parsed.detail) msg = parsed.detail;
    } catch {
      // keep raw text
    }
    throw new Error(msg || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  async getHealth(): Promise<HealthInfo> {
    return checkJson(await fetch("/api/health"));
  },

  async getVisionModels(): Promise<VisionModelsInfo> {
    return checkJson(await fetch("/api/vision-models"));
  },

  async getProject(): Promise<SeriesProject> {
    return checkJson(await fetch("/api/project"));
  },

  async saveProject(project: SeriesProject): Promise<SeriesProject> {
    return checkJson(
      await fetch("/api/project", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(project),
      })
    );
  },

  async createEpisode(title: string): Promise<Episode> {
    const form = new FormData();
    form.append("title", title);
    return checkJson(await fetch("/api/episodes", { method: "POST", body: form }));
  },

  async deleteAllEpisodes(): Promise<SeriesProject> {
    return checkJson(
      await fetch("/api/episodes/reset-all", { method: "POST" })
    );
  },

  async resetEpisodeShots(episodeId: string): Promise<Episode> {
    return checkJson(
      await fetch(`/api/episodes/${episodeId}/reset-shots`, { method: "POST" })
    );
  },

  async uploadPanels(
    episodeId: string,
    files: FileList | File[],
    autoSlice: boolean,
    autoOcr: boolean
  ): Promise<Episode> {
    const form = new FormData();
    Array.from(files).forEach((f) => form.append("files", f));
    form.append("auto_slice", String(autoSlice));
    form.append("auto_ocr", String(autoOcr));
    return checkJson(
      await fetch(`/api/episodes/${episodeId}/upload-panels`, {
        method: "POST",
        body: form,
      })
    );
  },

  getDownloadUrl(episodeId: string): string {
    return `/api/episodes/${episodeId}/download`;
  },

  getShortsDownloadUrl(episodeId: string): string {
    return `/api/episodes/${episodeId}/download-shorts`;
  },

  async ocrShot(episodeId: string, shotId: string): Promise<import("./types").Shot> {
    return checkJson(
      await fetch(`/api/episodes/${episodeId}/shots/${shotId}/ocr`, {
        method: "POST",
      })
    );
  },

  async resliceShot(episodeId: string, shotId: string): Promise<Episode> {
    return checkJson(
      await fetch(`/api/episodes/${episodeId}/shots/${shotId}/slice`, {
        method: "POST",
      })
    );
  },

  async previewShot(
    episodeId: string,
    shotId: string
  ): Promise<{ video_url: string; elapsed_sec: number }> {
    return checkJson(
      await fetch(`/api/episodes/${episodeId}/shots/${shotId}/preview`, {
        method: "POST",
      })
    );
  },

  async autoCastEpisode(episodeId: string): Promise<Episode> {
    return checkJson(
      await fetch(`/api/episodes/${episodeId}/auto-cast`, {
        method: "POST",
      })
    );
  },

  async uploadBgm(episodeId: string, file: File): Promise<Episode> {
    const form = new FormData();
    form.append("file", file);
    return checkJson(
      await fetch(`/api/episodes/${episodeId}/upload-bgm`, {
        method: "POST",
        body: form,
      })
    );
  },

  async uploadVoiceAnchor(
    characterName: string,
    file: File,
    refText = ""
  ): Promise<{ character_name: string; anchor: CustomVoiceAnchor; project: SeriesProject }> {
    const form = new FormData();
    form.append("character_name", characterName);
    form.append("ref_text", refText);
    form.append("file", file);
    return checkJson(await fetch("/api/voice-anchors/upload", { method: "POST", body: form }));
  },

  async deleteVoiceAnchor(characterName: string): Promise<SeriesProject> {
    return checkJson(
      await fetch(`/api/voice-anchors/${encodeURIComponent(characterName)}`, {
        method: "DELETE",
      })
    );
  },

  async uploadCharacterPortrait(
    characterName: string,
    file: File,
    visualNotes = ""
  ): Promise<{ character_name: string; portrait: CharacterPortrait; project: SeriesProject }> {
    const form = new FormData();
    form.append("character_name", characterName);
    form.append("visual_notes", visualNotes);
    form.append("file", file);
    return checkJson(await fetch("/api/character-portraits/upload", { method: "POST", body: form }));
  },

  async deleteCharacterPortrait(characterName: string): Promise<SeriesProject> {
    return checkJson(
      await fetch(`/api/character-portraits/${encodeURIComponent(characterName)}`, {
        method: "DELETE",
      })
    );
  },

  async previewVoice(
    text: string,
    voicePreset: VoicePresetId,
    voiceEngine: VoiceEngine = "local",
    speakerName = ""
  ): Promise<Blob> {
    const res = await fetch("/api/voice/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        voice_preset: voicePreset,
        voice_engine: voiceEngine,
        speaker_name: speakerName,
      }),
    });
    if (!res.ok) throw new Error("Could not synthesize preview voice.");
    return res.blob();
  },

  async previewSfx(sfx: SfxCue): Promise<Blob> {
    const res = await fetch("/api/sfx/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sfx }),
    });
    if (!res.ok) throw new Error("Select a specific SFX cue to audition.");
    return res.blob();
  },

  async previewAmbientAudio(ambientAudio: AmbientAudio): Promise<Blob> {
    const res = await fetch("/api/ambient-audio/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ambient_audio: ambientAudio }),
    });
    if (!res.ok) throw new Error("Select a specific ambient audio layer to audition.");
    return res.blob();
  },

  async startRender(episodeId: string, prepElapsedSec = 0): Promise<RenderStatus> {
    const query =
      prepElapsedSec > 0 ? `?prep_elapsed_sec=${encodeURIComponent(prepElapsedSec.toFixed(1))}` : "";
    return checkJson(await fetch(`/api/episodes/${episodeId}/render${query}`, { method: "POST" }));
  },

  async quickGenerate(
    files: File[],
    episodeId?: string
  ): Promise<{ episode: Episode; render_job: RenderStatus }> {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    if (episodeId) {
      form.append("episode_id", episodeId);
    }
    return checkJson(await fetch("/api/quick-generate", { method: "POST", body: form }));
  },

  async getRenderStatus(jobId: string): Promise<RenderStatus> {
    return checkJson(await fetch(`/api/renders/${jobId}`));
  },

  async selectThumbnailShot(episodeId: string, shotId: string): Promise<Episode> {
    return checkJson(
      await fetch(`/api/episodes/${episodeId}/thumbnail`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ shot_id: shotId }),
      })
    );
  },

  async getYouTubePackage(episodeId: string): Promise<YouTubePackage> {
    return checkJson(await fetch(`/api/episodes/${episodeId}/youtube-package`));
  },

  async renderShorts(
    episodeId: string,
    maxPanels = 5,
    burnCaptions = true
  ): Promise<{
    video_url: string;
    download_url: string;
    elapsed_sec: number;
    episode: Episode;
  }> {
    return checkJson(
      await fetch(`/api/episodes/${episodeId}/render-shorts`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ max_panels: maxPanels, burn_captions: burnCaptions }),
      })
    );
  },

  async deployToYouTube(
    episodeId: string,
    payload: {
      title: string;
      description: string;
      tags: string[];
      privacy_status: "private" | "unlisted" | "public";
      mode: "bundle" | "direct_upload";
    }
  ): Promise<{
    status: string;
    bundle_path?: string;
    files?: string[];
    video_id?: string;
    youtube_url?: string;
  }> {
    return checkJson(
      await fetch(`/api/episodes/${episodeId}/youtube`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      })
    );
  },
};
