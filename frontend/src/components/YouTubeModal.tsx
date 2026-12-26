import React, { useState } from "react";
import { CheckCircle2, FolderOutput, UploadCloud, X } from "lucide-react";
import { api } from "../api";
import type { Episode } from "../types";

interface YouTubeModalProps {
  episode: Episode;
  seriesTitle: string;
  oauthConfigured: boolean;
  onClose: () => void;
}

export const YouTubeModal: React.FC<YouTubeModalProps> = ({
  episode,
  seriesTitle,
  oauthConfigured,
  onClose,
}) => {
  const [title, setTitle] = useState(`${seriesTitle} — ${episode.title} [2D Anime]`);
  const [description, setDescription] = useState(
    `${episode.title} from ${seriesTitle}.\n\nCreated locally in 2D anime style with AniForge Studio.\n\n#anime #manhwa #2danimation`
  );
  const [tagsText, setTagsText] = useState("anime, manhwa, 2d animation, motion comic, episode");
  const [privacy, setPrivacy] = useState<"private" | "unlisted" | "public">("unlisted");
  const [submitting, setSubmitting] = useState(false);
  const [resultMsg, setResultMsg] = useState<string | null>(null);
  const [resultUrl, setResultUrl] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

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
      <div className="w-full max-w-xl rounded-xl border bg-studio-surface shadow-2xl">
        <div className="flex items-center justify-between border-b px-5 py-4">
          <h2 className="font-display text-base font-semibold text-studio-ink">
            Deploy Episode {episode.number} to YouTube
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-studio-muted hover:bg-studio-elevated hover:text-studio-ink"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-4 p-5">
          {!episode.last_render_video_url && (
            <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-200">
              Render this episode first so the YouTube-mastered MP4, SRT captions, and 1280×720
              thumbnail are ready.
            </div>
          )}

          {episode.last_render_thumb_url && (
            <div className="flex items-center gap-3 rounded-lg border bg-studio-canvas p-2.5">
              <img
                src={episode.last_render_thumb_url}
                alt="YouTube Thumbnail"
                className="h-16 w-28 rounded object-cover"
              />
              <div className="text-xs text-studio-muted">
                <p className="font-medium text-studio-ink">Auto-generated 1280×720 thumbnail</p>
                <p className="mt-0.5">
                  Includes mastered MP4 (-14 LUFS) and synced .SRT closed captions.
                </p>
              </div>
            </div>
          )}

          <div>
            <label className="mb-1 block text-xs text-studio-muted">YouTube video title</label>
            <input
              type="text"
              maxLength={100}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="w-full rounded-md border bg-studio-canvas px-3 py-2 text-sm text-studio-ink"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs text-studio-muted">Description</label>
            <textarea
              rows={4}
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
