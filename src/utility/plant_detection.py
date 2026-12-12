"""Read-only single-plant suggestions in orthophoto coordinates."""
from __future__ import annotations

from pathlib import Path

import cv2 as cv
import numpy as np
from PIL import Image
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree


def _read_image(path: Path) -> np.ndarray:
    with Image.open(path) as image:
        image.thumbnail((3072, 3072))
        return np.asarray(image.convert("RGBA"))


def _vegetation(image: np.ndarray) -> np.ndarray:
    r, g, b, alpha = cv.split(image)
    # Chromatic ExG reduces the effect of shadows between crowns.
    total = r.astype(np.float32) + g + b
    mask = (3.0 * g.astype(np.float32) > 1.07 * total) & (g >= r) & (alpha > 0)
    return mask.astype(np.float32)


def _crown_mask(green: np.ndarray) -> np.ndarray:
    density = cv.GaussianBlur(green, (0, 0), 1.6)
    binary = (density > .38).astype(np.uint8)
    kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE, (5, 5))
    return cv.morphologyEx(binary, cv.MORPH_CLOSE, kernel)


def _seeds(distance: np.ndarray) -> np.ndarray:
    peaks = cv.GaussianBlur(distance, (0, 0), 1.2)
    maxima = (peaks == cv.dilate(peaks, np.ones((9, 9), np.uint8))) & (peaks >= 2.5)
    _, _, _, centers = cv.connectedComponentsWithStats(maxima.astype(np.uint8))
    return np.rint(centers[1:]).astype(int)


def _crown_areas(distance: np.ndarray, seeds: np.ndarray) -> np.ndarray:
    markers = (distance == 0).astype(np.int32)
    x, y = seeds.T
    markers[y, x] = np.arange(2, len(seeds) + 2)
    # A hard soil boundary keeps the background from consuming a flat crown.
    surface = (distance == 0).astype(np.uint8) * 255
    cv.watershed(cv.cvtColor(surface, cv.COLOR_GRAY2BGR), markers)
    labels = markers.clip(min=0).ravel()
    area = np.bincount(labels, minlength=len(seeds) + 2)[2:]
    return area


def _contrast(image: np.ndarray, green: np.ndarray, centers: np.ndarray, radius: float):
    x, y = centers.T
    inner = max(3, round(radius))
    outer = max(5, round(3.7 * radius))

    def sample(layer, size):
        return cv.boxFilter(layer, cv.CV_32F, (size, size))[y, x]

    gray = cv.cvtColor(image, cv.COLOR_RGBA2GRAY)
    cover = sample(green, inner)
    background = sample(green, outer)
    contrast = (sample(gray, outer) - sample(gray, inner)) / 255
    return cover, background, contrast


def _spacing(centers: np.ndarray, diameter: float) -> float:
    if len(centers) < 2:
        return diameter * 2
    nearest = cKDTree(centers).query(centers, k=2)[0][:, 1]
    return float(np.clip(np.median(nearest), diameter, diameter * 4))


def _separate(centers: np.ndarray, scores: np.ndarray, separation: float) -> np.ndarray:
    tree = cKDTree(centers)
    suppressed = np.zeros(len(centers), dtype=bool)
    keep = []
    for i in np.argsort(-scores, kind="stable"):
        if not suppressed[i]:
            keep.append(i)
            suppressed[tree.query_ball_point(centers[i], separation)] = True
    return np.sort(np.asarray(keep, dtype=int))


def _row_support(centers: np.ndarray, spacing: float) -> np.ndarray:
    """Look for nearby plants or an opposing pair along a local row."""
    dist, idx = cKDTree(centers).query(centers, k=7)
    offsets = centers[idx[:, 1:].clip(max=len(centers) - 1)] - centers[:, None]
    near = (dist[:, 1:] > .68 * spacing) & (dist[:, 1:] < 1.55 * spacing)
    opposite = np.linalg.norm(offsets[:, None] + offsets[:, :, None], axis=-1) < .4 * spacing
    aligned = np.any(opposite & near[:, None] & near[:, :, None], axis=(1, 2))
    return aligned | (near.sum(axis=1) >= 3)


def _evidence(image, green, centers, areas):
    diameter = max(5., float(2 * np.sqrt(np.median(areas) / np.pi)))
    cover, background, light = _contrast(image, green, centers, .74 * diameter)
    score = cover - background + light.clip(-.08, .25)
    size_ok = (areas > .12 * diameter**2) & (areas < 9 * diameter**2)
    dense = (cover > .97) & (background < .93)
    if np.count_nonzero(background < .4) > len(centers) * .15:
        dense &= background < .62
    isolated = size_ok & (((background < .46) & (score > .32)) | dense)
    strong = isolated & (((score > .44) & (light > .07)) | dense)
    anchors = strong & (background < .4)
    spacing = _spacing(centers[anchors if anchors.sum() >= 3 else strong], diameter)
    return score, isolated, strong, spacing, dense


def _in_planting_groups(centers: np.ndarray, spacing: float) -> np.ndarray:
    """Keep small isolated clusters available for review in larger fields."""
    if len(centers) < 15:
        return np.ones(len(centers), dtype=bool)
    tree = cKDTree(centers)
    graph = tree.sparse_distance_matrix(tree, 1.8 * spacing, output_type="coo_matrix")
    _, groups = connected_components(graph, directed=False)
    sizes = np.bincount(groups)
    return sizes[groups] >= min(15, .15 * sizes.max())


def _classify(image, green, centers, areas):
    score, isolated, strong, spacing, dense = _evidence(image, green, centers, areas)
    pool = np.flatnonzero(isolated)
    keep = pool[_separate(centers[pool], score[pool], .73 * spacing)]
    supported = _row_support(centers[keep], spacing)
    distinct = (score[keep] > .78) | (dense[keep] & (score[keep] > .65))
    confident = strong[keep] & (supported | distinct | (len(keep) < 7))
    # Discard isolated speckles and keep plausible edge plants for review.
    visible = supported | strong[keep] | (score[keep] > .55)
    selected = centers[keep][visible]
    return selected, confident[visible] & _in_planting_groups(selected, spacing), spacing


def _template(contours, spacing):
    dimensions = []
    for polygon in contours:
        _, (w, h), angle = cv.minAreaRect(polygon)
        if min(w, h) < 1:
            continue
        if angle > 45:
            w, h, angle = h, w, angle - 90
        elif angle < -45:
            w, h, angle = h, w, angle + 90
        dimensions.append((w, h, angle))
    if not dimensions:
        return [spacing * .85, spacing * .85, 0.]
    return np.median(dimensions, axis=0).tolist()


def _suggestions(image, centers, confident, contours):
    height, width = image.shape[:2]
    occupied = np.zeros((height, width), np.uint8)
    for contour in contours:
        cv.fillPoly(occupied, [np.rint(contour).astype(np.int32)], 1)
    return [
        {"center": [float(x / width), float(y / height)],
         "confidence": "high" if certain else "review"}
        for (x, y), certain in zip(centers, confident)
        if not occupied[y, x] and image[y, x, 3] > 0
    ]


def detect_plants(path: Path, existing: list[list[tuple[float, float]]]) -> dict:
    image = _read_image(path)
    size = image.shape[1::-1]
    contours = [np.asarray(np.multiply(p, size), np.float32) for p in existing]
    green = _vegetation(image)
    mask = _crown_mask(green)
    mask[[0, -1], :] = 0
    mask[:, [0, -1]] = 0
    distance = cv.distanceTransform(mask, cv.DIST_L2, 5)
    seeds = _seeds(distance)
    if not len(seeds):
        return {"image_size": size, "template": None, "candidates": []}
    areas = _crown_areas(distance, seeds)
    centers, confident, spacing = _classify(image, green, seeds, areas)
    return {
        "image_size": size,
        "template": _template(contours, spacing),
        "candidates": _suggestions(image, centers, confident, contours),
    }
