from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from PIL import Image

from models import (
    AmbientAudioPreviewRequest,
    CharacterPortrait,
    CustomVoiceAnchor,
    Episode,
    RenderStatus,
    SeriesProject,
    SfxPreviewRequest,
    ShortsRenderRequest,
    Shot,
    ThumbnailSelectRequest,
    VoicePresetId,
    VoicePreviewRequest,
    YouTubeDeployRequest,
)
from services.anime_renderer import render_episode, render_shot_preview, render_shorts_hook
from services.cast_director import (
    CHARACTER_PORTRAIT_DIR,
    apply_voice_bible_to_shot,
    auto_cast_panel_with_vision,
    list_ollama_vision_models,
    lookup_bound_voice,
)
from services.voice_guardian import audit_and_enforce_episode_voices
from services.ocr_engine import extract_panel_dialogue
from services.panel_slicer import slice_manhwa_strip
from services.sound_fx import (
    AMBIENT_AUDIO_CATALOG,
    SFX_CATALOG,
    generate_ambient_audio_bed,
    generate_sfx_cue,
)
from services.voice_engine import (
    VOICE_ANCHOR_DIR,
    VOICE_MAP,
    infer_character_voice,
    is_chatterbox_configured,
    is_elevenlabs_configured,
    is_gemini_tts_configured,
    is_qwen3_voice_lock_available,
    probe_audio_duration,
    synthesize_speech,
)
from services.youtube_service import (
    export_youtube_bundle,
    generate_youtube_package,
    generate_youtube_thumbnail,
    upload_to_youtube_direct,
)

BACKEND_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_ROOT.parent
STORAGE_DIR = BACKEND_ROOT / "storage"
PANELS_DIR = STORAGE_DIR / "panels"
BGM_DIR = STORAGE_DIR / "bgm"
# Store all generated videos at the root level of the project under video_generated/
RENDERS_DIR = PROJECT_ROOT / "video_generated"
EXPORTS_DIR = STORAGE_DIR / "exports"
WORK_DIR = STORAGE_DIR / "work"
PREVIEWS_DIR = STORAGE_DIR / "previews"
PROJECTS_FILE = STORAGE_DIR / "projects.json"

for d in (PANELS_DIR, BGM_DIR, RENDERS_DIR, EXPORTS_DIR, WORK_DIR, PREVIEWS_DIR, VOICE_ANCHOR_DIR, CHARACTER_PORTRAIT_DIR):
    d.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="AniForge Studio API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/media/panels", StaticFiles(directory=str(PANELS_DIR)), name="panels")
app.mount("/media/renders", StaticFiles(directory=str(RENDERS_DIR)), name="renders")
app.mount("/media/previews", StaticFiles(directory=str(PREVIEWS_DIR)), name="previews")
app.mount("/media/voice-anchors", StaticFiles(directory=str(VOICE_ANCHOR_DIR)), name="voice_anchors")
app.mount("/media/character-portraits", StaticFiles(directory=str(CHARACTER_PORTRAIT_DIR)), name="character_portraits")

RENDER_JOBS: dict[str, RenderStatus] = {}
RENDER_START_TIMES: dict[str, float] = {}

_AUTO_CAMERA_SEQUENCE = [
    "push_in",
    "pan_right",
    "vertical_reveal",
    "pull_out",
    "dramatic_zoom",
    "pan_left",
]


async def _stream_upload_to_path(upload: UploadFile, dest: Path) -> None:
    """Stream uploaded files in 1 MB chunks to disk so 1-2 GB manhwa uploads never exhaust RAM."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("wb") as out_f:
        while True:
            chunk = await upload.read(1024 * 1024)
            if not chunk:
                break
            out_f.write(chunk)


def _load_project() -> SeriesProject:
    if PROJECTS_FILE.exists():
        data = json.loads(PROJECTS_FILE.read_text(encoding="utf-8"))
        return SeriesProject.model_validate(data)
    default_project = SeriesProject(
        title="My 2D Anime Series",
        description="Manhwa-to-2D-Anime adaptation built with AniForge Studio.",
        episodes=[
            Episode(id=uuid.uuid4().hex[:10], number=1, title="Episode 1: Awakening"),
        ],
    )
    _save_project(default_project)
    return default_project


def _save_project(project: SeriesProject) -> None:
    PROJECTS_FILE.write_text(project.model_dump_json(indent=2), encoding="utf-8")


def _find_episode(project: SeriesProject, episode_id: str) -> Episode:
    for ep in project.episodes:
        if ep.id == episode_id:
            return ep
    raise HTTPException(status_code=404, detail="Episode not found")


def _lookup_voice_bible(project: SeriesProject, speaker_name: str) -> VoicePresetId | None:
    """Case-insensitive + alias-aware lookup in the series-wide character Voice Bible."""
    return lookup_bound_voice(
        speaker_name,
        voice_bible=project.voice_bible,
        character_aliases=project.character_aliases,
    )


def _collect_known_cast(project: SeriesProject) -> dict[str, VoicePresetId]:
    """Collect consistent character -> voice mappings across all episodes, Voice Bible first."""
    cast: dict[str, VoicePresetId] = {}
    for ep in project.episodes:
        for s in ep.shots:
            name = s.speaker_name.strip()
            if name and name.lower() not in {k.lower() for k in cast}:
                cast[name] = s.voice_preset
    for name, preset in project.voice_bible.items():
        if name.strip():
            for existing in list(cast.keys()):
                if existing.lower() == name.strip().lower():
                    del cast[existing]
            cast[name.strip()] = preset
    return cast


@app.get("/api/health")
def health() -> dict[str, Any]:
    project = _load_project()
    vision_info = list_ollama_vision_models(selected_model=project.vision_model)
    return {
        "status": "ok",
        "video_output_dir": str(RENDERS_DIR),
        "youtube_oauth_configured": (BACKEND_ROOT / "client_secrets.json").exists(),
        "qwen3_voice_lock_available": is_qwen3_voice_lock_available(),
        "chatterbox_configured": is_chatterbox_configured(),
        "gemini_tts_configured": is_gemini_tts_configured(),
        "elevenlabs_configured": is_elevenlabs_configured(),
        **vision_info,
        "voices": [
            {
                "id": k,
                "label": v["label"],
                "category": v.get("category", "Other"),
                "edge_voice": v["edge_voice"],
            }
            for k, v in VOICE_MAP.items()
        ],
        "sfx_options": SFX_CATALOG,
        "ambient_audio_options": AMBIENT_AUDIO_CATALOG,
    }


@app.get("/api/vision-models")
def get_vision_models() -> dict[str, Any]:
    """Refresh installed local Ollama Vision models without restarting the server."""
    project = _load_project()
    return list_ollama_vision_models(selected_model=project.vision_model)


@app.get("/api/project", response_model=SeriesProject)
def get_project() -> SeriesProject:
    return _load_project()


@app.put("/api/project", response_model=SeriesProject)
def update_project(payload: SeriesProject) -> SeriesProject:
    for ep in payload.episodes:
        audit_and_enforce_episode_voices(
            ep,
            voice_bible=payload.voice_bible,
            character_aliases=payload.character_aliases,
            use_ai=False,
            strict=False,
        )
    _save_project(payload)
    return payload


@app.post("/api/episodes", response_model=Episode)
def create_episode(title: str = Form(default="")) -> Episode:
    project = _load_project()
    if len(project.episodes) >= 12:
        raise HTTPException(status_code=400, detail="Season limit is 12 episodes.")
    next_num = len(project.episodes) + 1
    ep = Episode(
        id=uuid.uuid4().hex[:10],
        number=next_num,
        title=title.strip() or f"Episode {next_num}",
    )
    project.episodes.append(ep)
    _save_project(project)
    return ep


@app.post("/api/episodes/reset-all", response_model=SeriesProject)
def delete_all_episodes() -> SeriesProject:
    """Delete all episodes at once and reset to a single clean Episode 1."""
    project = _load_project()
    project.episodes = [
        Episode(id=uuid.uuid4().hex[:10], number=1, title="Episode 1", burn_subtitles=False)
    ]
    _save_project(project)
    return project


@app.post("/api/episodes/{episode_id}/reset-shots", response_model=Episode)
def reset_episode_shots(episode_id: str) -> Episode:
    """Delete all panels/shots for 1 episode at once."""
    project = _load_project()
    ep = _find_episode(project, episode_id)
    ep.shots = []
    ep.burn_subtitles = False
    ep.last_render_video_url = None
    ep.last_render_srt_url = None
    ep.last_render_thumb_url = None
    ep.last_render_path = None
    ep.last_srt_path = None
    ep.last_thumb_path = None
    ep.last_render_elapsed_sec = None
    _save_project(project)
    return ep


@app.post("/api/episodes/{episode_id}/upload-panels", response_model=Episode)
async def upload_panels(
    episode_id: str,
    files: list[UploadFile] = File(...),
    auto_slice: bool = Form(default=True),
    auto_ocr: bool = Form(default=True),
) -> Episode:
    project = _load_project()
    ep = _find_episode(project, episode_id)
    known_cast = _collect_known_cast(project)

    for upload in files:
        raw_name = upload.filename or "panel.png"
        raw_ext = Path(raw_name).suffix or ".png"
        tmp_path = WORK_DIR / f"upload_{uuid.uuid4().hex[:10]}{raw_ext}"
        await _stream_upload_to_path(upload, tmp_path)

        try:
            panel_paths = slice_manhwa_strip(tmp_path, PANELS_DIR, auto_slice=auto_slice)
        finally:
            tmp_path.unlink(missing_ok=True)

        for p_path in panel_paths:
            idx = len(ep.shots)
            detected_dialogue = extract_panel_dialogue(p_path) if auto_ocr else ""
            speaker_name = ""
            inferred_voice = infer_character_voice(
                dialogue=detected_dialogue,
                filename_hint=raw_name,
            )
            if auto_ocr:
                vision_cast = auto_cast_panel_with_vision(
                    p_path,
                    fallback_dialogue=detected_dialogue,
                    filename_hint=raw_name,
                    voice_bible=project.voice_bible,
                    known_cast=known_cast,
                    character_aliases=project.character_aliases,
                    character_portraits=project.character_portraits,
                    vision_model=project.vision_model,
                )
                if vision_cast:
                    inferred_voice, speaker_name, detected_dialogue = vision_cast
            bound_voice = lookup_bound_voice(
                speaker_name,
                voice_bible=project.voice_bible,
                known_cast=known_cast,
                character_aliases=project.character_aliases,
                preset_hint=inferred_voice,
            )
            if bound_voice:
                inferred_voice = bound_voice
            elif speaker_name.strip():
                known_cast[speaker_name.strip()] = inferred_voice
            camera_move = _AUTO_CAMERA_SEQUENCE[idx % len(_AUTO_CAMERA_SEQUENCE)]
            shot = Shot(
                id=uuid.uuid4().hex[:10],
                image_filename=p_path.name,
                image_url=f"/media/panels/{p_path.name}",
                camera_move=camera_move,
                transition="crossfade" if idx > 0 else "cut",
                speaker_name=speaker_name,
                voice_preset=inferred_voice,
                dialogue=detected_dialogue,
            )
            apply_voice_bible_to_shot(shot, project.voice_bible, project.character_aliases)
            ep.shots.append(shot)

    audit_and_enforce_episode_voices(
        ep,
        voice_bible=project.voice_bible,
        character_aliases=project.character_aliases,
        use_ai=True,
        strict=True,
    )
    _save_project(project)
    return ep


@app.post("/api/episodes/{episode_id}/auto-cast", response_model=Episode)
def auto_cast_episode_voices(episode_id: str) -> Episode:
    """Inspect every panel image in an episode and auto-assign exact character voices, honoring the Series Voice Bible."""
    project = _load_project()
    ep = _find_episode(project, episode_id)
    known_cast = dict(project.voice_bible)
    for shot in ep.shots:
        panel_path = PANELS_DIR / shot.image_filename
        vision_cast = auto_cast_panel_with_vision(
            panel_path,
            fallback_dialogue=shot.dialogue,
            filename_hint=shot.image_filename,
            voice_bible=project.voice_bible,
            known_cast=known_cast,
            character_aliases=project.character_aliases,
            character_portraits=project.character_portraits,
            vision_model=project.vision_model,
        )
        if vision_cast:
            shot.voice_preset, shot.speaker_name, shot.dialogue = vision_cast
        else:
            shot.voice_preset = infer_character_voice(
                dialogue=shot.dialogue,
                speaker_name=shot.speaker_name,
                filename_hint=shot.image_filename,
            )
        bound = lookup_bound_voice(
            shot.speaker_name,
            voice_bible=project.voice_bible,
            known_cast=known_cast,
            character_aliases=project.character_aliases,
            preset_hint=shot.voice_preset,
        )
        if bound:
            shot.voice_preset = bound
        elif shot.speaker_name.strip():
            known_cast[shot.speaker_name.strip()] = shot.voice_preset
        apply_voice_bible_to_shot(shot, project.voice_bible, project.character_aliases)
    audit_and_enforce_episode_voices(
        ep,
        voice_bible=project.voice_bible,
        character_aliases=project.character_aliases,
        use_ai=True,
        strict=True,
    )
    _save_project(project)
    return ep


@app.post("/api/episodes/{episode_id}/audit-voices")
def audit_episode_voices(episode_id: str) -> dict[str, Any]:
    """Run AI + deterministic Voice Guardian to verify and lock all character voices across an episode."""
    project = _load_project()
    ep = _find_episode(project, episode_id)
    report = audit_and_enforce_episode_voices(
        ep,
        voice_bible=project.voice_bible,
        character_aliases=project.character_aliases,
        use_ai=True,
        strict=False,
    )
    _save_project(project)
    return {"audit": report.to_dict(), "episode": ep}


@app.post("/api/episodes/{episode_id}/shots/{shot_id}/ocr", response_model=Shot)
def ocr_existing_shot(episode_id: str, shot_id: str) -> Shot:
    project = _load_project()
    ep = _find_episode(project, episode_id)
    known_cast = _collect_known_cast(project)
    for shot in ep.shots:
        if shot.id == shot_id:
            panel_path = PANELS_DIR / shot.image_filename
            ocr_text = extract_panel_dialogue(panel_path)
            vision_cast = auto_cast_panel_with_vision(
                panel_path,
                fallback_dialogue=ocr_text,
                filename_hint=shot.image_filename,
                voice_bible=project.voice_bible,
                known_cast=known_cast,
                character_aliases=project.character_aliases,
                character_portraits=project.character_portraits,
                vision_model=project.vision_model,
            )
            if vision_cast:
                shot.voice_preset, shot.speaker_name, shot.dialogue = vision_cast
            else:
                shot.dialogue = ocr_text
                shot.voice_preset = infer_character_voice(
                    dialogue=shot.dialogue,
                    speaker_name=shot.speaker_name,
                )
            apply_voice_bible_to_shot(shot, project.voice_bible, project.character_aliases)
            _save_project(project)
            return shot
    raise HTTPException(status_code=404, detail="Shot not found")


@app.post("/api/quick-generate")
async def quick_generate_video(
    files: list[UploadFile] = File(...),
    episode_id: str = Form(default=""),
) -> dict[str, Any]:
    """
    One-click Simple Mode endpoint:
    Streams uploaded picture(s), auto-slices comic pages/strips, reads speech bubbles
    via OCR, assigns character-appropriate voices (honoring the Series Voice Bible)
    and smooth 2D anime camera choreography, and launches a high-quality render into
    project-root video_generated/.
    """
    if not files:
        raise HTTPException(status_code=400, detail="Upload at least one picture.")

    quick_started_at = time.time()
    project = _load_project()
    ep = _find_episode(project, episode_id) if episode_id else project.episodes[0]
    ep.shots = []
    ep.burn_subtitles = False
    known_cast = dict(project.voice_bible)

    shot_idx = 0
    for upload in files:
        raw_name = upload.filename or "panel.png"
        raw_ext = Path(raw_name).suffix or ".png"
        tmp_path = WORK_DIR / f"quick_{uuid.uuid4().hex[:10]}{raw_ext}"
        await _stream_upload_to_path(upload, tmp_path)

        try:
            panel_paths = slice_manhwa_strip(tmp_path, PANELS_DIR, auto_slice=True)
        finally:
            tmp_path.unlink(missing_ok=True)

        for p_path in panel_paths:
            detected_dialogue = extract_panel_dialogue(p_path)
            speaker_name = ""
            inferred_voice = infer_character_voice(
                dialogue=detected_dialogue,
                filename_hint=raw_name,
            )
            vision_cast = auto_cast_panel_with_vision(
                p_path,
                fallback_dialogue=detected_dialogue,
                filename_hint=raw_name,
                voice_bible=project.voice_bible,
                known_cast=known_cast,
                character_aliases=project.character_aliases,
                character_portraits=project.character_portraits,
                vision_model=project.vision_model,
            )
            if vision_cast:
                inferred_voice, speaker_name, detected_dialogue = vision_cast
            bound = lookup_bound_voice(
                speaker_name,
                voice_bible=project.voice_bible,
                known_cast=known_cast,
                character_aliases=project.character_aliases,
                preset_hint=inferred_voice,
            )
            if bound:
                inferred_voice = bound
            elif speaker_name.strip():
                known_cast[speaker_name.strip()] = inferred_voice
            camera_move = _AUTO_CAMERA_SEQUENCE[shot_idx % len(_AUTO_CAMERA_SEQUENCE)]
            shot = Shot(
                id=uuid.uuid4().hex[:10],
                image_filename=p_path.name,
                image_url=f"/media/panels/{p_path.name}",
                camera_move=camera_move,
                transition="crossfade" if shot_idx > 0 else "cut",
                speaker_name=speaker_name,
                voice_preset=inferred_voice,
                dialogue=detected_dialogue,
            )
            apply_voice_bible_to_shot(shot, project.voice_bible, project.character_aliases)
            ep.shots.append(shot)
            shot_idx += 1

    audit_and_enforce_episode_voices(
        ep,
        voice_bible=project.voice_bible,
        character_aliases=project.character_aliases,
        use_ai=True,
        strict=True,
    )
    _save_project(project)
    prep_elapsed = max(0.0, time.time() - quick_started_at)
    render_job = start_render(ep.id, prep_elapsed_sec=prep_elapsed)
    return {"episode": ep, "render_job": render_job}


@app.post("/api/episodes/{episode_id}/upload-bgm", response_model=Episode)
async def upload_bgm(episode_id: str, file: UploadFile = File(...)) -> Episode:
    project = _load_project()
    ep = _find_episode(project, episode_id)

    ext = Path(file.filename or "bgm.mp3").suffix or ".mp3"
    bgm_name = f"bgm_{episode_id}_{uuid.uuid4().hex[:6]}{ext}"
    bgm_path = BGM_DIR / bgm_name
    await _stream_upload_to_path(file, bgm_path)
    ep.bgm_filename = bgm_name

    _save_project(project)
    return ep


@app.post("/api/voice-anchors/upload")
async def upload_custom_voice_anchor(
    character_name: str = Form(...),
    ref_text: str = Form(default=""),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    """
    Upload a clean 3-15s custom reference voice clip (.wav/.mp3/.m4a/.ogg/.flac) for a
    character in the Series Voice Bible. Converts & normalizes to 24 kHz mono PCM WAV
    so Qwen3-TTS Base and Chatterbox MLX clone directly from the user's real audio.
    """
    clean_name = character_name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Character name is required.")

    raw_ext = Path(file.filename or "clip.wav").suffix.lower() or ".wav"
    if raw_ext not in (".wav", ".mp3", ".m4a", ".aac", ".ogg", ".flac", ".webm"):
        raise HTTPException(status_code=400, detail="Unsupported audio format. Use WAV, MP3, M4A, OGG, or FLAC.")

    tmp_in = WORK_DIR / f"anchor_in_{uuid.uuid4().hex[:10]}{raw_ext}"
    await _stream_upload_to_path(file, tmp_in)

    import re as _re

    slug = _re.sub(r"[^a-z0-9]+", "_", clean_name.lower()).strip("_") or "character"
    out_name = f"custom_{slug}_{uuid.uuid4().hex[:8]}.wav"
    out_wav = VOICE_ANCHOR_DIR / out_name
    try:
        if shutil.which("ffmpeg"):
            cmd = [
                "ffmpeg",
                "-y",
                "-i",
                str(tmp_in),
                "-t",
                "15",
                "-af",
                (
                    "silenceremove=start_periods=1:start_duration=0.05:start_threshold=-42dB,"
                    "areverse,"
                    "silenceremove=start_periods=1:start_duration=0.05:start_threshold=-42dB,"
                    "areverse,"
                    "dynaudnorm=f=150:g=15"
                ),
                "-ar",
                "24000",
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                str(out_wav),
            ]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0 or not out_wav.exists() or out_wav.stat().st_size <= 4096:
                res2 = subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-i",
                        str(tmp_in),
                        "-t",
                        "15",
                        "-ar",
                        "24000",
                        "-ac",
                        "1",
                        "-c:a",
                        "pcm_s16le",
                        str(out_wav),
                    ],
                    capture_output=True,
                    text=True,
                )
                if res2.returncode != 0 or not out_wav.exists() or out_wav.stat().st_size <= 4096:
                    raise HTTPException(status_code=400, detail="Could not decode uploaded audio clip.")
        else:
            shutil.copyfile(tmp_in, out_wav)
    finally:
        tmp_in.unlink(missing_ok=True)

    dur_sec = round(probe_audio_duration(out_wav), 1)
    project = _load_project()
    for existing_k in list(project.custom_voice_anchors.keys()):
        if existing_k.strip().lower() == clean_name.lower():
            old_entry = project.custom_voice_anchors.pop(existing_k)
            old_file = VOICE_ANCHOR_DIR / Path(old_entry.filename).name
            if old_file.exists() and old_file.name.startswith("custom_"):
                old_file.unlink(missing_ok=True)

    anchor = CustomVoiceAnchor(
        filename=out_name,
        audio_url=f"/media/voice-anchors/{out_name}",
        ref_text=ref_text.strip(),
        duration_sec=dur_sec,
    )
    project.custom_voice_anchors[clean_name] = anchor
    _save_project(project)
    return {"character_name": clean_name, "anchor": anchor, "project": project}


@app.delete("/api/voice-anchors/{character_name}", response_model=SeriesProject)
def delete_custom_voice_anchor(character_name: str) -> SeriesProject:
    project = _load_project()
    target_lower = character_name.strip().lower()
    for existing_k in list(project.custom_voice_anchors.keys()):
        if existing_k.strip().lower() == target_lower:
            old_entry = project.custom_voice_anchors.pop(existing_k)
            old_file = VOICE_ANCHOR_DIR / Path(old_entry.filename).name
            if old_file.exists() and old_file.name.startswith("custom_"):
                old_file.unlink(missing_ok=True)
    _save_project(project)
    return project


@app.post("/api/character-portraits/upload")
async def upload_character_portrait(
    character_name: str = Form(...),
    visual_notes: str = Form(default=""),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    """
    Upload a visual reference portrait (.png/.jpg/.jpeg/.webp) for a character in the
    Series Voice Bible so local Ollama Vision & Gemini Vision visually match faces,
    hair, age, and outfits across panels.
    """
    clean_name = character_name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Character name is required.")

    raw_ext = Path(file.filename or "portrait.png").suffix.lower() or ".png"
    if raw_ext not in (".png", ".jpg", ".jpeg", ".webp"):
        raise HTTPException(status_code=400, detail="Unsupported image format. Use PNG, JPG, or WEBP.")

    tmp_in = WORK_DIR / f"portrait_in_{uuid.uuid4().hex[:10]}{raw_ext}"
    await _stream_upload_to_path(file, tmp_in)

    import re as _re

    slug = _re.sub(r"[^a-z0-9]+", "_", clean_name.lower()).strip("_") or "character"
    out_name = f"portrait_{slug}_{uuid.uuid4().hex[:8]}.jpg"
    out_jpg = CHARACTER_PORTRAIT_DIR / out_name
    try:
        with Image.open(tmp_in) as im:
            im = im.convert("RGB")
            im.thumbnail((512, 512), Image.Resampling.LANCZOS)
            im.save(out_jpg, format="JPEG", quality=88)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not read uploaded portrait image: {exc}") from exc
    finally:
        tmp_in.unlink(missing_ok=True)

    project = _load_project()
    existing_notes = visual_notes.strip()
    for existing_k in list(project.character_portraits.keys()):
        if existing_k.strip().lower() == clean_name.lower():
            old_entry = project.character_portraits.pop(existing_k)
            if not existing_notes and old_entry.visual_notes:
                existing_notes = old_entry.visual_notes
            old_file = CHARACTER_PORTRAIT_DIR / Path(old_entry.filename).name
            if old_file.exists() and old_file.name.startswith("portrait_"):
                old_file.unlink(missing_ok=True)

    portrait = CharacterPortrait(
        filename=out_name,
        image_url=f"/media/character-portraits/{out_name}",
        visual_notes=existing_notes,
    )
    project.character_portraits[clean_name] = portrait
    _save_project(project)
    return {"character_name": clean_name, "portrait": portrait, "project": project}


@app.delete("/api/character-portraits/{character_name}", response_model=SeriesProject)
def delete_character_portrait(character_name: str) -> SeriesProject:
    project = _load_project()
    target_lower = character_name.strip().lower()
    for existing_k in list(project.character_portraits.keys()):
        if existing_k.strip().lower() == target_lower:
            old_entry = project.character_portraits.pop(existing_k)
            old_file = CHARACTER_PORTRAIT_DIR / Path(old_entry.filename).name
            if old_file.exists() and old_file.name.startswith("portrait_"):
                old_file.unlink(missing_ok=True)
    _save_project(project)
    return project


@app.post("/api/voice/preview")
async def preview_voice(req: VoicePreviewRequest) -> FileResponse:
    if not req.text.strip():
        raise HTTPException(status_code=400, detail="Dialogue text is required.")
    project = _load_project()
    out_path = PREVIEWS_DIR / f"preview_{uuid.uuid4().hex[:10]}.mp3"
    result = await synthesize_speech(
        req.text,
        req.voice_preset,
        out_path,
        voice_engine=req.voice_engine,
        speaker_name=req.speaker_name,
        custom_voice_anchors=project.custom_voice_anchors,
        character_aliases=project.character_aliases,
    )
    if not result or not result.exists():
        raise HTTPException(status_code=500, detail="Voice synthesis failed.")
    return FileResponse(path=str(result), media_type="audio/mpeg", filename=result.name)


@app.post("/api/episodes/{episode_id}/render", response_model=RenderStatus)
def start_render(episode_id: str, prep_elapsed_sec: float = 0.0) -> RenderStatus:
    project = _load_project()
    ep = _find_episode(project, episode_id)
    if not ep.shots:
        raise HTTPException(status_code=400, detail="Add at least one manhwa panel first.")

    # Zero-exception Voice Guardian pre-render lock (persisted before render starts)
    audit_and_enforce_episode_voices(
        ep,
        voice_bible=project.voice_bible,
        character_aliases=project.character_aliases,
        use_ai=True,
        strict=True,
    )
    _save_project(project)

    job_id = uuid.uuid4().hex[:12]
    # Use wall-clock epoch time (time.time) so macOS sleep/App Nap never pauses the elapsed timer,
    # and include any prior upload/slicing/OCR/casting prep_elapsed_sec from Simple Mode.
    prep_offset = max(0.0, float(prep_elapsed_sec or 0.0))
    started_at = time.time() - prep_offset
    RENDER_START_TIMES[job_id] = started_at
    status = RenderStatus(
        job_id=job_id,
        episode_id=episode_id,
        status="queued",
        progress=0,
        stage="Queued for high-quality 2D anime rendering...",
        elapsed_sec=round(prep_offset, 1),
    )
    RENDER_JOBS[job_id] = status

    def _run_job() -> None:
        job = RENDER_JOBS[job_id]
        job.status = "rendering"

        # Keep macOS awake during active rendering so idle sleep cannot stall or skew renders
        caffeinate_proc: subprocess.Popen[bytes] | None = None
        if shutil.which("caffeinate"):
            try:
                caffeinate_proc = subprocess.Popen(
                    ["caffeinate", "-i"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                caffeinate_proc = None

        def on_progress(pct: int, stage: str) -> None:
            job.progress = pct
            job.stage = stage
            job.elapsed_sec = round(max(0.0, time.time() - started_at), 1)

        job_work = WORK_DIR / f"job_{job_id}"
        try:
            outputs = render_episode(
                episode=ep,
                panels_dir=PANELS_DIR,
                bgm_dir=BGM_DIR,
                work_dir=job_work,
                output_dir=RENDERS_DIR,
                progress_cb=on_progress,
                voice_bible=project.voice_bible,
                character_aliases=project.character_aliases,
                custom_voice_anchors=project.custom_voice_anchors,
            )

            thumb_path = RENDERS_DIR / f"episode_{ep.number:02d}_{ep.id[:6]}_thumb.jpg"
            generate_youtube_thumbnail(ep, PANELS_DIR, thumb_path)

            video_url = f"/media/renders/{outputs['video_path'].name}"
            srt_url = f"/media/renders/{outputs['srt_path'].name}"
            thumb_url = f"/media/renders/{thumb_path.name}"
            total_elapsed = round(max(0.0, time.time() - started_at), 1)

            # Persist render links & elapsed time onto the episode
            fresh_project = _load_project()
            fresh_ep = _find_episode(fresh_project, episode_id)
            fresh_ep.last_render_video_url = video_url
            fresh_ep.last_render_srt_url = srt_url
            fresh_ep.last_render_thumb_url = thumb_url
            fresh_ep.last_render_path = str(outputs["video_path"].resolve())
            fresh_ep.last_srt_path = str(outputs["srt_path"].resolve())
            fresh_ep.last_thumb_path = str(thumb_path.resolve())
            fresh_ep.last_render_elapsed_sec = total_elapsed
            _save_project(fresh_project)

            job.status = "completed"
            job.progress = 100
            job.elapsed_sec = total_elapsed
            job.stage = "Saved in video_generated/ & ready to download!"
            job.video_url = video_url
            job.srt_url = srt_url
            job.thumbnail_url = thumb_url
        except Exception as exc:
            job.status = "failed"
            job.elapsed_sec = round(max(0.0, time.time() - started_at), 1)
            job.error = str(exc)
            job.stage = "Render failed"
        finally:
            if caffeinate_proc is not None:
                try:
                    caffeinate_proc.terminate()
                except OSError:
                    pass
            RENDER_START_TIMES.pop(job_id, None)
            shutil.rmtree(job_work, ignore_errors=True)

    threading.Thread(target=_run_job, daemon=True).start()
    return status


@app.get("/api/episodes/{episode_id}/download")
def download_episode_video(episode_id: str) -> FileResponse:
    """Directly download the latest rendered high-quality MP4 from video_generated/."""
    project = _load_project()
    ep = _find_episode(project, episode_id)
    if not ep.last_render_path:
        raise HTTPException(status_code=404, detail="No rendered video yet. Render the episode first.")
    video_path = Path(ep.last_render_path)
    if not video_path.exists():
        raise HTTPException(status_code=404, detail="Rendered video file not found in video_generated/.")
    return FileResponse(
        path=str(video_path),
        media_type="video/mp4",
        filename=video_path.name,
        content_disposition_type="attachment",
    )


@app.get("/api/renders/{job_id}", response_model=RenderStatus)
def get_render_status(job_id: str) -> RenderStatus:
    job = RENDER_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Render job not found")
    if job.status in ("queued", "rendering") and job_id in RENDER_START_TIMES:
        job.elapsed_sec = round(max(0.0, time.time() - RENDER_START_TIMES[job_id]), 1)
    return job


@app.post("/api/sfx/preview")
def preview_sfx(req: SfxPreviewRequest) -> FileResponse:
    """Audition any built-in anime SFX cue as 48 kHz stereo WAV."""
    out_path = PREVIEWS_DIR / f"sfx_{req.sfx}_{uuid.uuid4().hex[:8]}.wav"
    result = generate_sfx_cue(req.sfx, out_path)
    if not result or not result.exists():
        raise HTTPException(status_code=400, detail="Select a specific SFX cue to audition.")
    return FileResponse(path=str(result), media_type="audio/wav", filename=result.name)


@app.post("/api/ambient-audio/preview")
def preview_ambient_audio(req: AmbientAudioPreviewRequest) -> FileResponse:
    """Audition any scene-aware ambient audio bed (rain, clock tick, gala murmur, wind, etc.)."""
    out_path = PREVIEWS_DIR / f"amb_{req.ambient_audio}_{uuid.uuid4().hex[:8]}.wav"
    result = generate_ambient_audio_bed(req.ambient_audio, out_path, duration_sec=3.5)
    if not result or not result.exists():
        raise HTTPException(status_code=400, detail="Select a specific ambient audio layer to audition.")
    return FileResponse(path=str(result), media_type="audio/wav", filename=result.name)


@app.post("/api/episodes/{episode_id}/shots/{shot_id}/preview")
def preview_single_shot(episode_id: str, shot_id: str) -> dict[str, Any]:
    """Render a fast 720p single-panel preview (voice + SFX + BGM + camera motion) in 1-2s."""
    project = _load_project()
    ep = _find_episode(project, episode_id)
    shot = next((s for s in ep.shots if s.id == shot_id), None)
    if not shot:
        raise HTTPException(status_code=404, detail="Shot not found")

    started = time.time()
    preview_name = f"shot_{shot.id}_{uuid.uuid4().hex[:8]}.mp4"
    out_mp4 = PREVIEWS_DIR / preview_name
    job_work = WORK_DIR / f"preview_{uuid.uuid4().hex[:8]}"
    try:
        render_shot_preview(
            ep,
            shot,
            PANELS_DIR,
            BGM_DIR,
            job_work,
            out_mp4,
            custom_voice_anchors=project.custom_voice_anchors,
            character_aliases=project.character_aliases,
        )
    finally:
        shutil.rmtree(job_work, ignore_errors=True)

    return {
        "video_url": f"/media/previews/{preview_name}",
        "elapsed_sec": round(max(0.0, time.time() - started), 1),
    }


@app.post("/api/episodes/{episode_id}/shots/{shot_id}/slice", response_model=Episode)
def reslice_existing_shot(episode_id: str, shot_id: str) -> Episode:
    """Slice a tall vertical webtoon/manhwa panel in-place into individual clean panels."""
    project = _load_project()
    ep = _find_episode(project, episode_id)
    shot_idx = next((i for i, s in enumerate(ep.shots) if s.id == shot_id), -1)
    if shot_idx < 0:
        raise HTTPException(status_code=404, detail="Shot not found")

    orig = ep.shots[shot_idx]
    src_path = PANELS_DIR / orig.image_filename
    if not src_path.exists():
        raise HTTPException(status_code=404, detail="Panel image file not found")

    sliced_paths = slice_manhwa_strip(src_path, PANELS_DIR, auto_slice=True)
    if len(sliced_paths) <= 1:
        return ep

    known_cast = _collect_known_cast(project)
    new_shots: list[Shot] = []
    for offset, p_path in enumerate(sliced_paths):
        detected_dialogue = extract_panel_dialogue(p_path)
        speaker_name = ""
        inferred_voice = infer_character_voice(dialogue=detected_dialogue, filename_hint=p_path.name)
        vision_cast = auto_cast_panel_with_vision(
            p_path,
            fallback_dialogue=detected_dialogue,
            filename_hint=p_path.name,
            voice_bible=project.voice_bible,
            known_cast=known_cast,
            character_aliases=project.character_aliases,
            character_portraits=project.character_portraits,
            vision_model=project.vision_model,
        )
        if vision_cast:
            inferred_voice, speaker_name, detected_dialogue = vision_cast
        bound_voice = lookup_bound_voice(
            speaker_name,
            voice_bible=project.voice_bible,
            known_cast=known_cast,
            character_aliases=project.character_aliases,
            preset_hint=inferred_voice,
        )
        if bound_voice:
            inferred_voice = bound_voice
        elif speaker_name.strip():
            known_cast[speaker_name.strip()] = inferred_voice
        shot = Shot(
            id=uuid.uuid4().hex[:10],
            image_filename=p_path.name,
            image_url=f"/media/panels/{p_path.name}",
            camera_move=_AUTO_CAMERA_SEQUENCE[(shot_idx + offset) % len(_AUTO_CAMERA_SEQUENCE)],
            transition="crossfade" if (shot_idx + offset) > 0 else "cut",
            speaker_name=speaker_name,
            voice_preset=inferred_voice,
            dialogue=detected_dialogue,
        )
        apply_voice_bible_to_shot(shot, project.voice_bible, project.character_aliases)
        new_shots.append(shot)

    ep.shots[shot_idx : shot_idx + 1] = new_shots
    _save_project(project)
    return ep


@app.post("/api/episodes/{episode_id}/thumbnail", response_model=Episode)
def select_episode_thumbnail(episode_id: str, req: ThumbnailSelectRequest) -> Episode:
    """Pick any panel as the episode's YouTube 1280x720 thumbnail and regenerate it immediately."""
    project = _load_project()
    ep = _find_episode(project, episode_id)
    if not any(s.id == req.shot_id for s in ep.shots):
        raise HTTPException(status_code=404, detail="Shot not found in this episode")

    ep.thumbnail_shot_id = req.shot_id
    thumb_path = RENDERS_DIR / f"episode_{ep.number:02d}_{ep.id[:6]}_thumb.jpg"
    generate_youtube_thumbnail(ep, PANELS_DIR, thumb_path)
    ep.last_thumb_path = str(thumb_path.resolve())
    ep.last_render_thumb_url = f"/media/renders/{thumb_path.name}?t={int(time.time())}"
    _save_project(project)
    return ep


@app.get("/api/episodes/{episode_id}/youtube-package")
def get_youtube_package(episode_id: str) -> dict[str, Any]:
    """Auto-generate YouTube title, SEO description with 00:00 chapters, and tags."""
    project = _load_project()
    ep = _find_episode(project, episode_id)
    return generate_youtube_package(project.title, ep)


@app.post("/api/episodes/{episode_id}/render-shorts")
def render_episode_shorts(episode_id: str, req: ShortsRenderRequest) -> dict[str, Any]:
    """Render a 9:16 vertical YouTube Shorts hook from the episode's key panels."""
    project = _load_project()
    ep = _find_episode(project, episode_id)
    if not ep.shots:
        raise HTTPException(status_code=400, detail="Add at least one panel first.")

    started = time.time()
    job_work = WORK_DIR / f"shorts_{uuid.uuid4().hex[:8]}"
    try:
        shorts_mp4 = render_shorts_hook(
            episode=ep,
            panels_dir=PANELS_DIR,
            bgm_dir=BGM_DIR,
            work_dir=job_work,
            output_dir=RENDERS_DIR,
            max_panels=req.max_panels,
            burn_captions=req.burn_captions,
            voice_bible=project.voice_bible,
            character_aliases=project.character_aliases,
            custom_voice_anchors=project.custom_voice_anchors,
        )
    finally:
        shutil.rmtree(job_work, ignore_errors=True)

    shorts_url = f"/media/renders/{shorts_mp4.name}"
    ep.last_shorts_video_url = shorts_url
    ep.last_shorts_path = str(shorts_mp4.resolve())
    _save_project(project)

    return {
        "video_url": shorts_url,
        "download_url": f"/api/episodes/{ep.id}/download-shorts",
        "elapsed_sec": round(max(0.0, time.time() - started), 1),
        "episode": ep,
    }


@app.get("/api/episodes/{episode_id}/download-shorts")
def download_episode_shorts(episode_id: str) -> FileResponse:
    """Download the generated 9:16 YouTube Shorts MP4."""
    project = _load_project()
    ep = _find_episode(project, episode_id)
    if not ep.last_shorts_path:
        raise HTTPException(status_code=404, detail="No Shorts video rendered yet.")
    shorts_path = Path(ep.last_shorts_path)
    if not shorts_path.exists():
        raise HTTPException(status_code=404, detail="Shorts file not found.")
    return FileResponse(
        path=str(shorts_path),
        media_type="video/mp4",
        filename=shorts_path.name,
        content_disposition_type="attachment",
    )


@app.post("/api/episodes/{episode_id}/youtube")
def deploy_to_youtube(episode_id: str, req: YouTubeDeployRequest) -> dict[str, Any]:
    project = _load_project()
    ep = _find_episode(project, episode_id)
    try:
        if req.mode == "direct_upload":
            return upload_to_youtube_direct(ep, req, BACKEND_ROOT)
        return export_youtube_bundle(ep, req, EXPORTS_DIR)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"YouTube deploy error: {exc}") from exc
