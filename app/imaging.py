"""Local page loading, OCR, and non-destructive rendering."""

from __future__ import annotations

import base64
import ctypes
import hashlib
import io
import json
import math
import os
import re
import stat
import subprocess
import tempfile
import unicodedata
import zipfile
from contextlib import closing
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import chain, islice
from pathlib import Path, PurePosixPath
from threading import Lock

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from .balloon_geometry import (eligible_proposal, geometry_proposals, minimum_font, optical_centers,
                               plan_groups, trim_spurs)
from .text_coverage import art_candidates, fragment_row, overlap


IMAGE_SUFFIXES = {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}
ARCHIVE_SUFFIXES = {".cbz", ".zip"}
MAX_PAGES = 10_000
MAX_ARCHIVE_ENTRIES = 4 * MAX_PAGES
MAX_ARCHIVE_BYTES = 16 * 1024**3
MAX_IMAGE_BYTES = 128 * 1024**2
MAX_PIXELS = 24_000_000
MAX_OCR_SIDE = 2000
_PDF_LOCK = Lock()
_OCR_LOCK = Lock()

_OCR_ASSETS = {
    "Det": ("PP-OCRv6_det_small.onnx", "090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f"),
    "Rec": ("PP-OCRv6_rec_small.onnx", "6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884"),
    "Cls": ("ch_ppocr_mobile_v2.0_cls_mobile.onnx", "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c"),
}
_EXTENDED_OCR_DIR = Path(__file__).resolve().parents[1] / "models" / "ocr"
_MI_GAN_PATH = Path(__file__).resolve().parents[1] / "models" / "inpaint" / "migan_pipeline_v2.onnx"
_MI_GAN_HASH = "6f1f3530a1a2324b19752018ce756088b07973cda8d7d890034ace5c8a48c40b"
_COMIC_FONT_DIR = Path(__file__).resolve().parents[1] / "assets" / "fonts"
_EXTENDED_RECOGNIZERS = {
    "ko": ("korean", "korean_PP-OCRv5_rec_mobile.onnx", "cd6e2ea50f6943ca7271eb8c56a877a5a90720b7047fe9c41a2e541a25773c9b"),
    "ru": ("cyrillic", "cyrillic_PP-OCRv5_rec_mobile.onnx", "90f761b4bfcce0c8c561c0cb5c887b0971d3ec01c32164bdf7374a35b0982711"),
}
_HAN_DICTIONARIES = {
    "STCharacters.txt": "ed1d268e0ad028511dcf5b0089faed0a980ad332449ec11d481ceefde6879f41",
    "TSCharacters.txt": "6b5a0a799bea2bb22c001f635eaa3fc2904310f0c08addbff275477a80ecf09a",
}
_KOREAN = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]")
_CYRILLIC = re.compile(r"[\u0400-\u04ff]")
_HAN = re.compile(r"[\u3400-\u9fff]")
_KANA = re.compile(r"[\u3041-\u3096\u30a1-\u30fa\uff66-\uff9d]")
_CJK_GLYPH = re.compile(r"[\u3041-\u30ff\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af]")
_CJK_OPEN = frozenset("（([｛{〔〈《「『【〖“‘")
_CJK_CLOSE = frozenset("）)]｝}〕〉》」』】〗”’、。，．！？：；…ーぁぃぅぇぉっゃゅょァィゥェォッャュョ,.!?:;%")
_WINDOWS_FONTS = {
    "ja": ("YuGothM.ttc", "meiryo.ttc", "msgothic.ttc"),
    "zh": ("msyh.ttc", "simsun.ttc", "msjh.ttc"),
    "zh-tr": ("msjh.ttc", "mingliu.ttc", "msyh.ttc"),
    "ko": ("malgun.ttf", "gulim.ttc", "batang.ttc"),
    "ru": ("segoeui.ttf", "arial.ttf"),
}

_WINDOWS_LANGUAGE_TAGS = {
    "en": "en-US", "es": "es-MX", "ja": "ja-JP", "ko": "ko-KR", "zh": "zh-CN",
    "zh-cn": "zh-CN", "zh-tw": "zh-TW", "zh-tr": "zh-TW", "zh-hant": "zh-TW",
    "fr": "fr-FR", "de": "de-DE", "pt": "pt-BR", "it": "it-IT", "ru": "ru-RU",
}

_WINDOWS_OCR_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapPixelFormat, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapAlphaMode, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.DataWriter, Windows.Storage.Streams, ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetParameters().Count -eq 1 `
        -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function AwaitOperation($operation, $outputType) {
    $task = $asTask.MakeGenericMethod($outputType).Invoke($null, @($operation))
    $task.Wait()
    return $task.Result
}
$engines = @{}
$results = @(foreach ($inputCrop in (ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd()))) {
    if (-not $engines.ContainsKey($inputCrop.lang)) {
        $language = [Windows.Globalization.Language]::new($inputCrop.lang)
        $engines[$inputCrop.lang] = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($language)
    }
    $engine = $engines[$inputCrop.lang]
    if ($null -eq $engine) {
        @{ id = $inputCrop.id; status = 'language_unavailable'; text = '' }
        continue
    }
    $memory = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
    $writer = [Windows.Storage.Streams.DataWriter]::new($memory)
    $bitmap = $null
    try {
        $writer.WriteBytes([Convert]::FromBase64String($inputCrop.png))
        $null = AwaitOperation ($writer.StoreAsync()) ([uint32])
        $null = AwaitOperation ($writer.FlushAsync()) ([bool])
        $null = $writer.DetachStream()
        $memory.Seek(0)
        $decoder = AwaitOperation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($memory)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = AwaitOperation ($decoder.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8, [Windows.Graphics.Imaging.BitmapAlphaMode]::Ignore)) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $ocr = AwaitOperation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        @{ id = $inputCrop.id; status = 'recognized'; text = (@($ocr.Lines | ForEach-Object { $_.Text }) -join "`n") }
    } finally {
        if ($null -ne $bitmap) { $bitmap.Dispose() }
        $writer.Dispose()
        $memory.Dispose()
    }
})
[Console]::Write((ConvertTo-Json -InputObject $results -Compress))
"""

Box = tuple[int, int, int, int]


def _natural_key(name: str) -> tuple[str, ...]:
    return tuple(part.zfill(20) if i % 2 else part.casefold() for i, part in enumerate(re.split(r"([0-9]+)", name)))


def _page_refs(refs: list[str]) -> list[str]:
    if not refs:
        raise ValueError("La fuente no contiene páginas compatibles.")
    if len(refs) > MAX_PAGES:
        raise ValueError(f"La fuente supera el límite de {MAX_PAGES:,} páginas.")
    return refs


def _relative_ref(ref: str) -> PurePosixPath:
    relative = PurePosixPath(ref)
    if not relative.parts or "\\" in ref or ":" in ref or relative.is_absolute() or ".." in relative.parts:
        raise ValueError("La referencia de página contiene una ruta no válida.")
    return relative


def _archive_pages(archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    entries = archive.infolist()
    if len(entries) > MAX_ARCHIVE_ENTRIES:
        raise ValueError("El archivo comprimido contiene demasiadas entradas.")

    pages = {}
    names = set()
    total = 0
    for member in entries:
        if member.is_dir():
            continue
        relative = _relative_ref(member.filename)
        if relative.suffix.lower() not in IMAGE_SUFFIXES or any(part.startswith(".") for part in relative.parts):
            continue
        mode = stat.S_IFMT(member.external_attr >> 16)
        if mode not in (0, stat.S_IFREG) or member.flag_bits & 1:
            raise ValueError("El archivo contiene una página cifrada o un enlace.")
        if member.file_size > MAX_IMAGE_BYTES or (member.file_size > 8 * 1024**2 and member.file_size > 1000 * member.compress_size):
            raise ValueError("Una página del archivo supera el tamaño permitido.")
        total += member.file_size
        if total > MAX_ARCHIVE_BYTES:
            raise ValueError("El tamaño descomprimido de la obra supera el límite permitido.")
        normalized = relative.as_posix().casefold()
        if normalized in names:
            raise ValueError("El archivo comprimido contiene nombres de página duplicados.")
        names.add(normalized)
        pages[member.filename] = member
    return pages


def _is_reparse_point(path: Path) -> bool:
    metadata = path.lstat()
    return stat.S_ISLNK(metadata.st_mode) or bool(
        getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def inspect_source(path: Path) -> list[str]:
    """Return ordered references without decoding the whole book."""
    path = Path(path)
    if path.is_dir():
        refs = []
        for root, dirs, files in os.walk(path, followlinks=False):
            folder = Path(root)
            dirs[:] = [name for name in dirs if not name.startswith(".") and not _is_reparse_point(folder / name)]
            for filename in files:
                candidate = folder / filename
                if candidate.suffix.lower() in IMAGE_SUFFIXES and not filename.startswith(".") and not _is_reparse_point(candidate):
                    refs.append(candidate.relative_to(path).as_posix())
                    if len(refs) > MAX_PAGES:
                        raise ValueError(f"La carpeta supera el límite de {MAX_PAGES:,} páginas.")
        return _page_refs(sorted(refs, key=_natural_key))
    if not path.is_file():
        raise FileNotFoundError("No se encontró la fuente de la obra.")

    suffix = path.suffix.lower()
    if suffix == ".pdf":
        import pypdfium2 as pdfium

        with _PDF_LOCK, closing(pdfium.PdfDocument(path)) as document:
            count = len(document)
            if count > MAX_PAGES:
                raise ValueError(f"El PDF supera el límite de {MAX_PAGES:,} páginas.")
            return _page_refs([str(index) for index in range(count)])
    if suffix in ARCHIVE_SUFFIXES:
        with zipfile.ZipFile(path) as archive:
            return _page_refs(sorted(_archive_pages(archive), key=_natural_key))
    if suffix in IMAGE_SUFFIXES:
        if path.stat().st_size > MAX_IMAGE_BYTES:
            raise ValueError("La imagen supera el tamaño de archivo permitido.")
        with Image.open(path) as image:
            _check_dimensions(*image.size)
            frames = getattr(image, "n_frames", 1) if suffix in {".tiff", ".tif"} else 1
        if frames > MAX_PAGES:
            raise ValueError(f"El TIFF supera el límite de {MAX_PAGES:,} páginas.")
        return _page_refs([str(index) for index in range(frames)])
    raise ValueError("Formato de entrada no compatible.")


def chapter_names(path: Path, refs: list[str]) -> list[str]:
    if path.is_dir() or path.suffix.lower() in ARCHIVE_SUFFIXES:
        return [PurePosixPath(ref).parent.name[:120] for ref in refs]
    if path.suffix.lower() != '.pdf':
        return [''] * len(refs)
    import pypdfium2 as pdfium
    from bisect import bisect_right

    levels = {0: {}, 1: {}}
    with _PDF_LOCK, closing(pdfium.PdfDocument(path)) as document:
        for bookmark in islice(document.get_toc(max_depth=2), MAX_PAGES):
            try:
                destination = bookmark.get_dest()
                index = destination.get_index() if destination else None
                if index is None or not 0 <= index < len(document):
                    continue
                title = ' '.join(bookmark.get_title().split())[:120]
                if title:
                    levels[bookmark.level].setdefault(index, title)
            except (ValueError, RuntimeError, UnicodeError):
                continue
    chapters = levels[0] if len(levels[0]) > 1 or not levels[1] else levels[0] | levels[1]
    starts = sorted(chapters)
    selected = [bisect_right(starts, _ref_index(ref)) - 1 for ref in refs]
    return [chapters[starts[index]] if index >= 0 else '' for index in selected]


def _check_dimensions(width: int, height: int) -> None:
    if width < 1 or height < 1 or width * height > MAX_PIXELS:
        raise ValueError("Las dimensiones de la página superan el límite permitido.")


def _decode_image(source, frame: int = 0, fit: tuple[int, int] | None = None) -> Image.Image:
    with Image.open(source) as raw:
        raw.seek(frame)
        _check_dimensions(*raw.size)
        if fit and raw.format == "JPEG":
            raw.draft("RGB", (max(fit), max(fit)))
        image = ImageOps.exif_transpose(raw)
        if fit:
            image.thumbnail(fit, Image.Resampling.LANCZOS, reducing_gap=2)
        if "A" in image.getbands() or "transparency" in image.info:
            alpha = image.convert("RGBA")
            white = Image.new("RGB", alpha.size, "white")
            white.paste(alpha, mask=alpha.getchannel("A"))
            return white
        return image.convert("RGB")


def _ref_index(ref: str) -> int:
    if not re.fullmatch(r"[0-9]{1,6}", ref):
        raise ValueError("Índice de página no válido.")
    return int(ref)


def _extract_pdf_scan(page) -> Image.Image | None:
    import pypdfium2 as pdfium
    from pypdfium2 import raw

    if (page.get_rotation() != 0 or raw.FPDFPage_GetAnnotCount(page) != 0
            or raw.FPDFPage_CountObjects(page) != 1 or raw.FPDFPage_HasTransparency(page)):
        return None
    try:
        source = next(page.get_objects(max_depth=0), None)
        if not isinstance(source, pdfium.PdfImage):
            return None
        active = raw.FPDF_BOOL()
        if (not raw.FPDFPageObj_GetIsActive(source, ctypes.byref(active)) or not active.value
                or raw.FPDFPageObj_CountMarks(source) != 0 or raw.FPDFPageObj_HasTransparency(source)):
            return None
        clip = raw.FPDFPageObj_GetClipPath(source)
        if not clip or raw.FPDFClipPath_CountPaths(clip) != -1:
            return None

        a, b, c, d, e, f = source.get_matrix().get()
        x0, y0, x1, y1 = page.get_bbox()
        if a <= 0 or d <= 0 or b != 0 or c != 0:
            return None
        if any(not math.isclose(actual, expected, rel_tol=0, abs_tol=0.001)
               for actual, expected in zip((e, f, e + a, f + d), (x0, y0, x1, y1))):
            return None
        px_w, px_h = source.get_px_size()
        _check_dimensions(px_w, px_h)
        if not math.isclose(px_w / px_h, a / d, rel_tol=0.002):
            return None
        if not set(source.get_filters()) <= {"DCTDecode", "FlateDecode"}:
            return None

        # Unlike the unrendered bitmap or raw stream, this includes PDF image
        # masks and decoding rules. Only use it if the native image is opaque.
        with closing(source.get_bitmap(render=True)) as bitmap:
            if (bitmap.width, bitmap.height) != (px_w, px_h):
                return None
            # All borrowed images end inside this block. The RGB conversion
            # returned to the caller has independent PIL-owned storage.
            bitmap.warn_on_close = False
            with bitmap.to_pil() as image:
                if "A" not in image.getbands() or image.getchannel("A").getextrema() != (255, 255):
                    return None
                return image.convert("RGB")
    except (pdfium.PdfiumError, ValueError, OverflowError):
        return None


def _render_pdf(path: Path, ref: str, fit: tuple[int, int] | None = None, *, native_scan: bool = True) -> Image.Image:
    import pypdfium2 as pdfium

    index = _ref_index(ref)
    with _PDF_LOCK, closing(pdfium.PdfDocument(path)) as document:
        with closing(document[index]) as page:
            width, height = page.get_size()
            if not math.isfinite(width * height) or min(width, height) <= 0:
                raise ValueError("La página del PDF tiene dimensiones inválidas.")
            if fit is None and native_scan:
                scan = _extract_pdf_scan(page)
                if scan is not None:
                    return scan
            scale = min(2.8, 4000 / max(width, height))
            if fit:
                scale = min(scale, fit[0] / width, fit[1] / height)
            _check_dimensions(math.ceil(width * scale), math.ceil(height * scale))
            with closing(page.render(scale=scale, fill_color=(255, 255, 255, 255), draw_annots=True, may_draw_forms=False)) as bitmap:
                image = bitmap.to_pil().convert("RGB")
                if fit:
                    image.thumbnail(fit, Image.Resampling.LANCZOS)
                return image


def _aligned_pdf_reading(line, candidate):
    """Restore word boundaries only when the PDF and raster agree on the characters."""
    candidate = candidate.strip()
    if not candidate or '\n' in candidate or '\r' in candidate:
        return line
    # The middle slice may omit punctuation below the baseline.
    ending = '.,!?…'
    core = line.rstrip(ending)
    proposed = candidate.rstrip(ending)
    if (len(core) >= 5 and re.search(r'[A-Za-z]', core)
            and not re.search(r'\s[,.;!?]', proposed)
            and ''.join(core.split()) == ''.join(proposed.split())):
        return ' '.join(proposed.split()) + line[len(core):]
    return line


def refine_pdf_spacing(path, ref, size, regions):
    """Use the visible OCR as an anchor. Ignore a missing, displaced or mismatched text layer."""
    import pypdfium2 as pdfium

    horizontal = [r for r in regions if r.get('language') == 'en' and not r.get('vertical')
                  and not r.get('manual') and r.get('glyph_boxes') and r.get('original')]
    if not horizontal:
        return 0
    changes = []
    try:
        with _PDF_LOCK, closing(pdfium.PdfDocument(path)) as document, closing(document[_ref_index(ref)]) as page:
            width, height = page.get_size()
            if page.get_rotation() or any(abs(value) > .01 for value in page.get_bbox()[:2]):
                return 0
            sx, sy = width / size[0], height / size[1]
            if abs(sx - sy) > .01 * max(sx, sy):
                return 0
            with closing(page.get_textpage()) as text:
                if not 0 < text.count_chars() <= 40_000:
                    return 0
                for region in horizontal:
                    lines = region['original'].splitlines()
                    boxes = region['glyph_boxes']
                    if len(lines) != len(boxes):
                        continue
                    for index, (left, top, right, bottom) in enumerate(boxes):
                        margin = (bottom - top) * .36
                        candidate = text.get_text_bounded(left=left * sx, right=right * sx,
                                                          bottom=height - (bottom - margin) * sy,
                                                          top=height - (top + margin) * sy)
                        lines[index] = _aligned_pdf_reading(lines[index], candidate)
                    updated = '\n'.join(lines)
                    if updated != region['original']:
                        changes.append((region, updated))
    except (pdfium.PdfiumError, OSError, ValueError, OverflowError):
        return 0
    for region, updated in changes:
        region.setdefault('raw_ocr', region['original'])
        region.update(original=updated, pdf_spacing=True)
    return len(changes)


def _read_page(path: Path, ref: str, fit: tuple[int, int] | None = None, *, native_scan: bool = True) -> Image.Image:
    path = Path(path)
    if path.is_dir():
        root = path.resolve()
        child = root.joinpath(*_relative_ref(ref).parts).resolve(strict=True)
        if not child.is_relative_to(root) or child.suffix.lower() not in IMAGE_SUFFIXES:
            raise ValueError("La imagen seleccionada no pertenece a la carpeta de la obra.")
        if child.stat().st_size > MAX_IMAGE_BYTES:
            raise ValueError("La imagen supera el tamaño de archivo permitido.")
        return _decode_image(child, fit=fit)

    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _render_pdf(path, ref, fit, native_scan=native_scan)
    if suffix in ARCHIVE_SUFFIXES:
        _relative_ref(ref)
        with zipfile.ZipFile(path) as archive:
            member = _archive_pages(archive).get(ref)
            if member is None:
                raise ValueError("La página ya no existe en el archivo comprimido.")
            with archive.open(member) as source:
                return _decode_image(source, fit=fit)
    if suffix in IMAGE_SUFFIXES:
        if path.stat().st_size > MAX_IMAGE_BYTES:
            raise ValueError("La imagen supera el tamaño de archivo permitido.")
        return _decode_image(path, _ref_index(ref), fit)
    raise ValueError("Formato de entrada no compatible.")


def load_page(path: Path, ref: str, *, native_scan: bool = True) -> Image.Image:
    """Decode one page in RGB, without extracting archive members to disk."""
    return _read_page(path, ref, native_scan=native_scan)


def make_thumbnail(path: Path, ref: str, max_width: int = 62, max_height: int = 84) -> Image.Image:
    """Read a small RGB preview and use reduced-size PDF or JPEG decoding."""
    if not 1 <= max_width <= 1024 or not 1 <= max_height <= 1024:
        raise ValueError("Las dimensiones de la miniatura no son válidas.")
    return _read_page(path, ref, (max_width, max_height))


@lru_cache(maxsize=3)
def _ocr_engine(language: str = ""):
    import rapidocr
    from rapidocr.utils.process_img import map_boxes_to_original

    class PageOCR(rapidocr.RapidOCR):
        def build_final_output(self, ori_img, det_res, cls_res, rec_res, cropped_img_list, op_record):
            # RapidOCR's standard output discards detections with empty text.
            # Keep those polygons so the editor can present them for review.
            boxes = det_res.boxes
            if boxes is not None:
                boxes = map_boxes_to_original(boxes, op_record, *ori_img.shape[:2])
            return boxes, rec_res.txts, rec_res.scores

    params = {
        "Global.text_score": 0.0,
        "Global.log_level": "error",
        "Global.max_side_len": MAX_OCR_SIDE,
        "Det.limit_side_len": 960,
        "Det.limit_type": "max",
        "EngineConfig.onnxruntime.intra_op_num_threads": min(2, os.cpu_count() or 1),
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        "EngineConfig.onnxruntime.use_cuda": False,
        "EngineConfig.onnxruntime.use_dml": False,
        "EngineConfig.onnxruntime.enable_cpu_mem_arena": False,
        "Rec.rec_batch_num": 3,
    }
    model_dir = Path(rapidocr.__file__).parent / "models"
    assets = {stage: (model_dir / filename, checksum) for stage, (filename, checksum) in _OCR_ASSETS.items()}
    if language in _EXTENDED_RECOGNIZERS:
        recognizer_name, filename, checksum = _EXTENDED_RECOGNIZERS[language]
        assets["Rec"] = (_EXTENDED_OCR_DIR / filename, checksum)
        params.update({"Rec.lang_type": recognizer_name, "Rec.ocr_version": rapidocr.OCRVersion.PPOCRV5,
                       "Rec.model_type": rapidocr.ModelType.MOBILE})
    for stage, (model, checksum) in assets.items():
        if not model.is_file():
            raise RuntimeError("Falta un modelo OCR local. Ejecuta REPARAR.bat.")
        if _sha256(model) != checksum:
            raise RuntimeError("Un modelo OCR local está dañado. Ejecuta REPARAR.bat.")
        params[f"{stage}.model_path"] = str(model)
    cv2.setNumThreads(min(2, os.cpu_count() or 1))
    return PageOCR(params=params)


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _manual_language(language: str) -> str:
    return "" if language.lower() in {"auto", "automatico", "automático"} else language


def _script_language(text: str) -> str:
    if _KANA.search(text):
        return "ja"
    if _KOREAN.search(text):
        return "ko"
    if _CYRILLIC.search(text):
        return "ru"
    if _HAN.search(text):
        return "han"
    return "latin" if re.search(r"[a-zA-Z]", text) else "unknown"


@lru_cache(maxsize=1)
def _language_identifier():
    try:
        from py3langid.langid import MODEL_FILE, LanguageIdentifier
    except ImportError:
        return None
    identifier = LanguageIdentifier.from_model_file(MODEL_FILE, norm_probs=True)
    identifier.set_languages(["en", "es", "fr", "pt", "it", "de", "ja", "zh", "ko", "ru"])
    return identifier


@lru_cache(maxsize=1)
def _han_variants() -> tuple[set[str], set[str]]:
    variants = []
    for name, checksum in _HAN_DICTIONARIES.items():
        path = _EXTENDED_OCR_DIR / name
        if not path.is_file() or _sha256(path) != checksum:
            return set(), set()
        with path.open(encoding="utf-8") as stream:
            variants.append({line.split("\t", 1)[0] for line in stream if "\t" in line})
    simplified, traditional = variants
    return simplified - traditional, traditional - simplified


_SHORT_ENGLISH_CUES = frozenset(
    ("could", "did", "give", "here", "might", "please", "should", "take", "their", "them", "there",
     "these", "they", "this", "those", "wait", "what", "when", "where", "which", "with", "would", "your")
)


def _contextual_latin_labels(regions):
    """Resolve short labels only when language ranking and separate, longer text agree."""
    # Freeze the witnesses so a recovered label cannot legitimize the next one.
    witnesses = [(i, r['id'], r['language'], set(re.findall(r'[a-z]{4,}', r['original'].casefold())))
                 for i,r in enumerate(regions) if r.get('language') in {'en','es','fr','it','pt','de'}
                 and len(r.get('original','').split()) >= 3 and not r.get('skip') and not r.get('manual')]
    if not witnesses:
        return
    for i, region in enumerate(regions):
        text = region.get('original', '').strip()
        if (region.get('language') != 'unknown' or region.get('manual') or region.get('skip')
                or region.get('kind') not in ('art_text','sign','title','unknown')
                or not text.isascii() or not 2 <= len(text.split()) <= 6):
            continue
        terms = {w for w in re.findall(r'[a-z]+', text.casefold()) if len(w) >= 4}
        evidence = [(key,tag,sorted(terms & words)) for j,key,tag,words in witnesses
                    if abs(i-j) <= 4 and terms & words]
        if not evidence or len({tag for _,tag,_ in evidence}) != 1:
            continue
        identifier = _language_identifier()
        ranked = identifier.rank(text) if identifier else []
        if (len(ranked) < 2 or ranked[0][0] != evidence[0][1] or ranked[0][1] < .35
                or ranked[0][1] - ranked[1][1] < .12):
            continue
        region['language_evidence'] = {'previous':'unknown','region':evidence[0][0],
                                       'terms':evidence[0][2],'score':float(ranked[0][1])}
        region['language'] = ranked[0][0]
        region['flags'] = [flag for flag in region.get('flags', ()) if flag != 'Idioma sin determinar']


def _language(text: str, manual: str, rtl: bool) -> str:
    if manual:
        return manual
    script = _script_language(text)
    if script not in {"latin", "han"}:
        return script

    identifier = _language_identifier()
    tag, certainty = identifier.classify(text[:1024]) if identifier is not None else ("unknown", 0)
    if script == "latin":
        if tag in {"en", "es", "fr", "pt", "it", "de"} and certainty >= 0.78:
            return tag
        if identifier is not None and tag == "en" and .35 <= certainty < .78 and text.isascii():
            words = re.findall(r"[a-z]+", text.casefold())
            if 3 <= len(words) <= 7 and _SHORT_ENGLISH_CUES.intersection(words):
                ranked = identifier.rank(text)
                if len(ranked) > 1 and certainty - ranked[1][1] >= .12:
                    return "en"
        return "en" if identifier is None else "unknown"

    if (tag == "ja" and certainty >= 0.85) or (rtl and (tag != "zh" or certainty < 0.85)):
        return "ja"
    simplified, traditional = _han_variants()
    simple_matches = len(set(text) & simplified)
    traditional_matches = len(set(text) & traditional)
    return "zh-TR" if traditional_matches >= 2 and traditional_matches > simple_matches else "zh"


def _recover_extra_scripts(pixels, boxes, strings, scores):
    """Use the small optional recognizers only on poor primary reads."""
    from rapidocr.utils.process_img import get_rotate_crop_image

    strings = list(strings) if strings is not None else []
    scores = list(scores) if scores is not None else []
    strings.extend([""] * (len(boxes) - len(strings)))
    scores.extend([0.0] * (len(boxes) - len(scores)))
    pending = [index for index, (text, confidence) in enumerate(zip(strings, scores))
               if not any(char.isalpha() for char in text) or confidence < 0.70][:12]
    refinements = {}
    if not pending:
        return strings, scores, refinements

    available = [tag for tag, details in _EXTENDED_RECOGNIZERS.items() if (_EXTENDED_OCR_DIR / details[1]).is_file()]
    if not available:
        return strings, scores, refinements
    pending = [index for index in pending if boxes[index].shape == (4, 2) and np.isfinite(boxes[index]).all()
               and 3 <= np.ptp(boxes[index], axis=0).min() <= 240]
    if not pending:
        return strings, scores, refinements
    crops = []
    for index in pending:
        points = np.array(boxes[index], dtype=np.float32, copy=True)
        crop = get_rotate_crop_image(pixels, points)
        height, width = crop.shape[:2]
        if max(height, width) > 1440:
            factor = 1440 / max(height, width)
            crop = cv2.resize(crop, (max(1, round(width * factor)), max(1, round(height * factor))), interpolation=cv2.INTER_AREA)
        crops.append(crop)
    for language in available:
        try:
            result = _ocr_engine(language).recognize_txt(crops)
        except (OSError, ValueError, RuntimeError):
            continue
        pattern = _KOREAN if language == "ko" else _CYRILLIC
        for index, text, confidence in zip(pending, result.txts, result.scores):
            matched = len(pattern.findall(text))
            if matched < max(3, 0.70 * sum(char.isalpha() for char in text)) or confidence < 0.88:
                continue
            prior = strings[index]
            if index in refinements or (sum(char.isalpha() for char in prior) >= 3 and confidence < scores[index] + 0.16):
                continue
            refinements[index] = (language, prior)
            strings[index], scores[index] = text, confidence
    return strings, scores, refinements


def _box_for(points: np.ndarray, width: int, height: int) -> Box:
    minimum = np.floor(points.min(axis=0)).astype(int)
    maximum = np.ceil(points.max(axis=0)).astype(int) + 1
    return max(0, int(minimum[0])), max(0, int(minimum[1])), min(width, int(maximum[0])), min(height, int(maximum[1]))


def _union(boxes) -> Box:
    return min(box[0] for box in boxes), min(box[1] for box in boxes), max(box[2] for box in boxes), max(box[3] for box in boxes)


@dataclass
class _Line:
    box: Box
    polygon: list[list[int]]
    text: str
    confidence: float | None
    language: str
    vertical: bool
    first_pass: str | None = None
    engine: str = "PP-OCRv6"
    diagnostic: dict = field(default_factory=dict)
    style: dict | None = None
    ruby: list[tuple[_Line, str]] = field(default_factory=list)


def _neighbors(first: _Line, second: _Line, gray: np.ndarray) -> bool:
    same_language = first.language == second.language or {first.language, second.language} == {"han", "ja"}
    if first.vertical != second.vertical or not same_language:
        return False
    near_axis, along_axis = (0, 1) if first.vertical else (1, 0)
    a, b = sorted((first.box, second.box), key=lambda box: box[near_axis])
    size_a = a[near_axis + 2] - a[near_axis]
    size_b = b[near_axis + 2] - b[near_axis]
    gap = b[near_axis] - a[near_axis + 2]
    if gap > max(5, min(size_a, size_b) * 0.75) or max(size_a, size_b) > 2 * min(size_a, size_b):
        return False
    if b[near_axis] + b[near_axis + 2] <= a[near_axis] + a[near_axis + 2] + min(size_a, size_b) / 2:
        return False

    start = max(a[along_axis], b[along_axis])
    end = min(a[along_axis + 2], b[along_axis + 2])
    short = min(a[along_axis + 2] - a[along_axis], b[along_axis + 2] - b[along_axis])
    if end - start < 0.4 * short:
        return False
    if first.language in ("latin", "en", "es", "fr", "pt", "it", "de") and not first.vertical:
        earlier, later = (first, second) if first.box == a else (second, first)
        if (earlier.text.rstrip().endswith((".", "!", "?", "…")) and len(earlier.text) >= 8
                and (later.confidence or 0) < .67 and re.fullmatch(r"[A-HJ-Z0-9]", later.text.strip())):
            return False
        if gap >= .40 * min(size_a, size_b):
            edge_distance = min(abs(a[0]-b[0]), abs(a[2]-b[2]))
            centre_distance = abs((a[0]+a[2])-(b[0]+b[2])) / 2
            if min(edge_distance, centre_distance) > .28 * short:
                return False
    if gap <= 1:
        return True
    bridge = gray[start:end, a[2]:b[0]] if first.vertical else gray[a[3]:b[1], start:end]
    return float(np.mean(bridge > 200)) >= 0.8


def _diagram_groups(group):
    """Keep labels and formulas at their coordinates instead of wrapping them into prose."""
    if len(group) < 2 or group[0].vertical or not any(re.search(r'[A-Za-z]{2}', line.text) for line in group):
        return [group]
    numeric = [bool(re.fullmatch(r'[\d\s.,+×÷=*/()−-]+', line.text) and re.search(r'\d', line.text))
               for line in group]
    if not any(is_number and len(re.findall(r'\d+', line.text)) >= 3
               for is_number, line in zip(numeric, group, strict=True)):
        return [group]
    for index, line in enumerate(group[:-1]):
        if numeric[index + 1] and re.fullmatch(r'[Oo0○]{3,}', line.text.strip()):
            numeric[index] = True
    groups = []
    for index, line in enumerate(group):
        if index == 0 or numeric[index] != numeric[index - 1]:
            groups.append([])
        groups[-1].append(line)
    return groups


def _group_lines(lines: list[_Line], gray: np.ndarray) -> list[list[_Line]]:
    remaining = list(lines)
    groups = []
    while remaining:
        group = [remaining.pop(0)]
        for line in group:
            separate = []
            for other in remaining:
                if _neighbors(line, other, gray):
                    group.append(other)
                else:
                    separate.append(other)
            remaining = separate
        if group[0].vertical:
            group.sort(key=lambda item: (-item.box[2], item.box[1]))
        else:
            group.sort(key=lambda item: (item.box[1], item.box[0]))
        groups.extend(_diagram_groups(group))
    return groups


def _reading_order(groups: list[list[_Line]], rtl: bool) -> list[list[_Line]]:
    return _order_rows([(_union([line.box for line in group]), group) for group in groups], rtl)


def _order_rows(items: list, rtl: bool) -> list:
    ordered = list(items)
    ordered.sort(key=lambda item: (item[0][1], item[0][0]))
    result = []
    while ordered:
        first_box, first_group = ordered.pop(0)
        row = [(first_box, first_group)]
        below = []
        for box, group in ordered:
            overlap = min(first_box[3], box[3]) - max(first_box[1], box[1])
            row_height = min(first_box[3] - first_box[1], box[3] - box[1])
            if overlap >= 0.48 * row_height:
                row.append((box, group))
            else:
                below.append((box, group))
        row.sort(key=lambda item: item[0][2 if rtl else 0], reverse=rtl)
        result.extend(group for _, group in row)
        ordered = below
    return result


def _right_to_left(reading_order: str) -> bool:
    return reading_order.lower() in {"rtl", "right-to-left", "derecha a izquierda"}


def _contour_box(contour) -> Box:
    x, y, width, height = cv2.boundingRect(contour)
    return x, y, x + width, y + height


def _area(box: Box) -> int:
    return (box[2] - box[0]) * (box[3] - box[1])


def _contains(outer: Box, inner: Box) -> bool:
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def _same_frame(first: Box, second: Box) -> bool:
    smaller = min(_area(first), _area(second))
    larger = max(_area(first), _area(second))
    if smaller < 0.85 * larger:
        return False
    overlap = (max(0, min(first[2], second[2]) - max(first[0], second[0]))
               * max(0, min(first[3], second[3]) - max(first[1], second[1])))
    return overlap >= 0.95 * smaller


def _rectangle(contour, box: Box) -> bool:
    if cv2.contourArea(contour) < 0.91 * _area(box):
        return False
    points = cv2.approxPolyDP(contour, 0.018 * cv2.arcLength(contour, True), True)
    if len(points) != 4 or not cv2.isContourConvex(points):
        return False
    x0, y0, x1, y1 = box
    corners = ((x0, y0), (x1 - 1, y0), (x1 - 1, y1 - 1), (x0, y1 - 1))
    tolerance = max(2.5, 0.055 * min(x1 - x0, y1 - y0))
    distances = np.linalg.norm(points.reshape(4, 1, 2) - np.asarray(corners), axis=2)
    return bool(np.all(distances.min(axis=0) <= tolerance))


def _panel_boxes(gray: np.ndarray, rtl: bool) -> list[Box]:
    height, width = gray.shape
    contours, _ = cv2.findContours(cv2.inRange(gray, 0, 96), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    possible = []
    for contour in contours:
        box = _contour_box(contour)
        span_x, span_y = box[2] - box[0], box[3] - box[1]
        if span_x < 0.16 * width or span_y < 0.15 * height or _area(box) < 0.045 * width * height:
            continue
        if _rectangle(contour, box):
            possible.append(box)

    unique = []
    for box in sorted(possible, key=_area, reverse=True):
        if not any(_same_frame(box, kept) for kept in unique):
            unique.append(box)

    # A page border can surround multiple sibling panels. Discard that border
    # before removing the smaller frames contained in actual panels.
    frames = []
    for box in unique:
        inside = [child for child in unique if child != box and _contains(box, child)]
        top_inside = [child for child in inside if not any(parent != child and _contains(parent, child) for parent in inside)]
        separated = all(not _box_overlaps(a, b) for i, a in enumerate(top_inside) for b in top_inside[i + 1:])
        if len(top_inside) < 2 or not separated or sum(map(_area, top_inside)) < 0.36 * _area(box):
            frames.append(box)

    top_frames = [box for box in frames if not any(parent != box and _contains(parent, box) for parent in frames)]
    return _order_rows([(box, box) for box in top_frames], rtl)


def _scale_box(box: Box, scale: np.ndarray) -> Box:
    return tuple(int(round(value * scale[i % 2])) for i, value in enumerate(box))


def _panels_for(gray: np.ndarray, scale: np.ndarray, rtl: bool) -> list[dict]:
    return [{"id": f"p{index:04d}", "box": list(_scale_box(box, scale))}
            for index, box in enumerate(_panel_boxes(gray, rtl), 1)]


def detect_panels(image: Image.Image, reading_order: str = "ltr") -> list[dict]:
    """Find clear rectangular panel candidates in page coordinates."""
    sample = image.convert("L")
    sample.thumbnail((MAX_OCR_SIDE, MAX_OCR_SIDE), Image.Resampling.LANCZOS)
    scale = np.asarray((image.width / sample.width, image.height / sample.height))
    return _panels_for(np.asarray(sample), scale, _right_to_left(reading_order))


def _assign_panel(region, panels):
    """Keep the panel ID and the font reference in the same page coordinates."""
    panel = next((item for item in panels if _contains(item["box"], region["box"])), None)
    region["panel_id"] = panel["id"] if panel else None
    if panel:
        region["panel_box"] = list(panel["box"])
    else:
        region.pop("panel_box", None)


def _text_enclosures(gray: np.ndarray) -> list[tuple[Box, np.ndarray, str]]:
    height, width = gray.shape
    contours, hierarchy = cv2.findContours(cv2.inRange(gray, 220, 255), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None:
        return []
    enclosures = []
    for index, contour in enumerate(contours):
        if hierarchy[0, index, 3] != -1:
            continue
        box = _contour_box(contour)
        area = _area(box)
        if not 0.0025 * width * height <= area <= 0.72 * width * height:
            continue
        x0, y0, x1, y1 = box
        if min(x0, y0, width - x1, height - y1) < 2 or min(x1 - x0, y1 - y0) < 18:
            continue
        if _rectangle(contour, box):
            enclosures.append((box, contour, "narration"))
        else:
            fill = cv2.contourArea(contour) / area
            hull_area = cv2.contourArea(cv2.convexHull(contour))
            solidity_floor = 0.90 if fill < 0.62 else 0.86
            if 0.58 <= fill <= 0.90 and hull_area > 0 and cv2.contourArea(contour) / hull_area >= solidity_floor:
                enclosures.append((box, contour, "dialogue"))
    return sorted(enclosures, key=lambda item: _area(item[0]))


def _matching_enclosure(boxes: list[Box], scale: np.ndarray, enclosures: list):
    boxes = [_scale_box(box, 1 / scale) for box in boxes]
    text = _union(boxes)
    for enclosure, contour, kind in enclosures:
        if not _contains(enclosure, text) or _area(enclosure) < 1.45 * _area(text):
            continue
        centers = [((x0 + x1) / 2, (y0 + y1) / 2) for x0, y0, x1, y1 in boxes]
        if all(cv2.pointPolygonTest(contour, center, False) >= 0 for center in centers):
            return enclosure, contour, kind
    return None


def _region_kind(boxes: list[Box], scale: np.ndarray, background: str, enclosures: list) -> str:
    enclosure = _matching_enclosure(boxes, scale, enclosures)
    if enclosure is not None:
        return enclosure[2]
    return "art_text" if background == "complex" else "unknown"


def _unread_balloon_boxes(image: Image.Image, regions: list[dict]) -> list[Box]:
    """Find closed balloons with glyph-sized marks and no corresponding OCR region."""
    sample = image.convert('L')
    sample.thumbnail((MAX_OCR_SIDE, MAX_OCR_SIDE), Image.Resampling.LANCZOS)
    gray = np.asarray(sample)
    scale = np.asarray((image.width / sample.width, image.height / sample.height))
    centers = [((box[0] + box[2]) / (2 * scale[0]), (box[1] + box[3]) / (2 * scale[1]))
               for region in regions if (box := _clip_box(region.get('box'), *image.size)) is not None]
    boxes = []
    for (x, y, x1, y1), contour, kind in _text_enclosures(gray):
        width, height = x1 - x, y1 - y
        if kind != 'dialogue' or width * height > gray.size * .14 or any(cv2.pointPolygonTest(contour, point, False) >= 0 for point in centers):
            continue
        mask = np.zeros((height + 2, width + 2), np.uint8)
        cv2.drawContours(mask, [contour - np.asarray((x - 1, y - 1))], -1, 255, cv2.FILLED)
        margin = max(3, round(min(width, height) * .09))
        interior = cv2.distanceTransform(mask, cv2.DIST_L2, 3)[1:-1, 1:-1] >= margin
        ink = ((gray[y:y1, x:x1] < 140) & interior).astype(np.uint8)
        _, _, components, _ = cv2.connectedComponentsWithStats(ink)
        textlike = sum(4 <= w <= width * .46 and 5 <= h <= height * .46 and 10 <= area <= width * height * .05
                       for _, _, w, h, area in components[1:])
        if textlike >= 3:
            boxes.append(_scale_box((x, y, x1, y1), scale))
    return boxes


def unread_balloon_count(image: Image.Image, regions: list[dict]) -> int:
    return len(_unread_balloon_boxes(image, regions))


def _original_ink_remains(original, output, box, *, dual_polarity=False, light_ink=None) -> bool:
    with original.crop(box).convert("L") as before, output.crop(box).convert("L") as after:
        gray = np.asarray(before)
        rendered = np.asarray(after)
        masks = (gray >= 206, gray <= 92)
        if light_ink is not None:
            masks = (masks[0 if light_ink else 1],)
        elif not dual_polarity:
            masks = (masks[0 if float(np.median(gray)) < 113 else 1],)
        for mask in masks:
            if not 0.03 <= float(np.mean(mask)) <= .55 or int(np.count_nonzero(mask)) < 25:
                continue
            unchanged = np.abs(gray[mask].astype(np.int16) - rendered[mask]) <= 4
            if float(np.mean(unchanged)) >= .94:
                return True
        return False


def _check_supported_residual(region, source_language=""):
    original = str(region.get("original") or "")
    replacement = str(region.get("translation") or "")
    original_key, replacement_key = (
        re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()) for text in (original, replacement)
    )
    if not original_key or not replacement_key or original_key == replacement_key:
        return False
    language = region.get("language") or source_language
    kind = region.get("kind")
    if language == "en":
        letters = re.findall(r"[A-Za-z]", original)
        confidence = region.get("confidence") or 0
        return (len(letters) >= 3 and len(letters) >= .60 * sum(letter.isalnum() for letter in original)
                and (kind in ("dialogue", "narration") or confidence >= .86))
    return len(_CJK_GLYPH.findall(original)) >= 3 and (region.get("confidence") or 0) >= .86


@dataclass(frozen=True)
class _SourceInk:
    extent: Box
    original: np.ndarray
    background: np.ndarray
    repair_mask: np.ndarray
    labels: np.ndarray

    def residual(self, rendered, lettering):
        changed = np.max(np.abs(self.original.astype(np.int16) - rendered), axis=2) > 5
        reference = self.labels.copy()
        if lettering is not None and _box_overlaps(self.extent, lettering):
            x, y = self.extent[:2]
            left, top, right, bottom = lettering
            reference[max(0, top - y):bottom - y, max(0, left - x):right - x] = 0
        sizes = np.bincount(self.labels.ravel())
        kept = np.bincount(reference[~changed], minlength=len(sizes))
        leftover = (kept >= 8) & (kept >= .78 * sizes)
        leftover[0] = False
        pixels = leftover[reference] & ~changed
        if np.count_nonzero(leftover) < 2 or np.count_nonzero(pixels) < max(18, .12 * np.count_nonzero(self.labels)):
            return None
        return pixels


def _source_ink_reference(image, box, polygon, *, vertical=False, artistic=False):
    from .glyph_segmentation import flat_ink, ramp_ink

    if _area(box) > 180_000 or max(box[2] - box[0], box[3] - box[1]) > 768:
        return None
    crop = _glyph_crop(image, box, polygon, 6)
    if crop is None:
        return None
    extent, array, support = crop
    if array.ndim == 2:
        array = cv2.cvtColor(array, cv2.COLOR_GRAY2RGB)
    elif array.shape[2] == 4:
        array = array[:, :, :3]
    description = flat_ink(array, support)
    if description is None and artistic:
        description = ramp_ink(array, support)
    if description is None:
        return None
    repaired, mask, _ = description
    strong = (mask != 0) & (np.max(np.abs(array.astype(np.int16) - repaired), axis=2) >= 27)
    _, labels, stats, centers = cv2.connectedComponentsWithStats(strong.astype(np.uint8))
    width, height = box[2] - box[0], box[3] - box[1]
    parts = []
    for index, (x, y, w, h, area) in enumerate(stats[1:], 1):
        # A filled box, edge of the drawing or single long stroke supplies no glyph evidence.
        cross, cross_size = (w, width) if vertical else (h, height)
        if (min(w, h) >= 2 and max(3, .14 * cross_size) <= cross <= .90 * cross_size
                and .16 <= w / h <= 3.6 and .12 <= area / (w * h) <= .90):
            parts.append(index)
    if len(parts) < 3:
        return None
    # Compare neighboring component centers along one reading axis. Curved artwork is
    # allowed more variation, but a cluster of drawing details cannot establish a row.
    axis = 0 if vertical else 1
    along = centers[parts, 1 - axis]
    across = centers[parts, axis]
    sizes = stats[parts, 2 + axis]
    center = np.median(across)
    tolerance = max(3, float(np.median(sizes)) * (.58 if artistic else .46))
    aligned = np.abs(across - center) <= tolerance
    if np.count_nonzero(aligned) < 3 or np.ptp(along[aligned]) < max(8, float(np.median(sizes))):
        return None
    chosen = np.zeros(len(stats), dtype=bool)
    chosen[np.asarray(parts)[aligned]] = True
    return _SourceInk(extent, array, repaired, mask != 0, np.where(chosen[labels], labels, 0))


def _retry_source_ink(image, line, polygon, patch, footprint, obstacles, *, vertical, artistic, detail):
    reference = _source_ink_reference(image, line, polygon, vertical=vertical, artistic=artistic)
    box, cleaned, mask, brightness = patch
    if reference is None or reference.extent != box:
        return patch
    previous_mask = np.asarray(mask) > 0
    before = np.where(previous_mask[..., None], np.asarray(cleaned), reference.original)
    leftover = reference.residual(before, footprint)
    if leftover is None:
        return patch
    old_count = int(np.count_nonzero(leftover))
    detail.update(stage="residual", code="source_ink", reason="rejected", before=old_count)
    near = cv2.dilate(leftover.astype(np.uint8), np.ones((5, 5), np.uint8)) != 0
    extra = reference.repair_mask & near & ~previous_mask
    if not extra.any() or np.count_nonzero(extra) > .15 * _area(line):
        return patch
    extra_image = Image.fromarray(extra.astype(np.uint8) * 255)
    if any(_mask_reaches_box(box, extra_image, other) for other in obstacles):
        detail["reason"] = "protected_region"
        return patch
    augmented = before.copy()
    augmented[extra] = reference.background[extra]
    difference = np.max(np.abs(reference.original[leftover].astype(np.int16) - augmented[leftover]), axis=1)
    new_count = int(np.count_nonzero(difference <= 5))
    if new_count > .45 * old_count:
        return patch
    detail.update(reason="accepted", after=new_count)
    return box, Image.fromarray(augmented), Image.fromarray((previous_mask | extra).astype(np.uint8) * 255), brightness


def _latin_art_box(original, candidate):
    """Require a word-like row of distinct glyphs before looking for an omitted Latin effect."""
    heights = [bottom - top for _, top, _, bottom in candidate.fragments]
    if min(heights) < .6 * max(heights):
        return None
    # Repeated icons, windows and dots can have an equally regular baseline.
    silhouettes = []
    for fragment in candidate.fragments:
        with original.crop(fragment).convert("L") as chip:
            gray = np.asarray(chip)
            ink = gray >= 206 if candidate.light_ink else gray <= 92
            silhouettes.append(cv2.resize(ink.astype(np.float32), (12, 12), interpolation=cv2.INTER_AREA))
    if max(float(np.abs(item - silhouettes[0]).mean()) for item in silhouettes[1:]) < .13:
        return None
    # Include a margin for the subsequent two-view OCR check, which requires interior glyphs.
    margin = max(5, round(float(np.median(heights)) * .32))
    box = _expanded(candidate.box, margin, margin, original.size)
    if _source_ink_reference(original, box, None, artistic=True) is not None:
        return box
    return None


def audit_page(original: Image.Image, output: Image.Image, regions: list[dict], *, trace=None) -> list[dict]:
    """Check coverage in the source and look for preserved source glyphs in edited regions."""
    if original.size != output.size:
        raise ValueError("La página compuesta debe conservar las dimensiones del original.")
    findings = []

    def add(code, box, message, region_id=None):
        findings.append({"code": code, "box": list(box), "region_id": region_id, "message": message})

    for box in _unread_balloon_boxes(original, regions)[:12]:
        add("unread_balloon", box, "El control de cobertura encontró un posible globo con texto sin OCR.")
    diagnostics = trace or {}
    detection = diagnostics.get("detection") or diagnostics
    japanese = detection.get("japanese_coverage") or detection.get("source_language") == "ja" or any(
        region.get("language") == "ja" or _KANA.search(region.get("original") or "") for region in regions)
    latin_audit = detection.get("source_language") in ("en", "auto") or any(
        region.get("language") == "en" for region in regions)
    if japanese or latin_audit:
        occupied = [box for region in regions if (box := _clip_box(region.get("box"), *original.size)) is not None]
        for candidate in art_candidates(original, exclude=occupied, limit=6, latin=not japanese):
            if len(candidate.fragments) < (3 if candidate.light_ink else 4):
                continue
            if any(overlap(candidate.box, item["box"]) > .70 for item in findings):
                continue
            if not _original_ink_remains(original, output, candidate.box, light_ink=candidate.light_ink):
                continue
            box = candidate.box if japanese else _latin_art_box(original, candidate)
            if box is not None:
                add("unread_art", box, "La auditoría encontró un posible texto artístico sin OCR.")

    composed = None
    if "render" in diagnostics:
        # The renderer already reports why an untouched region retains its source text.
        composed = {str(entry["region_id"]): entry for entry in diagnostics["render"]}
    for index, region in enumerate(regions, 1):
        original_text = (region.get("original") or "").strip()
        replacement = (region.get("translation") or "").strip()
        if region.get("skip") or not replacement or original_text == replacement:
            continue
        artistic = region.get("kind") in ("sfx", "art_text")
        check_geometry = _check_supported_residual(region, detection.get("source_language"))
        legacy_japanese = japanese and bool(_CJK_GLYPH.search(original_text))
        if not check_geometry and not legacy_japanese:
            continue
        region_id = str(region.get("id") or index)
        if composed is not None and region_id not in composed:
            continue
        box = _clip_box(region.get("box"), *original.size)
        if box is None:
            continue
        glyphs = region.get("glyph_boxes") or (box,)
        polygons = region.get("polygons") or ()
        lettering = _clip_box((composed or {}).get(region_id, {}).get("text_box"), *original.size)
        for index, raw in enumerate(glyphs):
            glyph = _clip_box(raw, *original.size)
            if glyph is None:
                continue
            residual = False
            if check_geometry:
                polygon = polygons[index] if index < len(polygons) else None
                reference = _source_ink_reference(original, glyph, polygon, vertical=region.get("vertical"), artistic=artistic)
                if reference is not None:
                    with output.crop(reference.extent).convert("RGB") as rendered:
                        residual = reference.residual(np.asarray(rendered), lettering) is not None
            if legacy_japanese and not residual:
                residual = _original_ink_remains(original, output, glyph, dual_polarity=artistic)
            if residual:
                add("source_ink", glyph, "La auditoría detectó posibles restos del texto original después de componer.", region_id)
                break
    return findings


def _windows_ocr(image: Image.Image, regions: list[dict]) -> None:
    if os.name != "nt":
        return
    powershell = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    if not powershell.is_file():
        return

    entries = []
    selected = {}
    for region in regions:
        score = region['confidence']
        tag = _WINDOWS_LANGUAGE_TAGS.get(region["language"].lower())
        if score is not None and score >= 0.70:
            continue
        if not tag or region["vertical"]:
            region["ocr_secondary_status"] = "language_undetermined" if not tag else "vertical_unavailable"
            continue
        bounds = _expanded(region["box"], 4, 4, image.size)
        with image.crop(bounds) as crop, io.BytesIO() as buffer:
            crop.thumbnail((768, 512), Image.Resampling.LANCZOS)
            crop.save(buffer, "PNG", compress_level=2)
            entries.append({"id": region["id"], "lang": tag, "png": base64.b64encode(buffer.getvalue()).decode("ascii")})
        selected[region["id"]] = region
        if len(entries) >= 8:
            break
    if not entries:
        return

    script = base64.b64encode(_WINDOWS_OCR_SCRIPT.encode('utf-16-le')).decode('ascii')
    try:
        process = subprocess.run(
            [str(powershell), "-NoProfile", "-NoLogo", "-NonInteractive", "-EncodedCommand", script],
            input=json.dumps(entries, separators=(',', ':')).encode('utf-8'), capture_output=True,
            check=True, timeout=16, creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS,
        )
        candidates = json.loads(process.stdout.decode('utf-8'))
    except (OSError, subprocess.SubprocessError, ValueError):
        for region in selected.values():
            region["ocr_secondary_status"] = "error"
        return

    for entry in candidates:
        region = selected[entry["id"]]
        alternative = entry["text"].strip()
        region["ocr_secondary_status"] = entry["status"] if alternative or entry["status"] != "recognized" else "empty"
        if alternative:
            region.update(ocr_candidate=alternative, ocr_candidate_engine="Windows OCR")


def _trace_lines(trace, source, detected, strings, scores, scale, size, offset=(0, 0), refinements=None):
    strings = strings if strings is not None else ()
    scores = scores if scores is not None else ()
    refinements = refinements or {}
    lines = []
    for index, raw in enumerate(detected if detected is not None else ()):
        points = np.asarray(raw) * scale + offset
        text = strings[index].strip() if index < len(strings) else ""
        score = float(scores[index]) if text and index < len(scores) and math.isfinite(scores[index]) else None
        detection_id = f"d{len(trace['detections']) + 1:04d}" if trace is not None else ""
        valid = points.shape == (4, 2) and np.isfinite(points).all()
        box = _box_for(points, *size) if valid else None
        polygon = np.rint(points).astype(int).tolist() if valid else []
        valid = bool(box and box[2] - box[0] >= 3 and box[3] - box[1] >= 3)
        diagnostic = {"id": detection_id, "source": source, "box": list(box) if box else [],
                      "polygon": polygon, "text": text, "confidence": round(score, 4) if score is not None else None,
                      "status": "proposed" if valid else "rejected"}
        if not valid:
            diagnostic["reason"] = "Geometría inválida"
        if trace is not None:
            trace["detections"].append(diagnostic)
        if valid:
            vertical = box[3] - box[1] >= 1.45 * (box[2] - box[0])
            lines.append(_Line(box, polygon, text, score, _script_language(text), vertical,
                               refinements.get(index), "PP-OCRv6", diagnostic))
    return lines


def _coverage_line_score(line):
    return line.confidence or 0.0


def _select_coverage_line(proposed, lines, *, fragmented=False):
    proposed_trace = proposed.diagnostic
    if any(overlap(proposed.box, ruby.box) >= .68 and _area(proposed.box) < 2 * _area(ruby.box)
           for line in lines for ruby, _ in line.ruby):
        proposed_trace.update(status="duplicate", reason="El detalle pertenece a una lectura furigana ya vinculada")
        return
    matching = [line for line in lines if overlap(proposed.box, line.box) >= .61]
    relevant = [line for line in matching if _area(line.box) <= 2.0 * _area(proposed.box)]
    if not proposed.text or not (proposed.language in ("ja", "han")) or _coverage_line_score(proposed) < .78:
        proposed_trace.update(status="rejected", reason="Lectura japonesa insuficiente")
        return
    for previous in matching:
        old_score = _coverage_line_score(previous)
        is_same_text = previous.text == proposed.text
        if previous.ruby or previous not in relevant or old_score >= .82 or (old_score >= .75 and (is_same_text or not fragmented)):
            proposed_trace.update(status="duplicate", reason="Coincide con una detección mejor establecida")
            return
        if not fragmented and len(previous.text) > len(proposed.text) and old_score >= .58:
            proposed_trace.update(status="duplicate", reason="El recorte tiene una lectura parcial")
            return
        if not fragmented and old_score + .045 >= _coverage_line_score(proposed):
            proposed_trace.update(status="duplicate", reason="El recorte no mejora la confianza")
            return
        if fragmented and len(proposed.text) < len(previous.text) and old_score >= .75:
            proposed_trace.update(status="duplicate", reason="La lectura original tiene más caracteres")
            return
    if len(relevant) == 1 and relevant[0].text and relevant[0].text != proposed.text:
        proposed.first_pass = relevant[0].text
    for previous in relevant:
        previous.diagnostic.update(status="replaced", reason="Otra lectura cubre la misma región")
        lines.remove(previous)
    lines.append(proposed)


def _tile_windows(width, height, focus):
    if max(width, height) < 1400:
        return []
    side = 942

    def starts(length):
        if length <= side:
            return (0,)
        divisions = math.ceil((length - side) / (side * .79))
        return tuple(round(index * (length - side) / divisions) for index in range(divisions + 1))

    boxes = [(x, y, min(x + side, width), min(y + side, height)) for y in starts(height) for x in starts(width)]
    if focus:
        selected = []
        remaining = list(focus)
        while boxes and remaining and len(selected) < 4:
            window = max(boxes, key=lambda item: sum(overlap(item, piece) for piece in remaining))
            if not any(overlap(window, piece) > 0 for piece in remaining):
                break
            selected.append(window)
            boxes.remove(window)
            remaining = [piece for piece in remaining if overlap(window, piece) < .88]
        return selected
    if len(boxes) <= 4:
        return boxes
    step = (len(boxes) - 1) / 3
    return [boxes[round(index * step)] for index in range(4)]


def _recognize_coverage(image, lines, trace, checkpoint, enclosures, scale):
    confirmed = [line.box for line in lines if (len(line.text) >= 2 and _coverage_line_score(line) >= .80) or line.ruby]
    confirmed.extend(ruby.box for line in lines for ruby, _ in line.ruby)
    candidates = art_candidates(image, exclude=confirmed, limit=6)
    art_tiles = []
    for candidate in candidates:
        if _matching_enclosure(list(candidate.fragments), scale, enclosures):
            continue
        if checkpoint:
            checkpoint()
        x0, y0, x1, y1 = _expanded(candidate.box, 6, 5, image.size)
        chip = np.asarray(image.crop(_expanded(candidate.box, 2, 2, image.size)).convert("L"))
        variants = [fragment_row(image, candidate)]
        for ink in (chip >= 182, chip <= 126):
            if .045 <= float(np.mean(ink)) <= .64:
                isolated = np.where(ink, 0, 255).astype(np.uint8)
                isolated = cv2.copyMakeBorder(isolated, 10, 10, 10, 10, cv2.BORDER_CONSTANT, value=255)
                variants.append(cv2.cvtColor(isolated, cv2.COLOR_GRAY2BGR))
        results = []
        with _OCR_LOCK:
            engine = _ocr_engine()
            for raster in variants:
                _, strings, scores = engine(raster, use_det=False, use_cls=False, use_rec=True)
                if strings and scores:
                    results.append((strings[0], scores[0]))
        eligible = [(text, score) for text, score in results if len(re.sub(r"\W", "", text)) >= max(2, len(candidate.fragments) - 1)]
        best = max(eligible or results, key=lambda item: item[1], default=("", 0.0))
        strings, scores = (best[0],), (best[1],)
        proposed = _trace_lines(trace, "fragmentos", [[[x0, y0], [x1 - 1, y0], [x1 - 1, y1 - 1], [x0, y1 - 1]]],
                                strings, scores, np.ones(2), image.size)[0]
        proposed.style = {"rotation": candidate.angle, "fragments": [list(box) for box in candidate.fragments],
                          "light_ink": candidate.light_ink}
        proposed.diagnostic["alternatives"] = [{"text": text, "confidence": round(float(score), 4)}
                                                 for text, score in results if text != proposed.text]
        if trace is not None:
            trace["passes"].append({"source": "fragmentos", "box": list(candidate.box), "detections": 1})
        if len(re.sub(r"\W", "", proposed.text)) >= max(2, len(candidate.fragments) - 1):
            _select_coverage_line(proposed, lines, fragmented=True)
        else:
            proposed.diagnostic.update(status="rejected", reason="Faltan caracteres de la agrupación")
        if proposed.diagnostic["status"] == "rejected":
            art_tiles.append(candidate.box)

    focus = art_tiles + [line.box for line in lines if _coverage_line_score(line) < .70]
    if not focus and lines and max(image.size) >= 1400:
        focus = _unread_balloon_boxes(image, [{"box": line.box} for line in lines])
    windows = _tile_windows(*image.size, focus) if focus or not lines else ()
    for tile in windows:
        if checkpoint:
            checkpoint()
        crop = np.asarray(image.crop(tile).convert("RGB"))
        with _OCR_LOCK:
            detected, strings, scores = _ocr_engine()(cv2.cvtColor(crop, cv2.COLOR_RGB2BGR),
                                                       use_det=True, use_cls=True, use_rec=True)
        tile_lines = _trace_lines(trace, "ventanas", detected, strings, scores, np.ones(2), image.size, tile[:2])
        if trace is not None:
            trace["passes"].append({"source": "ventanas", "box": list(tile), "detections": len(tile_lines)})
        for line in tile_lines:
            distances = (line.box[0] - tile[0], line.box[1] - tile[1], tile[2] - line.box[2], tile[3] - line.box[3])
            internal = (tile[0] > 0, tile[1] > 0, tile[2] < image.width, tile[3] < image.height)
            if any(edge and distance < 6 for edge, distance in zip(internal, distances)):
                line.diagnostic.update(status="rejected", reason="Posible recorte en el borde del mosaico")
                continue
            _select_coverage_line(line, lines)


_RUBY_READING = re.compile(r"[\u3041-\u3096\u30a1-\u30faー]{2,7}")
_RUBY_BASE = re.compile(r"[\u3400-\u9fff々]{1,3}")


def _ruby_relation(base: Box, reading: Box, vertical: bool) -> str | None:
    if vertical:
        along, cross = 1, 0
        gap = reading[0] - base[2]
    else:
        along, cross = 0, 1
        gap = base[1] - reading[3]
    base_length = base[along + 2] - base[along]
    ruby_length = reading[along + 2] - reading[along]
    base_size = base[cross + 2] - base[cross]
    ruby_size = reading[cross + 2] - reading[cross]
    if not -.05 * base_size <= gap <= .54 * base_size or not .17 * base_size <= ruby_size <= .63 * base_size:
        return None
    shared_span = min(base[along + 2], reading[along + 2]) - max(base[along], reading[along])
    center_delta = abs((base[along] + base[along + 2]) - (reading[along] + reading[along + 2])) / 2
    if shared_span < .70 * min(base_length, ruby_length) or center_delta > .31 * max(base_length, ruby_length):
        return None
    if not .34 * base_length <= ruby_length <= 1.68 * base_length:
        return None
    return "vertical" if vertical else "horizontal"


def _with_furigana(lines: list[_Line]) -> list[_Line]:
    """Associate a small reading only when it has one plausible nearby base."""
    bases = [line for line in lines if line.style is None and _coverage_line_score(line) >= .80 and _RUBY_BASE.fullmatch(line.text)]
    readings = [line for line in lines if line.style is None and _coverage_line_score(line) >= .84 and _RUBY_READING.fullmatch(line.text)]
    annotations = set()
    for reading in readings:
        candidates = []
        for base in bases:
            width, height = base.box[2] - base.box[0], base.box[3] - base.box[1]
            for vertical in (False, True):
                if (vertical and width > 1.42 * height) or (not vertical and height > 1.42 * width):
                    continue
                if relation := _ruby_relation(base.box, reading.box, vertical):
                    candidates.append((base, relation))
        if len(candidates) == 1:
            base, relation = candidates[0]
            base.ruby.append((reading, relation))
            reading.diagnostic.update(status="annotation", reason="Lectura pequeña alineada con una única base kanji")
            annotations.add(id(reading))
    return [line for line in lines if id(line) not in annotations]


def _merge_effect_readings(regions, proposals, trace, panels):
    if not proposals:
        return regions
    by_id = {region["id"]: region for region in regions}
    groups = {group["region_id"]: group for group in trace["groups"]} if trace is not None else {}
    combined = {}
    consumed = set()
    for proposal in proposals:
        ids = set(proposal["region_ids"])
        parts = [region for region in regions if region["id"] in ids]
        if len(parts) != len(ids) or not parts or ids & consumed:
            continue
        identifier = parts[0]["id"]
        glyphs = proposal["glyph_boxes"]
        combined[identifier] = parts[0] | {
            "original": proposal["text"], "raw_ocr": "".join(by_id[r]["original"] for r in proposal["region_ids"]),
            "confidence": proposal["confidence"], "kind": "sfx", "box": proposal["box"],
            "glyph_boxes": glyphs, "polygons": [[[l,t],[r-1,t],[r-1,b-1],[l,b-1]] for l,t,r,b in glyphs],
            "ocr_engine": "PP-OCRv6 · glifos alineados", "flags": [],
            "ocr_recovery": {"code":"staggered_effect", "corroborating_views":2,
                             "rectification_degrees":proposal["rectification_degrees"]},
        }
        _assign_panel(combined[identifier], panels)
        consumed.update(ids)
        if trace is not None:
            detection_ids = [line for part in parts for line in groups[part["id"]]["detection_ids"]]
            groups[identifier] |= {"detection_ids":detection_ids,"box":proposal["box"],"kind":"sfx"}
            for other in ids - {identifier}:
                groups.pop(other, None)
            trace["passes"].append({"source":"glifos alineados", "box":proposal["box"], "detections":len(glyphs)})
    if trace is not None:
        trace["groups"] = list(groups.values())
    return [combined.get(region["id"],region) for region in regions
            if region["id"] not in consumed or region["id"] in combined]


def _reread_english_line(image, group, recognize, checkpoint=None):
    """Recheck one weak horizontal line in an otherwise legible English group."""
    if not 2 <= len(group) <= 8 or any(
            line.vertical or line.style is not None or line.confidence is None
            or not re.fullmatch(r"[ -~‘’“”…–—]+", line.text) for line in group):
        return None
    weak = [i for i, line in enumerate(group) if line.confidence < .70]
    if len(weak) != 1 or not any(line.confidence >= .92 and len(re.findall(r"[A-Za-z]{2,}", line.text)) >= 2
                                 for line in group):
        return None
    index = weak[0]
    line = group[index]
    x0, y0, x1, y1 = line.box
    height, width = y1 - y0, x1 - x0
    if not (18 <= height <= 180 and 1.5 * height <= width <= 1400) or re.search(r"\d", line.text):
        return None
    readings = []
    for trim in (0, round(.10 * height)):
        if checkpoint:
            checkpoint()
        with image.crop((x0, y0 + trim, x1, y1 - trim)) as crop:
            pixels = cv2.cvtColor(np.asarray(crop.convert("RGB")), cv2.COLOR_RGB2BGR)
        text, confidence = recognize(pixels)
        text = text.strip()
        if (confidence < .93 or not re.fullmatch(r"[A-Za-z ,.'’!?…-]+", text)
                or len(re.findall(r"[A-Za-z]", text)) < 4 or not .5 <= len(text) / len(line.text) <= 2):
            return None
        readings.append((text, confidence))
    if readings[0][0] != readings[1][0]:
        return None
    amended = [item.text for item in group]
    amended[index] = readings[0][0]
    scores = [item.confidence for item in group if item is not line] + [score for _, score in readings]
    return "\n".join(amended), round(float(min(scores)), 4), index


def detect_regions(image: Image.Image, reading_order: str, source_language: str = "auto", *,
                   secondary_ocr: bool = False, hybrid: bool = False, trace: dict | None = None,
                   checkpoint=None) -> list[dict]:
    """Detect and group OCR lines, optionally recording each pass in original page coordinates."""
    rtl = _right_to_left(reading_order)
    sample = image.convert("RGB")
    sample.thumbnail((MAX_OCR_SIDE, MAX_OCR_SIDE), Image.Resampling.LANCZOS)
    pixels = cv2.cvtColor(np.asarray(sample), cv2.COLOR_RGB2BGR)
    manual = _manual_language(source_language)
    requested = manual.lower()
    refinements = {}
    if trace is not None:
        trace.update(passes=[], detections=[], groups=[], source_language=requested or "auto")
    with _OCR_LOCK:
        engine = _ocr_engine(requested) if requested in _EXTENDED_RECOGNIZERS else _ocr_engine()
        detected, strings, scores = engine(pixels, use_det=True, use_cls=True, use_rec=True)
        if not manual and detected is not None and len(detected):
            strings, scores, refinements = _recover_extra_scripts(pixels, detected, strings, scores)

    scale = np.asarray((image.width / sample.width, image.height / sample.height))
    lines = _trace_lines(trace, "principal", detected, strings, scores, scale, image.size,
                         refinements={index: value[1] for index, value in refinements.items()})
    for line in lines:
        if manual:
            line.language = manual
        if requested in _EXTENDED_RECOGNIZERS or line.first_pass is not None:
            line.engine = "PP-OCRv5"
    if trace is not None:
        trace["passes"].append({"source": "principal", "box": [0, 0, *image.size], "detections": len(lines)})
    gray = cv2.cvtColor(pixels, cv2.COLOR_BGR2GRAY)
    panels = _panels_for(gray, scale, rtl)
    enclosures = _text_enclosures(gray)
    han = "\n".join(line.text for line in lines if line.language == "han")
    japanese = requested == "ja" or (not manual and (
        any(line.language == "ja" for line in lines) or (rtl and (not lines or (han and _language(han, "", rtl) == "ja")))))
    if trace is not None:
        trace["japanese_coverage"] = bool(japanese)
    if japanese:
        lines = _with_furigana(lines)
        if hybrid:
            _recognize_coverage(image, lines, trace, checkpoint, enclosures, scale)
    groups = _reading_order(_group_lines(lines, np.asarray(image.convert("L"))), rtl)

    from .sfx_ocr import (clipped_effect_candidate, corroborate_small_kana, recover_clipped_effect,
                          small_kana_candidate)

    def recognize_crop(pixels):
        with _OCR_LOCK:
            _, text, confidence = _ocr_engine()(pixels, use_det=False, use_cls=False, use_rec=True)
        return (text[0], confidence[0]) if text and confidence else ("", 0.0)

    regions = []
    clipped_budget = 3 if japanese and hybrid else 0
    english_budget = 3 if hybrid else 0
    for index, group in enumerate(groups, 1):
        scores = [line.confidence for line in group if line.confidence is not None]
        flags = []
        if any(not line.text for line in group):
            flags.append("Texto ilegible o sin reconocer")
        if scores and min(scores) < 0.70:
            flags.append("OCR con confianza baja")
        boxes = [line.box for line in group]
        cjk = group[0].language.lower() in {"ja", "han"} or group[0].language.lower().startswith("zh")
        delimiter = "" if group[0].vertical and cjk else "\n"
        recognized = delimiter.join(line.text for line in group if line.text)
        language = _language(recognized, manual, rtl)
        if language == "unknown":
            flags.append("Idioma sin determinar")
        backgrounds = {_line_background(image, line.box) for line in group}
        background = backgrounds.pop() if len(backgrounds) == 1 else "complex"
        box = _union(boxes)
        kind = _region_kind(boxes, scale, background, enclosures)
        style = next((line.style for line in group if line.style is not None), None)
        if japanese and kind in ("art_text", "unknown") and recognized:
            from .sfx import recognize_effect
            if scores and min(scores) >= .79 and recognize_effect(recognized):
                kind = "sfx"
            elif style is not None:
                kind = "art_text"
        if kind == "art_text":
            flags.append("Texto sobre una ilustración. Comprueba si es una onomatopeya o un elemento decorativo")
        elif kind == "unknown":
            flags.append("Tipo de texto sin confirmar. Comprueba si es un cartel, una onomatopeya u otro elemento")
        ruby_lines = [ruby for line in group for ruby, _ in line.ruby]
        if ruby_lines:
            box = _union(boxes + [ruby.box for ruby in ruby_lines])
        region = {
            "id": f"r{index:04d}",
            "box": list(box),
            "original": recognized,
            "raw_ocr": recognized,
            "confidence": round(min(scores), 4) if scores else None,
            "language": language,
            "ocr_engine": " / ".join(sorted({line.engine for line in group})),
            "glyph_boxes": [list(line.box) for line in group + ruby_lines],
            "polygons": [line.polygon for line in group + ruby_lines],
            "vertical": group[0].vertical,
            "background": background,
            "kind": kind,
            "flags": flags,
        }
        if (english_budget and language == "en" and not ruby_lines and kind in ("dialogue", "narration", "unknown")
                and scores and min(scores) < .70 and len(group) >= 2):
            english_budget -= 1
            reread = _reread_english_line(image, group, recognize_crop, checkpoint)
            if reread:
                updated, confidence, position = reread
                region.update(original=updated, confidence=confidence,
                              ocr_recovery={"code": "horizontal_line", "corroborating_views": 2, "line": position},
                              flags=[flag for flag in flags if flag != "OCR con confianza baja"])
                if trace is not None:
                    trace["passes"].append({"source": "línea horizontal", "box": list(group[position].box),
                                            "detections": 1})
        if ruby_lines:
            region["furigana"] = [{"base": line.text, "reading": ruby.text, "box": list(ruby.box),
                                   "base_box": list(line.box), "relation": relation,
                                   "confidence": round(_coverage_line_score(ruby), 4)}
                                  for line in group for ruby, relation in line.ruby]
            region["original_with_readings"] = delimiter.join(
                line.text + "".join(f"（{reading.text}）" for reading, _ in line.ruby) for line in group if line.text)
        if style is not None:
            region["detected_style"] = style
            if kind == "sfx":
                region["sfx_rotation_guess"] = style["rotation"]
        candidate = small_kana_candidate(region) if clipped_budget and not ruby_lines else None
        if candidate:
            clipped_budget -= 1
            corrected = corroborate_small_kana(image, region, candidate, recognize_crop, checkpoint=checkpoint)
            if corrected is not None:
                confidence, polygon = corrected
                updated_box = _box_for(np.asarray(polygon), *image.size)
                if updated_box is not None:
                    box = updated_box
                    region.update(box=list(box), glyph_boxes=[list(box)], polygons=[polygon])
                kind = "sfx"
                region.update(original=candidate, confidence=confidence, kind=kind, ocr_engine="PP-OCRv6 · recortes de tinta",
                              ocr_recovery={"code":"small_kana", "corroborating_views":2},
                              flags=[flag for flag in flags if not flag.startswith(
                                     ("Texto sobre una ilustración", "Tipo de texto sin confirmar"))])
                if trace is not None:
                    trace["passes"].append({"source":"recortes de tinta", "box":list(box), "detections":1})
        if clipped_budget and not ruby_lines and clipped_effect_candidate(region):
            clipped_budget -= 1
            members = {id(line) for line in group}
            nearby = [line.box for line in lines if id(line) not in members]
            recovered = recover_clipped_effect(image, region, recognize_crop,
                                              neighbors=nearby, checkpoint=checkpoint)
            if recovered is not None:
                written, confidence, fragments, polarity = recovered
                box = _union(fragments)
                kind = "sfx"
                region.update(original=written, confidence=confidence, kind=kind, box=list(box),
                              glyph_boxes=[list(item) for item in fragments],
                              polygons=[[[l,t], [r-1,t], [r-1,b-1], [l,b-1]] for l,t,r,b in fragments],
                              ocr_engine="PP-OCRv6 · recortes de tinta",
                              ocr_recovery={"code":"clipped_effect", "corroborating_views":2, "polarity":polarity},
                              flags=[flag for flag in flags if not flag.startswith(
                                     ("Texto sobre una ilustración", "Tipo de texto sin confirmar"))])
                if trace is not None:
                    trace["passes"].append({"source":"recortes de tinta", "box":list(box), "detections":len(fragments)})
        if trace is not None:
            for line in group:
                line.diagnostic["status"] = "kept" if line.text else "unread"
                if line.first_pass is not None:
                    line.diagnostic["initial_text"] = line.first_pass
            trace["groups"].append({"region_id": region["id"],
                                    "detection_ids": [line.diagnostic["id"] for line in group + ruby_lines],
                                    "box": list(box), "kind": kind, "language": language})
        if any(line.first_pass is not None for line in group):
            region["ocr_first_pass"] = delimiter.join(line.first_pass if line.first_pass is not None else line.text for line in group)
        _assign_panel(region, panels)
        regions.append(region)
    if japanese and hybrid:
        from .sfx_staggered import recover_staggered_effects

        recovered = recover_staggered_effects(image, regions, recognize_crop, checkpoint=checkpoint)
        regions = _merge_effect_readings(regions, recovered, trace, panels)
    if secondary_ocr:
        _windows_ocr(image, regions)
    if hybrid and not manual:
        _contextual_latin_labels(regions)
        if trace is not None:
            resolved = {r['id']:r for r in regions if r.get('language_evidence')}
            for group in trace.get('groups', ()):
                if item := resolved.get(group['region_id']):
                    group.update(language=item['language'], language_evidence=item['language_evidence'])
    return regions


def _clip_box(box, width: int, height: int) -> Box | None:
    if not isinstance(box, (tuple, list)) or len(box) != 4:
        return None
    try:
        left, top, right, bottom = [int(value) for value in box]
    except (TypeError, ValueError, OverflowError):
        return None
    adjusted = (max(0, left), max(0, top), min(right, width), min(bottom, height))
    return adjusted if adjusted[0] < adjusted[2] and adjusted[1] < adjusted[3] else None


def _expanded(box: Box, pad_x: int, pad_y: int, size: tuple[int, int]) -> Box:
    x0, y0, x1, y1 = box
    return max(0, x0 - pad_x), max(0, y0 - pad_y), min(size[0], x1 + pad_x), min(size[1], y1 + pad_y)


def _box_overlaps(left: Box, right: Box) -> bool:
    return left[0] < right[2] and right[0] < left[2] and left[1] < right[3] and right[1] < left[3]


def _uniform_color(samples: np.ndarray) -> np.ndarray | None:
    if len(samples) < 16:
        return None
    color = np.quantile(samples, 0.65, axis=0).astype(np.uint8)
    nearby = np.max(np.abs(samples.astype(np.int16) - color), axis=1) <= 18
    return color if np.mean(nearby) >= 0.78 else None


def _brightness(color: np.ndarray) -> int:
    return int(cv2.cvtColor(color.reshape(1, 1, 3), cv2.COLOR_RGB2GRAY)[0, 0])


def _line_background(image: Image.Image, box: Box) -> str:
    outer = _expanded(box, 6, 6, image.size)
    pixels = np.asarray(image.crop(outer).convert("RGB"))
    ring = np.ones(pixels.shape[:2], dtype=bool)
    ring[box[1] - outer[1]:box[3] - outer[1], box[0] - outer[0]:box[2] - outer[0]] = False
    background = _uniform_color(pixels[ring])
    if background is None:
        return "complex"
    return "uniform_light" if _brightness(background) > 124 else "uniform_dark"


def _glyph_crop(image: Image.Image, box: Box, polygon: list | None, padding: int):
    outer = _expanded(box, padding, padding, image.size)
    array = np.array(image.crop(outer))
    l0, t0, l1, t1 = box[0] - outer[0], box[1] - outer[1], box[2] - outer[0], box[3] - outer[1]
    allowed = np.zeros(array.shape[:2], dtype=np.uint8)
    if polygon:
        points = np.asarray(polygon) - (outer[0], outer[1])
        if points.shape != (4, 2) or not np.isfinite(points).all():
            return None
        cv2.fillConvexPoly(allowed, points.astype(np.int32), 255)
    else:
        allowed[t0:t1, l0:l1] = 255
    return outer, array, allowed


def _complex_foreground(gray: np.ndarray, allowed: np.ndarray) -> tuple[np.ndarray, int] | None:
    kernel = np.ones((3, 3), np.uint8)
    outside = cv2.dilate(allowed, np.ones((13, 13), np.uint8)) > allowed
    if np.count_nonzero(outside) < 32:
        return None
    near = gray[outside]
    dark, light = (float(value) for value in np.quantile(near, (0.05, 0.95)))
    area = np.count_nonzero(allowed)
    edge = (allowed > 0) & (cv2.erode(allowed, kernel) == 0)
    masks = []
    for possible in (((gray <= dark - 22) & (allowed > 0)), ((gray >= light + 22) & (allowed > 0))):
        density = np.count_nonzero(possible) / max(1, area)
        if not 0.012 <= density <= 0.24:
            continue
        count, labels, groups, _ = cv2.connectedComponentsWithStats(possible.astype(np.uint8))
        strong = [index for index in range(1, count) if groups[index, cv2.CC_STAT_AREA] >= 4]
        if len(strong) < 2:
            continue
        mask_inner = np.isin(labels, strong)
        if np.any(mask_inner & edge) or any(groups[index, cv2.CC_STAT_AREA] > 0.08 * area for index in strong):
            continue
        mask = cv2.bitwise_and(cv2.dilate(mask_inner.astype(np.uint8) * 255, kernel), allowed)
        if np.count_nonzero(mask) <= 0.42 * area:
            masks.append(mask)
    return (masks[0], int(np.median(near))) if len(masks) == 1 else None


class _InpaintError(RuntimeError):
    pass


class ReconstructionDeferred(RuntimeError):
    """Resource pressure left a translated region awaiting reconstruction."""


def _open_migan():
    try:
        import onnxruntime as ort
        import psutil

        if psutil.virtual_memory().available < 2400 * 1024**2:
            raise _InpaintError("Hay poca RAM disponible para reconstruir este fondo.")
        if not _MI_GAN_PATH.is_file() or _sha256(_MI_GAN_PATH) != _MI_GAN_HASH:
            raise _InpaintError("El modelo local de reconstrucción falta o requiere reparación.")
        options = ort.SessionOptions()
        options.intra_op_num_threads = min(2, os.cpu_count() or 1)
        options.inter_op_num_threads = 1
        options.enable_cpu_mem_arena = False
        options.enable_mem_pattern = False
        return ort.InferenceSession(str(_MI_GAN_PATH), sess_options=options, providers=["CPUExecutionProvider"])
    except _InpaintError:
        raise
    except Exception as error:
        raise _InpaintError("No se pudo abrir el modelo local de reconstrucción.") from error


def _migan_fill(session, array: np.ndarray, mask: np.ndarray) -> np.ndarray:
    try:
        source = np.ascontiguousarray(array.transpose(2, 0, 1)[None])
        keep = np.ascontiguousarray((255 - mask)[None, None])
        result = session.run(["result"], {"image": source, "mask": keep})[0]
    except Exception as error:
        raise _InpaintError("La reconstrucción local falló.") from error
    if result.shape != source.shape or result.dtype != np.uint8:
        raise _InpaintError("La reconstrucción local devolvió una imagen no válida.")

    # MI-GAN blends near the mask. Copy only the accepted glyph pixels so its
    # output can't replace anything in the illustration outside the mask.
    changed = mask > 0
    cleaned = array.copy()
    cleaned[changed] = result[0].transpose(1, 2, 0)[changed]
    return cleaned


def _misses_contrasting_ink(gray, mask, support):
    """Reject proposals that leave a substantial second polarity in the polygon."""
    ring = cv2.dilate(support, np.ones((13, 13), np.uint8)) > support
    if np.count_nonzero(ring) < 40:
        return False
    dark, light = np.quantile(gray[ring], (.04, .96))
    interior = support > 0
    poles = ((gray <= dark - 18) & interior, (gray >= light + 18) & interior)
    amounts = [np.count_nonzero(pole) for pole in poles]
    if min(amounts) < max(8, np.count_nonzero(interior) * .008):
        return False
    return any(np.count_nonzero(pole & (mask != 0)) < .70 * size for pole, size in zip(poles, amounts))


def _complex_glyph_patch(image, box, polygon, repair, mask_margin=0, mask_fallback=None, *, automatic=False, detail=None):
    detail = {} if detail is None else detail
    line_w, line_h = box[2] - box[0], box[3] - box[1]
    padding = min(52, max(22, min(line_w, line_h)))
    max_side = 1920 if automatic else 768
    if (min(box[0], box[1], image.width - box[2], image.height - box[3]) < 3
            or max(line_w, line_h) + 2 * padding > max_side):
        detail["reason"] = "mask_bounds"
        return None
    crop = _glyph_crop(image, box, polygon, padding)
    if crop is None:
        detail["reason"] = "invalid_box"
        return None
    outer, array, allowed = crop
    if array.shape[0] * array.shape[1] > (560_000 if automatic else 384_000):
        detail["reason"] = "mask_bounds"
        return None
    gray = cv2.cvtColor(array, cv2.COLOR_RGB2GRAY)
    candidates = detail.setdefault("candidates", [])
    if automatic:
        from .outlined_ink import outlined_ink, periodic_fill
    methods = ("outline", "contrast", "ctd") if automatic else ("contrast", "ctd")
    for method in methods:
        if method == "outline":
            foreground = outlined_ink(array, allowed)
        elif method == "contrast":
            foreground = _complex_foreground(gray, allowed)
        else:
            if mask_fallback is None or not polygon:
                break
            mask = mask_fallback(array, allowed)
            if mask is not None:
                background = gray[(allowed > 0) & (mask == 0)]
                foreground = (mask, int(np.median(background))) if background.size else None
            else:
                foreground = None
        if foreground is None:
            candidates.append({"method": method, "reason": "mask_missing"})
            continue
        mask, brightness = foreground
        mask = _resize_glyph_mask(mask, allowed, mask_margin)
        area = int(np.count_nonzero(mask))
        if not 0 < area <= .42 * np.count_nonzero(allowed):
            detail["reason"] = "mask_excessive" if area else "mask_missing"
            candidates.append({"method": method, "reason": detail["reason"]})
            continue
        candidate = {"method": method}
        candidates.append(candidate)
        if automatic:
            if method == "ctd" and _misses_contrasting_ink(gray, mask, allowed):
                detail["reason"] = candidate["reason"] = "mask_insufficient"
                continue
            cleaned = periodic_fill(array, mask, allowed)
            if cleaned is None:
                cleaned = repair(array, mask, candidate)
            else:
                candidate["backend"] = "periodic"
            if cleaned is None:
                detail["reason"] = candidate.get("reason", "repair_rejected")
                continue
        else:
            cleaned = repair(array, mask)
        candidate["reason"] = "accepted"
        detail["method"] = method
        return outer, Image.fromarray(cleaned), Image.fromarray(mask), brightness
    detail.setdefault("reason", "mask_missing")
    return None


def _flat_glyph_mask(contrast: np.ndarray, allowed: np.ndarray, foreground: np.ndarray, radius: int) -> np.ndarray:
    strong = (foreground != 0) & (allowed != 0)
    neighborhood = cv2.dilate(strong.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1,) * 2))
    possible = (allowed != 0) & (contrast > 2) & (neighborhood != 0)
    count, labels = cv2.connectedComponents(possible.astype(np.uint8))
    connected = np.zeros(count, dtype=bool)
    connected[labels[strong]] = True
    connected[0] = False
    return connected[labels].astype(np.uint8) * 255


def _resize_glyph_mask(mask, support, adjustment):
    radius = min(4, abs(adjustment))
    if not radius:
        return mask
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))
    changed = cv2.dilate(mask, kernel) if adjustment > 0 else cv2.erode(mask, kernel)
    return cv2.bitwise_and(changed, support)


def _isolated_ink_on_white(array, support, adjustment):
    """Clean dark ink islands on pale paper while preserving strokes connected to the boundary."""
    gray = cv2.cvtColor(array, cv2.COLOR_RGB2GRAY)
    dark = gray < 176
    interior = support > 0
    area = np.count_nonzero(interior)
    white = gray >= 226
    if not area or np.count_nonzero(white & interior) < .72 * area:
        return None
    _, labels, components, _ = cv2.connectedComponentsWithStats(dark.astype(np.uint8))
    inside = np.bincount(labels[interior], minlength=len(components))
    sizes = components[:, cv2.CC_STAT_AREA]
    candidates = (inside == sizes) & (inside >= max(6, area * .00065)) & (inside <= area * .12)
    candidates[0] = False
    strong = candidates[labels]
    total_dark = np.count_nonzero(dark & interior)
    if np.count_nonzero(candidates) < 3 or np.count_nonzero(strong) < .70 * total_dark:
        return None
    radius = 3
    grown = cv2.dilate(strong.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))) > 0
    boundary_strokes = dark & ~strong
    protect = cv2.dilate(boundary_strokes.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    if np.any(strong & protect):
        return None
    pixels = array[white & interior]
    background = np.median(pixels, axis=0).astype(np.uint8)
    tint = np.max(np.abs(pixels.astype(np.int16) - background), axis=1)
    if np.mean(tint <= 10) < .87:
        return None
    contrast = _brightness(background) - gray.astype(np.int16)
    mask = _flat_glyph_mask(contrast, (interior & grown & ~protect).astype(np.uint8), strong, radius)
    mask = _resize_glyph_mask(mask, (interior & ~protect).astype(np.uint8) * 255, adjustment)
    if not np.any(mask) or np.count_nonzero(mask) > .44 * area:
        return None
    cleaned = array.copy()
    cleaned[mask > 0] = background
    return cleaned, mask, _brightness(background)


def _glyph_patch(image: Image.Image, box: Box, polygon: list | None, repair=None, *, flat_balloon: bool = False,
                 artistic: bool = False, mask_margin: int = 0, white_islands: bool = False, mask_fallback=None,
                 automatic: bool = False, detail: dict | None = None) -> tuple[Box, Image.Image, Image.Image, int] | None:
    detail = {} if detail is None else detail
    crop = _glyph_crop(image, box, polygon, 6)
    if crop is None:
        detail["reason"] = "invalid_box"
        return None
    outer, array, glyph_area = crop
    kernel = np.ones((3, 3), np.uint8)
    allowed = cv2.dilate(glyph_area, kernel)
    ring = array[allowed == 0]
    background = _uniform_color(ring)
    if automatic and polygon and white_islands and not mask_margin:
        from .glyph_segmentation import highlighted_ink

        highlighted = highlighted_ink(array, glyph_area)
        if highlighted is not None:
            cleaned, mask, brightness = highlighted
            detail["method"] = "highlighted_line"
            return outer, Image.fromarray(cleaned), Image.fromarray(mask), brightness
    if automatic and polygon and (background is None or flat_balloon or artistic):
        from .glyph_segmentation import flat_ink

        flat = flat_ink(array, glyph_area, mask_margin)
        if flat is not None:
            cleaned, mask, brightness = flat
            detail["method"] = "flat_components"
            return outer, Image.fromarray(cleaned), Image.fromarray(mask), brightness
    if background is None:
        if automatic and polygon:
            from .glyph_segmentation import ramp_ink

            graded = _glyph_crop(image, box, polygon, 18)
            if graded is not None:
                outer_ramp, pixels, support = graded
                ramp = ramp_ink(pixels, support, mask_margin)
                if ramp is not None:
                    cleaned, mask, brightness = ramp
                    detail["method"] = "colour_ramp"
                    return outer_ramp, Image.fromarray(cleaned), Image.fromarray(mask), brightness
        islands = _isolated_ink_on_white(array, glyph_area, mask_margin) if white_islands and polygon else None
        if islands is not None:
            cleaned, mask, brightness = islands
            detail["method"] = "white_components"
            return outer, Image.fromarray(cleaned), Image.fromarray(mask), brightness
        if repair is not None:
            return _complex_glyph_patch(image, box, polygon, repair, mask_margin, mask_fallback,
                                        automatic=automatic, detail=detail)
        detail["reason"] = "mask_missing"
        return None

    brightness = _brightness(background)
    gray = cv2.cvtColor(array, cv2.COLOR_RGB2GRAY).astype(np.int16)
    contrast = brightness - gray if brightness > 124 else gray - brightness
    uniform_ring = np.max(np.abs(ring.astype(np.int16) - background), axis=1) <= 10
    dual_polarity = artistic and float(np.mean(uniform_ring)) >= .85
    if dual_polarity:
        contrast = np.max(np.abs(array.astype(np.int16) - background), axis=2)
    foreground = ((contrast > 18) & (allowed > 0)).astype(np.uint8) * 255
    filled_fraction = np.count_nonzero(foreground) / max(1, np.count_nonzero(allowed))
    if not 0.001 <= filled_fraction <= 0.55:
        detail["reason"] = "mask_excessive" if filled_fraction > .55 else "mask_insufficient"
        return None

    flat_paper = flat_balloon and brightness >= 225 and int(np.ptp(background)) <= 12 and float(np.mean(uniform_ring)) >= .80
    if flat_paper or dual_polarity:
        radius = max(3, min(6, min(box[2] - box[0], box[3] - box[1]) // 30))
        support = allowed if dual_polarity else glyph_area
        flat_mask = _flat_glyph_mask(contrast, support, foreground, radius)
        flat_mask = _resize_glyph_mask(flat_mask, support, mask_margin)
        maximum = .64 if dual_polarity else .60
        if 0 < np.count_nonzero(flat_mask) <= maximum * np.count_nonzero(support):
            # Flat backgrounds take their sampled color exactly, including both tones of outlined text.
            cleaned = array.copy()
            cleaned[flat_mask != 0] = background
            detail["method"] = "flat_colour"
            return outer, Image.fromarray(cleaned), Image.fromarray(flat_mask), brightness
        if dual_polarity:
            detail["reason"] = "mask_excessive" if np.any(flat_mask) else "mask_missing"
            return None

    mask = cv2.bitwise_and(cv2.dilate(foreground, kernel), allowed)
    mask = _resize_glyph_mask(mask, allowed, mask_margin)
    if not np.any(mask):
        detail["reason"] = "mask_missing"
        return None
    cleaned = cv2.inpaint(array, mask, 3, cv2.INPAINT_TELEA)
    detail["method"] = "telea"
    return outer, Image.fromarray(cleaned), Image.fromarray(mask), brightness


def _layout_box(image: Image.Image, box: Box, neighbors: list[Box]) -> Box:
    width, height = box[2] - box[0], box[3] - box[1]
    pad_x, pad_y = min(60, max(8, height // 3)), min(24, max(5, height // 5))
    center_sample = np.asarray(image.crop(box).convert("L"))
    brightness = int(np.quantile(center_sample, 0.85))
    if brightness < 200:
        return box

    for ratio in (1.0, 0.65, 0.35):
        bounds = _expanded(box, int(pad_x * ratio), int(pad_y * ratio), image.size)
        if any(_box_overlaps(bounds, other) for other in neighbors):
            continue
        pixels = np.asarray(image.crop(bounds).convert("L"))
        ring = np.ones(pixels.shape, dtype=np.bool_)
        ring[box[1] - bounds[1]:box[3] - bounds[1], box[0] - bounds[0]:box[2] - bounds[0]] = False
        if not ring.any() or float(np.mean(pixels[ring] >= brightness - 18)) < .97:
            continue
        # A mostly blank margin can still cross a thin outline or a face.
        marks = ring & (pixels < brightness - 60)
        if np.count_nonzero(marks) >= 10:
            _, _, components, _ = cv2.connectedComponentsWithStats(marks.astype(np.uint8))
            if any(component[cv2.CC_STAT_AREA] >= 10 for component in components[1:]):
                continue
        return bounds
    return box


@lru_cache(maxsize=128)
def _font(size: int, font_path: str = ""):
    if font_path:
        return ImageFont.truetype(font_path, size=size)
    return ImageFont.load_default(size=size)


def _font_covers(font, text: str) -> bool:
    missing = bytes(font.getmask("\U0010ffff"))
    characters = {ch for ch in text if not ch.isspace() and unicodedata.category(ch) not in {"Cf", "Mn"}}
    return all(bytes(font.getmask(ch)) != missing for ch in characters)


def _select_font(text: str, target: str, custom_path: str, *, comic: bool = False, italic: bool = False) -> str:
    if custom_path:
        if _font_covers(_font(20, custom_path), text):
            return custom_path
        raise OSError("La fuente seleccionada no contiene todos los caracteres.")
    if comic:
        name = "ComicNeue-BoldItalic.ttf" if italic else "ComicNeue-Bold.ttf"
        path = _COMIC_FONT_DIR / name
        if path.is_file() and _font_covers(_font(20, str(path)), text):
            return str(path)
    if _font_covers(_font(20), text):
        return ""

    target = target.lower()
    if target in {"zh-hant", "zh-tw"}:
        target = "zh-tr"
    elif target.startswith("zh") and target != "zh-tr":
        target = "zh"
    if target not in _WINDOWS_FONTS:
        if _KANA.search(text):
            target = "ja"
        elif _KOREAN.search(text):
            target = "ko"
        elif _CJK_GLYPH.search(text):
            target = _language(text, "", False).lower()
        elif _CYRILLIC.search(text):
            target = "ru"

    directory = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    for name in (*_WINDOWS_FONTS.get(target, ()), "segoeui.ttf", "arial.ttf"):
        path = directory / name
        if path.is_file() and _font_covers(_font(20, str(path)), text):
            return str(path)
    raise OSError("No hay una fuente local que contenga todos los caracteres.")


def _cjk_chunks(paragraph: str) -> list[str]:
    chunks = []
    word = ""
    whitespace = ""
    for character in paragraph:
        if character.isspace():
            if word:
                chunks.append(whitespace + word)
                word = ""
            whitespace = " "
        elif _CJK_GLYPH.fullmatch(character) or character in _CJK_OPEN or character in _CJK_CLOSE:
            if word:
                chunks.append(whitespace + word)
                word, whitespace = "", ""
            chunks.append(whitespace + character)
            whitespace = ""
        else:
            word += character
    if word:
        chunks.append(whitespace + word)

    units = []
    for chunk in chunks:
        if units and (units[-1][-1] in _CJK_OPEN or chunk.lstrip()[0] in _CJK_CLOSE):
            units[-1] += chunk
        else:
            units.append(chunk)
    return units


def _wrap(text: str, font, width: int) -> str | None:
    lines = []
    for paragraph in text.splitlines():
        line = ""
        units = _wrap_units(paragraph)
        for unit in units:
            if font.getlength(unit.lstrip()) > width:
                return None
            candidate = (line + unit).lstrip()
            if line and font.getlength(candidate) > width:
                lines.append(line)
                line = unit.lstrip()
            else:
                line = candidate
        lines.append(line)
    return "\n".join(lines)


def _wrap_units(paragraph: str) -> list[str]:
    return _cjk_chunks(paragraph) if _CJK_GLYPH.search(paragraph) else [f" {word}" for word in paragraph.split()]


def _local_color_enclosure(image, box, glyphs):
    """Find a bounded and nearly uniform balloon around the OCR support."""
    width, height = box[2] - box[0], box[3] - box[1]
    xpad = min(275, max(55, width // 2, height // 2))
    ypad = min(275, max(55, height // 2, width // 3))
    outer = _expanded(box, xpad, ypad, image.size)
    if _area(outer) > 650_000:
        return None
    x, y = outer[:2]
    pixels = np.asarray(image.crop(outer), dtype=np.int16)
    near = _expanded(box, 15, 15, image.size)
    samples = np.ones(pixels.shape[:2], dtype=bool)
    samples[:near[1]-y] = False
    samples[near[3]-y:] = False
    samples[:, :near[0]-x] = False
    samples[:, near[2]-x:] = False
    for left, top, right, bottom in glyphs:
        samples[top-y:bottom-y, left-x:right-x] = False
    if np.count_nonzero(samples) < 32:
        return None
    ring = pixels[samples]
    bins = (ring + 8) // 16
    labels = (bins[:, 0] * 17 + bins[:, 1]) * 17 + bins[:, 2]
    histogram = np.bincount(labels, minlength=17**3)
    centres = [((a+c)/2-x, (b+d)/2-y) for a, b, c, d in glyphs]
    for label in np.argsort(histogram)[-3:][::-1]:
        if histogram[label] < max(24, .14 * len(ring)):
            break
        colour = np.median(ring[labels == label], axis=0)
        component = (np.max(np.abs(pixels - colour), axis=2) <= 21).astype(np.uint8)
        contours, _ = cv2.findContours(component, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in sorted(contours, key=cv2.contourArea):
            l, t, r, b = _contour_box(contour)
            bounds = (l+x, t+y, r+x, b+y)
            if (min(l, t, pixels.shape[1]-r, pixels.shape[0]-b) < 3
                    or not _contains(bounds, box) or not 1.52 * _area(box) <= _area(bounds) <= 12 * _area(box)):
                continue
            filled = cv2.contourArea(contour)
            hull = cv2.contourArea(cv2.convexHull(contour))
            if not hull or filled < .52 * _area(bounds) or filled < .83 * hull:
                continue
            if all(cv2.pointPolygonTest(contour, point, False) >= 0 for point in centres):
                return bounds, contour + np.array((x, y), dtype=np.int32), colour
    return None


def _balloon_space(image: Image.Image, box: Box, glyphs: list[Box], neighbors: list[Box], enclosures, scale,
                   *, clip_neighbors: bool = False, allow_color: bool = False, proposals=None):
    shape = _matching_enclosure([box, *glyphs], scale, enclosures)
    colour = None
    polarity = None
    if shape is None and proposals:
        secondary = eligible_proposal(proposals, box, glyphs, scale)
        if secondary:
            enclosure, contour, polarity = secondary
            shape = enclosure, contour, "dialogue"
    if shape is None:
        if not allow_color or (local := _local_color_enclosure(image, box, glyphs)) is None:
            return None
        bounds, contour, colour = local
        kind = "dialogue"
        scale = np.array((1., 1.))
    else:
        enclosure, contour, kind = shape
        bounds = _scale_box(enclosure, scale)
    if _area(bounds) > 1_800_000:
        return None
    x0, y0, x1, y1 = bounds
    width, height = x1 - x0, y1 - y0
    points = np.rint(contour * scale - (x0, y0)).astype(np.int32)
    mask = np.zeros((height + 2, width + 2), dtype=np.uint8)
    cv2.drawContours(mask, [points + 1], -1, 255, thickness=cv2.FILLED)
    margin = max(5, round(min(width, height) * 0.07))
    edge_distance = cv2.distanceTransform(mask, cv2.DIST_L2, 3)[1:-1, 1:-1]
    interior = edge_distance >= margin
    if proposals is not None:
        interior = trim_spurs(interior, edge_distance)
    core = cv2.moments((edge_distance >= 0.72 * float(edge_distance.max())).astype(np.uint8), binaryImage=True)
    if not core["m00"]:
        return None
    center = round(core["m10"] / core["m00"]), round(core["m01"] / core["m00"])
    for left, top, right, bottom in neighbors:
        if _box_overlaps(bounds, (left, top, right, bottom)):
            blocked = interior[max(0, top - y0):bottom - y0, max(0, left - x0):right - x0]
            if clip_neighbors:
                blocked.fill(False)
            elif blocked.any():
                return None

    # Reserve details in the balloon outside the text that OCR actually found.
    with image.crop(bounds) as patch:
        if polarity == 'dark':
            background = np.asarray(patch.convert("L")) <= 58
        elif colour is None:
            background = np.asarray(patch.convert("L")) >= 185
        else:
            background = np.max(np.abs(np.asarray(patch, dtype=np.int16) - colour), axis=2) <= 26
        if proposals is not None and colour is None:
            # Yellow or pastel details can be as bright as white paper. When
            # there is a dominant fill, protect deviations in every RGB channel.
            step = max(1, math.ceil(math.sqrt(width * height / 8_000)))
            rgb = np.asarray(patch.convert('RGB'))
            paper = rgb[::step, ::step][(interior & background)[::step, ::step]]
            if len(paper) >= 32:
                dominant = np.median(paper, axis=0).astype(int)
                if np.mean(np.max(np.abs(paper - dominant), axis=1) <= 24) >= .70:
                    background &= cv2.inRange(rgb, tuple((dominant-24).tolist()),
                                              tuple((dominant+24).tolist())) != 0
    for left, top, right, bottom in glyphs:
        background[max(0, top - y0):bottom - y0, max(0, left - x0):right - x0] = True
    if proposals is not None:
        background = cv2.erode(background.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    return bounds, interior & background, kind, center


def _centered_row_widths(interior, center_x):
    blocked_left = ~interior[:, :center_x + 1][:, ::-1]
    blocked_right = ~interior[:, center_x:]
    left = np.where(blocked_left.any(axis=1), blocked_left.argmax(axis=1), center_x)
    right = np.where(blocked_right.any(axis=1), blocked_right.argmax(axis=1), interior.shape[1] - center_x)
    return 2 * np.minimum(left, right)


def _line_capacities(row_widths, top, glyph_height, leading, count):
    widths = []
    for index in range(count):
        y0 = top + leading * index
        y1 = y0 + glyph_height
        if y0 < 0 or y1 > len(row_widths):
            return []
        widths.append(int(row_widths[y0:y1].min()))
    return widths


def _balanced_lines(units, ends, widths, measure, average, *, hyphens=frozenset()):
    @lru_cache(maxsize=None)
    def find(row, start):
        if row == len(widths):
            return (0.0, []) if start == len(units) else None
        if len(units) - start < len(widths) - row:
            return None
        best = None
        ideal = min(average, widths[row])
        for stop in range(start + 1, int(ends[start]) + 1):
            division = stop in hyphens
            phrase, width = measure(start, stop)
            if width > widths[row]:
                # A longer candidate can still fit when it no longer needs a hyphen.
                if division:
                    continue
                break
            if division and start in hyphens:
                continue
            rest = find(row + 1, stop)
            if rest is None:
                continue
            cost = ((width - ideal) / max(12, ideal)) ** 2 + rest[0] + .3 * division
            if best is None or cost < best[0]:
                best = cost, [phrase, *rest[1]]
        return best

    result = find(0, 0)
    return "\n".join(result[1]) if result else None


def _lettering(text, font, spacing, stroke, size, position, slant, *, mode="L", fill=255, stroke_fill=255):
    layer = Image.new(mode, size)
    ImageDraw.Draw(layer).multiline_text(
        position, text, font=font, fill=fill, align="center", spacing=spacing,
        stroke_width=stroke, stroke_fill=stroke_fill,
    )
    if slant:
        layer = layer.transform(layer.size, Image.Transform.AFFINE, (1, 0.18, -slant, 0, 1, 0), Image.Resampling.BICUBIC)
    return layer


def _ink_fits(space, layout) -> bool:
    bounds, interior, _, _ = space
    text, font, spacing, stroke, (x, y), footprint, slant = layout
    if not _contains(bounds, footprint):
        return False
    left, top, right, bottom = footprint
    layer = _lettering(text, font, spacing, stroke, (right - left, bottom - top), (x - left, y - top), slant)
    safe = interior[top - bounds[1]:bottom - bounds[1], left - bounds[0]:right - bounds[0]]
    return not np.any((np.asarray(layer) != 0) & ~safe)


def _typeset_balloon(text: str, space, region: dict, image_size, target_language: str):
    try:
        requested_size = int(region.get("font_size") or 0)
        dx = int(region.get("offset_x") or 0)
        dy = int(region.get("offset_y") or 0)
    except (ValueError, TypeError, OverflowError):
        return None
    units, ends = [], []
    paragraphs = text.splitlines()
    for paragraph in paragraphs:
        words = _wrap_units(paragraph) or [""]
        units.extend(words)
        ends.extend([len(units)] * len(words))
    if not units or len(units) > 84 or len(text) > 3000 or len(paragraphs) > 12:
        return None

    bounds, interior, kind, center = space
    height, width = interior.shape
    center_x, center_y = center[0] + dx, center[1] + dy
    if not (0 <= center_x < width and 0 <= center_y < height):
        return None
    manual = any((requested_size, dx, dy, region.get("manual"), region.get("manual_translation")))
    advanced = not manual and bool(region.get("_automatic_layout"))
    minimum = minimum_font(region, image_size, bounds)
    maximum = min(160, max(minimum, round(min(width, height) * .45)))
    italic = bool(region.get("italic"))
    path = _select_font(text, target_language, str(region.get("font_path") or region.get("editorial_font") or ""),
                        comic=kind in ("dialogue", "narration"), italic=italic)
    shear = italic and "italic" not in Path(path).name.lower()
    probe = "".join(dict.fromkeys(ch for ch in text if not ch.isspace()))
    draw = ImageDraw.Draw(Image.new("L", (1, 1)))
    centers = [(center_x, center_y)]
    if advanced:
        centers = optical_centers(interior, center)
        if not centers:
            return None
        # Smooth ellipses need only one centre. Open/obstructed and lobed shapes
        # use maxima and width plateaus rather than a fixed offset grid.
        if centers[0] == center and len(centers)>1:
            reflected = cv2.flip(interior.astype(np.uint8), -1)
            if np.mean(interior != reflected) < .025 and interior[center_y, center_x]:
                centers = centers[:1]
    columns = {}
    for cx, _ in centers:
        if cx not in columns:
            columns[cx] = _centered_row_widths(interior, cx)
    maximum_width = max(int(row.max()) for row in columns.values())
    stroke = 1 if region.get("bold") or region.get("outline") else 0

    def hyphenation():
        language = target_language.lower().replace("_", "-").partition("-")[0]
        if language != "es" or manual or _CJK_GLYPH.search(text):
            return None
        from .balloon_wrap import spanish_breaks

        protected = [entry["display"] for entry in region.get("name_evidence") or ()
                     if isinstance(entry, dict) and entry.get("display")]
        extra = region.get("protected_words") or ()
        protected.extend([extra] if isinstance(extra, str) else extra)
        # Avoid expanding isolated all-caps names embedded in mixed-case prose.
        return spanish_breaks(paragraphs, protected, uppercase=text.isupper())

    @lru_cache(maxsize=64)
    def metrics(size):
        font = _font(size, path)
        _, probe_top, _, probe_bottom = draw.textbbox((0, 0), probe, font=font, stroke_width=stroke)
        full_width = sum(font.getlength(line) for line in paragraphs)
        glyph_height = math.ceil(probe_bottom - probe_top) + 2
        leading = math.ceil(draw.multiline_textbbox((0, 0), f"{probe}\n{probe}", font=font, spacing=0,
                                                    stroke_width=stroke)[3] - probe_bottom)
        return font, glyph_height, leading, full_width

    def layout_at_size(size, pieces, limits, hyphens=frozenset()):
        font, glyph_height, advance, full_width = metrics(size)
        spacing = max(2, size // 8)
        if full_width * .87 > maximum_width * min(len(pieces), 12, 1 + (height-glyph_height)//max(1, advance)):
            return None

        @lru_cache(maxsize=None)
        def measure(start, stop):
            line = "".join(pieces[start:stop]).lstrip()
            if stop in hyphens:
                line += "-"
            return line, float(font.getlength(line))

        if any(measure(i, i+1)[1] > maximum_width for i in range(len(pieces)) if i+1 not in hyphens):
            return None
        candidates = []
        spacings = (spacing, max(1, size//16)) if advanced else (spacing,)
        for gap in dict.fromkeys(spacings):
            leading = advance + gap
            for count in range(len(paragraphs), min(len(pieces), 12) + 1):
                block_height = glyph_height + (count - 1) * leading
                if block_height > height:
                    break
                reserve = 2 + 2 * stroke + (math.ceil(block_height * .18) if shear else 0)
                if full_width * .88 > (maximum_width-reserve) * count:
                    continue
                for rank,(cx,cy) in enumerate(centers):
                    top = cy - block_height // 2
                    capacities = _line_capacities(columns[cx], top, glyph_height, leading, count)
                    widths = [max(0, capacity - reserve) for capacity in capacities]
                    if len(widths) != count or min(widths) < 3 or sum(widths) < full_width * .88:
                        continue
                    wrapped = _balanced_lines(pieces, limits, widths, measure, full_width/count, hyphens=hyphens)
                    if not wrapped:
                        continue
                    if not _same_copy(text, wrapped):
                        continue
                    lengths = [font.getlength(line) for line in wrapped.splitlines()]
                    ratio = min(lengths,default=0)/max(1,max(lengths,default=0))
                    balance = .20*(1-ratio) + .12*wrapped.count("-\n")
                    placement = .028*rank + .05*(gap!=spacing)
                    # Prefer a comfortable margin to an otherwise equivalent tight setting.
                    clearance = min((w-length)/size for w,length in zip(widths,lengths))
                    score = balance + placement + .04*max(0,.35-clearance)
                    candidates.append((score,wrapped,gap,cx,cy))
                    if rank >= 4 or not advanced:
                        break
                if candidates and not advanced:
                    break
        for _, wrapped, gap, cx, cy in sorted(candidates):
            l, t, r, b = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=gap, align="center", stroke_width=stroke)
            l, t, r, b = math.floor(l), math.floor(t), math.ceil(r), math.ceil(b)
            slant = math.ceil((b - t) * .18) if shear else 0
            x = bounds[0] + cx - (r - l + slant) // 2 - l
            y = bounds[1] + cy - (b - t) // 2 - t
            footprint = (x + l, y + t, x + r + slant, y + b)
            layout = wrapped, font, gap, stroke, (x, y), footprint, slant
            if _ink_fits(space, layout):
                return layout
        return None

    if 6 <= requested_size <= 320:
        return layout_at_size(requested_size, units, ends)

    def largest_layout(plan, floor):
        # Coarse steps bound the work on long dialogue. Refine the first interval that fits.
        previous = maximum
        for size in (*range(maximum, floor, -4), floor):
            layout = layout_at_size(size, *plan)
            if layout is not None:
                for larger in range(previous - 1, size, -1):
                    refined = layout_at_size(larger, *plan)
                    if refined is not None:
                        return refined
                return layout
            previous = size
        return None

    unbroken = largest_layout((units, ends), minimum)
    # Keep the unsplit layout unless a split prevents omission or affords a visible size gain.
    floor = minimum if unbroken is None else unbroken[1].size + max(2, math.ceil(unbroken[1].size * .08))
    best = unbroken
    plan = (units, ends)
    if floor <= maximum and (alternate := hyphenation()) is not None:
        divided = largest_layout(alternate, floor)
        if divided:
            best, plan = divided, alternate
    if advanced and best and best[0].count('\n') >= 3:
        # A slightly smaller, still legible block can avoid isolated syllables.
        # Limit refinement to poor line balance to bound work on ordinary pages.
        def balance(layout):
            widths = [layout[1].getlength(line) for line in layout[0].splitlines()]
            return min(widths) / max(1, max(widths))

        peak = best[1].size
        if balance(best) < .30:
            def fitness(layout):
                return (layout[1].size / peak + .32 * balance(layout) - .033 * layout[0].count('-\n'))

            if unbroken and unbroken[1].size >= peak*.86 and fitness(unbroken) > fitness(best):
                best = unbroken
            for size in range(peak - 1, max(minimum - 1, math.ceil(.92 * peak) - 1), -1):
                candidate = layout_at_size(size, *plan)
                if candidate and fitness(candidate) > fitness(best):
                    best = candidate
    return best


def _reflow_balloon(text, space, region, image_size, target_language, neighbors):
    bounds, interior, kind, center = space
    x0, y0 = bounds[:2]
    available = interior.copy()
    for left,top,right,bottom in neighbors:
        if _box_overlaps(bounds, (left,top,right,bottom)):
            available[max(0,top-y0):bottom-y0,max(0,left-x0):right-x0] = False
    return _typeset_balloon(text, (bounds,available,kind,center), region | {"_automatic_layout":True},
                             image_size, target_language)


def _typeset(text: str, bounds: Box, region: dict, image_size: tuple[int, int], target_language: str = ""):
    try:
        requested_size = int(region.get("font_size") or 0)
        dx = int(region.get("offset_x") or 0)
        dy = int(region.get("offset_y") or 0)
    except (ValueError, TypeError, OverflowError):
        return None
    width = bounds[2] - bounds[0] - 4
    height = bounds[3] - bounds[1] - 4
    if width < 6 or height < 8 or len(text) > 3000:
        return None
    maximum = min(84, max(11, height))
    auto_minimum = min(maximum, max(11, round(max(image_size) * 0.005)))
    if region.get('_automatic_layout'):
        auto_minimum = max(auto_minimum, minimum_font(region, image_size, bounds))
    sizes = [requested_size] if 6 <= requested_size <= 320 else range(maximum, auto_minimum - 1, -1)
    italic = bool(region.get("italic"))
    # An open balloon can be classified as artwork when its border crosses the OCR margin.
    prose = (region.get("kind") in ("dialogue", "narration", "unknown")
             or (region.get("kind") == "art_text" and not region.get("detected_style")
                 and len(region.get("glyph_boxes") or ()) >= 2 and len(text.split()) >= 4))
    path = _select_font(text, target_language, str(region.get("font_path") or region.get("editorial_font") or ""),
                        comic=prose, italic=italic)
    draw = ImageDraw.Draw(Image.new("L", (1, 1)))
    for size in sizes:
        font = _font(size, path)
        spacing = max(2, size // 7)
        stroke = 1 if region.get("bold") or region.get("outline") else 0
        wrapped = _wrap(text, font, width - 2 * stroke)
        if not wrapped:
            continue
        l, t, r, b = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=spacing, align="center", stroke_width=stroke)
        l, t, r, b = math.floor(l), math.floor(t), math.ceil(r), math.ceil(b)
        slant = math.ceil((b - t) * 0.18) if italic and "italic" not in Path(path).name.lower() else 0
        if r - l + slant > width or b - t > height:
            continue
        x = bounds[0] + (width + 4 - (r - l + slant)) // 2 - l + dx
        y = bounds[1] + (height + 4 - (b - t)) // 2 - t + dy
        footprint = (x + l, y + t, x + r + slant, y + b)
        if _clip_box(footprint, *image_size) != footprint:
            return None
        return wrapped, font, spacing, stroke, (x, y), footprint, slant
    return None


def _mask_reaches_box(patch_box: Box, mask: Image.Image, protected: Box) -> bool:
    left, top = max(patch_box[0], protected[0]), max(patch_box[1], protected[1])
    right, bottom = min(patch_box[2], protected[2]), min(patch_box[3], protected[3])
    if left >= right or top >= bottom:
        return False
    area = (left - patch_box[0], top - patch_box[1], right - patch_box[0], bottom - patch_box[1])
    return mask.crop(area).getbbox() is not None


def _cut_through_ink(image, patch_box, patch, mask, exclusion):
    """Trimming a repair may spare a neighbour, but must never leave a bisected stroke."""
    if not _mask_reaches_box(patch_box,mask,exclusion):
        return False
    left,top = patch_box[:2]
    x0,y0,x1,y1 = exclusion
    x0,y0 = max(0,x0-left), max(0,y0-top)
    x1,y1 = min(mask.width,x1-left),min(mask.height,y1-top)
    with image.crop(patch_box) as source:
        delta = np.abs(np.asarray(source.convert('L'),dtype=np.int16)-np.asarray(patch.convert('L')))
    ink = (delta>=24) & (np.asarray(mask)>0)
    if not ink[y0:y1,x0:x1].any():
        return False
    for axis, start, end, lo, hi in ((ink,x0,x1,y0,y1),(ink.T,y0,y1,x0,x1)):
        for boundary in (start,end):
            if 0 < boundary < axis.shape[1] and np.any(axis[lo:hi,boundary-1] & axis[lo:hi,boundary]):
                return True
    return False


def _source_reservations(region, size):
    """Reserve a manual crop in full, and actual OCR lines where gaps belong to other text."""
    box = _clip_box(region.get("box"), *size)
    glyphs = [_clip_box(raw, *size) for raw in region.get("glyph_boxes") or ()]
    if len(glyphs) > 1 and all(glyphs) and not (region.get("manual") or region.get("manual_translation")
                                                or region.get("preserve_bounds") or region.get("editorial_preserve")):
        return [_expanded(glyph, 2, 2, size) for glyph in glyphs]
    return [box] if box else [glyph for glyph in glyphs if glyph]


def _lettering_mask(effect, layout):
    if effect is not None:
        if effect.outline is not None:
            return Image.fromarray(np.maximum(np.asarray(effect.ink), np.asarray(effect.outline)))
        return effect.ink
    text, font, spacing, stroke, (x,y), (l,t,r,b), slant = layout
    return _lettering(text, font, spacing, stroke, (r-l,b-t), (x-l,y-t), slant)


def _mask_collision(first, second):
    a, one = first
    b, two = second
    l, t, r, d = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    if l >= r or t >= d:
        return False
    x = np.asarray(one.crop((l-a[0],t-a[1],r-a[0],d-a[1])))
    y = np.asarray(two.crop((l-b[0],t-b[1],r-b[0],d-b[1])))
    return bool(np.any((x != 0) & (y != 0)))


def _same_copy(source, printed):
    """Allow line breaks and discretionary hyphens only, never missing copy."""
    expected = ''.join(source.split())
    return (expected == ''.join(printed.split())
            or expected == ''.join(printed.replace('-\n', '').split()))


def _free_of_ink(space, layers):
    """Reserve only the occupied pixels of already committed neighbors."""
    bounds, free, kind, center = space
    x, y, x1, y1 = bounds
    for (a,b,c,d), mask in layers:
        l,t,r,u = max(a,x),max(b,y),min(c,x1),min(d,y1)
        if l >= r or t >= u:
            continue
        occupied = np.asarray(mask.crop((l-a,t-b,r-a,u-b))) != 0
        if np.any(free[t-y:u-y,l-x:r-x] & occupied):
            if free is space[1]:
                free = free.copy()
            free[t-y:u-y,l-x:r-x] &= ~occupied
    return space if free is space[1] else (bounds,free,kind,center)


def _page_spaces(image, regions, boxes, footprints, symbols, enclosures, scale, checkpoint):
    """Allocate related contours jointly before any ink or reconstruction is committed."""
    result = {}
    proposals = None
    remaining = 5_000_000
    for i,(region,box) in enumerate(zip(regions, boxes)):
        if (not box or region.get('skip') or not region.get('translation') or not region.get('_automatic_layout')
                or region.get('kind') not in ('dialogue','narration','unknown','art_text')):
            continue
        if checkpoint is not None:
            checkpoint()
        glyphs = [_clip_box(g,*image.size) for g in region.get('glyph_boxes') or ()]
        if not glyphs or not all(glyphs):
            continue
        if region.get('kind') in ('unknown','art_text') and (len(region['translation'].split()) < 3
                or region.get('detected_style') or (region.get('confidence') or 0) < .88):
            continue
        blockers = [g for j,group in enumerate(footprints) if j!=i for g in group] + symbols
        if proposals is None and _matching_enclosure([box,*glyphs], scale, enclosures) is None:
            gray = image.convert('L')
            gray.thumbnail((MAX_OCR_SIDE,MAX_OCR_SIDE),Image.Resampling.LANCZOS)
            proposals = geometry_proposals(np.asarray(gray))
        space = _balloon_space(image, box, glyphs, blockers, enclosures, scale,
                               clip_neighbors=True, allow_color=True, proposals=proposals or ())
        if space is not None and space[1].size <= remaining:
            remaining -= space[1].size
            result[i] = space
    return result


def _automatic_repair_candidate(region):
    if region.get("manual") or region.get("original") != region.get("raw_ocr", region.get("original")):
        return True
    count = sum(character.isalnum() for character in str(region.get("original") or ""))
    confidence = region.get("confidence") or 0
    return confidence >= .72 and (count >= 2 or (count and region.get("kind") in ("sfx", "dialogue")))


def _protect_art_lettering(image, box, effect, layout, neighbors):
    """Keep connected chromatic illustration strokes visible during lettering."""
    from .art_protection import crossing_colour_lines

    footprint = effect.footprint if effect is not None else layout[5]
    width, height = footprint[2]-footprint[0], footprint[3]-footprint[1]
    travel = max(10, min(40, (box[3]-box[1]) // 2))
    context = min(64, max(15, (box[2]-box[0]) // 5))
    search = _expanded(_union([box, footprint]), context, travel + 12, image.size)
    protected = crossing_colour_lines(image, search, box)
    if protected is None:
        return True, layout, footprint
    if effect is not None:
        ink = np.asarray(effect.ink) != 0
        if effect.outline is not None:
            ink |= np.asarray(effect.outline) != 0
    else:
        text, font, spacing, stroke, position, _, slant = layout
        ink = np.asarray(_lettering(text, font, spacing, stroke, (width, height),
                                    (position[0]-footprint[0], position[1]-footprint[1]), slant)) != 0
    # A small change in baseline keeps the intended text position and lettering size.
    steps = (0,) if effect is not None else (0, -travel//2, travel//2, -travel, travel)
    for offset in steps:
        left, top, right, bottom = candidate = (footprint[0], footprint[1]+offset, footprint[2], footprint[3]+offset)
        if not _contains(search, candidate) or any(_box_overlaps(candidate, item) for item in neighbors):
            continue
        l, t = search[:2]
        if np.any(ink & protected[top-t:bottom-t,left-l:right-l]):
            continue
        if offset:
            layout = (text, font, spacing, stroke, (position[0], position[1]+offset), candidate, slant)
        return True, layout, candidate
    return False, layout, footprint


def _paint_region_lettering(output, effect, layout, tone, outline):
    if effect is not None:
        effect.paint(output, tone)
        return
    text, font, spacing, stroke, position, footprint, slant = layout
    ink, contrast = ("black", "white") if tone >= 124 else ("white", "black")
    stroke_fill = contrast if outline else ink
    if slant:
        x0, y0, x1, y1 = footprint
        overlay = _lettering(text, font, spacing, stroke, (x1 - x0, y1 - y0), (position[0] - x0, position[1] - y0),
                             slant, mode="RGBA", fill=ink, stroke_fill=stroke_fill)
        output.paste(overlay, (x0, y0), overlay)
    else:
        ImageDraw.Draw(output).multiline_text(position, text, font=font, fill=ink, align="center", spacing=spacing,
                                             stroke_width=stroke, stroke_fill=stroke_fill)


def render_page(image: Image.Image, regions: list[dict], *, target_language: str = "", trace: dict | None = None,
                repair_cache=None, background_only: bool = False, automatic_repair: bool = False,
                prepare_repair=None, checkpoint=None) -> tuple[Image.Image, list[str]]:
    """Render translated text over safe glyph repairs and report regions requiring review."""
    image = image if image.mode == "RGB" else image.convert("RGB")
    output = image.copy()
    warnings = []
    painted = []
    text_layers = []
    repair_layers = []
    symbols = []
    repaired_areas = []
    lettering = []
    outcomes = [{"region_id": str(region.get("id") or index), "status": "pending",
                 "reason": "", "attempts": []} for index, region in enumerate(regions, 1)]
    session = None
    lama = None
    neural_count = 0
    ctd_count = 0
    enclosures = None
    scale = None
    if trace is not None:
        trace["render"] = []
        trace["composition"] = outcomes

    def run_repair(array, mask):
        nonlocal session
        if session is None:
            if _MI_GAN_PATH.is_file() and prepare_repair is not None:
                prepare_repair("MI-GAN", 3000)
            session = _open_migan()
        return _migan_fill(session, array, mask)

    def repair_glyphs(array, mask):
        nonlocal neural_count
        cleaned = repair_cache.apply(array, mask, run_repair) if repair_cache is not None else run_repair(array, mask)
        neural_count += 1
        return cleaned

    def try_repair_candidates(array, mask, candidate):
        nonlocal session, lama, neural_count
        from dataclasses import replace

        from .reconstruction import (LAMA_PATH, LamaDeferred, LamaReconstructor, LamaUnavailable,
                                     repair_pattern_agreement, repair_quality, structured_repair_context)
        from .repair_cache import MIGAN_IDENTITY

        assessments = candidate.setdefault("reconstruction", [])
        structured = structured_repair_context(array, mask)
        best = None

        def assess(method, pixels):
            nonlocal best
            verdict = repair_quality(array, pixels, mask)
            agreement = repair_pattern_agreement(array, pixels, mask) if structured and verdict.accepted else None
            assessments.append({"method": method, "reason": verdict.reason, "seam": round(verdict.seam, 3),
                                "texture_ratio": round(verdict.texture_ratio, 3), "pattern_agreement": agreement})
            if verdict.accepted:
                if best is not None and agreement is not None and best[3] is not None and abs(agreement - best[3]) >= .10:
                    preferred = agreement > best[3]
                else:
                    preferred = best is None or verdict.score < best[0]
                if preferred:
                    best = verdict.score, method, pixels, agreement
            enough_texture = not structured or (agreement is not None and agreement >= .83)
            return verdict.accepted and verdict.score <= .58 and enough_texture

        if assess("telea", cv2.inpaint(array, mask, 3, cv2.INPAINT_TELEA)):
            candidate["backend"] = "telea"
            return best[2]

        if max(mask.shape) <= 768 and _MI_GAN_PATH.is_file():
            if lama is not None:
                lama.close()
            try:
                identity = replace(MIGAN_IDENTITY, mask_version=f'{candidate["method"]}-v1')
                repaired = (repair_cache.apply(array, mask, run_repair, identity=identity)
                            if repair_cache is not None else run_repair(array, mask))
                if assess("migan", repaired) and best[1] == "migan":
                    candidate["backend"] = "migan"
                    neural_count += 1
                    return best[2]
            except _InpaintError:
                assessments.append({"method": "migan", "reason": "unavailable"})

        if LAMA_PATH.is_file():
            session = None
            if lama is None:
                lama = LamaReconstructor()
            def run_lama(pixels, selected):
                if prepare_repair is not None:
                    prepare_repair("LaMa", 3600)
                return lama.repair(pixels, selected, checkpoint=checkpoint)

            try:
                identity = replace(lama.cache_identity, mask_version=f'{candidate["method"]}-v1')
                repaired = (repair_cache.apply(array, mask, run_lama, identity=identity)
                            if repair_cache is not None else run_lama(array, mask))
                assess("lama", repaired)
            except LamaDeferred as error:
                raise ReconstructionDeferred(str(error)) from error
            except LamaUnavailable:
                assessments.append({"method": "lama", "reason": "unavailable"})

        if best is None:
            candidate["reason"] = "repair_rejected" if LAMA_PATH.is_file() or _MI_GAN_PATH.is_file() else "repair_unavailable"
            return None
        _, method, pixels, _ = best
        candidate["backend"] = method
        neural_count += method in ("migan", "lama")
        return pixels

    def suggest_complex_mask(array, allowed):
        nonlocal session, ctd_count
        from .ctd_mask import CTDMask, DEFAULT_MODEL

        if not DEFAULT_MODEL.is_file():
            return None
        if max(allowed.shape) > 768 or allowed.size > 384_000:
            return None
        session = None
        if lama is not None:
            lama.close()
        if prepare_repair is not None:
            prepare_repair("CTD", 3000)
        with CTDMask() as detector:
            mask = detector.suggest(array, allowed)
        if mask is not None:
            ctd_count += 1
        return mask

    prepared = []
    for region in regions:
        if region.get('editorial_preserve') and not region.get('manual_translation'):
            region = region | {'skip': True, 'composition_exclusion': 'editorial_preserve'}
        if region.get("editorial") and region.get("translation") and not region.get("skip"):
            from .editorial_style import prepare_lettering
            region = prepare_lettering(image, region)
        for raw in region.get('protected_boxes') or ():
            if clipped := _clip_box(raw,*image.size):
                symbols.append(clipped)
        if (automatic_repair and target_language == 'es'
                and not any(region.get(k) for k in ('manual','manual_translation','offset_x','offset_y','font_size'))
                and region.get('kind') in ('dialogue','narration','unknown','art_text')):
            region = region | {'_automatic_layout': True}
        prepared.append(region)
    regions = prepared
    boxes = [_clip_box(region.get("box"), *output.size) for region in regions]
    footprints = [_source_reservations(region, output.size) for region in regions]
    preserved = [box for region, group in zip(regions, footprints) if region.get('skip') for box in group]
    spaces = {}
    planned = {}
    if any(r.get('_automatic_layout') for r in regions):
        sample = image.convert('L')
        sample.thumbnail((MAX_OCR_SIDE, MAX_OCR_SIDE), Image.Resampling.LANCZOS)
        enclosures = _text_enclosures(np.asarray(sample))
        scale = np.asarray((image.width/sample.width, image.height/sample.height))
        spaces = _page_spaces(image, regions, boxes, footprints, symbols, enclosures, scale, checkpoint)
        def compose_group(index, interior):
            region = regions[index]
            text = unicodedata.normalize("NFC", str(region["translation"])).strip()
            return _typeset_balloon(text, interior, region, image.size, target_language)

        planned = plan_groups(spaces, regions, compose_group, checkpoint)
    pending = [(index, "initial") for index in range(len(regions))]
    # Honor explicit placements first, including pages with no balloon interiors.
    pending.sort(key=lambda row: not any(regions[row[0]].get(k) for k in
                 ('manual', 'manual_translation', 'font_size', 'font_path', 'offset_x', 'offset_y')))
    reflow_candidates = []
    # Finish the existing placement attempts before trying another position in a blocked balloon.
    for position, attempt in chain(pending, reflow_candidates):
        if checkpoint is not None:
            checkpoint()
        precise = attempt != "initial"
        reflow = attempt == "reflow"
        region, box = regions[position], boxes[position]
        outcome = outcomes[position]
        label = outcome["region_id"]
        if region.get("skip"):
            outcome.update(status="excluded", reason=region.get("composition_exclusion") or "excluded")
            continue
        if region.get('symbol_exception'):
            outcome.update(status='not_composed',reason='symbol_unresolved')
            warnings.append(f"{label}: se conservó el original para proteger un símbolo expresivo.")
            continue
        outcome.update(status="not_composed", reason="")
        outcome["attempts"].append({"stage": "layout", "method": attempt})
        if not precise and region.get("raw_ocr", region.get("original")) == region.get("original"):
            warnings.extend(f"{label}: {flag}." for flag in region.get("flags", ()))
        translated = unicodedata.normalize("NFC", str(region.get("translation") or "")).strip()
        if not translated:
            outcome["reason"] = "missing_translation" if region.get("original") else "missing_source"
            continue
        if box is None:
            outcome["reason"] = "invalid_box"
            warnings.append(f"{label}: la región editada está fuera de la página.")
            continue

        if precise or position in spaces:
            reserved = [glyph for i, group in enumerate(footprints) if i != position for glyph in group]
        else:
            reserved = [other for i, other in enumerate(boxes) if i != position and other is not None]
        reserved += symbols
        neighbors = reserved + painted + (repaired_areas if reflow else [])
        source_boxes = region.get("glyph_boxes") or ([box] if region.get("original") else [])
        glyphs = [_clip_box(glyph, *output.size) for glyph in source_boxes]
        space = spaces.get(position)
        if space is None and glyphs and all(glyph is not None for glyph in glyphs):
            if enclosures is None:
                sample = image.convert("L")
                sample.thumbnail((MAX_OCR_SIDE, MAX_OCR_SIDE), Image.Resampling.LANCZOS)
                enclosures = _text_enclosures(np.asarray(sample))
                scale = np.asarray((image.width / sample.width, image.height / sample.height))
            space = _balloon_space(image, box, glyphs, neighbors, enclosures, scale, clip_neighbors=reflow,
                                   allow_color=automatic_repair and region.get("kind") != "sfx")
        can_reflow = (not reflow and space is None and target_language == "es" and region.get("language") in ("ja", "en")
                      and region.get("kind") == "dialogue" and not any(region.get(key) for key in
                          ("manual", "manual_translation", "font_size", "offset_x", "offset_y", "repair_complex", "complex_repair")))
        effect = None
        layout = None
        symbol_move = None
        symbol_boxes = region.get('protected_boxes') or []
        strategy = 'lobe' if position in planned else 'balloon' if space is not None else 'rectangle'
        try:
            if space is not None:
                if position in spaces:
                    space = _free_of_ink(space, text_layers)
                if reflow:
                    layout = _reflow_balloon(translated, space, region, output.size, target_language, neighbors)
                    strategy = 'reflow'
                elif position in planned and space is spaces[position]:
                    layout = planned[position]
                else:
                    layout = _typeset_balloon(translated, space, region, output.size, target_language)
                if (layout is None and region.get('_automatic_layout') and not region.get('font_path')
                        and region.get('editorial_font')):
                    layout = _typeset_balloon(translated, space, region | {'editorial_font': ''}, output.size, target_language)
                    if layout:
                        strategy = 'alternate_font'
            if layout is None and not reflow:
                bounds = box if region.get("manual") and not region.get("glyph_boxes") else _layout_box(image, box, neighbors)
                if space is None and region.get("kind") == "sfx":
                    from .art_lettering import layout_effect
                    path = _select_font(translated, target_language, str(region.get("font_path") or region.get("editorial_font") or ""), comic=True,
                                        italic=bool(region.get("italic")))
                    effect = layout_effect(translated, bounds, region, font_at_size=lambda size: _font(size, path))
                    strategy = 'effect'
                else:
                    layout = _typeset(translated, bounds, region, output.size, target_language)
                    if layout is None and region.get('_automatic_layout') and region.get('editorial_font') and not region.get('font_path'):
                        layout = _typeset(translated, bounds, region | {'editorial_font': ''}, output.size, target_language)
                    strategy = 'rectangle'
                    if space is not None and layout is not None and not _ink_fits(space, layout):
                        layout = None
            if (layout is None and space is not None and region.get('_automatic_layout')
                    and region.get('_movable_symbol') and len(symbol_boxes) == 1):
                from .expressive_symbols import relocate_symbol

                own = tuple(symbol_boxes[0])
                if reserved.count(own) == 1:
                    other = [item for item in reserved if item != own]
                    def recompose(candidate):
                        return _typeset_balloon(translated, candidate, region, output.size, target_language)

                    proposal = relocate_symbol(image, region, space, other + painted + repaired_areas, recompose)
                    if proposal:
                        layout, source, destination, paper = proposal
                        symbol_move = {'source': list(source), 'destination': list(destination)}
                        symbol_boxes = [list(destination)]
                        reserved = other + [destination]
                        strategy = 'move_symbol'
        except OSError as error:
            reason = str(error) if str(error).startswith(("No hay una fuente", "La fuente seleccionada")) else "No se pudo abrir la fuente seleccionada."
            outcome["reason"] = "missing_font"
            warnings.append(f"{label}: {reason}")
            continue
        collision = f"{label}: el texto se superpone con otra región."
        if layout is not None and not _same_copy(translated, layout[0]):
            outcome["reason"] = "truncated"
            warnings.append(f"{label}: se descartó una rotulación incompleta.")
            continue
        if effect is None and layout is None:
            if precise and can_reflow:
                reflow_candidates.append((position, "reflow"))
            else:
                outcome["reason"] = "collision" if precise else "layout"
                if region.get('_automatic_layout') and region.get('kind') in ('dialogue','narration','unknown'):
                    outcome['request_concise'] = True
                warnings.append(collision if precise else f"{label}: la traducción no cabe con un tamaño legible.")
            continue

        footprint = effect.footprint if effect is not None else layout[5]
        ink = _lettering_mask(effect,layout)
        if not ink.getbbox():
            outcome['reason'] = 'layout'
            warnings.append(f"{label}: la fuente no produjo tinta visible.")
            continue
        if (any(_mask_reaches_box(footprint, ink, other) for other in reserved)
                or any(_mask_collision((footprint,ink), layer) for layer in text_layers)):
            can_retry = not precise and not any(_box_overlaps(footprint, box) for box in painted) and any(
                i != position and len(footprints[i]) > 1 and _box_overlaps(footprint, other)
                for i, other in enumerate(boxes) if other is not None)
            if can_retry:
                # Keep successful original layouts first. A retry may then use the space between
                # distinct source glyph boxes without displacing a translation already painted.
                pending.append((position, "precise"))
            elif can_reflow:
                reflow_candidates.append((position, "reflow"))
            else:
                outcome["reason"] = "collision"
                warnings.append(collision)
            continue

        polygons = region.get("polygons") or []
        if (automatic_repair and space is None and region.get("background") == "complex"
                and not any(region.get(key) for key in ("manual", "font_size", "offset_x", "offset_y"))):
            accepted, layout, footprint = _protect_art_lettering(image, box, effect, layout, neighbors)
            if not accepted:
                outcome["reason"] = "protected_line"
                warnings.append(f"{label}: la rotulación cubriría un trazo de la ilustración.")
                continue
            ink = _lettering_mask(effect,layout)
        patches = []
        tones = []
        before_repairs = neural_count
        before_ctd = ctd_count
        repair_failure = ""
        automatic = automatic_repair and bool(polygons) and _automatic_repair_candidate(region)
        manual_repair = region.get("repair_complex") or region.get("complex_repair")
        repair = try_repair_candidates if automatic else repair_glyphs if manual_repair else None
        mask_margin = region.get("mask_margin", 0)
        mask_margin = max(-3, min(mask_margin, 4)) if isinstance(mask_margin, int) else 0
        artistic = space is None and region.get("kind") in ("sfx", "art_text")
        plain_text = (automatic and not artistic and region.get("background") == "uniform_light"
                      and region.get("language") == "en" and len(glyphs) >= 2)
        original_text = str(region.get("original", ""))
        confidence = region.get("confidence") or 0
        white_islands = (region.get("language") == "ja" and region.get("vertical") and region.get("kind") != "sfx"
                         and confidence >= .66 and len(original_text) >= 3)
        if automatic and confidence >= .92 and region.get("kind") in ("dialogue", "narration", "art_text"):
            white_islands = white_islands or len(re.findall(r"[A-Za-z]{2,}", original_text)) >= 3
        check_residual = (automatic_repair and not mask_margin and not manual_repair and not region.get("manual")
                          and _check_supported_residual(region))
        for j, line in enumerate(glyphs):
            fragment = {"stage": "mask", "fragment": j}
            outcome["attempts"].append(fragment)
            if line is None:
                fragment["reason"] = "invalid_box"
                break
            try:
                patch = _glyph_patch(image, line, polygons[j] if j < len(polygons) else None, repair,
                                     flat_balloon=space is not None or plain_text, artistic=artistic, mask_margin=mask_margin,
                                     white_islands=white_islands, mask_fallback=suggest_complex_mask if repair else None,
                                     automatic=automatic, detail=fragment)
            except ReconstructionDeferred:
                fragment["reason"] = "resource_deferred"
                outcome.update(status="pending", reason="resource_deferred")
                raise
            except _InpaintError as error:
                fragment["reason"] = "repair_rejected"
                repair_failure = str(error)
                break
            if patch is None:
                fragment.setdefault("reason", "mask_missing")
                break
            fragment["reason"] = "accepted"
            if check_residual:
                detail = {"fragment": j}
                obstacles = [other for index, group in enumerate(footprints) if index != position for other in group]
                obstacles += [glyph for index, glyph in enumerate(glyphs) if index != j and glyph is not None]
                patch = _retry_source_ink(image, line, polygons[j] if j < len(polygons) else None, patch,
                                          footprint, obstacles + painted + repaired_areas,
                                          vertical=region.get("vertical"), artistic=artistic, detail=detail)
                if "code" in detail:
                    outcome["attempts"].append(detail)
                    check_residual = False
            patches.append(patch)
            tones.append(patch[3])

        if len(patches) != len(glyphs):
            outcome["reason"] = fragment["reason"]
            if reflow:
                warnings.append(collision)
                continue
            warning = "se conservó el texto original porque la limpieza requiere revisión."
            warnings.append(f"{label}: {warning} {repair_failure}".strip())
            continue
        # Repairs may extend beyond the final lettering. A wide OCR box must never
        # erase a neighbouring original, even on the very first rectangular pass.
        for patch_box, patch, mask, _ in patches:
            left, top = patch_box[:2]
            for a,b,c,d in chain(symbols, preserved):
                if _box_overlaps(patch_box,(a,b,c,d)):
                    if (a,b,c,d) in preserved and _cut_through_ink(image,patch_box,patch,mask,(a,b,c,d)):
                        # Keep the overlap so the hard collision check rejects this entire patch.
                        break
                    mask.paste(0,(max(0,a-left),max(0,b-top),min(c-left,mask.width),min(d-top,mask.height)))
        protected = [glyph for i, group in enumerate(footprints) if i != position for glyph in group]
        if any(not mask.getbbox() or any(_mask_reaches_box(patch_box, mask, other) for other in protected)
               or any(_mask_collision((patch_box,mask), layer) for layer in chain(text_layers,repair_layers))
               for patch_box, _, mask, _ in patches):
            if can_reflow:
                reflow_candidates.append((position, "reflow"))
            else:
                outcome["reason"] = "collision"
                warnings.append(collision)
            continue
        if neural_count > before_repairs:
            assisted = " usando una máscara de CTD" if ctd_count > before_ctd else ""
            if automatic:
                warnings.append(f"{label}: reconstrucción localizada comprobada{assisted}.")
            else:
                warnings.append(f"{label}: se reconstruyó el fondo con MI-GAN{assisted}. Revisa el resultado.")
        if not glyphs:
            tones.append(int(np.median(np.asarray(image.crop(box).convert("L")))))
            warnings.append(f"{label}: se colocó la traducción sobre la imagen original sin borrar contenido.")
        for patch_box, patch, mask, _ in patches:
            output.paste(patch, patch_box[:2], mask)
            repair_layers.append((patch_box,mask))
            local = mask.getbbox()
            if local is not None:
                left, top = patch_box[:2]
                repaired_areas.append((left + local[0], top + local[1], left + local[2], top + local[3]))
        if symbol_move:
            # Commit both changes only after the entire region has passed mask checks.
            with image.crop(source) as icon:
                alpha = np.any(np.asarray(icon) != paper, axis=2)
                symbol_ink = Image.fromarray(alpha.astype(np.uint8) * 255)
                output.paste(paper, source, symbol_ink)
                output.paste(icon, destination, symbol_ink)
            symbols.append(destination)
            text_layers.append((destination, symbol_ink))
        outcome.update(status="composed", reason="published")
        text_layers.append((footprint,ink))
        if background_only:
            painted.append(footprint)
            continue

        tone = float(np.median(tones))
        lettering.append((effect, layout, tone, bool(region.get("outline"))))
        if trace is not None:
            if trace.get('_capture_layers'):
                from .visual_supervisor import record_layer
                for patch_box,_,mask,_ in patches:
                    record_layer(trace,label,patch_box,mask,'repair')
                if symbol_move:
                    for changed in (source,destination):
                        record_layer(trace,label,changed,symbol_ink,'symbol')
                record_layer(trace,label,footprint,ink,'text')
            mask_boxes = []
            mask_polygons = []
            for patch_box, _, mask, _ in patches:
                local = mask.getbbox()
                if local is None:
                    continue
                left, top = patch_box[:2]
                mask_boxes.append((left + local[0], top + local[1], left + local[2], top + local[3]))
                contours, _ = cv2.findContours(np.asarray(mask.convert("L")), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:24]:
                    outline = cv2.approxPolyDP(contour, 1.7, True)
                    if len(outline) < 3:
                        continue
                    mask_polygons.append((outline[:, 0] + (left, top)).tolist())
            l,t,r,b = ink.getbbox()
            font_path = (str(getattr(layout[1], 'path', '')) if layout is not None
                         else str(region.get('font_path') or region.get('editorial_font') or ''))
            trace["render"].append({"region_id": label, "mask_box": list(_union(mask_boxes)) if mask_boxes else [],
                                    "mask_polygons": mask_polygons, "text_box": list(footprint),
                                    "neural_repair": neural_count > before_repairs, "ctd_mask": ctd_count > before_ctd,
                                    "font_px": layout[1].size if layout is not None else effect.size,
                                    "rendered_text": layout[0] if layout is not None else translated,
                                    "font_path": font_path, "font_file": Path(font_path).name,
                                    "style": (region.get("editorial") or {}).get("style"),
                                    "symbol_boxes": symbol_boxes,
                                    **({"symbol_move": symbol_move} if symbol_move else {}),
                                    "ink_box": [l+footprint[0],t+footprint[1],r+footprint[0],b+footprint[1]],
                                    "ink_pixels": int(np.count_nonzero(np.asarray(ink))),
                                    "layout_strategy": strategy,
                                    "lettering_bounds": list(space[0]) if space is not None else list(bounds),
                                    "minimum_font_px": minimum_font(region, output.size,space[0] if space else bounds)
                                    if region.get('_automatic_layout') else None,
                                    "lines": layout[0].count("\n") + 1 if layout is not None else None,
                                    "recovered": bool(region.get("ocr_recovery") or reflow or any(
                                        step["stage"] == "residual" and step["reason"] == "accepted"
                                        for step in outcome["attempts"]) or (automatic and any(
                                        step.get("method") in ("flat_components", "colour_ramp", "outline", "contrast",
                                                               "ctd", "highlighted_line")
                                        for step in outcome["attempts"] if step["stage"] == "mask")))})
        painted.append(footprint)
    if lama is not None:
        lama.close()
    for effect, layout, tone, outline in lettering:
        _paint_region_lettering(output, effect, layout, tone, outline)
    return output, warnings


def save_png(image: Image.Image, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".png.tmp", delete=False) as stream:
            temporary = Path(stream.name)
            image.save(stream, format="PNG", compress_level=4)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
