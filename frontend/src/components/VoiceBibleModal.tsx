import React, { useState } from "react";
import { BookMarked, Plus, Trash2, X } from "lucide-react";
import type { VoiceOption, VoicePresetId } from "../types";

interface VoiceBibleModalProps {
  voiceBible: Record<string, VoicePresetId>;
  voices: VoiceOption[];
  onSave: (nextBible: Record<string, VoicePresetId>, applyAllEpisodes: boolean) => void;
  onClose: () => void;
}

export const VoiceBibleModal: React.FC<VoiceBibleModalProps> = ({
  voiceBible,
  voices,
  onSave,
  onClose,
}) => {
  const [entries, setEntries] = useState<[string, VoicePresetId][]>(
    Object.entries(voiceBible)
  );
  const [newName, setNewName] = useState("");
  const [newVoice, setNewVoice] = useState<VoicePresetId>("protagonist");

  const handleAdd = () => {
    const clean = newName.trim();
    if (!clean) return;
    const filtered = entries.filter(([k]) => k.toLowerCase() !== clean.toLowerCase());
    setEntries([...filtered, [clean, newVoice]]);
    setNewName("");
  };

  const handleCommit = (applyAll: boolean) => {
    const next: Record<string, VoicePresetId> = {};
    for (const [k, v] of entries) {
      if (k.trim()) next[k.trim()] = v;
    }
    onSave(next, applyAll);
    onClose();
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
      onClick={onClose}
    >
      <div
        className="flex max-h-[82vh] w-full max-w-lg flex-col overflow-hidden rounded-xl border bg-studio-surface shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b px-4 py-3">
          <div className="flex items-center gap-2">
            <BookMarked className="h-4 w-4 text-emerald-400" />
            <div>
              <h3 className="font-display text-sm font-bold text-studio-ink">
                Series Character Voice Bible
              </h3>
              <p className="text-[11px] text-studio-muted">
                Recurring characters keep their exact voice automatically across Episode 1, 2, 3+.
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
          <div className="flex items-center gap-1.5">
            <input
              type="text"
              placeholder="Character name (e.g. Sung Jinwoo, Hana)"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") handleAdd();
              }}
              className="min-w-0 flex-1 rounded-md border bg-studio-canvas px-2.5 py-1.5 text-xs text-studio-ink"
            />
            <select
              value={newVoice}
              onChange={(e) => setNewVoice(e.target.value as VoicePresetId)}
              className="w-40 rounded-md border bg-studio-canvas px-2 py-1.5 text-xs text-studio-ink"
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

          {entries.length === 0 ? (
            <div className="rounded-lg border border-dashed border-studio-border p-6 text-center text-xs text-studio-muted">
              No characters saved yet. Add a character above or click <strong>Bible</strong> on any
              panel in the inspector.
            </div>
          ) : (
            <div className="space-y-1.5">
              {entries.map(([name, preset], idx) => (
                <div
                  key={`${name}-${idx}`}
                  className="flex items-center gap-2 rounded-lg border bg-studio-canvas px-3 py-2"
                >
                  <span className="min-w-0 flex-1 truncate text-xs font-semibold text-studio-ink">
                    {name}
                  </span>
                  <select
                    value={preset}
                    onChange={(e) => {
                      const copy = [...entries];
                      copy[idx] = [name, e.target.value as VoicePresetId];
                      setEntries(copy);
                    }}
                    className="w-44 rounded border bg-studio-surface px-2 py-1 text-xs text-studio-ink"
                  >
                    {voices.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.label}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    onClick={() => setEntries(entries.filter((_, i) => i !== idx))}
                    className="rounded p-1 text-studio-muted hover:text-red-400"
                    title="Remove character"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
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
