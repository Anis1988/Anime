from __future__ import annotations

import base64
import io
import json
import mimetypes
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

from PIL import Image

from models import VoicePresetId
from services.voice_engine import VOICE_MAP, _read_env_value, infer_character_voice

VALID_PRESETS: set[str] = set(VOICE_MAP.keys())

_CAST_PROMPT = """You are an expert anime dubbing voice-casting director analyzing a manga/manhwa panel image.

Look carefully at EVERY speech bubble in the image, trace each bubble's tail to the exact character speaking it, and look at that character's visual appearance (gender, age, human vs. monster/demon).

Rules:
1. IGNORE non-spoken banners (like "CHAPTER 1 — SCENE 1") and rectangular narrator/caption boxes. Read ONLY character speech bubbles in natural reading order (top-to-bottom, left-to-right).
2. For each spoken bubble, pick the EXACT best voice_preset from this list:
   - "female" (adult woman)
   - "female_lead" (main young heroine / female mage / female warrior)
   - "male" (adult man / knight / soldier)
   - "protagonist" (young male hero / main swordsman)
   - "mentor" (old man / bearded elder / scarred veteran / grandfather)
   - "rival" (villain / arrogant commander / dark antagonist)
   - "monster" (monster / demon / beast / dragon / shadowy creature / giant chained fiend)
   - "little_girl" (young girl / child female)
   - "little_boy" (young boy / child male)
   - "sidekick" (energetic teenage companion)
3. Preserve the exact spoken English dialogue from each bubble cleanly (fix obvious OCR typos if any, keep natural punctuation).
4. Return ONLY valid JSON in this exact format:
{
  "turns": [
    {"voice_preset": "mentor", "speaker_name": "Torin", "text": "Exact spoken line here."}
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


def auto_cast_panel_with_vision(
    panel_path: Path,
    fallback_dialogue: str = "",
    filename_hint: str = "",
) -> Optional[tuple[VoicePresetId, str, str]]:
    """
    Use Gemini Vision (via GEMINI_API_KEY in backend/.env) to inspect a manga panel,
    identify every speaking character's gender/age/archetype from the artwork + bubble
    tails, and return (primary_voice_preset, primary_speaker_name, formatted_script).
    When multiple characters speak in one panel, formats each turn as `[preset] text`
    so ALL voice engines (Qwen3, Gemini TTS, ElevenLabs) cast every bubble accurately.
    """
    api_key = _read_env_value("GEMINI_API_KEY")
    if not api_key or not panel_path.exists():
        return None

    # Downscale large 4K panels to <=1280px JPEG in memory so Vision responds in ~1-2s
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
    hint_note = (
        f"\nOCR text hint (may have merged bubbles or minor typos): {fallback_dialogue.strip()}"
        if fallback_dialogue.strip()
        else ""
    )

    payload = json.dumps(
        {
            "contents": [
                {
                    "parts": [
                        {"text": _CAST_PROMPT + hint_note},
                        {"inlineData": {"mimeType": mime_type, "data": b64_img}},
                    ]
                }
            ],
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
            raw_preset = str(item.get("voice_preset", "male")).strip().lower()
            preset: VoicePresetId = (
                raw_preset  # type: ignore[assignment]
                if raw_preset in VALID_PRESETS
                else infer_character_voice(dialogue=line, filename_hint=filename_hint)
            )
            speaker = str(item.get("speaker_name", "")).strip()
            turns.append((preset, speaker, line))

        if not turns:
            return None

        primary_preset = turns[0][0]
        unique_speakers = [t[1] for t in turns if t[1]]
        primary_speaker = unique_speakers[0] if len(set(unique_speakers)) == 1 else ""

        if len(turns) == 1:
            return primary_preset, primary_speaker, turns[0][2]

        # Multi-character panel: tag each turn with [preset] so every TTS engine
        # switches to the exact matching character voice mid-panel!
        unique_presets = {t[0] for t in turns}
        if len(unique_presets) == 1:
            combined = " ".join(t[2] for t in turns)
            return primary_preset, primary_speaker, combined

        script = "\n".join(f"[{preset}] {line}" for preset, _, line in turns)
        return primary_preset, primary_speaker, script

    return None
