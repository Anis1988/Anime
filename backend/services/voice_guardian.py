from __future__ import annotations

import http.client
import json
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from models import Episode, Shot, VoicePresetId
from services.cast_director import (
    VALID_PRESETS,
    _extract_json_object,
    _ollama_host_port,
)
from services.voice_engine import (
    parse_dialogue_turns_detailed,
    strip_preset_tags_preserve_emotion,
)

_PREFERRED_AUDIT_MODELS = (
    "gemma4:26b",
    "qwen3-vl:8b",
    "qwen3:8b",
    "qwen3:14b",
    "gemma4:12b",
    "qwen3-vl",
    "gemma4",
    "qwen3",
    "qwen2.5",
    "gemma3",
    "llama3.2",
    "llama3.1",
    "llama3",
)


@dataclass
class VoiceAuditReport:
    passed: bool
    ai_checked: bool = False
    ai_model: Optional[str] = None
    total_shots: int = 0
    total_turns: int = 0
    fixes_applied: list[str] = field(default_factory=list)
    character_locks: dict[str, VoicePresetId] = field(default_factory=dict)
    violations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "ai_checked": self.ai_checked,
            "ai_model": self.ai_model,
            "total_shots": self.total_shots,
            "total_turns": self.total_turns,
            "fixes_applied": self.fixes_applied,
            "character_locks": dict(self.character_locks),
            "violations": self.violations,
        }


def _clean_speaker_raw(name: str) -> str:
    """Strip emotion parentheticals and trailing punctuation from a speaker label."""
    s = re.sub(r"\s*\([^)]*\)", "", name or "").strip()
    s = re.sub(r"\s*[-:]\s*.*$", "", s).strip()
    s = re.sub(r"\s+", " ", s)
    return s


def _norm_key(name: str) -> str:
    """Case-insensitive, punctuation-tolerant normalization key (e.g. 'Mr. Kang' == 'mr kang')."""
    cleaned = _clean_speaker_raw(name).lower()
    cleaned = re.sub(r"[^a-z0-9\s]+", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


_TITLE_TOKENS: set[str] = {
    "mr", "mrs", "ms", "miss", "dr", "sir", "lady", "lord",
    "chairman", "president", "director", "ceo", "boss",
    "grandfather", "grandpa", "grandmother", "grandma", "elder", "old",
    "father", "dad", "mother", "mom", "uncle", "aunt",
    "master", "king", "queen", "prince", "princess", "duke", "duchess",
}
_ELDER_TITLE_TOKENS: set[str] = {
    "chairman", "grandfather", "grandpa", "elder", "old", "patriarch", "grandmaster",
}
_ELDER_PRESETS: set[str] = {"mentor"}
_YOUNG_MALE_PRESETS: set[str] = {
    "protagonist", "male", "male_deep", "male_calm", "rival", "sidekick", "little_boy",
}


def _has_elder_title(name: str) -> bool:
    tokens = set(_norm_key(name).split())
    return bool(tokens & _ELDER_TITLE_TOKENS)


def _age_role_conflicts(
    raw_name: str,
    preset_hint: Optional[str],
    target_canonical: str,
    effective_bible: Optional[dict[str, VoicePresetId]] = None,
) -> bool:
    """
    Prevent merging an elderly character (e.g. Chairman Kang / Grandfather -> mentor)
    with a younger character who shares the same last name (e.g. Julian / Mr. Kang -> protagonist).
    """
    target_preset = (effective_bible or {}).get(target_canonical)
    is_elder_speaker = (preset_hint in _ELDER_PRESETS) or _has_elder_title(raw_name)
    is_young_target = target_preset in _YOUNG_MALE_PRESETS
    if is_elder_speaker and is_young_target:
        return True
    if (preset_hint in _YOUNG_MALE_PRESETS) and not _has_elder_title(raw_name) and (target_preset in _ELDER_PRESETS):
        return True
    return False


def canonicalize_speaker(
    name: str,
    canonical_names: list[str],
    character_aliases: Optional[dict[str, str]] = None,
    preset_hint: Optional[str] = None,
    effective_bible: Optional[dict[str, VoicePresetId]] = None,
) -> str:
    """
    Resolve a speaker label (including explicit aliases like 'Mr. Kang' -> 'Julian',
    emotion parentheticals like 'Claire (cold)', or full names like 'Julian Kang' -> 'Julian')
    to its exact canonical name, while NEVER merging two different people who merely
    share a last name (e.g. 'Chairman Kang' / 'Grandfather' vs 'Julian' / 'Mr. Kang').
    """
    cleaned = _clean_speaker_raw(name)
    key = _norm_key(cleaned)
    if not key:
        return ""

    # 1. Explicit user-defined or series character_aliases (e.g. 'Mr Kang' -> 'Julian')
    if character_aliases:
        for alias_raw, target_raw in character_aliases.items():
            if _norm_key(alias_raw) == key:
                target_clean = _clean_speaker_raw(target_raw)
                for cname in canonical_names:
                    if _norm_key(cname) == _norm_key(target_clean):
                        target_clean = cname
                        break
                if target_clean and not _age_role_conflicts(
                    cleaned, preset_hint, target_clean, effective_bible
                ):
                    return target_clean

    # 2. Exact normalized match in canonical_names
    for cname in canonical_names:
        if _norm_key(cname) == key:
            return cname

    # 3. Strict GIVEN-NAME (first-token) match ONLY — NEVER merge by shared surname!
    # e.g. 'Julian Kang' -> 'Julian', 'Hana Seo' -> 'Hana',
    # but 'Chairman Kang' or 'Mr. Kang' will NEVER merge into 'Julian Kang' or 'Kang'!
    tokens = key.split()
    if len(tokens) >= 2 and tokens[0] not in _TITLE_TOKENS:
        first_tok = tokens[0]
        matches: list[str] = []
        for cname in canonical_names:
            ctokens = _norm_key(cname).split()
            if len(ctokens) == 1 and ctokens[0] == first_tok and ctokens[0] not in _TITLE_TOKENS:
                if not _age_role_conflicts(cleaned, preset_hint, cname, effective_bible):
                    matches.append(cname)
        if len(matches) == 1:
            return matches[0]

    return cleaned


def _extract_addressed_characters(
    text: str,
    canonical_names: list[str],
    character_aliases: Optional[dict[str, str]] = None,
) -> list[str]:
    """
    Detect character names (and their aliases!) directly addressed in dialogue (vocatives), e.g.:
    - 'Take care of him, Hana.' -> ['Hana']
    - 'I fix broken clocks, Mr. Kang.' -> ['Julian'] (when Mr Kang -> Julian)
    - 'Keep the name, Grandfather.' -> ['Chairman Kang'] (when Grandfather -> Chairman Kang)
    A character speaking a line does NOT address themselves by name.
    """
    if not text or not canonical_names:
        return []
    addressed: list[str] = []
    surface_pairs: list[tuple[str, str]] = [(c, c) for c in canonical_names]
    if character_aliases:
        for alias_raw, target_raw in character_aliases.items():
            a_clean = _clean_speaker_raw(alias_raw)
            t_clean = _clean_speaker_raw(target_raw)
            if not a_clean or not t_clean:
                continue
            resolved_t = next(
                (c for c in canonical_names if _norm_key(c) == _norm_key(t_clean)),
                t_clean,
            )
            surface_pairs.append((a_clean, resolved_t))

    for surface, canon in surface_pairs:
        if canon in addressed:
            continue
        escaped = re.escape(surface).replace(r"\ ", r"\.?\s+")
        vocative_re = re.compile(
            rf"(?:(?:,\s*|—\s*|\.\.\.\s*){escaped}(?=\s*[.!?,\n\"']|$))|"
            rf"(?:^{escaped}(?=\s*[,!.?—]))",
            re.IGNORECASE,
        )
        if vocative_re.search(text):
            addressed.append(canon)
    return addressed


def _discover_ollama_audit_model() -> Optional[str]:
    """Find any running local Ollama model capable of JSON script consistency auditing."""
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

    models = [str(m.get("name", "")).strip() for m in data.get("models", []) if m.get("name")]
    if not models:
        return None

    for pref in _PREFERRED_AUDIT_MODELS:
        for m in models:
            low = m.lower()
            if low == pref or low.startswith(f"{pref}:") or pref in low:
                return m
    return models[0]


def _run_ollama_voice_audit(
    episode: Episode,
    effective_bible: dict[str, VoicePresetId],
    character_aliases: Optional[dict[str, str]] = None,
) -> tuple[bool, Optional[str], dict[tuple[int, int], str]]:
    """
    Ask local Ollama (zero API keys) to audit the full episode script for speaker
    attribution mistakes or character voice drift.
    Returns `(ai_checked, model_name, {(shot_idx, turn_idx): canonical_speaker})`.
    """
    model_name = _discover_ollama_audit_model()
    if not model_name or not effective_bible:
        return False, None, {}

    script_rows: list[dict[str, Any]] = []
    for s_idx, shot in enumerate(episode.shots):
        if not shot.dialogue.strip():
            continue
        turns = parse_dialogue_turns_detailed(
            shot.dialogue,
            shot.voice_preset,
            default_speaker=shot.speaker_name,
        )
        for t_idx, (preset, sp, body) in enumerate(turns):
            script_rows.append(
                {
                    "shot": s_idx,
                    "turn": t_idx,
                    "speaker": sp,
                    "preset": preset,
                    "text": body[:240],
                }
            )
    if not script_rows:
        return False, model_name, {}

    bible_json = json.dumps(effective_bible, ensure_ascii=False)
    aliases_line = (
        f"Character Aliases (alias -> canonical person): {json.dumps(character_aliases, ensure_ascii=False)}\n"
        if character_aliases
        else ""
    )
    script_json = json.dumps(script_rows, ensure_ascii=False)
    prompt = (
        "You are a strict anime dubbing Voice Consistency Auditor.\n"
        f"Authoritative Character Voice Bible: {bible_json}\n"
        f"{aliases_line}\n"
        "Review EVERY line of this episode script. If a line's speaker is missing or "
        "wrongly attributed to another character (for example, someone addresses 'Hana' "
        "so the speaker CANNOT be Hana, or the next line replies 'Thank you, Claire' so "
        "the previous line was spoken by Claire), return a correction with the exact "
        "canonical character name from the Voice Bible.\n"
        "CRITICAL: Respect Character Aliases (e.g. 'Mr Kang' == 'Julian'), but NEVER "
        "merge two different people who merely share a last name (e.g. a young protagonist "
        "vs. an elderly Grandfather/Chairman with the same surname MUST keep separate voices).\n"
        "Return ONLY valid JSON: {\"corrections\": [{\"shot\": 0, \"turn\": 0, \"speaker\": \"Claire\"}]}\n"
        "If everything is already correct, return {\"corrections\": []}.\n\n"
        f"Script:\n{script_json}"
    )

    host, port = _ollama_host_port()
    body_bytes = json.dumps(
        {
            "model": model_name,
            "stream": False,
            "format": "json",
            "keep_alive": "2m",
            "options": {"temperature": 0.0},
            "messages": [{"role": "user", "content": prompt}],
        }
    ).encode("utf-8")

    conn = http.client.HTTPConnection(host, port, timeout=60)
    try:
        conn.request("POST", "/api/chat", body=body_bytes, headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        if resp.status != 200:
            return False, model_name, {}
        data = json.loads(resp.read().decode("utf-8"))
    except (OSError, ValueError, http.client.HTTPException):
        return False, model_name, {}
    finally:
        conn.close()

    raw_text = str(data.get("message", {}).get("content", "")).strip()
    parsed = _extract_json_object(raw_text)
    if not parsed or not isinstance(parsed.get("corrections"), list):
        return True, model_name, {}

    canonical_names = list(effective_bible.keys())
    corrections: dict[tuple[int, int], str] = {}
    for item in parsed["corrections"]:
        if not isinstance(item, dict):
            continue
        try:
            s_idx = int(item.get("shot", -1))
            t_idx = int(item.get("turn", 0))
        except (TypeError, ValueError):
            continue
        sp_raw = str(item.get("speaker", "")).strip()
        if not sp_raw:
            continue
        canon = canonicalize_speaker(
            sp_raw,
            canonical_names,
            character_aliases=character_aliases,
            effective_bible=effective_bible,
        )
        if canon in effective_bible:
            corrections[(s_idx, t_idx)] = canon
    return True, model_name, corrections


def build_effective_voice_bible(
    episode: Episode,
    voice_bible: Optional[dict[str, VoicePresetId]] = None,
    character_aliases: Optional[dict[str, str]] = None,
) -> dict[str, VoicePresetId]:
    """
    Build the authoritative character -> voice_preset lock table for an episode:
    1. Series Voice Bible bindings ALWAYS take absolute priority (zero exceptions).
       Any alias key present in `voice_bible` is folded into its canonical character.
    2. Any additional named character appearing across shots/turns is locked to their
       first valid preset so they can NEVER switch voices mid-episode.
    """
    effective: dict[str, VoicePresetId] = {}
    if voice_bible:
        alias_norm_keys = {_norm_key(a) for a in (character_aliases or {}).keys()}
        for raw_name, preset in voice_bible.items():
            clean = _clean_speaker_raw(raw_name)
            if clean and preset in VALID_PRESETS and _norm_key(clean) not in alias_norm_keys:
                effective[clean] = preset
        for raw_name, preset in voice_bible.items():
            clean = _clean_speaker_raw(raw_name)
            if not clean or preset not in VALID_PRESETS:
                continue
            canon = canonicalize_speaker(
                clean,
                list(effective.keys()),
                character_aliases=character_aliases,
                preset_hint=preset,
                effective_bible=effective,
            )
            if canon and canon not in effective:
                effective[canon] = preset

    canonical_names = list(effective.keys())
    for shot in episode.shots:
        if shot.speaker_name.strip():
            canon = canonicalize_speaker(
                shot.speaker_name,
                canonical_names,
                character_aliases=character_aliases,
                preset_hint=shot.voice_preset,
                effective_bible=effective,
            )
            if canon and canon not in effective and shot.voice_preset in VALID_PRESETS:
                effective[canon] = shot.voice_preset
                canonical_names.append(canon)
        if shot.dialogue.strip():
            for preset, sp, _ in parse_dialogue_turns_detailed(
                shot.dialogue,
                shot.voice_preset,
                default_speaker=shot.speaker_name,
            ):
                if sp.strip():
                    canon = canonicalize_speaker(
                        sp,
                        canonical_names,
                        character_aliases=character_aliases,
                        preset_hint=preset,
                        effective_bible=effective,
                    )
                    if canon and canon not in effective and preset in VALID_PRESETS:
                        effective[canon] = preset
                        canonical_names.append(canon)
    return effective


def verify_episode_voice_lock(
    episode: Episode,
    effective_bible: dict[str, VoicePresetId],
    character_aliases: Optional[dict[str, str]] = None,
) -> list[str]:
    """
    Zero-exception verification pass over every shot and every dialogue turn.
    Returns a list of violation descriptions (empty list == 100% locked).
    """
    violations: list[str] = []
    canonical_names = list(effective_bible.keys())
    observed_presets: dict[str, set[VoicePresetId]] = {}

    for s_idx, shot in enumerate(episode.shots):
        if shot.speaker_name.strip():
            canon = canonicalize_speaker(
                shot.speaker_name,
                canonical_names,
                character_aliases=character_aliases,
                preset_hint=shot.voice_preset,
                effective_bible=effective_bible,
            )
            if canon in effective_bible and shot.voice_preset != effective_bible[canon]:
                violations.append(
                    f"Shot {s_idx + 1}: speaker '{canon}' has preset '{shot.voice_preset}' "
                    f"instead of bound '{effective_bible[canon]}'"
                )
            if canon:
                observed_presets.setdefault(canon, set()).add(shot.voice_preset)

        if not shot.dialogue.strip():
            continue

        turns = parse_dialogue_turns_detailed(
            shot.dialogue,
            shot.voice_preset,
            default_speaker=shot.speaker_name,
        )
        for t_idx, (preset, sp, _) in enumerate(turns):
            canon = (
                canonicalize_speaker(
                    sp,
                    canonical_names,
                    character_aliases=character_aliases,
                    preset_hint=preset,
                    effective_bible=effective_bible,
                )
                if sp.strip()
                else ""
            )
            if canon in effective_bible and preset != effective_bible[canon]:
                violations.append(
                    f"Shot {s_idx + 1} turn {t_idx + 1}: speaker '{canon}' has preset '{preset}' "
                    f"instead of bound '{effective_bible[canon]}'"
                )
            if canon:
                observed_presets.setdefault(canon, set()).add(preset)

    for canon, presets in observed_presets.items():
        if len(presets) > 1:
            violations.append(
                f"Character '{canon}' drifted across multiple voices: {sorted(presets)}"
            )

    return violations


def audit_and_enforce_episode_voices(
    episode: Episode,
    voice_bible: Optional[dict[str, VoicePresetId]] = None,
    character_aliases: Optional[dict[str, str]] = None,
    use_ai: bool = True,
    strict: bool = True,
) -> VoiceAuditReport:
    """
    AI + Deterministic Zero-Exception Voice Lock Guardian:
    1. Builds the authoritative character -> voice lock map (Voice Bible + Aliases win always).
    2. Optionally runs local Ollama AI audit to catch misattributed/unnamed speakers.
    3. Runs deterministic addressee contradiction & reply-attribution repair (catches
       e.g. Claire tagged as Hana when saying 'Take care of him, Hana' + reply 'Thank you, Claire').
    4. Respects character aliases (e.g. 'Mr Kang' == 'Julian') while NEVER merging two
       distinct relatives who merely share a surname (e.g. Julian vs Chairman Kang / Grandfather).
    5. Rewrites every shot and every multi-speaker turn so ALL characters are strictly
       bound to their locked voice preset and canonical speaker name — NO EXCEPTIONS.
    6. Runs post-enforcement verification and raises RuntimeError if `strict=True` and
       any violation remains.
    """
    effective_bible = build_effective_voice_bible(
        episode,
        voice_bible=voice_bible,
        character_aliases=character_aliases,
    )
    canonical_names = list(effective_bible.keys())
    fixes: list[str] = []

    # Map preset -> unique canonical character when 1-to-1 in Voice Bible
    preset_to_chars: dict[VoicePresetId, list[str]] = {}
    for cname, preset in effective_bible.items():
        preset_to_chars.setdefault(preset, []).append(cname)
    unique_preset_owner: dict[VoicePresetId, str] = {
        p: names[0] for p, names in preset_to_chars.items() if len(names) == 1
    }

    # Optional Local AI Audit via Ollama (zero API keys, gracefully skipped if offline)
    ai_checked = False
    ai_model: Optional[str] = None
    ai_corrections: dict[tuple[int, int], str] = {}
    if use_ai and effective_bible:
        ai_checked, ai_model, ai_corrections = _run_ollama_voice_audit(
            episode,
            effective_bible,
            character_aliases=character_aliases,
        )

    total_turns = 0
    for s_idx, shot in enumerate(episode.shots):
        orig_shot_sp = shot.speaker_name
        if shot.speaker_name.strip():
            canon_shot_sp = canonicalize_speaker(
                shot.speaker_name,
                canonical_names,
                character_aliases=character_aliases,
                preset_hint=shot.voice_preset,
                effective_bible=effective_bible,
            )
            if canon_shot_sp != shot.speaker_name:
                fixes.append(f"Shot {s_idx + 1}: normalized speaker '{orig_shot_sp}' -> '{canon_shot_sp}'")
                shot.speaker_name = canon_shot_sp
            if canon_shot_sp in effective_bible and shot.voice_preset != effective_bible[canon_shot_sp]:
                old_p = shot.voice_preset
                shot.voice_preset = effective_bible[canon_shot_sp]
                fixes.append(
                    f"Shot {s_idx + 1}: locked '{canon_shot_sp}' voice {old_p} -> {shot.voice_preset}"
                )

        if not shot.dialogue.strip():
            continue

        raw_turns = parse_dialogue_turns_detailed(
            shot.dialogue,
            shot.voice_preset,
            default_speaker=shot.speaker_name,
        )
        if not raw_turns:
            continue

        # Step A: Resolve each turn's canonical speaker (explicit -> single-shot speaker -> AI -> unique preset)
        shot_canon_sp = (
            canonicalize_speaker(
                shot.speaker_name,
                canonical_names,
                character_aliases=character_aliases,
                preset_hint=shot.voice_preset,
                effective_bible=effective_bible,
            )
            if shot.speaker_name.strip()
            else ""
        )
        explicit_turn_speakers = {
            canonicalize_speaker(
                sp,
                canonical_names,
                character_aliases=character_aliases,
                preset_hint=p,
                effective_bible=effective_bible,
            )
            for p, sp, _ in raw_turns
            if sp.strip()
        }
        resolved: list[list[Any]] = []
        for t_idx, (preset, sp, body) in enumerate(raw_turns):
            canon = (
                canonicalize_speaker(
                    sp,
                    canonical_names,
                    character_aliases=character_aliases,
                    preset_hint=preset,
                    effective_bible=effective_bible,
                )
                if sp.strip()
                else ""
            )
            if not canon and shot_canon_sp and (
                len(raw_turns) == 1 or len(explicit_turn_speakers - {shot_canon_sp}) == 0
            ):
                canon = shot_canon_sp
            if (s_idx, t_idx) in ai_corrections:
                ai_sp = ai_corrections[(s_idx, t_idx)]
                if ai_sp != canon and not _age_role_conflicts(sp, preset, ai_sp, effective_bible):
                    fixes.append(
                        f"Shot {s_idx + 1} turn {t_idx + 1}: AI attributed speaker -> '{ai_sp}'"
                    )
                    canon = ai_sp
            if not canon and preset in unique_preset_owner:
                canon = unique_preset_owner[preset]
            resolved.append([preset, canon, body])

        # Step B: Deterministic vocative contradiction & reply-attribution repair
        for t_idx, turn in enumerate(resolved):
            preset, canon, body = turn[0], turn[1], turn[2]
            addressed_here = _extract_addressed_characters(
                body, canonical_names, character_aliases=character_aliases
            )

            neighbor_addressed: list[str] = []
            if t_idx + 1 < len(resolved):
                neighbor_addressed.extend(
                    _extract_addressed_characters(
                        resolved[t_idx + 1][2], canonical_names, character_aliases=character_aliases
                    )
                )
            elif t_idx - 1 >= 0:
                neighbor_addressed.extend(
                    _extract_addressed_characters(
                        resolved[t_idx - 1][2], canonical_names, character_aliases=character_aliases
                    )
                )

            # Contradiction 1: turn's current speaker is addressing themselves by name!
            if canon and canon in addressed_here:
                candidates = [c for c in neighbor_addressed if c not in addressed_here and c in effective_bible]
                if candidates:
                    new_canon = candidates[0]
                    new_preset = effective_bible[new_canon]
                    fixes.append(
                        f"Shot {s_idx + 1} turn {t_idx + 1}: fixed self-addressing mismatch "
                        f"'{canon}' ({preset}) -> '{new_canon}' ({new_preset})"
                    )
                    turn[1] = new_canon
                    turn[0] = new_preset
            # Contradiction 2: in a 2-turn exchange, the other turn directly addresses a
            # specific character Y from Voice Bible (e.g. Julian replies "lost you, Hana.")
            # so THIS turn MUST be spoken by Y (unless Y is addressed here or is the other speaker).
            elif len(resolved) == 2:
                other_idx = 1 - t_idx
                other_canon = resolved[other_idx][1]
                other_addressed = _extract_addressed_characters(
                    resolved[other_idx][2], canonical_names, character_aliases=character_aliases
                )
                valid_reply_targets = [
                    c for c in other_addressed
                    if c in effective_bible and c != other_canon and c not in addressed_here
                ]
                if len(set(valid_reply_targets)) == 1:
                    target_c = valid_reply_targets[0]
                    target_p = effective_bible[target_c]
                    if canon != target_c:
                        fixes.append(
                            f"Shot {s_idx + 1} turn {t_idx + 1}: fixed reply-addressee mismatch "
                            f"'{canon or 'unnamed'}' ({preset}) -> '{target_c}' ({target_p})"
                        )
                        turn[1] = target_c
                        turn[0] = target_p
            elif not canon and len(set(neighbor_addressed)) == 1:
                cand = neighbor_addressed[0]
                if cand not in addressed_here and cand in effective_bible:
                    if effective_bible[cand] == preset:
                        turn[1] = cand

        # Step C: Enforce Voice Bible strictly on EVERY turn (zero exceptions!)
        for t_idx, turn in enumerate(resolved):
            preset, canon, body = turn[0], turn[1], turn[2]
            if canon in effective_bible:
                bound_p = effective_bible[canon]
                if preset != bound_p:
                    fixes.append(
                        f"Shot {s_idx + 1} turn {t_idx + 1}: locked '{canon}' {preset} -> {bound_p}"
                    )
                    turn[0] = bound_p

        # Step D: Merge consecutive turns belonging to the SAME canonical speaker
        merged: list[tuple[VoicePresetId, str, str]] = []
        for preset, canon, body in resolved:
            if merged and canon and merged[-1][1] == canon:
                merged[-1] = (merged[-1][0], canon, f"{merged[-1][2]} {body}".strip())
                fixes.append(f"Shot {s_idx + 1}: merged consecutive bubbles for '{canon}'")
            else:
                merged.append((preset, canon, body))

        total_turns += len(merged)

        # Step E: Write back clean locked shot fields
        if len(merged) == 1:
            p0, sp0, b0 = merged[0]
            if sp0 and sp0 != shot.speaker_name:
                shot.speaker_name = sp0
            if p0 != shot.voice_preset:
                shot.voice_preset = p0
            clean_b0 = strip_preset_tags_preserve_emotion(b0)
            if clean_b0 != shot.dialogue:
                shot.dialogue = clean_b0
        else:
            unique_speakers = {sp for _, sp, _ in merged if sp}
            unique_presets = {p for p, _, _ in merged}
            if len(unique_speakers) == 1 and len(unique_presets) == 1:
                only_sp = next(iter(unique_speakers))
                only_p = next(iter(unique_presets))
                shot.speaker_name = only_sp
                shot.voice_preset = only_p
                shot.dialogue = " ".join(b for _, _, b in merged)
            else:
                shot.voice_preset = merged[0][0]
                shot.speaker_name = ""
                new_script = "\n".join(
                    f"[{sp}|{p}] {b}" if sp else f"[{p}] {b}"
                    for p, sp, b in merged
                )
                shot.dialogue = new_script

    # Final Zero-Exception Verification Gate
    violations = verify_episode_voice_lock(
        episode, effective_bible, character_aliases=character_aliases
    )
    report = VoiceAuditReport(
        passed=len(violations) == 0,
        ai_checked=ai_checked,
        ai_model=ai_model,
        total_shots=len(episode.shots),
        total_turns=total_turns,
        fixes_applied=fixes,
        character_locks=effective_bible,
        violations=violations,
    )
    if strict and not report.passed:
        raise RuntimeError(
            "Voice Consistency Audit FAILED — refusing to render drifted voices: "
            + "; ".join(violations)
        )
    return report
