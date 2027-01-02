import React, { useMemo, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  Plus,
  ScanText,
  Scissors,
  Sliders,
  Users,
  Volume2,
  X,
} from "lucide-react";
import { api } from "../api";
import type {
  AmbientAudio,
  AmbientAudioOption,
  AmbientVfx,
  BgmMood,
  CameraMove,
  Episode,
  LineEmotion,
  SfxCue,
  SfxOption,
  Shot,
  SubtitleStyle,
  TransitionType,
  VfxOverlay,
  VoiceOption,
  VoicePresetId,
} from "../types";

interface ShotInspectorProps {
  episode: Episode;
  shot: Shot | null;
  voices: VoiceOption[];
  sfxOptions: SfxOption[];
  ambientAudioOptions: AmbientAudioOption[];
  onChangeShot: (updated: Shot) => void;
  onUpdateEpisode: (patch: Partial<Episode>) => void;
  onBindCharacterVoice: (
    shotId: string,
    turnIdx: number,
    characterName: string,
    newPreset: VoicePresetId,
    oldPreset: VoicePresetId,
    syncAcrossManhwa: boolean
  ) => number;
  onEpisodeReplaced: (ep: Episode) => void;
}

interface DialogueTurn {
  speaker: string;
  preset: VoicePresetId;
  emotion: LineEmotion;
  text: string;
}

const PRESET_LINE_RE =
  /^\s*\[(?:([^\]|]+)\|)?(female_lead|female_mature|female_soft|female|male_deep|male_calm|male|protagonist|mentor|rival|monster|little_girl|little_boy|sidekick|narrator)\]\s*(.*)$/i;

const LEADING_EMOTION_RE =
  /^\s*\[(calm|whisper|whispering|whispers|whispered|angry|shout|shouting|shouts|scream|screaming|furious|enraged|heartbroken|sad|crying|sobbing|tears|sarcastic|mocking|excited|happy|dramatic|tense|intense|soft|gentle)\]\s*(.*)$/is;

const EMOTION_OPTIONS: { value: LineEmotion; label: string }[] = [
  { value: "", label: "Tone: Auto" },
  { value: "calm", label: "Calm" },
  { value: "whisper", label: "Whisper" },
  { value: "angry", label: "Angry" },
  { value: "heartbroken", label: "Heartbroken" },
  { value: "sarcastic", label: "Sarcastic" },
  { value: "excited", label: "Excited" },
  { value: "dramatic", label: "Dramatic" },
];

function normalizeEmotionTag(raw: string): LineEmotion {
  const low = raw.trim().toLowerCase();
  if (low === "calm" || low === "soft" || low === "gentle") return "calm";
  if (low.startsWith("whisper")) return "whisper";
  if (["angry", "shout", "shouting", "shouts", "scream", "screaming", "furious", "enraged"].includes(low)) {
    return "angry";
  }
  if (["heartbroken", "sad", "crying", "sobbing", "tears"].includes(low)) return "heartbroken";
  if (low === "sarcastic" || low === "mocking") return "sarcastic";
  if (low === "excited" || low === "happy") return "excited";
  if (low === "dramatic" || low === "tense" || low === "intense") return "dramatic";
  return "";
}

function splitEmotionPrefix(rawText: string): { emotion: LineEmotion; text: string } {
  const m = rawText.match(LEADING_EMOTION_RE);
  if (!m) return { emotion: "", text: rawText };
  return { emotion: normalizeEmotionTag(m[1]), text: m[2] };
}

function withEmotionPrefix(emotion: LineEmotion, text: string): string {
  const clean = text;
  if (!emotion) return clean;
  return clean.trim() ? `[${emotion}] ${clean}` : `[${emotion}]`;
}

function parseTurns(
  dialogue: string,
  fallbackPreset: VoicePresetId,
  fallbackSpeaker = ""
): DialogueTurn[] {
  const rawLines = dialogue.split(/\r?\n/).filter((l) => l.trim().length > 0);
  if (rawLines.length === 0) {
    return [{ speaker: fallbackSpeaker, preset: fallbackPreset, emotion: "", text: "" }];
  }
  const hasAnyTag = rawLines.some((l) => PRESET_LINE_RE.test(l));
  if (!hasAnyTag) {
    const { emotion, text } = splitEmotionPrefix(dialogue);
    return [{ speaker: fallbackSpeaker, preset: fallbackPreset, emotion, text }];
  }
  return rawLines.map((ln) => {
    const m = ln.match(PRESET_LINE_RE);
    if (m) {
      const { emotion, text } = splitEmotionPrefix(m[3]);
      return {
        speaker: (m[1] ?? "").trim(),
        preset: m[2].toLowerCase() as VoicePresetId,
        emotion,
        text,
      };
    }
    const { emotion, text } = splitEmotionPrefix(ln.trim());
    return { speaker: fallbackSpeaker, preset: fallbackPreset, emotion, text };
  });
}

function serializeTurns(turns: DialogueTurn[]): {
  dialogue: string;
  primaryPreset: VoicePresetId;
  primarySpeaker: string;
} {
  const cleaned = turns.filter(
    (t) => t.text.trim().length > 0 || t.emotion !== "" || turns.length === 1
  );
  if (cleaned.length === 0) {
    return { dialogue: "", primaryPreset: "male", primarySpeaker: "" };
  }
  const primaryPreset = cleaned[0].preset;
  const primarySpeaker = cleaned[0].speaker.trim();
  if (cleaned.length === 1) {
    return {
      dialogue: withEmotionPrefix(cleaned[0].emotion, cleaned[0].text),
      primaryPreset,
      primarySpeaker,
    };
  }
  const dialogue = cleaned
    .map((t) => {
      const sp = t.speaker.trim();
      const body = withEmotionPrefix(t.emotion, t.text);
      return sp ? `[${sp}|${t.preset}] ${body}` : `[${t.preset}] ${body}`;
    })
    .join("\n");
  return { dialogue, primaryPreset, primarySpeaker };
}

const SAMPLE_LINES: Record<string, string> = {
  monster: "You dare stand before the abyss?! Your blade cannot scratch me!",
  mentor: "Stand back, young one. These old bones still remember the first war.",
  rival: "Foolish hero. You never stood a chance against the Crown.",
  female_lead: "Don't give up! I'll hold the barrier while you strike!",
  female: "Wait—listen to me. Something feels wrong about this place.",
  female_mature: "Kneel before the throne, and I may spare your city.",
  female_soft: "Please... promise me you'll come back alive.",
  little_girl: "Look! The crystal is glowing again!",
  little_boy: "Hey, wait for me! I can help fight too!",
  sidekick: "Whoa, did you just see that?! That was insane!",
  protagonist: "I won't back down! Let's finish this right now!",
};

const CAMERA_OPTIONS: { value: CameraMove; label: string }[] = [
  { value: "push_in", label: "Slow Push-In" },
  { value: "pull_out", label: "Pull Out" },
  { value: "dramatic_zoom", label: "Dramatic Zoom" },
  { value: "pan_left", label: "Pan Left" },
  { value: "pan_right", label: "Pan Right" },
  { value: "vertical_reveal", label: "Vertical Reveal" },
  { value: "webtoon_pan_down", label: "Webtoon Pan Down" },
  { value: "action_shake", label: "Impact Shake" },
  { value: "punch_zoom_shake", label: "Punch Zoom + Flash" },
  { value: "static", label: "Static" },
];

const VFX_OPTIONS: { value: VfxOverlay; label: string }[] = [
  { value: "none", label: "None" },
  { value: "speed_lines", label: "Speed Lines" },
  { value: "vignette", label: "Vignette" },
  { value: "letterbox", label: "Letterbox" },
  { value: "impact_flash", label: "Flash" },
];

const AMBIENT_VFX_OPTIONS: { value: AmbientVfx; label: string }[] = [
  { value: "none", label: "None" },
  { value: "embers", label: "Fire Embers" },
  { value: "rain", label: "Falling Rain" },
  { value: "sakura", label: "Sakura Petals" },
  { value: "snow", label: "Falling Snow" },
  { value: "speed_pulse", label: "Speed Pulse" },
];

const TRANSITION_OPTIONS: { value: TransitionType; label: string }[] = [
  { value: "cut", label: "Hard Cut" },
  { value: "crossfade", label: "Crossfade" },
  { value: "flash_white", label: "White Flash" },
  { value: "dip_to_black", label: "Dip to Black" },
];

const DEFAULT_SFX_OPTIONS: SfxOption[] = [
  { id: "auto", label: "Auto (Match Scene)" },
  { id: "none", label: "None (Off)" },
  { id: "sword_slash", label: "Sword Slash" },
  { id: "heavy_impact", label: "Heavy Impact Hit" },
  { id: "whoosh", label: "Fast Anime Whoosh" },
  { id: "dramatic_boom", label: "Dramatic Tension Boom" },
  { id: "monster_roar", label: "Monster Sub-Growl" },
  { id: "sparkle_chime", label: "Magic Sparkle Chime" },
  { id: "heartbeat", label: "Suspense Heartbeat" },
];

const DEFAULT_AMBIENT_AUDIO_OPTIONS: AmbientAudioOption[] = [
  { id: "auto", label: "Auto (Match Scene)" },
  { id: "none", label: "None (Off)" },
  { id: "rain", label: "Rain & Storm Ambience" },
  { id: "clock_tick", label: "Clockmaker Workshop Ticking" },
  { id: "gala_crowd", label: "Gala Hall & Chandelier Murmur" },
  { id: "wind", label: "Rooftop Wind & Distant City" },
  { id: "fireplace", label: "Warm Fireplace Crackle" },
  { id: "night_crickets", label: "Quiet Night Crickets" },
];

export const ShotInspector: React.FC<ShotInspectorProps> = ({
  episode,
  shot,
  voices,
  sfxOptions,
  ambientAudioOptions,
  onChangeShot,
  onUpdateEpisode,
  onBindCharacterVoice,
  onEpisodeReplaced,
}) => {
  const [previewKey, setPreviewKey] = useState<string | null>(null);
  const [readingOcr, setReadingOcr] = useState(false);
  const [slicing, setSlicing] = useState(false);
  const [testingSfx, setTestingSfx] = useState(false);
  const [testingAmbient, setTestingAmbient] = useState(false);
  const [voiceModalTurnIdx, setVoiceModalTurnIdx] = useState<number | null>(null);
  const [syncAcrossEpisode, setSyncAcrossEpisode] = useState(true);
  const [syncNotice, setSyncNotice] = useState<string | null>(null);
  const [showSceneAudio, setShowSceneAudio] = useState(false);

  const groupedVoices = useMemo(() => {
    const groups = new Map<string, VoiceOption[]>();
    for (const v of voices) {
      const cat = v.category || "Voices";
      const list = groups.get(cat) ?? [];
      list.push(v);
      groups.set(cat, list);
    }
    return Array.from(groups.entries());
  }, [voices]);

  const activeSfxList = sfxOptions.length > 0 ? sfxOptions : DEFAULT_SFX_OPTIONS;
  const activeAmbientList =
    ambientAudioOptions.length > 0 ? ambientAudioOptions : DEFAULT_AMBIENT_AUDIO_OPTIONS;

  if (!shot) {
    return (
      <aside className="flex h-full w-72 shrink-0 items-center justify-center border-l bg-studio-surface p-5 text-center text-xs text-studio-muted">
        Select any panel on the timeline below to edit its voice, dialogue, and effects.
      </aside>
    );
  }

  const turns = parseTurns(shot.dialogue, shot.voice_preset, shot.speaker_name);
  const currentSfx: SfxCue = shot.sfx ?? "auto";
  const currentAmbient: AmbientAudio = shot.ambient_audio ?? "auto";

  const update = <K extends keyof Shot>(key: K, value: Shot[K]) => {
    onChangeShot({ ...shot, [key]: value });
  };

  const applyTurns = (nextTurns: DialogueTurn[]) => {
    const { dialogue, primaryPreset, primarySpeaker } = serializeTurns(nextTurns);
    onChangeShot({
      ...shot,
      dialogue,
      voice_preset: primaryPreset,
      speaker_name:
        nextTurns.length === 1 ? primarySpeaker || shot.speaker_name : shot.speaker_name,
    });
  };

  const handleMergeIntoOneVoice = () => {
    const primaryPreset = turns[0]?.preset ?? shot.voice_preset;
    const primarySpeaker = turns[0]?.speaker.trim() || shot.speaker_name;
    const primaryEmotion = turns[0]?.emotion ?? "";
    const mergedText = turns
      .map((t) => t.text.trim())
      .filter(Boolean)
      .join(" ");
    onChangeShot({
      ...shot,
      speaker_name: primarySpeaker,
      voice_preset: primaryPreset,
      dialogue: withEmotionPrefix(primaryEmotion, mergedText),
    });
    setSyncNotice("Merged into 1 voice");
    window.setTimeout(() => setSyncNotice(null), 3000);
  };

  const handleVoiceChange = (turnIdx: number, newPreset: VoicePresetId) => {
    const oldPreset = turns[turnIdx]?.preset ?? shot.voice_preset;
    if (oldPreset === newPreset) return;
    const turnSpeaker =
      turns[turnIdx]?.speaker.trim() || (turns.length === 1 ? shot.speaker_name : "");

    const updatedPanels = onBindCharacterVoice(
      shot.id,
      turnIdx,
      turnSpeaker,
      newPreset,
      oldPreset,
      syncAcrossEpisode
    );
    const charLabel = turnSpeaker.trim();
    setSyncNotice(
      charLabel
        ? `Locked ${charLabel} (${updatedPanels} panel${updatedPanels === 1 ? "" : "s"})`
        : updatedPanels > 1
          ? `Synced across ${updatedPanels} panels`
          : "Updated on this panel"
    );
    window.setTimeout(() => setSyncNotice(null), 3000);
  };

  const playVoiceSample = async (
    text: string,
    preset: VoicePresetId,
    key: string,
    speakerName = "",
    emotion: LineEmotion = ""
  ) => {
    const rawSpoken =
      text.trim() ||
      SAMPLE_LINES[preset] ||
      "Every seal on this door was broken from the inside.";
    const spoken = emotion ? `[${emotion}] ${rawSpoken}` : rawSpoken;
    setPreviewKey(key);
    try {
      const blob = await api.previewVoice(
        spoken,
        preset,
        episode.voice_engine ?? "local",
        speakerName
      );
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      audio.onended = () => URL.revokeObjectURL(url);
      await audio.play();
    } catch (err) {
      alert(err instanceof Error ? err.message : "Voice preview failed");
    } finally {
      setPreviewKey(null);
    }
  };

  const playSfxSample = async () => {
    const cueToPlay: SfxCue =
      currentSfx === "auto" || currentSfx === "none" ? "sword_slash" : currentSfx;
    setTestingSfx(true);
    try {
      const blob = await api.previewSfx(cueToPlay);
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      audio.onended = () => URL.revokeObjectURL(url);
      await audio.play();
    } catch (err) {
      alert(err instanceof Error ? err.message : "SFX preview failed");
    } finally {
      setTestingSfx(false);
    }
  };

  const playAmbientSample = async () => {
    const bedToPlay: AmbientAudio =
      currentAmbient === "auto" || currentAmbient === "none" ? "rain" : currentAmbient;
    setTestingAmbient(true);
    try {
      const blob = await api.previewAmbientAudio(bedToPlay);
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      audio.onended = () => URL.revokeObjectURL(url);
      await audio.play();
    } catch (err) {
      alert(err instanceof Error ? err.message : "Ambient audio preview failed");
    } finally {
      setTestingAmbient(false);
    }
  };

  const handleReadBubble = async () => {
    setReadingOcr(true);
    try {
      const updated = await api.ocrShot(episode.id, shot.id);
      onChangeShot(updated);
    } catch (err) {
      alert(err instanceof Error ? err.message : "OCR failed");
    } finally {
      setReadingOcr(false);
    }
  };

  const handleReslicePanel = async () => {
    setSlicing(true);
    try {
      const beforeCount = episode.shots.length;
      const updatedEp = await api.resliceShot(episode.id, shot.id);
      onEpisodeReplaced(updatedEp);
      if (updatedEp.shots.length > beforeCount) {
        setSyncNotice(`Sliced into ${updatedEp.shots.length - beforeCount + 1} panels!`);
      } else {
        setSyncNotice("Already a single panel");
      }
      window.setTimeout(() => setSyncNotice(null), 3000);
    } catch (err) {
      alert(err instanceof Error ? err.message : "Re-slice failed");
    } finally {
      setSlicing(false);
    }
  };

  return (
    <aside className="flex h-full w-72 shrink-0 flex-col border-l bg-studio-surface">
      <div className="flex-1 space-y-3.5 overflow-y-auto p-3">
        {/* 1. Per-Character Dialogue & Easy Voice Switcher */}
        <div>
          <div className="mb-1.5 flex items-center justify-between">
            <label className="text-xs font-semibold text-studio-ink">
              Voices &amp; Dialogue
            </label>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setVoiceModalTurnIdx(0)}
                className="flex items-center gap-0.5 text-[11px] text-amber-400 hover:underline"
                title="Browse & test all 15 male, female, young, elder & monster voices"
              >
                <Users className="h-3 w-3" />
                Voices
              </button>
              <button
                type="button"
                disabled={slicing}
                onClick={handleReslicePanel}
                className="flex items-center gap-0.5 text-[11px] text-studio-cobalt hover:underline disabled:opacity-40"
                title="Auto-slice this tall vertical webtoon strip into separate panels"
              >
                <Scissors className="h-3 w-3" />
                {slicing ? "..." : "Slice"}
              </button>
              <button
                type="button"
                disabled={readingOcr}
                onClick={handleReadBubble}
                className="flex items-center gap-0.5 text-[11px] text-studio-vermilion hover:underline disabled:opacity-40"
              >
                <ScanText className="h-3 w-3" />
                {readingOcr ? "..." : "OCR"}
              </button>
            </div>
          </div>

          {/* Character Name for single-speaker panels */}
          {turns.length === 1 && (
            <div className="mb-2">
              <input
                type="text"
                placeholder="Character name (e.g. Jin, Hana)..."
                value={shot.speaker_name}
                onChange={(e) => update("speaker_name", e.target.value)}
                className="w-full rounded border bg-studio-canvas px-2 py-1 text-[11px] text-studio-ink placeholder:text-studio-muted/50"
              />
            </div>
          )}

          <div className="mb-2 flex items-center justify-between text-[10px]">
            <label
              className="flex cursor-pointer items-center gap-1.5 text-studio-muted hover:text-studio-ink"
              title="Locks this character's voice in the Series Voice Bible and applies it across every panel in the whole manhwa"
            >
              <input
                type="checkbox"
                checked={syncAcrossEpisode}
                onChange={(e) => setSyncAcrossEpisode(e.target.checked)}
                className="accent-studio-cobalt"
              />
              Lock voice across whole manhwa
            </label>
            {syncNotice && <span className="font-medium text-emerald-400">{syncNotice}</span>}
          </div>

          <div className="space-y-2">
            {turns.map((turn, idx) => (
              <div
                key={idx}
                className="rounded-lg border border-studio-border/80 bg-studio-canvas/80 p-2"
              >
                {turns.length > 1 && (
                  <div className="mb-1.5 flex items-center gap-1">
                    <input
                      type="text"
                      placeholder={`Speaker ${idx + 1} (e.g. Hana)...`}
                      value={turn.speaker}
                      onChange={(e) => {
                        const next = turns.map((t, i) =>
                          i === idx ? { ...t, speaker: e.target.value } : t
                        );
                        applyTurns(next);
                      }}
                      className="min-w-0 flex-1 rounded border border-studio-border/70 bg-studio-surface px-1.5 py-0.5 text-[11px] font-semibold text-studio-ink placeholder:font-normal placeholder:text-studio-muted/50"
                    />
                    <button
                      type="button"
                      onClick={() => applyTurns(turns.filter((_, i) => i !== idx))}
                      title="Remove line"
                      className="rounded p-1 text-studio-muted hover:text-studio-vermilion"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </div>
                )}

                <div className="mb-1.5 flex items-center gap-1">
                  <select
                    value={turn.preset}
                    onChange={(e) => handleVoiceChange(idx, e.target.value as VoicePresetId)}
                    className="min-w-0 flex-1 rounded border bg-studio-surface px-1.5 py-1 text-[11px] font-medium text-studio-ink"
                  >
                    {groupedVoices.map(([cat, list]) => (
                      <optgroup key={cat} label={cat}>
                        {list.map((v) => (
                          <option key={v.id} value={v.id}>
                            {v.label}
                          </option>
                        ))}
                      </optgroup>
                    ))}
                  </select>

                  <button
                    type="button"
                    disabled={previewKey !== null}
                    onClick={() =>
                      playVoiceSample(
                        turn.text,
                        turn.preset,
                        `turn-${idx}`,
                        turn.speaker.trim() || (turns.length === 1 ? shot.speaker_name : ""),
                        turn.emotion
                      )
                    }
                    title="Hear this character's voice with selected delivery emotion"
                    className="rounded border bg-studio-surface p-1 text-studio-cobalt hover:bg-studio-elevated disabled:opacity-40"
                  >
                    <Volume2
                      className={`h-3.5 w-3.5 ${previewKey === `turn-${idx}` ? "animate-pulse" : ""}`}
                    />
                  </button>
                </div>

                <div className="mb-1.5 flex items-center gap-1.5">
                  <span className="text-[10px] font-medium text-studio-muted">Delivery</span>
                  <select
                    value={turn.emotion}
                    onChange={(e) => {
                      const next = turns.map((t, i) =>
                        i === idx ? { ...t, emotion: e.target.value as LineEmotion } : t
                      );
                      applyTurns(next);
                    }}
                    title="Per-line emotion & pacing director (affects TTS expression, EQ/tempo, and dramatic pauses)"
                    className={`min-w-0 flex-1 rounded border px-1.5 py-0.5 text-[11px] font-medium ${
                      turn.emotion
                        ? "border-amber-500/50 bg-amber-500/10 text-amber-200"
                        : "bg-studio-surface text-studio-muted"
                    }`}
                  >
                    {EMOTION_OPTIONS.map((opt) => (
                      <option key={opt.value || "auto"} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>

                <textarea
                  rows={2}
                  placeholder="Type spoken dialogue for this character..."
                  value={turn.text}
                  onChange={(e) => {
                    const next = turns.map((t, i) =>
                      i === idx ? { ...t, text: e.target.value } : t
                    );
                    applyTurns(next);
                  }}
                  className="w-full rounded border bg-studio-surface/70 p-1.5 text-xs leading-snug text-studio-ink placeholder:text-studio-muted/50"
                />
              </div>
            ))}

            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() =>
                  applyTurns([
                    ...turns,
                    { speaker: "", preset: "female_lead", emotion: "", text: "" },
                  ])
                }
                className="flex flex-1 items-center justify-center gap-1 rounded-md border border-dashed border-studio-border py-1 text-[11px] text-studio-muted hover:border-studio-cobalt hover:text-studio-ink"
              >
                <Plus className="h-3 w-3" />
                Add Speaker Line
              </button>
              {turns.length > 1 && (
                <button
                  type="button"
                  onClick={handleMergeIntoOneVoice}
                  title="Combine all speech bubbles in this panel into 1 single character voice"
                  className="rounded-md border border-amber-500/40 bg-amber-500/10 px-2 py-1 text-[11px] font-medium text-amber-300 hover:bg-amber-500/20"
                >
                  Merge 1 Voice
                </button>
              )}
            </div>
          </div>
        </div>

        {/* 2. Collapsible Scene & Audio Drawer (Collapsed by default to keep UI simple) */}
        <div className="border-t pt-2.5">
          <button
            type="button"
            onClick={() => setShowSceneAudio((v) => !v)}
            className="flex w-full items-center justify-between rounded-md bg-studio-canvas/70 px-2 py-1.5 text-[11px] font-semibold text-studio-ink hover:bg-studio-elevated"
          >
            <span className="flex items-center gap-1.5">
              <Sliders className="h-3.5 w-3.5 text-studio-cobalt" />
              Scene &amp; Audio
            </span>
            {showSceneAudio ? (
              <ChevronDown className="h-3.5 w-3.5 text-studio-muted" />
            ) : (
              <ChevronRight className="h-3.5 w-3.5 text-studio-muted" />
            )}
          </button>

          {showSceneAudio && (
            <div className="mt-3 space-y-3">
              {/* Camera & Transition */}
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="mb-1 block text-[11px] text-studio-muted">Camera</label>
                  <select
                    value={shot.camera_move}
                    onChange={(e) => update("camera_move", e.target.value as CameraMove)}
                    className="w-full rounded-md border bg-studio-canvas px-1.5 py-1.5 text-[11px] text-studio-ink"
                  >
                    {CAMERA_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-[11px] text-studio-muted">Transition</label>
                  <select
                    value={shot.transition}
                    onChange={(e) => update("transition", e.target.value as TransitionType)}
                    className="w-full rounded-md border bg-studio-canvas px-1.5 py-1.5 text-[11px] text-studio-ink"
                  >
                    {TRANSITION_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {/* Panel Effect + Animated Particles + 2.5D Parallax */}
              <div className="space-y-2.5 border-t pt-2.5">
                <div>
                  <label className="mb-1.5 block text-[11px] font-semibold text-studio-ink">
                    Panel Effect
                  </label>
                  <div className="flex flex-wrap gap-1">
                    {VFX_OPTIONS.map((opt) => {
                      const active = shot.vfx === opt.value;
                      return (
                        <button
                          key={opt.value}
                          type="button"
                          onClick={() => update("vfx", opt.value)}
                          className={`rounded px-2 py-1 text-[11px] font-medium transition ${
                            active
                              ? "bg-studio-cobalt text-white"
                              : "border bg-studio-canvas text-studio-muted hover:text-studio-ink"
                          }`}
                        >
                          {opt.label}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div>
                  <label className="mb-1 block text-[11px] text-studio-muted">
                    Animated Particles
                  </label>
                  <select
                    value={shot.ambient_vfx ?? "none"}
                    onChange={(e) => update("ambient_vfx", e.target.value as AmbientVfx)}
                    className="w-full rounded-md border bg-studio-canvas px-2 py-1.5 text-[11px] text-studio-ink"
                  >
                    {AMBIENT_VFX_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>

                <label
                  className="flex cursor-pointer items-center justify-between text-[11px] text-studio-muted hover:text-studio-ink"
                  title="Splits foreground character from background so they move at different camera speeds"
                >
                  <span>2.5D Depth Parallax</span>
                  <input
                    type="checkbox"
                    checked={Boolean(shot.parallax_25d)}
                    onChange={(e) => update("parallax_25d", e.target.checked)}
                    className="accent-studio-cobalt"
                  />
                </label>

                <label
                  className="flex cursor-pointer items-center justify-between text-[11px] text-studio-muted hover:text-studio-ink"
                  title="During multi-speaker panels, glides camera framing and a subtle spotlight onto whoever is speaking"
                >
                  <span>Active Speaker Focus</span>
                  <input
                    type="checkbox"
                    checked={episode.speaker_focus ?? true}
                    onChange={(e) => onUpdateEpisode({ speaker_focus: e.target.checked })}
                    className="accent-studio-cobalt"
                  />
                </label>
              </div>

              {/* Sound Effect (SFX) Layer */}
              <div className="border-t pt-2.5">
                <label className="mb-1 block text-[11px] font-semibold text-studio-ink">
                  Sound Effect (SFX)
                </label>
                <div className="flex items-center gap-1.5">
                  <select
                    value={currentSfx}
                    onChange={(e) => update("sfx", e.target.value as SfxCue)}
                    className="min-w-0 flex-1 rounded-md border bg-studio-canvas px-2 py-1.5 text-[11px] text-studio-ink"
                  >
                    {activeSfxList.map((opt) => (
                      <option key={opt.id} value={opt.id}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={testingSfx || currentSfx === "none"}
                    onClick={playSfxSample}
                    title="Audition this anime sound effect"
                    className="rounded-md border bg-studio-elevated p-1.5 text-amber-400 hover:bg-studio-border disabled:opacity-35"
                  >
                    <Volume2 className={`h-3.5 w-3.5 ${testingSfx ? "animate-pulse" : ""}`} />
                  </button>
                </div>
              </div>

              {/* Scene Ambient Audio Bed */}
              <div className="border-t pt-2.5">
                <label className="mb-1 block text-[11px] font-semibold text-studio-ink">
                  Ambient Audio Layer
                </label>
                <div className="flex items-center gap-1.5">
                  <select
                    value={currentAmbient}
                    onChange={(e) => update("ambient_audio", e.target.value as AmbientAudio)}
                    className="min-w-0 flex-1 rounded-md border bg-studio-canvas px-2 py-1.5 text-[11px] text-studio-ink"
                  >
                    {activeAmbientList.map((opt) => (
                      <option key={opt.id} value={opt.id}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={testingAmbient || currentAmbient === "none"}
                    onClick={playAmbientSample}
                    title="Audition this ambient scene audio layer"
                    className="rounded-md border bg-studio-elevated p-1.5 text-sky-400 hover:bg-studio-border disabled:opacity-35"
                  >
                    <Volume2
                      className={`h-3.5 w-3.5 ${testingAmbient ? "animate-pulse" : ""}`}
                    />
                  </button>
                </div>
              </div>

              {/* Subtitles / Captions */}
              <div className="border-t pt-2.5">
                <div className="mb-1.5 flex items-center justify-between">
                  <label className="text-[11px] font-semibold text-studio-ink">Captions</label>
                  <label className="flex cursor-pointer items-center gap-1 text-[11px] text-studio-muted">
                    <input
                      type="checkbox"
                      checked={episode.burn_subtitles}
                      onChange={(e) => onUpdateEpisode({ burn_subtitles: e.target.checked })}
                      className="accent-studio-vermilion"
                    />
                    {episode.burn_subtitles ? "On" : "Off"}
                  </label>
                </div>
                {episode.burn_subtitles && (
                  <div className="space-y-2">
                    <select
                      value={episode.subtitle_style ?? "manga_ink"}
                      onChange={(e) =>
                        onUpdateEpisode({ subtitle_style: e.target.value as SubtitleStyle })
                      }
                      className="w-full rounded-md border bg-studio-canvas px-2 py-1.5 text-xs text-studio-ink"
                    >
                      <option value="manga_ink">Manga Style (No BG)</option>
                      <option value="anime_clean">Anime Clean (No BG)</option>
                      <option value="retro_gold">Retro Gold (No BG)</option>
                    </select>

                    <label
                      className="flex cursor-pointer items-center justify-between text-[11px] text-studio-muted hover:text-studio-ink"
                      title="Highlights each spoken word in bold gold in 3-word karaoke chunks"
                    >
                      <span>Word-by-Word Pop Captions</span>
                      <input
                        type="checkbox"
                        checked={Boolean(episode.word_captions)}
                        onChange={(e) => onUpdateEpisode({ word_captions: e.target.checked })}
                        className="accent-studio-vermilion"
                      />
                    </label>
                  </div>
                )}
              </div>

              {/* Background Music Mood & Volume */}
              <div className="border-t pt-2.5">
                <div className="mb-1.5 flex items-center justify-between">
                  <label className="text-[11px] font-semibold text-studio-ink">
                    Background Music
                  </label>
                  {episode.bgm_filename && (
                    <button
                      type="button"
                      onClick={() => onUpdateEpisode({ bgm_filename: null })}
                      className="text-[10px] text-red-400 hover:underline"
                      title="Remove custom uploaded BGM and use built-in mood music"
                    >
                      Clear custom
                    </button>
                  )}
                </div>

                {episode.bgm_filename ? (
                  <div className="mb-2 truncate rounded border bg-studio-canvas px-2 py-1 text-[11px] text-studio-muted">
                    Custom: <span className="text-studio-ink">{episode.bgm_filename}</span>
                  </div>
                ) : (
                  <select
                    value={episode.bgm_mood ?? "auto"}
                    onChange={(e) => onUpdateEpisode({ bgm_mood: e.target.value as BgmMood })}
                    className="mb-2 w-full rounded-md border bg-studio-canvas px-2 py-1.5 text-xs text-studio-ink"
                  >
                    <option value="auto">Auto (Match Anime Style)</option>
                    <option value="shonen_action">Shonen Action Pulse</option>
                    <option value="dark_fantasy">Dark Fantasy Strings</option>
                    <option value="emotional_piano">Emotional Piano</option>
                    <option value="none">Off (Voices &amp; SFX Only)</option>
                  </select>
                )}

                {(episode.bgm_filename || (episode.bgm_mood ?? "auto") !== "none") && (
                  <div>
                    <div className="mb-0.5 flex items-center justify-between text-[10px] text-studio-muted">
                      <span>Music Volume</span>
                      <span>{Math.round((episode.bgm_volume ?? 0.18) * 100)}%</span>
                    </div>
                    <input
                      type="range"
                      min={0}
                      max={0.6}
                      step={0.02}
                      value={episode.bgm_volume ?? 0.18}
                      onChange={(e) => onUpdateEpisode({ bgm_volume: Number(e.target.value) })}
                      className="w-full accent-studio-cobalt"
                    />
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Full Categorized Voice Library Audition Modal */}
      {voiceModalTurnIdx !== null && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
          onClick={() => setVoiceModalTurnIdx(null)}
        >
          <div
            className="flex max-h-[82vh] w-full max-w-lg flex-col overflow-hidden rounded-xl border border-studio-border bg-studio-surface shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b px-4 py-3">
              <div>
                <h3 className="font-display text-sm font-bold text-studio-ink">
                  Voice Library ({voices.length} Voices)
                </h3>
                <p className="text-[11px] text-studio-muted">
                  Click <strong>Test</strong> to hear any voice on{" "}
                  <strong className="text-studio-ink">
                    {(episode.voice_engine ?? "local") === "local"
                      ? "Qwen3 Local"
                      : episode.voice_engine === "chatterbox"
                        ? "Chatterbox Expressive"
                        : episode.voice_engine === "gemini"
                          ? "Gemini TTS"
                          : "ElevenLabs"}
                  </strong>
                  , then click <strong>Use</strong>.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setVoiceModalTurnIdx(null)}
                className="rounded p-1 text-studio-muted hover:bg-studio-elevated hover:text-studio-ink"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {turns.length > 1 && (
              <div className="flex items-center gap-2 border-b bg-studio-canvas px-4 py-2 text-xs">
                <span className="text-studio-muted">Assigning to:</span>
                {turns.map((t, i) => (
                  <button
                    key={i}
                    type="button"
                    onClick={() => setVoiceModalTurnIdx(i)}
                    className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                      voiceModalTurnIdx === i
                        ? "bg-studio-cobalt text-white"
                        : "bg-studio-elevated text-studio-muted hover:text-studio-ink"
                    }`}
                  >
                    {t.speaker.trim() || `Line ${i + 1}`}
                  </button>
                ))}
              </div>
            )}

            <div className="flex-1 space-y-4 overflow-y-auto p-4">
              {groupedVoices.map(([category, list]) => (
                <div key={category}>
                  <h4 className="mb-1.5 text-[11px] font-bold uppercase tracking-wider text-studio-muted">
                    {category}
                  </h4>
                  <div className="space-y-1.5">
                    {list.map((v) => {
                      const targetTurn = turns[voiceModalTurnIdx] ?? turns[0];
                      const isSelected = targetTurn?.preset === v.id;
                      const isPlaying = previewKey === `lib-${v.id}`;
                      return (
                        <div
                          key={v.id}
                          className={`flex items-center justify-between rounded-lg border px-3 py-2 ${
                            isSelected
                              ? "border-studio-cobalt bg-studio-cobalt/15"
                              : "border-studio-border/60 bg-studio-canvas/70"
                          }`}
                        >
                          <span className="text-xs font-medium text-studio-ink">{v.label}</span>
                          <div className="flex items-center gap-1.5">
                            <button
                              type="button"
                              disabled={previewKey !== null}
                              onClick={() =>
                                playVoiceSample(
                                  targetTurn?.text || SAMPLE_LINES[v.id] || "",
                                  v.id,
                                  `lib-${v.id}`
                                )
                              }
                              className="flex items-center gap-1 rounded border bg-studio-elevated px-2 py-1 text-[11px] text-studio-cobalt hover:bg-studio-border disabled:opacity-40"
                            >
                              <Volume2 className={`h-3 w-3 ${isPlaying ? "animate-pulse" : ""}`} />
                              {isPlaying ? "..." : "Test"}
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                handleVoiceChange(voiceModalTurnIdx, v.id);
                                setVoiceModalTurnIdx(null);
                              }}
                              className={`rounded px-2.5 py-1 text-[11px] font-semibold ${
                                isSelected
                                  ? "bg-studio-cobalt text-white"
                                  : "bg-studio-vermilion text-white hover:brightness-110"
                              }`}
                            >
                              {isSelected ? "Active" : "Use"}
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </aside>
  );
};
