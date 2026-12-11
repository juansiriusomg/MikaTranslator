from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from app.store import Store, apply_region_changes
from app.worker import Work
from app.narrative import source_with_readings
from app.characters import cast_context
from tests.fixtures import create_fixtures


class SelectiveRevisionTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix='mika-selective-')
        self.addCleanup(workspace.cleanup)
        root = Path(workspace.name)
        self.store = Store(root / 'library')
        self.project, _ = self.store.add(create_fixtures(root)['multi_pdf'], ['0', '1'])

    @staticmethod
    def region(identifier, original, translation, **fields):
        return {'id': identifier, 'original': original, 'translated_from': original, 'translation': translation,
                'language': 'ja', 'box': [0, 0, 30, 30], **fields}

    def test_cast_changes_requeue_only_plausible_automatic_references(self):
        regions = [
            self.region('named', '光に話しかけた。', 'Hablé con la luz.'),
            self.region('literal', '廊下の光が最近弱い。', 'Últimamente la luz del pasillo está tenue.'),
            self.region('manual', '光さんが来た。', 'Llegó Hikaru.', manual_translation=True),
        ]
        self.store.checkpoint(self.project, 1, 0, {'phase': 'done', 'regions': regions,
                                                  'diagnostics': {'detection': {'groups': []}}})
        self.store.checkpoint(self.project, 2, 0, {'phase': 'done', 'regions': [
            self.region('sibling', '部屋の窓を開けて。', 'Abre la ventana de la habitación.'),
        ]})
        self.store.status(self.project, 'done')
        cast = [{'name': 'Kuroda Hikaru', 'aliases': ['光', '黒田'], 'forms': {'光': 'Hikaru', '黒田': 'Kuroda'},
                 'readings': {'光': 'ひかる'}}]
        self.assertEqual(self.store.confirm_cast(self.project, cast), (1, 1))
        page = self.store.page(self.project, 1)
        self.assertEqual((page['phase'], page['revision']), ('ocr', 1))
        self.assertEqual(page['diagnostics'], {'detection': {'groups': []}})
        self.assertEqual([row['id'] for row in page['regions'] if row.get('refresh_translation')], ['named'])
        self.assertEqual(page['regions'][2]['translation'], 'Llegó Hikaru.')
        self.assertEqual(self.store.page(self.project, 2)['phase'], 'done')
        self.assertEqual(self.store.project(self.project)['status'], 'ready')
        stored_cast = self.store.project(self.project)['options']['characters']
        self.assertEqual(self.store.confirm_cast(self.project, stored_cast), (0, 0))
        self.assertEqual(self.store.project(self.project)['options']['characters'][0]['id'], stored_cast[0]['id'])

    def test_effect_preferences_requeue_and_preserve_user_translation(self):
        regions = [self.region('effect', 'バタン', '¡PAM!', kind='sfx'),
                   self.region('manual', 'ドキドキ', 'BUM', kind='sfx', manual_translation=True),
                   self.region('dialogue', 'ひらいて', 'Ábrelo', kind='dialogue')]
        self.store.checkpoint(self.project, 1, 0, {'phase': 'done', 'regions': regions})
        self.assertEqual(self.store.options(self.project, {'sfx_preference': 'original'}), (1, 1))
        page = self.store.page(self.project, 1)
        self.assertEqual([row['id'] for row in page['regions'] if row.get('refresh_translation')], ['effect'])
        row = page['regions'][0]
        self.assertTrue(Work.translate_sfx(row, row['original'], 'ja', [], {'sfx_preference': 'original'}))
        self.assertTrue(row['sfx_hold'])
        self.assertFalse(row.get('refresh_translation'))
        art = {'kind': 'art_text'}
        self.assertFalse(Work.translate_sfx(art, '図書館', 'ja', [], {'sfx_preference': 'original'}))

    def test_saving_a_split_keeps_the_submitted_order_and_a_concurrent_new_region(self):
        before = [{'id': 'merged'}, {'id': 'line'}]
        new = [{'id': 'part-a'}, {'id': 'part-b'}, {'id': 'line'}]
        concurrent = [{'id': 'merged'}, {'id': 'line', 'confidence': 0.8}, {'id': 'neighbor'}]
        actual = apply_region_changes(before, new, concurrent)
        self.assertEqual(actual, [{'id': 'part-a'}, {'id': 'part-b'}, {'id': 'line', 'confidence': 0.8}, {'id': 'neighbor'}])

    def test_loaded_appearance_keeps_identity_and_page(self):
        evidence = {'identity_id': 'hikaru', 'source': '光', 'display': 'Hikaru', 'appearances': [{'start': 0, 'end': 1}]}
        line = self.region('line', '光が来る', 'Hikaru viene.', name_evidence=[evidence])
        self.store.checkpoint(self.project, 2, 0, {'phase': 'done', 'regions': [line]})
        self.assertEqual(self.store.name_appearances(self.project), [evidence | {'page': 2}])

    def test_explicit_reading_in_later_page_marks_earlier_uncertain_appearance_once(self):
        earlier = self.region('line', '光に告白した。', 'Se lo confesé a 光.',
                              name_evidence=[{'kind': 'unresolved', 'alias': '光', 'evidence': '光'}])
        self.store.checkpoint(self.project, 1, 0, {'phase': 'review', 'regions': [earlier]})
        confirmed = self.region('later', '光（ひかる）さんです。', 'Es Hikaru.',
                                name_evidence=[{'kind': 'source_reading', 'alias': '光', 'display': 'Hikaru',
                                                'evidence': '光（ひかる）'}])
        self.store.checkpoint(self.project, 2, 0, {'phase': 'done', 'regions': [confirmed]})
        retry = self.store.page(self.project, 1)
        self.assertEqual((retry['phase'], retry['revision']), ('ocr', 1))
        self.assertTrue(retry['regions'][0]['refresh_translation'])
        self.assertEqual(self.store.reading_context(self.project, earlier['original']), ['光（ひかる）'])
        self.assertEqual(self.store.reading_context(self.project, '彼女が来た。'), [])
        retry['regions'][0].pop('refresh_translation')
        self.store.checkpoint(self.project, 1, 1, {'phase': 'review', 'regions': retry['regions']})
        self.store.checkpoint(self.project, 2, 0, {'phase': 'done', 'regions': [confirmed]})
        self.assertEqual(self.store.page(self.project, 1)['phase'], 'review')

    def test_inline_furigana_is_used_until_the_source_is_corrected(self):
        raw = self.region('line', '光です。', '', raw_ocr='光です。', original_with_readings='光（ひかる）です。')
        self.assertEqual(source_with_readings(raw), '光（ひかる）です。')
        self.assertEqual(source_with_readings(raw | {'original': '花です。'}), '花です。')

    def test_confirmed_roles_supply_context_and_revise_only_linked_regions(self):
        character = {'id': 'guide', 'name': 'Natsuki', 'aliases': ['夏希'], 'gender': ''}
        self.store.confirm_cast(self.project, [character])
        line = self.region('line', 'もう来た？', '¿Ya llegaste?', recipient_id='guide')
        unrelated = self.region('extra', 'もう入った？', '¿Ya entraste?')
        self.store.checkpoint(self.project, 1, 0, {'phase': 'done', 'regions': [line, unrelated]})
        self.assertIn('Destinatario confirmado en este diálogo: Natsuki', cast_context([character], line['original'], [], line)[0])
        self.assertEqual(self.store.confirm_cast(self.project, [character | {'gender': 'f'}]), (1, 1))
        self.assertEqual([r['id'] for r in self.store.page(self.project, 1)['regions'] if r.get('refresh_translation')], ['line'])
