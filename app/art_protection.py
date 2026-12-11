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
    if not protected.any():
        return None
    traced = protected[labels]
    yy, xx = np.nonzero(traced)
    if len(xx) < 35:
        return traced
    points = np.column_stack((xx,yy)).astype(np.float32)
    vx, vy, cx, cy = cv2.fitLine(points,cv2.DIST_L1,0,.03,.03).reshape(-1)
    distances = np.abs((xx-cx)*vy-(yy-cy)*vx)
    if np.quantile(distances,.82) > 2.1 or max(np.ptp(xx),np.ptp(yy)) < 40:
        return traced
    colour = np.median(rgb[traced],axis=0)
    similar = np.max(np.abs(rgb.astype(np.int16) - colour),axis=2) <= 23
    ys, xs = np.ogrid[:source.shape[0],:source.shape[1]]
    along = np.abs((xs-cx)*vy-(ys-cy)*vx) <= 3.25
    return traced | (along & colourful & similar)
