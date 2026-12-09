"""Synthetic pages with known dialogue for local integration tests."""

from __future__ import annotations

import os
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ENGLISH_LINES = ("We found the key.", "Keep it safe.")
JAPANESE_HORIZONTAL = "鍵を見つけた。"
JAPANESE_VERTICAL = "大事にしてね"


def japanese_font(size: int):
    font_dir = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    candidates = [
        font_dir / "msgothic.ttc",
        font_dir / "meiryo.ttc",
        font_dir / "YuGothM.ttc",
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc"),
    ]
    for path in candidates:
        if path.is_file():
            return ImageFont.truetype(str(path), size=size)
    raise FileNotFoundError("Se necesita una fuente CJK local para generar la prueba japonesa.")


def english_page() -> Image.Image:
    page = Image.new("RGB", (1000, 780), (150, 165, 180))
    draw = ImageDraw.Draw(page)
    draw.rectangle((20, 20, 978, 758), outline="black", width=6)
    draw.ellipse((50, 50, 940, 470), fill="white", outline="black", width=4)
    font = ImageFont.load_default(size=57)
    for y, line in zip((191, 278), ENGLISH_LINES):
        draw.text((495, y), line, font=font, fill="black", anchor="mm")
    return page


def japanese_page() -> Image.Image:
    page = Image.new("RGB", (1000, 780), (150, 165, 180))
    draw = ImageDraw.Draw(page)
    draw.rectangle((20, 20, 978, 758), outline="black", width=6)
    draw.ellipse((33, 82, 558, 358), fill="white", outline="black", width=4)
    draw.ellipse((573, 31, 963, 745), fill="white", outline="black", width=4)
    font = japanese_font(57)
    draw.text((293, 221), JAPANESE_HORIZONTAL, font=font, fill="black", anchor="mm")
    for i, character in enumerate(JAPANESE_VERTICAL):
        draw.text((770, 188 + i * 56), character, font=font, fill="black", anchor="mm")
    return page


def create_fixtures(root: Path) -> dict[str, Path]:
    """Generate samples entirely beneath a caller-provided temporary path."""
    root = Path(root)
    images = root / "images"
    images.mkdir(parents=True, exist_ok=True)
    english_png = images / "page2.png"
    japanese_png = images / "page10.png"
    single_pdf = root / "english.pdf"
    multi_pdf = root / "mixed.pdf"
    cbz = root / "mixed.cbz"
    with english_page() as english, japanese_page() as japanese:
        english.save(english_png, format="PNG")
        japanese.save(japanese_png, format="PNG")
        english.save(single_pdf, format="PDF", resolution=180, quality=96)
        english.save(multi_pdf, format="PDF", resolution=180, quality=96, save_all=True, append_images=[japanese])
    with zipfile.ZipFile(cbz, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(japanese_png, "chapter1/page10.png")
        archive.write(english_png, "chapter1/page2.png")
    return {
        "english_png": english_png,
        "japanese_png": japanese_png,
        "images": images,
        "single_pdf": single_pdf,
        "multi_pdf": multi_pdf,
        "cbz": cbz,
    }
