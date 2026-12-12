from __future__ import annotations

import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app import imaging
from app.glyph_segmentation import highlighted_ink


class HighlightedInkTests(unittest.TestCase):
    def setUp(self):
        self.page = Image.new('RGB', (480, 190), 'white')
        self.addCleanup(self.page.close)
        self.draw = ImageDraw.Draw(self.page)
        self.font = ImageFont.load_default(27)
        self.draw.rounded_rectangle((15, 10, 465, 180), radius=35, width=4, outline='black')
        self.box = (87, 85, 393, 139)
        self.polygon = [[87, 85], [392, 85], [392, 138], [87, 138]]
        self.band = (98, 91, 382, 132)
        self.draw.rectangle(self.band, fill='#c9c9c9')

    def _candidate(self):
        _, pixels, support = imaging._glyph_crop(self.page, self.box, self.polygon, 6)
        return highlighted_ink(pixels, support)

    def test_only_highlight_and_letters_are_removed(self):
        self.draw.text((118, 97), 'THE NEXT TEST', font=self.font, fill='black')
        self.draw.line((74, 78, 414, 78), fill='black', width=2)
        detail = {}
        repair = imaging._glyph_patch(self.page, self.box, self.polygon, automatic=True,
                                      white_islands=True, detail=detail)
        self.assertEqual(detail.get('method'), 'highlighted_line')
        extent, clean, mask, _ = repair
        with clean, mask, self.page.copy() as output:
            output.paste(clean, extent[:2], mask)
            self.draw.rectangle(self.band, fill='white')
            self.assertTrue(np.array_equal(np.asarray(output), np.asarray(self.page)))

    def test_undecorated_band_or_crossing_illustration_is_protected(self):
        self.assertIsNone(self._candidate())
        self.draw.text((118, 97), 'THE NEXT TEST', font=self.font, fill='black')
        for shade in ('#999999', 'black'):
            with self.subTest(shade=shade):
                self.draw.line((350, 62, 358, 155), fill=shade, width=3)
                self.assertIsNone(self._candidate())

    def test_colored_shape_is_not_a_gray_highlight(self):
        self.draw.rectangle(self.band, fill='#dcc8ac')
        self.draw.text((118, 97), 'THE NEXT TEST', font=self.font, fill='black')
        self.assertIsNone(self._candidate())

    def test_descender_grazing_top_row_of_highlight_is_preserved(self):
        self.draw.text((118, 97), 'THE NEXT TEST', font=self.font, fill='black')
        self.draw.rectangle((246, 74, 250, 91), fill='#797979')
        extent, pixels, support = imaging._glyph_crop(self.page, self.box, self.polygon, 6)
        result = highlighted_ink(pixels, support)
        self.assertIsNotNone(result)
        cleaned, mask, _ = result
        top = self.band[1] - extent[1]
        self.assertFalse(mask[top, 246 - extent[0]:251 - extent[0]].any())
        self.assertTrue(np.array_equal(cleaned[:top], pixels[:top]))
        self.assertTrue(mask[top + 4].any())

    def test_neighboring_stripe_does_not_erase_the_next_line(self):
        self.draw.text((90, 60), 'Another day begins', font=self.font, fill='black')
        self.draw.text((118, 97), 'THE NEXT TEST', font=self.font, fill='black')
        box = (78, 52, 408, 101)
        polygon = [[78, 52], [407, 52], [407, 100], [78, 100]]
        extent, array, support = imaging._glyph_crop(self.page, box, polygon, 6)
        result = highlighted_ink(array, support)
        self.assertIsNotNone(result)
        _, mask, _ = result
        # The descender of the first line barely touches the gray row at y=91.
        stripe = 91 - extent[1]
        self.assertFalse(np.any(mask[stripe + 1:]))
        self.assertFalse(np.any(mask[stripe, array[stripe, :, 0] == 201]))
        self.assertTrue(np.any(mask[:91 - extent[1]]))
