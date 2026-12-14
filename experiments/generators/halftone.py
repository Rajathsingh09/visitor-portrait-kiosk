"""Offline circular halftones drawn with a fixed-width pen."""

import math

import cv2
import numpy as np


def dot_path(centre, radius, pen_width):
    """Fill one dot with an outward spiral and a closed circular rim."""
    path_radius = max(.025, radius - pen_width / 2)
    turns = path_radius / (pen_width * .65)
    outer_length = 2 * math.pi * path_radius
    full_turn = 2 * math.pi
    spiral = np.linspace(0, turns * full_turn, max(8, math.ceil(turns * outer_length / .07)))
    rim = np.linspace(spiral[-1], spiral[-1] + full_turn, max(12, math.ceil(outer_length / .07)))
    angles = np.r_[spiral, rim[1:]]
    radii = np.r_[np.linspace(0, path_radius, len(spiral)), np.full(len(rim) - 1, path_radius)]
    offsets = np.column_stack((radii * np.cos(angles), radii * np.sin(angles)))
    return centre + offsets


def circle_halftone(image, layout, nominal_pitch=1.45):
    """Return one independent pen path per occupied cell in a square grid."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    page = np.array([layout['width_mm'], layout['height_mm']])
    available = (page - 2 * layout['margin_mm']) * layout['coverage']
    aspect = np.array([gray.shape[1], gray.shape[0]])
    artwork = aspect * min(available / aspect)
    pen_width = layout['pen_width_mm']
    nominal_pitch = max(nominal_pitch, pen_width * 2.5)
    columns, rows = np.maximum(1, np.floor(artwork / nominal_pitch).astype(int))
    pitch = min(artwork / [columns, rows])
    samples = cv2.resize(gray.astype(np.float32) / 255, (columns, rows), interpolation=cv2.INTER_AREA)
    darkness = np.clip((.96 - samples) / .96, 0, 1)
    radii = .47 * pitch * np.sqrt(darkness)
    minimum_radius = pen_width / 2 + .025
    origin = (page - np.array([columns, rows]) * pitch) / 2
    paths, used_radii = [], []
    for row in range(rows):
        indices = range(columns) if row % 2 == 0 else range(columns - 1, -1, -1)
        for column in indices:
            radius = float(radii[row, column])
            if radius < minimum_radius:
                continue
            centre = origin + (np.array([column, row]) + .5) * pitch
            paths.append(dot_path(centre, radius, pen_width))
            used_radii.append(radius)
    if not paths:
        raise ValueError('No halftone dots are visible at this size. Try a higher contrast photo.')
    return paths, {
        'grid_columns': int(columns), 'grid_rows': int(rows), 'halftone_dots': len(paths),
        'halftone_pitch_mm': round(float(pitch), 4),
        'halftone_min_diameter_mm': round(2 * min(used_radii), 4),
        'halftone_max_diameter_mm': round(2 * max(used_radii), 4),
    }
