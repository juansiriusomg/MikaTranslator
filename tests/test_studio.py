from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication

from app.exporting import export
from app.imaging import inspect_source
from app.store import Store
from app.ui import Studio
from app.worker import ResourcePause, Work
from tests.fixtures import JAPANESE_HORIZONTAL, JAPANESE_VERTICAL, create_fixtures


class StudioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='mika-test-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.fixtures = create_fixtures(self.root / 'input')
        self.store = Store(self.root / 'app-data')

    def add(self, key='multi_pdf', options=None):
        source = self.fixtures[key]
        return self.store.add(source, inspect_source(source), options)[0]

    def wait_qt(self, check, limit=12):
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline:
            self.app.processEvents()
            if check():
                return
            time.sleep(0.025)
        self.fail('El resultado no se actualizó antes del límite.')

    def test_recovery_keeps_confirmed_page_and_user_edits(self):
        project = self.add()
        self.assertFalse(self.store.add(self.fixtures['multi_pdf'], ['0', '1'])[1])
        self.store.status(project, 'running')
        self.store.checkpoint(project, 1, 0, {'phase': 'done', 'regions': [{'id': 'finished'}]})
        self.store.checkpoint(project, 2, 0, {'phase': 'translating'})
        self.store.recover()
        self.assertEqual(self.store.project(project)['status'], 'paused')
        self.assertEqual(self.store.page(project, 1)['phase'], 'done')
        self.assertEqual(self.store.page(project, 2)['phase'], 'ocr')
        self.store.edit_regions(project, 2, [{'id': 'corrected', 'translation': 'Revisión', 'manual_translation': True}])
        self.assertFalse(self.store.checkpoint(project, 2, 0, {'phase': 'done'}))
        self.assertTrue(self.store.undo(project, 2))
        self.assertEqual(self.store.page(project, 2)['regions'], [])
        self.assertTrue(self.store.undo(project, 2, True))
        self.assertEqual(self.store.page(project, 2)['regions'][0]['translation'], 'Revisión')

    def test_running_pressure_reports_the_resource_that_triggered_pause(self):
        project = self.add('single_pdf')
        self.store.status(project, 'running')
        worker = Work(self.store, project)
        worker.translator = Mock(backend='vulkan')
        worker.monitor = Mock()
        worker.monitor.sample.side_effect = [
            {'ram_free': 2800, 'gpu_temperature': 61, 'vram_free': 231},
            {'ram_free': 2798, 'gpu_temperature': 62, 'vram_free': 218},
        ]
        worker.check()
        worker.last_sample = 0
        with self.assertRaisesRegex(ResourcePause, '218 MiB de VRAM libre'):
            worker.check()

    def test_window_inspects_detections_masks_and_clean_background(self):
        project = self.add('english_png')
        regions = [{'id': 'r0001', 'original': 'We found the key. Keep it safe.',
                    'translation': 'Encontramos la llave. Guárdala bien.',
                    'box': [215, 130, 775, 330], 'language': 'en', 'kind': 'dialogue'}]
        diagnostic = {'detection': {'detections': [
            {'id': 'd0001', 'source': 'principal', 'box': regions[0]['box'],
             'polygon': [[215, 130], [775, 130], [775, 330], [215, 330]],
             'status': 'kept', 'text': regions[0]['original']}]}}
        self.store.checkpoint(project, 1, 0, {'phase': 'translated', 'regions': regions, 'diagnostics': diagnostic})
        worker = Work(self.store, project)
        worker.validate_source()
        worker.render(self.store.page(project, 1))
        self.assertTrue(self.store.page(project, 1)['diagnostics']['render'])
        window = Studio(self.store)
        self.addCleanup(window.close)
        self.wait_qt(lambda: window.original is not None and window.translated is not None)
        for mode in ('detections', 'masks'):
            window.display_mode.setCurrentIndex(window.display_mode.findData(mode))
            tooltips = [item.toolTip() for item in window.viewer.left.scene().items() if item.toolTip()]
            self.assertTrue(tooltips, mode)
        window.display_mode.setCurrentIndex(window.display_mode.findData('background'))
        self.wait_qt(lambda: getattr(window, 'background_image', None) is not None)
        self.assertNotEqual(window.background_image, window.translated)
        for requested, stored in ((14, 14), (0, 0), (-1, None)):
            window.gpu_layers.setValue(requested)
            window.apply_settings()
            self.assertEqual(self.store.project(project)['options']['gpu_layers'], stored)

    def test_window_import_preview_and_worker_partial_export(self):
        window = Studio(self.store)
        self.addCleanup(window.close)
        window.show()
        source = self.fixtures['multi_pdf']
        source_content = source.read_bytes()
        window.import_paths([str(source)])
        self.wait_qt(lambda: window.original is not None)
        self.assertEqual(window.pages.count(), 2)
        self.assertEqual(window.title.text(), 'mixed')
        project = window.project_id
        # Exact glossary entries intentionally exercise the integration independently of model memory.
        self.store.remember(project, 'We found the key.\nKeep it safe.', 'Encontramos la llave. Cuídala.')
        self.store.remember(project, JAPANESE_HORIZONTAL, 'Encontré la llave.')
        self.store.remember(project, JAPANESE_VERTICAL, 'Cuídala mucho.')
        window.start_job()
        self.wait_qt(lambda: window.translated is not None, limit=35)
        output = self.root / 'export.pdf'
        self.assertGreaterEqual(export(self.store, project, output, 'pdf'), 1)
        self.wait_qt(lambda: self.store.project(project)['status'] in ('done', 'review', 'error'), limit=35)
        self.assertIn(self.store.project(project)['status'], ('done', 'review'))
        self.assertEqual(export(self.store, project, output, 'pdf'), 2)
        self.assertEqual(inspect_source(output), ['0', '1'])
        self.assertEqual(export(self.store, project, self.root / 'output.cbz', 'cbz'), 2)
        self.assertEqual(export(self.store, project, self.root / 'png', 'png'), 2)
        self.assertEqual(export(self.store, project, self.root / 'jpg', 'jpg'), 2)
        self.assertEqual(export(self.store, project, self.root / 'texts.json', 'json'), 2)
        self.assertIn('Cuídala', (self.root / 'texts.json').read_text(encoding='utf-8'))
        self.assertEqual(source.read_bytes(), source_content)
        with self.assertRaises(ValueError):
            export(self.store, project, source, 'pdf')
        window.step(1)
        self.wait_qt(lambda: window.page_number == 2 and window.translated is not None)
        self.assertEqual(window.editor.list.count(), 2)

    def test_pause_during_ocr_preserves_checkpoint(self):
        project = self.add('single_pdf')
        self.store.status(project, 'queued')

        def recognize(*args, **options):
            self.store.status(project, 'pausing', ('running',))
            return [{'id': 'kept', 'original': 'Original'}]

        with patch('app.worker.imaging.detect_regions', side_effect=recognize):
            Work(self.store, project).run()
        self.assertEqual(self.store.project(project)['status'], 'paused')
        result = self.store.page(project, 1)
        self.assertEqual(result['phase'], 'ocr')
        self.assertEqual(result['regions'][0]['id'], 'kept')

    def test_ui_pause_releases_worker_and_resumes(self):
        window = Studio(self.store)
        self.addCleanup(window.close)
        window.import_paths([str(self.fixtures['single_pdf'])])
        self.wait_qt(lambda: window.project_id is not None)
        project = window.project_id
        self.store.remember(project, 'We found the key.\nKeep it safe.', 'Encontramos la llave. Cuídala.')
        window.start_job()
        self.wait_qt(lambda: self.store.page(project, 1)['phase'] == 'detecting', limit=14)
        window.request_interrupt('pausing')
        self.wait_qt(lambda: window.worker_id is None, limit=25)
        self.assertEqual(self.store.project(project)['status'], 'paused')
        self.assertIn(self.store.page(project, 1)['phase'], ('ocr', 'translated'))
        window.start_job()
        self.wait_qt(lambda: window.worker_id is None and self.store.project(project)['status'] in ('done', 'review'), limit=25)
        self.assertTrue(Path(self.store.page(project, 1)['translated_image']).is_file())

    def test_edit_keeps_new_checkpoint_from_other_region(self):
        project = self.add('single_pdf')
        baseline = [{'id': 'a', 'original': 'Key'}, {'id': 'b', 'original': 'Door'}]
        checkpoint = [baseline[0], baseline[1] | {'translation': 'Puerta'}]
        self.store.checkpoint(project, 1, 0, {'phase': 'translating', 'regions': checkpoint})
        revised = [baseline[0] | {'translation': 'Llave', 'manual_translation': True}, baseline[1]]
        self.store.edit_regions(project, 1, revised, baseline=baseline, expected_revision=0)
        self.assertEqual([r['translation'] for r in self.store.page(project, 1)['regions']], ['Llave', 'Puerta'])

    def test_persistent_queue_respects_priority_and_completes_next_work(self):
        fixture_keys = ('single_pdf', 'english_png')
        first, second = (self.add(key) for key in fixture_keys)
        for identifier in (first, second):
            self.store.remember(identifier, 'We found the key.\nKeep it safe.', 'Encontramos la llave. Cuídala.')
        window = Studio(self.store)
        self.addCleanup(window.close)
        window.set_queue_hold(True)
        self.store.status(first, 'queued')
        self.store.status(second, 'queued')
        self.store.rank(second, True)
        window.tick()
        self.assertIsNone(window.worker_id)
        self.assertEqual(self.store.next_job(), second)
        self.assertTrue(Store(self.store.directory).settings()['queue_hold'])
        window.set_queue_hold(False)
        window.tick()
        self.wait_qt(lambda: all(self.store.project(i)['status'] in ('done', 'review') for i in (first, second))
                     and window.worker_id is None, limit=35)
        runs = [event['project_id'] for event in reversed(self.store.events()) if event['kind'] == 'running']
        self.assertEqual(runs, [second, first])

    def test_changed_source_cannot_mix_with_prior_checkpoints(self):
        project = self.add('single_pdf')
        source = self.fixtures['single_pdf']
        baseline = source.read_bytes()
        source.write_bytes(baseline + b'\n')
        self.store.status(project, 'queued')
        Work(self.store, project).run()
        self.assertEqual(self.store.project(project)['status'], 'error')
        self.assertEqual(self.store.page(project, 1)['phase'], 'pending')
        self.assertIn('original', self.store.project(project)['message'])

    def test_dialogue_memory_tracks_saved_and_edited_segments(self):
        project = self.add('multi_pdf')
        region = {'id': 'first', 'original': 'Keep the bronze latch closed.', 'translation': 'Cierra el pestillo.'}
        self.store.checkpoint(project, 1, 0, {'phase': 'done', 'regions': [region]})
        self.assertEqual(self.store.search_dialogues(project, 3, {'bronze'})[0]['region'], 'first')
        edited = region | {'original': 'Keep the silver latch closed.', 'translation': 'Mantén cerrado el pestillo de plata.'}
        self.store.edit_regions(project, 1, [edited])
        self.assertFalse(self.store.search_dialogues(project, 3, {'bronze'}))
        self.assertEqual(self.store.search_dialogues(project, 3, {'silver'})[0]['translation'], edited['translation'])

    def test_approval_preserves_warning_history_and_expires_on_edit(self):
        project = self.add('single_pdf')
        self.store.checkpoint(project, 1, 0, {'phase': 'review', 'warnings': ['Texto pequeño'], 'translated_image': 'synthetic.png'})
        self.store.status(project, 'review')
        self.assertFalse(self.store.approve_page(project, 1, 1))
        self.assertTrue(self.store.approve_page(project, 1, 0))
        self.assertEqual(self.store.project(project)['status'], 'done')
        page = self.store.page(project, 1)
        self.assertIsNotNone(page['approved'])
        self.assertEqual(page['warnings'], ['Texto pequeño'])
        self.store.edit_regions(project, 1, [{'id': 'edited', 'translation': 'Prueba'}])
        self.assertIsNone(self.store.page(project, 1)['approved'])

    def test_quality_keeps_loaded_engine_when_the_model_uses_available_ram(self):
        project = self.add('single_pdf')
        self.store.status(project, 'running')
        work = Work(self.store, project)
        work.monitor = Mock()
        work.monitor.sample.side_effect = [{'ram_free': 5000}, {'ram_free': 2700}]
        engine = MagicMock(pid=1240, backend='cpu', model_path=Path('hy.gguf'))
        with patch('app.worker.Translator', return_value=engine) as translator, patch('app.translation.LightTranslator') as light:
            settings = self.store.project(project)['options']
            self.assertIs(work.model(settings, 'ja', 'es'), engine)
            self.assertIs(work.model(settings, 'unknown', 'es'), engine)
            self.assertIs(work.model(settings, 'ja', 'es'), engine)
        translator.assert_called_once()
        light.assert_not_called()
        self.assertEqual(work.monitor.sample.call_count, 1)

    def test_unknown_source_reuses_loaded_route_but_confirmed_english_switches(self):
        project = self.add('single_pdf')
        self.store.status(project, 'running')
        work = Work(self.store, project)
        work.monitor = Mock()
        work.monitor.sample.return_value = {'ram_free': 7000}
        japanese = MagicMock(pid=1010, backend='cpu', model_path=Path('japanese.gguf'))
        general = MagicMock(pid=2020, backend='cpu', model_path=Path('general.gguf'))
        with (patch('app.worker.DEFAULT_JAPANESE_MODEL') as installed,
              patch('app.worker.Translator', side_effect=(japanese,general)) as engine):
            installed.is_file.return_value = True
            settings = work.job['options']
            self.assertIs(work.model(settings,'ja','es'), japanese)
            self.assertIs(work.model(settings,'unknown','es'), japanese)
            self.assertIs(work.model(settings,'en','es'), general)
            self.assertIs(work.model(settings,'unknown','es'), general)
        self.assertEqual(engine.call_count,2)
        japanese.__exit__.assert_called_once()
        general.__exit__.assert_not_called()

    def test_quality_reports_missing_ram_without_opening_light_model(self):
        project = self.add('single_pdf')
        work = Work(self.store, project)
        work.monitor = Mock()
        work.monitor.sample.return_value = {'ram_free': 3740}
        with patch('app.worker.Translator') as translator, patch('app.translation.LightTranslator') as light:
            with self.assertRaisesRegex(ResourcePause, '3740.*4300'):
                work.model(self.store.project(project)['options'], 'ja', 'es')
        translator.assert_not_called()
        light.assert_not_called()

    def test_short_unreadable_ocr_and_ellipsis_do_not_request_a_model(self):
        project = self.add('single_pdf')
        self.store.status(project, 'running')
        regions = [{'id': 'uncertain', 'original': 'eo', 'confidence': 0.45, 'language': 'unknown'},
                   {'id': 'dots', 'original': '……', 'confidence': 0.98, 'language': 'unknown'}]
        self.store.checkpoint(project, 1, 0, {'phase': 'ocr', 'regions': regions})
        work = Work(self.store, project)
        with patch.object(work, 'model') as engine:
            work.translate(self.store.page(project, 1), work.job['options'])
        engine.assert_not_called()
        result = self.store.page(project, 1)['regions']
        self.assertIn('OCR breve', result[0]['review'][0])
        self.assertTrue(result[1]['skip'])
        self.assertEqual(result[1]['translation'], '……')

    def test_recompose_keeps_saved_translation_and_previous_image(self):
        project = self.add('single_pdf')
        data = {'id': 'line', 'original': 'Key', 'translation': 'Llave', 'manual_translation': True}
        self.store.checkpoint(project, 1, 0, {'phase': 'done', 'regions': [data], 'translated_image': 'old.png'})
        self.assertTrue(self.store.request_render(project, 1, 0))
        self.assertFalse(self.store.request_render(project, 1, 0))
        page = self.store.page(project, 1)
        self.assertEqual((page['phase'], page['translated_image'], page['regions']), ('translated', 'old.png', [data]))

    def test_recompose_button_updates_a_paused_page_without_resuming_queue(self):
        project = self.add('english_png')
        previous = self.store.illustration(project) / 'previous.png'
        previous.write_bytes(self.fixtures['english_png'].read_bytes())
        source = {'id': 'region', 'box': [215, 130, 775, 330], 'original': 'We found the key.', 'translation': 'Encontramos la llave.',
                  'language': 'en', 'kind': 'dialogue', 'manual_translation': True}
        self.store.checkpoint(project, 1, 0, {'phase': 'done', 'regions': [source], 'translated_image': str(previous)})
        self.store.status(project, 'paused')
        window = Studio(self.store)
        self.addCleanup(window.close)
        window.editor.recompose_button.click()
        self.wait_qt(lambda: self.store.page(project, 1)['translated_image'] != str(previous), limit=10)
        page = self.store.page(project, 1)
        self.assertEqual(self.store.project(project)['status'], 'paused')
        self.assertEqual(page['regions'], [source])
        self.assertIsNone(window.worker_id)
        self.assertTrue(previous.is_file())

    def test_pdf_chapters_follow_bookmark_destinations_and_selected_pages(self):
        source = self.root / 'chapters.pdf'
        objects = [b'<< /Type /Catalog /Pages 2 0 R /Outlines 6 0 R >>',
                   b'<< /Type /Pages /Kids [3 0 R 4 0 R 5 0 R] /Count 3 >>',
                   *[b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 450] >>'] * 3,
                   b'<< /Type /Outlines /First 7 0 R /Last 8 0 R /Count 2 >>',
                   b'<< /Title (First chapter) /Parent 6 0 R /Next 8 0 R /Dest [3 0 R /Fit] >>',
                   b'<< /Title (Second chapter) /Parent 6 0 R /Prev 7 0 R /Dest [5 0 R /Fit] >>']
        data = bytearray(b'%PDF-1.4\n')
        offsets = []
        for number, payload in enumerate(objects, 1):
            offsets.append(len(data))
            data.extend(f'{number} 0 obj\n'.encode('ascii') + payload + b'\nendobj\n')
        xref = len(data)
        data.extend(b'xref\n0 9\n0000000000 65535 f \n')
        for offset in offsets:
            data.extend(f'{offset:010d} 00000 n \n'.encode('ascii'))
        data.extend(f'trailer\n<< /Size 9 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode('ascii'))
        source.write_bytes(data)
        identifier, _ = self.store.add(source, ['1', '2'])
        self.assertEqual([page['chapter'] for page in self.store.pages(identifier)], ['First chapter', 'Second chapter'])
        window = Studio(self.store)
        self.addCleanup(window.close)
        window.chapter_picker.setCurrentIndex(2)
        window.jump_chapter()
        self.assertEqual(window.page_number, 2)

    def test_emergency_keeps_published_page_and_pauses_queue(self):
        identifier = self.add('multi_pdf')
        data = self.fixtures['english_png'].read_bytes()
        output = self.store.illustration(identifier) / 'first.png'
        output.write_bytes(data)
        self.store.checkpoint(identifier, 1, 0, {'phase': 'done', 'translated_image': str(output)})
        window = Studio(self.store)
        self.addCleanup(window.close)
        window.start_job()
        self.wait_qt(lambda: self.store.page(identifier, 2)['phase'] == 'detecting', limit=16)
        window.emergency()
        self.wait_qt(lambda: window.worker_id is None, limit=16)
        self.assertEqual(self.store.project(identifier)['status'], 'stopped')
        self.assertTrue(self.store.settings()['queue_hold'])
        self.assertEqual(self.store.page(identifier, 1)['phase'], 'done')
        self.assertEqual(output.read_bytes(), data)

    def test_export_refuses_another_work_and_database(self):
        project = self.add('single_pdf')
        self.add('multi_pdf')
        for path in (self.fixtures['multi_pdf'], self.store.db_path):
            baseline = path.read_bytes()
            with self.assertRaises(ValueError):
                export(self.store, project, path, 'pdf')
            self.assertEqual(path.read_bytes(), baseline)


if __name__ == '__main__':
    unittest.main(verbosity=2)
