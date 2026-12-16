"""Bounded recovery of audited text omissions using two local views of the source."""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
import unicodedata

import cv2
import numpy as np
from PIL import Image, ImageOps

from . import imaging
from .text_coverage import Box, overlap


_CODES = ("unread_balloon", "unread_art")
_CJK = re.compile(r"[\u3041-\u30fa\u3400-\u9fff々]")
_MARGINS = " 、。.!?！？…“”\"‘’"


@dataclass(frozen=True)
class _View:
    source: Box
    size: tuple[int, int]

    def box(self, box) -> list[int] | None:
        local = imaging._clip_box(box, *self.size)
        if local is None:
            return None
        x, y, right, bottom = self.source
        scale_x = (right - x) / self.size[0]
        scale_y = (bottom - y) / self.size[1]
        return [
            x + math.floor(local[0] * scale_x), y + math.floor(local[1] * scale_y),
            x + math.ceil(local[2] * scale_x), y + math.ceil(local[3] * scale_y),
        ]

    def polygon(self, coordinates) -> list[list[int]] | None:
        if not coordinates or len(coordinates) != 4:
            return None
        x, y, right, bottom = self.source
        scale_x = (right - x) / self.size[0]
        scale_y = (bottom - y) / self.size[1]
        return [
            [max(x, min(right - 1, x + round(left * scale_x))),
             max(y, min(bottom - 1, y + round(top * scale_y)))]
            for left, top in coordinates
        ]


def _area(box):
    return (box[2] - box[0]) * (box[3] - box[1])


def _portion_inside(inner, outer):
    width = min(inner[2], outer[2]) - max(inner[0], outer[0])
    height = min(inner[3], outer[3]) - max(inner[1], outer[1])
    return max(0, width) * max(0, height) / _area(inner)


def _iou(left, right):
    intersection = _portion_inside(left, right) * _area(left)
    return intersection / (_area(left) + _area(right) - intersection)


def _glyph_boxes(regions, size):
    for region in regions:
        for raw in region.get("glyph_boxes") or (region.get("box"),):
            box = imaging._clip_box(raw, *size)
            if box:
                yield box


def _canonical(value):
    normalized = unicodedata.normalize("NFKC", value).casefold().strip()
    return re.sub(r"\s+", "", normalized).strip(_MARGINS) if _CJK.search(normalized) else " ".join(
        normalized.strip(_MARGINS).split())


def _script_supported(text, language):
    characters = [character for character in text if character.isalnum()]
    if language == "ja" or language.startswith("zh"):
        count = sum(_CJK.fullmatch(character) is not None for character in characters)
        return count >= 2 and count >= .65 * len(characters)
    if language == "en":
        letters = sum(unicodedata.name(character, "").startswith("LATIN") for character in characters)
        return letters >= 3 and letters >= .72 * len(characters)
    return False


def _map_region(region, view):
    overall = view.box(region.get("box"))
    if overall is None:
        return None
    glyph_boxes = [view.box(box) for box in region.get("glyph_boxes") or (region["box"],)]
    if any(box is None for box in glyph_boxes):
        return None
    geometry = {
        "box": overall, "glyph_boxes": glyph_boxes, "panel_id": None,
        "polygons": [view.polygon(polygon) for polygon in region.get("polygons", ())],
    }
    if region.get("furigana"):
        geometry["furigana"] = [
            reading | {"box": view.box(reading["box"]), "base_box": view.box(reading["base_box"])}
            for reading in region["furigana"]
        ]
    if region.get("detected_style"):
        style = region["detected_style"]
        geometry["detected_style"] = style | {"fragments": [view.box(box) for box in style.get("fragments", ())]}
    mapped = region | geometry
    # A crop's local frames do not describe the panels on the source page.
    mapped.pop("panel_box", None)
    return mapped


def _regions_in_view(image, box, direction, source, alternate, invert=False):
    side = min(box[2] - box[0], box[3] - box[1])
    margin = min(45, max(8, round((.23 if alternate else .13) * side)))
    extent = imaging._expanded(box, margin, margin, image.size)
    with image.crop(extent) as original:
        width, height = original.size
        zoom = min(2.0, max(1, 300 / max(width, height))) * (1.30 if alternate else 1.0)
        zoom = min(zoom, 896 / max(width, height), math.sqrt(600_000 / (width * height)))
        with original.resize((max(1, round(width * zoom)), max(1, round(height * zoom))),
                             Image.Resampling.LANCZOS) as resized:
            if invert:
                with ImageOps.grayscale(resized) as gray, ImageOps.invert(gray) as positive:
                    with (ImageOps.autocontrast(positive, cutoff=1) if alternate else positive.copy()) as view_image:
                        regions = imaging.detect_regions(view_image, direction, source, hybrid=False)
            elif alternate:
                with ImageOps.grayscale(resized) as gray, ImageOps.autocontrast(gray, cutoff=1) as contrasted:
                    regions = imaging.detect_regions(contrasted, direction, source, hybrid=False)
            else:
                regions = imaging.detect_regions(resized, direction, source, hybrid=False)
            view = _View(extent, resized.size)
    return [mapped for region in regions if (mapped := _map_region(region, view)) is not None]


def _textual_views(regions, candidate, code, source):
    choices = []
    for region in regions:
        original = _canonical(region.get("original") or "")
        language = source or (region.get("language") or "").lower()
        confidence = region.get("confidence")
        box = region["box"]
        minimum = .86 if code == "unread_art" else .79
        if (not isinstance(confidence, (int, float)) or not math.isfinite(confidence)
                or confidence < minimum or not _script_supported(original, language)):
            continue
        if _portion_inside(box, candidate) < .86 or _area(box) >= .93 * _area(candidate):
            continue
        if code == "unread_balloon" and region.get("kind") not in ("dialogue", "narration"):
            continue
        choices.append((original, language, confidence, region))
    return choices


def _has_ink(image, region, canonical):
    character_count = sum(character.isalnum() for character in canonical)
    minimum_components = max(2, min(7, math.ceil(.32 * character_count)))
    segments = region.get("glyph_boxes") or [region["box"]]
    components = 0
    for box in segments:
        with image.crop(box).convert("L") as sample:
            sample.thumbnail((448, 448), Image.Resampling.LANCZOS)
            gray = np.asarray(sample)
        height, width = gray.shape
        if min(height, width) < 5 or np.ptp(gray) < 35:
            return False
        threshold, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        segment_components = 0
        for ink in (gray <= threshold, gray > threshold):
            if not .018 <= float(ink.mean()) <= .64:
                continue
            _, _, stats, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8))
            interior = sum(0 < x < width - w and 0 < y < height - h and w >= 2 and h >= 3
                           and 5 <= area <= .31 * width * height
                           for x, y, w, h, area in stats[1:])
            segment_components = max(segment_components, interior)
        if not segment_components:
            return False
        components += segment_components
    return minimum_components <= components <= 6 * character_count + 10


def _findings_to_try(findings, size, limit):
    selected = []
    for code in _CODES:
        for finding in findings:
            if finding.get("code") != code or finding.get("region_id"):
                continue
            box = imaging._clip_box(finding.get("box"), *size)
            if (box is None or min(box[2] - box[0], box[3] - box[1]) < 14
                    or _area(box) > .22 * size[0] * size[1]
                    or any(overlap(box, previous) >= .68 for _, previous in selected)):
                continue
            selected.append((code, box))
            if len(selected) == limit:
                return selected
    return selected


def recover_missing_regions(original: Image.Image, known_regions: list[dict], findings, *, reading_order: str,
                            source_language: str = "auto", checkpoint=None, limit: int = 3, budget: int | None = None
                            ) -> tuple[list[dict], list[dict]]:
    """Return new corroborated OCR regions and a reason for each attempted finding."""
    accepted, attempts = [], []
    existing_boxes = [(region.get("id"), box) for region in known_regions
                      for box in _glyph_boxes([region], original.size)]
    existing_ids = {region.get("id") for region in known_regions}
    next_id = 1
    fixed_source = imaging._manual_language(source_language).lower()
    limit = min(3, limit) if budget is None else min(12, budget)
    if limit <= 0 or fixed_source not in ("", "ja", "en"):
        return accepted, attempts
    findings = tuple(findings)
    placeholders = {region["id"]: region for region in known_regions if region.get("id")
                    and not (region.get("original") or "").strip() and not (region.get("translation") or "").strip()
                    and not any(region.get(k) for k in ("manual", "manual_translation", "skip", "font_path",
                                                         "font_size", "offset_x", "offset_y", "protected_boxes"))}
    replace_empty = {tuple(f["box"]): f["replace_empty"] for f in findings if f.get("box")
                     and f.get("code") == "unread_balloon" and f.get("replace_empty") in placeholders}
    reverse = {tuple(f["box"]) for f in findings if f.get("box") and f.get("polarity") == "dark"
               and f.get("code") == "unread_balloon"}
    for code, candidate in _findings_to_try(findings, original.size, limit):
        info = {"code": code, "box": list(candidate), "status": "rejected", "reason": "ocr_unconfirmed"}
        invert = code == "unread_balloon" and candidate in reverse
        if invert:
            info["polarity"] = "dark"
        attempts.append(info)
        views = []
        for alternate in (False, True):
            if checkpoint is not None:
                checkpoint()
            try:
                view = _regions_in_view(original, candidate, reading_order, source_language, alternate, invert)
            except Exception as error:
                info.update(reason="ocr_failed", error=type(error).__name__)
                break
            view = _textual_views(view, candidate, code, fixed_source)
            if not view:
                break
            views.append(view)
        if len(views) != 2:
            continue
        matched = [(min(confidence, second_confidence), item, text)
                   for text, language, confidence, item in views[0]
                   for second_text, second_language, second_confidence, second in views[1]
                   if text == second_text and language == second_language and _iou(item["box"], second["box"]) >= .48]
        matched.sort(key=lambda match: match[0], reverse=True)
        if not matched:
            info["reason"] = "readings_disagree"
            continue
        for confidence, region, text in matched:
            glyphs = list(_glyph_boxes([region], original.size))
            replace = replace_empty.get(candidate) if code == "unread_balloon" else None
            if replace and not any(owner == replace and overlap(region["box"], known) >= .48
                                   for owner, known in existing_boxes):
                info["reason"] = "empty_box_mismatch"
                continue
            if any(overlap(box, known) >= .16 for box in glyphs for owner, known in existing_boxes
                   if not replace or owner != replace):
                info["reason"] = "existing_overlap"
                continue
            if not _has_ink(original, region, text):
                info["reason"] = "ink_unverified"
                continue
            if replace:
                identifier = replace
                info["replaced_empty"] = True
            else:
                identifier = f"recovered-{next_id:04d}"
                while identifier in existing_ids:
                    next_id += 1
                    identifier = f"recovered-{next_id:04d}"
                next_id += 1
            kind = "dialogue" if code == "unread_balloon" else region.get("kind")
            if code == "unread_art" and kind not in ("art_text", "sfx"):
                kind = "art_text"
            result = region | {
                "id": identifier, "confidence": round(confidence, 4), "kind": kind,
                "ocr_recovery": {"code": code, "box": list(candidate), "corroborating_views": 2},
            }
            if replace:
                result["ocr_recovery"]["replaced_empty"] = True
            accepted.append(result)
            existing_ids.add(identifier)
            existing_boxes.extend((identifier, glyph) for glyph in glyphs)
            info.update(status="accepted", reason="corroborated", region_id=identifier, confidence=result["confidence"])
            break
    if accepted:
        panels = imaging.detect_panels(original, reading_order)
        for region in accepted:
            imaging._assign_panel(region, panels)
    return accepted, attempts


def merge_recovered_regions(existing: list[dict], recovered: list[dict], size: tuple[int, int],
                            direction: str) -> list[dict]:
    """Insert at page reading positions without reordering already registered regions."""
    registered = {region["id"] for region in existing}
    replacements = {r["id"]: r for r in recovered if r["id"] in registered
                    and (r.get("ocr_recovery") or {}).get("replaced_empty")}
    existing = [replacements.get(region["id"], region) for region in existing]
    recovered = [region for region in recovered if region["id"] not in registered]
    ordered = imaging._order_rows(
        [(box, region) for region in [*existing, *recovered]
         if (box := imaging._clip_box(region.get("box"), *size)) is not None],
        imaging._right_to_left(direction),
    )
    after = {identifier: [] for identifier in registered}
    after[None] = []
    anchor = None
    for region in ordered:
        if region["id"] in registered:
            anchor = region["id"]
        else:
            after[anchor].append(region)
    return [*after[None], *(item for region in existing for item in (region, *after[region["id"]]))]
