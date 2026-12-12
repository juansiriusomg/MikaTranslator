from __future__ import annotations

import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app import imaging


class SourceInkTests(unittest.TestCase):
    def setUp(self):
        self.font = ImageFont.load_default(38)

    def _page(self, text, kind="dialogue", background="white", color="black"):
        page = Image.new("RGB", (620, 360), background)
        self.addCleanup(page.close)
        draw = ImageDraw.Draw(page)
        draw.text((100, 130), text, font=self.font, fill=color)
        x0, y0, x1, y1 = draw.textbbox((100, 130), text, font=self.font)
        left, top, right, bottom = box = [x0 - 7, y0 - 7, x1 + 7, y1 + 7]
        polygon = [[left, top], [right - 1, top], [right - 1, bottom - 1], [left, bottom - 1]]
        region = {"id": "source", "box": box, "glyph_boxes": [box], "polygons": [polygon],
                  "kind": kind, "language": "en", "confidence": .98, "original": text, "translation": "VAMOS"}
        return page, region

    @staticmethod
    def _source_ink(page, output, region, text_box=(85, 179, 415, 224), *, composed=True):
        trace = {"detection": {"source_language": "en"}, "render": []}
        if composed:
            trace["render"].append({"region_id": region["id"], "text_box": text_box})
        return [item for item in imaging.audit_page(page, output, [region], trace=trace)
                if item["code"] == "source_ink"]

    def test_reports_dialogue_and_light_effect_when_old_glyphs_are_visible(self):
        for text, kind, background, color in (("OPEN THE GATE", "dialogue", "white", "black"),
                                                ("WHAM", "sfx", "#343434", "white")):
            with self.subTest(kind=kind):
                page, region = self._page(text, kind, background, color)
                with page.copy() as broken, Image.new("RGB", page.size, background) as clean:
                    for image in (broken, clean):
                        ImageDraw.Draw(image).text((100, 180), region["translation"], font=self.font, fill=color)
                    finding, = self._source_ink(page, broken, region)
                    self.assertEqual(finding["region_id"], region["id"])
                    self.assertEqual(finding["box"], region["box"])
                    self.assertEqual(self._source_ink(page, clean, region), [])
                    self.assertEqual(self._source_ink(page, broken, region, composed=False), [])
                    self.assertEqual(self._source_ink(page, broken, region, text_box=region["box"]), [])

    def test_short_japanese_sound_still_checks_for_original_ink(self):
        page, region = self._page("BAM", "sfx", "#343434", "white")
        region.update(language="ja", original="ドン", translation="¡PUM!")
        self.assertEqual(len(self._source_ink(page, page, region)), 1)
        with Image.new("RGB", page.size, "#343434") as cleaned:
            self.assertEqual(self._source_ink(page, cleaned, region), [])

    def test_rejects_shaped_drawing_and_unchanged_words(self):
        page, region = self._page("JAPAN", "art_text")
        draw = ImageDraw.Draw(page)
        box = region["box"]
        draw.rectangle(box, fill="white")
        draw.line([(box[0] + 4, box[3] - 4), (box[0] + 35, box[1] + 5),
                   (box[0] + 65, box[3] - 4), (box[0] + 95, box[1] + 5)],
                  fill="black", width=5)
        self.assertEqual(self._source_ink(page, page, region), [])
        real_page, text = self._page("OPEN THE GATE")
        self.assertEqual(self._source_ink(real_page, real_page, text | {"translation": "Open the gate!"}), [])

    def test_render_records_verified_residual_and_retries_one_local_mask(self):
        page, region = self._page("OPEN THE GATE")
        region.update(translation="YA", font_size=20)
        extent, pixels, _ = imaging._glyph_crop(page, tuple(region["box"]), region["polygons"][0], 6)
        mask = np.zeros(pixels.shape[:2], dtype=np.uint8)
        mask[:, :pixels.shape[1] // 3] = 255
        pixels[mask != 0] = 255
        before, after = {}, {}
        with Image.fromarray(pixels) as partial, Image.fromarray(mask) as first_mask:
            with patch("app.imaging._glyph_patch", return_value=(extent, partial, first_mask, 255)):
                old_image, _ = imaging.render_page(page, [region], target_language="es", trace=before)
                new_image, _ = imaging.render_page(page, [region], target_language="es", trace=after,
                                                   automatic_repair=True)
        with old_image, new_image:
            self.assertTrue(any(item["code"] == "source_ink"
                                for item in imaging.audit_page(page, old_image, [region], trace=before)))
            self.assertFalse(any(item["code"] == "source_ink"
                                 for item in imaging.audit_page(page, new_image, [region], trace=after)))
        trial, = [step for step in after["composition"][0]["attempts"] if step["stage"] == "residual"]
        self.assertEqual((trial["code"], trial["reason"]), ("source_ink", "accepted"))
        self.assertTrue(after["render"][0]["recovered"])
        self.assertGreater(trial["before"], trial["after"])
        self.assertEqual(before["render"][0]["text_box"], after["render"][0]["text_box"])

    def test_retry_never_replaces_existing_cleaning_or_protected_pixels(self):
        page, region = self._page("OPEN THE GATE")
        box, polygon = tuple(region["box"]), region["polygons"][0]
        extent, original, _ = imaging._glyph_crop(page, box, polygon, 6)
        cut = original.shape[1] // 3
        mask = np.zeros(original.shape[:2], dtype=np.uint8)
        mask[:, :cut] = 255
        cleaned = original.copy()
        cleaned[mask != 0] = 255
        with Image.fromarray(cleaned) as partial, Image.fromarray(mask) as first_mask:
            initial = extent, partial, first_mask, 255
            under_test = {"vertical": False, "artistic": False}
            blocked = {}
            obstacle = (extent[0] + cut, box[1], box[2], box[3])
            rejected = imaging._retry_source_ink(page, box, polygon, initial, None, [obstacle],
                                                 detail=blocked, **under_test)
            self.assertIs(rejected, initial)
            self.assertEqual(blocked["reason"], "protected_region")

            attempt = {}
            result = imaging._retry_source_ink(page, box, polygon, initial, None, [], detail=attempt, **under_test)
            recovered_box, repaired, final_mask, _ = result
            with repaired, final_mask:
                self.assertEqual(recovered_box, extent)
                self.assertEqual(attempt["reason"], "accepted")
                self.assertGreater(attempt["before"], 0)
                self.assertLessEqual(attempt["after"], .45 * attempt["before"])
                self.assertTrue(np.array_equal(np.asarray(repaired)[mask != 0], cleaned[mask != 0]))
                with page.copy() as output:
                    output.paste(repaired, extent[:2], final_mask)
                    self.assertEqual(self._source_ink(page, output, region), [])


if __name__ == "__main__":
    unittest.main()
