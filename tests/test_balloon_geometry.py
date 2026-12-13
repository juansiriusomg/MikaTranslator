"""Pixel-level regression tests for compositing without OCR or restoration models."""
import copy
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from app import imaging
from app.balloon_geometry import minimum_font, optical_centers, plan_groups, trim_spurs
from app.balloon_wrap import _spanish_dictionary, spanish_breaks
from tests.quality_balloon_layout import assess, examples
from tests.quality_balloon_masks import usable_mask
from tests.test_balloon_wrap import balloon_space


def case(name):
    return next(sample for sample in examples() if sample[0] == name)


class BalloonGeometryTests(unittest.TestCase):
    def test_writable_masks_leave_borders_art_symbols_and_neighboring_pixels_intact(self):
        for name, _, page, _, allowed, regions in examples():
            with self.subTest(shape=name):
                interior = usable_mask(page, regions, imaging._text_enclosures(np.asarray(page.convert('L'))))
                self.assertGreater(np.count_nonzero(interior), .50 * np.count_nonzero(allowed))
                self.assertFalse((interior & ~allowed).any())

    def test_spurs_remove_tails_without_removing_the_body(self):
        shape = np.zeros((180,250), dtype=np.uint8)
        cv2.circle(shape,(80,80),65,1,-1)
        cv2.line(shape,(80,80),(235,95),1,12)
        distance = cv2.distanceTransform(shape,cv2.DIST_L2,3)
        free = trim_spurs(distance >= 4, distance)
        self.assertTrue(free[80,80])
        self.assertFalse(free[:,170:].any())

    def test_bright_decorations_are_not_mistaken_for_white_paper(self):
        _, _, page, _, _, regions = case('oval')
        page.paste((255,255,0),(125,110,230,115))
        interior = usable_mask(page, regions, imaging._text_enclosures(np.asarray(page.convert('L'))))
        self.assertFalse(interior[110:115,125:230].any())
        self.assertTrue(interior[125,175])

    @unittest.skipIf(_spanish_dictionary() is None,'Pyphen required for optional layout variants')
    def test_synthetic_dialogues_keep_text_artwork_and_legibility(self):
        for name, _, page, blank, allowed, regions in examples():
            with self.subTest(shape=name):
                original = copy.deepcopy(regions)
                _, result = assess(imaging, page, blank, allowed, regions)
                self.assertEqual(original, regions)
                for metric in ('placed','intact','legible'):
                    self.assertEqual(result[metric],len(regions),result)
                for metric in ('overflow','collisions','protected_changed','symbol_changed','residual_pixels'):
                    self.assertEqual(result[metric],0,result)
                if name == 'symbol':
                    self.assertGreater(result['symbol_pixels'],100)
                if name == 'twin':
                    self.assertEqual(result['strategies'], ['lobe','lobe'])
                if name == 'upper':
                    self.assertGreater(result['hyphens'],0)

    def test_joint_reallocation_recovers_a_tight_speaker_without_overlapping(self):
        box = (0,0,200,110)
        full = np.ones((110,200),bool)
        spaces = {i: (box,full,'dialogue',(100,55)) for i in (0,1)}
        regions = [{'box': [x,40,x+20,60], 'translation':'Una frase larga'} for x in (40,140)]
        def fit(index, space):
            width = int(space[1][50].sum())
            return None if width < (102 if index == 0 else 80) else ('ok', SimpleNamespace(size=24))

        layouts = plan_groups(spaces, regions, fit)
        self.assertTrue(all(layouts.values()))
        self.assertFalse((spaces[0][1] & spaces[1][1]).any())
        self.assertTrue(spaces[0][1][50,50] and spaces[1][1][50,150])
        self.assertTrue(full.all())

    def test_intersecting_rectangles_are_not_necessarily_intersecting_ink(self):
        bounds = (10,30,30,50)
        a, b = Image.new('L',(20,20)), Image.new('L',(20,20))
        a.putpixel((4,5),255)
        b.putpixel((5,5),255)
        self.assertFalse(imaging._mask_collision((bounds,a),(bounds,b)))
        b.putpixel((4,5),1)
        self.assertTrue(imaging._mask_collision((bounds,a),(bounds,b)))
        original = (bounds,np.ones((20,20),bool),'dialogue',(10,10))
        free = imaging._free_of_ink(original,[(bounds,a)])[1]
        self.assertFalse(free[5,4])
        self.assertEqual(free.sum(),399)
        self.assertTrue(original[1].all())

    @unittest.skipIf(_spanish_dictionary() is None,'Pyphen required')
    def test_uppercase_names_punctuation_and_reflow(self):
        text = '¡EXTRAORDINARIO DESCUBRIMIENTO!'
        phrase = text + ' ¿MAXIMILIANO?'
        pieces, _, _ = spanish_breaks([phrase],['«Maximiliano» Gómez'],uppercase=True)
        self.assertEqual(''.join(pieces).strip(),phrase)
        self.assertIn(' ¿MAXIMILIANO?',pieces)
        space = balloon_space(120,380)
        self.assertGreater(len(optical_centers(space[1],space[3])),9)
        obstacle = (5,10,140,210)
        layout = imaging._reflow_balloon(text, space, {'language':'ja'}, (1000,1500), 'es', [obstacle])
        self.assertIsNotNone(layout)
        self.assertIn('-\n',layout[0])
        self.assertEqual(layout[0].replace('-\n','').replace('\n',' '),text)
        self.assertTrue(imaging._ink_fits(space,layout))
        self.assertFalse(imaging._mask_reaches_box(layout[5], imaging._lettering_mask(None,layout), obstacle))

    def test_manual_translation_never_repositions_or_hyphenates_automatically(self):
        space = balloon_space(220,310)
        region = {'manual_translation': True,'font_size': 20,'offset_x': 3,'offset_y': 6}
        with patch('app.imaging.optical_centers') as points, patch('app.balloon_wrap.spanish_breaks') as breaks:
            layout = imaging._typeset_balloon('Volveremos mañana.',space,region,(900,1300),'es')
        points.assert_not_called()
        breaks.assert_not_called()
        self.assertEqual(layout[1].size,20)
        x,y,r,b = layout[5]
        self.assertLessEqual(abs((x+r)/2 - (space[0][0]+space[3][0]+3)),1)
        self.assertLessEqual(abs((y+b)/2 - (space[0][1]+space[3][1]+6)),1)

    def test_oversized_copy_requests_a_concise_pass_and_keeps_all_source_pixels(self):
        _, _, page, _, _, regions = case('upper')
        regions[0]['translation'] = 'EXTRAORDINARIO '*40
        trace = {}
        output, _ = imaging.render_page(page,regions,target_language='es',automatic_repair=True, trace=trace)
        self.assertEqual(output.tobytes(),page.tobytes())
        self.assertEqual(trace['render'],[])
        self.assertTrue(trace['composition'][0]['request_concise'])

    def test_incomplete_candidates_are_never_published(self):
        _, _, page, _, _, regions = case('oval')
        trace = {}
        with patch('app.imaging._typeset_balloon',return_value=('¿Qué?',)):
            output, _ = imaging.render_page(page,regions,target_language='es',automatic_repair=True,trace=trace)
        self.assertEqual(trace['composition'][0]['reason'],'truncated')
        self.assertEqual(output.tobytes(),page.tobytes())

    def test_reference_depends_on_page_panel_source_and_style(self):
        bounds = (20,20,350,500)
        size = (2000,3000)
        reference = minimum_font({},size,bounds)
        self.assertGreater(reference,minimum_font({},(1000,1500),bounds))
        self.assertGreater(reference,minimum_font({'panel_box':[0,0,500,800]},size,bounds))
        self.assertLess(reference,minimum_font({'glyph_boxes':[[100,100,180,200]]},size,bounds))
        self.assertLess(reference,minimum_font({'editorial':{'style':'shout'}},size,bounds))
