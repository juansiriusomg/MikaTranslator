from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from app.imaging import inspect_source
from app.store import Store
from app.worker import Work, weak_art_ocr


def art_reading(identifier='weak', original='F8s', **updates):
    return {
        'id': identifier, 'original': original, 'raw_ocr': original, 'language': 'ja', 'panel_id': None,
        'kind': 'art_text', 'background': 'complex', 'confidence': .37,
        'box': [16, 16, 91, 83], 'glyph_boxes': [[16, 16, 91, 83]],
    } | updates


class WeakArtPolicyTests(unittest.TestCase):
    def test_requires_multiple_signals_and_does_not_override_user_or_corroboration(self):
        options = {'source': 'ja'}
        self.assertTrue(weak_art_ocr(art_reading(), options, {}))
        self.assertFalse(weak_art_ocr(art_reading(), {'source': 'auto'}, {}))
        self.assertFalse(weak_art_ocr(art_reading(), options, {'F8s': 'Confirmado'}))
        cast = options | {'characters': [{'name': 'Max', 'aliases': ['MAX']}, {'name': 'Ai', 'aliases': ['愛']}]}
        self.assertFalse(weak_art_ocr(art_reading(original='MAX'), cast, {}))
        self.assertFalse(weak_art_ocr(art_reading(original='AI'), cast, {}))
        for update in (
            {'language': 'en'}, {'raw_ocr': 'F6s'}, {'manual_translation': True}, {'manual': True},
            {'background': 'uniform_light'}, {'panel_id': 'box-a'}, {'ocr_candidate': 'f8s'},
            {'kind': 'sfx'}, {'kind': 'sign'}, {'kind': 'dialogue'}, {'confidence': .83}, {'request_alternative': False},
            {'detected_style': {'rotation': 4}},
            {'glyph_boxes': [[16, 16, 33, 83], [36, 16, 61, 83]]},
        ):
            with self.subTest(update=update):
                self.assertFalse(weak_art_ocr(art_reading() | update, options, {}))
        self.assertFalse(weak_art_ocr(art_reading(original='…!'), options, {}))
        self.assertFalse(weak_art_ocr(art_reading(original='!!'), options, {}))
        self.assertFalse(weak_art_ocr(art_reading(original='パチパチ'), options, {}))
        self.assertFalse(weak_art_ocr(art_reading(original='MARKET'), options, {}))


class WeakArtWorkerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='mika-weak-ocr-')
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.original = Image.new('RGB', (128, 100), 'white')
        self.addCleanup(self.original.close)
        ImageDraw.Draw(self.original).line((15, 15, 92, 84), fill='black', width=4)
        source = self.root / 'input.png'
        self.original.save(source)
        self.store = Store(self.root / 'data')
        self.identifier = self.store.add(source, inspect_source(source), {
            'source': 'ja', 'target': 'es', 'mode': 'quality',
            'characters': [{'name': 'Mina', 'aliases': ['美奈']}],
        })[0]
        self.work = Work(self.store, self.identifier)
        self.options = self.work.job['options']
        interrupt = patch.object(self.work, 'check', return_value=self.options)
        interrupt.start()
        self.addCleanup(interrupt.stop)

    def page(self):
        return self.store.page(self.identifier, 1)

    def checkpoint(self, regions, phase='ocr'):
        self.store.checkpoint(self.identifier, 1, self.page()['revision'], {'phase': phase, 'regions': regions})

    def test_uncertain_reading_cannot_pollute_context_before_or_after_its_turn(self):
        regions = [
            art_reading('before', '扉を閉めた。', kind='dialogue'),
            art_reading(),
            art_reading('after', '窓を開けた。', kind='dialogue'),
            art_reading('glossary', 'EXIT'),
            art_reading('language', 'SHOP', language='en'),
            art_reading('edited', 'LOCK', raw_ocr='LCOK'),
            art_reading('punctuation', '…!'),
            art_reading('effect', 'ドキドキ'),
        ]
        self.checkpoint(regions)
        self.store.remember(self.identifier, 'EXIT', 'SALIDA')
        engine = Mock(backend='cpu', model_path=Path('fake.gguf'), last_warnings=(), last_name_evidence=(),
                      last_raw_translation='Texto de prueba.')
        engine.translate.return_value = 'Texto de prueba.'
        with (patch.object(self.work, 'model', return_value=engine),
              patch('app.japanese.nearby_character_evidence', return_value=[]) as evidence):
            self.work.translate(self.page(), self.options)
        sources = [call.args[0] for call in engine.translate.call_args_list]
        self.assertEqual(sources, ['扉を閉めた。', '窓を開けた。', 'SHOP', 'LOCK'])
        self.assertEqual([call.args[1] for call in engine.translate.call_args_list], ['ja', 'ja', 'en', 'ja'])
        for call in engine.translate.call_args_list:
            self.assertNotIn('F8s', ' '.join(call.args[3]))
        for call in evidence.call_args_list:
            self.assertNotIn('F8s', ' '.join(call.args[1]))
        resulting = {record['id']: record for record in self.page()['regions']}
        self.assertIn('baja confianza', resulting['weak']['review'][0])
        self.assertEqual(resulting['weak']['original'], 'F8s')
        self.assertEqual(resulting['glossary']['translation'], 'SALIDA')
        self.assertEqual(resulting['effect']['translation'], 'TUM TUM')
        self.assertEqual(resulting['punctuation']['translation'], '…!')
        self.assertTrue(resulting['punctuation']['skip'])

    def test_retranslate_page_discards_old_automatic_result_only_when_requested(self):
        old = art_reading(translation='Ocho', translated_from='F8s')
        manual = art_reading('manual', 'VENT', translation='Ventilación', manual_translation=True)
        self.checkpoint([old, manual], phase='done')
        with patch.object(self.work, 'model') as engine:
            self.work.translate(self.page(), self.options)
            self.assertEqual(self.page()['regions'][0]['translation'], 'Ocho')
            self.assertTrue(self.store.edit_regions(self.identifier, 1, self.page()['regions'], phase='ocr',
                                                    clear_auto=True, expected_revision=self.page()['revision']))
            self.work.translate(self.page(), self.options)
            engine.assert_not_called()
        rewritten = self.page()['regions']
        self.assertFalse(rewritten[0].get('translation'))
        self.assertIn('baja confianza', rewritten[0]['review'][0])
        self.assertEqual(rewritten[1]['translation'], 'Ventilación')

    def test_retained_crop_is_unchanged_and_has_only_the_specific_warning(self):
        self.checkpoint([art_reading(flags=['OCR con confianza baja', 'Texto sobre una ilustración'])])
        with patch.object(self.work, 'model') as engine:
            self.work.translate(self.page(), self.options)
            engine.assert_not_called()
        self.work.render(self.page(), image=self.original)
        result = self.page()
        self.assertEqual(result['phase'], 'review')
        self.assertEqual(len(result['warnings']), 1)
        self.assertIn('recorte original', result['warnings'][0])
        with Image.open(result['translated_image']) as rendered:
            self.assertEqual(rendered.tobytes(), self.original.tobytes())


if __name__ == '__main__':
    unittest.main()
