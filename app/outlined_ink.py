"""Conservative recovery of double-outline ink and periodic backgrounds."""
from __future__ import annotations

import cv2
import numpy as np


def outlined_ink(array: np.ndarray, support: np.ndarray):
    """Require adjacent dark and light ink within each accepted component."""
    covered = support != 0
    area = int(np.count_nonzero(covered))
    surrounding = cv2.dilate(covered.astype(np.uint8), np.ones((13, 13), np.uint8)) != 0
    ring = surrounding & ~covered
    if area < 170 or np.count_nonzero(ring) < 90:
        return None

    gray = cv2.cvtColor(array, cv2.COLOR_RGB2GRAY).astype(np.int16)
    low, high = np.quantile(gray[ring], (.015, .985))
    margin = max(12, .075 * (high - low))
    dark = (gray < low - margin) & covered
    light = (gray > high + margin) & covered
    dark_count = int(np.count_nonzero(dark))
    light_count = int(np.count_nonzero(light))
    if min(dark_count, light_count) < max(9, .006 * area):
        return None

    extremes = dark | light
    kernel = np.ones((3, 3), np.uint8)
    connected = cv2.dilate(extremes.astype(np.uint8), kernel)
    count, labels = cv2.connectedComponents(connected, connectivity=8)
    dark_per_glyph = np.bincount(labels[dark], minlength=count)
    light_per_glyph = np.bincount(labels[light], minlength=count)
    paired = (dark_per_glyph >= 3) & (light_per_glyph >= 3)
    edge = covered & (cv2.erode(covered.astype(np.uint8), kernel) == 0)
    paired[np.unique(labels[edge])] = False
    paired[0] = False
    selected = extremes & paired[labels]
    if (np.count_nonzero(selected & dark) < .79 * dark_count
            or np.count_nonzero(selected & light) < .79 * light_count):
        return None

    # The narrower halo retains the outline on tightly cropped single characters.
    for side in (7, 5):
        halo = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (side, side))
        removed = (cv2.dilate(selected.astype(np.uint8), halo) > 0) & covered
        if not np.any(removed & edge) and np.count_nonzero(removed) <= .42 * area:
            return removed.astype(np.uint8) * 255, int(np.median(gray[ring]))
    return None


def _matched_offset(array, allowed, sample_y, sample_x, step, references):
    height, width = allowed.shape
    dy, dx = step
    y = sample_y + dy
    x = sample_x + dx
    inside = (y >= 0) & (y < height) & (x >= 0) & (x < width)
    valid = np.flatnonzero(inside)
    valid = valid[~allowed[y[valid], x[valid]]]
    if len(valid) < (48 if max(abs(dy), abs(dx)) > 16 else 80):
        return False
    difference = np.abs(array[y[valid], x[valid]] - references[valid]).max(axis=1)
    return bool(float(difference.mean()) <= 1.6 and np.mean(difference <= 5) >= .95)


def _verified_repetitions(array, allowed):
    sample_y, sample_x = np.nonzero(~allowed)
    if len(sample_y) < 180:
        return []
    if len(sample_y) > 480:
        selection = np.random.default_rng(412).choice(len(sample_y), 480, replace=False)
        sample_y, sample_x = sample_y[selection], sample_x[selection]
    reference = array[sample_y, sample_x]
    gray_mean = reference.mean(axis=1)
    if np.quantile(gray_mean, .85) - np.quantile(gray_mean, .15) < 26:
        return []
    adjacent = []
    for dy, dx in ((0, 1), (1, 0)):
        height, width = allowed.shape
        inside = (sample_y + dy < height) & (sample_x + dx < width)
        y, x = sample_y[inside] + dy, sample_x[inside] + dx
        valid = ~allowed[y, x]
        differences = np.abs(array[y[valid], x[valid]] - reference[inside][valid]).max(axis=1)
        adjacent.append(differences)
    variation = np.concatenate(adjacent)
    if not variation.size or np.mean(variation >= 16) < .12:
        return []

    directions = []
    for dy in range(17):
        for dx in range(-16, 17):
            if (dy == 0 and dx <= 0) or max(abs(dx), dy) < 3:
                continue
            if _matched_offset(array, allowed, sample_y, sample_x, (dy, dx), reference):
                directions.append((dy, dx))
    directions.sort(key=lambda item: (item[0] ** 2 + item[1] ** 2, item))
    if not directions or all(dy * directions[0][1] == dx * directions[0][0] for dy, dx in directions[1:]):
        return []

    offsets = set()
    for dy, dx in directions[:10]:
        for distance in range(1, 11):
            step = dy * distance, dx * distance
            if max(map(abs, step)) > 84:
                break
            for sign in (1, -1):
                attempt = (sign * step[0], sign * step[1])
                if attempt in offsets:
                    continue
                if (sign == 1 and distance == 1) or _matched_offset(array, allowed, sample_y, sample_x, attempt, reference):
                    offsets.add(attempt)
    return sorted(offsets, key=lambda item: (item[0] ** 2 + item[1] ** 2, item))


def periodic_fill(array: np.ndarray, mask: np.ndarray, support: np.ndarray):
    """Copy matching texture phases from two independent pixels outside OCR support."""
    allowed = support != 0
    changed = mask != 0
    if (not np.any(changed) or np.any(changed & ~allowed) or max(allowed.shape) > 2048
            or np.count_nonzero(changed) > 42_000):
        return None
    signed = array.astype(np.int16)
    offsets = _verified_repetitions(signed, allowed)
    if not offsets:
        return None

    height, width = allowed.shape
    target_y, target_x = np.nonzero(changed)
    first = np.empty((len(target_y), 3), np.int16)
    first_present = np.zeros(len(target_y), dtype=bool)
    verified = np.zeros(len(target_y), dtype=bool)
    for dy, dx in offsets:
        source_y = target_y + dy
        source_x = target_x + dx
        available = ~verified & (source_y >= 0) & (source_y < height) & (source_x >= 0) & (source_x < width)
        choices = np.flatnonzero(available)
        choices = choices[~allowed[source_y[choices], source_x[choices]]]
        samples = signed[source_y[choices], source_x[choices]]
        initial = ~first_present[choices]
        confirm = choices[~initial]
        verified[confirm] = np.max(np.abs(first[confirm] - samples[~initial]), axis=1) <= 5
        newly_filled = choices[initial]
        first[newly_filled] = samples[initial]
        first_present[newly_filled] = True
        if verified.all():
            restored = array.copy()
            restored[changed] = first.astype(np.uint8)
            return restored
    return None
