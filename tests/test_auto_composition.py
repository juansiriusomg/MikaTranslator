from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageChops, ImageDraw

from app import imaging
from app.store import Store
from app.translation import contextual_english_glossary, strip_response_labels
from app.worker import ResourcePause, Work, _invariant_measurements
from tests.composition_fixtures import composition_cases


def polygon(box):
    left, top, right, bottom = box
    return [[left, top], [right-1, top], [right-1, bottom-1], [left, bottom-1]]


class AutomaticCompositionTests(unittest.TestCase):
    def test_region_publishes_only_after_all_masks_use_the_original(self):
        with Image.new('RGB', (600, 420), 'white') as original:
            first = [40, 75, 170, 135]
            first_part, second_part = [310, 245, 405, 311], [425, 245, 520, 311]
            regions = [
                {'id':'success', 'box':first, 'original':'Hi', 'translation':'Hola', 'manual':True},
                {'id':'failed', 'box':[310,245,520,311], 'original':'Until tomorrow', 'translation':'Hasta mañana',
                 'glyph_boxes':[first_part, second_part], 'manual':True},
            ]

            def propose(image, box, *_args, **_kwargs):
                self.assertIs(image, original)
                self.assertEqual(image.getpixel((42, 77)), (255,255,255))
                if box == tuple(second_part):
                    return None
                corner = (box[0]+2, box[1]+2, box[0]+9, box[1]+9)
                return corner, Image.new('RGB', (7,7), 'red'), Image.new('L', (7,7), 255), 255

            trace = {}
            with patch('app.imaging._glyph_patch', side_effect=propose):
                rendered, _ = imaging.render_page(original, regions, target_language='es', trace=trace)
            with rendered:
                self.assertEqual(rendered.getpixel((42, 77)), (255,0,0))
                self.assertIsNone(ImageChops.difference(rendered.crop(regions[1]['box']),
                                                        original.crop(regions[1]['box'])).getbbox())
            self.assertEqual([entry['region_id'] for entry in trace['render']], ['success'])
            self.assertEqual([(e['status'],e['reason']) for e in trace['composition']],
                             [('composed','published'),('not_composed','mask_missing')])

    def test_gradient_recovers_both_polarities_without_calling_a_model(self):
        case = next(case for case in composition_cases() if case.name=='gradient_sign')
        trace = {}
        with case.source, case.clean, patch('app.imaging._open_migan', side_effect=AssertionError):
            output, _ = imaging.render_page(case.source, case.regions, target_language='es', trace=trace,
                                            automatic_repair=True, background_only=True)
            with output:
                result = np.array(output, dtype=np.int16)
                original = np.array(case.source, dtype=np.int16)
                clean = np.array(case.clean, dtype=np.int16)
        self.assertEqual(trace['composition'][0]['attempts'][1]['method'], 'colour_ramp')
        self.assertLess(np.abs(result[case.ink] - clean[case.ink]).mean(), 3)
        self.assertFalse(np.any(result[~case.ink_support] != original[~case.ink_support]))

    def test_coloured_balloon_uses_actual_interiors(self):
        case = next(case for case in composition_cases() if case.name=='white_ink_black_balloon')
        with case.source, case.clean:
            trace = {}
            result, _ = imaging.render_page(case.source, case.regions, target_language='es',
                                           trace=trace, automatic_repair=True)
            with result:
                delta = np.any(np.asarray(case.source) != np.asarray(result), axis=-1)
        self.assertEqual(len(trace['render']), 1)
        self.assertFalse(np.any(delta & ~case.authorized))
        self.assertGreater(trace['render'][0]['font_px'], 34)

    def test_resource_deferral_keeps_checkpoint_and_resumes_same_translation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root/'input.png'
            with Image.new('RGB', (400, 310), 'white') as image:
                image.save(source)
            store = Store(root/'library')
            identifier, _ = store.add(source, imaging.inspect_source(source), {'mode':'quality'})
            page = store.page(identifier, 1)
            region = {'id':'r1','original':'Hi','translation':'Hola','box':[95,110,290,183],
                      'glyph_boxes':[[95,110,290,183]],'polygons':[polygon([95,110,290,183])]}
            self.assertTrue(store.checkpoint(identifier,1,page['revision'],{'phase':'translated','regions':[region]}))
            worker = Work(store, identifier)
            worker.validate_source()
            with patch.object(imaging, 'render_page', side_effect=imaging.ReconstructionDeferred('RAM pendiente')):
                with self.assertRaises(ResourcePause):
                    worker.render(store.page(identifier,1))
            pending = store.page(identifier,1)
            self.assertEqual(pending['phase'], 'translated')
            self.assertEqual(pending['regions'], [region])
            self.assertIsNone(pending['translated_image'])
            with Image.new('RGB', (400, 310), 'white') as composed, patch.object(imaging, 'render_page',
                                                                                return_value=(composed, [])):
                worker.render(pending)
            self.assertEqual(store.page(identifier,1)['phase'], 'done')
            self.assertEqual(store.page(identifier,1)['regions'], [region])

    def test_recovery_requeues_only_once_before_publishing_current_page(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'input.png'
            with Image.new('RGB', (430, 370), 'white') as picture:
                picture.save(source)
            store = Store(root / 'library')
            identifier, _ = store.add(source, imaging.inspect_source(source), {'mode':'quality','source':'en'})
            self.assertTrue(store.status(identifier, 'running', ('ready',)))
            worker = Work(store, identifier)
            worker.validate_source()
            original = {'id':'r1','original':'Hello','translation':'Hola','box':[30,60,180,100]}
            recovered = {'id':'recovered-0001','original':'Goodbye','box':[220,210,385,260],
                         'ocr_recovery':{'code':'unread_balloon','corroborating_views':2}}
            page = store.page(identifier,1)
            self.assertTrue(store.checkpoint(identifier,1,page['revision'],{'phase':'translated','regions':[original]}))
            audit = [{'code':'unread_balloon','box':[207,199,393,283], 'region_id':None,'message':'Globo sin OCR.'}]
            attempts = [{'code':'unread_balloon','status':'accepted','region_id':'recovered-0001'}]
            with (patch('app.imaging.render_page', side_effect=lambda *_a,**_k:(Image.new('RGB',(430,370),'white'),[])),
                  patch('app.imaging.audit_page', return_value=audit),
                  patch('app.coverage_recovery.recover_missing_regions', return_value=([recovered],attempts)) as recover):
                worker.render(store.page(identifier,1))
                pending = store.page(identifier,1)
                self.assertEqual(pending['phase'],'ocr')
                self.assertEqual(pending['regions'],[original,recovered])
                self.assertEqual(pending['diagnostics']['ocr_recovery'],attempts)
                self.assertIsNone(pending['translated_image'])
                self.assertTrue(store.checkpoint(identifier,1,pending['revision'],{'phase':'translated',
                                      'regions':[original,recovered | {'translation':'Adiós'}]}))
                worker.render(store.page(identifier,1))
                recover.assert_called_once()
            finished = store.page(identifier,1)
            self.assertEqual(finished['phase'],'review')
            self.assertTrue(Path(finished['translated_image']).is_file())
            self.assertEqual(finished['regions'][0]['translation'],'Hola')

    def test_numeric_ocr_never_replaces_the_original_chart_label(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'input.png'
            with Image.new('RGB', (430, 370), 'white') as picture:
                ImageDraw.Draw(picture).text((75,90),'180g', fill='black',font_size=34)
                picture.save(source)
            store = Store(root / 'library')
            identifier, _ = store.add(source, imaging.inspect_source(source), {'mode':'quality','source':'en'})
            self.assertTrue(store.status(identifier,'running',('ready',)))
            worker = Work(store, identifier)
            worker.validate_source()
            number = {'id':'r1','original':'1809','box':[64,76,160,130],
                      'glyph_boxes':[[64,76,160,130]],'polygons':[polygon([64,76,160,130])]}
            page = store.page(identifier,1)
            self.assertTrue(store.checkpoint(identifier,1,page['revision'],{'phase':'ocr','regions':[number]}))
            with patch.object(worker,'model',side_effect=AssertionError):
                worker.translate(store.page(identifier,1),worker.job['options'])
            worker.render(store.page(identifier,1))
            result = store.page(identifier,1)
            self.assertEqual(result['diagnostics']['composition'][0]['reason'],'invariant_measurement')
            with Image.open(source) as before, Image.open(result['translated_image']) as after:
                self.assertIsNone(ImageChops.difference(before,after).getbbox())

    def test_latin_groups_follow_columns_and_speaker_alignment(self):
        gray = np.full((240,440),255,np.uint8)
        first = [(200,55,320,78),(212,73,306,100)]
        second = [(153,117,251,141),(160,138,243,165)]
        lines = [imaging._Line(box,polygon(box),'Text',.96,'en',False) for box in first+second]
        groups = imaging._group_lines(lines,gray)
        self.assertEqual([[line.box for line in group] for group in groups],[first,second])

    def test_invariants_distinguish_graphic_marks_and_dialogue(self):
        self.assertTrue(_invariant_measurements("00\nQ"))
        self.assertTrue(_invariant_measurements("0\n0\n日"))
        self.assertTrue(_invariant_measurements("-12,5 kg"))
        self.assertFalse(_invariant_measurements("Give me 12 apples"))
        self.assertFalse(_invariant_measurements("日"))
        self.assertFalse(_invariant_measurements("12人"))

    def test_labels_are_removed_without_erasing_literal_dialogue(self):
        self.assertEqual(strip_response_labels("[Texto de origen]\nHola.", "Hello."), "Hola.")
        self.assertEqual(strip_response_labels("[Texto de origen]", "Hello."), "")
        self.assertEqual(strip_response_labels("[Texto de origen]", "Ella escribió [Texto de origen]"),
                         "[Texto de origen]")

    def test_sentence_does_not_swallow_a_weak_standalone_mark(self):
        gray = np.full((240,440),255,np.uint8)
        phrase, mark = (124,76,299,104),(219,108,245,133)
        examples = [
            imaging._Line(phrase,polygon(phrase),'Something similar.',.98,'en',False),
            imaging._Line(mark,polygon(mark),'Q',.52,'en',False),
        ]
        self.assertEqual(len(imaging._group_lines(examples,gray)),2)

    def test_statistical_word_uses_context_and_preserves_other_senses(self):
        self.assertEqual(contextual_english_glossary('The mode is the most frequent value in the dataset.'),
                         {'mode':'moda'})
        self.assertNotIn('mode',contextual_english_glossary('Switch the camera mode.', ['Our dataset lists frequencies.']))
        self.assertEqual(contextual_english_glossary('MEDIAN', ['The data show a frequency distribution.']),
                         {'MEDIAN':'mediana'})
        self.assertNotIn('median',contextual_english_glossary('The road median divides the lanes.',
                                                             ['Data show a frequency distribution.']))
