import React, { useState } from "react";
import { BookMarked, Plus, Trash2, X } from "lucide-react";
import type { VoiceOption, VoicePresetId } from "../types";

interface VoiceBibleModalProps {
  voiceBible: Record<string, VoicePresetId>;
  characterAliases: Record<string, string>;
  voices: VoiceOption[];
  onSave: (
    nextBible: Record<string, VoicePresetId>,
    nextAliases: Record<string, string>,
    applyAllEpisodes: boolean
  ) => void;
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

export const VoiceBibleModal: React.FC<VoiceBibleModalProps> = ({
  voiceBible,
  characterAliases,
  voices,
  onSave,
  onClose,
}) => {
  const [rows, setRows] = useState<CharacterRow[]>(() =>
    buildInitialRows(voiceBible, characterAliases)
  );
  const [newName, setNewName] = useState("");
  const [newVoice, setNewVoice] = useState<VoicePresetId>("protagonist");
  const [newAliases, setNewAliases] = useState("");

  const handleAdd = () => {
    const clean = newName.trim();
    if (!clean) return;
    const filtered = rows.filter((r) => r.name.toLowerCase() !== clean.toLowerCase());
    setRows([...filtered, { name: clean, preset: newVoice, aliasesText: newAliases.trim() }]);
    setNewName("");
    setNewAliases("");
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
    onSave(nextBible, nextAliases, applyAll);
    onClose();
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
      onClick={onClose}
    >
      <div
        className="flex max-h-[84vh] w-full max-w-xl flex-col overflow-hidden rounded-xl border bg-studio-surface shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b px-4 py-3">
          <div className="flex items-center gap-2">
            <BookMarked className="h-4 w-4 text-emerald-400" />
            <div>
              <h3 className="font-display text-sm font-bold text-studio-ink">
                Series Character Voice Bible &amp; Aliases
              </h3>
              <p className="text-[11px] text-studio-muted">
                Bind multiple names to one person (e.g. Julian &rarr; Mr Kang), while keeping
                relatives with the same last name (e.g. Chairman Kang) on separate voices.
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
            <div className="space-y-2">
              {rows.map((row, idx) => (
                <div
                  key={`${row.name}-${idx}`}
                  className="space-y-1.5 rounded-lg border bg-studio-canvas px-3 py-2"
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
                    <span className="shrink-0 text-[10px] font-medium uppercase tracking-wide text-studio-muted">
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
                </div>
              ))}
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
