"""Corroborate a clipped kana effect with two isolated-ink recrops."""

from __future__ import annotations

import re

import cv2
import numpy as np

from .sfx import normalize_effect, recognize_effect


_SHORT_KANA = re.compile(r"[ァ-ヺー]{3,6}")


def clipped_effect_candidate(region):
    text = normalize_effect(region.get("original", ""))
    width = region["box"][2] - region["box"][0]
    height = region["box"][3] - region["box"][1]
    return (region.get("kind") in ("art_text", "unknown") and region.get("language") == "ja"
            and not region.get("vertical") and (region.get("confidence") or 0) >= .76
            and _SHORT_KANA.fullmatch(text) is not None and not recognize_effect(text)
            and 28 <= height <= 200 and 2.45 * height <= width <= 680)


def _isolated_ink(binary, glyph_height):
    _, components, stats, _ = cv2.connectedComponentsWithStats(binary.astype(np.uint8), connectivity=8)
    x, y, w, h, area = stats.T
    keep = ((x > 1) & (y > 1) & (x+w < binary.shape[1]-1) & (y+h < binary.shape[0]-1)
            & (area >= max(6, glyph_height // 19)))
    keep[0] = False
    return keep[components]


def _spans(mask, glyph_height):
    columns = np.flatnonzero(np.any(mask, axis=0))
    projected = np.split(columns, np.flatnonzero(np.diff(columns) > max(4, glyph_height//11)) + 1)
    bounds = []
    for group in projected:
        if not len(group):
            continue
        left, right = int(group[0]), int(group[-1])+1
        rows = np.flatnonzero(np.any(mask[:,left:right], axis=1))
        top, bottom = int(rows[0]), int(rows[-1])+1
        if (.13*glyph_height <= right-left <= 1.05*glyph_height
                and .16*glyph_height <= bottom-top <= .90*glyph_height):
            bounds.append((left,top,right,bottom))
    return bounds


def _aligned(bounds, anchor, missing):
    left, _, right, _ = anchor
    centers = [(x+r)/2 for x, _, r, _ in bounds]
    return ((centers[0] < left <= centers[1] and centers[-1] <= right) if missing=="left"
            else (left <= centers[0] and centers[-2] <= right < centers[-1]))


def recover_clipped_effect(image, region, recognize, *, neighbors=(), checkpoint=None):
    """Return an extra kana and independent geometry, or retain the original reading."""
    text = normalize_effect(region["original"])
    left, top, right, bottom = region["box"]
    height = bottom-top
    xpad, ypad = round(.60*height), max(5, round(.10*height))
    x0, y0, x1, y1 = max(0,left-xpad), max(0,top-ypad), min(image.width,right+xpad), min(image.height,bottom+ypad)
    if (x1-x0)*(y1-y0)>155_000:
        return None
    with image.crop((x0,y0,x1,y1)).convert("L") as chip:
        gray = np.asarray(chip)
    dark, light = np.quantile(gray, (.15,.85))
    polarities = (("dark", (int(dark)-60,int(dark)-32)), ("light", (int(light)+36,int(light)+20)))
    for polarity, thresholds in polarities:
        if not all(5 <= level <= 250 for level in thresholds):
            continue
        readings = []
        for level in thresholds:
            binary = (gray <= level) if polarity=="dark" else (gray >= level)
            mask = _isolated_ink(binary,height)
            if not .015 <= float(np.mean(mask)) <= .34:
                break
            bounds = _spans(mask,height)
            if len(bounds) != len(text)+1:
                break
            if checkpoint is not None:
                checkpoint()
            raster = cv2.cvtColor(np.where(mask,0,255).astype(np.uint8),cv2.COLOR_GRAY2BGR)
            trial, confidence = recognize(raster)
            normalized = normalize_effect(trial)
            if (confidence < .86 or len(normalized)!=len(text)+1 or not recognize_effect(normalized)
                    or not (normalized[1:]==text or normalized[:-1]==text)):
                break
            missing = "left" if normalized[1:]==text else "right"
            absolute = [(a+x0,b+y0,c+x0,d+y0) for a,b,c,d in bounds]
            if not _aligned(absolute,region["box"],missing):
                break
            readings.append((normalized,confidence,absolute))
        if len(readings)!=2 or readings[0][0]!=readings[1][0]:
            continue
        paired = zip(readings[0][2],readings[1][2],strict=True)
        if any(max(abs(x-y) for x,y in zip(first,second,strict=True)) > max(6,height*.09) for first,second in paired):
            continue
        margin = max(5,round(height*.095))
        boxes = [(max(x0,a-margin),max(y0,b-margin),min(x1,c+margin),min(y1,d+margin))
                 for a,b,c,d in readings[1][2]]
        if any(min(c,r)>max(a,l) and min(d,bottom_)>max(b,top_)
               for a,b,c,d in boxes for l,top_,r,bottom_ in neighbors):
            continue
        return readings[0][0],round(min(item[1] for item in readings),4),boxes,polarity
    return None
