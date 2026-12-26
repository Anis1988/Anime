from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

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

let observations = (request.results ?? []).sorted { a, b in
    // Top-to-bottom reading order (Vision Y is bottom-up), then left-to-right
    let ay = a.boundingBox.midY
    let by = b.boundingBox.midY
    if abs(ay - by) > 0.04 { return ay > by }
    return a.boundingBox.minX < b.boundingBox.minX
}

for obs in observations {
    if let top = obs.topCandidates(1).first, top.confidence >= 0.45 {
        print(top.string)
    }
}
"""

_VISION_BIN_PATH = Path(tempfile.gettempdir()) / "aniforge_vision_ocr_v1"
_VISION_COMPILE_ATTEMPTED = False
_ALLOWED_SHORT_WORDS = {
    "i", "a", "no", "oh", "ah", "ok", "go", "so", "to", "do", "in", "on", "at",
    "it", "is", "be", "me", "we", "he", "my", "up", "of", "or", "if", "by",
    "hm", "mm", "sh", "ha", "hi", "eh", "uh", "um",
}


def _get_vision_binary() -> Path | None:
    """Compile the tiny macOS Apple Vision helper once so OCR runs in ~0.1s per panel."""
    global _VISION_COMPILE_ATTEMPTED
    if _VISION_BIN_PATH.exists():
        return _VISION_BIN_PATH
    if _VISION_COMPILE_ATTEMPTED:
        return None
    _VISION_COMPILE_ATTEMPTED = True

    if not shutil.which("swiftc"):
        return None

    src_path = Path(tempfile.gettempdir()) / "aniforge_vision_ocr_v1.swift"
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


def _clean_comic_ocr_text(raw: str) -> str:
    """Merge multi-line speech-bubble text into clean spoken dialogue."""
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    cleaned_lines: list[str] = []
    for line in lines:
        alnum = re.sub(r"[^A-Za-z0-9]", "", line)
        if len(alnum) < 2:
            continue
        lower = line.lower()
        if any(skip in lower for skip in ("www.", "http", "david revoy", "cc-by")):
            continue
        words = [w for w in line.split() if _is_valid_ocr_word(w)]
        if words:
            cleaned_lines.append(" ".join(words))

    merged = " ".join(cleaned_lines)
    merged = re.sub(r"\s+", " ", merged).strip()
    return merged


def _extract_with_tesseract_tsv(image_path: Path) -> str:
    """Run Tesseract with TSV word-level confidence filtering to reject artwork noise."""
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

        lines: dict[tuple[int, int, int], list[tuple[float, str]]] = {}
        for row in res.stdout.splitlines()[1:]:
            cols = row.split("\t")
            if len(cols) < 12:
                continue
            try:
                conf = float(cols[10])
                key = (int(cols[2]), int(cols[3]), int(cols[4]))
            except ValueError:
                continue
            word = cols[11].strip()
            if not word or conf < 60 or not _is_valid_ocr_word(word):
                continue
            lines.setdefault(key, []).append((conf, word))

        kept_lines: list[str] = []
        for key in sorted(lines.keys()):
            items = lines[key]
            avg_conf = sum(c for c, _ in items) / len(items)
            line_text = " ".join(w for _, w in items)
            lower = line_text.lower()
            if any(skip in lower for skip in ("www.", "http", "david revoy", "cc-by")):
                continue
            if avg_conf >= 72 or (len(items) >= 2 and avg_conf >= 65):
                kept_lines.append(line_text)

        return re.sub(r"\s+", " ", " ".join(kept_lines)).strip()
    except Exception:
        return ""


def extract_panel_dialogue(image_path: Path) -> str:
    """
    Extract speech-bubble dialogue from a comic/manhwa panel image.
    Uses a cached macOS Apple Vision neural OCR binary when available (best accuracy
    on hand-lettered comic fonts), falling back to confidence-filtered Tesseract TSV OCR.
    """
    if not image_path.exists():
        return ""

    # Primary: compiled macOS Apple Vision OCR helper
    vision_bin = _get_vision_binary()
    if vision_bin is not None:
        try:
            res = subprocess.run(
                [str(vision_bin), str(image_path)],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                return _clean_comic_ocr_text(res.stdout)
        except Exception:
            pass

    # Fallback: confidence-filtered Tesseract TSV OCR
    return _extract_with_tesseract_tsv(image_path)
