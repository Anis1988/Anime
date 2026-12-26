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
    hero panel with the selected 2D anime style and crisp episode typography.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    w, h = 1280, 720

    if episode.shots:
        hero_path = panels_dir / episode.shots[0].image_filename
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
