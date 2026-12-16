"""Lightweight editorial regressions on generated text and drawn pictographs."""
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.art_lettering import layout_effect
from app.editorial_style import (CATEGORIES, PRIORITIES, STYLES, _FILES, _FONTS, apply_editorial,
                                 mark_repeated_strokes, prepare_lettering)
from app.expressive_symbols import relocate_symbol, split_symbols
from app.imaging import _font, _font_covers, render_page


def decision(original, kind='art_text', **extra):
    item = dict(original=original, kind=kind, **extra)
    apply_editorial([item], {})
    return item['editorial']


class EditorialTests(unittest.TestCase):
    def test_source_and_role_are_distinct_from_location(self):
        examples = {
            'dialogue': ('Wait', 'dialogue'), 'thought': ('[thinking] Why?', 'unknown'),
            'narration': ('Everything changed that day.', 'sfx'), 'title': ('第十二話', 'art_text'),
            'sign': ('立入禁止', 'unknown'), 'note': ('Note: Monday', 'art_text'), 'vocal': ('Sigh…', 'art_text'),
            'sfx': ('BANG!', 'art_text'), 'motion': ('Walk', 'motion'), 'sensation': ('ドキドキ', 'art_text'),
            'emphasis': ('NOW', 'emphasis'), 'decorative': ('ABC', 'decorative'), 'symbol': ('☆…⁈', 'art_text'),
            'credit': ('Art by Someone', 'art_text'), 'signature': ('@someone', 'art_text'),
            'non_text': ('', 'non_text'), 'uncertain': ('X', 'art_text'),
        }
        self.assertEqual(set(examples), set(CATEGORIES))
        for expected, (source, kind) in examples.items():
            with self.subTest(expected):
                result = decision(source, kind, manual=kind == 'non_text')
                self.assertEqual(result['category'], expected)
                self.assertIn(result['priority'], PRIORITIES)
                self.assertTrue(result['reason'])
        self.assertEqual(decision('Open your eyes now!')['category'], 'narration')
        self.assertEqual(decision('EXIT', 'dialogue')['category'], 'dialogue')
        self.assertEqual(decision('ZZ', 'art_text')['action'], 'verify')
        self.assertEqual(decision('BOOM!', 'dialogue')['priority'], 'required')

    def test_profiles_keep_detection_and_explicit_edits(self):
        items = [
            dict(original='Art by A', kind='art_text'),
            dict(original='drip', kind='art_text', background='complex'),
            dict(original='drip', kind='art_text', background='complex'),
            dict(original='!', kind='unknown'),
            dict(original='Exit', kind='sign'),
            dict(original='Art by B', kind='art_text', translation='Arte de B', manual_translation=True),
            dict(original='STOP', kind='dialogue', skip=True),
        ]
        initial = deepcopy(items)
        for profile, expected in (('natural', [True, False, True, True, False, False, True]),
                                  ('exhaustive', [False, False, False, True, False, False, True])):
            apply_editorial(items, {'editorial_profile': profile})
            self.assertEqual([item['editorial_preserve'] for item in items], expected)
            self.assertEqual([{k: v for k, v in item.items() if not k.startswith('editorial')}
                              for item in items], initial)
        items[1]['skip'] = True
        apply_editorial(items, {}, glossary={'Art by A': 'Arte de A'})
        self.assertFalse(items[0]['editorial_preserve'])
        self.assertFalse(items[2]['editorial_preserve'])

    def test_emphasis_and_decoration_require_evidence_without_suppressing_prose(self):
        for original in ('[decorative] Bloom', '装飾文字：花'):
            row = dict(original=original, kind='art_text')
            apply_editorial([row], {})
            self.assertEqual(row['editorial']['category'], 'decorative')
            self.assertTrue(row['editorial_preserve'])
            apply_editorial([row], {'editorial_profile': 'exhaustive'})
            self.assertFalse(row['editorial_preserve'])
            for kind in ('dialogue', 'thought', 'narration', 'sign', 'title'):
                self.assertEqual(decision(original, kind)['priority'], 'required')
        for original in ('[decorative] EXIT', '飾り文字：第十五話', '[decorative] We have to leave.'):
            self.assertEqual(decision(original)['priority'], 'required')
        for original in ('[emphasis] NOW', '強調：今'):
            self.assertEqual(decision(original)['category'], 'emphasis')
            self.assertEqual(decision(original, 'dialogue')['priority'], 'required')
        style = {'fragments': [[3, 4, 20, 28], [24, 4, 48, 28]], 'rotation': 8}
        marked = decision('NOW!!', confidence=.96, detected_style=style)
        self.assertEqual((marked['category'], marked['action']), ('emphasis', 'translate'))
        self.assertEqual(decision('NOW!!', confidence=.96)['category'], 'uncertain')
        self.assertEqual(decision('NOW', confidence=.96, detected_style=style)['category'], 'uncertain')
        self.assertEqual(decision('NOW!!', confidence=.45, detected_style=style)['category'], 'uncertain')
        self.assertEqual(decision('BOOM!!', confidence=.96, detected_style=style)['category'], 'sfx')

    def test_director_cannot_supply_geometry_paths_or_unsupported_meaning(self):
        for directive in ({'family': '../../file'}, {'skip': True}, {'curve': 31}, {'rotation': float('nan')},
                          {'weight': True}, {'category': 'decorative'}, {'style': 'shout', 'evidence': '!'},
                          {'evidence': 'not there'}, {'intensity': []}, {'outline': 1}):
            with self.subTest(directive):
                item = decision('We crossed the river!', visual_directive={'evidence': 'river', **directive})
                self.assertNotIn('recommendation', item)
                self.assertEqual(item['priority'], 'required')
        self.assertEqual(decision('We crossed the river!', visual_directive={
            'evidence': 'river', 'category': 'motion'})['priority'], 'required')

    def test_valid_directive_is_bounded_and_disposable(self):
        region = dict(original='BANG!', translation='¡PAM!', kind='art_text', language='en',
                      visual_directive=dict(evidence='BANG', family='kalam', intensity='high',
                                            rotation=-21, curve=18, contrast='high', style='impact'))
        apply_editorial([region], {})
        before = deepcopy(region)
        layer = prepare_lettering(Image.new('RGB', (80, 80)), region)
        self.assertEqual(region, before)
        self.assertEqual(layer['kind'], 'sfx')
        self.assertEqual(Path(layer['editorial_font']).name, 'Kalam-Regular.ttf')
        self.assertTrue(layer['outline'] and layer['bold'])
        layout = layout_effect(layer['translation'], (10, 10, 200, 110), layer,
                               lambda s: _font(s, layer['editorial_font']))
        self.assertEqual((layout.curve, layout.rotation), (18, -21))
        self.assertIsNotNone(layout.outline)
        region['manual'] = True
        region['font_path'] = 'manual.ttf'
        apply_editorial([region], {})
        self.assertNotIn('recommendation', region['editorial'])
        self.assertEqual(prepare_lettering(Image.new('RGB', (80, 80)), region), region)

    def test_font_coverage_licenses_and_style_selection(self):
        for family, filename in _FILES.items():
            font = _font(24, str(_FONTS / filename))
            self.assertTrue(_font_covers(font, 'áéíóúüñÁÉÍÓÚÜÑ¿¡…—«»'), family)
            name = filename.partition('-')[0]
            license_file = 'OFL.txt' if name == 'ComicNeue' else f'OFL-{name}.txt'
            self.assertIn('SIL OPEN FONT LICENSE', (_FONTS / license_file).read_text(encoding='utf8').upper())
        for raw, expected in (('WAIT', 'dialogue'), ('Wait!!', 'shout'), ('Why!?', 'surprise'),
                              ('[whisper] Wait', 'whisper'), ('[trembling] Wait', 'tremble'),
                              ('[exhausted] Wait', 'fatigue'), ('[thinking] Wait', 'thought')):
            self.assertEqual(decision(raw, 'dialogue')['style'], expected)
        for key, style in STYLES.items():
            region = dict(original='Test', translation='¡Señal!', kind='sfx', language='en',
                          editorial={'category': 'sfx', 'style': key})
            layer = prepare_lettering(Image.new('RGB', (40, 40)), region)
            self.assertEqual(Path(layer['editorial_font']).name, _FILES[style.family])
            layout = layout_effect(layer['translation'], (0, 0, 236, 112), layer,
                                   lambda s: _font(s, layer['editorial_font']))
            self.assertIsNotNone(layout, key)
            self.assertTrue(layout.ink.getbbox(), key)

    def test_work_palette_validates_known_fonts_and_unavailable_glyphs(self):
        item = dict(original='Welcome.', translation='Hola.', kind='dialogue', language='en')
        apply_editorial([item], {'style_families': {'dialogue': 'noto'}})
        page = Image.new('RGB', (80, 80))
        self.assertTrue(prepare_lettering(page, item)['editorial_font'].endswith('NotoSans-Variable.ttf'))
        apply_editorial([item], {'style_families': {'dialogue': 'invalid'}})
        self.assertTrue(prepare_lettering(page, item)['editorial_font'].endswith('ComicNeue-Bold.ttf'))
        item['translation'] = '挨拶'
        self.assertNotIn('editorial_font', prepare_lettering(page, item))


class RepeatedStrokeTests(unittest.TestCase):
    @staticmethod
    def sample(count=5, glyph=None):
        page = Image.new('RGB', (360, 100), 'white')
        draw = ImageDraw.Draw(page)
        rows = []
        for i in range(count):
            x = 12 + 48*i
            box = [x, 30, x+32, 62]
            if glyph:
                draw.text((x+16, 46), glyph, anchor='mm', fill='black',
                          font=ImageFont.truetype(str(_FONTS / _FILES['comic']), 32))
            else:
                draw.line((x+2, 59, x+29, 32), fill='black', width=4)
            rows.append(dict(id=f'r{i}', original=glyph or '一', kind='unknown', panel_id='a',
                             confidence=.68, box=box, glyph_boxes=[box.copy()]))
        return page, rows

    def test_oblique_run_preserves_the_illustration_and_ocr_evidence(self):
        page, rows = self.sample(count=7)
        before = deepcopy(rows)
        self.assertCountEqual(mark_repeated_strokes(page, rows), [r['id'] for r in rows])
        self.assertEqual(mark_repeated_strokes(page, rows), [])
        self.assertEqual([{k: v for k, v in row.items() if k != 'graphic_pattern'} for row in rows], before)
        for profile in ('natural', 'exhaustive'):
            apply_editorial(rows, {'editorial_profile': profile})
            for row in rows:
                self.assertIn(row['id'], row['graphic_pattern']['group'])
                self.assertEqual(row['editorial']['category'], 'non_text')
                self.assertTrue(row['editorial_preserve'])
        rows[0]['original'] = '一緒に行こう'
        rows[1]['box'][0] += 1
        rows[2]['manual_translation'] = True
        apply_editorial(rows, {})
        self.assertFalse(any(r['editorial_preserve'] for r in rows[:3]))

    def test_dialogue_manual_edits_and_other_panels_break_the_run(self):
        for change in (dict(kind='dialogue'), dict(kind='sign'), dict(manual=True),
                       dict(manual_translation=True, translation='Uno'), dict(confidence=.98),
                       dict(vertical=True), dict(original='12'), dict(panel_id='b')):
            with self.subTest(change=change):
                page, rows = self.sample()
                rows[2].update(change)
                before = deepcopy(rows)
                self.assertEqual(mark_repeated_strokes(page, rows), [])
                self.assertEqual(rows, before)

    def test_unrelated_ink_or_irregular_spacing_breaks_the_run(self):
        page, rows = self.sample()
        x, y, right, bottom = rows[2]['box']
        page.paste(page.crop((x, y, right, bottom)).transpose(Image.Transpose.FLIP_LEFT_RIGHT), (x, y))
        self.assertEqual(mark_repeated_strokes(page, rows), [])
        page, rows = self.sample()
        tile = page.crop((x, y, right, bottom))
        page.paste('white', (x, y, right, bottom))
        page.paste(tile, (x+10, y))
        rows[2]['box'] = [x+10, y, right+10, bottom]
        self.assertEqual(mark_repeated_strokes(page, rows), [])

    def test_repeated_glyphs_and_isolated_slashes_are_not_background(self):
        for glyph in ('1', 'I', '-', '!'):
            with self.subTest(glyph=glyph):
                page, rows = self.sample(glyph=glyph)
                self.assertEqual(mark_repeated_strokes(page, rows), [])
        page, rows = self.sample(count=1)
        rows[0]['original'] = '/'
        self.assertEqual(mark_repeated_strokes(page, rows), [])


_HEART = [(0, 5), (2, 2), (6, 0), (9, 1), (12, 4), (15, 1), (18, 0), (22, 2),
          (24, 5), (24, 9), (22, 13), (12, 23), (2, 13), (0, 9)]


def sample_balloon(x=296, translation='Hola'):
    page = Image.new('RGB', (600, 550), 'white')
    draw = ImageDraw.Draw(page)
    draw.ellipse([208, 230, 392, 320], fill='white', outline='black', width=3)
    draw.text((222, 253), 'HEY', font=ImageFont.truetype(str(_FONTS / _FILES['comic']), 34), fill='black')
    draw.polygon([(x+a, 268+b) for a, b in _HEART], fill='#a40f2f')
    region = {'id': 'a', 'box': [212, 248, x+30, 308], 'original': 'HEY♥', 'translation': translation,
              'kind': 'dialogue', 'language': 'en', 'confidence': .98}
    apply_editorial([region], {})
    return page, region


class SymbolTests(unittest.TestCase):
    def test_heart_is_upright_at_both_line_ends_and_in_vertical_japanese(self):
        for vertical in (True, False):
            for leading in (True, False):
                with self.subTest(vertical=vertical, leading=leading):
                    page = Image.new('RGB', (160, 160), 'white')
                    draw = ImageDraw.Draw(page)
                    x, y = ((17, 13 if leading else 112) if vertical else (13 if leading else 112, 17))
                    draw.polygon([(x+a, y+b) for a, b in _HEART], fill='black')
                    draw.rectangle((18, 55, 40, 93) if vertical else (55, 18, 93, 40), fill='black')
                    region = {'original': '♥A' if leading else 'A♥', 'translation': 'Ya♥', 'vertical': vertical,
                              'box': [5, 5, 54, 150] if vertical else [5, 5, 150, 54]}
                    layer = split_symbols(page, region)
                    self.assertEqual(layer['translation'], 'Ya')
                    self.assertEqual(layer['protected_boxes'], [[x-2, y-2, x+27, y+26]])

    def test_punctuation_stays_with_words_and_drawn_symbols_are_separate(self):
        page = Image.new('RGB', (120, 80))
        for raw, translated, expected in [('Why⁈', 'Cómo', '¿Cómo?!'), ('Stop！', 'Para!', '¡Para!'),
                                          ('Stop!', 'Sí. Para.', 'Sí. ¡Para!'), ('Wait…', 'Espera.', 'Espera…')]:
            region = dict(original=raw, translation=translated, kind='dialogue', language='en')
            self.assertEqual(split_symbols(page, region)['translation'], expected)
            self.assertEqual(split_symbols(page, region | {'manual_translation': True})['translation'], translated)
        for symbol in ('★', '💧', '♪', '⁉', '…', '❣'):
            sample = {'original': 'Oh\n'+symbol, 'translation': 'Ay'+symbol, 'kind': 'dialogue',
                      'glyph_boxes': [[5, 10, 50, 32], [60, 10, 82, 32]]}
            layer = split_symbols(page, sample)
            self.assertEqual(layer['protected_boxes'], [[60, 10, 82, 32]])
            self.assertEqual(layer['translation'], 'Ay')

    def test_uncertain_join_cannot_erase_or_rewrite_the_source(self):
        page, region = sample_balloon(283)
        trace = {}
        out, warnings = render_page(page, [region], target_language='es', trace=trace)
        self.assertTrue(warnings)
        self.assertEqual(trace['composition'][0]['reason'], 'symbol_unresolved')
        self.assertEqual(out.tobytes(), page.tobytes())
        region.update(original='A♥B', translation='AB')
        self.assertTrue(split_symbols(page, region)['symbol_exception'])

    def test_detached_punctuation_needs_the_matching_undamaged_crop(self):
        from app.visual_supervisor import _inspect, supervise_page
        font = ImageFont.truetype(str(_FONTS / _FILES['comic']), 34)
        for mark, glyph, translation in [('!', '!', '¡Hola!'), ('？', '?', '¿Hola?'),
                                          ('⁉', '!?', '¡Hola!?'), ('…', '…', 'Hola…')]:
            with self.subTest(mark=mark), Image.new('RGB', (600, 550), 'white') as page:
                draw = ImageDraw.Draw(page)
                draw.ellipse((130, 220, 420, 365), outline='black', width=3)
                draw.text((177, 265), 'HEY', font=font, fill='black')
                draw.text((340, 265), glyph, font=font, fill='black')
                crop = [333, 255, 378, 308]
                row = dict(id='a', box=[167, 255, 378, 308], original='HEY\n' + mark,
                           translation=translation, kind='dialogue', language='en', confidence=.98,
                           glyph_boxes=[[167, 255, 273, 308], crop])
                apply_editorial([row], {})
                trace = {'_capture_layers': True}
                out, warnings = render_page(page, [row], target_language='es', trace=trace,
                                            automatic_repair=True)
                with out:
                    item, = trace['render']
                    self.assertEqual(item['symbol_boxes'], [crop])
                    self.assertEqual(item['rendered_text'], translation.removesuffix(glyph))
                    _, _, issues = supervise_page(page, out, [row], warnings, trace,
                        options={'post_ocr_budget': 0, 'supervision_retries': 0})
                    self.assertEqual(issues, [])
                    self.assertEqual(trace['supervision']['attempts'], [])
                    def missing(placement):
                        return any(issue['code'] == 'missing_symbol' for issue in
                                   _inspect(page, out, row, placement, {}, [], {}, [], 'es'))
                    self.assertTrue(missing(item | {'symbol_boxes': [[380, 255, 383, 258]]}))
                    self.assertTrue(missing(item | {'symbol_boxes': []}))
                    out.paste('white', crop)
                    self.assertTrue(missing(item))
                    page.paste('white', crop)
                    self.assertTrue(missing(item))

    def test_move_refused_for_manual_neighbor_texture_or_blocked_destination(self):
        page, region = sample_balloon()
        layer = prepare_lettering(page, region)
        free = np.ones((70, 144), dtype=bool)
        space = ((228, 242, 372, 312), free, 'dialogue', (72, 35))
        layout = lambda _: (0, 0, 0, 0, 0, (240, 250, 320, 290))
        self.assertIsNotNone(relocate_symbol(page, layer, space, [], layout))
        self.assertIsNone(relocate_symbol(page, layer | {'manual': True}, space, [], layout))
        self.assertIsNone(relocate_symbol(page, layer, space, [(300, 268, 312, 280)], layout))
        self.assertIsNone(relocate_symbol(page, layer, space, [(323, 242, 372, 312)], layout))
        page.putpixel((295, 266), (254, 254, 254))
        self.assertIsNone(relocate_symbol(page, layer, space, [], layout))
        self.assertTrue(free.all())

    def test_render_preserves_original_mark_or_moves_the_exact_pixels_without_overlap(self):
        for copy, move in [('Hola', False), ('Ha pasado mucho tiempo. ¿Me recuerdas?', True)]:
            with self.subTest(translation=copy):
                page, region = sample_balloon(translation=copy)
                before = deepcopy(region)
                source, = split_symbols(page, region)['protected_boxes']
                trace = {}
                with patch('app.imaging._open_migan', side_effect=AssertionError('Unexpected model')):
                    out, warnings = render_page(page, [region], target_language='es', trace=trace,
                                                automatic_repair=True)
                self.assertEqual(warnings, [])
                self.assertEqual(region, before)
                self.assertEqual(trace['composition'][0]['status'], 'composed')
                result, = trace['render']
                destination, = result['symbol_boxes']
                self.assertEqual(bool(result.get('symbol_move')), move)
                self.assertEqual(destination != source, move)
                self.assertEqual(page.crop(source).tobytes(), out.crop(destination).tobytes())
                left, top, right, bottom = destination
                a, b, c, d = result['text_box']
                self.assertTrue(right <= a or c <= left or bottom <= b or d <= top)
                self.assertEqual(out.getpixel((300, 230)), page.getpixel((300, 230)))


if __name__ == '__main__':
    unittest.main()
