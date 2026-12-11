from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageChops

from app import imaging
from app.store import Store
from app.worker import ResourcePause, Work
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
