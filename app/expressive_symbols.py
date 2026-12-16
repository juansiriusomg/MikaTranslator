"""Keep pictographs as a separate raster layer without substituting font glyphs."""

from __future__ import annotations

import re

import cv2
import numpy as np


_ICONS = '♡♥❤❥❣💕💜💗💖💙💔💛💚💟❦☆★✩✰✦✧✫✴✨⚡💥💢💧💦♦♢♪♫♬'
_IGNORED = '\uFE0E\uFE0F'
_PUNCTUATION = '?!？！⁈⁉‼…⋯‥.・'
_TRANSLATION = str.maketrans({'！': '!', '？': '?', '⁈': '?!', '⁉': '!?', '‼': '!!',
                             '⋯': '…', '‥': '…'})


def _marks(text):
    return ''.join(ch for ch in text if ch not in _IGNORED and not ch.isspace())


def _expressive_finish(original, translation):
    """Retain punctuation attached to words. Independent signs stay at their original coordinates."""
    source = original.rstrip().translate(_TRANSLATION)
    finish = re.search(r'(?:[!?]{1,4}|…{1,3}|\.{3})$', source)
    if not finish or not translation or translation.endswith(('»', '"', '”')):
        return translation
    signs = finish[0].replace('...', '…')
    if signs.startswith('…'):
        if translation.endswith(('…', '...', '!', '?')):
            return translation
        return translation.rstrip('.') + signs
    existing = re.search(r'[!?]+$', translation)
    if existing and set(signs).issubset(existing[0]) and len(existing[0]) >= len(signs):
        signs = existing[0]
    if not existing and translation.endswith(('…', '...')):
        return translation
    if existing and not set(existing[0]).issubset(signs):
        return translation
    # Avoid adding an opening sign to a previous sentence.
    current = translation[:existing.start()] if existing else translation.rstrip('.')
    parts = re.split(r'(?<=[.!?…])\s+', current)
    prefix = '¿' if '?' in signs else '¡'
    if not re.search(r'[¡¿]', parts[-1]):
        current = current[:-len(parts[-1])] + prefix + parts[-1] if parts[-1] else current
    return current + signs


def _polygon(box):
    left, top, right, bottom = box
    return [[left, top], [right-1, top], [right-1, bottom-1], [left, bottom-1]]


def _icon_boundary(image, box, vertical, leading, symbols):
    """Find separated pixel components at a line extremity, rejecting ambiguous joins."""
    left, top, right, bottom = box
    if min(right-left, bottom-top) < 9 or (right-left)*(bottom-top) > 1_400_000:
        return None
    with image.crop(box) as cropped:
        pixels = np.asarray(cropped.convert('RGB'), dtype=np.int16)
    if vertical:
        pixels = pixels.transpose((1, 0, 2))
    if leading:
        pixels = pixels[:, ::-1]
    outside = np.concatenate((pixels[:2], pixels[-2:]), axis=0).reshape(-1, 3)
    paper = np.median(outside, axis=0)
    if np.mean(np.max(np.abs(outside - paper), axis=1) < 15) < .76:
        return None
    contrast = np.max(np.abs(pixels - paper), axis=2)
    foreground = (contrast >= 22).astype(np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(foreground, connectivity=8)
    pieces = [(i, *map(int, rect)) for i, rect in enumerate(stats) if i and rect[-1] >= 4]
    count = len(symbols)
    if len(pieces) <= count or count > 4:
        return None
    pieces.sort(key=lambda p: p[1] + p[3])
    marks = pieces[-count:]
    x0, x1 = min(p[1] for p in marks), max(p[1]+p[3] for p in marks)
    y0, y1 = min(p[2] for p in marks), max(p[2]+p[4] for p in marks)
    end = max(p[1]+p[3] for p in pieces[:-count])
    h, w = foreground.shape
    if end + 3 > x0 or end < .24 * w or x1-x0 > 1.6*h*count or y1-y0 < .23*h:
        return None
    for (index, x, y, width, height, area), symbol in zip(marks, symbols, strict=True):
        if not (.35 <= width/height <= 1.85 and min(width, height) >= 5 and area >= 12):
            return None
        # Always inspect the component upright, even in a leading vertical group.
        shape = (labels[y:y+height, x:x+width] == index).astype(np.uint8)
        if leading:
            shape = shape[:, ::-1]
        if not _compatible_shape(shape.T if vertical else shape, symbol):
            return None
    if np.any(contrast[:, end+1:x0-1] >= 12):
        return None
    cut = (end + x0) // 2
    lo = max(cut, x0-2)
    hi = min(w, x1+2)
    y0, y1 = max(0, y0-2), min(h, y1+2)
    if leading:
        lo, hi = w-hi, w-lo
    a, b = (w-cut, w) if leading else (0, cut)
    if vertical:
        return [left, top+a, right, top+b], [left+y0, top+lo, left+y1, top+hi]
    return [left+a, top, left+b, bottom], [left+lo, top+y0, left+hi, top+y1]


def _compatible_shape(shape, symbol):
    height, width = shape.shape
    spans = [int(cols[-1] - cols[0] + 1) if (cols := np.flatnonzero(row)).size else 0 for row in shape]
    middle = max(spans[height//3:2*height//3])
    if symbol in '♡♥❤❥❣💜💗💖💙💛💚':
        top = shape[:max(1, height//3)]
        # Two curved lobes, a central body and a tapered lower point.
        return (middle >= .70*width and top[:, :width//2].any() and top[:, (width+1)//2:].any()
                and np.mean(spans[-max(1, height//5):]) < .63*width)
    if symbol in '★☆✦✧✫✩✰✴':
        contours, _ = cv2.findContours(shape, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return False
        border = max(contours, key=cv2.contourArea)
        hull_area = cv2.contourArea(cv2.convexHull(border))
        return len(border) >= 8 and 0 < cv2.contourArea(border) < .83*hull_area
    if symbol == '💧':
        return middle > .55*width and max(spans[:max(1, height//5)]) < .72*width
    return True


def _separate_line(image, box, text, vertical):
    compact = _marks(text)
    left = len(compact) - len(compact.lstrip(_ICONS))
    right = len(compact) - len(compact.rstrip(_ICONS))
    if not compact or not compact.strip(_ICONS) or any(ch in _ICONS for ch in compact.strip(_ICONS)):
        return None
    protections = []
    for leading, count in ((True, left), (False, right)):
        if count:
            symbols = compact[:count][::-1] if leading else compact[-count:]
            result = _icon_boundary(image, box, vertical, leading, symbols)
            if result is None:
                return None
            box, symbol = result
            protections.append(symbol)
    return box, protections


def split_symbols(image, region):
    """Return a temporary lettering layer. A failed separation never authorizes erasure."""
    layer = dict(region)
    original = region.get('original') or ''
    translated = (region.get('translation') or '').strip()
    if not original or not translated:
        return layer
    manual = region.get('manual_translation') or region.get('manual')
    boxes = region.get('glyph_boxes') or ([region.get('box')] if region.get('box') else [])
    lines = original.splitlines()
    punctuation_line = len(lines) > 1 and any(
        _marks(line) and not _marks(line).strip(_PUNCTUATION) for line in lines)
    if not punctuation_line and not any(ch in _ICONS for ch in original):
        if not manual and region.get('kind') != 'sfx' and region.get('language') in ('ja', 'en'):
            layer['translation'] = _expressive_finish(original, translated)
        return layer

    def uncertain():
        return region | {'symbol_exception': True}

    polygons = region.get('polygons') or []
    if len(boxes) != len(lines):
        if len(boxes) == len(_marks(original)):
            lines = list(_marks(original))
        else:
            return uncertain()
    glyphs, contours = [], []
    protected = list(region.get('protected_boxes') or [])
    detached = []
    punctuation_boxes = []
    body = []
    for i, (box, line) in enumerate(zip(boxes, lines, strict=True)):
        if (not isinstance(box, (tuple, list)) or len(box) != 4 or any(type(v) is not int for v in box)
                or not (0 <= box[0] < box[2] <= image.width and 0 <= box[1] < box[3] <= image.height)):
            return uncertain()
        compact = _marks(line)
        if compact and not compact.strip(_ICONS + _PUNCTUATION):
            protected.append(list(box))
            marks = [ch for ch in compact if ch in _PUNCTUATION]
            if marks:
                detached.extend(marks)
                punctuation_boxes.append(box)
            continue
        contour = polygons[i] if i < len(polygons) else _polygon(box)
        if any(ch in _ICONS for ch in line):
            if contour and any(abs(a-b) > 3 for p,q in zip(contour, _polygon(box))
                               for a,b in zip(p,q)):
                return uncertain()
            piece = _separate_line(image, box, line, region.get('vertical'))
            if piece is None:
                return uncertain()
            box, symbols = piece
            protected.extend(symbols)
            contour = _polygon(box)
        glyphs.append(list(box))
        contours.append(contour)
        body.append(line)
    if not glyphs:
        return uncertain()
    clean = ''.join(ch for ch in translated if ch not in _ICONS + _IGNORED).strip()
    if detached and not manual:
        # Remove only the matching tail, retaining unrelated punctuation in the dialogue.
        tail = ''.join(detached).translate(_TRANSLATION)
        if clean.translate(_TRANSLATION).endswith(tail):
            clean = clean.translate(_TRANSLATION).removesuffix(tail).rstrip()
            # An OCR mark over empty paper cannot account for missing punctuation.
            for box in punctuation_boxes:
                with image.crop(box) as crop:
                    if max(high - low for low, high in crop.convert('RGB').getextrema()) < 22:
                        break
            else:
                layer['_detached_suffix'] = tail
    elif not manual and region.get('kind') != 'sfx':
        source = ''.join(ch for ch in body[-1] if ch not in _ICONS + _IGNORED)
        clean = _expressive_finish(source, clean)
    if not clean:
        return uncertain()
    layer.update(translation=clean, protected_boxes=protected, glyph_boxes=glyphs, polygons=contours)
    icons = [ch for ch in original if ch in _ICONS]
    if not manual and len(protected) == len(icons) == 1 and not region.get('protected_boxes'):
        layer['_movable_symbol'] = icons[0]
    return layer


def relocate_symbol(image, region, space, blockers, layout_for):
    """Propose a lossless move only after the normal layout failed. Never edit the input."""
    symbol = region.get('_movable_symbol')
    protected = region.get('protected_boxes') or []
    if (not space or not symbol or len(protected) != 1
            or any(region.get(key) for key in ('skip', 'manual', 'manual_translation', 'font_size',
                                               'font_path', 'offset_x', 'offset_y', 'symbol_exception'))):
        return None
    bounds, free, kind, center = space
    x0, y0, x1, y1 = bounds
    src = tuple(protected[0])
    left, top, right, bottom = src
    w, h = right-left, bottom-top
    if (min(w, h) < 7 or max(w, h) > 220 or free.size > 1_800_000
            or not (0 <= x0 <= left-3 < right+3 <= x1 <= image.width
                    and 0 <= y0 <= top-3 < bottom+3 <= y1 <= image.height)):
        return None
    sx, sy = left-x0, top-y0
    # The fitting mask reserves the source pictograph and may erode a two-pixel halo.
    # Its entire outer ring must be inside the balloon and clear of other artwork.
    ring = free[sy-3:sy+h+3, sx-3:sx+w+3]
    if not (ring[[0, -1]].all() and ring[:, [0, -1]].all()):
        return None
    blockers = [*blockers, *(region.get('glyph_boxes') or [])]
    if any(a < right and left < c and b < bottom and top < d for a,b,c,d in blockers):
        return None
    with image.crop(bounds) as crop:
        pixels = np.asarray(crop.convert('RGB'))
    patch = pixels[sy:sy+h, sx:sx+w]
    color = patch[0, 0]
    # Exact uniform paper, one connected component and no traces across the boundary.
    ink = np.any(patch != color, axis=2).astype(np.uint8)
    if ink[[0, -1]].any() or ink[:, [0, -1]].any() or cv2.connectedComponents(ink)[0] != 2:
        return None
    xx, yy, ww, hh = cv2.boundingRect(ink)
    if min(ww, hh) < 5 or not _compatible_shape(ink[yy:yy+hh, xx:xx+ww], symbol):
        return None
    available = free.copy()
    available[sy:sy+h, sx:sx+w] = True
    layout = layout_for((bounds, available, kind, center))
    if not layout:
        return None
    # The destination must be untouched paper. Reserve a two-pixel margin on all sides.
    empty = free & np.all(pixels == color, axis=2)
    for a, b, c, d in (*blockers, src):
        if a < x1 and b < y1 and c > x0 and d > y0:
            empty[max(0, b-y0):d-y0, max(0, a-x0):c-x0] = False
    radius = 3*max(w, h)
    ox, oy = max(0, sx-radius-2), max(0, sy-radius-2)
    sample = empty[oy:sy+h+radius+2, ox:sx+w+radius+2].astype(np.uint8)
    possible = cv2.erode(sample, np.ones((h+4, w+4), np.uint8), anchor=(0, 0),
                         borderType=cv2.BORDER_CONSTANT, borderValue=0)
    rows, cols = np.nonzero(possible)
    if not rows.size:
        return None
    rows, cols = rows+oy+2, cols+ox+2
    distance = (cols-sx)**2 + (rows-sy)**2
    valid = distance <= radius**2
    if not valid.any():
        return None
    rows, cols, distance = rows[valid], cols[valid], distance[valid]

    def clear(ink_box, xx, yy):
        a, b, c, d = ink_box
        return ((xx+w+2 <= a-x0) | (xx-2 >= c-x0) | (yy+h+2 <= b-y0) | (yy-2 >= d-y0))

    matches = np.flatnonzero(clear(layout[5], cols, rows))
    if matches.size:
        index = matches[distance[matches].argmin()]
    else:
        # A maximal text-only layout can leave no room at all. Try the two outermost
        # safe positions near the end of the text, reserving the icon BEFORE fitting.
        for index in dict.fromkeys((np.argmax(cols*4 + rows), np.argmax(rows*4 + cols))):
            x, y = int(cols[index]), int(rows[index])
            candidate = available.copy()
            candidate[y-2:y+h+2, x-2:x+w+2] = False
            layout = layout_for((bounds, candidate, kind, center))
            if layout and clear(layout[5], x, y):
                break
        else:
            return None
    x, y = x0+int(cols[index]), y0+int(rows[index])
    return layout, src, (x, y, x+w, y+h), tuple(map(int, color))
