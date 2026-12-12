from __future__ import annotations

import unittest

from PIL import Image, ImageDraw, ImageFont

from app.imaging import audit_page


class LatinArtCoverageTests(unittest.TestCase):
    @staticmethod
    def _art(page, output, regions, language):
        findings = audit_page(page, output, regions, trace={"detection": {"source_language": language}})
        return [finding["box"] for finding in findings if finding["code"] == "unread_art"]

    def test_unseen_word_is_proposed_once_with_room_for_local_ocr(self):
        for paper, ink, source in (("#343434", "white", "en"), ("white", "#222222", "auto")):
            with self.subTest(source=source), Image.new("RGB", (610, 310), paper) as page:
                font = ImageFont.load_default(38)
                draw = ImageDraw.Draw(page)
                draw.text((55, 118), "CRASH", font=font, fill=ink)
                left, top, right, bottom = draw.textbbox((55, 118), "CRASH", font=font)
                box, = self._art(page, page, [], source)
                self.assertTrue(box[0] < left < right < box[2] and box[1] < top < bottom < box[3])
                self.assertEqual(self._art(page, page, [{"box": box, "language": "en"}], source), [])
                with Image.new("RGB", page.size, paper) as blank:
                    self.assertEqual(self._art(page, blank, [], source), [])

    def test_repeated_icons_do_not_trigger_english_ocr(self):
        with Image.new("RGB", (610, 310), "#343434") as page:
            draw = ImageDraw.Draw(page)
            for left in range(50, 260, 35):
                draw.ellipse((left, 118, left + 26, 144), outline="white", width=4)
            self.assertEqual(self._art(page, page, [], "en"), [])
