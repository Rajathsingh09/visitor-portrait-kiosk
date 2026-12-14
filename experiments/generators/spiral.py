"""Trace a photo with one outward spiral whose waves grow in dark areas."""

import math

import cv2
import numpy as np


def wave_spiral(image, layout):
    """Return millimetre coordinates for one path starting at the page centre."""
    width, height = (layout[key] for key in ('width_mm', 'height_mm'))
    diameter = (min(width, height) - 2 * layout['margin_mm']) * layout['coverage']
    pen_width = layout['pen_width_mm']
    radius = (diameter - pen_width) / 2
    turns = max(1, int(radius / max(.85, pen_width * 2.5)))
    pitch = radius / turns
    angle = np.linspace(0, 2 * math.pi * turns, max(256, math.ceil(2 * math.pi * turns * radius / .22)))
    base_radius = angle * pitch / (2 * math.pi)
    cos_angle, sin_angle = np.cos(angle), np.sin(angle)

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    gray = cv2.GaussianBlur(gray.astype(np.float32) / 255, (0, 0), 1.0)
    image_height, image_width = gray.shape
    scale = max(gray.shape) / (diameter * .94)
    source_x = base_radius * cos_angle * scale + (image_width - 1) / 2
    source_y = base_radius * sin_angle * scale + (image_height - 1) / 2
    # remap limits the length of a single raster dimension. Sample in rows of 256.
    pad = (-len(angle)) % 256
    brightness = cv2.remap(
        gray, np.pad(source_x.astype(np.float32), (0, pad)).reshape(-1, 256),
        np.pad(source_y.astype(np.float32), (0, pad)).reshape(-1, 256),
        cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=1,
    ).ravel()[:len(angle)]
    darkness = np.clip(1 - brightness, 0, 1) ** 1.15
    # The pitch bounds the amplitude so neighbouring turns stay in order.
    envelope = np.minimum(np.minimum(base_radius, radius - base_radius), .44 * pitch)
    # Arc-length phase keeps the wave spacing roughly constant around each turn.
    arc = np.r_[0., np.cumsum(np.hypot(np.diff(base_radius), np.diff(angle) * base_radius[1:]))]
    wave = np.sin(2 * math.pi * arc / 1.2)
    radius_with_waves = base_radius + envelope * darkness * wave
    points = np.column_stack((width / 2 + radius_with_waves * cos_angle,
                              height / 2 + radius_with_waves * sin_angle))
    return points, {'spiral_turns': turns, 'spiral_pitch_mm': round(pitch, 3)}
