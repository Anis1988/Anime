from __future__ import annotations

from pathlib import Path
import uuid
import cv2
import numpy as np


def slice_manhwa_strip(
    source_path: Path,
    output_dir: Path,
    auto_slice: bool = True,
    min_panel_height: int = 220,
    gutter_std_threshold: float = 8.5,
    min_gutter_height: int = 18,
) -> list[Path]:
    """
    Slice a tall vertical webtoon/manhwa strip into individual scene panels
    by detecting low-variance horizontal gutters (white, black, or solid color).
    If auto_slice is False or the image isn't tall enough, saves a clean single panel.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    img = cv2.imread(str(source_path))
    if img is None:
        raise ValueError(f"Could not decode image: {source_path.name}")

    height, width = img.shape[:2]

    # Only slice when auto_slice is requested and the image is a tall strip
    if not auto_slice or height < int(width * 1.45):
        out_path = output_dir / f"panel_{uuid.uuid4().hex[:10]}.png"
        cv2.imwrite(str(out_path), img)
        return [out_path]

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    row_std = np.std(gray, axis=1)
    is_gutter = row_std < gutter_std_threshold

    # Identify contiguous non-gutter vertical spans
    segments: list[tuple[int, int]] = []
    in_panel = False
    start_y = 0
    gutter_run = 0

    for y in range(height):
        if not is_gutter[y]:
            if not in_panel:
                start_y = y
                in_panel = True
            gutter_run = 0
        else:
            if in_panel:
                gutter_run += 1
                if gutter_run >= min_gutter_height:
                    end_y = y - gutter_run + 1
                    if end_y - start_y >= min_panel_height:
                        segments.append((start_y, end_y))
                    in_panel = False
                    gutter_run = 0

    if in_panel and (height - start_y) >= min_panel_height:
        segments.append((start_y, height))

    # Fallback: if no clean gutters were detected on a very tall strip, split into overlapping chunks
    if not segments:
        chunk_h = max(int(width * 0.9), 720)
        y = 0
        while y < height:
            end_y = min(y + chunk_h, height)
            if end_y - y >= min_panel_height:
                segments.append((y, end_y))
            y += chunk_h

    saved_paths: list[Path] = []
    for idx, (y0, y1) in enumerate(segments):
        crop = img[y0:y1, 0:width]
        # Trim solid left/right margins if present
        crop_gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        col_std = np.std(crop_gray, axis=0)
        non_empty_cols = np.where(col_std >= gutter_std_threshold)[0]
        if len(non_empty_cols) > 40:
            x0, x1 = int(non_empty_cols[0]), int(non_empty_cols[-1]) + 1
            crop = crop[:, x0:x1]

        out_path = output_dir / f"panel_{idx + 1:03d}_{uuid.uuid4().hex[:8]}.png"
        cv2.imwrite(str(out_path), crop)
        saved_paths.append(out_path)

    return saved_paths
