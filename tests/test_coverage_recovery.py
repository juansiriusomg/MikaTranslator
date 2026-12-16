from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.coverage_recovery import merge_recovered_regions, recover_missing_regions


def _detected(box, text, *, kind="dialogue", language="en", confidence=.96):
    left, top, right, bottom = box
    return {
        "id": "r0001", "box": list(box), "glyph_boxes": [list(box)],
        "polygons": [[[left, top], [right - 1, top], [right - 1, bottom - 1], [left, bottom - 1]]],
        "original": text, "raw_ocr": text, "language": language, "confidence": confidence,
        "kind": kind, "panel_id": "p0001", "vertical": False, "flags": [],
    }


def _locator(texts):
    readings = iter(texts)

    def read(image, direction, source, *, hybrid):
        assert not hybrid
        with image.convert("L") as gray:
            y, x = np.where(np.asarray(gray) <= 115)
        box = [max(1, int(x.min()) - 3), max(1, int(y.min()) - 3),
               min(image.width - 1, int(x.max()) + 4), min(image.height - 1, int(y.max()) + 4)]
        return [_detected(box, next(readings))]
    return read


def _art_guess(image, *_args, **_kwargs):
    return [_detected((image.width // 4, image.height // 3, image.width * 3 // 4, image.height * 2 // 3),
                      "HOLD STILL", kind="art_text")]


class CoverageRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.balloon = {"code": "unread_balloon", "box": [202, 126, 587, 302]}
        self.page = Image.new("RGB", (800, 500), "white")
        self.addCleanup(self.page.close)
        ImageDraw.Draw(self.page).text((400, 218), "OPEN THE GATE", fill="black",
                                      font=ImageFont.load_default(30), anchor="mm")

    def test_agreement_across_views_recovers_with_original_coordinates_and_unique_id(self):
        before = self.page.tobytes()
        checkpoint = Mock()
        permitted = [{"id": "recovered-0001", "box": [50, 320, 160, 360]}]
        with patch("app.coverage_recovery.imaging.detect_regions",
                   side_effect=_locator(["ＯＰＥＮ THE GATE.", "Open the gate"])) as ocr:
            recovered, attempts = recover_missing_regions(
                self.page, permitted, [self.balloon], reading_order="ltr", source_language="en",
                checkpoint=checkpoint,
            )

        self.assertEqual(ocr.call_count, 2)
        self.assertEqual(checkpoint.call_count, 2)
        self.assertEqual(self.page.tobytes(), before)
        self.assertEqual(len(recovered), 1, attempts)
        region, = recovered
        self.assertEqual(region["id"], "recovered-0002")
        self.assertEqual(region["ocr_recovery"]["corroborating_views"], 2)
        self.assertIsNone(region["panel_id"])
        self.assertNotIn("panel_box", region)
        self.assertEqual(region["box"], region["glyph_boxes"][0])
        left, top, right, bottom = region["box"]
        self.assertTrue(255 < left < 400 < right < 545)
        self.assertTrue(190 < top < 218 < bottom < 245)
        self.assertEqual(region["polygons"][0][0], [left, top])
        self.assertEqual(attempts[0]["reason"], "corroborated")
        self.assertEqual(attempts[0]["region_id"], region["id"])

    def test_recovery_uses_the_page_panel_instead_of_the_local_crop_frame(self):
        draw = ImageDraw.Draw(self.page)
        draw.rectangle((5, 32, 137, 449), outline="black", width=5)
        draw.rectangle((149, 32, 656, 449), outline="black", width=5)
        locate = _locator(["OPEN THE GATE"] * 2)
        def local_crop(*args, **kwargs):
            item, = locate(*args, **kwargs)
            return [item | {"panel_box": [1, 1, 50, 40]}]

        with patch("app.coverage_recovery.imaging.detect_regions", side_effect=local_crop):
            recovered, attempts = recover_missing_regions(
                self.page, [], [self.balloon], reading_order="ltr", source_language="en")
        self.assertEqual(len(recovered), 1, attempts)
        self.assertEqual(recovered[0]["panel_id"], "p0002")
        self.assertEqual(recovered[0]["panel_box"], [149, 32, 657, 450])

    def test_discards_agreement_when_ink_is_absent(self):
        with Image.new("RGB", self.page.size, "#b3b3b3") as blank:
            with patch("app.coverage_recovery.imaging.detect_regions", side_effect=_art_guess):
                recovered, attempts = recover_missing_regions(
                    blank, [], [{"code": "unread_art", "box": [205, 130, 587, 301]}],
                    reading_order="ltr", source_language="en",
                )
        self.assertEqual(recovered, [])
        self.assertEqual(attempts[0]["reason"], "ink_unverified")

    def test_preserves_known_text_even_when_two_views_agree(self):
        known = [{"id": "r0002", "glyph_boxes": [[300, 195, 480, 234]], "box": [300, 195, 480, 234]}]
        with patch("app.coverage_recovery.imaging.detect_regions", side_effect=_locator(["OPEN THE GATE"] * 2)):
            recovered, attempts = recover_missing_regions(
                self.page, known, [self.balloon], reading_order="ltr", source_language="en",
            )
        self.assertEqual(recovered, [])
        self.assertEqual(attempts[0]["reason"], "existing_overlap")

    def test_requires_stable_ocr_spelling(self):
        with patch("app.coverage_recovery.imaging.detect_regions",
                   side_effect=_locator(["OPEN THE GATE", "OPEN THE DATE"])):
            recovered, attempts = recover_missing_regions(
                self.page, [], [self.balloon], reading_order="ltr", source_language="en",
            )
        self.assertEqual(recovered, [])
        self.assertEqual(attempts[0]["reason"], "readings_disagree")

    def test_search_is_bounded_and_excludes_other_audit_codes(self):
        findings = [{"code": "source_ink", "box": [44, 35, 147, 123]}]
        findings += [{"code": "unread_art", "box": [20 + n * 150, 65, 124 + n * 150, 179]} for n in range(4)]
        with Image.new("RGB", self.page.size, "#b3b3b3") as blank:
            with patch("app.coverage_recovery.imaging.detect_regions", side_effect=_art_guess) as ocr:
                recovered, attempts = recover_missing_regions(
                    blank, [], findings, reading_order="ltr", source_language="en", limit=20,
                )
        self.assertEqual(recovered, [])
        self.assertEqual(len(attempts), 3)
        self.assertEqual(ocr.call_count, 6)
        self.assertTrue(all(attempt["code"] == "unread_art" for attempt in attempts))

    def test_checkpoint_cancellation_propagates_before_running_ocr(self):
        stopped = ValueError("Checkpoint cancelado")
        with patch("app.coverage_recovery.imaging.detect_regions") as ocr:
            with self.assertRaisesRegex(ValueError, "Checkpoint cancelado"):
                recover_missing_regions(self.page, [], [self.balloon], reading_order="ltr", source_language="en",
                                        checkpoint=Mock(side_effect=stopped))
        ocr.assert_not_called()

    def test_merged_regions_use_reading_order_and_keep_existing_order(self):
        right = _detected((415, 185, 541, 228), "Here", kind="dialogue")
        left = _detected((94, 185, 253, 224), "There") | {"id": "r0002"}
        middle = _detected((284, 182, 392, 227), "Wait") | {"id": "recovered-0001"}
        merged = merge_recovered_regions([right, left], [middle], self.page.size, "rtl")
        self.assertEqual([region["id"] for region in merged], ["r0001", "recovered-0001", "r0002"])
        self.assertIs(merged[0], right)
        self.assertIs(merged[-1], left)
