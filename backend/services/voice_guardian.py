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
    strip_voice_tags_for_display,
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


def canonicalize_speaker(
    name: str,
    canonical_names: list[str],
) -> str:
    """
    Resolve a speaker label (including aliases like 'Claire (cold)', 'Mr. Kang',
    or 'Hana Seo') to its exact canonical name in `canonical_names`.
    """
    cleaned = _clean_speaker_raw(name)
    key = _norm_key(cleaned)
    if not key:
        return ""

    # 1. Exact normalized match
    for cname in canonical_names:
        if _norm_key(cname) == key:
            return cname

    # 2. Unambiguous first-token or whole-word containment match (e.g. 'Hana Seo' -> 'Hana')
    tokens = key.split()
    if tokens:
        matches: list[str] = []
        for cname in canonical_names:
            ckey = _norm_key(cname)
            if not ckey:
                continue
            ctokens = ckey.split()
            if len(ctokens) == 1 and ctokens[0] in tokens:
                matches.append(cname)
            elif len(tokens) == 1 and tokens[0] in ctokens:
                matches.append(cname)
        if len(matches) == 1:
            return matches[0]

    return cleaned


def _extract_addressed_characters(text: str, canonical_names: list[str]) -> list[str]:
    """
    Detect character names directly addressed in dialogue (vocatives), e.g.:
    - 'Take care of him, Hana.'
    - 'Thank you for giving us the truth, Claire.'
    - 'Julian, wait!'
    A character speaking a line does NOT address themselves by name.
    """
    if not text or not canonical_names:
        return []
    addressed: list[str] = []
    for cname in canonical_names:
        # Match either 'Mr. Kang' or 'Mr Kang' cleanly
        escaped = re.escape(cname).replace(r"\ ", r"\.?\s+")
        vocative_re = re.compile(
            rf"(?:(?:,\s*|—\s*|\.\.\.\s*){escaped}(?=\s*[.!?,\n\"']|$))|"
            rf"(?:^{escaped}(?=\s*[,!.?—]))",
            re.IGNORECASE,
        )
        if vocative_re.search(text):
            addressed.append(cname)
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
    script_json = json.dumps(script_rows, ensure_ascii=False)
    prompt = (
        "You are a strict anime dubbing Voice Consistency Auditor.\n"
        f"Authoritative Character Voice Bible: {bible_json}\n\n"
        "Review EVERY line of this episode script. If a line's speaker is missing or "
        "wrongly attributed to another character (for example, someone addresses 'Hana' "
        "so the speaker CANNOT be Hana, or the next line replies 'Thank you, Claire' so "
        "the previous line was spoken by Claire), return a correction with the exact "
        "canonical character name from the Voice Bible.\n"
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
        canon = canonicalize_speaker(sp_raw, canonical_names)
        if canon in effective_bible:
            corrections[(s_idx, t_idx)] = canon
    return True, model_name, corrections


def build_effective_voice_bible(
    episode: Episode,
    voice_bible: Optional[dict[str, VoicePresetId]] = None,
) -> dict[str, VoicePresetId]:
    """
    Build the authoritative character -> voice_preset lock table for an episode:
    1. Series Voice Bible bindings ALWAYS take absolute priority (zero exceptions).
    2. Any additional named character appearing across shots/turns is locked to their
       first valid preset so they can NEVER switch voices mid-episode.
    """
    effective: dict[str, VoicePresetId] = {}
    if voice_bible:
        for raw_name, preset in voice_bible.items():
            clean = _clean_speaker_raw(raw_name)
            if clean and preset in VALID_PRESETS:
                effective[clean] = preset

    canonical_names = list(effective.keys())
    for shot in episode.shots:
        if shot.speaker_name.strip():
            canon = canonicalize_speaker(shot.speaker_name, canonical_names)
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
                    canon = canonicalize_speaker(sp, canonical_names)
                    if canon and canon not in effective and preset in VALID_PRESETS:
                        effective[canon] = preset
                        canonical_names.append(canon)
    return effective


def verify_episode_voice_lock(
    episode: Episode,
    effective_bible: dict[str, VoicePresetId],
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
            canon = canonicalize_speaker(shot.speaker_name, canonical_names)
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
            canon = canonicalize_speaker(sp, canonical_names) if sp.strip() else ""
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
    use_ai: bool = True,
    strict: bool = True,
) -> VoiceAuditReport:
    """
    AI + Deterministic Zero-Exception Voice Lock Guardian:
    1. Builds the authoritative character -> voice lock map (Voice Bible wins always).
    2. Optionally runs local Ollama AI audit to catch misattributed/unnamed speakers.
    3. Runs deterministic addressee contradiction & reply-attribution repair (catches
       e.g. Claire tagged as Hana when saying 'Take care of him, Hana' + reply 'Thank you, Claire').
    4. Rewrites every shot and every multi-speaker turn so ALL characters are strictly
       bound to their locked voice preset and canonical speaker name — NO EXCEPTIONS.
    5. Runs post-enforcement verification and raises RuntimeError if `strict=True` and
       any violation remains.
    """
    effective_bible = build_effective_voice_bible(episode, voice_bible=voice_bible)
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
        ai_checked, ai_model, ai_corrections = _run_ollama_voice_audit(episode, effective_bible)

    total_turns = 0
    for s_idx, shot in enumerate(episode.shots):
        # Canonicalize shot-level speaker_name
        orig_shot_sp = shot.speaker_name
        if shot.speaker_name.strip():
            canon_shot_sp = canonicalize_speaker(shot.speaker_name, canonical_names)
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
            canonicalize_speaker(shot.speaker_name, canonical_names)
            if shot.speaker_name.strip()
            else ""
        )
        explicit_turn_speakers = {
            canonicalize_speaker(sp, canonical_names)
            for _, sp, _ in raw_turns
            if sp.strip()
        }
        resolved: list[list[Any]] = []
        for t_idx, (preset, sp, body) in enumerate(raw_turns):
            canon = canonicalize_speaker(sp, canonical_names) if sp.strip() else ""
            if not canon and shot_canon_sp and (
                len(raw_turns) == 1 or len(explicit_turn_speakers - {shot_canon_sp}) == 0
            ):
                canon = shot_canon_sp
            if (s_idx, t_idx) in ai_corrections:
                ai_sp = ai_corrections[(s_idx, t_idx)]
                if ai_sp != canon:
                    fixes.append(
                        f"Shot {s_idx + 1} turn {t_idx + 1}: AI attributed speaker -> '{ai_sp}'"
                    )
                    canon = ai_sp
            if not canon and preset in unique_preset_owner:
                canon = unique_preset_owner[preset]
            resolved.append([preset, canon, body])

        # Step B: Deterministic vocative contradiction & reply-attribution repair
        # Example: Turn 0 says "Take care of him, Hana." (cannot be Hana!) and Turn 1 says
        # "Thank you for giving us the truth, Claire." -> Turn 0 MUST be Claire!
        for t_idx, turn in enumerate(resolved):
            preset, canon, body = turn[0], turn[1], turn[2]
            addressed_here = _extract_addressed_characters(body, canonical_names)

            # Check if a neighbor turn directly addresses a specific character
            neighbor_addressed: list[str] = []
            if t_idx + 1 < len(resolved):
                neighbor_addressed.extend(
                    _extract_addressed_characters(resolved[t_idx + 1][2], canonical_names)
                )
            elif t_idx - 1 >= 0:
                neighbor_addressed.extend(
                    _extract_addressed_characters(resolved[t_idx - 1][2], canonical_names)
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
                other_addressed = _extract_addressed_characters(resolved[other_idx][2], canonical_names)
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
            clean_b0 = strip_voice_tags_for_display(b0)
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
    violations = verify_episode_voice_lock(episode, effective_bible)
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
