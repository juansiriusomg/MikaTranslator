from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageChops, ImageDraw

from app import imaging
from app.store import Store
from app.translation import contextual_english_glossary, strip_response_labels
from app.worker import (ResourcePause, Work, _invariant_measurements, _measurement_language,
                        _page_language, _separate_fractional_tail, _weak_english_mark, review_flags)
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
                draw = ImageDraw.Draw(image)
                draw.ellipse((36,36,364,266),fill='white',outline='black',width=4)
                draw.text((200,147),'Hi',fill='black',font_size=54,anchor='mm')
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
            worker.render(pending)
            result = store.page(identifier,1)
            self.assertEqual(result['phase'], 'done', result['warnings'])
            self.assertEqual([r['region_id'] for r in result['diagnostics']['render']], ['r1'])
            self.assertTrue(result['diagnostics']['supervision']['exact_layers'])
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
        self.assertTrue(_invariant_measurements("180 190 200"))
        self.assertTrue(_invariant_measurements("42g)"))
        self.assertTrue(_invariant_measurements("=45.7g"))
        self.assertTrue(_invariant_measurements("OOOOO\n7 8 9 10 11"))
        self.assertTrue(_invariant_measurements("(2 + 3 + 4)"))
        self.assertTrue(_invariant_measurements("x=2\nY=23"))
        self.assertFalse(_invariant_measurements("x=2\nSubtotal=23\nA handwritten note"))
        self.assertTrue(_invariant_measurements("0\n:"))
        self.assertTrue(_invariant_measurements("0\n日", "en"))
        self.assertFalse(_invariant_measurements("0\n日", "ja"))
        self.assertFalse(_invariant_measurements("Give me 12 apples"))
        self.assertFalse(_invariant_measurements("日"))
        self.assertFalse(_invariant_measurements("12人"))

    def test_chart_cells_and_formulas_stay_separate_from_paragraphs(self):
        def split(*readings):
            lines = [imaging._Line((30, 25*i, 350, 25*i+21), [], text, .91, 'en', False)
                     for i, text in enumerate(readings)]
            return [[line.text for line in group] for group in imaging._diagram_groups(lines)]

        self.assertEqual(split("Add the values", "(35+40+65)", "3 observations"),
                         [["Add the values"], ["(35+40+65)"], ["3 observations"]])
        self.assertEqual(split("Result", "OOOO", "15 20 25 30"), [["Result"], ["OOOO", "15 20 25 30"]])
        self.assertEqual(split("We need", "25 boxes."), [["We need", "25 boxes."]])
        self.assertEqual(split("5 10 15", "20", "The graph shows"),
                         [["5 10 15", "20"], ["The graph shows"]])

    def test_weak_marks_use_page_evidence_and_respect_explicit_readings(self):
        phrase = {'original': 'Should we stay?', 'language': 'en', 'confidence': .99}
        mark = {'original': '0\n日', 'language': 'ja', 'confidence': .58}
        page = [phrase, phrase, phrase, mark]
        language = _page_language(page, {'source': 'auto'})
        self.assertEqual(_measurement_language(mark, language), 'en')
        self.assertEqual(_measurement_language(mark, _page_language(page, {'source': 'ja'})), 'ja')
        self.assertEqual(_measurement_language(mark | {'confidence': .95}, language), 'ja')
        letter = {'original': 'D', 'confidence': .46}
        self.assertTrue(_weak_english_mark(letter, language))
        self.assertFalse(_weak_english_mark(letter | {'ocr_candidate': 'D'}, language))
        self.assertFalse(_weak_english_mark(letter | {'raw_ocr': 'P'}, language))

    def test_horizontal_line_needs_agreement_and_a_reliable_neighbor(self):
        first, second = (15, 15, 222, 50), (61, 46, 181, 85)
        group = [imaging._Line(first, polygon(first), 'We can go', .98, 'en', False),
                 imaging._Line(second, polygon(second), 'How orr', .51, 'en', False)]
        with Image.new('RGB', (250, 110), 'white') as page:
            def reread(*results):
                scans = iter(results)
                return imaging._reread_english_line(page, group, lambda crop: next(scans))
            self.assertEqual(reread(('home now!', .99), ('home now!', .96)), ('We can go\nhome now!', .96, 1))
            self.assertEqual(group[1].text, 'How orr')
            self.assertIsNone(reread(('home now!', .99), ('home too!', .98)))
            self.assertIsNone(reread(('home now!', .84)))
            group[0].confidence = .73
            self.assertIsNone(reread())
            group[0].confidence = .99
            group[1].text = '180g'
            self.assertIsNone(reread())

    def test_open_balloon_prose_uses_a_comic_font(self):
        region = {'kind': 'art_text', 'glyph_boxes': [[0,0,150,40],[0,40,150,80]]}
        layout = imaging._typeset('Vamos a ver qué pasa.', (0,0,180,90), region, (400,600), 'es')
        self.assertEqual(Path(layout[1].path).name, 'ComicNeue-Bold.ttf')

    def test_pdf_layer_only_corrects_matching_word_boundaries(self):
        self.assertEqual(imaging._aligned_pdf_reading('We sho uld go!', 'We should go'), 'We should go!')
        self.assertEqual(imaging._aligned_pdf_reading('calledHOMEto', 'called HOME to'), 'called HOME to')
        for mismatch in ('I will leave', 'We should go 2', 'We should\ngo', ''):
            self.assertEqual(imaging._aligned_pdf_reading('We sho uld go!', mismatch), 'We sho uld go!')

    def test_detached_measurement_remains_in_its_own_ink_and_does_not_swallow_dialogue(self):
        boxes = [[20,10,160,44],[52,40,112,76]]
        region = {'id':'r1','language':'en','original':'That comes to\n35.69','box':[20,10,160,76],
                  'glyph_boxes':boxes,'polygons':[polygon(box) for box in boxes]}
        detection = {'groups': [{'region_id': 'r1', 'detection_ids': ['d1', 'd2'], 'box': region['box']}]}
        prose, measurement = _separate_fractional_tail([region | {'ocr_candidate': 'other reading'}], detection)
        self.assertEqual([group['detection_ids'] for group in detection['groups']], [['d1'], ['d2']])
        self.assertEqual(detection['groups'][1]['region_id'], measurement['id'])
        self.assertNotIn('ocr_candidate', measurement)
        self.assertEqual(prose['original'], 'That comes to')
        self.assertEqual(measurement['original'], '35.69')
        self.assertEqual(prose['box'][3], measurement['box'][1])
        self.assertTrue(_invariant_measurements(measurement['original']))
        dialogue = region | {'original':'That weighs\n70 grams!'}
        self.assertEqual(_separate_fractional_tail([dialogue], {}), [dialogue])

    def test_labels_are_removed_without_erasing_literal_dialogue(self):
        self.assertEqual(strip_response_labels("[Texto de origen]\nHola.", "Hello."), "Hola.")
        self.assertEqual(strip_response_labels("[Texto de origen]", "Hello."), "")
        self.assertEqual(strip_response_labels("[Texto de origen] PUBLISHER 0O", "PUBLISHER 0O"),
                         "PUBLISHER 0O")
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

    def test_latam_plural_honors_explicit_glossary_and_leaves_voseo_alone(self):
        self.assertTrue(review_flags('Come with me.', 'Venid vosotros conmigo.'))
        self.assertTrue(review_flags('Your journey', 'Vuestro viaje'))
        self.assertFalse(review_flags('Your journey', 'Vuestro viaje', {'Your': 'Vuestro'}))
        self.assertFalse(review_flags('Come with me.', 'Vengan ustedes conmigo.'))
        self.assertFalse(review_flags('Do you know?', '¿Vos sabés?'))

    def test_statistical_word_uses_context_and_preserves_other_senses(self):
        self.assertEqual(contextual_english_glossary('The mode is the most frequent value in the dataset.'),
                         {'mode':'moda'})
        self.assertNotIn('mode',contextual_english_glossary('Switch the camera mode.', ['Our dataset lists frequencies.']))
        self.assertNotIn('mode',contextual_english_glossary('What does stealth mode mean?'))
        self.assertEqual(contextual_english_glossary('Apply mean, median and mode to the results.'),
                         {'median':'mediana','mode':'moda'})
        self.assertEqual(contextual_english_glossary('MEDIAN', ['The data show a frequency distribution.']),
                         {'MEDIAN':'mediana'})
        self.assertEqual(contextual_english_glossary('SD Mode', ['The data show a frequency distribution.']),
                         {'SD Mode':'SD moda'})
        for label in ('AI Mode', 'USB Mode', 'TV Mode'):
            self.assertEqual(contextual_english_glossary(label, ['Data, frequency and distribution.']), {})
        self.assertEqual(contextual_english_glossary('There are multiple\nmodes.',
                                                     ['The data show a frequency distribution.']), {'modes':'modas'})
        self.assertNotIn('median',contextual_english_glossary('The road median divides the lanes.',
                                                             ['Data show a frequency distribution.']))
