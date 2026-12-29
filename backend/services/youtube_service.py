from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from models import Episode, YouTubeDeployRequest
from services.anime_renderer import apply_2d_anime_style

YOUTUBE_SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def generate_youtube_thumbnail(
    episode: Episode,
    panels_dir: Path,
    output_path: Path,
) -> Path:
    """
    Create a high-contrast 1280x720 YouTube anime thumbnail from the episode's
    selected thumbnail_shot_id (or hero first panel) with 2D anime styling.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    w, h = 1280, 720

    hero_shot = None
    if episode.shots:
        if episode.thumbnail_shot_id:
            hero_shot = next(
                (s for s in episode.shots if s.id == episode.thumbnail_shot_id),
                None,
            )
        if hero_shot is None:
            hero_shot = episode.shots[0]

    if hero_shot is not None:
        hero_path = panels_dir / hero_shot.image_filename
        img = cv2.imread(str(hero_path))
    else:
        img = None

    if img is None:
        canvas = np.full((h, w, 3), (22, 26, 36), dtype=np.uint8)
    else:
        styled = apply_2d_anime_style(img, episode.anime_style)
        ih, iw = styled.shape[:2]
        scale = max(w / iw, h / ih)
        nw, nh = int(iw * scale), int(ih * scale)
        resized = cv2.resize(styled, (nw, nh), interpolation=cv2.INTER_LANCZOS4)
        x0 = (nw - w) // 2
        y0 = (nh - h) // 2
        canvas = resized[y0 : y0 + h, x0 : x0 + w]

    # Bottom gradient scrim for readable YouTube thumbnail title
    gradient = np.linspace(0.0, 0.82, h // 2).reshape(-1, 1, 1)
    canvas[h // 2 :, :, :] = (
        canvas[h // 2 :, :, :].astype(np.float32) * (1.0 - gradient)
    ).astype(np.uint8)

    rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)
    pil_img = Image.fromarray(rgb)
    draw = ImageDraw.Draw(pil_img)

    try:
        badge_font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 34)
        title_font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 66)
    except OSError:
        badge_font = ImageFont.load_default()
        title_font = ImageFont.load_default()

    # Episode vermilion badge
    badge_text = f"EPISODE {episode.number:02d}"
    draw.rounded_rectangle([(56, 48), (310, 112)], radius=10, fill=(232, 74, 60))
    draw.text((80, 62), badge_text, fill=(255, 255, 255), font=badge_font)

    # Bold outlined episode title
    title = episode.title.strip() or f"Episode {episode.number}"
    if len(title) > 34:
        title = title[:31] + "..."
    tx, ty = 56, h - 135
    for dx in (-3, 0, 3):
        for dy in (-3, 0, 3):
            if dx != 0 or dy != 0:
                draw.text((tx + dx, ty + dy), title, fill=(10, 10, 14), font=title_font)
    draw.text((tx, ty), title, fill=(248, 246, 240), font=title_font)

    pil_img.save(str(output_path), format="JPEG", quality=93)
    return output_path


def export_youtube_bundle(
    episode: Episode,
    req: YouTubeDeployRequest,
    exports_dir: Path,
) -> dict[str, Any]:
    """
    Package MP4 + 1280x720 thumbnail + SRT captions + metadata JSON into a
    ready-to-upload YouTube Studio folder.
    """
    if not episode.last_render_path or not Path(episode.last_render_path).exists():
        raise ValueError("Render the episode before exporting to YouTube.")

    bundle_dir = exports_dir / f"youtube_ep_{episode.number:02d}_{episode.id[:6]}"
    bundle_dir.mkdir(parents=True, exist_ok=True)

    video_src = Path(episode.last_render_path)
    video_dst = bundle_dir / video_src.name
    shutil.copy2(video_src, video_dst)

    thumb_dst = None
    if episode.last_thumb_path and Path(episode.last_thumb_path).exists():
        thumb_src = Path(episode.last_thumb_path)
        thumb_dst = bundle_dir / thumb_src.name
        shutil.copy2(thumb_src, thumb_dst)

    srt_dst = None
    if episode.last_srt_path and Path(episode.last_srt_path).exists():
        srt_src = Path(episode.last_srt_path)
        srt_dst = bundle_dir / srt_src.name
        shutil.copy2(srt_src, srt_dst)

    metadata = {
        "title": req.title,
        "description": req.description,
        "tags": req.tags,
        "category_id": req.category_id,
        "privacy_status": req.privacy_status,
        "video_file": video_dst.name,
        "thumbnail_file": thumb_dst.name if thumb_dst else None,
        "subtitles_file": srt_dst.name if srt_dst else None,
    }
    meta_path = bundle_dir / "youtube_metadata.json"
    meta_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    return {
        "status": "bundled",
        "bundle_path": str(bundle_dir.resolve()),
        "files": [p.name for p in sorted(bundle_dir.iterdir())],
    }


def upload_to_youtube_direct(
    episode: Episode,
    req: YouTubeDeployRequest,
    backend_root: Path,
) -> dict[str, Any]:
    """
    Upload the rendered episode directly to YouTube via YouTube Data API v3
    using local OAuth 2.0 credentials (backend/client_secrets.json).
    """
    if not episode.last_render_path or not Path(episode.last_render_path).exists():
        raise ValueError("Render the episode before uploading to YouTube.")

    client_secrets = backend_root / "client_secrets.json"
    token_file = backend_root / "youtube_token.json"

    if not client_secrets.exists():
        raise FileNotFoundError(
            "Missing backend/client_secrets.json. Follow README.md Option A to add your "
            "Google Cloud YouTube Data API v3 OAuth Desktop credentials, or use Export Bundle."
        )

    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    creds = None
    if token_file.exists():
        creds = Credentials.from_authorized_user_file(str(token_file), YOUTUBE_SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(str(client_secrets), YOUTUBE_SCOPES)
            creds = flow.run_local_server(port=0)
        token_file.write_text(creds.to_json(), encoding="utf-8")

    youtube = build("youtube", "v3", credentials=creds)

    body = {
        "snippet": {
            "title": req.title[:100],
            "description": req.description[:5000],
            "tags": req.tags,
            "categoryId": req.category_id,
        },
        "status": {
            "privacyStatus": req.privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(
        str(episode.last_render_path),
        mimetype="video/mp4",
        resumable=True,
        chunksize=8 * 1024 * 1024,
    )
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        _, response = request.next_chunk()

    video_id = response["id"]

    # Attach generated 1280x720 thumbnail if available
    if episode.last_thumb_path and Path(episode.last_thumb_path).exists():
        try:
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(episode.last_thumb_path), mimetype="image/jpeg"),
            ).execute()
        except Exception:
            # Custom thumbnails require a verified YouTube channel; don't fail the upload
            pass

    return {
        "status": "uploaded",
        "video_id": video_id,
        "youtube_url": f"https://www.youtube.com/watch?v={video_id}",
        "privacy_status": req.privacy_status,
    }


def generate_youtube_package(series_title: str, episode: Episode) -> dict[str, Any]:
    """
    Auto-generate a ready-to-publish YouTube title, SEO description with
    00:00 chapter timestamps, and relevant tags based on the episode's panels.
    """
    style_labels = {
        "shonen_vibrant": "Shonen 2D Anime",
        "dark_seinen": "Dark Seinen Anime",
        "ghibli_warm": "Warm 2D Anime",
        "cyberpunk_neon": "Cyberpunk Anime",
        "original": "Manhwa Motion Comic",
    }
    style_tag = style_labels.get(episode.anime_style, "2D Anime")

    cursor = 0.0
    chapter_lines: list[str] = ["00:00 Opening"]
    speakers: list[str] = []
    explicit_markers = sum(1 for s in episode.shots if s.chapter_marker.strip())

    for idx, shot in enumerate(episode.shots):
        sp = shot.speaker_name.strip()
        if sp and sp not in speakers:
            speakers.append(sp)
        marker = shot.chapter_marker.strip()
        mins, secs = divmod(int(cursor), 60)
        stamp = f"{mins:02d}:{secs:02d}"
        if marker:
            if idx == 0:
                chapter_lines[0] = f"00:00 {marker}"
            else:
                chapter_lines.append(f"{stamp} {marker}")
        elif explicit_markers == 0 and idx > 0 and len(episode.shots) >= 4:
            step = max(2, len(episode.shots) // 4)
            if idx % step == 0:
                label = f"{sp}'s Moment" if sp else f"Scene {len(chapter_lines) + 1}"
                chapter_lines.append(f"{stamp} {label}")

        word_count = len(shot.dialogue.split())
        est_voice = (word_count / 2.6) if word_count > 0 else 0.0
        cursor += max(shot.duration_sec, est_voice + shot.pause_after_sec + 0.35)

    ep_title = episode.title.strip() or f"Episode {episode.number}"
    clean_series = series_title.strip() or "Manhwa Adaptation"
    title = f"{clean_series} — {ep_title} [{style_tag}]"[:100]

    chapters_block = "\n".join(chapter_lines)
    cast_line = f"\nFeaturing: {', '.join(speakers[:6])}\n" if speakers else "\n"
    description = (
        f"Watch {ep_title} of {clean_series}, adapted into {style_tag} with full voice acting, "
        f"dynamic anime camera work, and broadcast-mastered audio.\n"
        f"{cast_line}"
        f"\nChapters:\n{chapters_block}\n\n"
        f"Produced with AniForge Studio.\n"
        f"#anime #manhwa #webtoon #2danimation #motioncomic"
    )

    tags = [
        "anime",
        "manhwa",
        "webtoon",
        "2d animation",
        "motion comic",
        style_tag.lower(),
        f"episode {episode.number}",
        clean_series.lower(),
    ]
    for sp in speakers[:4]:
        tags.append(sp.lower())
    dedup_tags: list[str] = []
    for t in tags:
        if t and t not in dedup_tags:
            dedup_tags.append(t)

    return {
        "title": title,
        "description": description,
        "tags": dedup_tags,
        "chapters": chapters_block,
        "estimated_duration_sec": round(cursor, 1),
    }
