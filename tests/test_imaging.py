from __future__ import annotations

import io
import math
import os
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

from app.imaging import detect_panels, detect_regions, inspect_source, load_page, make_thumbnail, render_page, save_png
from tests.fixtures import ENGLISH_LINES, JAPANESE_HORIZONTAL, JAPANESE_VERTICAL, create_fixtures, english_page, japanese_font


class ImportAndOCRTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            japanese_font(20)
        except FileNotFoundError as error:
            raise unittest.SkipTest(str(error)) from error
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.temp = Path(temporary.name)
        cls.files = create_fixtures(cls.temp)

    def test_reads_pdf_archive_directory_and_image(self):
        self.assertEqual(inspect_source(self.files["single_pdf"]), ["0"])
        self.assertEqual(inspect_source(self.files["multi_pdf"]), ["0", "1"])
        self.assertEqual(inspect_source(self.files["english_png"]), ["0"])
        self.assertEqual(inspect_source(self.files["images"]), ["page2.png", "page10.png"])
        self.assertEqual(inspect_source(self.files["cbz"]), ["chapter1/page2.png", "chapter1/page10.png"])
        single = load_page(self.files["single_pdf"], "0")
        multi = load_page(self.files["multi_pdf"], "0")
        self.assertEqual(single.mode, "RGB")
        self.assertLess(abs(single.width / single.height - 1000 / 780), 0.005)
        self.assertIsNone(ImageChops.difference(single, multi).getbbox())
        reference = load_page(self.files["english_png"], "0")
        for name, ref in (("images", "page2.png"), ("cbz", "chapter1/page2.png")):
            with self.subTest(name=name):
                self.assertIsNone(ImageChops.difference(reference, load_page(self.files[name], ref)).getbbox())

    def test_thumbnail_fits_and_preserves_page_ratio(self):
        for name, ref in (("multi_pdf", "1"), ("cbz", "chapter1/page10.png"), ("japanese_png", "0")):
            with self.subTest(source=name):
                image = make_thumbnail(self.files[name], ref, max_width=56, max_height=92)
                self.assertEqual(image.mode, "RGB")
                self.assertEqual(image.width, 56)
                self.assertLess(abs(image.width / image.height - 1000 / 780), 0.04)

    def test_real_offline_ocr_and_render_from_pdf(self):
        pdf = self.files["multi_pdf"]
        original_bytes = pdf.read_bytes()
        cases = (
            ("0", "ltr", ["\n".join(ENGLISH_LINES)], [False], "en"),
            ("1", "rtl", [JAPANESE_VERTICAL, JAPANESE_HORIZONTAL], [True, False], "ja"),
        )
        for ref, direction, expected_text, expected_orientation, expected_language in cases:
            with self.subTest(page=ref):
                original = load_page(pdf, ref)
                with patch("socket.socket.connect", side_effect=AssertionError("El OCR ha intentado acceder a la red")):
                    regions = detect_regions(original, direction, "auto")
                self.assertEqual([r["raw_ocr"] for r in regions], expected_text)
                self.assertEqual([r["vertical"] for r in regions], expected_orientation)
                self.assertTrue(all(r["language"] == expected_language for r in regions))
                self.assertTrue(all(r["background"] == "uniform_light" for r in regions))
                self.assertTrue(all(r["kind"] == "dialogue" and r["panel_id"] == "p0001" for r in regions))
                self.assertTrue(all(r["confidence"] >= 0.80 and not r["flags"] for r in regions))
                for region in regions:
                    region["translation"] = "Cuídala bien." if region["vertical"] else "Encontramos la llave."
                translated, warnings = render_page(original, regions)
                self.assertEqual(warnings, [])
                self.assertEqual(translated.size, original.size)
                changes = ImageChops.difference(original, translated)
                self.assertIsNotNone(changes.getbbox())
                # OCR boxes and labels lie inside the page's synthetic frame.
                self.assertIsNone(changes.crop((0, 0, original.width, 32)).getbbox())
                self.assertIsNone(changes.crop((0, 0, 26, original.height)).getbbox())
                file = self.temp / "salidas" / f"{ref}.png"
                save_png(translated, file)
                save_png(translated, file)
                self.assertEqual(list(file.parent.glob("*.tmp")), [])
                self.assertIsNone(ImageChops.difference(translated, load_page(file, "0")).getbbox())
        self.assertEqual(pdf.read_bytes(), original_bytes)


class ImagingSafetyTests(unittest.TestCase):
    def test_invalid_archive_references_and_damaged_pdf(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            archive = folder / "unsafe.cbz"
            with zipfile.ZipFile(archive, "w") as output:
                output.writestr("../escaped.png", b"bad")
            with self.assertRaises(ValueError):
                inspect_source(archive)
            pdf = folder / "damaged.pdf"
            pdf.write_bytes(b"%PDF-1.7\n")
            with self.assertRaises(RuntimeError):
                inspect_source(pdf)
            with self.assertRaises(ValueError):
                load_page(folder, "../escaped.png")

    def test_rejects_duplicate_archive_page_names(self):
        with tempfile.TemporaryDirectory() as temporary, io.BytesIO() as data:
            archive = Path(temporary) / "duplicate.cbz"
            Image.new("RGB", (10, 10)).save(data, format="PNG")
            with zipfile.ZipFile(archive, "w") as output:
                for name in ("Page1.png", "PAGE1.PNG"):
                    output.writestr(name, data.getvalue())
            with self.assertRaisesRegex(ValueError, "duplicados"):
                inspect_source(archive)

    def test_pdf_native_scan_and_raster_fallbacks_preserve_contents(self):
        import pypdfium2 as pdfium
        from pypdfium2 import raw

        original = Image.new("RGB", (180, 112), (55, 101, 137))
        drawing = ImageDraw.Draw(original)
        drawing.rectangle((10, 12, 60, 44), fill=(220, 80, 46))
        transparent = original.convert("RGBA")
        ImageDraw.Draw(transparent).rectangle((0, 0, 27, 27), fill=(0, 0, 0, 0))
        with tempfile.TemporaryDirectory() as temporary, pdfium.PdfDocument.new() as document:
            location = Path(temporary) / "scan.pdf"
            for variant in ("simple", "additional", "rotation", "transparency", "annotation"):
                with closing(document.new_page(90, 56)) as page:
                    image = pdfium.PdfImage.new(document)
                    source = transparent if variant == "transparency" else original
                    with closing(pdfium.PdfBitmap.from_pil(source)) as bitmap:
                        image.set_bitmap(bitmap)
                    image.set_matrix(pdfium.PdfMatrix(90, 0, 0, 56, 0, 0))
                    page.insert_obj(image)
                    if variant == "additional":
                        shape = raw.FPDFPageObj_CreateNewRect(35, 11, 40, 22)
                        self.assertTrue(raw.FPDFPageObj_SetFillColor(shape, 255, 255, 0, 255))
                        self.assertTrue(raw.FPDFPath_SetDrawMode(shape, raw.FPDF_FILLMODE_WINDING, 0))
                        page.insert_obj(pdfium.PdfObject(shape, pdf=document))
                    if variant == "rotation":
                        page.set_rotation(90)
                    if variant == "annotation":
                        annotation = raw.FPDFPage_CreateAnnot(page, raw.FPDF_ANNOT_SQUARE)
                        self.assertTrue(annotation)
                        self.assertTrue(raw.FPDFAnnot_SetRect(annotation, raw.FS_RECTF(10, 20, 30, 5)))
                        raw.FPDFPage_CloseAnnot(annotation)
                    page.gen_content()
            document.save(location)
            original_pdf = location.read_bytes()

            with patch.object(pdfium.PdfPage, "render", side_effect=AssertionError("La página ya contiene una imagen nativa")):
                extracted = load_page(location, "0")
            self.assertEqual(extracted.size, original.size)
            self.assertIsNone(ImageChops.difference(extracted, original).getbbox())
            self.assertNotEqual(load_page(location, "0", native_scan=False).size, original.size)
            self.assertEqual(inspect_source(location), ["0", "1", "2", "3", "4"])
            for page_number in range(1, 5):
                with self.subTest(page=page_number):
                    raster = load_page(location, str(page_number))
                    legacy = load_page(location, str(page_number), native_scan=False)
                    self.assertNotEqual(raster.size, original.size)
                    self.assertIsNone(ImageChops.difference(raster, legacy).getbbox())
            self.assertEqual(load_page(location, "1").getpixel((130, 100)), (255, 255, 0))
            self.assertEqual(load_page(location, "3").getpixel((7, 7)), (255, 255, 255))
            self.assertEqual(location.read_bytes(), original_pdf)

    def test_keeps_unreadable_detections_and_directional_order(self):
        boxes = np.array([
            [[30, 15], [80, 15], [80, 38], [30, 38]],
            [[150, 15], [220, 15], [220, 38], [150, 38]],
        ])
        image = Image.new("RGB", (250, 120), "white")
        with patch("app.imaging._ocr_engine") as factory:
            factory.return_value.return_value = (boxes, ("", "Hello"), (0.0, 0.50))
            ltr = detect_regions(image, "ltr")
            rtl = detect_regions(image, "rtl")
        self.assertEqual([r["original"] for r in ltr], ["", "Hello"])
        self.assertEqual([r["original"] for r in rtl], ["Hello", ""])
        self.assertIsNone(ltr[0]["confidence"])
        self.assertIn("Texto ilegible o sin reconocer", ltr[0]["flags"])
        self.assertIn("OCR con confianza baja", ltr[1]["flags"])
        rendered, warnings = render_page(image, ltr)
        self.assertTrue(any(warning.startswith("r0001:") for warning in warnings))
        self.assertTrue(any(warning.startswith("r0002:") for warning in warnings))
        self.assertIsNone(ImageChops.difference(image, rendered).getbbox())

    def test_panel_order_and_visual_region_types(self):
        page = Image.new("RGB", (800, 600), (155, 165, 172))
        draw = ImageDraw.Draw(page)
        draw.rectangle((12, 12, 786, 586), outline="black", width=7)
        draw.rectangle((27, 33, 374, 567), outline="black", width=6)
        draw.rectangle((425, 33, 767, 567), outline="black", width=6)
        draw.rectangle((470, 69, 740, 156), fill="white", outline="black", width=4)
        draw.ellipse((50, 77, 350, 236), fill="white", outline="black", width=4)
        for x in range(483, 718, 10):
            draw.rectangle((x, 328, x + 4, 466), fill=(48, 59, 75))

        ltr = detect_panels(page, "ltr")
        rtl = detect_panels(page, "rtl")
        self.assertEqual([panel["box"] for panel in ltr], [[27, 33, 375, 568], [425, 33, 768, 568]])
        self.assertEqual([panel["box"] for panel in rtl], [panel["box"] for panel in ltr[::-1]])
        self.assertEqual(detect_panels(Image.new("RGB", page.size, "white")), [])

        boxes = np.array([[[110, 133], [290, 133], [290, 176], [110, 176]],
                          [[510, 91], [695, 91], [695, 129], [510, 129]],
                          [[526, 356], [666, 356], [666, 405], [526, 405]]])
        with patch("app.imaging._ocr_engine") as factory:
            factory.return_value.return_value = (boxes, ("Hello there.", "Nineteen years later.", "BOOM"), (0.99, 0.99, 0.95))
            regions = detect_regions(page, "rtl", "en")
        self.assertEqual([r["kind"] for r in regions], ["narration", "dialogue", "art_text"])
        self.assertEqual([r["panel_id"] for r in regions], ["p0001", "p0002", "p0001"])
        self.assertEqual([r["panel_box"] for r in regions], [rtl[0]["box"], rtl[1]["box"], rtl[0]["box"]])
        self.assertTrue(any("onomatopeya" in flag for flag in regions[2]["flags"]))

    @unittest.skipUnless(os.name == "nt", "Windows OCR requiere Windows")
    def test_secondary_ocr_is_opt_in_and_keeps_primary_text(self):
        boxes = np.array([[[230, 159], [740, 159], [740, 225], [230, 225]]])
        with english_page() as image, patch("app.imaging._ocr_engine") as factory:
            factory.return_value.return_value = (boxes, ("We foond the key.",), (0.55,))
            default = detect_regions(image, "ltr", "en")[0]
            checked = detect_regions(image, "ltr", "en", secondary_ocr=True)[0]
        self.assertNotIn("ocr_candidate", default)
        self.assertEqual(checked["raw_ocr"], "We foond the key.")
        if checked.get("ocr_secondary_status") == "language_unavailable":
            self.skipTest("El equipo no tiene el paquete de OCR inglés de Windows")
        self.assertEqual(checked.get("ocr_secondary_status"), "recognized")
        self.assertEqual(checked["ocr_candidate_engine"], "Windows OCR")
        self.assertEqual(checked["ocr_candidate"], ENGLISH_LINES[0])

    def test_skips_without_changing_pixels_and_flags_complex_background(self):
        with english_page() as white:
            region = {"id": "r1", "box": [150, 155, 820, 210], "original": ENGLISH_LINES[0], "translation": "Encontramos la llave."}
            skipped, warnings = render_page(white, [region | {"skip": True}])
            self.assertEqual(warnings, [])
            self.assertIsNone(ImageChops.difference(white, skipped).getbbox())
        pattern = np.indices((120, 240)).sum(axis=0) % 2 * 255
        textured = Image.fromarray(pattern.astype(np.uint8)).convert("RGB")
        region["box"] = [15, 20, 190, 95]
        preview, warnings = render_page(textured, [region])
        self.assertIn("requiere revisión", warnings[0])
        self.assertIsNone(ImageChops.difference(textured, preview).getbbox())
        with patch("app.imaging._open_migan", side_effect=AssertionError("La máscara dudosa no se debe reparar")):
            preview, warnings = render_page(textured, [region | {"repair_complex": True}])
        self.assertIn("requiere revisión", warnings[0])
        self.assertIsNone(ImageChops.difference(textured, preview).getbbox())

    def test_flat_balloon_removes_connected_gray_residue_and_keeps_grain(self):
        from app.imaging import _glyph_patch

        background = (250, 250, 250)
        page = Image.new("RGB", (210, 140), background)
        drawing = ImageDraw.Draw(page)
        drawing.line((65, 66, 145, 66), fill=(242, 242, 242), width=7)
        drawing.line((65, 66, 145, 66), fill=(32, 32, 32), width=1)
        drawing.point((148, 66), fill=(237, 237, 237))
        drawing.rectangle((163, 74, 166, 77), fill=(35, 45, 65))
        box = (54, 48, 157, 98)

        legacy = _glyph_patch(page, box, None)
        patch = _glyph_patch(page, box, None, flat_balloon=True)
        self.assertIsNotNone(legacy)
        self.assertIsNotNone(patch)
        outer, replacement, glyph_mask, _ = patch
        x, y = outer[:2]
        halo = (95 - x, 63 - y)
        self.assertNotEqual(legacy[1].getpixel(halo), background)
        self.assertEqual(replacement.getpixel(halo), background)
        self.assertEqual(replacement.getpixel((148 - x, 66 - y)), (237, 237, 237))
        original_crop = np.asarray(page.crop(outer))
        changed = np.asarray(replacement)
        selected = np.asarray(glyph_mask) != 0
        self.assertTrue(np.array_equal(changed[~selected], original_crop[~selected]))
        painted = page.copy()
        painted.paste(replacement, outer[:2], glyph_mask)
        self.assertEqual(painted.getpixel((163, 74)), (35, 45, 65))

    def test_ctd_repairs_an_opted_in_region_after_the_basic_mask_abstains(self):
        box = (25, 30, 215, 90)
        region = {"id": "r1", "box": box, "glyph_boxes": [box], "original": "LETTER",
                  "polygons": [[[25, 30], [215, 30], [215, 90], [25, 90]]],
                  "translation": "PALABRA", "font_size": 22, "mask_margin": 3}
        pattern = np.indices((120, 240)).sum(axis=0) % 2 * 255
        page = Image.fromarray(pattern.astype(np.uint8)).convert("RGB")
        accepted_support = []

        def suggest(array, support):
            accepted_support.append(support)
            mask = np.zeros_like(support)
            supported_y, supported_x = np.nonzero(support)
            top, left = supported_y.min(), supported_x.min()
            mask[top + 10:top + 18, left:left + 8] = 255
            self.assertTrue(np.all(support[mask > 0]))
            return mask

        def fill(session, array, mask):
            self.assertTrue(np.all(accepted_support[0][mask > 0]))
            result = array.copy()
            result[mask > 0] = 176
            return result

        with (patch("app.ctd_mask.DEFAULT_MODEL") as weights,
              patch("app.ctd_mask.CTDMask.suggest", side_effect=suggest) as detect,
              patch("app.imaging._complex_foreground", return_value=None),
              patch("app.imaging._open_migan") as open_repair,
              patch("app.imaging._migan_fill", side_effect=fill)):
            weights.is_file.return_value = True
            untouched, warnings = render_page(page, [region])
            detect.assert_not_called()
            open_repair.assert_not_called()
            self.assertIn("requiere revisión", warnings[0])
            self.assertIsNone(ImageChops.difference(page, untouched).getbbox())
            trace = {}
            rendered, warnings = render_page(page, [region | {"repair_complex": True}], trace=trace)
            detect.assert_called_once()
            open_repair.assert_called_once()

        self.assertIn("usando una máscara de CTD", warnings[0])
        placement, = trace["render"]
        self.assertTrue(placement["neural_repair"])
        self.assertTrue(placement["ctd_mask"])
        changed = np.any(np.asarray(rendered) != np.asarray(page), axis=-1)
        self.assertTrue(changed.any())
        for left, top, right, bottom in (placement["mask_box"], placement["text_box"]):
            changed[top:bottom, left:right] = False
        self.assertFalse(changed.any())

    def test_migan_repairs_only_an_opted_in_synthetic_glyph_mask(self):
        import psutil

        from app.imaging import _MI_GAN_PATH, _migan_fill

        if not _MI_GAN_PATH.is_file():
            self.skipTest("Instala MI-GAN con scripts/install_inpaint.py")
        if psutil.virtual_memory().available < 2400 * 1024**2:
            self.skipTest("La prueba necesita margen de RAM para abrir MI-GAN")
        y, x = np.indices((512, 512))
        background = np.stack((140 + ((x + y) // 4) % 105, 138 + (x // 3 + y // 10) % 102,
                               102 + (x // 9 + y // 7) % 112), axis=2).astype(np.uint8)
        original = Image.fromarray(background)
        page = original.copy()
        draw = ImageDraw.Draw(page)
        font = ImageFont.load_default(size=48)
        location = (125, 218)
        draw.text(location, "LETTER", font=font, fill="black")
        left, top, right, bottom = draw.textbbox(location, "LETTER", font=font)
        box = [left - 8, top - 8, right + 8, bottom + 8]
        region = {"id": "r1", "box": box, "glyph_boxes": [box], "original": "LETTER", "translation": "PALABRA", "font_size": 24}

        with patch("app.imaging._open_migan", side_effect=AssertionError("La reparación debe ser voluntaria")):
            untouched, warnings = render_page(page, [region])
        self.assertIn("requiere revisión", warnings[0])
        self.assertIsNone(ImageChops.difference(page, untouched).getbbox())

        repaired_crops = []

        def measured_repair(session, source, mask):
            restored = _migan_fill(session, source, mask)
            repaired_crops.append((source, restored, mask))
            return restored

        with patch("app.imaging._migan_fill", side_effect=measured_repair):
            rendered, warnings = render_page(page, [region | {"repair_complex": True}])
        self.assertEqual(len(repaired_crops), 1, warnings)
        self.assertIn("MI-GAN", warnings[0])
        before, restored, mask = repaired_crops[0]
        selected = mask > 0
        self.assertTrue(np.array_equal(before[~selected], restored[~selected]))
        self.assertGreater(np.count_nonzero(selected), 0)
        margin_y = (before.shape[0] - (box[3] - box[1])) // 2
        margin_x = (before.shape[1] - (box[2] - box[0])) // 2
        ground_truth = background[box[1] - margin_y:box[3] + margin_y, box[0] - margin_x:box[2] + margin_x]
        error_before = np.abs(before[selected].astype(float) - ground_truth[selected]).mean()
        error_after = np.abs(restored[selected].astype(float) - ground_truth[selected]).mean()
        self.assertLess(error_after, error_before * 0.55)
        changes = ImageChops.difference(page, rendered).getbbox()
        self.assertIsNotNone(changes)
        self.assertLessEqual(box[0], changes[0])
        self.assertLessEqual(box[1], changes[1])
        self.assertGreaterEqual(box[2], changes[2])
        self.assertGreaterEqual(box[3], changes[3])

    def test_manual_text_and_overflow(self):
        blank = Image.new("RGB", (300, 180), "white")
        region = {"id": "m1", "box": [50, 50, 250, 140], "original": "", "translation": "Página de prueba",
                  "font_size": 20, "offset_y": 5, "italic": True, "bold": True, "outline": True}
        preview, warnings = render_page(blank, [region])
        self.assertIsNotNone(ImageChops.difference(blank, preview).getbbox())
        self.assertIn("sin borrar contenido", warnings[0])
        preview, warnings = render_page(blank, [region | {"box": [50, 50, 60, 60]}])
        self.assertIsNone(ImageChops.difference(blank, preview).getbbox())
        self.assertIn("no cabe", warnings[0])

    def test_tall_japanese_balloon_uses_its_interior_for_readable_spanish(self):
        from app.imaging import _balloon_space, _layout_box, _text_enclosures, _typeset, _typeset_balloon

        try:
            japanese = japanese_font(32)
        except FileNotFoundError as error:
            self.skipTest(str(error))
        page = Image.new("RGB", (660, 810), "#476365")
        draw = ImageDraw.Draw(page)
        oval = (180, 62, 516, 757)
        draw.ellipse(oval, fill="white", outline="black", width=5)
        draw.line([(45, 32), (148, 790)], fill="#133a50", width=17)
        draw.ellipse((472, 435, 483, 446), fill="black")
        source = "まだ君に話していないことがある"
        for n, character in enumerate(source):
            draw.text((350, 152 + n * 29), character, font=japanese, fill="black", anchor="mm")
        box = (326, 130, 374, 625)
        target = "Todavía hay algo que no te he contado.\nEscucha bien lo que viene después."
        region = {"id": "r1", "box": box, "glyph_boxes": [box], "original": source,
                  "translation": target, "kind": "dialogue"}

        enclosures = _text_enclosures(np.asarray(page.convert("L")))
        space = _balloon_space(page, box, [box], [], enclosures, np.asarray((1, 1)))
        self.assertIsNotNone(space)
        previous = _typeset(target, _layout_box(page, box, []), region | {"kind": "text"}, page.size, "es")
        layout = _typeset_balloon(target, space, region, page.size, "es")
        self.assertIsNotNone(previous)
        self.assertIsNotNone(layout)
        self.assertGreaterEqual(layout[1].size, previous[1].size * 1.20)
        self.assertLess(len(layout[0].splitlines()), len(previous[0].splitlines()))
        self.assertIn("contado.\nEscucha", layout[0])
        self.assertEqual(Path(layout[1].path).name, "ComicNeue-Bold.ttf")

        rendered, warnings = render_page(page, [region], target_language="es")
        self.assertEqual(warnings, [])
        changes = np.asarray(ImageChops.difference(page, rendered)).any(axis=2)
        interior = Image.new("L", page.size, 0)
        ImageDraw.Draw(interior).ellipse((oval[0] + 6, oval[1] + 6, oval[2] - 6, oval[3] - 6), fill=255)
        self.assertTrue(changes.any())
        self.assertFalse(np.any(changes & (np.asarray(interior) == 0)))
        self.assertFalse(changes[435:447, 472:484].any())
        self.assertIsNone(ImageChops.difference(page, render_page(page, [region | {"skip": True}])[0]).getbbox())

    def test_blocked_japanese_balloon_reflows_without_touching_the_neighbor(self):
        try:
            font = japanese_font(31)
        except FileNotFoundError as error:
            self.skipTest(str(error))
        with Image.new("RGB", (660, 810), "#606060") as page:
            draw = ImageDraw.Draw(page)
            draw.ellipse((145, 52, 538, 751), fill="white", outline="black", width=5)
            for index, character in enumerate("話してない"):
                draw.text((431, 176 + 40 * index), character, font=font, fill="black", anchor="mm")
            draw.text((347, 453), "メモ", font=font, fill="black", anchor="mm")
            target = {"id": "target", "box": [392, 154, 471, 531], "glyph_boxes": [[392, 154, 471, 531]],
                      "kind": "dialogue", "language": "ja", "vertical": True, "confidence": .98,
                      "original": "話してない", "translation": "Aún no te lo he contado."}
            for right, succeeds in ((408, True), (427, False)):
                with self.subTest(right=right):
                    bounds = (286, 310, right, 597)
                    neighbor = {"id": "neighbor", "box": bounds, "glyph_boxes": [bounds], "skip": True}
                    trace = {}
                    with closing(render_page(page, [neighbor, target], target_language="es", trace=trace)[0]) as rendered:
                        self.assertEqual(rendered.crop(bounds).tobytes(), page.crop(bounds).tobytes())
                        self.assertEqual([entry["region_id"] for entry in trace["render"]], ["target"] if succeeds else [])
                        if not succeeds:
                            self.assertEqual(rendered.tobytes(), page.tobytes())

    def test_accepts_a_pointed_speech_balloon_with_a_bounded_light_interior(self):
        import cv2

        from app.imaging import _area, _text_enclosures

        page = Image.new("L", (500, 700), 85)
        points = []
        for i in range(360):
            angle = i * math.pi / 180
            x, y = math.cos(angle), math.sin(angle)
            # A pointed but strongly convex balloon occupies less than 62% of
            # its enclosing rectangle despite having a clear outline.
            points.append((round(250 + math.copysign(145 * abs(x)**1.55, x)),
                           round(350 + math.copysign(260 * abs(y)**1.55, y))))
        ImageDraw.Draw(page).polygon(points, fill=255)
        shapes = _text_enclosures(np.asarray(page))
        self.assertEqual(len(shapes), 1)
        box, contour, kind = shapes[0]
        self.assertLess(cv2.contourArea(contour) / _area(box), 0.62)
        self.assertEqual(kind, "dialogue")

    def test_balloon_center_follows_the_body_when_it_has_a_side_tail(self):
        import cv2

        from app.imaging import _balloon_space, _contour_box

        silhouette = Image.new("L", (660, 800), 0)
        draw = ImageDraw.Draw(silhouette)
        draw.ellipse((216, 80, 516, 700), fill=255)
        draw.polygon([(236, 350), (110, 414), (236, 426)], fill=255)
        mask = np.asarray(silhouette)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        contour = max(contours, key=cv2.contourArea)
        bounds = _contour_box(contour)
        glyph = (345, 274, 389, 540)
        space = _balloon_space(silhouette, glyph, [glyph], [], [(bounds, contour, "dialogue")], np.asarray((1, 1)))
        self.assertIsNotNone(space)
        actual_center_x = space[0][0] + space[3][0]
        self.assertLess(abs(actual_center_x - 366), 15)
        self.assertGreater(actual_center_x - (bounds[0] + bounds[2]) / 2, 35)

    @unittest.skipUnless(os.name == "nt", "La prueba usa fuentes incluidas con Windows")
    def test_windows_font_coverage_and_cjk_line_wrap(self):
        from app.imaging import _font, _select_font, _wrap

        fontdir = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        if not all((fontdir / name).is_file() for name in ("msgothic.ttc", "msyh.ttc", "msjh.ttc", "malgun.ttf")):
            self.skipTest("Falta al menos una fuente CJK de Windows")
        labels = {
            "ja": "「図書館の鍵を見つけた。」大事にしてね。",
            "zh": "图书馆里有一扇门，我们把钥匙藏在里面。",
            "zh-TR": "圖書館裡有一扇門，我們把鑰匙藏在裡面。",
            "ko": "오늘은 열쇠를 찾았습니다.",
            "ru": "Мы нашли ключ.",
        }
        for target, text in labels.items():
            with self.subTest(target=target):
                font = _font(25, _select_font(text, target, ""))
                if target == "ja" or target.startswith("zh"):
                    wrapped = _wrap(text, font, 139).splitlines()
                    self.assertGreater(len(wrapped), 1)
                    self.assertEqual("".join(wrapped), text)
                    self.assertTrue(all(line[0] not in "。、「」！，" and line[-1] not in "「（" for line in wrapped[1:]))
                blank = Image.new("RGB", (260, 290), "white")
                rendered, warnings = render_page(blank, [{"id": "m1", "box": [40, 34, 180, 243], "translation": text,
                                                            "original": "", "font_size": 25}], target_language=target)
                self.assertIsNotNone(ImageChops.difference(blank, rendered).getbbox(), warnings)
                self.assertEqual(len(warnings), 1)
                self.assertIn("sin borrar contenido", warnings[0])


@unittest.skipUnless(os.name == "nt", "Las fuentes de esta prueba son las instaladas con Windows")
class MultilingualOCRTests(unittest.TestCase):
    CASES = (
        ("fr", "Où avez-vous caché la clé?", "arial.ttf"),
        ("pt", "Onde você guardou a chave?", "arial.ttf"),
        ("it", "Dove hai nascosto la chiave?", "arial.ttf"),
        ("de", "Wo ist der Schlüssel?", "arial.ttf"),
        ("zh", "图书馆里有一扇门。", "msyh.ttc"),
        ("zh-TR", "圖書館裡有一扇門。", "msjh.ttc"),
        ("ko", "오늘은 날씨가 좋습니다.", "malgun.ttf"),
        ("ru", "Мы нашли ключ.", "arial.ttf"),
    )

    def test_exact_phrases_in_manual_and_mixed_auto_modes(self):
        from app.imaging import _EXTENDED_OCR_DIR, _EXTENDED_RECOGNIZERS, _language_identifier

        assets = [details[1] for details in _EXTENDED_RECOGNIZERS.values()]
        if any(not (_EXTENDED_OCR_DIR / name).is_file() for name in assets) or _language_identifier() is None:
            self.skipTest("Instala los reconocedores adicionales con scripts/install_ocr.py")
        fontdir = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        if any(not (fontdir / case[2]).is_file() for case in self.CASES):
            self.skipTest("Falta una de las fuentes latinas, chinas o coreanas de Windows")
        page = Image.new("RGB", (1050, 1000), "white")
        draw = ImageDraw.Draw(page)
        for i, (_, text, filename) in enumerate(self.CASES):
            font = ImageFont.truetype(str(fontdir / filename), 46)
            draw.text((75, 32 + i * 114), text, font=font, fill="black")

        with patch("socket.socket.connect", side_effect=AssertionError("El OCR ha intentado acceder a la red")):
            expected = [(language, text) for language, text, _ in self.CASES]
            automatic = detect_regions(page, "rtl")
            self.assertEqual([(region["language"], region["original"]) for region in automatic], expected)
            self.assertEqual([region["ocr_engine"] for region in automatic[-2:]], ["PP-OCRv5", "PP-OCRv5"])
            self.assertTrue(all("ocr_first_pass" in region for region in automatic[-2:]))
            for i, (language, text) in enumerate(expected):
                with self.subTest(language=language), page.crop((0, 10 + i * 114, 1050, 118 + i * 114)) as crop:
                    regions = detect_regions(crop, "ltr", language)
                    self.assertEqual([(region["language"], region["original"]) for region in regions], [(language, text)])


if __name__ == "__main__":
    unittest.main()
