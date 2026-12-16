"""Deterministic retry checks with temporary page state and no model processes."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from app import editorial_pipeline, visual_supervisor
from app.scene_model import TranslationError
from app.store import Store
from app.worker import Interrupted, Work
from tests.quality_supervision import fixture


class VisualAdviceTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory(prefix='mika-visual-')))
        source = root / 'story'
        source.mkdir()
        (source / 'a.png').write_bytes(b'fingerprint only')
        store = Store(root / 'library')
        project, _ = store.add(source, ['a.png'])
        self.work = Mock(store=store, identifier=project)
        self.work.monitor.sample.return_value = {'ram_free': 8000}
        self.page = store.page(project, 1)
        self.page['regions'] = [dict(id='r0', original='Wait!', translation='¡Espera!',
                                     kind='dialogue', box=[5, 5, 60, 30], review=['Revisar'])]
        self.page['diagnostics'] = {'editorial_exceptions':['Escena · conservada'],
                                    'render':[{'region_id':'r0', 'font_px':14}]}
        self.size = self.enterContext(patch.object(editorial_pipeline, 'choose_size', return_value='2B'))
        self.session = self.enterContext(patch.object(editorial_pipeline, 'session'))
        self.session.return_value.__enter__.return_value = Mock(model_path=Path('fake.gguf'))
        self.advice = self.enterContext(patch('app.visual_direction.advise'))
        self.suggestion = [{'region_id':'r0', 'code':'small_text'}]
        self.advice.return_value = self.suggestion

    def consult(self, **options):
        return editorial_pipeline.visual_pass(self.work, options, self.page['diagnostics'], None, None,
                                              self.page['regions'], page=self.page)

    def recompose(self):
        store, project = self.work.store, self.work.identifier
        revision = self.page['revision']
        self.assertTrue(store.checkpoint(project, 1, revision, dict(
            regions=self.page['regions'], diagnostics=self.page['diagnostics'],
            phase='review', translated_image='prior.png')))
        self.assertTrue(store.request_render(project, 1, revision))
        self.page = store.page(project, 1)

    def test_invalid_reply_uses_one_attempt_and_explicit_recompose_can_retry(self):
        self.advice.side_effect = [TranslationError('Respuesta inválida'), self.suggestion]
        self.assertEqual(self.consult(), [])
        self.assertNotIn('visual_direction', self.page['diagnostics'])
        self.assertEqual(len(self.page['diagnostics']['editorial_exceptions']), 2)
        self.assertEqual(self.consult(), [])
        self.advice.assert_called_once()
        self.recompose()
        self.assertEqual(self.consult(), self.suggestion)
        self.assertEqual(self.page['diagnostics']['editorial_exceptions'], ['Escena · conservada'])
        self.assertTrue(self.page['diagnostics']['visual_direction']['image'])
        self.assertEqual(self.consult(), self.suggestion)
        self.assertEqual(self.advice.call_count, 2)

    def test_memory_recovery_after_text_only_pass_is_not_cached_as_vision(self):
        self.page['diagnostics']['composition'] = [{'region_id':'r0','request_concise':True}]
        self.size.side_effect = [None, '2B']
        with patch.object(editorial_pipeline, 'review_batch', return_value={'r0':{'verified':False}}) as review:
            self.assertEqual(self.consult(), [])
            self.advice.assert_not_called()
            self.assertEqual(self.page['diagnostics']['visual_attempts'], [])
            self.assertEqual(self.consult(), self.suggestion)
            review.assert_called_once()
        self.assertEqual(self.page['diagnostics']['editorial_exceptions'], ['Escena · conservada'])
        self.advice.assert_called_once()

    def test_successful_empty_result_is_cached_but_a_changed_render_is_new_input(self):
        self.advice.side_effect = [[], self.suggestion]
        self.assertEqual(self.consult(), [])
        self.recompose()
        self.assertEqual(self.consult(), [])
        self.advice.assert_called_once()
        self.page['diagnostics']['render'][0]['font_px'] += 2
        self.assertEqual(self.consult(), self.suggestion)
        self.assertEqual(self.consult(visual_budget=0), [])
        self.assertEqual(self.advice.call_count, 2)

    def test_edit_resolving_the_risk_retires_only_obsolete_visual_errors(self):
        self.advice.side_effect = TranslationError('Respuesta inválida')
        self.assertEqual(self.consult(), [])
        self.page['diagnostics']['editorial_exceptions'].append('Ajuste de extensión · pendiente')
        self.page['regions'][0]['review'] = []
        self.recompose()
        self.assertEqual(self.consult(), [])
        self.assertEqual(self.page['diagnostics']['editorial_exceptions'], ['Escena · conservada'])
        self.advice.assert_called_once()


class VisualCheckpointTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory(prefix='mika-visual-pause-')))
        folder = root / 'story'
        folder.mkdir()
        source, output, rows, _ = fixture('white')
        output.close()
        self.source = self.enterContext(source)
        source.save(folder / 'a.png')
        rows[0]['review'] = ['Revisar']
        self.store = Store(root / 'library')
        self.project, _ = self.store.add(folder, ['a.png'], {'post_ocr_budget':0, 'recovery_budget':0})
        self.store.status(self.project, 'running')
        page = self.store.page(self.project, 1)
        self.assertTrue(self.store.checkpoint(self.project, 1, page['revision'], {
            'regions':rows, 'phase':'translated', 'diagnostics':{'semantic':{'verified':2}}}))
        monitor = self.enterContext(patch('app.worker.Monitor')).return_value
        monitor.sample.return_value = dict(ram_free=8000, vram_free=2600, gpu_temperature=52)
        self.enterContext(patch.object(Work, 'prepare_repair', side_effect=AssertionError('Unexpected model')))
        self.enterContext(patch.object(editorial_pipeline, 'choose_size', return_value='4B'))
        self.model = self.enterContext(patch.object(editorial_pipeline, 'SceneModel'))
        self.model.return_value.model_path = Path('fake.gguf')
        self.model.return_value.calls = []
        self.model.return_value.backend = 'cpu'
        self.advice = self.enterContext(patch('app.visual_direction.advise', return_value=[]))
        self.worker = Work(self.store, self.project)

    def interrupt(self):
        with self.assertRaises(Interrupted):
            self.worker.render(self.store.page(self.project, 1), image=self.source)
        self.assertIsNone(self.worker.editorial_engine)
        self.model.return_value.__exit__.assert_called_once()
        saved = self.store.page(self.project, 1)
        self.assertEqual(saved['phase'], 'rendering')
        self.assertFalse(saved['translated_image'])
        self.assertEqual(saved['diagnostics']['semantic'], {'verified':2})
        self.assertFalse({'_layers', '_capture_layers', 'render', 'composition', 'supervision'}
                         .intersection(saved['diagnostics']))
        return saved

    def resume(self):
        reopened = Store(self.store.directory)
        reopened.recover()
        reopened.status(self.project, 'running')
        self.advice.side_effect = None
        Work(reopened, self.project).render(reopened.page(self.project, 1), image=self.source)
        saved = reopened.page(self.project, 1)
        self.assertIn(saved['phase'], ('done', 'review'))
        self.assertTrue(Path(saved['translated_image']).is_file())
        self.assertTrue(saved['diagnostics']['supervision']['exact_layers'])
        return saved

    def test_pause_after_completed_advice_does_not_repeat_inference(self):
        def pause(*_):
            self.store.status(self.project, 'pausing', ('running',))
            return [{'region_id':'r0', 'code':'small_text'}]
        self.advice.side_effect = pause
        saved = self.interrupt()
        decision = saved['diagnostics']['visual_direction']
        self.assertEqual(saved['diagnostics']['visual_attempts'], [decision['input_hash']])
        restored = self.resume()
        self.assertEqual(restored['diagnostics']['visual_direction'], decision)
        self.assertEqual(restored['diagnostics']['supervision']['suggestions'][0]['region_id'], 'r0')
        self.advice.assert_called_once()
        self.model.assert_called_once()

    def test_interrupted_reply_never_consumes_the_only_attempt(self):
        def abort(*_):
            self.store.status(self.project, 'pausing', ('running',))
            self.worker.check()
        self.advice.side_effect = abort
        saved = self.interrupt()
        self.assertNotIn('visual_direction', saved['diagnostics'])
        self.assertEqual(saved['diagnostics']['visual_attempts'], [])
        restored = self.resume()
        self.assertTrue(restored['diagnostics']['visual_direction']['image'])
        self.assertEqual(self.advice.call_count, 2)

    def test_invalid_reply_is_counted_even_when_paused_before_audit(self):
        def fail(*_):
            self.store.status(self.project, 'pausing', ('running',))
            raise TranslationError('Respuesta inválida')
        self.advice.side_effect = fail
        saved = self.interrupt()
        self.assertNotIn('visual_direction', saved['diagnostics'])
        self.assertEqual(len(saved['diagnostics']['visual_attempts']), 1)
        restored = self.resume()
        self.assertIn('Dirección visual · Respuesta inválida', restored['warnings'])
        self.advice.assert_called_once()

    def test_pause_while_shortening_preserves_visual_advice_and_resumes_only_text(self):
        from app import imaging
        compose = imaging.render_page
        def request_shorter(*args, **kwargs):
            result = compose(*args, **kwargs)
            kwargs['trace']['composition'][0]['request_concise'] = True
            return result
        def pause(*_, **kwargs):
            self.assertTrue(kwargs['concise'])
            self.store.status(self.project, 'pausing', ('running',))
            self.worker.check()
        with patch.object(imaging, 'render_page', side_effect=request_shorter), \
                patch.object(editorial_pipeline, 'review_batch', side_effect=pause) as shorten:
            saved = self.interrupt()
            decision = saved['diagnostics']['visual_direction']
            self.assertNotIn('concise_input', saved['diagnostics'])
            shorten.side_effect = None
            shorten.return_value = {'r0':{'verified':False}}
            restored = self.resume()
        self.assertEqual(restored['diagnostics']['concise_input'], decision['input_hash'])
        self.assertEqual([call.kwargs['vision'] for call in self.model.call_args_list], [True,False])
        self.assertEqual(shorten.call_count, 2)
        self.advice.assert_called_once()


class ConfirmationBudgetTests(unittest.TestCase):
    def setUp(self):
        self.source, self.output, self.regions, self.trace = fixture('small_text')
        self.addCleanup(self.source.close)
        self.addCleanup(self.output.close)
        # The renderer can fit this approved text in one line on retry.
        self.regions[0]['translation'] = self.trace['render'][0]['rendered_text'] = '¡Ábrela!'
        self.trace['render'][1]['recovered'] = True
        self.ocr = self.enterContext(patch('app.imaging._ocr_engine')).return_value

    def supervise(self, limit, retries=2):
        _, _, findings = visual_supervisor.supervise_page(
            self.source, self.output, self.regions, [], self.trace,
            options={'post_ocr_budget':limit, 'supervision_retries':retries})
        return {item['code'] for item in findings}

    def test_dispute_reserves_confirmation_ahead_of_lower_risk_region(self):
        self.ocr.side_effect = [(None, ['Open the gate!'], [.99]), (None, ['¡Ábrela!'], [.99])]
        self.assertNotIn('source_ink', self.supervise(2))
        report = self.trace['supervision']
        self.assertEqual([row['region_id'] for row in report['post_ocr']], ['r0', 'r0'])
        self.assertEqual(report['post_ocr'][1]['stage'], 'retry')
        self.assertEqual(report['recovered'], ['r0'])
        self.assertEqual(self.ocr.call_count, 2)

    def test_another_contradiction_cannot_replace_previous_composition(self):
        before = self.output.tobytes()
        self.ocr.return_value = (None, ['Open the gate!'], [.99])
        self.assertIn('source_ink', self.supervise(2))
        self.assertEqual(self.trace['supervision']['attempts'][0]['result'], 'ocr_unconfirmed')
        self.assertEqual(self.output.tobytes(), before)
        self.assertEqual(self.ocr.call_count, 2)

    def test_insufficient_confirmation_budget_preserves_pixels_without_rendering(self):
        before = self.output.tobytes()
        self.ocr.return_value = (None, ['Open the gate!'], [.99])
        with patch.object(visual_supervisor, '_render_candidate') as render:
            self.assertIn('source_ink', self.supervise(1))
            render.assert_not_called()
        self.assertEqual(self.trace['supervision']['attempts'][0]['result'], 'ocr_unconfirmed')
        self.assertEqual(self.output.tobytes(), before)
        self.assertEqual(self.ocr.call_count, 1)

    def test_without_retries_both_initial_lines_are_read(self):
        self.ocr.side_effect = [(None, ['Open the gate!'], [.99]), (None, ['¡Espérame!'], [.99])]
        self.assertIn('source_ink', self.supervise(2, retries=0))
        report = self.trace['supervision']
        self.assertEqual([row['region_id'] for row in report['post_ocr']], ['r0', 'r1'])
        self.assertFalse(report['attempts'])
