import re
import unittest
from unittest.mock import patch

import numpy as np

from app.balloon_wrap import _spanish_dictionary, spanish_breaks
from app.imaging import _ink_fits, _typeset_balloon


def balloon_space(width, height):
    y, x = np.ogrid[:height, :width]
    interior = ((y - height // 2) / (height / 2 - 9)) ** 2 + ((x - width // 2) / (width / 2 - 9)) ** 2 <= 1
    return ((11, 22, 11 + width, 22 + height), interior, 'dialogue', (width // 2, height // 2))


class SpanishLetteringTests(unittest.TestCase):
    def test_default_layout_remains_usable_when_dictionary_is_missing(self):
        text = 'Volveremos al amanecer.'
        space = balloon_space(200, 290)
        with patch('app.balloon_wrap._positions', return_value=()):
            layout = _typeset_balloon(text, space, {}, (1000, 1500), 'es')
        self.assertIsNotNone(layout)
        self.assertEqual(layout[0].replace('\n', ' '), text)
        self.assertTrue(_ink_fits(space, layout))

    def test_manual_size_and_position_never_call_the_dictionary(self):
        text = 'Volveremos al amanecer.'
        space = balloon_space(200, 290)
        with patch('app.balloon_wrap.spanish_breaks') as breaks:
            layout = _typeset_balloon(text, space, {'font_size': 20, 'offset_x': 2}, (1000, 1500), 'es')
        breaks.assert_not_called()
        self.assertEqual(layout[1].size, 20)
        self.assertTrue(_ink_fits(space, layout))

    @unittest.skipIf(_spanish_dictionary() is None, 'Pyphen is installed by the pinned project dependencies')
    def test_breaks_never_rewrite_the_text_or_divide_confirmed_names(self):
        phrase = '¡Compañera! Actualmente MAXIMILIANO leyó 12345678 sobre Andromedana.'
        pieces, limits, hyphens = spanish_breaks([phrase], {'andromedana'})
        self.assertEqual(''.join(pieces).strip(), phrase)
        self.assertEqual(limits, [len(pieces)] * len(pieces))
        self.assertIn(' ¡Compa', pieces)
        for untouched in (' MAXIMILIANO', ' 12345678', ' Andromedana.'):
            self.assertIn(untouched, pieces)
            self.assertNotIn(pieces.index(untouched) + 1, hyphens)

    @unittest.skipIf(_spanish_dictionary() is None, 'Pyphen is installed by the pinned project dependencies')
    def test_balloon_gains_font_size_for_both_sources_with_no_text_loss_or_overflow(self):
        text = 'Compañera, actualmente necesitamos recuperar la documentación.'
        space = balloon_space(145, 270)
        for source in ('ja', 'en'):
            with self.subTest(source=source):
                region = {'language': source, 'kind': 'dialogue'}
                with patch('app.balloon_wrap.spanish_breaks', return_value=None):
                    before = _typeset_balloon(text, space, region, (1000, 1500), 'es')
                after = _typeset_balloon(text, space, region, (1000, 1500), 'es')
                self.assertIsNotNone(after)
                self.assertGreaterEqual(after[1].size, before[1].size + 2)
                self.assertIn('-\n', after[0])
                self.assertNotRegex(after[0], re.compile(r'-\n[^\n]*-\n'))
                self.assertEqual(after[0].replace('-\n', '').replace('\n', ' '), text)
                self.assertTrue(_ink_fits(space, after))
