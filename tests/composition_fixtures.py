"""Generated, non-story pages with independently known glyphs and clean artwork."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from tests.fixtures import japanese_font


@dataclass
class CompositionCase:
    name: str
    source: Image.Image
    clean: Image.Image
    regions: list[dict]
    ink: np.ndarray
    ink_support: np.ndarray
    authorized: np.ndarray
    protected: np.ndarray
    digest: str


def _surface(size, texture):
    width, height = size
    if not texture:
        return Image.new("RGB", size, (152, 164, 172))
    y, x = np.indices((height, width))
    if texture == "screen":
        gray = 115 + 65 * ((x + y) % 14 < 9) + 38 * ((2 * x - y) % 11 < 5)
    elif texture == "gradient":
        gray = 65 + x * 160 // width + (y * 25 // height)
    elif texture == "diagonal_lattice":
        gray = 101 + 42 * ((3 * x + y) % 13 < 6) + 56 * ((x - 2 * y) % 9 < 4)
    elif texture == "tinted_ramp":
        gray = 76 + x * 132 // width + y * 17 // height
        return Image.fromarray(np.stack((gray, gray + 13, gray + 22), axis=2).astype(np.uint8))
    else:
        gray = 76 + 62 * ((x // 31 + y // 17) % 2) + 55 * ((x + 2 * y) % 19 < 9)
    return Image.fromarray(np.repeat(gray[:, :, None].astype(np.uint8), 3, axis=2))


def _surroundings(art, enclosure, color, extent):
    left, top, right, bottom = extent
    allowed = Image.new("1", art.size)
    outline = ImageDraw.Draw(art)
    permit = ImageDraw.Draw(allowed)
    rim = (38, 41, 42)
    if enclosure == "oval":
        outline.ellipse(extent, fill=color, outline=rim, width=4)
        permit.ellipse((left + 4, top + 4, right - 4, bottom - 4), fill=True)
    elif enclosure == "rectangle":
        outline.rectangle(extent, fill=color, outline=rim, width=5)
        permit.rectangle((left + 5, top + 5, right - 5, bottom - 5), fill=True)
    elif enclosure == "irregular":
        points = ((left, top + 58), (left + 64, top), (right - 87, top + 17), (right, top + 95),
                  (right - 52, bottom - 16), (left + 183, bottom), (left + 117, bottom + 42),
                  (left + 111, bottom - 21), (left + 31, bottom - 37))
        outline.polygon(points, fill=color)
        outline.line((*points, points[0]), fill=rim, width=5)
        permit.polygon(points, fill=True)
        permit.line((*points, points[0]), fill=False, width=9)
    else:
        permit.rectangle(extent, fill=True)
    return allowed


def _case(name, original, spanish, *, language="en", kind="dialogue", enclosure="oval", color="white",
          ink="black", stroke_fill=None, texture="", angle=0, fragments=1, size=(760, 440),
          font_size=49, narrow=False, residual_line=False, stroke_width=3):
    width, height = size
    extent = (52, 43, width - 53, height - 54) if not narrow else (246, 18, 514, height - 19)
    art = _surface(size, texture)
    protection = Image.new("1", size)
    edges = [(10, 13), (width - 11, 13), (width - 11, height - 13), (10, height - 13), (10, 13)]
    ImageDraw.Draw(art).line(edges, fill=(36, 48, 63), width=3)
    ImageDraw.Draw(protection).line(edges, fill=True, width=3)
    with _surroundings(art, enclosure, color, extent) as allowed:
        authorized = np.asarray(allowed).copy()
    if residual_line:
        points = [(78, height // 2 + 23), (width - 87, height // 2 - 22)]
        ImageDraw.Draw(art).line(points, fill=(62, 88, 106), width=3)
        ImageDraw.Draw(protection).line(points, fill=True, width=3)

    font = japanese_font(font_size) if language == "ja" else ImageFont.load_default(size=font_size)
    glyphs, glyph_boxes = [], []
    whole_one = Image.new("L", size)
    source = art.copy()
    if fragments > 1 and narrow:
        positions = [(width // 2, 128 + index * font_size) for index in range(fragments)]
    elif fragments > 1:
        positions = [(round(width * (index + 1) / (fragments + 1)), height // 2 + (index % 2 - .5) * 28)
                     for index in range(fragments)]
    else:
        positions = [(width // 2, height // 2)]
    words = list(original) if fragments > 1 else [original]
    assert len(words) == len(positions)
    for position, word in zip(positions, words):
        with Image.new("L", size) as glyph, Image.new("L", size) as halo:
            ImageDraw.Draw(glyph).text(position, word, fill=255, font=font, anchor="mm")
            ImageDraw.Draw(halo).text(position, word, fill=255, font=font, anchor="mm",
                                      stroke_width=stroke_width if stroke_fill else 0)
            rotated_glyph = glyph.rotate(angle, Image.Resampling.BICUBIC, center=position) if angle else glyph.copy()
            rotated_halo = halo.rotate(angle, Image.Resampling.BICUBIC, center=position) if angle else halo.copy()
            with rotated_glyph as inner, rotated_halo as outer:
                x0, y0, x1, y1 = outer.getbbox()
                box = [x0 - 5, y0 - 5, x1 + 5, y1 + 5]
                glyph_boxes.append(box)
                glyphs.append([[box[0], box[1]], [box[2] - 1, box[1]], [box[2] - 1, box[3] - 1], [box[0], box[3] - 1]])
                if stroke_fill:
                    source.paste(stroke_fill, (0, 0, width, height), outer)
                source.paste(ink, (0, 0, width, height), inner)
                whole_one.paste(255, (0, 0, width, height), outer)
    ink_pixels = np.asarray(whole_one) > 0
    whole_one.close()
    support = cv2.dilate(ink_pixels.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    protected = np.asarray(protection) & ~support
    protection.close()
    box = [min(item[0] for item in glyph_boxes), min(item[1] for item in glyph_boxes),
           max(item[2] for item in glyph_boxes), max(item[3] for item in glyph_boxes)]
    regions = [{"id": "r0001", "kind": kind, "language": language, "box": box, "glyph_boxes": glyph_boxes,
                "polygons": glyphs, "original": original, "translation": spanish, "confidence": .98,
                "vertical": narrow and fragments > 1, "background": "complex" if texture else
                ("uniform_dark" if color == "#272b33" else "uniform_light")}]
    checksum = hashlib.sha256(source.tobytes())
    for value in (art.tobytes(), ink_pixels.tobytes(), authorized.tobytes(), protected.tobytes()):
        checksum.update(value)
    return CompositionCase(name, source, art, regions, ink_pixels, support, authorized, protected, checksum.hexdigest())


def composition_cases():
    yield _case("white_balloon", "We crossed the river.", "Cruzamos el río.")
    yield _case("white_ink_black_balloon", "Come over here!", "¡Ven aquí!", color="#272b33", ink="white")
    yield _case("grey_balloon", "Give me a minute.", "Dame un minuto.", color="#b3b3b3")
    yield _case("colour_balloon", "There is room for you.", "Hay sitio para ti.", color="#8bcfaa")
    yield _case("narration_box", "At dawn, they set out.", "Salieron al amanecer.", kind="narration",
                enclosure="rectangle", color="#f1e7d0")
    yield _case("irregular_balloon", "I heard something.", "He oído algo.", enclosure="irregular")
    yield _case("narrow_fragmented", "また明日ね", "Quedamos para mañana", language="ja", narrow=True,
                fragments=5, size=(760, 530), font_size=43)
    yield _case("inclined_outlined_white", "バタン", "¡PAM!", language="ja", kind="sfx",
                enclosure="outside", ink="white", stroke_fill="#151515", angle=21, texture="screen", font_size=73)
    yield _case("fragmented_outlined_black", "ドキドキ", "TUM TUM", language="ja", kind="sfx", enclosure="outside",
                ink="#101010", stroke_fill="white", fragments=4, angle=-14, texture="screen", font_size=66)
    yield _case("gradient_sign", "STATION", "ESTACIÓN", kind="sign", enclosure="outside",
                ink="#fffaf3", stroke_fill="#1c1d2b", texture="gradient", font_size=76)
    yield _case("ruled_illustration", "The tide is rising.", "Sube la marea.", kind="art_text", enclosure="outside",
                texture="illustration", residual_line=True)
    yield _case("tight_translation", "RECONSIDERATION", "Reconsideración", narrow=True,
                language="en", font_size=23, size=(760, 540))
    yield _case("wide_texture", "The station opens early tomorrow morning.", "La estación abre temprano mañana.",
                kind="art_text", enclosure="outside", size=(1370, 460), texture="screen", font_size=57)


def holdout_cases():
    """Generated separately from the fixtures used to select reconstruction rules."""
    yield _case("holdout_sharp_dark", "You brought the lantern?", "¿Trajiste el farol?",
                enclosure="irregular", color="#272b33", ink="white", size=(820, 470), font_size=47)
    yield _case("holdout_purple_caption", "Before the last train.", "Antes del último tren.", kind="narration",
                enclosure="rectangle", color="#cdbbe0", ink="#222037", size=(820, 420), font_size=51)
    yield _case("holdout_oblique_sound", "ガチャ", "¡CLAC!", language="ja", kind="sfx", enclosure="outside",
                ink="#fffcf4", stroke_fill="#181520", stroke_width=5, angle=-33,
                texture="diagonal_lattice", size=(820, 440), font_size=71)
    yield _case("holdout_separate_sound", "ザワザワ", "MURMULLO", language="ja", kind="sfx", enclosure="outside",
                ink="#191621", stroke_fill="#faf6eb", stroke_width=2, fragments=4, angle=28,
                texture="diagonal_lattice", size=(840, 470), font_size=76)
    yield _case("holdout_colour_sign", "GALLERY", "GALERÍA", kind="sign", enclosure="outside",
                ink="#fcf7ef", stroke_fill="#161621", stroke_width=4,
                texture="tinted_ramp", size=(810, 430), font_size=75)
    yield _case("holdout_close_line", "Look at the map.", "Mira el mapa.", kind="art_text", enclosure="outside",
                ink="#17161b", texture="illustration", residual_line=True, size=(900, 460), font_size=43)
    yield _case("holdout_narrow_dialogue", "待ってね", "Espérame aquí un momento", language="ja", narrow=True,
                fragments=4, size=(760, 510), font_size=54)
