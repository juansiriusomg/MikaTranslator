"""A visual opinion can inform a doubt, but cannot approve a mixed-language draft."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from app import editorial_pipeline, imaging, visual_direction
from app.japanese import references
from app.scene_director import topic_reference
from app.semantic_editor import residual_readings
from app.store import Store
from app.worker import Work


class WrittenNameTests(unittest.TestCase):
    def test_sudachi_surface_with_inline_reading_keeps_alias_and_evidence_separate(self):
        # Sudachi's small dictionary sometimes returns the parenthesis inside the name token.
        for alias, ruby, expected in (('陽菜', '（ひな）', 'Hina'), ('蓮', '(れん)', 'Ren')):
            written = alias + ruby
            token = dict(text=written, base=alias, pos=('名詞','固有名詞','人名','名'))
            with self.subTest(alias=alias), patch('app.japanese.japanese_morphemes', return_value=(token,)):
                original = written + 'さん、来て。'
                ref, = references(original, (), {}, ())
                self.assertEqual((ref.alias,ref.display,ref.title,ref.kind), (alias,expected,'さん','source_reading'))
                self.assertEqual(ref.evidence, written)
                self.assertFalse(ref.gender or ref.address or ref.identity_id)
                topic = topic_reference(written + 'はどこ？', ())
                self.assertEqual(topic['name'], expected)
                self.assertFalse(topic['reading_only'])
                row = dict(original=original, language='ja', translation=f'Ven, {alias}.')
                recovered, = residual_readings(row, (), {})
                self.assertEqual(recovered['evidence'], written)
                self.assertEqual(row['translation'], f'Ven, {expected}.')
                duplicate = dict(original=original, language='ja', translation=f'{alias}, ven, {alias}.')
                self.assertFalse(residual_readings(duplicate, (), {}))

    def test_place_reading_or_conflicting_cast_does_not_establish_personal_identity(self):
        token = dict(text='駅（えき）', base='駅', pos=('名詞','普通名詞','一般'))
        with patch('app.japanese.japanese_morphemes', return_value=(token,)):
            source = '駅（えき）はどこ？'
            self.assertTrue(topic_reference(source, ())['reading_only'])
            self.assertFalse(references(source, (), {}, ()))
        cast = [dict(name='Akira', aliases=['明'], readings={'明':'あきら'})]
        self.assertIsNone(topic_reference('明（めい）はどこ？', cast))
        self.assertEqual(topic_reference('明（アキラ）はどこ？', cast)['name'], 'Akira')


class VisualContextTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(id='q', original='Where is Ren?', translation='¿Dónde está Ren?', review=[],
                        kind='dialogue', box=[10, 15, 150, 70], scene_line=dict(intent='question', evidence='Where'),
                        semantic_review=dict(region_id='q', verified=False, decision='context',
                                             category='speaker', translation='¿Dónde está Ren?', candidate='untrusted'))
        self.trace = {'render':[{'region_id':'q', 'font_px':22}]}

    def test_pending_semantics_can_trigger_visual_check_without_a_layout_warning(self):
        image = self.enterContext(Image.new('RGB', (250, 220), 'white'))
        model = Mock(model_path=Path('fixture.gguf'))
        model.ask.return_value = {'1':{'issue':'wrong_dialogue', 'style':'keep'}}
        work = Mock()
        work.monitor.sample.return_value = dict(ram_free=8000)
        with (patch.object(editorial_pipeline, 'choose_size', return_value='4B'),
              patch.object(editorial_pipeline, 'session') as session):
            session.return_value.__enter__.return_value = model
            def check():
                return editorial_pipeline.visual_pass(work, {'visual_budget':2}, self.trace, image, image, [self.row])
            self.assertEqual(check(), [{'region_id':'q', 'code':'wrong_dialogue'}])
            self.assertTrue(session.call_args.kwargs['vision'])
            data = model.ask.call_args.args[2]['1']
            self.assertEqual(data['semantic_check'], dict(decision='context', issue='speaker',
                                                         possible_intent='question'))
            self.assertNotIn('untrusted', str(data))
            self.assertFalse(self.row['semantic_review']['verified'])
            check()
            model.ask.assert_called_once()
            self.row['semantic_review']['category'] = 'recipient'
            check()
            self.assertEqual(model.ask.call_count, 2)
            self.assertEqual(model.ask.call_args.args[2]['1']['semantic_check']['issue'], 'recipient')

    def test_verified_stale_and_manual_results_do_not_trigger_a_visual_check(self):
        for changes in ({'translation':'Revisión distinta'}, {'translated_from':'Who is Ren?'},
                        {'refresh_translation':True}, {'semantic_review':{}},
                        {'semantic_review':dict(verified=True)}, {'semantic_review':dict(region_id='other')}):
            ranked = visual_direction.candidates([self.row | changes], self.trace)
            self.assertLess(ranked[0][0], 2)
        for key in ('manual_translation','skip','editorial_preserve'):
            self.assertFalse(visual_direction.candidates([self.row | {key:True}], self.trace))
        self.row['scene_line']['evidence'] = 'absent'
        self.assertNotIn('possible_intent', visual_direction.semantic_context(self.row))


class MixedDraftTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory(prefix='mika-draft-')))
        source = root / 'story'
        source.mkdir()
        self.image = self.enterContext(Image.new('RGB', (322, 200), 'white'))
        ImageDraw.Draw(self.image).rectangle((80,72,155,110), fill='black')
        self.image.save(source/'p.png')
        self.store = Store(root / 'library')
        self.project, _ = self.store.add(source,['p.png'],{'mode':'quality', 'post_ocr_budget':0})
        self.work = Work(self.store, self.project)
        self.region = dict(id='r',original='蓮を呼んで。',translation='Llama a 蓮.', language='ja',kind='dialogue',
                           box=[70,60,250,140],glyph_boxes=[[70,60,250,140]],review=[])
        self.enterContext(patch('app.imaging._ocr_engine', side_effect=AssertionError('Unexpected OCR')))

    def render(self, **changes):
        page = self.store.page(self.project, 1)
        page.update(regions=[self.region | changes], phase='translated',diagnostics={})
        self.work.render(page, image=self.image)
        saved = self.store.page(self.project, 1)
        self.assertIn(saved['phase'], ('done','review'))
        return saved

    def test_unresolved_reading_keeps_source_pixels_and_is_an_exception_not_a_translation(self):
        saved = self.render(name_evidence=[dict(kind='unresolved', alias='蓮')],
                            review=['Confirma la lectura de «蓮».'])
        self.assertEqual(saved['phase'],'review')
        self.assertIn('recorte', ' '.join(saved['warnings']))
        self.assertIn('lectura de «蓮»', ' '.join(saved['warnings']))
        self.assertEqual(saved['regions'][0]['translation'], self.region['translation'])
        self.assertFalse(saved['regions'][0].get('skip'))
        self.assertEqual(saved['regions'][0]['preserved_reason'], 'residual_name')
        self.assertEqual(saved['diagnostics']['composition'][0]['reason'], 'residual_name')
        self.assertEqual(self.store.composition_counts(self.project),dict(detected=1,translated=0,composed=0,recovered=0))
        progress = self.store.editorial_progress(self.project)
        self.assertEqual((progress['translated_pages'],progress['exceptions'],progress['preserved']), (0,1,0))
        with Image.open(saved['translated_image']) as result:
            self.assertEqual(result.convert('RGB').tobytes(), self.image.tobytes())

    def test_manual_and_explicit_spellings_survive_and_other_targets_are_unaffected(self):
        self.store.remember(self.project,'蓮','蓮')
        for changes in ({'translation':'Ven, 翔.', 'manual_translation':True},
                        {'translation':'Ven, 翔.', 'translation_engine':'Glosario de la obra'},
                        {'translation':'ドン', 'translation_engine':'Diccionario de efectos'},
                        {'translation':'Llama a 蓮.'}, {'translation':'Ren・Kai'}):
            with self.subTest(changes=changes):
                saved = self.render(**changes)
                self.assertNotIn('preserved_reason',saved['regions'][0])
        for draft in ('Llama a 蓮 y 翔.', 'Llama a 蓮 y 蓮.', 'Llama a ﾚﾝ.'):
            saved = self.render(translation=draft)
            self.assertEqual(saved['regions'][0]['preserved_reason'],'residual_name')
        self.store.options(self.project, {'target':'ja'})
        saved = self.render(original='Call Ren.', language='en', translation='蓮を呼んで。')
        self.assertNotIn('preserved_reason',saved['regions'][0])

    def test_resolved_draft_clears_the_exclusion(self):
        saved = self.render()
        self.assertEqual(saved['regions'][0]['preserved_reason'],'residual_name')
        with patch.object(imaging,'render_page',wraps=imaging.render_page) as compose:
            saved = self.render(translation='Llama a Ren.',preserved_reason='residual_name')
        self.assertFalse(compose.call_args.args[1][0].get('skip'))
        self.assertNotIn('preserved_reason',saved['regions'][0])
        self.assertEqual(self.store.composition_counts(self.project)['translated'],1)


if __name__ == '__main__':
    unittest.main()
