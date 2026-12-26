# AniForge Studio — Complete Feature Guide

This guide documents every feature inside **AniForge Studio** so you can go from raw vertical manhwa chapters to finished 2D-styled anime episodes published on YouTube.

---

## 1. Series & 12-Episode Season Manager

- **Multi-Episode Workspace:** Organize your adaptation into a full **12-episode season** (or fewer—add, rename, and switch between episodes from the top studio bar).
- **Episode Runtime Targets:** Built to scale from **60-second YouTube Shorts** (9:16) to **20–25 minute full episodes** (16:9). The timeline continuously calculates total episode runtime from your shots and dialogue tracks.
- **Persistent Local Storage:** Every episode's shot list, dialogue, character casting, camera moves, VFX, and render history are saved locally in `backend/storage/projects.json` so you never lose progress.

---

## 2. Manhwa & Comic Ingestion, Auto-Panel Slicer & Speech-Bubble OCR

- **Multi-Format Upload:** Upload individual comic panels (`.png`, `.jpg`, `.jpeg`, `.webp`), tall vertical webtoon/manhwa chapter strips, or standard A4 multi-panel comic pages.
- **2D Automatic Gutter Detection:** When **Auto-slice comic pages & strips** is enabled, the OpenCV panel slicer trims outer margins and scans for uniform horizontal row gutters and vertical column gutters, automatically slicing both tall webtoon strips and multi-panel A4 pages into individual anime shots.
- **Automatic Speech-Bubble OCR:** When **Auto-read speech bubbles (OCR)** is enabled on upload, AniForge Studio reads speech-bubble dialogue directly into each shot's `Dialogue / narration` box using macOS Apple Vision neural OCR (with automatic Tesseract CLI fallback). You can also click **Read bubble** inside the Shot Director on any existing shot to re-scan its text on demand.
- **Smart Noise Filtering:** Automatically skips tiny divider strips, page credits, URLs, and blank margins so your panel bin and dialogue boxes stay clean.
- **Storyboard Reordering:** Reorder shots (`Move Up` / `Move Down`), duplicate key panels for reaction beats, or delete unwanted frames right from the left Panel Bin.

---

## 3. 2D Anime Cel-Shading & Color Grading Engine

Transform static manhwa art into a cohesive 2D anime look before rendering:

| Style Preset | Visual Treatment | Best For |
| :--- | :--- | :--- |
| **`shonen_vibrant`** | Bilateral cel-shading + crisp dark ink outlines + boosted saturation & contrast | Action, fantasy, battle manhwa |
| **`dark_seinen`** | High-contrast ink edges + cool shadow grading + subtle desaturated mids | Thriller, horror, dungeon/hunter series |
| **`ghibli_warm`** | Soft watercolor-like bilateral smoothing + warm golden highlights | Slice-of-life, romance, adventure |
| **`cyberpunk_neon`** | Deep indigo shadows + cyan/magenta highlight push + sharp cel lines | Sci-fi, murim-tech, futuristic settings |
| **`original`** | Clean upscaling & framing with no color alteration | Preserving original artist coloring |

- **24fps Anime Cadence ("On-Twos" Option):** Render at classic **24fps** cinematic anime timing (with optional stylized 12fps/24fps motion feel) or smooth **30fps** for YouTube.

---

## 4. 2D Camera Choreography & Transitions

Bring every panel to life with keyframed FFmpeg `zoompan` camera motion:

- **`push_in`** — Slow dramatic zoom toward the focal point (great for dialogue & reveals).
- **`pull_out`** — Smooth zoom out to establish the full scene or environment.
- **`pan_left` / `pan_right`** — Horizontal camera sweep across wide action panels.
- **`vertical_reveal`** — Top-to-bottom or bottom-to-top character/architecture reveal (ideal for tall manhwa frames).
- **`action_shake`** — High-energy micro-shake for impacts, explosions, and combat hits.
- **`dramatic_zoom`** — Fast punch-in zoom for cliffhangers and shock reactions.
- **`static`** — Locked camera for calm emotional beats.

### Shot Transitions
- **`cut`** — Instant anime hard cut.
- **`crossfade`** — Smooth 0.35s dissolve between scenes.
- **`flash_white`** — Classic anime white impact flash transition.
- **`dip_to_black`** — Dramatic fade through black for scene or act breaks.

---

## 5. Anime VFX Overlays

Add stylized 2D animation accents per shot:
- **Speed Lines (`speed_lines`):** Radial anime action lines around the frame edges for high-intensity moments.
- **Impact Flash (`impact_flash`):** Brief white-frame pulse at shot entry for punches, sword clashes, or plot twists.
- **Dramatic Vignette (`vignette`):** Soft dark framing to focus viewer attention on character expressions.
- **Letterbox Cinema (`letterbox`):** Subtle widescreen bars for flashback or cinematic monologue scenes.

---

## 6. Multi-Character Voice Acting & Auto-Subtitles

- **Built-In Character Voice Cast:** Assign distinct neural voices per shot using `edge-tts` (free, zero API key required):
  - **Narrator** (Calm, deep storytelling voice)
  - **Protagonist (Male)** (Energetic lead)
  - **Female Lead** (Expressive, clear)
  - **Rival / Antagonist** (Low, intense)
  - **Mentor / Elder** (Warm, authoritative)
  - **Comic Relief / Sidekick** (Bright, fast-paced)
- **Offline Fallback:** If you're offline, the backend automatically falls back to local macOS `say` synthesis so renders never fail.
- **Auto-Duration Sync:** Each shot's duration automatically expands to fit the synthesized voice line plus your configured dramatic pause padding (`0.4s`–`2.0s`).
- **Voice Preview:** Click **Preview Voice** inside the Shot Inspector to audition a character's line before rendering the whole episode.
- **Dual Subtitle Pipeline:**
  - **Burned-In Anime Subtitles (`.ASS`):** Crisp white text with thick black outline and subtle drop shadow positioned in the lower third.
  - **YouTube Closed Captions (`.SRT`):** Automatically exported alongside every episode for YouTube accessibility and search indexing.

---

## 7. Background Music (BGM) & Loudness Mastering

- **BGM Track Upload:** Attach an `.mp3` or `.wav` soundtrack to any episode (automatically looped to match episode length).
- **Auto-Ducking:** Background music automatically lowers in volume whenever characters speak, keeping dialogue crisp.
- **YouTube Loudness Standard:** Final audio is mastered to **`-14 LUFS`** stereo AAC (`192 kbps`), preventing YouTube from unexpectedly crushing or normalizing your mix.

---

## 8. Live 2D Studio Preview Canvas

- **Real-Time Preview:** Preview your camera motion, 2D style color grading, VFX overlays, and animated subtitles directly in the browser before kicking off an FFmpeg render.
- **Aspect Ratio Switcher:** Toggle instantaneously between **16:9 YouTube Episode (`1920x1080` / `4K`)** and **9:16 YouTube Shorts (`1080x1920`)**.
- **Storyboard Playback:** Play through your sequence shot by shot with live timecode readout.

---

## 9. YouTube Deployment & Metadata Packager

Built specifically so every episode is ready for YouTube the moment rendering finishes:

- **Auto-Generated 1280×720 Anime Thumbnail:** Selects your chosen hero panel, applies your 2D anime grade, and renders a bold high-contrast episode title & badge overlay.
- **Automatic YouTube Chapters:** Converts labeled scenes/acts into YouTube `00:00` chapter timestamps inside the video description.
- **Direct YouTube Data API v3 Upload:**
  - Configure **Title**, **Description**, **Tags**, **Category** (`Film & Animation`), and **Privacy** (`Private`, `Unlisted`, or `Public`).
  - Uploads the mastered MP4 and automatically sets the generated custom thumbnail.
- **Offline Export Bundle:** If YouTube OAuth isn't connected yet, exports a clean folder containing the MP4, JPG thumbnail, SRT captions, and `youtube_metadata.json` for manual drag-and-drop into YouTube Studio.

---

## 10. Recommended Workflow for a 12-Episode Series

1. **Create your episodes** (`Episode 1` through `Episode 12`) in the top bar.
2. **Upload 2–4 manhwa chapters per episode** with **Auto-Slice Vertical Strips** enabled.
3. **Choose your global 2D Anime Style** (e.g., `Shonen Vibrant` or `Dark Seinen`) and upload a royalty-free BGM track.
4. **Direct each shot:** Pick a camera move, add character dialogue + speaker voice, and mark major scene breaks as **Chapter Markers** for YouTube timestamps.
5. **Render Episode** to generate the mastered 1080p/4K MP4, `.SRT` captions, and `1280x720` thumbnail.
6. **Deploy to YouTube** as `Unlisted` or `Private` first to review on YouTube Studio, then flip to `Public`.
