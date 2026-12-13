"""Bounded raster lettering for effects over safely repaired artwork."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import math
import unicodedata

from PIL import Image, ImageChops, ImageDraw, ImageFont


Box = tuple[int, int, int, int]
FontFactory = Callable[[int], ImageFont.FreeTypeFont]


@dataclass(frozen=True)
class LetteringStyle:
    outline: float = 0.0
    tracking: float = 0.0
    curve: int = 0
    jitter: float = 0.0


_STYLES = {
    'impact': LetteringStyle(outline=.075),
    'motion': LetteringStyle(outline=.034, tracking=.015),
    'vibration': LetteringStyle(outline=.045, jitter=.08),
    'shout': LetteringStyle(outline=.068, curve=10),
    'whisper': LetteringStyle(tracking=.055),
    'tremble': LetteringStyle(tracking=.025, jitter=.065),
    'surprise': LetteringStyle(outline=.04, curve=14),
    'breath': LetteringStyle(tracking=.03),
    'fatigue': LetteringStyle(tracking=.045, curve=-8),
    'exclamation': LetteringStyle(outline=.035),
    'title': LetteringStyle(outline=.05, tracking=.025),
    'ambient': LetteringStyle(tracking=.045),
    'handwritten': LetteringStyle(curve=8),
    'light': LetteringStyle(tracking=.035),
    'irregular': LetteringStyle(outline=.04, jitter=.12),
}


@dataclass(frozen=True)
class EffectLayout:
    footprint: Box
    ink: Image.Image
    outline: Image.Image | None
    size: int
    rotation: float
    curve: int
    light_ink: bool | None = None

    def paint(self, output: Image.Image, background_tone: float) -> None:
        """Paint only the accepted region footprint, with contrast against the repair."""
        dark = (not self.light_ink if self.outline is not None and self.light_ink is not None
                else background_tone >= 124)
        if self.outline is not None:
            output.paste('white' if dark else 'black', self.footprint, self.outline)
        output.paste('black' if dark else 'white', self.footprint, self.ink)


def _number(value, *, minimum: int, maximum: int, default):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return min(maximum, max(minimum, result)) if math.isfinite(result) else default


def _estimated_rotation(region: dict) -> float:
    detected = region.get('detected_style') or {}
    guess = region.get('sfx_rotation_guess', detected.get('rotation'))
    explicit = _number(guess, minimum=-60, maximum=60, default=None)
    if explicit is not None:
        return explicit
    angles = []
    for polygon in region.get('polygons') or ():
        if len(polygon) != 4:
            continue
        try:
            vectors = [
                (float(end[0]) - float(begin[0]), float(end[1]) - float(begin[1]))
                for begin, end in zip(polygon, [*polygon[1:], polygon[0]], strict=True)
            ]
        except (IndexError, TypeError, ValueError):
            continue
        if not all(math.isfinite(x) and math.isfinite(y) for x, y in vectors):
            continue
        horizontal = [math.hypot(x, y) for x, y in vectors if abs(x) > abs(y)]
        transverse = [math.hypot(x, y) for x, y in vectors if abs(x) <= abs(y)]
        if not horizontal or not transverse or max(horizontal) < max(16, max(transverse) * 1.2):
            continue
        x, y = max(vectors, key=lambda item: abs(item[0]))
        angle = math.degrees(math.atan2(y if x > 0 else -y, abs(x)))
        if 4 <= abs(angle) <= 48:
            angles.append(angle)
    return float(round(sum(angles) / len(angles))) if angles else 0.0


def _straight(text: str, font: ImageFont.FreeTypeFont, size: int, weight: int, edge: int):
    draw = ImageDraw.Draw(Image.new('L', (1, 1)))
    spacing = max(2, size // 7)
    options = dict(font=font, spacing=spacing, align='center')
    left, top, right, bottom = draw.multiline_textbbox((0, 0), text, stroke_width=weight + edge, **options)
    width, height = math.ceil(right - left) + 4, math.ceil(bottom - top) + 4
    if width * height > 2_000_000:
        return None
    origin = (2 - left, 2 - top)
    ink = Image.new('L', (width, height))
    ImageDraw.Draw(ink).multiline_text(origin, text, font=options['font'], fill=255, spacing=spacing,
                                      align='center', stroke_width=weight)
    if not edge:
        return ink, None
    edge_mask = Image.new('L', ink.size)
    ImageDraw.Draw(edge_mask).multiline_text(origin, text, font=font, fill=255, spacing=spacing,
                                            align='center', stroke_width=weight + edge)
    return ink, edge_mask


def _merge(destination: Image.Image, glyph: Image.Image, position: tuple[int, int]) -> None:
    x, y = position
    area = x, y, x + glyph.width, y + glyph.height
    destination.paste(ImageChops.lighter(destination.crop(area), glyph), (x, y))


def _placed_glyph(masks, char, font, center, angle, advance, radius, weight, edge):
    origin = (radius - advance / 2, radius)
    position = (round(center[0]) - radius, round(center[1]) - radius)
    for index, destination in enumerate(masks):
        stroke_width = weight + (edge if index else 0)
        sprite = Image.new('L', (radius * 2, radius * 2))
        ImageDraw.Draw(sprite).text(origin, char, font=font, anchor='ls', stroke_width=stroke_width, fill=255)
        if angle:
            sprite = sprite.rotate(-angle, resample=Image.Resampling.BICUBIC)
        _merge(destination, sprite, position)


def _curved(text: str, font: ImageFont.FreeTypeFont, size: int, weight: int, edge: int,
            curve: int, style: LetteringStyle):
    tracking = size * style.tracking
    widths = [max(1.0, font.getlength(char) + tracking) for char in text]
    span = max(1.0, sum(widths) - tracking)
    bend = size * curve / 100
    pad = size * 2 + weight + edge + 8
    canvas = math.ceil(span) + 2 * pad, 2 * pad + math.ceil(abs(bend))
    if canvas[0] * canvas[1] > 2_000_000:
        return None
    ink = Image.new('L', canvas)
    full = Image.new('L', canvas) if edge else None
    masks = (ink, full) if full is not None else (ink,)
    pen = 0.0
    for index, (char, advance) in enumerate(zip(text, widths, strict=True)):
        midpoint = pen + advance / 2
        pen += advance
        if char.isspace():
            continue
        norm = (midpoint / span) * 2 - 1
        tangent = math.degrees(math.atan2(bend * 4 * norm, span))
        variation = (index % 3 - 1) * style.jitter * size
        baseline = canvas[1] / 2 + bend * norm**2 + variation
        radius = math.ceil(math.hypot(advance, size) + weight + edge + 3)
        _placed_glyph(masks, char, font, (pad + midpoint, baseline), tangent,
                      advance - tracking, radius, weight, edge)
    return ink, full



def _curve_lines(text, font, size, weight, edge, curve, style):
    blocks = []
    for line in text.splitlines():
        masks = _curved(line, font, size, weight, edge, curve, style)
        if masks is None:
            return None
        ink, full = masks
        used = (full if full is not None else ink).getbbox()
        if used is not None:
            blocks.append((ink.crop(used), full.crop(used) if full is not None else None))
    if not blocks:
        return None
    if len(blocks) == 1:
        return blocks[0]
    spacing = max(2, size // 7)
    width = max(ink.width for ink, _ in blocks)
    height = sum(ink.height for ink, _ in blocks) + (len(blocks) - 1) * spacing
    if width * height > 2_000_000:
        return None
    ink = Image.new('L', (width, height))
    full = Image.new('L', (width, height)) if edge else None
    top = 0
    for line_ink, line_full in blocks:
        position = ((width - line_ink.width) // 2, top)
        ink.paste(line_ink, position)
        if full is not None and line_full is not None:
            full.paste(line_full, position)
        top += line_ink.height + spacing
    return ink, full


def _line_options(text: str) -> tuple[str, ...]:
    if '\n' in text:
        return ('\n'.join(' '.join(line.split()) for line in text.splitlines() if line.strip()),)
    words = text.split()
    if len(words) < 2:
        return (text,)
    splits = [(words[:index], words[index:]) for index in range(1, len(words))]
    left, right = min(splits, key=lambda lines: abs(len(' '.join(lines[0])) - len(' '.join(lines[1]))))
    return ' '.join(words), ' '.join(left) + '\n' + ' '.join(right)


def layout_effect(text: str, bounds: Box, region: dict, font_at_size: FontFactory) -> EffectLayout | None:
    """Fit a rotated/curved stencil; successful ink stays entirely within bounds."""
    x0, y0, x1, y1 = bounds
    width, height = x1 - x0 - 4, y1 - y0 - 4
    text = unicodedata.normalize('NFC', text).strip()
    if width < 8 or height < 8 or not text or len(text) > 160 or text.count('\n') > 5:
        return None
    style = _STYLES.get(str(region.get('sfx_style') or region.get('sfx_style_guess') or ''), LetteringStyle(outline=.04))
    polarity = (region.get('detected_style') or {}).get('light_ink')
    light_ink = polarity if isinstance(polarity, bool) else None
    rotation = _number(region.get('sfx_rotation'), minimum=-60, maximum=60, default=None)
    rotation = _estimated_rotation(region) if rotation is None else rotation
    curve = int(_number(region.get('sfx_curve'), minimum=-100, maximum=100, default=style.curve))
    dx = int(_number(region.get('offset_x'), minimum=-4096, maximum=4096, default=0))
    dy = int(_number(region.get('offset_y'), minimum=-4096, maximum=4096, default=0))
    requested = int(_number(region.get('font_size'), minimum=0, maximum=320, default=0))
    outline = float(style.outline if 'outline' not in region else bool(region['outline']) * max(.04, style.outline))
    line_options = _line_options(text)
    # Whole-line shaping is retained for joined scripts. Individual placement is for Latin lettering.
    shaped = any(char.isalpha() and 'LATIN' not in unicodedata.name(char, '') for char in text)

    def at_size(size):
        font = font_at_size(size)
        weight = max(1, round(size * .035)) if region.get('bold') else 0
        edge = max(1, round(size * outline)) if outline else 0
        for arranged in line_options:
            placed = not shaped and bool(curve or style.jitter or style.tracking)
            masks = (_curve_lines(arranged, font, size, weight, edge, curve, style) if placed
                     else _straight(arranged, font, size, weight, edge))
            if masks is None:
                continue
            ink, full = masks
            used = (full if full is not None else ink).getbbox()
            if used is None:
                continue
            ink = ink.crop(used)
            full = full.crop(used) if full is not None else None
            if rotation:
                ink = ink.rotate(-rotation, expand=True, resample=Image.Resampling.BICUBIC)
                full = full.rotate(-rotation, expand=True, resample=Image.Resampling.BICUBIC) if full is not None else None
            used = (full if full is not None else ink).getbbox()
            if used is None:
                continue
            ink = ink.crop(used)
            outline_mask = ImageChops.subtract(full.crop(used), ink) if full is not None else None
            left = (x0 + x1 - ink.width) // 2 + dx
            top = (y0 + y1 - ink.height) // 2 + dy
            right, bottom = left + ink.width, top + ink.height
            if not (x0 + 2 <= left < right <= x1 - 2 and y0 + 2 <= top < bottom <= y1 - 2):
                continue
            return EffectLayout((left, top, right, bottom), ink, outline_mask, size, rotation, curve if placed else 0, light_ink)
        return None

    if requested >= 6:
        return at_size(requested)
    low, high = min(15, max(10, round(max(width, height) * .045))), min(240, width + height)
    best = None
    while low <= high:
        size = (low + high) // 2
        trial = at_size(size)
        if trial is None:
            high = size - 1
        else:
            best = trial
            low = size + 1
    return best
