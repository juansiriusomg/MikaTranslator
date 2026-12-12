"""Lightweight, local geometry for a second pass over comic artwork."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from PIL import Image


Box = tuple[int, int, int, int]


@dataclass(frozen=True)
class ArtCandidate:
    box: Box
    fragments: tuple[Box, ...]
    light_ink: bool
    angle: float


def _bounds(boxes):
    return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


def _size(box):
    return box[2] - box[0], box[3] - box[1]


def _center(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def overlap(left, right) -> float:
    """Intersection over the smaller box, useful even if a crop contains one old fragment."""
    l_w, l_h = _size(left)
    r_w, r_h = _size(right)
    width = min(left[2], right[2]) - max(left[0], right[0])
    height = min(left[3], right[3]) - max(left[1], right[1])
    area = min(l_w * l_h, r_w * r_h)
    return width * height / area if width > 0 and height > 0 and area > 0 else 0.0


def _neighbors(boxes, index, vertical):
    bx, by = _center(boxes[index])
    bw, bh = _size(boxes[index])
    candidates = []
    for other, box in enumerate(boxes):
        if other == index:
            continue
        x, y = _center(box)
        width, height = _size(box)
        delta, side = (y - by, abs(x - bx)) if vertical else (x - bx, abs(y - by))
        along = (height + bh) / 2 if vertical else (width + bw) / 2
        cross = (width + bw) / 2 if vertical else (height + bh) / 2
        if not 0.63 * along <= delta <= 2.40 * along or side > 0.66 * cross:
            continue
        if not (0.51 <= width / bw <= 1.95 and 0.51 <= height / bh <= 1.95):
            continue
        candidates.append((delta / along + 1.2 * side / cross, other))
    return min(candidates)[1] if candidates else None


def _chains(boxes, vertical):
    next_glyph = [_neighbors(boxes, index, vertical) for index in range(len(boxes))]
    incoming = {j for j in next_glyph if j is not None}
    for start in range(len(boxes)):
        if start in incoming or next_glyph[start] is None:
            continue
        chain = []
        index = start
        while index is not None and len(chain) <= 16:
            chain.append(boxes[index])
            index = next_glyph[index]
        if 2 <= len(chain) <= 16:
            along = [_center(box)[1 if vertical else 0] for box in chain]
            across = [_center(box)[0 if vertical else 1] for box in chain]
            if len(chain) >= 4:
                gaps = np.diff(along)
                if float(np.max(gaps)) > 2.15 * float(np.median(gaps)):
                    continue
            cross_delta = across[-1] - across[0]
            angle = float(np.degrees(np.arctan2(cross_delta, along[-1] - along[0])))
            yield tuple(chain), (90 - angle if vertical else angle)


def art_candidates(image: Image.Image, *, exclude=(), limit=12, latin=False) -> list[ArtCandidate]:
    """Find compact, high-contrast glyph sequences that can lie outside enclosures."""
    sample = image.convert("L")
    sample.thumbnail((1400, 1400), Image.Resampling.LANCZOS)
    gray = np.asarray(sample)
    height, width = gray.shape
    if min(width, height) < 85:
        return []
    scale_x, scale_y = image.width / width, image.height / height

    def to_page(box):
        return (int(box[0] * scale_x), int(box[1] * scale_y),
                min(image.width, int(np.ceil(box[2] * scale_x))),
                min(image.height, int(np.ceil(box[3] * scale_y))))

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17))
    candidates = []
    for light in (True, False):
        relative = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT if light else cv2.MORPH_BLACKHAT, kernel)
        contrast = gray >= 206 if light else gray <= 99
        mask = (contrast & (relative >= 34)).astype(np.uint8)
        # Closing joins disconnected kana strokes, but also merges adjacent Latin letters.
        if not latin:
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        pieces = []
        for x, y, w, h, pixels in stats[1:]:
            if not (8 <= w <= 92 and 8 <= h <= 92 and 0.43 <= w / h <= 2.14):
                continue
            if not 0.12 <= pixels / (w * h) <= 0.82 or min(x, y, width - x - w, height - y - h) < 3:
                continue
            current = (int(x), int(y), int(x + w), int(y + h))
            page_box = to_page(current)
            if any(overlap(page_box, existing) >= .75 for existing in exclude):
                continue
            pieces.append(current)
        # Dense backgrounds mix too many unconnected details for a geometric reading.
        if len(pieces) > 260:
            continue
        for vertical in ((False,) if latin else (False, True)):
            for fragments, angle in _chains(pieces, vertical):
                bounds = _bounds(fragments)
                if latin:
                    if len(fragments) < 4 or abs(angle) > 18:
                        continue
                    # Spaces between strokes can form an inverted row. Reject those before
                    # overlap suppression so they cannot hide the actual glyphs.
                    x, y, right, bottom = bounds
                    if contrast[y:bottom, x:right].mean() > .60:
                        continue
                box = to_page(bounds)
                candidates.append(ArtCandidate(box, tuple(to_page(item) for item in fragments), light, angle))
    selected = []
    for candidate in sorted(candidates, key=lambda item: (-len(item.fragments), not item.light_ink, item.box[1], item.box[0])):
        if not any(overlap(candidate.box, prior.box) >= 0.65 for prior in selected):
            selected.append(candidate)
            if len(selected) >= limit:
                break
    return selected


def fragment_row(image: Image.Image, candidate: ArtCandidate) -> np.ndarray:
    """Put geometrically related glyphs on a common OCR baseline while keeping their original coordinates."""
    side = 54
    canvas = np.full((70, 12 + 62 * len(candidate.fragments)), 255, dtype=np.uint8)
    for index, box in enumerate(candidate.fragments):
        chip = np.asarray(image.crop(box).convert("L"))
        ink = chip >= 182 if candidate.light_ink else chip <= 126
        # Isolate the selected polarity; outlines and background shading stay outside the row.
        size = (max(1, round(chip.shape[1] * side / max(chip.shape))), max(1, round(chip.shape[0] * side / max(chip.shape))))
        glyph = cv2.resize(np.where(ink, 0, 255).astype(np.uint8), size, interpolation=cv2.INTER_LINEAR)
        x, y = 6 + index * 62 + (62 - size[0]) // 2, (70 - size[1]) // 2
        canvas[y:y + size[1], x:x + size[0]] = glyph
    return cv2.cvtColor(canvas, cv2.COLOR_GRAY2BGR)
