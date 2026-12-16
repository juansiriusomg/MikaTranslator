"""Reversible grouping of OCR regions for the regional editor."""

from __future__ import annotations

import copy
import uuid

from .sfx import normalize_effect


_TRANSLATION = (
    'translation', 'initial_translation', 'translated_from', 'translation_engine',
    'manual_translation', 'request_alternative', 'alternative', 'review', 'reviewer',
    'name_evidence', 'model_draft', 'refresh_names', 'refresh_translation',
    'sfx_review', 'sfx_hold', 'sfx_style_guess',
    'scene_line', 'scene_hints', 'visual_directive', 'join_next', 'continuity', 'editorial',
    'editorial_preserve', 'preserved_reason', 'semantic_review', 'concise_translation', 'concise_review', 'ocr_second_pass',
)


def _geometry(region: dict, page_size: tuple[int, int]):
    glyphs = region.get('glyph_boxes') or ()
    polygons = region.get('polygons') or ()
    if not glyphs:
        glyphs = [region.get('box')] if region.get('original') else []
    boxes = [(list(box), polygons[i] if i < len(polygons) else None) for i, box in enumerate(glyphs)
             if _valid_box(box, page_size)]
    return boxes


def _valid_box(value, size) -> bool:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return False
    if not all(isinstance(number, int) for number in value):
        return False
    x0, y0, x1, y1 = value
    return 0 <= x0 < x1 <= size[0] and 0 <= y0 < y1 <= size[1]


def _common(parts: list[dict], key: str, default):
    values = {part.get(key, default) for part in parts}
    return next(iter(values)) if len(values) == 1 else default


def join_fragments(parts: list[dict], size: tuple[int, int]) -> dict | None:
    if len(parts) < 2 or not all(_valid_box(part.get('box'), size) for part in parts):
        return None
    lead = copy.deepcopy(parts[0])
    lead['joined_regions'] = copy.deepcopy(parts)
    bounds = [part['box'] for part in parts]
    lead['box'] = [min(box[0] for box in bounds), min(box[1] for box in bounds),
                   max(box[2] for box in bounds), max(box[3] for box in bounds)]
    lead['language'] = _common(parts, 'language', 'auto')
    lead['panel_id'] = _common(parts, 'panel_id', None)
    if not lead['panel_id'] or any(part.get('panel_box') != lead.get('panel_box') for part in parts):
        lead.pop('panel_box', None)
    lead['kind'] = _common(parts, 'kind', '')
    lead['confidence'] = None
    text = [part.get('original', '') for part in parts if part.get('original')]
    separator = '' if lead['language'] == 'ja' and lead['kind'] in ('sfx', 'art_text') else '\n'
    lead['original'] = separator.join(text)
    lead['raw_ocr'] = separator.join(part.get('raw_ocr', part.get('original', '')) for part in parts)
    geometry = [item for part in parts for item in _geometry(part, size)]
    lead['glyph_boxes'] = [box for box, _ in geometry]
    lead['polygons'] = [polygon for _, polygon in geometry]
    lead['skip'] = all(part.get('skip') for part in parts)
    for key in (*_TRANSLATION, 'detected_style', 'flags', 'ocr_candidate', 'ocr_candidate_engine', 'ocr_secondary_status'):
        lead.pop(key, None)
    if all(part.get('translation') for part in parts) and any(part.get('manual_translation') for part in parts):
        lead['translation'] = '\n'.join(part['translation'] for part in parts)
        lead['translated_from'] = lead['original']
        lead['manual_translation'] = True
    return lead


def fragment_boxes(region: dict, size: tuple[int, int]):
    geometry = _geometry(region, size)
    if len(geometry) < 2:
        detected = region.get('detected_style') or {}
        geometry = [(list(box), None) for box in detected.get('fragments', ()) if _valid_box(box, size)]
    return geometry


def split_fragments(region: dict, size: tuple[int, int]) -> list[dict]:
    if region.get('joined_regions'):
        return copy.deepcopy(region['joined_regions'])
    geometry = fragment_boxes(region, size)
    if len(geometry) < 2:
        return []
    source = region.get('original', '')
    readings = source.splitlines()
    if len(readings) != len(geometry):
        kana = normalize_effect(source)
        readings = list(kana) if (region.get('kind') == 'sfx' and len(kana) == len(geometry)
                                   and all('\u30a0' <= char <= '\u30ff' for char in kana)) else []
    readings = readings or [''] * len(geometry)
    parts = []
    for index, ((box, polygon), reading) in enumerate(zip(geometry, readings, strict=True)):
        part = dict(id=region['id'] if index == 0 else uuid.uuid4().hex[:10], box=box, original=reading,
                    raw_ocr=reading, glyph_boxes=[box], polygons=[polygon], manual=True,
                    language=region.get('language', 'auto'), kind=region.get('kind', ''),
                    confidence=None, panel_id=region.get('panel_id'), skip=bool(region.get('skip')))
        if part['panel_id'] and region.get('panel_box'):
            part['panel_box'] = list(region['panel_box'])
        if not reading and source:
            part['ocr_candidate'] = source
            part['flags'] = ['Confirma qué texto corresponde al fragmento']
        parts.append(part)
    return parts
