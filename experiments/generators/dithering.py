"""Floyd–Steinberg error diffusion and a timed vector path for a pen plotter.

Reference: https://en.wikipedia.org/wiki/Floyd%E2%80%93Steinberg_dithering
Error weights are 7/16, 3/16, 5/16, 1/16, mirrored on alternate rows.
Separate black runs remain separate strokes; white gaps are never inked as joins.
"""
import json
import math
from pathlib import Path
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw

from backend.plotter.metrics import append_metrics, source_digest

INITIAL_ROWS = 96
MINIMUM_ROWS = 24
MARK_MM = 0.35


def linear_luminance(bgr):
    rgb = bgr[:, :, ::-1].astype(np.float64) / 255.0
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    return linear @ np.array([0.2126, 0.7152, 0.0722])


def floyd_steinberg(gray):
    """True means a black mark. Input is linear-light luminance from zero to one."""
    values = np.asarray(gray, dtype=np.float64).copy()
    if values.ndim != 2 or not np.isfinite(values).all() or np.any((values < 0) | (values > 1)):
        raise ValueError("Dithering needs a finite 2D luminance image between zero and one.")
    height, width = values.shape
    black = np.zeros((height, width), dtype=bool)
    for y in range(height):
        direction = 1 if y % 2 == 0 else -1
        for x in range(width) if direction == 1 else range(width - 1, -1, -1):
            old = values[y, x]
            new = 1.0 if old >= 0.5 else 0.0
            black[y, x] = new == 0
            error = old - new
            for dx, dy, weight in ((direction, 0, 7/16), (-direction, 1, 3/16),
                                   (0, 1, 5/16), (direction, 1, 1/16)):
                xx, yy = x + dx, y + dy
                if 0 <= xx < width and yy < height:
                    values[yy, xx] += error * weight
    return black


def black_run_strokes(black, width_mm, height_mm, mark_mm=MARK_MM):
    """Merge consecutive black cells and scan serpentine, with pen-up over white."""
    height, width = black.shape
    xstep, ystep = width_mm / max(1, width-1), height_mm / max(1, height-1)
    left, top = 148.5 - width_mm/2, 105.0 - height_mm/2
    strokes = []
    for y, row in enumerate(black):
        transitions = np.diff(np.r_[False, row, False].astype(np.int8))
        starts, ends = np.flatnonzero(transitions == 1), np.flatnonzero(transitions == -1)-1
        runs = list(zip(starts, ends))
        if y % 2:
            runs.reverse()
        for first, last in runs:
            a = [left + first*xstep-mark_mm/2, top + y*ystep]
            b = [left + last*xstep+mark_mm/2, top + y*ystep]
            strokes.append(np.array([b, a] if y % 2 else [a, b]))
    return strokes


def strokes_svg(strokes):
    paths = "".join(f'<path d="M {a[0]:.3f},{a[1]:.3f} L {b[0]:.3f},{b[1]:.3f}"/>' for a, b in strokes)
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="297mm" height="210mm" viewBox="0 0 297 210">'
            '<title>Floyd–Steinberg dithered visitor portrait</title>'
            '<g fill="none" stroke="black" stroke-width="0.35" stroke-linecap="round">' + paths + '</g></svg>')


def render_strokes(strokes, filename):
    # Match the pen-width convention of the line-art preview, at higher raster scale.
    scale = 8
    image = Image.new("RGB", (297*scale, 210*scale), "white")
    draw = ImageDraw.Draw(image)
    width = max(1, round(MARK_MM*scale))
    for a, b in strokes:
        draw.line([tuple(a*scale), tuple(b*scale)], fill="#151515", width=width)
    image.save(filename)


def generate_dither(bgr, crop, report=print, height_mm=110, metadata=None, started=None):
    from backend.svg.portrait import OUTPUT, LIMIT_SECONDS, estimate_svg, plot_settings
    started = started or time.perf_counter()
    OUTPUT.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns()%1000000:06d}"
    base = OUTPUT / f"dither-{stamp}"
    svg = base.with_suffix(".svg")
    aspect = crop.shape[1] / crop.shape[0]
    canvas_height = min(height_mm, 170.0 / aspect)
    canvas_width = canvas_height * aspect
    luminance = linear_luminance(crop)
    # Lift underexposed webcam faces without counting the whitened background in the range.
    foreground = luminance[luminance < 0.995]
    low, high = np.percentile(foreground, [2, 98]) if foreground.size else (0.0, 1.0)
    tone_stretched = bool(high-low > 0.05)
    if tone_stretched:
        luminance = np.clip((luminance-low)/(high-low), 0, 1)
    attempts = []
    rows = INITIAL_ROWS
    for _ in range(10):
        columns = max(2, round(rows*aspect))
        small = cv2.resize(luminance, (columns, rows), interpolation=cv2.INTER_AREA)
        black = floyd_steinberg(np.clip(small, 0, 1))
        strokes = black_run_strokes(black, canvas_width, canvas_height)
        if not strokes:
            raise ValueError("No dark marks found in this photo. Adjust the lighting or use line art.")
        svg.write_text(strokes_svg(strokes), encoding="utf-8")
        report(f"Checking dithering: {columns} × {rows} cells, {len(strokes)} strokes...")
        estimate = estimate_svg(svg)
        attempts.append({"grid_rows": rows, "grid_columns": columns, "stroke_count": len(strokes), **estimate})
        if len(attempts) == 1:
            base.with_suffix(".reference.svg").write_text(strokes_svg(strokes), encoding="utf-8")
            render_strokes(strokes, base.with_suffix(".reference.png"))
        if estimate["seconds"] <= LIMIT_SECONDS:
            break
        if rows == MINIMUM_ROWS:
            raise ValueError("Dithering cannot meet the 110-second limit at the minimum grid detail. No drawing was started; the previous portrait is kept.")
        # Pen lifts grow roughly with grid area. Simulate every candidate; never trust this approximation alone.
        rows = max(MINIMUM_ROWS, min(rows-1, int(rows*math.sqrt(LIMIT_SECONDS/estimate["seconds"])*0.93)))
    if estimate["seconds"] > LIMIT_SECONDS:
        raise ValueError("Dithering exceeded the time budget. No drawing was started.")
    if estimate["pen_lifts"] != len(strokes):
        raise ValueError("The driver changed the dither stroke count. No drawing was started.")
    all_points = np.vstack(strokes)
    photo = base.with_suffix(".photo.png")
    preview = base.with_suffix(".png")
    cv2.imwrite(str(photo), bgr)
    cv2.imwrite(str(base.with_suffix(".input.png")), crop)
    Image.fromarray(np.uint8(~black)*255).save(base.with_suffix(".dither.png"))
    render_strokes(strokes, preview)
    result = {"svg": str(svg), "photo": str(photo), "preview": str(preview),
              "mode": "dither", "drawing_style": "floyd_steinberg", "algorithm": "Floyd–Steinberg, serpentine",
              "source_sha256": source_digest(bgr), "settings": plot_settings(), **estimate,
              "requested_height_mm": height_mm, "height_mm": round(float(np.ptp(all_points[:, 1])), 1),
              "width_mm": round(float(np.ptp(all_points[:, 0])), 1), "canvas_height_mm": round(canvas_height, 2),
              "canvas_width_mm": round(canvas_width, 2), "grid_rows": rows, "grid_columns": columns,
              "black_pixels": int(black.sum()), "stroke_count": len(strokes), "vertices": len(strokes)*2,
              "mark_mm": MARK_MM, "api_cost_usd": 0, "ai_seconds": 0,
              "tone_stretched": tone_stretched, "foreground_luminance_range": [float(low), float(high)],
              "reference_svg": str(base.with_suffix(".reference.svg")),
              "reference_preview": str(base.with_suffix(".reference.png")),
              "processing_seconds": round(time.perf_counter()-started, 2), "resolution_trials": attempts,
              "dither_raster": str(base.with_suffix(".dither.png")), **(metadata or {})}
    base.with_suffix(".json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (OUTPUT / "latest.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    append_metrics(result)
    return result
