"""The approved typographic word portrait and its outline-only pen conversion."""
import hashlib
import json

import cv2
import numpy as np

from backend.config.paths import resource
from backend.svg.text import centerlines
from backend.prompts.words import word_prompt


def approved_preset():
    preset = json.loads(resource("approved-word-portrait.json").read_text(encoding="utf-8"))
    if hashlib.sha256(preset["prompt"].encode()).hexdigest() != preset["prompt_sha256"]:
        raise ValueError("The approved word-portrait prompt has changed. Review its approval record.")
    return preset


def outline_paths(image, layout):
    """Preserve the AI letter shapes using boundaries and thin source strokes."""
    if image is None or image.ndim != 3:
        raise ValueError("Choose a usable word-portrait image.")
    pen_width = float(layout["pen_width_mm"])
    rgb_min = image.min(axis=2)
    y, x = np.where(rgb_min < 220)
    if not len(x):
        raise ValueError("The word portrait has no visible ink.")
    crop = (rgb_min < 180)[y.min():y.max() + 1, x.min():x.max() + 1]
    page = np.array([layout["width_mm"], layout["height_mm"]], dtype=float)
    box = np.asarray(layout.get("artwork_box_mm", (page - 2 * layout["margin_mm"]) * layout["coverage"]))
    scale = min(box / np.array([crop.shape[1], crop.shape[0]]))
    step, padding = .025, 16
    size = tuple(np.maximum(1, np.rint(np.array([crop.shape[1], crop.shape[0]]) * scale / step)).astype(int))
    mask = np.pad(cv2.resize(np.uint8(crop) * 255, size, interpolation=cv2.INTER_NEAREST), padding)
    origin = (page - np.array([crop.shape[1], crop.shape[0]]) * scale) / 2 - padding * step
    field = cv2.distanceTransform(mask, cv2.DIST_L2, cv2.DIST_MASK_PRECISE) * step
    radius = pen_width / 2
    interior = np.uint8(field >= radius) * 255
    contours, _ = cv2.findContours(interior, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    paths = []
    for contour in contours:
        curve = cv2.approxPolyDP(contour, .012 / step, True).reshape(-1, 2)
        if len(curve) >= 3:
            paths.append(np.vstack([curve, curve[:1]]) * step + origin)
    for path in centerlines(mask):
        samples = []
        for a, b in zip(path[:-1], path[1:]):
            count = max(2, int(np.ceil(np.max(np.abs(b - a)))) + 1)
            samples.extend(np.linspace(a, b, count)[:-1])
        samples.append(path[-1])
        samples = np.asarray(samples)
        pixels = np.rint(samples).astype(int)
        fine = field[pixels[:, 1], pixels[:, 0]] < radius
        changes = np.diff(np.r_[False, fine, False].astype(np.int8))
        for first, last in zip(np.flatnonzero(changes == 1), np.flatnonzero(changes == -1)):
            curve = samples[max(0, first - 1):min(len(samples), last + 1)]
            if len(curve) >= 2:
                curve = cv2.approxPolyDP(curve.astype(np.float32).reshape(-1, 1, 2), .4, False).reshape(-1, 2)
                paths.append(curve.astype(float) * step + origin)
    if not paths or not np.isfinite(np.vstack(paths)).all():
        raise ValueError("The word portrait did not produce usable outlines.")
    return paths
