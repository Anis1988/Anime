from __future__ import annotations

import base64
import http.client
import io
import json
import mimetypes
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

from PIL import Image

from models import CharacterPortrait, Shot, VoicePresetId
from services.voice_engine import (
    DIRECTOR_EMOTIONS,
    VOICE_MAP,
    _read_env_value,
    infer_character_voice,
    parse_dialogue_turns_detailed,
    strip_preset_tags_preserve_emotion,
)

VALID_PRESETS: set[str] = set(VOICE_MAP.keys())
CHARACTER_PORTRAIT_DIR = Path(__file__).resolve().parent.parent / "storage" / "character_portraits"
_AUTO_TAGGABLE_EMOTIONS: set[str] = set(DIRECTOR_EMOTIONS) - {"calm"}

_PREFERRED_VISION_MODELS = (
    "gemma4:26b",
    "qwen3-vl:32b",
    "qwen3-vl:8b",
    "qwen3.8:27b",
    "gemma4:12b",
    "qwen3-vl",
    "gemma4",
    "qwen2.5vl",
    "gemma3",
    "llama3.2-vision",
    "minicpm-v",
    "llava",
)

RECOMMENDED_VISION_MODELS: list[dict[str, str]] = [
    {"id": "qwen3-vl:8b", "label": "Qwen3-VL 8B (Fast)", "size_hint": "~6 GB"},
    {"id": "gemma4:26b", "label": "Gemma 4 26B (Sharp & Balanced)", "size_hint": "~17 GB"},
    {"id": "qwen3-vl:32b", "label": "Qwen3-VL 32B (Max Accuracy)", "size_hint": "~20 GB"},
]


def _ollama_host_port() -> tuple[str, int]:
    raw = (_read_env_value("OLLAMA_HOST") or "127.0.0.1:11434").strip()
    raw = re.sub(r"^https?://", "", raw).split("/")[0]
    if ":" in raw:
        host, port_s = raw.rsplit(":", 1)
        try:
            return host or "127.0.0.1", int(port_s)
        except ValueError:
            return host or "127.0.0.1", 11434
    return raw or "127.0.0.1", 11434


def _fetch_ollama_model_names() -> Optional[list[str]]:
    """Return list of installed Ollama model names, or None if Ollama is unreachable."""
    host, port = _ollama_host_port()
    conn = http.client.HTTPConnection(host, port, timeout=1.5)
    try:
        conn.request("GET", "/api/tags")
        resp = conn.getresponse()
        if resp.status != 200:
            return None
        data = json.loads(resp.read().decode("utf-8"))
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        conn.close()
    return [str(m.get("name", "")).strip() for m in data.get("models", []) if m.get("name")]


def _is_vision_model_name(name: str) -> bool:
    low = name.lower()
    return any(low == p or low.startswith(f"{p}:") or p in low for p in _PREFERRED_VISION_MODELS)


def discover_ollama_vision_model(preferred_model: Optional[str] = None) -> Optional[str]:
    """Detect a running local Ollama server and pick the selected or best installed vision model."""
    models = _fetch_ollama_model_names()
    if not models:
        return None

    pref_clean = (preferred_model or "").strip()
    if pref_clean and pref_clean.lower() != "auto":
        for m in models:
            if m == pref_clean or m.startswith(f"{pref_clean}:"):
                return m

    override = _read_env_value("OLLAMA_VISION_MODEL")
    if override:
        for m in models:
            if m == override or m.startswith(f"{override}:"):
                return m
        return override

    for pref in _PREFERRED_VISION_MODELS:
        for m in models:
            low = m.lower()
            if low == pref or low.startswith(f"{pref}:") or pref in low:
                return m
    return None


def list_ollama_vision_models(selected_model: str = "auto") -> dict[str, object]:
    """Return Ollama running status, installed vision models, active resolved model, and recommended tiers."""
    models = _fetch_ollama_model_names()
    ollama_running = models is not None
    installed_all = models or []
    installed_vision = [m for m in installed_all if _is_vision_model_name(m)]

    # Sort installed vision models by preference order
    def _rank(name: str) -> int:
        low = name.lower()
        for idx, pref in enumerate(_PREFERRED_VISION_MODELS):
            if low == pref or low.startswith(f"{pref}:") or pref in low:
                return idx
        return 999

    installed_vision.sort(key=_rank)

    active = None
    if installed_all:
        sel = (selected_model or "auto").strip()
        if sel and sel.lower() != "auto":
            for m in installed_all:
                if m == sel or m.startswith(f"{sel}:"):
                    active = m
                    break
        if not active:
            override = _read_env_value("OLLAMA_VISION_MODEL")
            if override:
                for m in installed_all:
                    if m == override or m.startswith(f"{override}:"):
                        active = m
                        break
        if not active and installed_vision:
            active = installed_vision[0]

    recommended = []
    for rec in RECOMMENDED_VISION_MODELS:
        rec_id = rec["id"]
        is_inst = any(m == rec_id or m.startswith(f"{rec_id}:") for m in installed_all)
        recommended.append({**rec, "installed": is_inst})

    return {
        "ollama_running": ollama_running,
        "installed_vision_models": installed_vision,
        "active_vision_model": active,
        "recommended_vision_models": recommended,
    }


def _apply_detected_emotion(line: str, raw_emotion: str) -> str:
    """Prefix a strong Vision-detected emotion tag (e.g. [whisper], [angry]) unless already tagged."""
    cleaned = line.strip()
    if not cleaned or cleaned.startswith("["):
        return cleaned
    emo = raw_emotion.strip().lower()
    if emo in _AUTO_TAGGABLE_EMOTIONS:
        return f"[{emo}] {cleaned}"
    return cleaned


def _load_character_portrait_refs(
    character_portraits: Optional[dict[str, CharacterPortrait | dict]] = None,
    voice_bible: Optional[dict[str, VoicePresetId]] = None,
    max_refs: int = 5,
) -> tuple[list[tuple[str, str]], list[str]]:
    """
    Encode up to `max_refs` Voice Bible character reference portraits as 384px JPEG base64
    images so Ollama Vision and Gemini Vision can visually match faces/hair/outfits.
    Returns ([(mime_type, b64_str), ...], [prompt_description_lines...]).
    """
    if not character_portraits:
        return [], []

    ref_images: list[tuple[str, str]] = []
    ref_lines: list[str] = []
    img_idx = 2  # Image 1 is always the panel being cast

    for char_name, entry in character_portraits.items():
        clean_name = str(char_name).strip()
        if not clean_name:
            continue
        if isinstance(entry, CharacterPortrait):
            filename = entry.filename.strip()
            visual_notes = entry.visual_notes.strip()
        elif isinstance(entry, dict):
            filename = str(entry.get("filename", "")).strip()
            visual_notes = str(entry.get("visual_notes", "")).strip()
        else:
            continue

        preset_hint = ""
        if voice_bible:
            for bk, bv in voice_bible.items():
                if _norm_name(bk) == _norm_name(clean_name):
                    preset_hint = f", voice_preset: \"{bv}\""
                    break
        notes_suffix = f" — {visual_notes}" if visual_notes else ""

        portrait_path = CHARACTER_PORTRAIT_DIR / Path(filename).name if filename else None
        if portrait_path and portrait_path.exists() and len(ref_images) < max_refs:
            try:
                with Image.open(portrait_path) as im:
                    im = im.convert("RGB")
                    im.thumbnail((384, 384), Image.Resampling.LANCZOS)
                    buf = io.BytesIO()
                    im.save(buf, format="JPEG", quality=82)
                    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
                ref_images.append(("image/jpeg", b64))
                ref_lines.append(
                    f"- Image {img_idx} is reference portrait for \"{clean_name}\"{preset_hint}{notes_suffix}"
                )
                img_idx += 1
                continue
            except Exception:
                pass

        if visual_notes:
            ref_lines.append(
                f"- Visual cue for \"{clean_name}\"{preset_hint}: {visual_notes}"
            )

    return ref_images, ref_lines


def _call_ollama_vision_cast(
    prompt_text: str,
    b64_img: str,
    filename_hint: str,
    voice_bible: Optional[dict[str, VoicePresetId]],
    known_cast: Optional[dict[str, VoicePresetId]],
    character_aliases: Optional[dict[str, str]] = None,
    extra_b64_images: Optional[list[str]] = None,
    vision_model: Optional[str] = None,
) -> Optional[tuple[VoicePresetId, str, str]]:
    """Run 100% local Vision casting via Ollama (zero API keys, auto-unloads after 2m)."""
    model_name = discover_ollama_vision_model(preferred_model=vision_model)
    if not model_name:
        return None

    host, port = _ollama_host_port()
    all_images = [b64_img] + list(extra_b64_images or [])
    body_bytes = json.dumps(
        {
            "model": model_name,
            "stream": False,
            "format": "json",
            "keep_alive": "2m",
            "options": {"temperature": 0.1},
            "messages": [
                {
                    "role": "user",
                    "content": prompt_text,
                    "images": all_images,
                }
            ],
        }
    ).encode("utf-8")

    conn = http.client.HTTPConnection(host, port, timeout=90)
    try:
        conn.request("POST", "/api/chat", body=body_bytes, headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        if resp.status != 200:
            return None
        body = json.loads(resp.read().decode("utf-8"))
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        conn.close()

    raw_text = str(body.get("message", {}).get("content", "")).strip()
    parsed = _extract_json_object(raw_text)
    if not parsed or not isinstance(parsed.get("turns"), list):
        return None

    turns: list[tuple[VoicePresetId, str, str]] = []
    for item in parsed["turns"]:
        if not isinstance(item, dict):
            continue
        line = str(item.get("text", "")).strip()
        if not line:
            continue
        line = _apply_detected_emotion(line, str(item.get("emotion", "")))
        speaker = str(item.get("speaker_name", "")).strip()
        raw_preset = str(item.get("voice_preset", "male")).strip().lower()
        preset: VoicePresetId = (
            raw_preset  # type: ignore[assignment]
            if raw_preset in VALID_PRESETS
            else infer_character_voice(
                dialogue=line,
                speaker_name=speaker,
                filename_hint=filename_hint,
            )
        )
        turns.append((preset, speaker, line))

    if not turns:
        return None

    return _consolidate_panel_turns(
        turns,
        voice_bible=voice_bible,
        known_cast=known_cast,
        character_aliases=character_aliases,
    )

_CAST_PROMPT = """You are an expert anime dubbing voice-casting director analyzing a manga/manhwa panel image (Image 1).

Look carefully at EVERY speech bubble in Image 1, trace each bubble's tail to the exact character speaking it, and look at that character's visual appearance (gender, age, hair, outfit, human vs. monster/demon). If character reference portraits (Image 2, Image 3, ...) are attached, visually match each speaking character in Image 1 against those reference portraits so you never swap two characters.

Rules:
1. IGNORE non-spoken banners (like "CHAPTER 1 — SCENE 1") and rectangular narrator/caption boxes. Read ONLY character speech bubbles in natural reading order (top-to-bottom, left-to-right).
2. CRITICAL SAME-CHARACTER RULE: If 2 or more speech bubbles point to the SAME character (or are chained/connected bubbles belonging to the same speaker, or only 1 character is visibly speaking in the panel), they MUST use the EXACT SAME `speaker_name` and the EXACT SAME `voice_preset`. NEVER assign two different voices to the same person!
3. CONSISTENCY & ALIAS RULE: If a Series Character Voice Bible, Known Cast, Reference Portraits, or Character Aliases list is provided below, ALWAYS reuse the exact canonical `speaker_name` and `voice_preset` for any matching character (e.g. if 'Mr Kang' is an alias of 'Julian', output 'Julian').
4. SHARED LAST NAME / AGE DISAMBIGUATION RULE: Two DIFFERENT characters can share the same last name (for example, a young black-haired man 'Julian' / 'Mr. Kang' vs. an elderly white-haired 'Chairman Kang' / 'Grandfather'). ALWAYS judge by VISUAL AGE, HAIR, AND ROLE — NEVER give an elderly man (`mentor`) the same `speaker_name` or `voice_preset` as a young man (`protagonist`), even if they share a surname!
5. For each spoken bubble, pick the EXACT best voice_preset from this list:
   - "female" (adult woman)
   - "female_lead" (main young heroine / female mage / female warrior)
   - "female_mature" (mature woman / queen / noblewoman)
   - "female_soft" (gentle / quiet / soft-spoken woman)
   - "male" (adult man / knight / soldier)
   - "male_deep" (ultra-deep bass male warrior)
   - "male_calm" (smooth calm noble male)
   - "protagonist" (young male hero / main swordsman)
   - "mentor" (old man / bearded elder / scarred veteran / grandfather)
   - "rival" (villain / arrogant commander / dark antagonist)
   - "monster" (monster / demon / beast / dragon / shadowy creature / giant chained fiend)
   - "little_girl" (young girl / child female)
   - "little_boy" (young boy / child male)
   - "sidekick" (energetic teenage companion)
6. Optional `emotion`: if the speaker's face or speech bubble clearly shows a strong delivery emotion, set `emotion` to ONE of: "whisper", "angry", "heartbroken", "sarcastic", "excited", "dramatic"; otherwise leave `emotion` as "".
7. Preserve the exact spoken English dialogue from each bubble cleanly (fix obvious OCR typos if any, keep natural punctuation).
8. Return ONLY valid JSON in this exact format:
{
  "turns": [
    {"voice_preset": "mentor", "speaker_name": "Torin", "emotion": "", "text": "Exact spoken line here."}
  ]
}
If there are NO character speech bubbles in the panel, return {"turns": []}.
"""


def _extract_json_object(raw: str) -> Optional[dict]:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except ValueError:
        m = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except ValueError:
                return None
    return None


_ELDER_TITLES = {"chairman", "grandfather", "grandpa", "elder", "old", "patriarch", "grandmaster"}
_YOUNG_MALE_PRESETS = {"protagonist", "male", "male_deep", "male_calm", "rival", "sidekick", "little_boy"}


def _norm_name(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]+", "", name.strip().lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def resolve_alias_name(
    speaker_name: str,
    character_aliases: Optional[dict[str, str]] = None,
    preset_hint: Optional[str] = None,
    voice_bible: Optional[dict[str, VoicePresetId]] = None,
) -> str:
    """Resolve an alias (e.g. 'Mr. Kang' -> 'Julian') while protecting elderly vs young relatives."""
    raw = speaker_name.strip()
    key = _norm_name(raw)
    if not key or not character_aliases:
        return raw
    for alias_raw, target_raw in character_aliases.items():
        if _norm_name(alias_raw) == key:
            target = target_raw.strip()
            if not target:
                continue
            target_preset = None
            if voice_bible:
                for bk, bv in voice_bible.items():
                    if _norm_name(bk) == _norm_name(target):
                        target_preset = bv
                        break
            is_elder = (preset_hint == "mentor") or bool(set(key.split()) & _ELDER_TITLES)
            if is_elder and target_preset in _YOUNG_MALE_PRESETS:
                return raw
            return target
    return raw


def lookup_bound_voice(
    speaker_name: str,
    voice_bible: Optional[dict[str, VoicePresetId]] = None,
    known_cast: Optional[dict[str, VoicePresetId]] = None,
    character_aliases: Optional[dict[str, str]] = None,
    preset_hint: Optional[str] = None,
) -> Optional[VoicePresetId]:
    """
    Look up a character's bound voice preset (case-insensitive + alias-aware).
    Series Voice Bible always takes priority over auto-discovered `known_cast`.
    """
    resolved_name = resolve_alias_name(
        speaker_name,
        character_aliases=character_aliases,
        preset_hint=preset_hint,
        voice_bible=voice_bible,
    )
    key = _norm_name(resolved_name)
    if not key:
        return None
    for table in (voice_bible, known_cast):
        if not table:
            continue
        for name, preset in table.items():
            if _norm_name(name) == key and preset in VALID_PRESETS:
                return preset
    return None


def apply_voice_bible_to_shot(
    shot: Shot,
    voice_bible: dict[str, VoicePresetId],
    character_aliases: Optional[dict[str, str]] = None,
) -> bool:
    """
    Enforce the Series Character Voice Bible on a shot with ZERO exceptions:
    - Single-speaker shots: resolves aliases, forces `shot.voice_preset`, AND strips/rewrites
      any stale inline `[preset]` tags so the bound character's voice always wins.
    - Multi-speaker `[Speaker|preset]` shots: updates EVERY named turn's speaker & preset
      to its Voice Bible binding and keeps `shot.voice_preset` aligned with turn 1.
    Returns True if the shot was modified.
    """
    if not voice_bible:
        return False

    changed = False
    if shot.speaker_name.strip():
        resolved_sp = resolve_alias_name(
            shot.speaker_name,
            character_aliases=character_aliases,
            preset_hint=shot.voice_preset,
            voice_bible=voice_bible,
        )
        if resolved_sp != shot.speaker_name:
            shot.speaker_name = resolved_sp
            changed = True

    bound_shot = lookup_bound_voice(
        shot.speaker_name,
        voice_bible=voice_bible,
        character_aliases=character_aliases,
        preset_hint=shot.voice_preset,
    )
    if bound_shot and shot.voice_preset != bound_shot:
        shot.voice_preset = bound_shot
        changed = True

    if not shot.dialogue.strip():
        return changed

    turns = parse_dialogue_turns_detailed(
        shot.dialogue,
        shot.voice_preset,
        default_speaker=shot.speaker_name,
    )
    if not turns:
        return changed

    # Single named speaker on the shot: NO conflicting inline preset tags allowed!
    if bound_shot:
        distinct_named = {
            _norm_name(
                resolve_alias_name(
                    sp,
                    character_aliases=character_aliases,
                    preset_hint=p,
                    voice_bible=voice_bible,
                )
            )
            for p, sp, _ in turns
            if sp.strip()
        }
        if len(distinct_named) <= 1:
            clean_text = strip_preset_tags_preserve_emotion(shot.dialogue)
            if clean_text != shot.dialogue:
                shot.dialogue = clean_text
                changed = True
            return changed

    # Multi-speaker panel: enforce Voice Bible & aliases on every named turn
    updated_turns: list[tuple[VoicePresetId, str, str]] = []
    any_turn_changed = False
    for preset, sp, body in turns:
        resolved_turn_sp = (
            resolve_alias_name(
                sp,
                character_aliases=character_aliases,
                preset_hint=preset,
                voice_bible=voice_bible,
            )
            if sp.strip()
            else ""
        )
        if resolved_turn_sp != sp:
            sp = resolved_turn_sp
            any_turn_changed = True
        bound_turn = lookup_bound_voice(
            sp,
            voice_bible=voice_bible,
            character_aliases=character_aliases,
            preset_hint=preset,
        )
        if bound_turn and bound_turn != preset:
            preset = bound_turn
            any_turn_changed = True
        updated_turns.append((preset, sp, body))

    if any_turn_changed:
        if len(updated_turns) == 1:
            shot.voice_preset = updated_turns[0][0]
            shot.dialogue = updated_turns[0][2]
        else:
            shot.voice_preset = updated_turns[0][0]
            shot.dialogue = "\n".join(
                f"[{sp}|{p}] {b}" if sp else f"[{p}] {b}"
                for p, sp, b in updated_turns
            )
        changed = True

    return changed


def _consolidate_panel_turns(
    raw_turns: list[tuple[VoicePresetId, str, str]],
    voice_bible: Optional[dict[str, VoicePresetId]] = None,
    known_cast: Optional[dict[str, VoicePresetId]] = None,
    character_aliases: Optional[dict[str, str]] = None,
) -> tuple[VoicePresetId, str, str]:
    """
    Deterministic post-processor guaranteeing:
    1. Any character alias (e.g. 'Mr. Kang' -> 'Julian') resolves to its canonical person
       while NEVER collapsing an elderly relative ('mentor') into a young relative ('protagonist').
    2. Any character present in `voice_bible` (or `known_cast`) ALWAYS uses their bound voice.
    3. Multiple bubbles pointing to the SAME character (same `speaker_name`) are forced to
       ONE single voice preset and merged into one continuous turn.
    4. When a panel has only 1 speaking character, returns clean untagged dialogue so
       later voice edits never fight hidden `[preset]` tags.
    """
    speaker_to_preset: dict[str, VoicePresetId] = {}
    resolved: list[tuple[VoicePresetId, str, str]] = []

    for preset, speaker, line in raw_turns:
        speaker = resolve_alias_name(
            speaker,
            character_aliases=character_aliases,
            preset_hint=preset,
            voice_bible=voice_bible,
        )
        norm_sp = _norm_name(speaker)
        bound = lookup_bound_voice(
            speaker,
            voice_bible=voice_bible,
            known_cast=known_cast,
            character_aliases=character_aliases,
            preset_hint=preset,
        )
        if bound:
            preset = bound
        elif norm_sp and norm_sp in speaker_to_preset:
            preset = speaker_to_preset[norm_sp]

        if norm_sp and norm_sp not in speaker_to_preset:
            speaker_to_preset[norm_sp] = preset
        resolved.append((preset, speaker, line))

    merged: list[tuple[VoicePresetId, str, str]] = []
    for preset, speaker, line in resolved:
        norm_sp = _norm_name(speaker)
        if merged:
            prev_preset, prev_speaker, prev_line = merged[-1]
            prev_norm = _norm_name(prev_speaker)
            same_named_speaker = bool(norm_sp and prev_norm and norm_sp == prev_norm)
            same_voice_no_conflict = (
                preset == prev_preset
                and (not norm_sp or not prev_norm or norm_sp == prev_norm)
            )
            if same_named_speaker or same_voice_no_conflict:
                kept_speaker = prev_speaker or speaker
                merged[-1] = (prev_preset, kept_speaker, f"{prev_line} {line}".strip())
                continue
        merged.append((preset, speaker, line))

    primary_preset = merged[0][0]
    named_speakers = [t[1] for t in merged if t[1].strip()]
    unique_norm_speakers = {_norm_name(s) for s in named_speakers}
    primary_speaker = named_speakers[0] if len(unique_norm_speakers) == 1 else ""

    if len(merged) == 1:
        return primary_preset, primary_speaker, merged[0][2]

    unique_presets = {t[0] for t in merged}
    if len(unique_presets) == 1:
        combined = " ".join(t[2] for t in merged)
        return primary_preset, primary_speaker, combined

    script = "\n".join(
        f"[{sp.strip()}|{preset}] {line}" if sp.strip() else f"[{preset}] {line}"
        for preset, sp, line in merged
    )
    return primary_preset, primary_speaker, script


def auto_cast_panel_with_vision(
    panel_path: Path,
    fallback_dialogue: str = "",
    filename_hint: str = "",
    voice_bible: Optional[dict[str, VoicePresetId]] = None,
    known_cast: Optional[dict[str, VoicePresetId]] = None,
    character_aliases: Optional[dict[str, str]] = None,
    character_portraits: Optional[dict[str, CharacterPortrait | dict]] = None,
    vision_model: Optional[str] = None,
) -> Optional[tuple[VoicePresetId, str, str]]:
    """
    Use local Ollama Vision (or optional Gemini Vision) to inspect a manga panel,
    identify every speaking character's gender/age/archetype from the artwork + bubble
    tails (and any Voice Bible reference portraits), honor the Series Voice Bible,
    Character Aliases & known cast, and return
    (primary_voice_preset, primary_speaker_name, formatted_script).
    """
    if not panel_path.exists():
        return None

    try:
        with Image.open(panel_path) as im:
            im = im.convert("RGB")
            im.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=85)
            img_bytes = buf.getvalue()
            mime_type = "image/jpeg"
    except Exception:
        mime_type, _ = mimetypes.guess_type(str(panel_path))
        if not mime_type or not mime_type.startswith("image/"):
            mime_type = "image/png"
        img_bytes = panel_path.read_bytes()

    b64_img = base64.b64encode(img_bytes).decode("ascii")
    ref_images, ref_prompt_lines = _load_character_portrait_refs(
        character_portraits,
        voice_bible=voice_bible,
    )

    extra_notes: list[str] = []
    if voice_bible:
        bible_lines = ", ".join(f'"{k}": "{v}"' for k, v in voice_bible.items())
        extra_notes.append(
            f"Series Character Voice Bible (MUST reuse these exact character names and voice_presets): {{{bible_lines}}}"
        )
    if character_aliases:
        alias_lines = ", ".join(f'"{k}" -> "{v}"' for k, v in character_aliases.items())
        extra_notes.append(
            f"Character Aliases (multiple names for the SAME person; output the canonical right-hand name): {{{alias_lines}}}"
        )
    if ref_prompt_lines:
        extra_notes.append(
            "Character Visual Reference Portraits (match faces/hair/age in Image 1 against these):\n"
            + "\n".join(ref_prompt_lines)
        )
    if known_cast:
        cast_lines = ", ".join(f'"{k}": "{v}"' for k, v in known_cast.items())
        extra_notes.append(
            f"Already-cast characters in this manhwa (keep consistent): {{{cast_lines}}}"
        )
    if fallback_dialogue.strip():
        extra_notes.append(
            f"OCR text hint (may have merged bubbles or minor typos): {fallback_dialogue.strip()}"
        )
    prompt_text = _CAST_PROMPT + ("\n\n" + "\n".join(extra_notes) if extra_notes else "")

    # 1. Primary: 100% Local Ollama Vision (free, zero API keys)
    local_cast = _call_ollama_vision_cast(
        prompt_text,
        b64_img,
        filename_hint=filename_hint,
        voice_bible=voice_bible,
        known_cast=known_cast,
        character_aliases=character_aliases,
        extra_b64_images=[b64 for _, b64 in ref_images],
        vision_model=vision_model,
    )
    if local_cast is not None:
        return local_cast

    # 2. Fallback: Optional Cloud Gemini Vision (only when GEMINI_API_KEY is set)
    api_key = _read_env_value("GEMINI_API_KEY")
    if not api_key:
        return None

    gemini_parts: list[dict] = [
        {"text": prompt_text},
        {"inlineData": {"mimeType": mime_type, "data": b64_img}},
    ]
    for ref_mime, ref_b64 in ref_images:
        gemini_parts.append({"inlineData": {"mimeType": ref_mime, "data": ref_b64}})

    payload = json.dumps(
        {
            "contents": [{"parts": gemini_parts}],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
            },
        }
    ).encode("utf-8")

    for model_id in ("gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.1-flash-lite"):
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_id}:generateContent?key={api_key}"
        )
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            continue

        parts = (
            body.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [])
        )
        raw_text = "".join(str(p.get("text", "")) for p in parts).strip()
        parsed = _extract_json_object(raw_text)
        if not parsed or not isinstance(parsed.get("turns"), list):
            continue

        turns: list[tuple[VoicePresetId, str, str]] = []
        for item in parsed["turns"]:
            if not isinstance(item, dict):
                continue
            line = str(item.get("text", "")).strip()
            if not line:
                continue
            line = _apply_detected_emotion(line, str(item.get("emotion", "")))
            speaker = str(item.get("speaker_name", "")).strip()
            raw_preset = str(item.get("voice_preset", "male")).strip().lower()
            preset: VoicePresetId = (
                raw_preset  # type: ignore[assignment]
                if raw_preset in VALID_PRESETS
                else infer_character_voice(
                    dialogue=line,
                    speaker_name=speaker,
                    filename_hint=filename_hint,
                )
            )
            turns.append((preset, speaker, line))

        if not turns:
            return None

        return _consolidate_panel_turns(
            turns,
            voice_bible=voice_bible,
            known_cast=known_cast,
            character_aliases=character_aliases,
        )

    return None
