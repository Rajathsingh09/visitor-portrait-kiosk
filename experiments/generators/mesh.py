"""Draw Voronoi cell boundaries or Delaunay edges from a shared stipple field."""

import cv2
import numpy as np

from experiments.generators.tsp import weighted_stipples


def foreground_mask(gray):
    """Keep the outer portrait shape and fill enclosed highlights."""
    threshold = np.uint8(gray < 250)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    connected = cv2.morphologyEx(threshold, cv2.MORPH_CLOSE, kernel)
    contours, _ = cv2.findContours(connected, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    mask = np.zeros_like(connected)
    for contour in contours:
        if cv2.contourArea(contour) >= 0.001 * gray.size:
            cv2.drawContours(mask, [contour], -1, 1, cv2.FILLED)
    return mask


def voronoi_edges(subdivision, vertex_ids):
    facets, _ = subdivision.getVoronoiFacetList(vertex_ids)
    seen = set()
    edges = []
    for cell in facets:
        for start, end in zip(cell, np.roll(cell, -1, axis=0)):
            key = tuple(sorted((tuple(np.round(start, 3)), tuple(np.round(end, 3)))))
            if key not in seen:
                seen.add(key)
                edges.append(np.array([start, end], dtype=float))
    return edges


def clip_to_foreground(edges, mask):
    """Keep only visible portions of edges, without tracing the crop boundary."""
    height, width = mask.shape
    paths = []
    for edge in edges:
        if not np.isfinite(edge).all():
            continue
        # Clip the ray's bounding rectangle before sampling the portrait mask.
        # OpenCV clips in integer coordinates, so keep subpixel precision by scaling.
        factor = 1024
        a, b = np.rint(edge * factor).astype(np.int64)
        visible, start, end = cv2.clipLine((0, 0, width * factor, height * factor), tuple(a), tuple(b))
        if not visible:
            continue
        start, end = np.array([start, end], dtype=float) / factor
        length = np.linalg.norm(end - start)
        if length < .75:
            continue
        samples = np.linspace(start, end, int(np.ceil(length)) + 1)
        x, y = np.floor(samples).astype(int).T
        visible = mask[y, x].astype(bool)
        transitions = np.diff(np.r_[False, visible, False].astype(np.int8))
        for first, stop in zip(np.flatnonzero(transitions == 1), np.flatnonzero(transitions == -1)):
            if stop > first + 1:
                paths.append(samples[[first, stop - 1]])
    return paths


def portrait_mesh(image, style, point_count=2100):
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    height, width = gray.shape
    if max(gray.shape) > 460:
        scale = 460 / max(gray.shape)
        gray = cv2.resize(gray, (max(1, round(width * scale)), max(1, round(height * scale))),
                          interpolation=cv2.INTER_AREA)
    mask = foreground_mask(gray)
    gray = np.where(mask, gray, 255)
    height, width = gray.shape
    points = weighted_stipples(gray, point_count)
    subdivision = cv2.Subdiv2D((0, 0, width, height))
    vertex_ids = [subdivision.insert(tuple(map(float, point))) for point in points]
    if style == 'voronoi':
        edges = voronoi_edges(subdivision, vertex_ids)
    elif style == 'delaunay':
        edges = subdivision.getEdgeList().reshape(-1, 2, 2)
        inside = ((edges >= 0) & (edges < [width, height])).all(axis=(1, 2))
        edges = edges[inside]
    else:
        raise ValueError('Choose Voronoi or Delaunay.')
    paths = clip_to_foreground(edges, mask)
    return paths, len(points)
