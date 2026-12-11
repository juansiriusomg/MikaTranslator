from __future__ import annotations

import unittest

import cv2
import numpy as np
from PIL import Image, ImageDraw

from app.imaging import _glyph_crop
from app.outlined_ink import outlined_ink, periodic_fill
from tests.composition_fixtures import composition_cases


class OutlinedInkTests(unittest.TestCase):
    def test_dual_polarity_covers_each_fragment_and_restores_periodic_colour(self):
        examined = 0
        selected = {"inclined_outlined_white", "fragmented_outlined_black"}
        for case in composition_cases():
            with case.clean, case.source:
                if case.name not in selected:
                    continue
                for region in case.regions:
                    for box, polygon in zip(region["glyph_boxes"], region["polygons"]):
                        with self.subTest(case=case.name, box=box):
                            padding = min(52, max(22, min(box[2] - box[0], box[3] - box[1])))
                            bounds, source, support = _glyph_crop(case.source, box, polygon, padding)
                            self._verify_segment(case, bounds, source, support)
                            examined += 1
        self.assertEqual(examined, 5)

    def _verify_segment(self, case, bounds, source, support):
        left, top, right, bottom = bounds
        patch = (slice(top, bottom), slice(left, right))
        truth = np.asarray(case.clean)[patch]
        contrast = source.astype(np.int16).mean(axis=2) - truth.mean(axis=2)
        expected = case.ink[patch] & (support != 0)
        mask, _ = outlined_ink(source, support)
        selected = mask != 0
        for polarity in (contrast > 16, contrast < -16):
            ink = expected & polarity
            self.assertTrue(ink.any())
            self.assertGreaterEqual(np.mean(selected[ink]), .98)
        self.assertGreaterEqual(np.mean(selected[expected]), .99)
        self.assertFalse(np.any(selected & (support == 0)))
        self.assertFalse(np.any(selected & case.protected[patch]))

        repaired = periodic_fill(source, mask, support)

        self.assertIsNotNone(repaired)
        self.assertTrue(np.array_equal(repaired[~selected], source[~selected]))
        self.assertTrue(np.array_equal(repaired[selected], truth[selected]))

    def test_abstains_for_parallel_lines_that_cross_support(self):
        with Image.new("RGB", (160, 120), (146, 146, 146)) as picture:
            draw = ImageDraw.Draw(picture)
            draw.line((11, 55, 150, 55), fill="black", width=4)
            draw.line((11, 59, 150, 59), fill="white", width=4)
            support = np.zeros((120, 160), dtype=np.uint8)
            support[33:83, 35:135] = 255
            self.assertIsNone(outlined_ink(np.asarray(picture), support))

    def test_abstains_on_smooth_and_unique_backgrounds(self):
        y, x = np.indices((132, 172))
        gradient = (58 + .45 * x + .21 * y).astype(np.uint8)
        noise = np.random.default_rng(3202).integers(35, 219, gradient.shape, dtype=np.uint8)
        support = np.zeros_like(gradient)
        support[41:91, 40:121] = 255
        mask = np.zeros_like(support)
        mask[55:82, 52:96] = 255
        for background in (gradient, noise):
            rgb = cv2.cvtColor(background, cv2.COLOR_GRAY2RGB)
            rgb[mask != 0] = 0
            self.assertIsNone(periodic_fill(rgb, mask, support))

    def test_periodic_repair_rejects_masks_outside_authorized_support(self):
        source = np.full((40, 50, 3), 120, dtype=np.uint8)
        support = np.zeros(source.shape[:2], dtype=np.uint8)
        mask = np.zeros_like(support)
        mask[16:22, 24:28] = 255
        self.assertIsNone(periodic_fill(source, mask, support))
