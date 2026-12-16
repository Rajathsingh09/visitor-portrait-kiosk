"""The kiosk's rounded, single-stroke frame and small wordmarks in paper coordinates."""
from functools import lru_cache

import numpy as np
from fontTools.svgLib.path import parse_path

from backend.svg.text import OutlinePen


FRAME_INSET_MM = 7.5
FRAME_RADIUS_MM = 2.0
FRAME_TO_CAPTION_MM = 2.0
REFERENCE_SHORT_EDGE_MM = 105
A6_LANDSCAPE_INSET_MM = 11.0
PARAM_SIZE_MM = 5.2 * 0.55
KATTE_SIZE_MM = 4.4 * 0.55

# Monoline lettering from the earlier kiosk frame. Each glyph joins the baseline.
GLYPHS = {
    "p": (.96, "M0 1 V1.32 V.48 Q0 .05 .42 .05 H.9 Q.9 .68 .42 .68 H0 V1 H.96"),
    "a": (.96, "M0 1 H.45 Q0 1 0 .74 Q0 .5 .42 .5 H.86 V.4 Q.86 .05 .45 .05 H.13 "
          "H.45 Q.86 .05 .86 .4 V.66 Q.86 1 .45 1 H.96"),
    "r": (.75, "M0 1 V.39 Q0 .05 .39 .05 H.73 H.39 Q0 .05 0 .39 V1 H.75"),
    "m": (1.36, "M0 1 V.05 V.34 Q0 .05 .33 .05 Q.67 .05 .67 .35 V1 V.35 "
           "Q.67 .05 1.02 .05 Q1.36 .05 1.36 .35 V1"),
    "C": (1.02, "M0 1 H.44 Q0 .95 0 .42 Q0 -.16 .46 -.16 Q.78 -.16 .92 .10 "
           "Q.78 -.16 .46 -.16 Q0 -.16 0 .42 Q0 .95 .44 1 H1.02"),
    "K": (.97, "M0 1 V-.16 V.64 L.90 -.16 L.41 .27 L.97 1"),
    "u": (.91, "M0 1 V.06 V.63 Q0 1 .44 1 Q.89 1 .89 .63 V.06 V1 H.91"),
    "s": (.90, "M0 1 H.48 Q.86 1 .86 .75 Q.86 .56 .43 .5 Q0 .44 0 .25 Q0 .05 .4 .05 "
          "H.73 H.4 Q0 .05 0 .25 Q0 .44 .43 .5 Q.86 .56 .86 .75 Q.86 1 .48 1 H.90"),
    "t": (.79, "M0 1 H.50 Q.34 1 .34 .73 V-.15 V.32 H.03 H.75 H.34 V.73 Q.34 1 .62 1 H.79"),
    "o": (.94, "M0 1 H.45 Q0 1 0 .52 Q0 .05 .45 .05 Q.91 .05 .91 .52 Q.91 1 .45 1 H.94"),
    "e": (.95, "M0 1 H.48 Q0 1 0 .52 Q0 .05 .45 .05 Q.91 .05 .91 .51 H0 "
          "Q0 1 .48 1 Q.78 1 .92 .84 Q.78 1 .48 1 H.95"),
}


def sample_path(path):
    pen = OutlinePen(None)
    parse_path(path, pen)
    return np.asarray(pen.paths[0], dtype=float)


@lru_cache(maxsize=2)
def lettering(text, size):
    paths, x = [], 0.0
    for character in text:
        if character == " ":
            x += .70
            continue
        advance, path = GLYPHS[character]
        paths.append(sample_path(path) + [x, -1])
        x += advance + .15
    return np.vstack(paths) * size


def frame_inset(width, height):
    if width > height and height == REFERENCE_SHORT_EDGE_MM:
        # Leave clearance for the wordmark along the plotter's home-side edge.
        return A6_LANDSCAPE_INSET_MM
    return FRAME_INSET_MM * min(width, height) / REFERENCE_SHORT_EDGE_MM


def branded_frame(width, height):
    scale = min(width, height) / REFERENCE_SHORT_EDGE_MM
    left = top = frame_inset(width, height)
    right, bottom = width - left, height - top
    radius = FRAME_RADIUS_MM * scale
    param = lettering("param", PARAM_SIZE_MM * scale)
    param = param + [right - 3 * scale - param[:, 0].max(), top]
    katte = lettering("Custom Katte", KATTE_SIZE_MM * scale)
    katte = katte + [width / 2 - (katte[:, 0].min() + katte[:, 0].max()) / 2, bottom]
    right_edge = sample_path(f"M{right-radius} {top} Q{right} {top} {right} {top+radius} "
                             f"V{bottom-radius} Q{right} {bottom} {right-radius} {bottom}")
    left_edge = sample_path(f"M{left+radius} {bottom} Q{left} {bottom} {left} {bottom-radius} "
                            f"V{top+radius} Q{left} {top} {left+radius} {top}")
    return np.vstack(([[left + radius, top]], param, right_edge, katte[::-1], left_edge))


def caption_bounds(width, height):
    scale = min(width, height) / REFERENCE_SHORT_EDGE_MM
    left = frame_inset(width, height) + FRAME_TO_CAPTION_MM * scale
    top = left + lettering("param", PARAM_SIZE_MM * scale)[:, 1].max()
    bottom = height - left + lettering("Custom Katte", KATTE_SIZE_MM * scale)[:, 1].min()
    return left, top, width - left, bottom
