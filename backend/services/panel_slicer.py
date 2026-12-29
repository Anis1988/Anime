from __future__ import annotations

from pathlib import Path
import uuid
import cv2
import numpy as np


def _trim_solid_borders(img: np.ndarray, std_threshold: float = 8.5) -> np.ndarray:
    """Trim uniform white, black, or solid-color margins from all four sides."""
    if img.size == 0:
        return img
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    row_std = np.std(gray, axis=1)
    col_std = np.std(gray, axis=0)
    non_empty_rows = np.where(row_std >= std_threshold)[0]
    non_empty_cols = np.where(col_std >= std_threshold)[0]
    if len(non_empty_rows) > 40 and len(non_empty_cols) > 40:
        y0, y1 = int(non_empty_rows[0]), int(non_empty_rows[-1]) + 1
        x0, x1 = int(non_empty_cols[0]), int(non_empty_cols[-1]) + 1
        return img[y0:y1, x0:x1]
    return img


def _find_content_spans(
    axis_std: np.ndarray,
    std_threshold: float,
    min_gutter: int,
    min_span: int,
) -> list[tuple[int, int]]:
    """Find contiguous non-gutter spans along a 1D standard-deviation profile."""
    is_gutter = axis_std < std_threshold
    spans: list[tuple[int, int]] = []
    in_panel = False
    start = 0
    gutter_run = 0
    length = len(axis_std)

    for i in range(length):
        if not is_gutter[i]:
            if not in_panel:
                start = i
                in_panel = True
            gutter_run = 0
        else:
            if in_panel:
                gutter_run += 1
                if gutter_run >= min_gutter:
                    end = i - gutter_run + 1
                    if end - start >= min_span:
                        spans.append((start, end))
                    in_panel = False
                    gutter_run = 0

    if in_panel and (length - start) >= min_span:
        spans.append((start, length))

    return spans


def slice_manhwa_strip(
    source_path: Path,
    output_dir: Path,
    auto_slice: bool = True,
    min_panel_height: int = 220,
    gutter_std_threshold: float = 9.0,
    min_gutter_height: int = 16,
) -> list[Path]:
    """
    Slice both tall vertical webtoon/manhwa strips AND A4/multi-panel comic pages
    (like Pepper&Carrot, ratio ~1.41) into individual clean widescreen/portrait panels
    by detecting uniform horizontal and vertical gutters and trimming white margins.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    img = cv2.imread(str(source_path))
    if img is None:
        raise ValueError(f"Could not decode image: {source_path.name}")

    height, width = img.shape[:2]

    # Trigger gutter slicing for any portrait comic page or vertical webtoon strip (ratio >= 1.15)
    if not auto_slice or height < int(width * 1.15):
        trimmed = _trim_solid_borders(img, std_threshold=gutter_std_threshold)
        out_path = output_dir / f"panel_{uuid.uuid4().hex[:10]}.png"
        cv2.imwrite(str(out_path), trimmed)
        return [out_path]

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    row_std = np.std(gray, axis=1)
    row_spans = _find_content_spans(
        row_std,
        std_threshold=gutter_std_threshold,
        min_gutter=min_gutter_height,
        min_span=min_panel_height,
    )

    # Secondary pass: detect colored/gradient webtoon gutters via low vertical edge energy (Sobel)
    if len(row_spans) <= 1 and height > int(width * 1.4):
        sobel_x = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
        sobel_y = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
        edge_mag = np.sqrt(sobel_x**2 + sobel_y**2)
        row_edge_energy = np.mean(edge_mag, axis=1)
        edge_spans = _find_content_spans(
            row_edge_energy,
            std_threshold=6.5,
            min_gutter=max(min_gutter_height, 20),
            min_span=min_panel_height,
        )
        if len(edge_spans) > len(row_spans):
            row_spans = edge_spans

    # Fallback: if no gutters found on an extra-tall strip, split into clean vertical chunks
    if not row_spans:
        if height > int(width * 2.0):
            chunk_h = max(int(width * 0.9), 720)
            y = 0
            while y < height:
                end_y = min(y + chunk_h, height)
                if end_y - y >= min_panel_height:
                    row_spans.append((y, end_y))
                y += chunk_h
        else:
            row_spans = [(0, height)]

    saved_paths: list[Path] = []
    panel_counter = 0

    for y0, y1 in row_spans:
        row_crop = _trim_solid_borders(img[y0:y1, 0:width], std_threshold=gutter_std_threshold)
        rh, rw = row_crop.shape[:2]
        if rh < min_panel_height or rw < 160:
            continue

        # Check if this row contains side-by-side comic panels separated by a clean vertical gutter
        row_gray = cv2.cvtColor(row_crop, cv2.COLOR_BGR2GRAY)
        col_std = np.std(row_gray, axis=0)
        col_spans = _find_content_spans(
            col_std,
            std_threshold=gutter_std_threshold,
            min_gutter=max(14, int(rw * 0.012)),
            min_span=max(200, int(rw * 0.22)),
        )

        sub_crops = (
            [row_crop[:, x0:x1] for x0, x1 in col_spans]
            if len(col_spans) > 1
            else [row_crop]
        )

        for sub in sub_crops:
            clean = _trim_solid_borders(sub, std_threshold=gutter_std_threshold)
            ch, cw = clean.shape[:2]
            if ch < 140 or cw < 140:
                continue
            panel_counter += 1
            out_path = output_dir / f"panel_{panel_counter:03d}_{uuid.uuid4().hex[:8]}.png"
            cv2.imwrite(str(out_path), clean)
            saved_paths.append(out_path)

    if not saved_paths:
        trimmed = _trim_solid_borders(img, std_threshold=gutter_std_threshold)
        out_path = output_dir / f"panel_{uuid.uuid4().hex[:10]}.png"
        cv2.imwrite(str(out_path), trimmed)
        return [out_path]

    return saved_paths
