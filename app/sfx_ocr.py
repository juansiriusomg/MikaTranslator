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

_LARGE_KANA = {"ヤ":"ャ", "ユ":"ュ", "ヨ":"ョ", "ツ":"ッ", "ア":"ァ", "イ":"ィ", "ウ":"ゥ", "エ":"ェ", "オ":"ォ"}


def small_kana_candidate(region):
    text = normalize_effect(region.get("original", ""))
    if (region.get("kind") not in ("art_text", "unknown") or region.get("language") != "ja"
            or (region.get("confidence") or 0) < .75 or not _SHORT_KANA.fullmatch(text) or recognize_effect(text)):
        return None
    candidates = {text[:i] + _LARGE_KANA[letter] + text[i+1:] for i, letter in enumerate(text[1:],1)
                  if letter in _LARGE_KANA}
    actual = [value for value in candidates if recognize_effect(value)]
    return actual[0] if len(actual) == 1 else None


def corroborate_small_kana(image, region, candidate, recognize, *, checkpoint=None):
    """Verify a possible full-size kana confusion in a perspective-corrected crop."""
    from rapidocr.utils.process_img import get_rotate_crop_image

    polygons = region.get("polygons") or []
    if len(polygons) != 1:
        return None
    left, top, right, bottom = region["box"]
    if (right-left)*(bottom-top) > 180_000:
        return None
    with image.crop((left,top,right,bottom)).convert("RGB") as raster:
        pixels = cv2.cvtColor(np.asarray(raster),cv2.COLOR_RGB2BGR)
    points = np.asarray(polygons[0],dtype=np.float32) - np.asarray((left,top),dtype=np.float32)
    if points.shape != (4,2) or not np.isfinite(points).all():
        return None
    chip = get_rotate_crop_image(pixels, points)
    if min(chip.shape[:2]) < 22:
        return None
    gray = cv2.cvtColor(chip,cv2.COLOR_BGR2GRAY)
    dark, light = np.quantile(gray,(.15,.85))
    masks = (gray <= int(dark)-45, gray >= int(light)+18)
    verified, visible = [], np.zeros_like(gray,dtype=bool)
    for binary in masks:
        isolated = _isolated_ink(binary,gray.shape[0])
        if not .018 <= float(np.mean(isolated)) <= .37:
            return None
        if checkpoint is not None:
            checkpoint()
        placed = cv2.cvtColor(np.where(isolated,0,255).astype(np.uint8),cv2.COLOR_GRAY2BGR)
        written, score = recognize(placed)
        if normalize_effect(written) != candidate or score < .86:
            return None
        verified.append(score)
        visible |= isolated

    confidence = round(min(verified),4)
    width = int(max(np.linalg.norm(points[0]-points[1]),np.linalg.norm(points[2]-points[3])))
    height = int(max(np.linalg.norm(points[0]-points[3]),np.linalg.norm(points[1]-points[2])))
    if height >= 1.5*width or gray.shape != (height,width):
        return confidence, polygons[0]
    ink_x, ink_y, ink_w, ink_h = cv2.boundingRect(visible.astype(np.uint8))
    margin = max(5, min(13, height//12))
    l, t = max(0,ink_x-margin), max(0,ink_y-margin)
    r, b = min(width-1,ink_x+ink_w+margin), min(height-1,ink_y+ink_h+margin)
    grid = np.array([[0,0],[width,0],[width,height],[0,height]], dtype=np.float32)
    refined = np.array([[[l,t],[r,t],[r,b],[l,b]]], dtype=np.float32)
    inverse = cv2.getPerspectiveTransform(grid,points)
    restored = cv2.perspectiveTransform(refined,inverse)[0] + np.float32((left,top))
    return confidence, np.rint(restored).astype(int).tolist()
