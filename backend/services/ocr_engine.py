from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import cv2
import numpy as np

_SWIFT_VISION_SCRIPT = r"""
import Foundation
import Vision
import AppKit

guard CommandLine.arguments.count > 1 else { exit(1) }
let path = CommandLine.arguments[1]
guard let nsImage = NSImage(contentsOfFile: path),
      let cgImage = nsImage.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    exit(1)
}

let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.usesLanguageCorrection = true
request.recognitionLanguages = ["en-US"]

let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
try handler.perform([request])

let observations = request.results ?? []
for obs in observations {
    if let top = obs.topCandidates(1).first, top.confidence >= 0.45 {
        let bb = obs.boundingBox
        let dict: [String: Any] = [
            "text": top.string,
            "conf": Double(top.confidence),
            "x": Double(bb.minX),
            "y": Double(bb.minY),
            "w": Double(bb.width),
            "h": Double(bb.height)
        ]
        if let data = try? JSONSerialization.data(withJSONObject: dict),
           let line = String(data: data, encoding: .utf8) {
            print(line)
        }
    }
}
"""

_VISION_BIN_PATH = Path(tempfile.gettempdir()) / "aniforge_vision_ocr_v2"
_VISION_COMPILE_ATTEMPTED = False
_ALLOWED_SHORT_WORDS = {
    "i", "a", "no", "oh", "ah", "ok", "go", "so", "to", "do", "in", "on", "at",
    "it", "is", "be", "me", "we", "he", "my", "up", "of", "or", "if", "by",
    "hm", "mm", "sh", "ha", "hi", "eh", "uh", "um",
}

# Patterns for non-spoken scene/chapter banners and metadata headers
_BANNER_HEADER_RE = re.compile(
    r"^\s*(?:"
    r"chapter\s+\d+|"
    r"scene\s+\d+|"
    r"episode\s+\d+|"
    r"ep\.?\s*\d+|"
    r"act\s+[ivx\d]+|"
    r"part\s+\d+|"
    r"prologue\b|"
    r"epilogue\b|"
    r"to\s+be\s+continued\b|"
    r"the\s+end\b|"
    r"next\s+episode\b|"
    r"meanwhile\b|"
    r"later\s+that\s+(?:day|night)\b|"
    r"\d+\s+(?:years?|months?|days?|hours?)\s+(?:ago|later)\b"
    r")",
    re.IGNORECASE,
)
_INLINE_CHAPTER_SCENE_RE = re.compile(
    r"\b(?:CHAPTER|EPISODE|Chapter|Episode)\s+\d+\s*"
    r"(?:[—–\-:|]+\s*(?:SCENE|Scene)\s+\d+\s*)?"
    r"(?:[—–\-:|]\s*(?:[A-Z0-9'’\-]{2,}(?:\s+[A-Z0-9'’\-]{2,}){0,5}))?(?=\s|$)",
)
_INLINE_CHAPTER_SCENE_CASEI_RE = re.compile(
    r"^\s*(?:chapter|episode|scene)\s+\d+(?:\s*[—–\-:|]+\s*scene\s+\d+)?(?:\s*[—–\-:|]\s*[^\n.!?]{1,40})?\s*",
    re.IGNORECASE,
)


def _get_vision_binary() -> Path | None:
    """Compile the macOS Apple Vision helper (with bounding boxes) once."""
    global _VISION_COMPILE_ATTEMPTED
    if _VISION_BIN_PATH.exists():
        return _VISION_BIN_PATH
    if _VISION_COMPILE_ATTEMPTED:
        return None
    _VISION_COMPILE_ATTEMPTED = True

    if not shutil.which("swiftc"):
        return None

    src_path = Path(tempfile.gettempdir()) / "aniforge_vision_ocr_v2.swift"
    try:
        src_path.write_text(_SWIFT_VISION_SCRIPT, encoding="utf-8")
        res = subprocess.run(
            ["swiftc", "-O", str(src_path), "-o", str(_VISION_BIN_PATH)],
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        if res.returncode == 0 and _VISION_BIN_PATH.exists():
            return _VISION_BIN_PATH
    except Exception:
        pass
    finally:
        src_path.unlink(missing_ok=True)
    return None


def _is_valid_ocr_word(word: str) -> bool:
    letters = re.findall(r"[A-Za-z]", word)
    if not letters:
        return False
    clean_alpha = "".join(letters).lower()
    if len(clean_alpha) <= 2:
        return clean_alpha in _ALLOWED_SHORT_WORDS
    return True


def _is_non_dialogue_header(text: str) -> bool:
    t = text.strip()
    if not t:
        return True
    lower = t.lower()
    if any(skip in lower for skip in ("www.", "http", "david revoy", "cc-by")):
        return True
    if _BANNER_HEADER_RE.search(t):
        return True
    if re.search(r"\bchapter\b", lower) and re.search(r"\bscene\b", lower):
        return True
    return False


def strip_scene_headers_from_text(text: str) -> str:
    """Remove any Chapter/Scene/Episode title banners from dialogue text."""
    if not text:
        return ""
    cleaned = _INLINE_CHAPTER_SCENE_RE.sub("", text)
    if cleaned.strip() == text.strip():
        cleaned = _INLINE_CHAPTER_SCENE_CASEI_RE.sub("", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" —–-:|")
    return cleaned


def _is_speech_bubble_box(
    img_bgr: np.ndarray,
    x: float,
    y: float,
    w: float,
    h: float,
    text: str,
) -> bool:
    """
    Distinguish character speech bubbles (bright white/light oval balloons with dark ink)
    from dark narration caption boxes (dark navy/black rectangles with white text) and
    top title banners.
    Vision coordinates have y=0 at bottom and y=1 at top.
    """
    if _is_non_dialogue_header(text):
        return False

    img_h, img_w = img_bgr.shape[:2]
    # Convert Vision bottom-up coords to OpenCV top-down pixel coords
    top_norm = 1.0 - (y + h)
    bot_norm = 1.0 - y

    # Skip top-center title banners (e.g. "CHAPTER 1 — SCENE 1: THE LAST DOOR")
    cx = x + w * 0.5
    if top_norm < 0.12 and 0.22 < cx < 0.78:
        letters = [ch for ch in text if ch.isalpha()]
        if letters and (sum(1 for ch in letters if ch.isupper()) / len(letters)) > 0.85:
            return False

    pad_x = max(4, int(img_w * 0.008))
    pad_y = max(4, int(img_h * 0.008))
    x1 = max(0, int(x * img_w) - pad_x)
    x2 = min(img_w, int((x + w) * img_w) + pad_x)
    y1 = max(0, int(top_norm * img_h) - pad_y)
    y2 = min(img_h, int(bot_norm * img_h) + pad_y)

    if x2 <= x1 + 2 or y2 <= y1 + 2:
        return True

    roi = img_bgr[y1:y2, x1:x2]
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    # In any text box, the background occupies the majority of pixels (~65-80%).
    # Speech bubbles have bright backgrounds (median luminance >= 165).
    # Dark narration caption boxes (navy/charcoal/black with white text) have median < 145.
    median_luma = float(np.median(gray))
    if median_luma < 150.0:
        return False

    return True


def _group_boxes_into_bubbles(boxes: list[dict]) -> list[str]:
    """
    Cluster individual OCR text lines into separate speech bubbles by spatial proximity,
    then order bubbles in natural reading order (top-to-bottom, left-to-right).
    """
    if not boxes:
        return []

    # Sort lines top-to-bottom first
    sorted_boxes = sorted(boxes, key=lambda b: (-(b["y"] + b["h"] * 0.5), b["x"]))
    clusters: list[list[dict]] = []

    for box in sorted_boxes:
        bx1, bx2 = box["x"], box["x"] + box["w"]
        by1, by2 = box["y"], box["y"] + box["h"]
        placed = False
        for cluster in clusters:
            cx1 = min(item["x"] for item in cluster)
            cx2 = max(item["x"] + item["w"] for item in cluster)
            cy1 = min(item["y"] for item in cluster)
            cy2 = max(item["y"] + item["h"] for item in cluster)
            # Horizontal overlap or close proximity + close vertical spacing
            horiz_gap = max(0.0, max(bx1 - cx2, cx1 - bx2))
            vert_gap = max(0.0, max(by1 - cy2, cy1 - by2))
            if horiz_gap < 0.08 and vert_gap < 0.06:
                cluster.append(box)
                placed = True
                break
        if not placed:
            clusters.append([box])

    # Order clusters top-to-bottom (with slight tolerance), then left-to-right
    def _cluster_key(cl: list[dict]) -> tuple[float, float]:
        top_y = max(item["y"] + item["h"] for item in cl)
        left_x = min(item["x"] for item in cl)
        return (-round(top_y / 0.15) * 0.15, left_x)

    clusters.sort(key=_cluster_key)

    bubble_texts: list[str] = []
    for cl in clusters:
        cl.sort(key=lambda b: (-(b["y"] + b["h"] * 0.5), b["x"]))
        lines: list[str] = []
        for item in cl:
            raw_line = item["text"].strip()
            alnum = re.sub(r"[^A-Za-z0-9]", "", raw_line)
            if len(alnum) < 2:
                continue
            words = [w for w in raw_line.split() if _is_valid_ocr_word(w)]
            if words:
                lines.append(" ".join(words))
        merged = re.sub(r"\s+", " ", " ".join(lines)).strip()
        if merged and not _is_non_dialogue_header(merged):
            bubble_texts.append(merged)

    return bubble_texts


def _clean_comic_ocr_text(raw: str) -> str:
    """Fallback text cleaner when bounding boxes are unavailable."""
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    cleaned_lines: list[str] = []
    for line in lines:
        alnum = re.sub(r"[^A-Za-z0-9]", "", line)
        if len(alnum) < 2 or _is_non_dialogue_header(line):
            continue
        words = [w for w in line.split() if _is_valid_ocr_word(w)]
        if words:
            cleaned_lines.append(" ".join(words))

    merged = " ".join(cleaned_lines)
    return strip_scene_headers_from_text(re.sub(r"\s+", " ", merged).strip())


def _extract_with_tesseract_tsv(image_path: Path) -> str:
    """Run Tesseract with TSV word-level confidence + speech-bubble luminance filtering."""
    if not shutil.which("tesseract"):
        return ""
    try:
        res = subprocess.run(
            ["tesseract", str(image_path), "stdout", "--psm", "3", "-l", "eng", "tsv"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return ""

        img_bgr = cv2.imread(str(image_path))
        img_h, img_w = img_bgr.shape[:2] if img_bgr is not None else (1, 1)

        lines: dict[tuple[int, int, int], list[tuple[float, str, int, int, int, int]]] = {}
        for row in res.stdout.splitlines()[1:]:
            cols = row.split("\t")
            if len(cols) < 12:
                continue
            try:
                conf = float(cols[10])
                key = (int(cols[2]), int(cols[3]), int(cols[4]))
                lx, ly, lw, lh = int(cols[6]), int(cols[7]), int(cols[8]), int(cols[9])
            except ValueError:
                continue
            word = cols[11].strip()
            if not word or conf < 60 or not _is_valid_ocr_word(word):
                continue
            lines.setdefault(key, []).append((conf, word, lx, ly, lw, lh))

        boxes: list[dict] = []
        for key in sorted(lines.keys()):
            items = lines[key]
            avg_conf = sum(c for c, *_ in items) / len(items)
            if not (avg_conf >= 72 or (len(items) >= 2 and avg_conf >= 65)):
                continue
            line_text = " ".join(w for _, w, *_ in items)
            x1 = min(it[2] for it in items)
            y1 = min(it[3] for it in items)
            x2 = max(it[2] + it[4] for it in items)
            y2 = max(it[3] + it[5] for it in items)
            nx = x1 / max(img_w, 1)
            nw = max(1, x2 - x1) / max(img_w, 1)
            nh = max(1, y2 - y1) / max(img_h, 1)
            ny = 1.0 - (y2 / max(img_h, 1))
            if img_bgr is not None and not _is_speech_bubble_box(img_bgr, nx, ny, nw, nh, line_text):
                continue
            boxes.append({"text": line_text, "x": nx, "y": ny, "w": nw, "h": nh})

        bubbles = _group_boxes_into_bubbles(boxes)
        return strip_scene_headers_from_text(" ".join(bubbles)) if bubbles else ""
    except Exception:
        return ""


def extract_panel_dialogue(image_path: Path) -> str:
    """
    Extract ONLY character speech-bubble dialogue from a comic/manhwa panel image.
    Skips Chapter/Scene title banners and dark narration caption boxes so only
    actual characters' spoken speech bubbles are read aloud.
    """
    if not image_path.exists():
        return ""

    # Primary: compiled macOS Apple Vision OCR helper with bounding-box bubble filtering
    vision_bin = _get_vision_binary()
    if vision_bin is not None:
        try:
            res = subprocess.run(
                [str(vision_bin), str(image_path)],
                capture_output=True,
                text=True,
                timeout=12,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                img_bgr = cv2.imread(str(image_path))
                boxes: list[dict] = []
                for line in res.stdout.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    txt = str(obj.get("text", "")).strip()
                    if not txt:
                        continue
                    if img_bgr is not None and not _is_speech_bubble_box(
                        img_bgr,
                        float(obj.get("x", 0.0)),
                        float(obj.get("y", 0.0)),
                        float(obj.get("w", 0.0)),
                        float(obj.get("h", 0.0)),
                        txt,
                    ):
                        continue
                    boxes.append(obj)

                bubbles = _group_boxes_into_bubbles(boxes)
                if bubbles:
                    return strip_scene_headers_from_text(" ".join(bubbles))
                return ""
        except Exception:
            pass

    # Fallback: confidence-filtered Tesseract TSV OCR
    return _extract_with_tesseract_tsv(image_path)
