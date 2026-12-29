import React, { useEffect, useState } from "react";
import {
  CheckCircle2,
  Download,
  FolderOutput,
  Image as ImageIcon,
  Loader2,
  Smartphone,
  Sparkles,
  UploadCloud,
  X,
} from "lucide-react";
import { api } from "../api";
import type { Episode } from "../types";

interface YouTubeModalProps {
  episode: Episode;
  seriesTitle: string;
  oauthConfigured: boolean;
  onEpisodeUpdated: (ep: Episode) => void;
  onClose: () => void;
}

export const YouTubeModal: React.FC<YouTubeModalProps> = ({
  episode,
  seriesTitle,
  oauthConfigured,
  onEpisodeUpdated,
  onClose,
}) => {
  const [title, setTitle] = useState(`${seriesTitle} — ${episode.title} [2D Anime]`);
  const [description, setDescription] = useState(
    `${episode.title} from ${seriesTitle}.\n\nCreated locally in 2D anime style with AniForge Studio.\n\n#anime #manhwa #2danimation`
  );
  const [tagsText, setTagsText] = useState("anime, manhwa, 2d animation, motion comic, episode");
  const [privacy, setPrivacy] = useState<"private" | "unlisted" | "public">("unlisted");
  const [submitting, setSubmitting] = useState(false);
  const [autoFilling, setAutoFilling] = useState(false);
  const [pickingThumb, setPickingThumb] = useState<string | null>(null);
  const [renderingShorts, setRenderingShorts] = useState(false);
  const [shortsCaptions, setShortsCaptions] = useState(true);
  const [shortsElapsed, setShortsElapsed] = useState<number | null>(null);
  const [resultMsg, setResultMsg] = useState<string | null>(null);
  const [resultUrl, setResultUrl] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadAutoPackage = async () => {
    setAutoFilling(true);
    try {
      const pkg = await api.getYouTubePackage(episode.id);
      setTitle(pkg.title);
      setDescription(pkg.description);
      setTagsText(pkg.tags.join(", "));
    } catch {
      // keep defaults
    } finally {
      setAutoFilling(false);
    }
  };

  useEffect(() => {
    void loadAutoPackage();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [episode.id]);

  const handleSelectThumbnail = async (shotId: string) => {
    setPickingThumb(shotId);
    setErrorMsg(null);
    try {
      const updated = await api.selectThumbnailShot(episode.id, shotId);
      onEpisodeUpdated(updated);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to update thumbnail");
    } finally {
      setPickingThumb(null);
    }
  };

  const handleRenderShorts = async () => {
    setRenderingShorts(true);
    setErrorMsg(null);
    try {
      const res = await api.renderShorts(episode.id, 5, shortsCaptions);
      setShortsElapsed(res.elapsed_sec);
      onEpisodeUpdated(res.episode);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Shorts render failed");
    } finally {
      setRenderingShorts(false);
    }
  };

  const handleDeploy = async (mode: "bundle" | "direct_upload") => {
    setSubmitting(true);
    setErrorMsg(null);
    setResultMsg(null);
    setResultUrl(null);
    try {
      const tags = tagsText
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);
      const res = await api.deployToYouTube(episode.id, {
        title,
        description,
        tags,
        privacy_status: privacy,
        mode,
      });
      if (res.status === "uploaded" && res.youtube_url) {
        setResultMsg(`Uploaded to YouTube (${privacy}).`);
        setResultUrl(res.youtube_url);
      } else {
        setResultMsg(`YouTube bundle exported to: ${res.bundle_path}`);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Deployment failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
      <div className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-xl border bg-studio-surface shadow-2xl">
        <div className="flex items-center justify-between border-b px-5 py-3.5">
          <h2 className="font-display text-base font-semibold text-studio-ink">
            YouTube &amp; Shorts Packaging — Episode {episode.number}
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-studio-muted hover:bg-studio-elevated hover:text-studio-ink"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-5">
          {!episode.last_render_video_url && (
            <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-200">
              Render this episode first so the YouTube-mastered MP4, SRT captions, and 1280×720
              thumbnail are ready.
            </div>
          )}

          {/* 1. Thumbnail Frame Picker */}
          <div className="rounded-lg border bg-studio-canvas p-3">
            <div className="mb-2 flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-xs font-semibold text-studio-ink">
                <ImageIcon className="h-3.5 w-3.5 text-studio-cobalt" />
                1280×720 YouTube Thumbnail (Click Any Panel to Switch)
              </span>
              {pickingThumb && (
                <span className="text-[11px] text-studio-cobalt">Generating...</span>
              )}
            </div>

            <div className="flex items-center gap-3">
              {episode.last_render_thumb_url ? (
                <img
                  src={episode.last_render_thumb_url}
                  alt="YouTube Thumbnail"
                  className="h-20 w-36 shrink-0 rounded border object-cover"
                />
              ) : (
                <div className="flex h-20 w-36 shrink-0 items-center justify-center rounded border bg-studio-surface text-[11px] text-studio-muted">
                  No thumbnail yet
                </div>
              )}

              {episode.shots.length > 0 && (
                <div className="flex flex-1 gap-1.5 overflow-x-auto pb-1">
                  {episode.shots.map((s, idx) => {
                    const active =
                      (episode.thumbnail_shot_id ?? episode.shots[0]?.id) === s.id;
                    return (
                      <button
                        key={s.id}
                        type="button"
                        disabled={pickingThumb !== null}
                        onClick={() => handleSelectThumbnail(s.id)}
                        title={`Use Panel ${idx + 1} for thumbnail`}
                        className={`relative h-14 w-20 shrink-0 overflow-hidden rounded border-2 transition ${
                          active
                            ? "border-studio-vermilion ring-1 ring-studio-vermilion"
                            : "border-studio-border opacity-70 hover:opacity-100"
                        }`}
                      >
                        <img
                          src={s.image_url}
                          alt={`Panel ${idx + 1}`}
                          className="h-full w-full object-cover"
                        />
                        <span className="absolute bottom-0.5 right-0.5 rounded bg-black/75 px-1 text-[9px] font-bold text-white">
                          #{idx + 1}
                        </span>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          </div>

          {/* 2. One-Click 9:16 YouTube Shorts Hook */}
          <div className="rounded-lg border border-studio-cobalt/40 bg-studio-cobalt/10 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="flex items-center gap-1.5 text-xs font-semibold text-studio-ink">
                  <Smartphone className="h-3.5 w-3.5 text-studio-cobalt" />
                  9:16 YouTube Shorts / Reels Hook
                </p>
                <p className="mt-0.5 text-[11px] text-studio-muted">
                  Auto-crops your top dialogue panels into a vertical 1080×1920 teaser.
                </p>
              </div>
              <div className="flex items-center gap-2">
                <label className="flex cursor-pointer items-center gap-1 text-[11px] text-studio-ink">
                  <input
                    type="checkbox"
                    checked={shortsCaptions}
                    onChange={(e) => setShortsCaptions(e.target.checked)}
                    className="accent-studio-cobalt"
                  />
                  Bold Captions
                </label>
                <button
                  type="button"
                  disabled={renderingShorts || episode.shots.length === 0}
                  onClick={handleRenderShorts}
                  className="flex items-center gap-1.5 rounded-md bg-studio-cobalt px-3 py-1.5 text-xs font-semibold text-white hover:brightness-110 disabled:opacity-40"
                >
                  {renderingShorts ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Smartphone className="h-3.5 w-3.5" />
                  )}
                  {renderingShorts ? "Rendering 9:16..." : "Generate Shorts Hook"}
                </button>
              </div>
            </div>

            {episode.last_shorts_video_url && (
              <div className="mt-2.5 flex items-center justify-between rounded-md border border-emerald-500/30 bg-emerald-500/10 px-3 py-1.5 text-xs text-emerald-200">
                <span>
                  9:16 Shorts Hook ready
                  {shortsElapsed !== null ? ` (${shortsElapsed.toFixed(1)}s)` : ""}!
                </span>
                <a
                  href={api.getShortsDownloadUrl(episode.id)}
                  download
                  className="flex items-center gap-1 font-semibold text-emerald-300 underline"
                >
                  <Download className="h-3.5 w-3.5" />
                  Download 9:16 MP4
                </a>
              </div>
            )}
          </div>

          {/* 3. Auto-Generated Title, Chapters & Tags */}
          <div>
            <div className="mb-1 flex items-center justify-between">
              <label className="text-xs text-studio-muted">YouTube video title</label>
              <button
                type="button"
                disabled={autoFilling}
                onClick={loadAutoPackage}
                className="flex items-center gap-1 text-[11px] font-medium text-amber-400 hover:underline disabled:opacity-40"
              >
                <Sparkles className="h-3 w-3" />
                {autoFilling ? "Generating..." : "Auto-Generate Title & Chapters"}
              </button>
            </div>
            <input
              type="text"
              maxLength={100}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="w-full rounded-md border bg-studio-canvas px-3 py-2 text-sm text-studio-ink"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs text-studio-muted">
              Description (includes auto-computed 00:00 chapters)
            </label>
            <textarea
              rows={5}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="w-full rounded-md border bg-studio-canvas p-3 text-xs leading-relaxed text-studio-ink"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs text-studio-muted">Tags (comma-separated)</label>
              <input
                type="text"
                value={tagsText}
                onChange={(e) => setTagsText(e.target.value)}
                className="w-full rounded-md border bg-studio-canvas px-3 py-2 text-xs text-studio-ink"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs text-studio-muted">Visibility</label>
              <select
                value={privacy}
                onChange={(e) =>
                  setPrivacy(e.target.value as "private" | "unlisted" | "public")
                }
                className="w-full rounded-md border bg-studio-canvas px-3 py-2 text-xs text-studio-ink"
              >
                <option value="private">Private (review first)</option>
                <option value="unlisted">Unlisted (share by link)</option>
                <option value="public">Public (live on channel)</option>
              </select>
            </div>
          </div>

          {errorMsg && (
            <div className="rounded-lg border border-studio-vermilion/50 bg-studio-vermilion/10 px-3 py-2 text-xs text-red-200">
              {errorMsg}
            </div>
          )}

          {resultMsg && (
            <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-2.5 text-xs text-emerald-200">
              <div className="flex items-center gap-2 font-medium">
                <CheckCircle2 className="h-4 w-4 shrink-0" />
                <span>{resultMsg}</span>
              </div>
              {resultUrl && (
                <a
                  href={resultUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-1.5 inline-block underline"
                >
                  Open video on YouTube
                </a>
              )}
            </div>
          )}
        </div>

        <div className="flex items-center justify-between border-t px-5 py-3.5">
          <button
            type="button"
            disabled={submitting || !episode.last_render_video_url}
            onClick={() => handleDeploy("bundle")}
            className="flex items-center gap-2 rounded-md border bg-studio-elevated px-3.5 py-2 text-xs font-medium text-studio-ink hover:bg-studio-border disabled:opacity-40"
          >
            <FolderOutput className="h-4 w-4 text-studio-cobalt" />
            Export YouTube Bundle
          </button>

          <button
            type="button"
            disabled={submitting || !episode.last_render_video_url}
            onClick={() => handleDeploy("direct_upload")}
            title={
              oauthConfigured
                ? "Upload directly via YouTube Data API v3"
                : "Add backend/client_secrets.json to enable direct upload"
            }
            className="flex items-center gap-2 rounded-md bg-studio-vermilion px-4 py-2 text-xs font-semibold text-white hover:brightness-110 disabled:opacity-40"
          >
            <UploadCloud className="h-4 w-4" />
            {submitting ? "Deploying..." : "Upload to YouTube"}
          </button>
        </div>
      </div>
    </div>
  );
};
