"""Cross-check OCR against closed paper and reverse-polarity ink enclaves."""
from __future__ import annotations

from dataclasses import dataclass
import cv2
import numpy as np
from PIL import Image

from . import imaging


@dataclass
class Balloon:
    box: tuple[int, int, int, int]
    contour: np.ndarray
    polarity: str
    kind: str
    regions: list[str]
    state: str

    def entry(self, published):
        status = self.state
        if status == 'recognized':
            status = 'composed' if all(r in published for r in self.regions) else 'partial'
        return {'box': list(self.box), 'polarity': self.polarity, 'kind': self.kind,
                'regions': self.regions, 'state': status}

    def ink_outside(self, box, mask):
        x0, y0, x1, y1 = box
        paper = np.zeros((y1 - y0, x1 - x0), np.uint8)
        cv2.drawContours(paper, [self.contour], -1, 1, cv2.FILLED, offset=(-x0, -y0))
        return int(np.count_nonzero((paper == 0) & (mask > 0)))


def _marks(gray, contour, box, known=()):
    """Differentiate aligned text from an empty balloon or a small row of dots."""
    x, y, x1, y1 = box
    h, w = y1-y, x1-x
    short = min(h, w)
    cover = np.zeros((h + 2, w + 2), np.uint8)
    cv2.drawContours(cover, [contour], -1, 1, cv2.FILLED, offset=(1-x, 1-y))
    room = cv2.distanceTransform(cover, cv2.DIST_L2, 3)[1:-1, 1:-1] >= max(3, .07*short)
    if not room.any():
        return 'uncertain'
    marks = room & (gray[y:y1, x:x1] <= 148)
    for left, top, right, bottom in known:
        margin = max(4, round(.28 * min(right-left, bottom-top)))
        if left-margin < x1 and right+margin > x and top-margin < y1 and bottom+margin > y:
            marks[max(0,top-margin-y):bottom+margin-y, max(0,left-margin-x):right+margin-x] = False
    if not marks.any():
        return 'empty'
    _, _, stats, centers = cv2.connectedComponentsWithStats(marks.astype(np.uint8))
    marks_idx = np.flatnonzero(stats[:, 4] >= 4)
    marks_idx = marks_idx[marks_idx > 0]
    if not len(marks_idx):
        return 'uncertain'
    dims = stats[marks_idx, 2:4]
    if (2 <= len(marks_idx) <= 6 and np.max(dims) < max(6, .115*short)
            and np.all((dims[:, 1] >= .6*dims[:, 0]) & (dims[:, 1] <= 1.65*dims[:, 0]))
            and np.ptp(centers[marks_idx], axis=0).min() <= .6*np.max(dims)):
        return 'punctuation'
    plausible = marks_idx[(dims[:, 0] >= 3) & (dims[:, 1] >= 5) &
                          (dims[:, 0] <= w*.5) & (dims[:, 1] <= h*.5) &
                          (stats[marks_idx, 4] <= h*w*.06)]
    if len(plausible) < 3 or len(plausible) > 300 or np.mean(marks[room]) > .38:
        return 'uncertain'
    coords = centers[plausible]
    for axis in (0, 1):
        lengths = stats[plausible, axis + 2]
        across = np.abs(coords[:, axis, None] - coords[None, :, axis])
        close = across <= np.maximum(2., lengths[:, None]*.38)
        aligned = close & (lengths[:, None] >= .52 * lengths) & (lengths[:, None] <= 1.95 * lengths)
        if np.any(aligned.sum(1) >= 3):
            return 'unread'
    return 'uncertain'


def inventory(original: Image.Image, regions: list[dict]):
    """Describe visible candidates. Only an independently corroborated OCR can add dialogue."""
    sample = original.convert('L')
    sample.thumbnail((imaging.MAX_OCR_SIDE, imaging.MAX_OCR_SIDE), Image.Resampling.LANCZOS)
    scales = np.array((original.width / sample.width, original.height / sample.height))
    gray = np.asarray(sample)
    centers = []
    for idx, region in enumerate(regions, 1):
        if box := imaging._clip_box(region.get('box'), *original.size):
            pt = (float((box[0]+box[2])/(2*scales[0])), float((box[1]+box[3])/(2*scales[1])))
            centers.append((str(region.get('id') or idx), pt, region))
    balloons = []
    for mode, field in (('light', gray), ('dark', 255 - gray)):
        for box, contour, kind in imaging._text_enclosures(field):
            if imaging._area(box) > .60*gray.size:
                continue
            # The opposite polarity finds an outer outline around the same paper.
            # A closed outline alone cannot establish the interior's polarity.
            x0, y0, x1, y1 = box
            solid = np.zeros((y1-y0, x1-x0),np.uint8)
            cv2.drawContours(solid, [contour], -1, 1, cv2.FILLED, offset=(-x0,-y0))
            if np.count_nonzero((field[y0:y1,x0:x1] >= 185) & (solid > 0)) < .58*solid.sum():
                continue
            matches = [(key, region) for key, point, region in centers
                       if cv2.pointPolygonTest(contour, point, False) >= 0]
            if not matches and imaging._area(box) > .22*gray.size:
                continue
            if not matches:
                state = _marks(field, contour, box)
            elif len(matches) == 1 and not any(
                    (r.get('original') or '').strip() or (r.get('translation') or '').strip()
                    or r.get('manual') or r.get('manual_translation') or (r.get('skip') and not r.get('composition_exclusion'))
                    for _, r in matches):
                state = _marks(field, contour, box)
                if state == 'unread':
                    state = 'unread_ocr'
            elif all(r.get('editorial_preserve') or r.get('skip') for _, r in matches):
                state = 'preserved'
            else:
                state = 'recognized'
                if kind == 'dialogue' and imaging._area(box) <= .22*gray.size:
                    boxes = [imaging._scale_box(glyph, 1/scales) for _, r in matches
                             for raw in r.get('glyph_boxes') or [r['box']]
                             if (glyph := imaging._clip_box(raw, *original.size))]
                    if _marks(field, contour, box, boxes) == 'unread':
                        state = 'fragment'
            outline = np.rint(contour * scales).astype(np.int32)
            balloons.append(Balloon(imaging._scale_box(box, scales), outline, mode, kind,
                                     [key for key, _ in matches], state))
    return balloons


def include_omissions(audit, balloons):
    """Retain legacy coverage warnings and add reverse-polarity omissions once."""
    from .text_coverage import overlap
    results = []
    for item in audit:
        if item['code'] == 'unread_balloon':
            match = next((b for b in balloons if tuple(item['box']) == b.box), None)
            if match and match.state in ('empty', 'punctuation'):
                continue
        results.append(item)
    for b in balloons:
        if b.state not in ('unread', 'unread_ocr', 'fragment'):
            continue
        equivalent = next((item for item in results if item['code'] == 'unread_balloon'
                           and overlap(item['box'], b.box) >= .75), None)
        if equivalent:
            equivalent.setdefault('polarity', b.polarity)
            continue
        finding = {'region_id': None, 'code': 'unread_balloon', 'box': list(b.box), 'polarity': b.polarity,
                   'message': 'Se detectaron trazos alineados en un globo o recuadro sin OCR completo.'}
        if b.state == 'unread_ocr':
            finding['replace_empty'] = b.regions[0]
        if b.state == 'fragment':
            finding['fragment'] = True
        results.append(finding)
    return results
