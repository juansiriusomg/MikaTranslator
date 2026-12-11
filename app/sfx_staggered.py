"""Recover effects from real, separated kana without extending the text by inference."""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
import math
import re

import cv2
import numpy as np

from .sfx import normalize_effect, recognize_effect
from .sfx_ocr import _isolated_ink
from .text_coverage import Box, overlap


_KANA = re.compile(r"[ァ-ヺー]")


@dataclass(frozen=True)
class _Anchor:
    identifier: str
    box: Box
    kana: str
    confidence: float
    panel_id: str | None


def _center(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def _height(box):
    return box[3] - box[1]


def _candidate_pairs(regions):
    anchors = []
    for item in regions:
        kana = normalize_effect(item.get("original") or "")
        confidence = item.get("confidence") or 0
        box = item.get("box")
        if (item.get("language") == "ja" and item.get("kind") in ("art_text", "unknown", "sfx")
                and not item.get("vertical") and not item.get("furigana") and _KANA.fullmatch(kana)
                and confidence >= .56 and box and 34 <= _height(box) <= 180):
            width = box[2] - box[0]
            if .38 * _height(box) <= width <= 1.8 * _height(box):
                anchors.append(_Anchor(item["id"], tuple(box), kana, confidence, item.get("panel_id")))
    anchors.sort(key=lambda item: item.confidence, reverse=True)
    possibilities = []
    for pair in combinations(anchors[:16], 2):
        first, second = sorted(pair, key=lambda item: item.box[0])
        x0, y0 = _center(first.box)
        x1, y1 = _center(second.box)
        height = (_height(first.box) + _height(second.box)) / 2
        if (max(first.confidence, second.confidence) < .88
                or (first.panel_id and second.panel_id and first.panel_id != second.panel_id)
                or not 1.62 * height <= x1 - x0 <= 4.5 * height or abs(y1 - y0) > .46 * height
                or not .59 <= _height(first.box) / _height(second.box) <= 1.69):
            continue
        possibilities.append((height, x1 - x0, first, second))
    return sorted(possibilities, key=lambda candidate: (
        -min(candidate[2].confidence, candidate[3].confidence), candidate[2].box[1], candidate[2].box[0]
    ))


def _fragment_boxes(mask, anchor_height):
    columns = np.flatnonzero(mask.any(axis=0))
    pieces = np.split(columns, np.flatnonzero(np.diff(columns) > max(9, round(.17 * anchor_height))) + 1)
    boxes = []
    for piece in pieces:
        if not len(piece):
            continue
        left, right = int(piece[0]), int(piece[-1]) + 1
        rows = np.flatnonzero(mask[:, left:right].any(axis=1))
        top, bottom = int(rows[0]), int(rows[-1]) + 1
        width, height = right - left, bottom - top
        if (not .19 * anchor_height <= width <= 1.07 * anchor_height
                or not .24 * anchor_height <= height <= 1.12 * anchor_height
                or not .09 <= float(mask[top:bottom, left:right].mean()) <= .84):
            return ()
        boxes.append((left, top, right, bottom))
    if not 3 <= len(boxes) <= 6 or max(map(_height, boxes)) > 1.75 * min(map(_height, boxes)):
        return ()
    centers = [_center(box) for box in boxes]
    gaps = np.diff([x for x, _ in centers])
    spacing = float(np.median(gaps))
    if not .75 * anchor_height <= spacing <= 2.0 * anchor_height:
        return ()
    if np.max(np.abs(gaps - spacing)) > .22 * spacing:
        return ()
    if max(y for _, y in centers) - min(y for _, y in centers) > .61 * anchor_height:
        return ()
    return boxes


def _build_views(gray, height, pair, x0, y0, neighbors):
    dark, light = np.quantile(gray, (.15, .85))
    polarities = (("dark", (int(dark) - 53, int(dark) - 33)),
                  ("light", (int(light) + 30, int(light) + 17)))
    for polarity, levels in polarities:
        views = []
        for level in levels:
            if not 5 <= level <= 250:
                break
            mask = _isolated_ink(gray <= level if polarity == "dark" else gray >= level, round(height))
            local = _fragment_boxes(mask, height)
            if not local:
                break
            page = [(left + x0, top + y0, right + x0, bottom + y0) for left, top, right, bottom in local]
            anchor_indices = [[i for i, box in enumerate(page) if overlap(box, anchor.box) >= .78]
                              for anchor in pair]
            if (any(len(indices) != 1 for indices in anchor_indices)
                    or anchor_indices[0][0] >= anchor_indices[1][0]
                    or any(overlap(box, other) >= .13 for box in page for other in neighbors)):
                break
            views.append((mask, local, page, [indices[0] for indices in anchor_indices]))
        if len(views) != 2:
            continue
        _, _, first, first_indices = views[0]
        _, _, second, second_indices = views[1]
        if (len(first) == len(second) and first_indices == second_indices
                and all(max(abs(a - b) for a, b in zip(one, two, strict=True)) <= max(5, .09 * height)
                        for one, two in zip(first, second, strict=True))):
            yield polarity, views


def _aligned_raster(mask, boxes, rotation):
    canvas = np.full((76, 12 + 66 * len(boxes)), 255, dtype=np.uint8)
    for index, (left, top, right, bottom) in enumerate(boxes):
        glyph = mask[top:bottom, left:right].astype(np.uint8) * 255
        side = round(max(glyph.shape) * 1.44) + 6
        square = np.zeros((side, side), dtype=np.uint8)
        y = (side - glyph.shape[0]) // 2
        x = (side - glyph.shape[1]) // 2
        square[y:y + glyph.shape[0], x:x + glyph.shape[1]] = glyph
        midpoint = (side - 1) / 2
        transform = cv2.getRotationMatrix2D((midpoint, midpoint), rotation, 1)
        rotated = cv2.warpAffine(square, transform, (side, side))
        y, x = np.nonzero(rotated > 72)
        if not len(x):
            return None
        rotated = rotated[y.min():y.max() + 1, x.min():x.max() + 1]
        scale = 55 / max(rotated.shape)
        width, height = (max(1, round(length * scale)) for length in (rotated.shape[1], rotated.shape[0]))
        tile = cv2.resize(255 - rotated, (width, height), interpolation=cv2.INTER_LINEAR)
        left, top = 6 + index * 66 + (66 - width) // 2, (76 - height) // 2
        canvas[top:top + height, left:left + width] = tile
    return cv2.cvtColor(canvas, cv2.COLOR_GRAY2BGR)


def _relative_boxes(image, views, height, neighbors):
    margin = max(5, round(.085 * height))
    first, second = views[0][2], views[1][2]
    boxes = [(max(0, min(a, e) - margin), max(0, min(b, f) - margin),
              min(image.width, max(c, g) + margin), min(image.height, max(d, h) + margin))
             for (a, b, c, d), (e, f, g, h) in zip(first, second, strict=True)]
    if (any(one[2] > two[0] for one, two in zip(boxes, boxes[1:]))
            or any(overlap(box, other) >= .13 for box in boxes for other in neighbors)):
        return None
    return boxes


def _read_effect(mask, local, rotation, indices, pair, recognize):
    raster = _aligned_raster(mask, local, rotation)
    if raster is None:
        return None
    text, confidence = recognize(raster)
    text = normalize_effect(text or "")
    if (confidence is None or not math.isfinite(confidence) or confidence < .90 or len(text) != len(local)
            or not recognize_effect(text) or any(text[i] != item.kana for i, item in zip(indices, pair, strict=True))):
        return None
    return text, confidence


def recover_staggered_effects(image, regions, recognize, *, checkpoint=None, limit=2):
    """Recover bounded, two-view OCR agreements anchored to visible disjoint glyphs."""
    recovered, used = [], set()
    attempts_left = 8
    pairs_left = min(2, max(0, limit))
    for height, distance, first, second in _candidate_pairs(regions):
        if pairs_left == 0 or attempts_left < 2:
            break
        ids = (first.identifier, second.identifier)
        if used.intersection(ids):
            continue
        pairs_left -= 1
        neighbors = [tuple(region["box"]) for region in regions if region["id"] not in ids and region.get("box")]
        xpad, ypad = round(min(2.0 * height, .67 * distance)), round(.28 * height)
        left = max(0, first.box[0] - xpad)
        top = max(0, min(first.box[1], second.box[1]) - ypad)
        right = min(image.width, second.box[2] + xpad)
        bottom = min(image.height, max(first.box[3], second.box[3]) + ypad)
        if (right - left) * (bottom - top) > 205_000:
            continue
        with image.crop((left, top, right, bottom)).convert("L") as chip:
            gray = np.asarray(chip)
        result = None
        for polarity, views in _build_views(gray, height, (first, second), left, top, neighbors):
            boxes = _relative_boxes(image, views, height, neighbors)
            if boxes is None:
                continue
            for rotation in (0, -24, 24):
                if attempts_left < 2:
                    break
                readings = []
                for mask, local, _, indices in views:
                    if checkpoint is not None:
                        checkpoint()
                    attempts_left -= 1
                    read = _read_effect(mask, local, rotation, indices, (first, second), recognize)
                    if read is None:
                        break
                    readings.append(read)
                if len(readings) != 2 or readings[0][0] != readings[1][0]:
                    continue
                box = [boxes[0][0], min(item[1] for item in boxes), boxes[-1][2], max(item[3] for item in boxes)]
                result = {"region_ids": ids, "text": readings[0][0], "box": box,
                          "confidence": round(min(score for _, score in readings), 4),
                          "glyph_boxes": boxes, "polarity": polarity, "rectification_degrees": rotation}
                break
            if result is not None:
                break
        if result is not None:
            recovered.append(result)
            used.update(ids)
    return recovered
