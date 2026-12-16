"""Independent visual checks and conservative, mask-bounded recovery of a page.

The renderer owns typography. The supervisor reads the actual emitted layers,
compares them with source and destination pixels, and may request a fresh layout.
Model hints select evidence to inspect. They never supply pixels, boxes or text.
"""
from __future__ import annotations

import base64
import binascii
from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
import re
import unicodedata
import zlib

import cv2
import numpy as np
from PIL import Image

from . import imaging
from .balloon_inventory import inventory, include_omissions
from .language_checks import missing_negation


_MESSAGES = {
    'untranslated': ('restore_translation', 'Hay contenido narrativo sin traducir o sin colocar.'),
    'source_ink': ('adjust_mask', 'Se conserva tinta del texto de origen.'),
    'illegible': ('change_contrast', 'El texto compuesto tiene muy poco contraste.'),
    'truncated': ('recompose', 'Faltan caracteres o píxeles del texto compuesto.'),
    'overflow': ('fit_interior', 'La tinta de las letras invade el borde del globo.'),
    'imbalance': ('recenter', 'La rotulación está muy desplazada respecto al cuerpo del globo.'),
    'collision': ('relocate', 'Se detectó una intersección de capas de tinta.'),
    'missing_symbol': ('protect_symbol', 'Se modificó un símbolo protegido.'),
    'wrong_category': ('check_category', 'La función narrativa contradice el estilo elegido.'),
    'font': ('change_font', 'La fuente no cubre el texto necesario.'),
    'small_text': ('increase_size', 'El tamaño de letra quedó por debajo del mínimo de lectura.'),
    'bad_repair': ('adjust_mask', 'El parche forma una mancha que no concuerda con el papel vecino.'),
    'wrong_dialogue': ('check_translation', 'Hay una discrepancia con el original o el diálogo verificado.'),
    'residual_name': ('resolve_identity', 'Se conservan caracteres japoneses en el texto español.'),
    'outside': ('restore_original', 'Se modificaron píxeles fuera de las capas autorizadas.'),
    'incomplete_layers': ('check_masks', 'No se pudieron verificar todas las máscaras de composición.'),
}
_CJK = re.compile(r'[\u3040-\u30ff\u3400-\u9fff]')
_SYMBOLS = '♥♡★☆❤♪♫♦♣♠✦✧'
_MANUAL = ('manual', 'manual_translation', 'font_size', 'font_path', 'italic', 'bold', 'outline',
           'offset_x', 'offset_y', 'mask_margin', 'repair_complex', 'complex_repair')


def _canonical(s, symbols=False):
    value = unicodedata.normalize('NFKC', s or '').casefold()
    value = re.sub(r'[-\u00ad][ \t]*\r?\n', '', value)
    return ''.join(c for c in value if not c.isspace() and c not in '\u00ad\ufe0f'
                   and not (symbols and c in _SYMBOLS))


def _letters(s):
    return ''.join(c for c in _canonical(s) if c.isalnum())


def _finding(code, key, box, **measurements):
    action, message = _MESSAGES[code]
    return {'region_id': key, 'box': list(box), 'code': code, 'message': message, 'action': action,
            'measurements': measurements}


def _limit(options, name, default, cap):
    value = options.get(name, default)
    return max(0, min(value, cap)) if isinstance(value, int) else default


def record_layer(trace, region_id, box, mask, kind):
    """Keep exact alpha only for this render. JSON-safe even during interruption."""
    x0, y0, x1, y1 = map(int, box)
    array = np.asarray(mask)
    if kind not in ('repair', 'text', 'symbol') or array.shape != (y1-y0, x1-x0):
        trace['_layer_error'] = True
        return
    if not array.any():
        return
    if array.max() == 1:
        array = array.astype(np.uint8)*255
    x, y, w, h = cv2.boundingRect((array != 0).astype(np.uint8))
    alpha = np.ascontiguousarray(array[y:y+h, x:x+w], dtype=np.uint8)
    encoded = base64.b64encode(zlib.compress(alpha.tobytes(), 1)).decode('ascii')
    trace.setdefault('_layers', []).append([str(region_id), kind, [x0+x, y0+y, x0+x+w, y0+y+h], encoded])


@dataclass
class _Layer:
    kind: str
    box: tuple
    alpha: np.ndarray

    def intersection(self, box):
        x0, y0, x1, y1 = self.box
        a, b, c, d = box
        l, t, r, bottom = max(a,x0), max(b,y0), min(c,x1), min(d,y1)
        if l < r and t < bottom:
            yield (np.s_[t-b:bottom-b, l-a:r-a], self.alpha[t-y0:bottom-y0, l-x0:r-x0])

    def overlaps(self, other):
        return any(np.any((values != 0) & (other.alpha[window] != 0))
                   for window, values in self.intersection(other.box))

    def paste(self, target, source):
        with Image.fromarray((self.alpha > 0).astype('uint8') * 255) as support, source.crop(self.box) as patch:
            target.paste(patch, self.box[:2], support)


def _take_layers(trace, shape):
    requested = trace.pop('_capture_layers', False)
    complete = requested and not trace.get('_layer_error', False)
    trace.pop('_layer_error', None)
    by_id = defaultdict(list)
    for record in trace.pop('_layers', ()):
        if not isinstance(record, (list, tuple)) or len(record) != 4:
            complete = False
            continue
        key, kind, box, code = record
        clipped = imaging._clip_box(box, *shape)
        if not clipped or list(clipped) != box or kind not in ('text', 'repair', 'symbol'):
            complete = False
            continue
        w, h = box[2]-box[0], box[3]-box[1]
        try:
            stream = zlib.decompressobj()
            raw = stream.decompress(base64.b64decode(code, validate=True), w*h + 1)
        except (ValueError, TypeError, binascii.Error, zlib.error):
            complete = False
            continue
        if len(raw) != w*h or not stream.eof or stream.unused_data:
            complete = False
            continue
        by_id[key].append(_Layer(kind, clipped, np.frombuffer(raw, dtype='uint8').reshape(h, w)))
    for item in trace.get('render', []):
        layers = by_id[item['region_id']]
        if (not any(layer.kind == 'text' for layer in layers)
                or (item.get('mask_box') and not any(layer.kind == 'repair' for layer in layers))
                or (item.get('symbol_move') and sum(layer.kind == 'symbol' for layer in layers) != 2)):
            complete = False
    if by_id.keys() - {item['region_id'] for item in trace.get('render', [])}:
        complete = False
    return by_id, complete


def _restore_exterior(original, output, layers, checkpoint, preserved=()):
    """Compare every channel in strips without allocating full-page working arrays."""
    width, height = original.size
    count = 0
    for y in range(0, height, 384):
        if checkpoint:
            checkpoint()
        box = (0, y, width, min(y+384, height))
        with original.crop(box).convert('RGB') as before, output.crop(box).convert('RGB') as after:
            changed = np.any(np.asarray(before) != np.asarray(after), axis=2)
            outside = changed.copy() if preserved else changed
            for records in layers.values():
                for layer in records:
                    for part, alpha in layer.intersection(box):
                        outside[part] &= alpha == 0
            # An over-wide repair is not proof of ownership. A preserved source
            # has precedence even if another layer claims these very pixels.
            for left, top, right, bottom in preserved:
                if top < box[3] and y < bottom:
                    area = np.s_[max(top-y, 0):bottom-y, left:right]
                    outside[area] = changed[area]
            if outside.any():
                count += int(outside.sum())
                with Image.fromarray(outside) as holes:
                    output.paste(before, box[:2], holes)
    return count


def _symbol_damage(original, output, item):
    move = item.get('symbol_move')
    if move:
        src = imaging._clip_box(move.get('source'), *original.size)
        dst = imaging._clip_box(move.get('destination'), *output.size)
        if (not src or not dst or list(src) != list(move['source']) or list(dst) != list(move['destination'])
                or (src[2]-src[0], src[3]-src[1]) != (dst[2]-dst[0], dst[3]-dst[1])
                or list(dst) not in [list(b) for b in item.get('symbol_boxes') or ()]):
            yield dst or src or tuple(item['text_box'])
            return
        with original.crop(src).convert('RGB') as before, output.crop(dst).convert('RGB') as after:
            if before.tobytes() != after.tobytes():
                yield dst
    for raw in item.get('symbol_boxes') or ():
        if not (box := imaging._clip_box(raw, *original.size)):
            continue
        if move and box == dst:
            continue
        with original.crop(box) as before, output.crop(box) as after:
            if not np.array_equal(np.asarray(before.convert('RGB')), np.asarray(after.convert('RGB'))):
                yield box


def _layer_contrast(output, layer):
    """Measure solid letter cores against nearby paper, including lost glyph sections."""
    with output.crop(layer.box).convert('L') as area:
        pixels = np.asarray(area)
    covered = layer.alpha != 0
    sample = pixels[~covered]
    core = pixels[layer.alpha >= 224]
    if len(core) < 15 or len(sample) < 10:
        return None
    lo, mid, hi = np.quantile(sample, (.15, .5, .85))
    if hi-lo > 28:
        return None
    delta = np.abs(core.astype(float) - mid)
    return float(np.median(delta)), float(np.mean(delta < 22))


def _repair_spot(output, layer, region_layers):
    x0,y0,x1,y1 = box = imaging._expanded(layer.box, 3, 3, output.size)
    if (x1-x0)*(y1-y0) > 1_600_000:
        return False
    with output.crop(box).convert('RGB') as tile:
        pixels = np.asarray(tile)
    mask = np.zeros(pixels.shape[:2], np.uint8)
    for window, values in layer.intersection(box):
        mask[window] = values > 0
    available = np.ones_like(mask, dtype=bool)
    for other in region_layers:
        if other is not layer:
            for window, values in other.intersection(box):
                available[window] &= values == 0
    ring = available & (cv2.dilate(mask, np.ones((5,5), np.uint8)) > mask)
    inside = available & (mask != 0)
    if ring.sum() < 18 or inside.sum() < 25:
        return False
    surround = pixels[ring]
    lo, mid, hi = np.quantile(surround, (.07, .5, .93), axis=0)
    if np.max(hi-lo) > 15:
        return False
    mismatch = np.max(np.abs(pixels[inside].astype(float) - mid), axis=1) > 50
    return bool(mismatch.mean() > .4 and mismatch.sum() >= 20)


def _semantic_checks(region, target):
    if region.get('manual_translation') or target != 'es':
        return []
    original = region.get('original') or ''
    translated = region.get('translation') or ''
    review = region.get('semantic_review') or {}
    problems = []
    if review.get('verified') and review.get('translation'):
        if _canonical(review.get('translation')) != _canonical(translated):
            problems.append('wrong_dialogue')
    if _CJK.search(translated) and region.get('language') in ('ja', 'en'):
        problems.append('residual_name')
    if region.get('language') in ('en', 'ja') and missing_negation(original, translated):
        problems.append('wrong_dialogue')
    if (region.get('kind') == 'sfx' and (region.get('editorial') or {}).get('category')
            in ('dialogue', 'narration', 'thought') and len(_letters(original)) >= 8):
        problems.append('wrong_category')
    return list(dict.fromkeys(problems))


def _inspect(original, output, region, item, outcome, layers, others, balloons, target):
    key = region['id']
    box = imaging._clip_box(region.get('box'), *original.size)
    if not box or region.get('skip') or region.get('editorial_preserve'):
        return []
    findings = []
    source = (region.get('original') or '').strip()
    translation = (region.get('translation') or '').strip()
    if not item:
        reason = (outcome or {}).get('reason')
        code = {'collision': 'collision', 'missing_font': 'font', 'layout': 'small_text',
                'symbol_unresolved': 'missing_symbol', 'protected_line': 'overflow'}.get(reason, 'untranslated')
        if _letters(source) or _letters(translation):
            findings.append(_finding(code, key, box, reason=reason))
        return findings

    def flag(code, **evidence):
        if not any(f['code'] == code for f in findings):
            findings.append(_finding(code, key, box, **evidence))

    for code in _semantic_checks(region, target):
        flag(code)
    removed_symbols = bool(item.get('symbol_boxes'))
    if 'rendered_text' in item and item['rendered_text'] is not None:
        rendered = _canonical(item['rendered_text'], removed_symbols)
        wanted = _canonical(translation, removed_symbols)
        if removed_symbols and rendered != wanted and not item.get('symbol_move'):
            # A detached punctuation line may carry the end of the sentence.
            # Rebuild its source association and check the crop's pixels below.
            from .expressive_symbols import split_symbols
            split = split_symbols(original, region)
            if (split.get('_detached_suffix') and split.get('protected_boxes') == item['symbol_boxes']
                    and rendered + _canonical(split['_detached_suffix']) == wanted):
                rendered = wanted
        if rendered != wanted:
            if rendered == wanted.replace('-', '') or rendered.replace('-', '') == wanted.replace('-', ''):
                pass
            elif _letters(rendered) != _letters(wanted):
                flag('truncated' if len(rendered) < len(wanted) else 'wrong_dialogue',
                     characters=len(rendered), expected=len(wanted))
            elif any(wanted.count(c) > rendered.count(c) for c in ['!', '?', '...', *_SYMBOLS]):
                flag('missing_symbol')
    if any(True for _ in _symbol_damage(original, output, item)):
        flag('missing_symbol')
    font_px = item.get('font_px')
    minimum = item.get('minimum_font_px') or min(22, max(10, int(max(original.size)*.0045)))
    if font_px and font_px < minimum and not region.get('font_size'):
        flag('small_text', font_px=font_px, minimum=minimum)
    if not translation and _letters(source):
        flag('untranslated')
    if not layers:
        return findings

    paper = [b for b in balloons if b.regions == [key] and imaging._contains(b.box, box)
             and imaging._area(b.box) > 1.3*imaging._area(box)]
    enclosure = min(paper, key=lambda b: imaging._area(b.box), default=None)
    for layer in layers:
        if layer.kind == 'repair':
            if _repair_spot(output, layer, layers):
                flag('bad_repair')
            continue
        if layer.kind != 'text':
            continue
        if enclosure and region.get('kind') in ('dialogue','narration','unknown'):
            outside = enclosure.ink_outside(layer.box, layer.alpha)
            if outside:
                flag('overflow', pixels=outside)
            elif enclosure.kind == 'dialogue' and not region.get('manual'):
                x0,y0,x1,y1 = enclosure.box
                a,b,c,d = layer.box
                displacement = max(abs((a+c)-(x0+x1))/(2*(x1-x0)), abs((b+d)-(y0+y1))/(2*(y1-y0)))
                if displacement > .33 and (c-a)*(d-b) < .28*(x1-x0)*(y1-y0):
                    flag('imbalance', shift=round(displacement,3))
        for other_id, record in others.items():
            if other_id == key:
                continue
            if any(o.kind in ('text', 'symbol') and layer.overlaps(o) for o in record):
                flag('collision', other=other_id)
        if region.get('kind') not in ('sfx', 'art_text') and not region.get('outline'):
            stats = _layer_contrast(output, layer)
            if stats:
                contrast, lost = stats
                if contrast < 42:
                    flag('illegible', contrast=round(contrast, 2))
                elif lost > .08:
                    flag('truncated', core_lost=round(lost, 3))
    return findings


def _post_ocr(output, item, region, checkpoint):
    """Read a risky line in its final pixels, without running detection again."""
    if checkpoint:
        checkpoint()
    box = imaging._clip_box(item.get('text_box'), *output.size)
    expected = _letters(region.get('translation'))
    key = region['id']
    metrics = {'region_id': key}
    if not box or len(expected) < 4 or (item.get('lines') or 1) != 1:
        metrics['status'] = 'unsuitable'
        return metrics, None
    extent = imaging._expanded(box, 3, 3, output.size)
    with output.crop(extent).convert('L') as gray:
        gray.thumbnail((1080, 220), Image.Resampling.LANCZOS)
        row = np.asarray(gray)
        if np.median(row) < 100:
            row = 255-row
        pixels = cv2.cvtColor(row, cv2.COLOR_GRAY2BGR)
    try:
        with imaging._OCR_LOCK:
            _, strings, scores = imaging._ocr_engine()(pixels, use_det=False, use_cls=False, use_rec=True)
    except (OSError, ValueError, RuntimeError, cv2.error) as error:
        metrics.update(status='unavailable', error=type(error).__name__)
        return metrics, None
    found = _letters(strings[0] if strings else '')
    confidence = float(scores[0]) if scores else 0.
    ratio = SequenceMatcher(None, expected, found, autojunk=False).ratio()
    metrics.update(status='match' if ratio >= .80 else 'unconfirmed', confidence=round(confidence, 3),
                   similarity=round(ratio, 3))
    if confidence >= .94 and len(found) >= 4 and ratio < .48:
        source = _letters(region.get('original'))
        code = 'source_ink' if source == found else 'wrong_dialogue'
        metrics['status'] = 'different'
        return metrics, _finding(code, key, box, ocr_similarity=round(ratio, 3))
    return metrics, None


class _NoExtraModels(Exception):
    """A bounded automatic retry can use the page image and classical masks only."""


def _refuse_extra_models(*_args):
    raise _NoExtraModels


def _retry_proposal(region, reasons, balloons):
    """Keep reviewed text fixed except for a caller-verified concise rendering."""
    if any(region.get(k) for k in _MANUAL) or region.get('skip') or region.get('editorial_preserve'):
        return None
    if not (region.get('translation') or '').strip():
        return None
    edited = dict(region)
    if 'wrong_category' in reasons:
        review = region.get('semantic_review') or {}
        category = (region.get('editorial') or {}).get('category')
        quote = _canonical(review.get('evidence'))
        expected = 'dialogue' if category == 'thought' else category
        if (not review.get('verified') or review.get('region_id') != region['id']
                or _canonical(review.get('translation')) != _canonical(region['translation'])
                or not quote or quote not in _canonical(region.get('original'))
                or not any(b.regions == [region['id']] and b.kind == expected
                           and imaging._contains(b.box, region['box']) for b in balloons)):
            return None
        edited['kind'] = expected
        return edited, 'verified_category'
    if ('collision' in reasons or 'small_text' in reasons) and region.get('concise_translation'):
        shorter = region['concise_translation']
        review = region.get('concise_review') or {}
        if (review.get('verified') and review.get('region_id') == region['id']
                and review.get('decision') == 'correct' and review.get('translation') == shorter
                and isinstance(shorter, str) and 0 < len(shorter.strip()) < len(region['translation'])
                and not _CJK.search(shorter) and re.findall(r'\d+', shorter) == re.findall(r'\d+', region['translation'])):
            edited['translation'] = shorter.strip()
            edited['semantic_review'] = review
            return edited, 'verified_concise'
    if 'bad_repair' in reasons or 'source_ink' in reasons:
        edited['mask_margin'] = 1
        return edited, 'wider_ink'
    if 'illegible' in reasons:
        edited['outline'] = True
        return edited, 'contrast'
    if 'wrong_dialogue' in reasons and not (reasons - {'wrong_dialogue', 'residual_name'}):
        return None
    if reasons & {'small_text', 'truncated', 'untranslated', 'collision', 'imbalance', 'overflow', 'font', 'missing_symbol'}:
        return edited, 'isolated_reflow'
    return None


def _collision_group(key, layers):
    """Keep every touching owner together, including transitive contacts."""
    group = [key]
    for current in group:
        for other, records in layers.items():
            if other not in group and any(a.overlaps(b) for a in layers.get(current, ()) for b in records):
                group.append(other)
                if len(group) > 3:
                    return []
    return group


def _render_candidate(original, edited, regions, placements, target, checkpoint):
    """Recompose only the involved dialogue against all locked neighbouring ink."""
    blockers = []
    for line in regions:
        if line['id'] in edited:
            continue
        fixed = placements.get(line['id'], {})
        blocks = ([fixed['text_box']] if fixed.get('text_box') else
                  imaging._source_reservations(line, original.size))
        for box in [*blocks, *(fixed.get('symbol_boxes') or [])]:
            if imaging._clip_box(box, *original.size):
                blockers.append({'id': f'locked-{len(blockers)}', 'skip': True, 'box': box})
    trace = {'_capture_layers': True}
    try:
        candidate, warnings = imaging.render_page(
            original, [*edited.values(), *blockers], target_language=target, trace=trace, automatic_repair=True,
            prepare_repair=_refuse_extra_models, checkpoint=checkpoint)
    except _NoExtraModels:
        return None
    layers, complete = _take_layers(trace, original.size)
    if not complete or {item['region_id'] for item in trace.get('render', [])} != edited.keys():
        candidate.close()
        return None
    return candidate, trace, layers, warnings


def _attempt(original, output, regions, candidate, layers, balloons, placements, target, confirm_ocr, styles=None):
    """Validate all changed pixels, then replace only the old and new owned layer union."""
    edited, methods, rendered, trace, replacement, notes = candidate
    others = {rid: record for rid, record in layers.items() if rid not in edited}
    # Unplaced neighbours have no recorded alpha. Keep their originals locked
    # as well, including on retries performed by a future alternate renderer.
    locked = [box for r in regions if r['id'] not in edited and not others.get(r['id'])
              for box in imaging._source_reservations(r, original.size)]
    if any(np.any(alpha) for box in locked for key in edited for layer in replacement[key]
           for _, alpha in layer.intersection(box)):
        return 'protected_original', None
    # Reject the entire group if any old or new layer touches another owner.
    if any(old.overlaps(other) for key in edited for old in [*replacement[key], *layers.get(key, ())]
           for record in others.values() for other in record):
        return 'overlap', None
    for item in placements.values():
        for box in item.get('symbol_boxes') or []:
            if any(np.any(alpha) for key in edited for layer in replacement[key] for _, alpha in layer.intersection(box)):
                return 'protected_symbol', None
    entries = {e['region_id']: e for e in trace['render']}
    outcomes = {o['region_id']: o for o in trace['composition'] if o['region_id'] in edited}
    combined = others | replacement
    for key, region in edited.items():
        entry = entries[key]
        findings = _inspect(original, rendered, region, entry, outcomes[key], replacement[key], combined,
                            balloons, target)
        if findings:
            return findings[0]['code'], None
        if styles and key in styles:
            from .editorial_style import _FILES
            request = styles[key]
            if entry.get('font_file') != _FILES[request['family']] or entry.get('style') != request['style']:
                return 'style_unavailable', None
            old_size = placements.get(key, {}).get('font_px')
            if request['code'] == 'small_text' and old_size and entry.get('font_px', 0) <= old_size:
                return 'no_size_gain', None
        if methods[key] == 'contrast':
            layer = next((r for r in replacement[key] if r.kind == 'text'), None)
            stats = _layer_contrast(rendered, layer) if layer is not None else None
            if not stats or stats[0] < 60:
                return 'contrast_unconfirmed', None
            if styles and key in styles:
                styles[key]['contrast_after'] = round(stats[0], 2)
        if not confirm_ocr(rendered, entry, region):
            return 'ocr_unconfirmed', None
        if not any(r.kind == 'text' for r in replacement[key]):
            return 'empty_layer', None
        if not any(r.kind == 'repair' for r in replacement[key]) and region.get('glyph_boxes'):
            return 'no_repair', None
        if old := placements.get(key):
            if (methods[key] != 'verified_concise' and old.get('font_px') and entry.get('font_px')
                    and entry['font_px'] < .8 * old['font_px']):
                return 'smaller', None
    # Check source residual against the new image before committing any pixels.
    check = imaging.audit_page(original, rendered, [edited.get(r['id'], r) for r in regions], trace=trace)
    if any(issue['region_id'] in edited for issue in check):
        return 'source_ink', None
    # Clear every old layer first so restoring a second owner cannot erase a new letter.
    for key in edited:
        for layer in layers.get(key, ()):
            layer.paste(output, original)
    for key in edited:
        for layer in replacement[key]:
            layer.paste(output, rendered)
        entries[key]['recovered'] = True
        placements[key] = entries[key]
        layers[key] = replacement[key]
    return 'accepted', outcomes


def _suggestion_keys(suggestions, regions):
    from .visual_direction import PRESETS
    allowed = {r['id'] for r in regions}
    keys = {}
    if not isinstance(suggestions, (list, tuple)):
        return keys
    for item in suggestions[:128]:
        if not isinstance(item, dict) or item.keys() - {'region_id', 'code', 'style'}:
            continue
        key, code = item.get('region_id'), item.get('code')
        style = item.get('style')
        if (isinstance(key, str) and key in allowed and isinstance(code, str) and code in _MESSAGES
                and (style is None or isinstance(style,str) and style in PRESETS)):
            keys[key, code] = style
    return keys


def _suggest_style(region, preset, code):
    """Select a preset locally. No model-generated values enter font paths or geometry."""
    from .editorial_style import STYLES, _directive
    editorial = region.get('editorial') or {}
    source = (region.get('original') or '').strip()
    if (not source or not editorial or editorial.get('family') or any(region.get(k) for k in _MANUAL)
            or region.get('sfx_style') or any(region.get(k) is not None for k in ('sfx_rotation', 'sfx_curve'))
            or code not in ('small_text','font','truncated','overflow','collision','imbalance','illegible','wrong_category')):
        return None
    category = editorial.get('category')
    current = editorial.get('style')
    compatible = {'dialogue':('dialogue',), 'thought':('thought',), 'narration':('narration','sign'),
                  'handwritten':('note',), 'shout':('dialogue','vocal'), 'surprise':('dialogue','vocal'),
                  'impact':('sfx','emphasis'), 'motion':('motion',)}
    if category not in ('dialogue','thought','narration','sign','note','sfx','vocal','motion','emphasis','title'):
        return None
    if preset in compatible:
        if category not in compatible[preset]:
            return None
        if preset in ('shout','surprise','impact') and current != preset:
            return None
        style = preset
    elif preset in ('clear','contrast','straight'):
        if preset == 'straight' and category not in ('sfx','vocal','motion','emphasis'):
            return None
        if preset == 'contrast' and code != 'illegible':
            return None
        style = current if current in STYLES else ('narration' if category in ('narration','sign') else 'dialogue')
    else:
        return None
    profile = STYLES[style]
    directive = {'evidence':source[:120], 'style':style, 'family':profile.family,
                 'weight':700 if profile.bold else 400, 'italic':profile.italic}
    if preset == 'clear':
        directive.update(family='noto', weight=400, italic=False, intensity='low')
    elif preset == 'contrast':
        directive.update(outline=True, contrast='high', intensity='high')
    elif preset == 'straight':
        directive.update(rotation=0, curve=0)
    edited = region | {'editorial':editorial | {'style':style}, 'visual_directive':directive}
    if preset == 'contrast':
        # White outline pixels are intentional. Measure contrast on the new
        # layer in _attempt rather than classifying its outline as lost ink.
        edited['outline'] = True
    if not _directive(edited):
        return None
    return edited, {'preset':preset, 'code':code, 'style':style, 'family':directive['family']}


def supervise_page(original, output, regions, warnings, diagnostics, *, target_language='es', options=None,
                   suggestions=(), checkpoint=None):
    """Audit the page, recompose only independently verified defects and preserve the rest.

    Callers own both images. The output image is corrected in place. Regions and
    manual corrections stay immutable; accepted concise IDs are reported separately.
    """
    if original.size != output.size or original is output:
        raise ValueError('La auditoría necesita dos imágenes distintas con las mismas dimensiones.')
    options = options or {}
    warnings = list(warnings)
    requested = diagnostics.get('_capture_layers')
    layers, complete = _take_layers(diagnostics, original.size)
    placements = {e['region_id']: e for e in diagnostics.get('render', [])}
    outcomes = {e['region_id']: e for e in diagnostics.get('composition', [])}
    by_id = {region['id']: region for region in regions}
    preserved = [box for r in regions if r.get('skip') or
                 (r.get('editorial_preserve') and not r.get('manual_translation'))
                 for box in imaging._source_reservations(r, original.size)]
    candidates = _suggestion_keys(suggestions, regions)
    flagged = {key for key, _ in candidates}
    report = diagnostics['supervision'] = {'attempts': [], 'post_ocr': [], 'concise_applied': [], 'reclassified': {},
                                          'style_applied': {},
                                          'exact_layers': complete, 'restored_pixels': 0}
    if checkpoint:
        checkpoint()
    balloons = inventory(original, regions)
    checks = []
    restored_symbols = set()
    for key, item in placements.items():
        for box in _symbol_damage(original, output, item):
            checks.append(_finding('missing_symbol', key, box))
            if complete and not item.get('symbol_move') and not any(
                    np.any(alpha) for records in layers.values() for part in records
                    if part.kind in ('text', 'symbol') for _, alpha in part.intersection(box)):
                with original.crop(box) as patch:
                    output.paste(patch, box[:2])
                report['attempts'].append({'region_id': key, 'method': 'protect_symbol', 'result': 'accepted'})
                restored_symbols.add(key)
                item['recovered'] = True
    if complete:
        restored = _restore_exterior(original, output, layers, checkpoint, preserved)
        if restored:
            report['restored_pixels'] = restored
            checks.append(_finding('outside', None, (0,0,*output.size), pixels=restored))
            report['attempts'].append({'region_id': None, 'method': 'restore_original', 'result': 'accepted'})

    def evaluate(keys):
        return [issue for rid in keys for issue in _inspect(
            original, output, by_id[rid], placements.get(rid), outcomes.get(rid), layers.get(rid, ()),
            layers, balloons, target_language)]

    issues = evaluate(by_id)
    if requested and not complete:
        issues.append(_finding('incomplete_layers', None, (0,0,*original.size)))
    audit = include_omissions(imaging.audit_page(original, output, regions, trace=diagnostics), balloons)
    checks.extend(item for item in audit if not item.get('region_id'))
    issues.extend(_finding(item['code'], item['region_id'], item['box'])
                  if item['code'] in _MESSAGES else item for item in audit if item.get('region_id'))
    risky = flagged | {issue['region_id'] for issue in issues}
    eligible = [r for r in regions if r['id'] in placements and not r.get('manual')
                and (placements[r['id']].get('lines') or 1) == 1 and len(_letters(r.get('translation'))) >= 4
                and (r['id'] in risky or placements[r['id']].get('recovered') or
                     placements[r['id']].get('neural_repair'))]
    eligible.sort(key=lambda r: (r['id'] not in risky, r['id'] not in flagged))
    budget = _limit(options, 'supervision_retries', 3, 12) if complete else 0
    ocr_limit = _limit(options, 'post_ocr_budget', 2, 12)
    ocr_disputes = set()
    reserved = 0
    defects = defaultdict(set)
    for issue in issues:
        if issue.get('region_id') in by_id:
            defects[issue['region_id']].add(issue['code'])
    for region in eligible[:ocr_limit]:
        if len(report['post_ocr']) + reserved >= ocr_limit:
            break
        metrics, issue = _post_ocr(output, placements[region['id']], region, checkpoint)
        report['post_ocr'].append(metrics)
        if issue:
            issues.append(issue)
            key = region['id']
            ocr_disputes.add(key)
            defects[key].add(issue['code'])
            # A contradicted line cannot be published without an independent
            # rereading. Keep room for that before sampling lower-risk lines.
            if reserved < budget and _retry_proposal(region, defects[key], balloons):
                reserved += 1

    def confirm_ocr(rendered, item, region):
        if region['id'] not in ocr_disputes:
            return True
        if len(report['post_ocr']) >= ocr_limit:
            return False
        metrics, issue = _post_ocr(rendered, item, region, checkpoint)
        report['post_ocr'].append(metrics | {'stage':'retry'})
        return not issue and metrics['status'] == 'match'
    checks += issues
    report['initial'] = checks
    report['suggestions'] = [{'region_id': k, 'code': c, **({'style':candidates[k,c]} if candidates[k,c] else {}),
                              'corroborated': any(i.get('region_id') == k and i['code'] == c for i in checks)}
                             for k,c in sorted(candidates)]
    priority = sorted(defects, key=lambda k: (
        (by_id[k].get('editorial') or {}).get('priority') != 'required',
        k not in flagged, not bool(defects[k] & {'overflow','collision','truncated','bad_repair'})))
    accepted = set()
    tried = set()
    for key in priority:
        if budget <= 0:
            break
        if key in tried:
            continue
        if checkpoint:
            checkpoint()
        group = _collision_group(key, layers) if 'collision' in defects[key] else [key]
        if not group or any(k in tried or k not in by_id for k in group):
            continue
        tried.update(group)
        proposals = {k: _retry_proposal(by_id[k], defects[k], balloons) for k in group}
        if not all(proposals.values()):
            continue
        ordinary = {k: proposal[0] for k, proposal in proposals.items()}
        methods = {k: proposal[1] for k, proposal in proposals.items()}
        method = 'joint_reflow' if len(group) > 1 else methods[key]
        styled, requests = dict(ordinary), {}
        for k in group:
            if methods[k] not in ('isolated_reflow', 'contrast', 'verified_category'):
                continue
            for code in sorted(defects[k]):
                preset = candidates.get((k,code))
                prior = by_id[k] if methods[k] == 'contrast' else ordinary[k]
                proposed = _suggest_style(prior, preset, code) if preset else None
                if proposed:
                    styled[k], requests[k] = proposed
                    break
        # Only a corroborated issue may earn a style trial. A rejected trial
        # spends one attempt and leaves the normal bounded fallback available.
        variants = [(styled, requests)] if requests else []
        variants.append((ordinary, {}))
        outcomes_new = None
        for edited, styles in variants:
            if not budget:
                break
            step = {'region_id': key, 'method': method, 'causes': sorted(defects[key]), 'result': 'unavailable'}
            if styles:
                step['styles'] = styles
            if len(group) > 1:
                step['region_ids'] = group
            report['attempts'].append(step)
            if len(ocr_disputes.intersection(group)) > ocr_limit - len(report['post_ocr']):
                step.update(result='ocr_unconfirmed', skipped=True)
                break
            budget -= 1
            result = _render_candidate(original, edited, list(by_id.values()), placements, target_language, checkpoint)
            if not result:
                continue
            rendered, retry, replacement, notes = result
            with rendered:
                reason, outcomes_new = _attempt(original, output, list(by_id.values()), (edited, methods, *result),
                                                layers, balloons, placements, target_language, confirm_ocr, styles)
            step['result'] = reason
            if outcomes_new:
                report['style_applied'].update(styles)
                break
        if not outcomes_new:
            continue
        accepted.update(group)
        by_id.update(edited)
        for k, outcome in outcomes_new.items():
            if methods[k] == 'verified_concise':
                report['concise_applied'].append(k)
            if methods[k] == 'verified_category':
                report['reclassified'][k] = edited[k]['kind']
            outcome['attempts'] = list(outcomes.get(k, {}).get('attempts', [])) + [
                {'stage': 'supervision', 'method': method, 'reason': 'accepted'}] + outcome['attempts']
            outcomes[k] = outcome
            warnings = [warning for warning in warnings if not warning.startswith(k + ': ')]
            warnings.extend(warning for warning in notes if warning.startswith(k + ': '))

    if accepted:
        diagnostics['render'] = list(placements.values())
        diagnostics['composition'] = list(outcomes.values())
        audit = include_omissions(imaging.audit_page(original, output, list(by_id.values()), trace=diagnostics), balloons)
        issues = [i for i in issues if i['region_id'] not in accepted]
        issues.extend(evaluate(accepted))
    if complete:
        report['outside_after'] = _restore_exterior(original, output, layers, checkpoint, preserved) if accepted else 0
    report['balloons'] = [b.entry(placements) for b in balloons]
    report['recovered'] = sorted(accepted | restored_symbols)
    results = list(audit)
    seen = {(item['region_id'], item['code']) for item in audit}
    for issue in issues:
        token = issue['region_id'], issue['code']
        if token not in seen:
            results.append(issue)
            seen.add(token)
    report['pending'] = len(results)
    return output, warnings, results
