"""Local segmentation for enclosed text on a nearly uniform colour field."""

from __future__ import annotations

import cv2
import numpy as np


def flat_ink(array: np.ndarray, support: np.ndarray, margin: int = 0):
    """Recover connected glyphs while rejecting traces that cross the polygon."""
    covered = support != 0
    area = int(np.count_nonzero(covered))
    if area < 80:
        return None

    signed = array.astype(np.int16)
    samples = signed[covered]
    # Use the dominant colour bin rather than assuming paper is the brightest tone.
    quantized = (samples + 8) // 16
    bins = (quantized[:, 0] * 17 + quantized[:, 1]) * 17 + quantized[:, 2]
    winner = np.bincount(bins, minlength=17**3).argmax()
    colour = np.median(samples[bins == winner], axis=0).astype(np.uint8)
    contrast = np.abs(signed - colour).max(axis=2)
    near = contrast <= 15
    rim = covered & (cv2.erode(support, np.ones((3, 3), np.uint8)) == 0)
    if np.count_nonzero(near & covered) < .63 * area or not rim.any() or np.mean(near[rim]) < .70:
        return None

    accepted = _isolated_pixels(contrast, support, margin)
    if accepted is None:
        return None
    repaired = array.copy()
    repaired[accepted] = colour
    brightness = int(cv2.cvtColor(colour.reshape(1, 1, 3), cv2.COLOR_RGB2GRAY)[0, 0])
    return repaired, accepted.astype(np.uint8) * 255, brightness


def ramp_ink(array: np.ndarray, support: np.ndarray, margin: int = 0):
    """Estimate a smooth colour ramp from the surrounding unmasked pixels."""
    covered = support != 0
    ring = cv2.dilate(support, np.ones((25, 25), np.uint8)) > support
    y, x = np.nonzero(ring)
    if len(y) < 160 or not covered.any():
        return None
    height, width = support.shape
    stride = max(1, len(y) // 4000)
    y, x = y[::stride], x[::stride]
    design = np.column_stack((np.ones(len(y)), x / width, y / height))
    samples = array[y, x].astype(float)
    coefficients = np.linalg.lstsq(design, samples, rcond=None)[0]
    # A second fit can ignore sparse artwork in the ring. The full ring still checks the result.
    deviations = np.abs(samples - design @ coefficients).max(axis=1)
    fit = deviations <= max(6, float(np.quantile(deviations, .80)))
    coefficients = np.linalg.lstsq(design[fit], samples[fit], rcond=None)[0]
    deviations = np.abs(samples - design @ coefficients).max(axis=1)
    ring_error = float(np.quantile(deviations, .90))
    if ring_error > 9 or np.abs(coefficients[1:]).max() < 12:
        return None

    ys, xs = np.ogrid[:height, :width]
    predicted = (coefficients[0] + xs[..., None] * (coefficients[1] / width)
                 + ys[..., None] * (coefficients[2] / height))
    local = predicted[covered]
    if local.min() < -8 or local.max() > 263:
        return None
    background = np.clip(np.rint(predicted), 0, 255).astype(np.uint8)
    contrast = np.abs(array.astype(np.int16) - background).max(axis=2)
    outline = ring_error <= 3 and _paired_poles(array, background, covered)
    minimum = .44 if outline else .55
    if np.count_nonzero((contrast <= 14) & covered) < minimum * np.count_nonzero(covered):
        return None
    accepted = _isolated_pixels(contrast, support, margin, max_coverage=.57 if outline else .53,
                                max_component=.39 if outline else .15)
    if accepted is None:
        return None
    repaired = array.copy()
    repaired[accepted] = background[accepted]
    tone = int(np.median(cv2.cvtColor(background, cv2.COLOR_RGB2GRAY)[covered]))
    return repaired, accepted.astype(np.uint8) * 255, tone


def _paired_poles(original, background, support):
    difference = (cv2.cvtColor(original, cv2.COLOR_RGB2GRAY).astype(np.int16)
                  - cv2.cvtColor(background, cv2.COLOR_RGB2GRAY))
    dark, light = (difference < -23) & support, (difference > 23) & support
    if min(np.count_nonzero(dark), np.count_nonzero(light)) < .08 * np.count_nonzero(support):
        return False
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
    return all(np.mean(cv2.dilate(near.astype(np.uint8), kernel)[edge] != 0) >= .75
               for near, edge in ((light, dark), (dark, light)))


def _isolated_pixels(contrast, support, margin, *, max_coverage=.42, max_component=.15):
    covered = support != 0
    area = int(np.count_nonzero(covered))
    strong = contrast >= 24
    _, labels, sizes, _ = cv2.connectedComponentsWithStats(strong.astype(np.uint8), connectivity=8)
    component_areas = sizes[:, cv2.CC_STAT_AREA]
    inside_sizes = np.bincount(labels[covered], minlength=len(component_areas))
    good = (inside_sizes == component_areas) & (component_areas >= 5) & (component_areas <= max_component * area)
    good[0] = False
    ink = good[labels]
    if np.count_nonzero(ink) < max(12, .88 * np.count_nonzero(strong & covered)):
        return None

    # Grow only through adjoining colour deviations, retaining nearby protected strokes.
    radius = max(1, min(7, 3 + margin))
    grown = cv2.dilate(ink.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1,) * 2))
    protected = cv2.dilate((strong & ~ink).astype(np.uint8), np.ones((3, 3), np.uint8))
    accepted = ((grown > 0) & covered & (protected == 0) & ((contrast >= 4) | (margin > 0)))
    if np.any(ink & ~accepted) or np.count_nonzero(accepted) > max_coverage * area:
        return None
    return accepted
