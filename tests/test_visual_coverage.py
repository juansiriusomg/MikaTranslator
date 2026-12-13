"""Representative local examples for the hybrid OCR and visual audit."""
from __future__ import annotations

import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.imaging import audit_page, detect_regions, render_page
from tests.fixtures import ENGLISH_LINES, JAPANESE_HORIZONTAL, JAPANESE_VERTICAL, english_page, japanese_font, japanese_page


def artistic_page():
    """Known upright and fragmentary text treatments on a drawn manga-style layout."""
    page = japanese_page()
    draw = ImageDraw.Draw(page)
    draw.text((106, 445), "ドキドキ", font=japanese_font(47), anchor="lm", fill="white", stroke_width=3, stroke_fill="black")
    for index, (character, angle) in enumerate(zip("バタン", (-25, -6, 20))):
        with Image.new("RGBA", (90, 90)) as glyph:
            ImageDraw.Draw(glyph).text((45, 45), character, font=japanese_font(41), anchor="mm",
                                       fill="white", stroke_width=3, stroke_fill="black")
            with glyph.rotate(angle, resample=Image.Resampling.BICUBIC) as rotated:
                page.paste(rotated, (85 + index * 55, 533 + index % 2 * 6), rotated)
    return page


class VisualCoverageTests(unittest.TestCase):
    def test_artistic_text_recovered_with_trace_and_headers_unchanged(self):
        trace = {}
        with artistic_page() as page:
            baseline = detect_regions(page, "rtl", "ja")
            regions = detect_regions(page, "rtl", "ja", hybrid=True, trace=trace)
            self.assertIn(JAPANESE_HORIZONTAL, [r["original"] for r in baseline])
            self.assertIn(JAPANESE_VERTICAL, [r["original"] for r in baseline])
            by_text = {r["original"]: r for r in regions}
            self.assertEqual(by_text[JAPANESE_HORIZONTAL]["kind"], "dialogue")
            self.assertEqual(by_text[JAPANESE_VERTICAL]["kind"], "dialogue")
            self.assertEqual(by_text["ドキドキ"]["kind"], "sfx")
            self.assertEqual(by_text["バタン"]["kind"], "sfx")
            self.assertGreaterEqual(len(by_text["バタン"]["detected_style"]["fragments"]), 3)
            saved = {item["id"]: item for item in trace["detections"]}
            self.assertEqual({item["region_id"] for item in trace["groups"]}, {item["id"] for item in regions})
            artistic = {item["text"] for item in saved.values() if item["source"] == "fragmentos" and item["status"] == "kept"}
            self.assertTrue({"ドキドキ", "バタン"} <= artistic)
            self.assertTrue(all(key in saved for group in trace["groups"] for key in group["detection_ids"]))
            self.assertTrue(all(0 <= item["box"][0] < item["box"][2] <= page.width for item in saved.values() if item["box"]))

            layers = [r | {"translation": {"ドキドキ": "TUM TUM", "バタン": "¡PAM!"}.get(r["original"]),
                           "skip": r["kind"] != "sfx"} for r in regions]
            output, warnings = render_page(page, layers, target_language="es", trace=trace)
            self.assertEqual(warnings, [])
            self.assertEqual(len(trace["render"]), 2)
            bounds = np.zeros((page.height, page.width), dtype=bool)
            for item in trace["render"]:
                self.assertTrue(item["mask_polygons"])
                for left, top, right, bottom in (item["mask_box"], item["text_box"]):
                    bounds[top:bottom, left:right] = True
            changes = np.any(np.asarray(page) != np.asarray(output), axis=2)
            self.assertTrue(np.count_nonzero(changes) > 100)
            self.assertFalse(np.any(changes & ~bounds))
            self.assertEqual(audit_page(page, output, layers, trace=trace), [])
            composed = np.asarray(output)
            for layer, masks in zip((r for r in layers if not r["skip"]), trace["render"], strict=True):
                left, top, right, bottom = layer["box"]
                x0, y0, x1, y1 = masks["text_box"]
                sample = composed[top:bottom, left:right]
                outside = np.ones(sample.shape[:2], dtype=bool)
                outside[max(0, y0 - top):min(bottom - top, y1 - top), max(0, x0 - left):min(right - left, x1 - left)] = False
                residual = np.max(np.abs(sample[outside].astype(np.int16) - [150, 165, 180]))
                self.assertLessEqual(residual, 2)

    def test_furigana_retains_horizontal_and_vertical_source_evidence(self):
        with Image.new("RGB", (620, 450), "#9f9f9f") as page:
            ink = ImageDraw.Draw(page)
            ink.ellipse((130, 90, 480, 350), fill="white", outline="black", width=3)
            ink.text((306, 230), "光", font=japanese_font(94), anchor="mm", fill="black")
            ink.text((306, 145), "ひかる", font=japanese_font(28), anchor="mm", fill="black")
            trace = {}
            regions = detect_regions(page, "rtl", "ja", hybrid=True, trace=trace)
        self.assertEqual(len(regions), 1)
        region = regions[0]
        self.assertEqual(region["original"], "光")
        self.assertEqual(region["original_with_readings"], "光（ひかる）")
        self.assertEqual(region["furigana"][0]["relation"], "horizontal")
        self.assertEqual(len(region["glyph_boxes"]), 2)
        self.assertEqual([d["text"] for d in trace["detections"] if d["status"] == "annotation"], ["ひかる"])

        with Image.new("RGB", (520, 670), "#9f9f9f") as page:
            ink = ImageDraw.Draw(page)
            ink.ellipse((100, 45, 435, 620), fill="white", outline="black", width=3)
            for index, glyph in enumerate("黒田"):
                ink.text((247, 261 + index * 86), glyph, font=japanese_font(90), anchor="mm", fill="black")
            for index, glyph in enumerate("くろだ"):
                ink.text((328, 263 + index * 41), glyph, font=japanese_font(33), anchor="mm", fill="black")
            regions = detect_regions(page, "rtl", "ja")
        self.assertEqual(len(regions), 1)
        self.assertEqual(regions[0]["original_with_readings"], "黒田（くろだ）")
        self.assertEqual(regions[0]["furigana"][0]["relation"], "vertical")

    def test_ambiguous_furigana_stays_separate(self):
        from app.imaging import _Line, _with_furigana

        left = _Line((174, 155, 253, 235), [], "愛", .96, "ja", False)
        right = _Line((205, 155, 284, 235), [], "藍", .96, "ja", False)
        ruby = _Line((195, 121, 258, 146), [], "あい", .96, "ja", False)
        self.assertEqual(_with_furigana([left, right, ruby]), [left, right, ruby])
        self.assertFalse(left.ruby or right.ruby)

    def test_margin_adjusts_only_the_support_polygon(self):
        from app.imaging import _glyph_patch

        with Image.new("RGB", (140, 82), (150, 165, 180)) as page:
            draw = ImageDraw.Draw(page)
            draw.line((48, 32, 91, 52), fill="black", width=7)
            polygon = [[30, 20], [113, 20], [113, 65], [30, 65]]
            regular = _glyph_patch(page, (30, 20, 114, 66), polygon, artistic=True)
            expanded = _glyph_patch(page, (30, 20, 114, 66), polygon, artistic=True, mask_margin=2)
            narrowed = _glyph_patch(page, (30, 20, 114, 66), polygon, artistic=True, mask_margin=-1)
        regular_count = int(np.count_nonzero(np.asarray(regular[2])))
        self.assertGreater(int(np.count_nonzero(np.asarray(expanded[2]))), regular_count)
        self.assertLess(int(np.count_nonzero(np.asarray(narrowed[2]))), regular_count)
        left, top, _, _ = expanded[0]
        x0, y0, x1, y1 = expanded[2].getbbox()
        self.assertTrue(29 <= x0 + left < x1 + left <= 115 and 19 <= y0 + top < y1 + top <= 67)

    def test_ink_islands_on_pale_paper_preserve_a_stroke_crossing_the_ocr_polygon(self):
        from app.imaging import _isolated_ink_on_white

        pixels = np.full((120, 90, 3), 252, dtype=np.uint8)
        support = np.zeros(pixels.shape[:2], dtype=np.uint8)
        support[9:109, 15:75] = 255
        pixels[:, 18:19] = 20
        for y in (25, 48, 71, 94):
            pixels[y:y+8, 42:53] = 20
        cleaned, mask, tone = _isolated_ink_on_white(pixels, support, 3)
        self.assertEqual(tone, 252)
        self.assertTrue(np.all(cleaned[:, 18:19] == 20))
        self.assertTrue(np.all(cleaned[25:30, 42:52] == 252))
        self.assertFalse(np.any(mask[support == 0]))
        self.assertTrue(np.array_equal(cleaned[mask == 0], pixels[mask == 0]))

    def test_audit_checks_uncaptured_art_and_source_ink(self):
        with artistic_page() as page:
            regions = detect_regions(page, "rtl", "ja", hybrid=True)
            main = [r for r in regions if r["kind"] == "dialogue"]
            warnings = audit_page(page, page, main, trace={"source_language": "ja"})
            self.assertIn("unread_art", {item["code"] for item in warnings})

            edited = [r | {"translation": "No te vayas."} for r in main]
            warnings = audit_page(page, page, edited, trace={"source_language": "ja"})
            self.assertIn("source_ink", {item["code"] for item in warnings})

            diagnostics = {"detection": {"source_language": "ja"}, "render": [{"region_id": edited[0]["id"]}]}
            findings = audit_page(page, page, edited, trace=diagnostics)
            self.assertEqual([x["region_id"] for x in findings if x["code"] == "source_ink"], [edited[0]["id"]])
            diagnostics["render"].clear()
            self.assertNotIn("source_ink", {x["code"] for x in audit_page(page, page, edited, trace=diagnostics)})

    def test_audit_finds_a_missed_balloon_when_four_regions_exist(self):
        anchors = ((200, 150), (500, 150), (800, 150), (340, 440), (660, 440))
        with Image.new("RGB", (1000, 700), (150, 165, 180)) as page:
            draw = ImageDraw.Draw(page)
            font = ImageFont.load_default(28)
            for x, y in anchors:
                draw.ellipse((x - 110, y - 75, x + 110, y + 75), fill="white", outline="black", width=3)
                draw.text((x, y), "NEED HELP", font=font, fill="black", anchor="mm")
            regions = [{"box": [x - 72, y - 16, x + 72, y + 16]} for x, y in anchors[:-1]]
            findings = audit_page(page, page, regions)
        self.assertEqual([finding["code"] for finding in findings], ["unread_balloon"])
        x0, y0, x1, y1 = findings[0]["box"]
        self.assertTrue(x0 < 660 < x1 and y0 < 440 < y1)

    def test_collision_retry_uses_gaps_without_touching_neighboring_glyphs(self):
        with Image.new("RGB", (410, 310), "white") as page:
            draw = ImageDraw.Draw(page)
            top, bottom = [91, 45, 348, 86], [91, 218, 348, 260]
            target = [150, 128, 236, 177]
            ink = ImageFont.load_default(32)
            draw.text((219, 66), "PROTECTED FIRST", font=ink, fill="black", anchor="mm")
            draw.text((219, 237), "PROTECTED LAST", font=ink, fill="black", anchor="mm")
            draw.text((192, 152), "OLD", font=ink, fill="black", anchor="mm")
            existing = {"id": "protected", "box": [91, 44, 348, 260], "glyph_boxes": [top, bottom], "skip": True}
            new = {"id": "insert", "box": target, "glyph_boxes": [target], "translation": "VA",
                   "original": "OLD", "language": "en"}
            trace = {}
            composed, warnings = render_page(page, [existing, new], target_language="es", trace=trace)
            self.assertEqual(warnings, [])
            self.assertEqual([entry["region_id"] for entry in trace["render"]], ["insert"])
            self.assertNotEqual(composed.crop(target).tobytes(), page.crop(target).tobytes())
            for box in (top, bottom):
                self.assertEqual(composed.crop(box).tobytes(), page.crop(box).tobytes())

            for lock in ('manual', 'editorial_preserve', 'preserve_bounds'):
                with self.subTest(lock=lock):
                    output, warnings = render_page(page, [existing | {lock: True}, new], target_language="es")
                    self.assertTrue(any("se superpone" in message for message in warnings))
                    self.assertEqual(output.tobytes(), page.tobytes())

            existing["glyph_boxes"].append(target)
            output, warnings = render_page(page, [existing, new], target_language="es")
            self.assertTrue(any("se superpone" in message for message in warnings))
            self.assertEqual(output.tobytes(), page.tobytes())

    def test_art_ink_audit_measures_candidate_polarity(self):
        from app.imaging import _original_ink_remains

        with Image.new("L", (90, 80), 166) as page:
            draw = ImageDraw.Draw(page)
            draw.rectangle((15, 14, 75, 22), fill=248)
            draw.line((24, 50, 66, 60), fill=15, width=7)
            after = page.copy()
            ImageDraw.Draw(after).rectangle((15, 14, 75, 22), fill=166)
            box = (0, 0, 90, 80)
            self.assertTrue(_original_ink_remains(page, after, box, light_ink=False))
            self.assertFalse(_original_ink_remains(page, after, box, light_ink=True))

    def test_explicit_english_keeps_existing_pass_and_ocr(self):
        trace = {}
        with english_page() as page:
            without = detect_regions(page, "ltr", "en")
            with_hybrid = detect_regions(page, "ltr", "en", hybrid=True, trace=trace)
        self.assertEqual(without, with_hybrid)
        self.assertEqual(tuple(with_hybrid[0]["original"].splitlines()), ENGLISH_LINES)
        self.assertEqual([item["source"] for item in trace["passes"]], ["principal"])


if __name__ == "__main__":
    unittest.main()
