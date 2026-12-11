"""Protect visible lines that cross a translated region from outside it."""

from __future__ import annotations

import cv2
import numpy as np


def crossing_colour_lines(image, area, source_box):
    """Return definite chromatic strokes connected to surrounding art, in crop coordinates."""
    if (area[2]-area[0]) * (area[3]-area[1]) > 500_000 or image.mode != "RGB":
        return None
    with image.crop(area) as crop:
        rgb = np.asarray(crop)
    colourful = np.ptp(rgb, axis=2) >= 25
    if not colourful.any():
        return None
    _, labels, stats, _ = cv2.connectedComponentsWithStats(colourful.astype(np.uint8), connectivity=8)
    x, y = area[:2]
    l, t, r, b = source_box
    source = np.zeros(colourful.shape, bool)
    source[max(0,t-y):min(source.shape[0],b-y), max(0,l-x):min(source.shape[1],r-x)] = True
    inside = np.bincount(labels[source], minlength=len(stats))
    sizes = stats[:, cv2.CC_STAT_AREA]
    boxes = stats[:, cv2.CC_STAT_WIDTH] * stats[:, cv2.CC_STAT_HEIGHT]
    protected = ((inside > 0) & (sizes - inside >= 12) & (sizes >= 22)
                 & (sizes <= .2 * colourful.size) & (sizes < .48 * boxes))
    protected[0] = False
    return protected[labels] if protected.any() else None
