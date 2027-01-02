import React, { useRef, useState } from "react";
import { BookMarked, Image as ImageIcon, Mic, Plus, Trash2, Upload, Volume2, X } from "lucide-react";
import { api } from "../api";
import type {
  CharacterPortrait,
  CustomVoiceAnchor,
  SeriesProject,
  VoiceOption,
  VoicePresetId,
} from "../types";

interface VoiceBibleModalProps {
  voiceBible: Record<string, VoicePresetId>;
  characterAliases: Record<string, string>;
  customVoiceAnchors: Record<string, CustomVoiceAnchor>;
  characterPortraits: Record<string, CharacterPortrait>;
  voices: VoiceOption[];
  onSave: (
    nextBible: Record<string, VoicePresetId>,
    nextAliases: Record<string, string>,
    nextCustomAnchors: Record<string, CustomVoiceAnchor>,
    nextCharacterPortraits: Record<string, CharacterPortrait>,
    applyAllEpisodes: boolean
  ) => void;
  onProjectUpdated: (proj: SeriesProject) => void;
  onClose: () => void;
}

interface CharacterRow {
  name: string;
  preset: VoicePresetId;
  aliasesText: string;
}

function buildInitialRows(
  voiceBible: Record<string, VoicePresetId>,
  characterAliases: Record<string, string>
): CharacterRow[] {
  const aliasMap = new Map<string, string[]>();
  for (const [alias, target] of Object.entries(characterAliases)) {
    const tKey = target.trim().toLowerCase();
    if (!tKey || !alias.trim()) continue;
    const list = aliasMap.get(tKey) ?? [];
    list.push(alias.trim());
    aliasMap.set(tKey, list);
  }
  return Object.entries(voiceBible).map(([name, preset]) => ({
    name,
    preset,
    aliasesText: (aliasMap.get(name.trim().toLowerCase()) ?? []).join(", "),
  }));
}

function findNamedEntry<T>(
  record: Record<string, T>,
  name: string
): [string, T] | null {
  const target = name.trim().toLowerCase();
  if (!target) return null;
  for (const [k, v] of Object.entries(record)) {
    if (k.trim().toLowerCase() === target) return [k, v];
  }
  return null;
}

export const VoiceBibleModal: React.FC<VoiceBibleModalProps> = ({
  voiceBible,
  characterAliases,
  customVoiceAnchors,
  characterPortraits,
  voices,
  onSave,
  onProjectUpdated,
  onClose,
}) => {
  const [rows, setRows] = useState<CharacterRow[]>(() =>
    buildInitialRows(voiceBible, characterAliases)
  );
  const [anchors, setAnchors] = useState<Record<string, CustomVoiceAnchor>>(
    () => ({ ...customVoiceAnchors })
  );
  const [portraits, setPortraits] = useState<Record<string, CharacterPortrait>>(
    () => ({ ...characterPortraits })
  );
  const [newName, setNewName] = useState("");
  const [newVoice, setNewVoice] = useState<VoicePresetId>("protagonist");
  const [newAliases, setNewAliases] = useState("");
  const [uploadingFor, setUploadingFor] = useState<string | null>(null);
  const [uploadingPortraitFor, setUploadingPortraitFor] = useState<string | null>(null);
  const [playingFor, setPlayingFor] = useState<string | null>(null);
  const [anchorNotice, setAnchorNotice] = useState<string | null>(null);
  const [anchorError, setAnchorError] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const handleAdd = () => {
    const clean = newName.trim();
    if (!clean) return;
    const filtered = rows.filter((r) => r.name.toLowerCase() !== clean.toLowerCase());
    setRows([...filtered, { name: clean, preset: newVoice, aliasesText: newAliases.trim() }]);
    setNewName("");
    setNewAliases("");
  };

  const handleUploadClip = async (characterName: string, file: File) => {
    const clean = characterName.trim();
    if (!clean) return;
    setUploadingFor(clean);
    setAnchorError(null);
    setAnchorNotice(null);
    try {
      const existing = findNamedEntry(anchors, clean);
      const refText = existing?.[1].ref_text ?? "";
      const res = await api.uploadVoiceAnchor(clean, file, refText);
      const nextAnchors = { ...(res.project.custom_voice_anchors ?? {}) };
      setAnchors(nextAnchors);
      onProjectUpdated(res.project);
      setAnchorNotice(
        `Saved ${res.anchor.duration_sec}s voice clip for ${clean} — Qwen3 & Chatterbox will clone it.`
      );
    } catch (err) {
      setAnchorError(err instanceof Error ? err.message : "Could not upload voice clip.");
    } finally {
      setUploadingFor(null);
    }
  };

  const handleDeleteClip = async (characterName: string) => {
    const clean = characterName.trim();
    if (!clean) return;
    setAnchorError(null);
    setAnchorNotice(null);
    try {
      const updated = await api.deleteVoiceAnchor(clean);
      setAnchors({ ...(updated.custom_voice_anchors ?? {}) });
      onProjectUpdated(updated);
      setAnchorNotice(`Removed custom voice clip for ${clean}.`);
    } catch (err) {
      setAnchorError(err instanceof Error ? err.message : "Could not remove voice clip.");
    }
  };

  const handleUploadPortrait = async (characterName: string, file: File) => {
    const clean = characterName.trim();
    if (!clean) return;
    setUploadingPortraitFor(clean);
    setAnchorError(null);
    setAnchorNotice(null);
    try {
      const existing = findNamedEntry(portraits, clean);
      const notes = existing?.[1].visual_notes ?? "";
      const res = await api.uploadCharacterPortrait(clean, file, notes);
      setPortraits({ ...(res.project.character_portraits ?? {}) });
      onProjectUpdated(res.project);
      setAnchorNotice(
        `Saved reference portrait for ${clean} — AI Vision will visually match this face across panels.`
      );
    } catch (err) {
      setAnchorError(err instanceof Error ? err.message : "Could not upload character portrait.");
    } finally {
      setUploadingPortraitFor(null);
    }
  };

  const handleDeletePortrait = async (characterName: string) => {
    const clean = characterName.trim();
    if (!clean) return;
    setAnchorError(null);
    setAnchorNotice(null);
    try {
      const updated = await api.deleteCharacterPortrait(clean);
      setPortraits({ ...(updated.character_portraits ?? {}) });
      onProjectUpdated(updated);
      setAnchorNotice(`Removed reference portrait for ${clean}.`);
    } catch (err) {
      setAnchorError(err instanceof Error ? err.message : "Could not remove reference portrait.");
    }
  };

  const handleUpdateVisualNotes = (characterName: string, notes: string) => {
    const clean = characterName.trim();
    if (!clean) return;
    const found = findNamedEntry(portraits, clean);
    if (found) {
      const [key, entry] = found;
      if (!entry.filename && !notes.trim()) {
        const next = { ...portraits };
        delete next[key];
        setPortraits(next);
        return;
      }
      setPortraits({ ...portraits, [key]: { ...entry, visual_notes: notes } });
      return;
    }
    if (notes.trim()) {
      setPortraits({
        ...portraits,
        [clean]: { filename: "", image_url: "", visual_notes: notes },
      });
    }
  };

  const handlePlayClip = (characterName: string, url: string) => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current = null;
    }
    if (playingFor === characterName) {
      setPlayingFor(null);
      return;
    }
    const audio = new Audio(`${url}?t=${Date.now()}`);
    audioRef.current = audio;
    setPlayingFor(characterName);
    audio.onended = () => setPlayingFor(null);
    audio.onerror = () => setPlayingFor(null);
    void audio.play().catch(() => setPlayingFor(null));
  };

  const handleUpdateRefText = (characterName: string, refText: string) => {
    const found = findNamedEntry(anchors, characterName);
    if (!found) return;
    const [key, entry] = found;
    setAnchors({
      ...anchors,
      [key]: { ...entry, ref_text: refText },
    });
  };

  const handleCommit = (applyAll: boolean) => {
    const nextBible: Record<string, VoicePresetId> = {};
    const nextAliases: Record<string, string> = {};
    for (const row of rows) {
      const cleanName = row.name.trim();
      if (!cleanName) continue;
      nextBible[cleanName] = row.preset;
      const parts = row.aliasesText
        .split(",")
        .map((s) => s.trim())
        .filter((s) => s.length > 0 && s.toLowerCase() !== cleanName.toLowerCase());
      for (const alias of parts) {
        nextAliases[alias] = cleanName;
      }
    }
    onSave(nextBible, nextAliases, anchors, portraits, applyAll);
    onClose();
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
      onClick={onClose}
    >
      <div
        className="flex max-h-[86vh] w-full max-w-2xl flex-col overflow-hidden rounded-xl border bg-studio-surface shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b px-4 py-3">
          <div className="flex items-center gap-2">
            <BookMarked className="h-4 w-4 text-emerald-400" />
            <div>
              <h3 className="font-display text-sm font-bold text-studio-ink">
                Series Character Voice Bible, Aliases &amp; Custom Voice Clips
              </h3>
              <p className="text-[11px] text-studio-muted">
                Bind multiple names to one person (e.g. Julian &rarr; Mr Kang) and optionally upload
                a 3&ndash;15s reference voice clip per character for exact Qwen3 / Chatterbox cloning.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-studio-muted hover:bg-studio-elevated hover:text-studio-ink"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto p-4">
          {anchorNotice && (
            <div className="rounded-md border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-[11px] text-emerald-300">
              {anchorNotice}
            </div>
          )}
          {anchorError && (
            <div className="rounded-md border border-red-500/40 bg-red-500/10 px-3 py-1.5 text-[11px] text-red-300">
              {anchorError}
            </div>
          )}

          <div className="space-y-1.5 rounded-lg border border-studio-border/80 bg-studio-canvas/60 p-2.5">
            <div className="flex items-center gap-1.5">
              <input
                type="text"
                placeholder="Character name (e.g. Julian, Chairman Kang)"
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") handleAdd();
                }}
                className="min-w-0 flex-1 rounded-md border bg-studio-surface px-2.5 py-1.5 text-xs text-studio-ink"
              />
              <select
                value={newVoice}
                onChange={(e) => setNewVoice(e.target.value as VoicePresetId)}
                className="w-44 rounded-md border bg-studio-surface px-2 py-1.5 text-xs text-studio-ink"
              >
                {voices.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.label}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={handleAdd}
                className="flex items-center gap-1 rounded-md bg-studio-cobalt px-2.5 py-1.5 text-xs font-semibold text-white hover:brightness-110"
              >
                <Plus className="h-3.5 w-3.5" />
                Add
              </button>
            </div>
            <input
              type="text"
              placeholder="Also known as / aliases (comma-separated, e.g. Mr Kang, Julian Kang)"
              value={newAliases}
              onChange={(e) => setNewAliases(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") handleAdd();
              }}
              className="w-full rounded-md border bg-studio-surface px-2.5 py-1 text-[11px] text-studio-ink placeholder:text-studio-muted/60"
            />
          </div>

          {rows.length === 0 ? (
            <div className="rounded-lg border border-dashed border-studio-border p-6 text-center text-xs text-studio-muted">
              No characters saved yet. Add a character above or change any character&apos;s voice
              in the inspector.
            </div>
          ) : (
            <div className="space-y-2.5">
              {rows.map((row, idx) => {
                const anchorMatch = findNamedEntry(anchors, row.name);
                const anchor = anchorMatch?.[1] ?? null;
                const portraitMatch = findNamedEntry(portraits, row.name);
                const portrait = portraitMatch?.[1] ?? null;
                const hasPortraitImage = Boolean(portrait?.image_url);
                const isUploading = uploadingFor === row.name;
                const isUploadingPortrait = uploadingPortraitFor === row.name;
                const isPlaying = playingFor === row.name;

                return (
                  <div
                    key={`${row.name}-${idx}`}
                    className="space-y-2 rounded-lg border bg-studio-canvas px-3 py-2.5"
                  >
                    <div className="flex items-center gap-2">
                      <span className="min-w-0 flex-1 truncate text-xs font-semibold text-studio-ink">
                        {row.name}
                      </span>
                      <select
                        value={row.preset}
                        onChange={(e) => {
                          const copy = [...rows];
                          copy[idx] = { ...row, preset: e.target.value as VoicePresetId };
                          setRows(copy);
                        }}
                        className="w-48 rounded border bg-studio-surface px-2 py-1 text-xs text-studio-ink"
                      >
                        {voices.map((v) => (
                          <option key={v.id} value={v.id}>
                            {v.label}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        onClick={() => setRows(rows.filter((_, i) => i !== idx))}
                        className="rounded p-1 text-studio-muted hover:text-red-400"
                        title="Remove character"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>

                    <div className="flex items-center gap-2">
                      <span className="w-16 shrink-0 text-[10px] font-medium uppercase tracking-wide text-studio-muted">
                        Aliases:
                      </span>
                      <input
                        type="text"
                        placeholder="Other names for this same person (e.g. Mr Kang, Julian Kang)..."
                        value={row.aliasesText}
                        onChange={(e) => {
                          const copy = [...rows];
                          copy[idx] = { ...row, aliasesText: e.target.value };
                          setRows(copy);
                        }}
                        className="min-w-0 flex-1 rounded border border-studio-border/60 bg-studio-surface/70 px-2 py-0.5 text-[11px] text-studio-ink placeholder:text-studio-muted/50"
                      />
                    </div>

                    <div className="space-y-1.5 rounded-md border border-studio-border/50 bg-studio-surface/40 px-2.5 py-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 text-[11px]">
                          <Mic
                            className={`h-3.5 w-3.5 ${
                              anchor ? "text-emerald-400" : "text-studio-muted"
                            }`}
                          />
                          {anchor ? (
                            <span className="font-medium text-emerald-300">
                              Custom Voice Clip ({anchor.duration_sec}s)
                            </span>
                          ) : (
                            <span className="text-studio-muted">
                              Using built-in preset anchor (optional: upload 3&ndash;15s clip)
                            </span>
                          )}
                        </div>

                        <div className="flex items-center gap-1.5">
                          {anchor && (
                            <button
                              type="button"
                              onClick={() => handlePlayClip(row.name, anchor.audio_url)}
                              className="flex items-center gap-1 rounded border bg-studio-elevated px-2 py-0.5 text-[11px] text-studio-cobalt hover:bg-studio-border"
                              title="Play reference voice clip"
                            >
                              <Volume2
                                className={`h-3 w-3 ${isPlaying ? "animate-pulse" : ""}`}
                              />
                              {isPlaying ? "Stop" : "Play"}
                            </button>
                          )}

                          <label className="flex cursor-pointer items-center gap-1 rounded border bg-studio-elevated px-2 py-0.5 text-[11px] text-studio-ink hover:bg-studio-border">
                            <Upload className="h-3 w-3 text-amber-400" />
                            {isUploading ? "Uploading..." : anchor ? "Replace" : "Upload Clip"}
                            <input
                              type="file"
                              accept=".wav,.mp3,.m4a,.aac,.ogg,.flac,.webm,audio/*"
                              className="hidden"
                              disabled={isUploading}
                              onChange={(e) => {
                                const file = e.target.files?.[0];
                                if (file) void handleUploadClip(row.name, file);
                                e.target.value = "";
                              }}
                            />
                          </label>

                          {anchor && (
                            <button
                              type="button"
                              onClick={() => void handleDeleteClip(row.name)}
                              className="rounded border border-red-500/30 bg-red-500/10 px-1.5 py-0.5 text-[11px] text-red-300 hover:bg-red-500/20"
                              title="Remove custom voice clip and revert to built-in preset"
                            >
                              Clear
                            </button>
                          )}
                        </div>
                      </div>

                      {anchor && (
                        <input
                          type="text"
                          placeholder="Optional transcript of what is spoken in the clip (improves Qwen3 cloning accuracy)..."
                          value={anchor.ref_text}
                          onChange={(e) => handleUpdateRefText(row.name, e.target.value)}
                          className="w-full rounded border border-studio-border/60 bg-studio-canvas px-2 py-1 text-[11px] text-studio-ink placeholder:text-studio-muted/50"
                        />
                      )}
                    </div>

                    <div className="space-y-1.5 rounded-md border border-studio-border/50 bg-studio-surface/40 px-2.5 py-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2 text-[11px]">
                          {hasPortraitImage ? (
                            <img
                              src={portrait!.image_url}
                              alt={row.name}
                              className="h-9 w-9 shrink-0 rounded-md border border-studio-cobalt/50 object-cover"
                            />
                          ) : (
                            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md border border-dashed border-studio-border bg-studio-canvas text-studio-muted">
                              <ImageIcon className="h-4 w-4" />
                            </div>
                          )}
                          <div>
                            <div
                              className={`font-medium ${
                                hasPortraitImage ? "text-studio-cobalt" : "text-studio-muted"
                              }`}
                            >
                              {hasPortraitImage
                                ? "Visual Reference Portrait Active"
                                : "Visual Reference Portrait (for AI Vision)"}
                            </div>
                            <div className="text-[10px] text-studio-muted/80">
                              Upload a face crop so Vision never swaps look-alike or same-surname characters.
                            </div>
                          </div>
                        </div>

                        <div className="flex items-center gap-1.5">
                          <label className="flex cursor-pointer items-center gap-1 rounded border bg-studio-elevated px-2 py-0.5 text-[11px] text-studio-ink hover:bg-studio-border">
                            <Upload className="h-3 w-3 text-studio-cobalt" />
                            {isUploadingPortrait
                              ? "Uploading..."
                              : hasPortraitImage
                                ? "Replace"
                                : "Upload Portrait"}
                            <input
                              type="file"
                              accept=".png,.jpg,.jpeg,.webp,image/*"
                              className="hidden"
                              disabled={isUploadingPortrait}
                              onChange={(e) => {
                                const file = e.target.files?.[0];
                                if (file) void handleUploadPortrait(row.name, file);
                                e.target.value = "";
                              }}
                            />
                          </label>

                          {hasPortraitImage && (
                            <button
                              type="button"
                              onClick={() => void handleDeletePortrait(row.name)}
                              className="rounded border border-red-500/30 bg-red-500/10 px-1.5 py-0.5 text-[11px] text-red-300 hover:bg-red-500/20"
                              title="Remove reference portrait"
                            >
                              Clear
                            </button>
                          )}
                        </div>
                      </div>

                      <input
                        type="text"
                        placeholder="Optional visual cue (e.g. silver-haired elderly chairman in black tuxedo)..."
                        value={portrait?.visual_notes ?? ""}
                        onChange={(e) => handleUpdateVisualNotes(row.name, e.target.value)}
                        className="w-full rounded border border-studio-border/60 bg-studio-canvas px-2 py-1 text-[11px] text-studio-ink placeholder:text-studio-muted/50"
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <div className="flex items-center justify-between border-t px-4 py-3">
          <button
            type="button"
            onClick={() => handleCommit(false)}
            className="rounded-md border bg-studio-elevated px-3 py-1.5 text-xs font-medium text-studio-ink hover:bg-studio-border"
          >
            Save Bible
          </button>
          <button
            type="button"
            onClick={() => handleCommit(true)}
            className="rounded-md bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:brightness-110"
          >
            Save &amp; Apply Across All Episodes
          </button>
        </div>
      </div>
    </div>
  );
};
