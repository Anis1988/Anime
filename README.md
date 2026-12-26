# AniForge Studio — Manhwa-to-2D-Anime Production & YouTube Studio

A local-first **2D Anime & Motion-Comic Studio** with an ultra-simple **one-click default view**: drop 1 or more manhwa/comic pictures and automatically generate **one high-quality 1080p/4K video with voice acting, ambient soundtrack, and synced subtitles**. Switch to **Tune & Direct** anytime to customize individual character voices, dialogue, 2D anime cel-shading styles, camera moves, custom BGM, or one-click YouTube deployment.

> Looking for a complete breakdown of every feature, style preset, camera move, and YouTube option? See **[GUIDE.md](./GUIDE.md)**.

---

## How It Works

AniForge Studio runs a 5-stage local production pipeline combining a **React + TypeScript + Tailwind** director's studio with a **Python FastAPI + OpenCV + FFmpeg + Edge-TTS** rendering engine:

```text
Manhwa Strips / Panels
        │
        ▼
1. Auto-Panel Slicer (OpenCV 2D Gutter Detection)
   Detects horizontal and vertical gutters in both tall webtoon strips and standard A4
   multi-panel comic pages, slicing them into clean individual scene panels.
        │
        ▼
2. Automatic Speech-Bubble OCR & Cel-Shading Engine (Apple Vision / Tesseract + OpenCV)
   Automatically reads comic speech bubbles into each shot's dialogue field on upload
   (or on demand via "Read bubble"), then applies bilateral cel-shading, crisp ink line-art,
   anime color palettes, and VFX overlays (speed lines, impact flashes, vignette).
        │
        ▼
3. Multi-Character Voice & Subtitle Engine (Edge-TTS + macOS fallback)
   Synthesizes distinct character voices per shot, auto-fits shot duration to dialogue
   + dramatic pauses, and generates synced .SRT (YouTube CC) and burned-in anime subtitles.
        │
        ▼
4. 2D Motion & Episode Composer (FFmpeg)
   Animates every shot with keyframed camera moves (push-in, dramatic zoom, pan, whip pan,
   action shake, vertical reveal), 24fps anime cadence, transitions, and BGM auto-ducking,
   stitching shots into YouTube-spec 1080p/4K H.264 MP4 episodes (-14 LUFS loudness).
        │
        ▼
5. YouTube Deployment & Metadata Packager (YouTube Data API v3)
   Auto-generates an anime thumbnail (1280x720), chapter timestamps, SEO title/description/tags,
   and uploads directly to your YouTube channel—or exports a ready-to-upload bundle.
```

---

## Architecture

| Layer | Tech Stack | Role |
| :--- | :--- | :--- |
| **Frontend Studio** | React 18, TypeScript, Vite, Tailwind CSS, Lucide Icons | Episode manager (up to 12 episodes), panel bin, live 2D anime preview canvas, shot/voice director, timeline, YouTube deploy modal |
| **Backend API** | Python 3.10+, FastAPI, Uvicorn, Pydantic | Project & episode state, panel slicing API, TTS voice synthesis, async FFmpeg rendering jobs, YouTube OAuth upload |
| **2D Visual & Video Engine** | OpenCV, Pillow, NumPy, FFmpeg | Gutter detection, cel-shading & ink line-art filter, camera motion (`zoompan`), speed-line VFX, 24fps/30fps MP4 mastering |
| **Voice & Subtitles** | `edge-tts` (neural voices) + local `say` fallback | Multi-character dialogue tracks, automatic timing sync, `.SRT` and `.ASS` subtitle generation |
| **YouTube Integration** | Google API Python Client (`youtube` v3) | Direct OAuth 2.0 video upload, custom thumbnail upload, auto-chapters, privacy controls |

---

## Prerequisites

- **macOS or Linux** (Windows works via WSL or running backend/frontend commands manually)
- **Python 3.10+**
- **Node.js 18+** & `npm`
- **FFmpeg** installed on your PATH:
  ```bash
  # macOS (Homebrew)
  brew install ffmpeg

  # Ubuntu / Debian
  sudo apt update && sudo apt install -y ffmpeg
  ```

---

## Quick Start

1. **Clone the repository:**
   ```bash
   gh repo clone Anis1988/Anime
   cd Anime
   ```

2. **Launch both Backend & Frontend with one command:**
   ```bash
   chmod +x start.sh
   ./start.sh
   ```
   - Frontend Studio opens at **http://localhost:5175**
   - Backend API & Swagger docs run at **http://localhost:8005/docs**

### Manual Start (Optional)

```bash
# Terminal 1 — Backend
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host localhost --port 8005 --reload

# Terminal 2 — Frontend
cd frontend
npm install
npm run dev
```

---

## Deploying Episodes to YouTube

You have two ways to publish rendered episodes to YouTube:

### Option A: One-Click Direct Upload (YouTube Data API v3)
1. Open **Google Cloud Console** and create a project.
2. Enable **YouTube Data API v3**.
3. Under **APIs & Services → Credentials**, create an **OAuth 2.0 Client ID** (Application type: **Desktop app**).
4. Download the JSON file and save it as:
   ```text
   backend/client_secrets.json
   ```
5. In AniForge Studio, render your episode, click **Deploy to YouTube**, set your title, description, tags, and privacy (`private`, `unlisted`, or `public`), and click **Upload to YouTube**.
   - On the first upload, a browser window opens to authorize your channel and saves a local refresh token (`backend/youtube_token.json`).

### Option B: YouTube-Ready Export Bundle (Zero OAuth Setup)
Even without `client_secrets.json`, clicking **Export YouTube Bundle** generates a folder inside `backend/storage/exports/` containing:
- `episode_XX_1080p.mp4` (YouTube-optimized H.264, `yuv420p`, `-14 LUFS` AAC audio)
- `episode_XX_thumbnail.jpg` (1280×720 styled anime thumbnail)
- `episode_XX_subtitles.srt` (synced closed captions)
- `episode_XX_youtube_metadata.json` (ready-to-paste title, chapter timestamps, description, and tags)

---

## Project Structure

```text
Anime/
├── README.md                     # Overview & how the pipeline works
├── GUIDE.md                      # Complete feature-by-feature studio guide
├── start.sh                      # One-command macOS/Linux launcher
├── backend/
│   ├── main.py                   # FastAPI server & REST endpoints
│   ├── models.py                 # Pydantic schemas (Series, Episodes, Shots, Voices)
│   ├── requirements.txt          # Python dependencies
│   └── services/
│       ├── panel_slicer.py       # 2D auto-gutter detection for webtoon strips & A4 comic pages
│       ├── ocr_engine.py         # Automatic speech-bubble OCR (Apple Vision + Tesseract fallback)
│       ├── voice_engine.py       # Multi-character neural TTS + SRT/ASS subtitle builder
│       ├── anime_renderer.py     # 2D cel-shading filter, camera motion & FFmpeg composer
│       └── youtube_service.py    # Thumbnail generator, metadata packager & YouTube API uploader
└── frontend/
    ├── index.html
    ├── package.json
    └── src/
        ├── App.tsx               # Main 2D Anime Studio workspace
        ├── api.ts                # Typed REST client
        ├── types.ts              # Shared TypeScript interfaces
        └── components/
            ├── PanelBin.tsx      # Chapter upload, auto-slice & shot reordering
            ├── AnimeStage.tsx    # Live 16:9 / 9:16 2D motion & cel-filter preview
            ├── ShotInspector.tsx # Camera move, VFX, timing & character dialogue editor
            └── YouTubeModal.tsx  # Direct YouTube upload & export bundle modal
```

---

## Note on Copyright & YouTube Policies

If you publish publicly to YouTube, make sure you own the rights to the artwork/manhwa or have permission from the creator, or use original/licensed comic panels and royalty-free BGM to avoid Content ID claims.
