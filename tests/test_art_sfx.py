import os
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.art_lettering import layout_effect
from app.imaging import render_page
from app.region_fragments import split_fragments
from app.store import apply_region_changes
from app.repair_cache import RepairCache
from app.sfx import interpret_sfx, normalize_effect, recognize_effect


FONT = Path(__file__).resolve().parents[1] / 'assets' / 'fonts' / 'ComicNeue-Bold.ttf'


def comic_font(size):
    return ImageFont.truetype(str(FONT), size)


class EffectInterpretationTests(unittest.TestCase):
    def test_normalization_retains_length_voicing_and_repetition(self):
        self.assertEqual(normalize_effect(' ﾄﾞｷ どき！！ '), 'ドキドキ')
        self.assertEqual(normalize_effect('は゜たん'), 'パタン')
        self.assertEqual(normalize_effect('しーーん…'), 'シーーン')
        self.assertFalse(recognize_effect('シン'))
        self.assertTrue(recognize_effect('「どきどき…」'))
        self.assertFalse(recognize_effect('ドキドキしている。'))

    def test_context_changes_reading_of_the_same_effect(self):
        lock = interpret_sfx('ガチャ', ['鍵を使った。'])
        opening = interpret_sfx('ガチャ', ['扉を開けた。'])
        unknown = interpret_sfx('ガチャ', ['人が立っていた。 → Abrió la puerta.'])
        conflicting = interpret_sfx('ガチャ', ['鍵が見える。', '扉はここ。'])
        self.assertEqual((lock.translation, opening.translation), ('CLIC', 'CLAC'))
        self.assertEqual((lock.category, opening.category), ('mecanismo', 'cierre'))
        self.assertEqual((unknown.status, unknown.translation), ('fallback', 'CLAC'))
        self.assertEqual((conflicting.status, conflicting.translation), ('fallback', 'CLAC'))
        self.assertEqual(interpret_sfx('ガチャ', preference='descriptive').translation, 'Un chasquido mecánico')
        self.assertEqual(len(unknown.alternatives), 2)
        self.assertIn('鍵', lock.evidence)

    def test_common_impact_never_invents_a_door_or_fall(self):
        result = interpret_sfx('ばたんっ！')
        self.assertEqual((result.status, result.translation, result.category), ('fallback', '¡PAM!', 'impacto'))
        self.assertEqual(result.style, 'impact')
        self.assertIn('sin confirmar', result.evidence)
        self.assertFalse(result.warning)
        self.assertEqual(len(result.alternatives), 2)
        self.assertEqual(interpret_sfx('バタン', preference='descriptive').translation, 'Un golpe seco')
        self.assertEqual(interpret_sfx('バタン', preference='international').translation, 'BAM')
        self.assertEqual(interpret_sfx('バタン', ['扉を閉めた。'], preference='descriptive').translation, 'Un portazo')
        fall = interpret_sfx('バタン', ['何かが床に落ちた。'], preference='descriptive')
        self.assertEqual((fall.status, fall.translation), ('translated', 'Un golpe al caer'))
        self.assertIn('床に落', fall.evidence)
        self.assertEqual(interpret_sfx('バタン', ['扉の横で倒れた。']).status, 'fallback')

    def test_shared_sound_is_a_curated_fallback_and_preserves_manual_preferences(self):
        hiss = interpret_sfx('ザーザー', preference='descriptive')
        self.assertEqual((hiss.status, hiss.translation), ('fallback', 'Un siseo continuo'))
        self.assertEqual(interpret_sfx('ザーザー', ['雨音がした。'], preference='descriptive').translation,
                         'El ruido de la lluvia')
        self.assertEqual(interpret_sfx('ゴゴゴ').status, 'ambiguous')
        self.assertEqual(interpret_sfx('パチパチ').status, 'ambiguous')
        self.assertEqual(interpret_sfx('バタン', preference='original').status, 'keep')
        override = interpret_sfx('バタン', overrides={'バタン': '¡CRAC!'})
        self.assertEqual((override.status, override.translation), ('translated', '¡CRAC!'))
        self.assertIn('confirmada', override.evidence)

    def test_worker_publishes_fallback_with_clear_evidence(self):
        from app.worker import Work

        region = {'kind': 'sfx'}
        self.assertTrue(Work.translate_sfx(region, 'バタン', 'ja', [], {}))
        self.assertEqual(region['translation'], '¡PAM!')
        self.assertFalse(region['sfx_hold'])
        self.assertEqual(region['sfx_review']['status'], 'fallback')
        self.assertEqual(region['review'], [])

    def test_local_adaptation_profiles_and_confirmed_override(self):
        self.assertEqual(interpret_sfx('ドキドキ').translation, 'TUM TUM')
        self.assertEqual(interpret_sfx('ドキドキ', preference='international').translation, 'THUMP THUMP')
        self.assertEqual(interpret_sfx('ドキドキ', preference='descriptive').translation, 'Latidos rápidos')
        self.assertEqual(interpret_sfx('ゴゴゴゴ', preference='phonetic').translation, 'GOGOGOGO')
        self.assertEqual(interpret_sfx('ドキドキ', preference='original').status, 'keep')
        result = interpret_sfx('がちゃ', overrides={'ガチャ': 'CLIC CLAC'})
        self.assertEqual(result.translation, 'CLIC CLAC')
        self.assertEqual(interpret_sfx('メソポタミア').status, 'unknown')


class LetteringTests(unittest.TestCase):
    def test_rotation_and_curvature_fit_without_painting_the_art_around_it(self):
        bounds = (16, 19, 198, 142)
        region = {'font_size': 28, 'sfx_style': 'impact', 'sfx_rotation': 26, 'sfx_curve': 64}
        layout = layout_effect('¡CRAC, CRAC!', bounds, region, comic_font)
        self.assertIsNotNone(layout)
        self.assertEqual((layout.rotation, layout.curve), (26, 64))
        self.assertIsNotNone(layout.outline)

        image = np.repeat(np.arange(220, dtype=np.uint8)[None, :, None], 160, axis=0)
        source = np.repeat(image, 3, axis=2)
        painted = Image.fromarray(source.copy())
        layout.paint(painted, 70)
        changed = np.any(np.asarray(painted) != source, axis=2)
        active = np.zeros(changed.shape, dtype=bool)
        left, top, right, bottom = layout.footprint
        active[top:bottom, left:right] = ((np.asarray(layout.ink) > 0) | (np.asarray(layout.outline) > 0))
        self.assertTrue(changed.any())
        self.assertFalse((changed & ~active).any())
        self.assertTrue(bounds[0] <= left < right <= bounds[2])
        self.assertTrue(bounds[1] <= top < bottom <= bounds[3])

    def test_uses_measured_source_angle_until_explicitly_straightened(self):
        polygon = [[[20, 50], [100, 90], [93, 104], [13, 64]]]
        bounds = (0, 0, 180, 150)
        style = {'font_size': 24, 'sfx_style': 'impact', 'polygons': polygon}
        inferred = layout_effect('¡PAM!', bounds, style, comic_font)
        straight = layout_effect('¡PAM!', bounds, style | {'sfx_rotation': 0}, comic_font)
        self.assertEqual(inferred.rotation, 27)
        self.assertEqual(straight.rotation, 0)
        self.assertGreater(inferred.ink.height, straight.ink.height)
        self.assertIsNone(layout_effect('¡PAM!', bounds, style | {'offset_x': 180}, comic_font))

    def test_curve_is_preserved_for_a_multiline_effect(self):
        region = {'font_size': 26, 'sfx_style': 'handwritten', 'sfx_curve': 55}
        curved = layout_effect('OH\nNO', (0, 0, 120, 140), region, comic_font)
        straight = layout_effect('OH\nNO', (0, 0, 120, 140), region | {'sfx_curve': 0}, comic_font)
        self.assertEqual(curved.curve, 55)
        self.assertNotEqual(curved.ink.tobytes(), straight.ink.tobytes())


    def test_full_compositor_keeps_the_drawing_outside_masks_and_lettering(self):
        page = Image.new('RGB', (320, 240), 'white')
        draw = ImageDraw.Draw(page)
        draw.text((80, 80), 'GACHA', font=comic_font(30), fill='black')
        draw.line((70, 135, 230, 135), fill='black', width=2)
        region = {
            'id': 'sfx', 'original': 'ガチャ', 'translation': '¡CLIC!', 'kind': 'sfx',
            'box': [70, 73, 192, 116], 'sfx_style': 'impact', 'sfx_rotation': 21,
            'sfx_curve': 58, 'font_size': 22,
        }
        trace = {}

        output, warnings = render_page(page, [region], target_language='es', trace=trace)
        background, _ = render_page(page, [region], target_language='es', background_only=True)
        self.assertEqual(warnings, [])
        layer = trace['render'][0]
        self.assertTrue(np.any(np.asarray(background) != np.asarray(output)))
        self.assertTrue(np.all(np.asarray(background)[135, 70:231] == 0))
        changed = np.any(np.asarray(output) != np.asarray(page), axis=2)
        allowed = np.zeros(changed.shape, dtype=bool)
        for left, top, right, bottom in (layer['mask_box'], layer['text_box']):
            allowed[top:bottom, left:right] = True
        self.assertTrue(changed.any())
        self.assertFalse((changed & ~allowed).any())
        np.testing.assert_array_equal(np.asarray(page)[135], np.asarray(output)[135])



class FragmentEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        cls.application = QApplication.instance() or QApplication([])

    def make_editor(self):
        from app.editor import Editor
        editor = Editor()
        self.addCleanup(editor.close)
        events = []
        editor.changed.connect(lambda regions, phase: events.append((regions, phase)))
        return editor, events

    def test_editor_join_and_split_restore_ids_and_saved_edits_in_reading_order(self):
        editor, events = self.make_editor()
        first = {'id': 'a', 'box': [5, 10, 25, 30], 'original': 'ドキ', 'language': 'ja', 'kind': 'sfx',
                 'translation': 'TUM', 'manual_translation': True, 'sfx_rotation': -15}
        aside = {'id': 'middle', 'box': [30, 60, 80, 90], 'original': 'Hi', 'translation': 'Hola', 'language': 'en'}
        second = {'id': 'b', 'box': [40, 9, 60, 29], 'original': 'ドキ', 'language': 'ja', 'kind': 'sfx',
                  'translation': 'TUM', 'manual_translation': True, 'sfx_rotation': 8}
        first.update(panel_id='p1', panel_box=[0, 0, 35, 50])
        second.update(panel_id='p2', panel_box=[36, 0, 85, 50])
        regions = [first, aside, second]
        editor.set_page(('project', 1), regions, [], (100, 100))
        editor.list.item(0).setSelected(True)
        editor.list.item(2).setSelected(True)
        self.assertTrue(editor.join_button.isEnabled())
        editor.join_button.click()
        submitted, phase = events[-1]
        joined = apply_region_changes(regions, submitted, regions)
        self.assertEqual([region['id'] for region in joined], ['a', 'middle'])
        self.assertEqual(joined[0]['original'], 'ドキドキ')
        self.assertEqual(joined[0]['glyph_boxes'], [first['box'], second['box']])
        self.assertIsNone(joined[0]['panel_id'])
        self.assertNotIn('panel_box', joined[0])
        self.assertEqual(phase, 'translated')

        editor.set_page(('project', 1), joined, [], (100, 100))
        self.assertTrue(editor.split_button.isEnabled())
        editor.split_button.click()
        submitted, phase = events[-1]
        restored = apply_region_changes(joined, submitted, joined)
        self.assertEqual(restored, regions)
        self.assertEqual(phase, 'translated')

    def test_ocr_group_can_be_split_without_guessing_the_text(self):
        region = {'id': 'r1', 'box': [5, 10, 75, 30], 'kind': 'art_text', 'original': 'ガチャ',
                  'panel_id': 'p1', 'panel_box': [0, 0, 79, 48],
                  'glyph_boxes': [[5, 10, 34, 30], [38, 12, 75, 30]]}
        parts = split_fragments(region, (100, 100))
        self.assertEqual([part['box'] for part in parts], region['glyph_boxes'])
        self.assertEqual([part['original'] for part in parts], ['', ''])
        self.assertEqual([part['ocr_candidate'] for part in parts], ['ガチャ', 'ガチャ'])
        self.assertEqual(parts[0]['id'], 'r1')
        self.assertNotEqual(parts[1]['id'], 'r1')
        self.assertTrue(all(p['panel_box'] == region['panel_box'] for p in parts))

    def test_manual_move_out_of_frame_drops_the_previous_panel_scale(self):
        editor, events = self.make_editor()
        region = {'id': 'r1', 'box': [5, 10, 75, 30], 'kind': 'dialogue', 'original': 'Hello',
                  'panel_id': 'p1', 'panel_box': [0, 0, 79, 48]}
        editor.set_page(('project', 1), [region], [], (100, 100))
        editor.box.setText('5, 60, 75, 80')
        editor.save()
        moved = events[-1][0][0]
        self.assertIsNone(moved['panel_id'])
        self.assertNotIn('panel_box', moved)

    def test_editing_rotation_retains_hold_but_manual_translation_releases_it(self):
        editor, events = self.make_editor()
        held = {'id': 'r1', 'box': [5, 10, 75, 30], 'kind': 'sfx', 'original': 'ガチャ',
                'translated_from': 'ガチャ', 'sfx_hold': True}
        editor.set_page(('project', 1), [held], [], (100, 100))
        editor.sfx_rotation.setValue(34)
        editor.save()
        submitted, phase = events[-1]
        self.assertEqual((phase, submitted[0]['sfx_rotation']), ('translated', 34))
        self.assertTrue(submitted[0]['sfx_hold'])
        self.assertEqual(submitted[0]['translated_from'], 'ガチャ')

        editor.target.setPlainText('CLAC')
        editor.save()
        submitted, phase = events[-1]
        self.assertEqual((phase, submitted[0]['translation']), ('translated', 'CLAC'))
        self.assertNotIn('sfx_hold', submitted[0])
        self.assertTrue(submitted[0]['manual_translation'])

class RepairCacheTests(unittest.TestCase):
    def test_reopening_cache_reuses_repairs_without_painting_unmasked_pixels(self):
        attempts = []

        def processor(image, mask):
            attempts.append(1)
            return np.full_like(image, 75)

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            image = np.zeros((10, 13, 3), dtype=np.uint8)
            mask = np.zeros(image.shape[:2], dtype=np.uint8)
            mask[1:4, 2:5] = 255
            first = RepairCache(path).apply(image, mask, processor)
            second = RepairCache(path).apply(image, mask, processor)
            np.testing.assert_array_equal(first, second)
            np.testing.assert_array_equal(second[mask == 0], image[mask == 0])
            self.assertTrue((second[mask != 0] == 75).all())
            self.assertEqual(len(attempts), 1)

            revised = image.copy()
            revised[0, 0] = 2
            RepairCache(path).apply(revised, mask, processor)
            self.assertEqual(len(attempts), 2)


if __name__ == '__main__':
    unittest.main()
