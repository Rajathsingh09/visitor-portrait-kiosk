"""Turn grayscale tone into a closed, single-path pen drawing offline."""

import cv2
import numpy as np


def weighted_stipples(image, count, seed=24):
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    scale = min(1., 460 / max(gray.shape))
    if scale < 1:
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    gray = cv2.GaussianBlur(gray.astype(np.float32) / 255, (0, 0), .65)
    # Retain local dark detail, such as eyelids and the lip seam, within lighter regions.
    darkness = np.clip((.96 - gray) / .96, 0, 1)
    local_shadow = np.maximum(cv2.GaussianBlur(gray, (0, 0), 4) - gray, 0)
    weights = (darkness + 2.5 * local_shadow) ** 1.5
    flat = weights.ravel().astype(np.float64)
    count = min(count, np.count_nonzero(flat))
    if count < 3:
        raise ValueError('The photo needs more visible contrast for a TSP portrait.')
    indices = np.random.default_rng(seed).choice(flat.size, count, replace=False, p=flat / flat.sum())
    yy, xx = np.indices(gray.shape)
    points = np.column_stack((xx.ravel()[indices], yy.ravel()[indices])).astype(float)
    weighted_x, weighted_y = (axis.ravel() * flat for axis in (xx, yy))

    # Move seeds towards the weighted centres of their Voronoi regions.
    for _ in range(5):
        px, py = np.rint(points).astype(np.int32).T
        seeds = np.full(gray.shape, 255, dtype=np.uint8)
        seeds[py, px] = 0
        _, labels = cv2.distanceTransformWithLabels(
            seeds, cv2.DIST_L2, cv2.DIST_MASK_5, labelType=cv2.DIST_LABEL_PIXEL,
        )
        seed_labels = labels[py, px]
        totals = np.bincount(labels.ravel(), weights=flat)[seed_labels]
        positive = totals > 0
        centres = points.copy()
        for dimension, weights_axis in enumerate((weighted_x, weighted_y)):
            numerator = np.bincount(labels.ravel(), weights=weights_axis)[seed_labels]
            centres[positive, dimension] = numerator[positive] / totals[positive]
        proposal = .25 * points + .75 * centres
        if len(np.unique(np.rint(proposal), axis=0)) != count:
            break
        points = proposal
    return points


def short_tour(points, passes=14):
    """Visit each stipple once, refining a nearest-neighbour tour by 2-opt."""
    order = np.empty(len(points), dtype=np.int32)
    remaining = np.ones(len(points), dtype=bool)
    vertex = int(np.argmin(points[:, 1]))
    for index in range(len(order)):
        order[index] = vertex
        remaining[vertex] = False
        if index + 1 < len(order):
            delta = points - points[vertex]
            distances = np.einsum('ij,ij->i', delta, delta)
            distances[~remaining] = np.inf
            vertex = int(np.argmin(distances))

    route = points[order]
    count = len(route)
    for _ in range(passes):
        changed = False
        closed = np.vstack((route, route[0]))
        delta = np.diff(closed, axis=0)
        lengths = np.hypot(delta[:, 0], delta[:, 1])
        for index in range(count - 2):
            first, second = closed[index:index+2]
            start = index + 2
            stop = count - 1 if index == 0 else count
            if start >= stop:
                continue
            old = lengths[index] + lengths[start:stop]
            delta1 = closed[start:stop] - first
            delta2 = closed[start+1:stop+1] - second
            improvement = old - np.hypot(delta1[:, 0], delta1[:, 1]) - np.hypot(delta2[:, 0], delta2[:, 1])
            best = int(np.argmax(improvement))
            if improvement[best] > 1e-6:
                last = start + best + 1
                closed[index+1:last] = closed[index+1:last][::-1].copy()
                delta = np.diff(closed[index:last+1], axis=0)
                lengths[index:last] = np.hypot(delta[:, 0], delta[:, 1])
                changed = True
        route = closed[:-1]
        if not changed:
            break
    return np.vstack((route, route[0]))


def tsp_portrait(image, point_count=4500):
    return short_tour(weighted_stipples(image, point_count))
