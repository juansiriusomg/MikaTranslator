"""End-to-end visual safeguards on generated pages. No network or model is required."""
from __future__ import annotations

from copy import deepcopy
import json
import unittest
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from app import imaging, visual_direction
from app.balloon_inventory import inventory, include_omissions
from app.coverage_recovery import merge_recovered_regions, recover_missing_regions
from app.visual_supervisor import _post_ocr, _symbol_damage, record_layer, supervise_page
from tests.quality_supervision import benchmark, fixture, FONT
from tests.test_coverage_recovery import _locator


class PageTests(unittest.TestCase):
    def page(self, case):
        original, output, regions, trace = fixture(case)
        self.addCleanup(original.close)
        self.addCleanup(output.close)
        return original, output, regions, trace

    def audit(self, source, output, regions, trace, **settings):
        snapshot = deepcopy(regions)
        _, warnings, issues = supervise_page(source, output, regions, [], trace,
            options={'post_ocr_budget':0, **settings})
        self.assertEqual(snapshot, regions)
        self.assertNotIn('_layers', trace)
        self.assertNotIn('_capture_layers', trace)
        json.dumps([warnings, issues, trace], allow_nan=False)
        return {item['code'] for item in issues}

    def test_injected_defects_and_untouched_controls(self):
        report = benchmark()
        self.assertEqual(report['missed'], [])
        self.assertEqual(report['false_positives'], [])
        self.assertEqual(report['correct_action'], report['injected'])
        pending = {item['case'] for item in report['results'] if item['classified'] and not item['improved']}
        self.assertEqual(pending, {'wrong_dialogue', 'residual_name'})

    def test_joint_reflow_obeys_one_budget_and_keeps_both_translations(self):
        source, output, regions, trace = self.page('collision')
        self.assertFalse(self.audit(source, output, regions, trace, supervision_retries=1))
        attempt, = trace['supervision']['attempts']
        self.assertEqual(attempt['method'], 'joint_reflow')
        self.assertEqual(attempt['region_ids'], ['r0', 'r1'])
        self.assertEqual(trace['supervision']['outside_after'], 0)
        for placement, region in zip(trace['render'], regions, strict=True):
            line = placement['rendered_text'].replace('-\n','')
            self.assertEqual(' '.join(line.split()), region['translation'])

    def test_manual_or_disabled_reflow_keeps_the_previous_composite(self):
        for locked, budget in [(True, 3), (False, 0)]:
            source, output, regions, trace = self.page('collision')
            regions[1]['manual_translation'] = locked
            previous = output.tobytes()
            self.assertIn('collision', self.audit(source, output, regions, trace, supervision_retries=budget))
            self.assertFalse(trace['supervision']['attempts'])
            self.assertEqual(output.tobytes(), previous)

    def test_initial_rectangular_repair_does_not_erase_a_preserved_neighbour(self):
        with Image.new('RGB', (500,230), 'white') as source:
            draw = ImageDraw.Draw(source)
            font = ImageFont.truetype(str(FONT),38)
            draw.text((70,80), 'OPEN', font=font, fill='black', anchor='lt')
            draw.text((273,80), 'X', font=font, fill='black', anchor='lt')
            wide, locked = [50,60,308,139], [270,75,303,119]
            heading = dict(id='a', kind='art_text', language='en', original='OPEN', translation='Sí',
                           box=wide, glyph_boxes=[wide])
            for choice in (dict(skip=True, manual=True), dict(editorial_preserve=True)):
                neighbour = dict(id='b', original='X', translation='Equis', language='en', box=locked,
                                 glyph_boxes=[locked], **choice)
                trace = {'_capture_layers':True}
                output, _ = imaging.render_page(source,[heading,neighbour],target_language='es',
                                                 trace=trace,automatic_repair=True)
                with output:
                    self.assertEqual([item['region_id'] for item in trace['render']], ['a'])
                    self.assertNotEqual(source.crop(wide).tobytes(), output.crop(wide).tobytes())
                    self.assertEqual(source.crop(locked).tobytes(), output.crop(locked).tobytes())
                    self.audit(source,output,[heading,neighbour],trace)
                    self.assertEqual(source.crop(locked).tobytes(), output.crop(locked).tobytes())

    def test_a_foreign_repair_cannot_claim_ownership_of_a_preserved_crop(self):
        source, output, regions, trace = self.page('preserved')
        box = regions[0]['box']
        output.paste('white',box)
        with Image.new('L', (box[2]-box[0],box[3]-box[1]), 255) as mask:
            record_layer(trace, regions[1]['id'], box, mask, 'repair')
        self.assertNotEqual(source.crop(box).tobytes(), output.crop(box).tobytes())
        self.audit(source,output,regions,trace)
        self.assertEqual(source.crop(box).tobytes(), output.crop(box).tobytes())
        self.assertGreater(trace['supervision']['restored_pixels'],0)

    def test_retry_rejects_a_layer_touching_an_unplaced_neighbour(self):
        original, output, regions, trace = self.page('small_text')
        box = [30,20,46,36]
        regions.append({'id':'aside','box':box,'skip':True,'manual':True})
        prior = output.tobytes()
        render = imaging.render_page
        def corrupt(*args, **kwargs):
            result = render(*args, **kwargs)
            with Image.new('L', (16,16), 255) as mask:
                record_layer(kwargs['trace'], 'r0', box, mask, 'repair')
                result[0].paste('red',box)
            return result
        with patch('app.visual_supervisor.imaging.render_page', side_effect=corrupt):
            self.assertIn('small_text',self.audit(original,output,regions,trace))
        self.assertEqual(trace['supervision']['attempts'][0]['result'],'protected_original')
        self.assertEqual(output.tobytes(),prior)

    def test_invalid_replacement_does_not_partially_commit_the_first_owner(self):
        source, output, regions, trace = self.page('collision')
        previous = output.tobytes()
        render = imaging.render_page
        def corrupt(*args, **kwargs):
            result = render(*args, **kwargs)
            kwargs['trace']['render'][1]['rendered_text'] = 'X'
            return result
        with patch('app.visual_supervisor.imaging.render_page', side_effect=corrupt):
            self.assertIn('collision', self.audit(source, output, regions, trace))
        step, = trace['supervision']['attempts']
        self.assertEqual(step['result'], 'truncated')
        self.assertEqual(output.tobytes(), previous)
        self.assertEqual(trace['supervision']['recovered'], [])

    def test_corrupt_mask_disables_pixel_restoration(self):
        source, output, regions, trace = self.page('outside')
        old = output.tobytes()
        trace['_layers'][0][3] = 'not a mask'
        self.assertIn('incomplete_layers', self.audit(source, output, regions, trace))
        self.assertFalse(trace['supervision']['exact_layers'])
        self.assertEqual(output.tobytes(), old)

    def test_visual_advice_is_numbered_and_never_authorizes_unverified_changes(self):
        source, output, regions, trace = self.page('white')
        before = output.tobytes()
        regions[1]['review'] = ['Comprobar el tono']
        trace['render'][1]['mask_polygons'] = regions[1]['polygons']
        ranked = visual_direction.candidates(regions, trace)
        self.assertEqual(ranked[0][1]['id'], 'r1')
        def ask(task, instructions, rows, schema, *, limit, image):
            self.assertEqual(task, 'visual')
            self.assertEqual(rows['1']['spanish'], regions[1]['translation'])
            self.assertTrue(rows['1']['placed'])
            self.assertEqual(image.size, (912,448))
            self.assertEqual(set(schema['properties']), {'1','2'})
            return {'1':{'issue':'overflow','style':'clear'},'2':{'issue':'ok','style':'keep'}}
        model = Mock()
        model.ask.side_effect = ask
        hints = visual_direction.advise(model, source, output, ranked, trace)
        self.assertEqual(hints, [{'region_id':'r1','code':'overflow','style':'clear'}])
        hints.extend([{'region_id':'r0','code':'alter_source'}, {'region_id':'ghost','code':'small_text'}])
        _, _, issues = supervise_page(source, output, regions, [], trace, suggestions=hints,
                                      options={'post_ocr_budget':0})
        self.assertFalse(issues)
        self.assertEqual(trace['supervision']['suggestions'], [hints[0] | {'corroborated':False}])
        self.assertEqual(trace['supervision']['style_applied'], {})
        self.assertEqual(output.tobytes(), before)

    def test_style_trial_requires_a_measured_problem_and_must_pass_real_layout(self):
        source, output, regions, trace = self.page('small_text')
        snapshot = deepcopy(regions)
        model = Mock()
        model.ask.return_value = {'1':{'issue':'small_text','style':'clear'},'2':{'issue':'ok','style':'keep'}}
        hints = visual_direction.advise(model,source,output,visual_direction.candidates(regions,trace),trace)
        right = output.crop((420,0,840,440)).tobytes()
        _, _, issues = supervise_page(source,output,regions,[],trace,suggestions=hints,
                                      options={'post_ocr_budget':0,'supervision_retries':1})
        self.assertFalse(issues)
        self.assertEqual(snapshot,regions)
        self.assertEqual(model.ask.call_count,1)
        self.assertTrue(trace['supervision']['suggestions'][0]['corroborated'])
        self.assertEqual(trace['supervision']['style_applied']['r0']['preset'],'clear')
        self.assertEqual(trace['render'][0]['font_file'],'NotoSans-Variable.ttf')
        self.assertGreater(trace['render'][0]['font_px'],8)
        self.assertEqual(output.crop((420,0,840,440)).tobytes(),right)

    def test_unsupported_or_unrelated_style_does_not_override_text_or_user_choices(self):
        for preset, manual in [('impact',False), ('../../external.ttf',False), ('clear',True)]:
            source, output, regions, trace = self.page('small_text')
            regions[0]['manual_translation'] = manual
            before = output.tobytes()
            supervise_page(source,output,regions,[],trace,options={'post_ocr_budget':0},
                           suggestions=[{'region_id':'r0','code':'small_text','style':preset}])
            self.assertFalse(trace['supervision']['style_applied'])
            self.assertFalse(any('styles' in step for step in trace['supervision']['attempts']))
            if manual:
                self.assertEqual(output.tobytes(),before)

    def test_invalid_visual_contract_rejects_extra_parameters(self):
        source, output, regions, trace = self.page('small_text')
        model = Mock()
        model.ask.return_value = {'1':{'issue':'small_text','style':'clear','font_size':1},
                                  '2':{'issue':'ok','style':'keep'}}
        with self.assertRaises(visual_direction.TranslationError):
            visual_direction.advise(model, source, output, visual_direction.candidates(regions,trace), trace)

    def test_contrast_advice_must_improve_the_measured_ink(self):
        source, output, regions, trace = self.page('illegible')
        _, _, issues = supervise_page(source,output,regions,[],trace,options={'post_ocr_budget':0},
                                      suggestions=[{'region_id':'r0','code':'illegible','style':'contrast'}])
        self.assertFalse(issues)
        report = trace['supervision']
        before = next(r for r in report['initial'] if r['code']=='illegible')['measurements']['contrast']
        after = report['style_applied']['r0']['contrast_after']
        self.assertGreater(after,before)
        self.assertGreaterEqual(after,60)

    def test_failed_style_trial_does_not_touch_the_previous_page_or_exceed_budget(self):
        for budget in (1,2):
            source, output, regions, trace = self.page('small_text')
            before = output.tobytes()
            render = imaging.render_page
            def substitute(*args, **kwargs):
                result = render(*args, **kwargs)
                kwargs['trace']['render'][0]['font_file'] = 'wrong.ttf'
                return result
            with patch('app.visual_supervisor.imaging.render_page',side_effect=substitute):
                supervise_page(source,output,regions,[],trace,options={'post_ocr_budget':0,'supervision_retries':budget},
                               suggestions=[{'region_id':'r0','code':'small_text','style':'clear'}])
            report = trace['supervision']
            self.assertFalse(report['style_applied'])
            self.assertEqual(len(report['attempts']),budget)
            self.assertEqual(report['attempts'][0]['result'],'style_unavailable')
            if budget == 1:
                self.assertEqual(output.tobytes(),before)
            else:
                self.assertEqual(report['attempts'][1]['result'],'accepted')

    def test_no_category_change_without_verified_local_quote(self):
        source, output, regions, trace = self.page('wrong_category')
        regions[0]['semantic_review']['evidence'] = 'Invented phrase'
        before = output.tobytes()
        self.assertIn('wrong_category', self.audit(source, output, regions, trace))
        self.assertEqual(trace['supervision']['reclassified'], {})
        self.assertEqual(output.tobytes(), before)

    def test_concise_variant_requires_verified_decision_for_the_same_region(self):
        for key in ('r1','r0'):
            source, output, regions, trace = self.page('small_text')
            regions[0].update(concise_translation='¡Abre ya!', concise_review={
                'verified': True, 'translation':'¡Abre ya!', 'decision':'correct', 'region_id':key})
            self.assertFalse(self.audit(source, output, regions, trace))
            self.assertEqual(trace['supervision']['concise_applied'], ['r0'] if key == 'r0' else [])

    def test_post_ocr_checks_final_ink_and_low_confidence_is_inconclusive(self):
        source, output, regions, trace = self.page('dark')
        with patch('app.imaging._ocr_engine') as engine:
            engine.return_value.side_effect = [(None, ['Open the gate!'], [.97]), (None, ['nada'], [.42])]
            measurements, issue = _post_ocr(output,trace['render'][0],regions[0],None)
            self.assertEqual(measurements['status'], 'different')
            self.assertEqual(issue['code'], 'source_ink')
            self.assertGreater(np.median(engine.return_value.call_args.args[0]), 180)
            measurements, issue = _post_ocr(output,trace['render'][0],regions[0],None)
            self.assertIsNone(issue)
            self.assertEqual(measurements['status'], 'unconfirmed')

    def test_ocr_contradiction_needs_verified_rereading_before_commit(self):
        source, output, regions, trace = self.page('small_text')
        before = output.tobytes()
        with patch('app.imaging._ocr_engine') as engine:
            engine.return_value.return_value = (None, ['Open the gate!'], [.97])
            self.assertIn('source_ink', self.audit(source,output,regions,trace,post_ocr_budget=1))
            self.assertEqual(engine.return_value.call_count,1)
        self.assertEqual(trace['supervision']['attempts'][0]['result'], 'ocr_unconfirmed')
        self.assertEqual(output.tobytes(), before)

    def test_real_renderer_keeps_clean_light_and_dark_pages_unchanged(self):
        from app.editorial_style import apply_editorial
        for polarity in ('white','dark'):
            source, _, regions, _ = self.page(polarity)
            apply_editorial(regions, {}, source.size)
            trace = {'_capture_layers':True}
            output, _ = imaging.render_page(source,regions,target_language='es',trace=trace,automatic_repair=True)
            with output:
                before = output.tobytes()
                self.assertFalse(self.audit(source,output,regions,trace))
                self.assertEqual(trace['supervision']['restored_pixels'],0)
                self.assertEqual(output.tobytes(), before)

    def test_moved_symbol_must_match_source_pixel_for_pixel(self):
        source, output, _, trace = self.page('missing_symbol')
        entry = trace['render'][0]
        src, dst = entry['symbol_boxes'][0], [210,155,235,180]
        entry.update(symbol_boxes=[dst], symbol_move={'source':src, 'destination':dst})
        with source.crop(src) as patch_icon:
            output.paste(patch_icon, dst)
        self.assertFalse(list(_symbol_damage(source, output, entry)))
        output.putpixel((222,166), (0,0,0))
        self.assertEqual(list(_symbol_damage(source, output, entry)), [tuple(dst)])
        entry['symbol_move']['source'] = [310,236,334,261]
        self.assertTrue(list(_symbol_damage(source, output, entry)))

    def test_budget_and_checkpoint_cancel_retries(self):
        data = self.page('small_text')
        original, output, regions, trace = data
        previous = output.tobytes()
        def stop():
            raise RuntimeError('paused')
        with self.assertRaisesRegex(RuntimeError, 'paused'):
            supervise_page(original, output, regions, [], trace, checkpoint=stop)
        self.assertEqual(output.tobytes(), previous)


class CoverageTests(unittest.TestCase):
    def test_unread_dark_balloon_uses_two_inverted_views(self):
        with Image.new('RGB', (800,500),'white') as white, ImageOps.invert(white) as dark:
            ImageDraw.Draw(dark).text((400,218),'OPEN THE GATE',fill='white',anchor='mm',
                                     font=ImageFont.truetype(str(FONT),30))
            finding = {'code':'unread_balloon','box':[202,126,587,302],'polarity':'dark'}
            with patch('app.imaging.detect_regions', side_effect=_locator(['OPEN THE GATE']*2)) as read:
                recovered, attempts = recover_missing_regions(dark, [], [finding], reading_order='ltr',
                                                              source_language='en', budget=0)
                self.assertFalse(attempts)
                recovered, attempts = recover_missing_regions(dark, [], [finding], reading_order='ltr',
                                                              source_language='en', budget=1)
            self.assertEqual(read.call_count, 2)
            self.assertEqual(attempts[0]['polarity'], 'dark')
            self.assertEqual(recovered[0]['original'], 'OPEN THE GATE')

    def test_empty_ocr_is_replaced_in_place_but_explicit_preservation_is_respected(self):
        source, output, regions, _ = fixture('white')
        self.addCleanup(source.close)
        self.addCleanup(output.close)
        regions[0].update(original='', translation='', editorial_preserve=True)
        missing, = include_omissions([],inventory(source,regions))
        self.assertEqual(missing['replace_empty'], 'r0')
        def read(view, direction, language, *, hybrid):
            # Ignore the known frame of the test balloon.
            array = np.asarray(view.convert('L')).copy()
            array[:int(view.height*.35)] = array[int(view.height*.65):] = 255
            array[:,:int(view.width*.24)] = array[:,int(view.width*.76):] = 255
            with Image.fromarray(array) as center:
                return _locator(['Open the gate!'])(center,direction,language,hybrid=hybrid)
        with patch('app.imaging.detect_regions', side_effect=read):
            replacements, attempts = recover_missing_regions(source,regions,[missing],
                                                             reading_order='ltr', source_language='en')
        self.assertEqual(len(replacements),1,attempts)
        merged = merge_recovered_regions(regions,replacements,source.size,'ltr')
        self.assertEqual([r['id'] for r in merged], ['r0','r1'])
        self.assertEqual(merged[0]['original'], 'Open the gate!')
        self.assertIs(merged[1],regions[1])
        regions[0]['skip'] = True
        self.assertFalse(include_omissions([], inventory(source,regions)))

    def test_unread_fragment_requires_distinct_ink_and_ignores_dots(self):
        source, output, regions, _ = fixture('white')
        self.addCleanup(source.close)
        self.addCleanup(output.close)
        draw = ImageDraw.Draw(source)
        for x in (204,215,226):
            draw.ellipse((x-2,253,x+2,257),fill='black')
        self.assertFalse(include_omissions([], inventory(source,regions)))
        draw.text((215,168), 'SECOND LINE',fill='black',anchor='mm',font=ImageFont.truetype(str(FONT),20))
        missing, = include_omissions([],inventory(source,regions))
        self.assertTrue(missing['fragment'])


if __name__ == '__main__':
    unittest.main()
