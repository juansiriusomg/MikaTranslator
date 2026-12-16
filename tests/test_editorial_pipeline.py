"""Exercise editorial checkpoints with a real temporary Store and simulated local model answers."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from app import editorial_pipeline as editorial
from app.narrative import contextual_translation
from app.scene_director import can_join, plan_scene, relevant_evidence
from app.scene_model import SceneModel, TranslationError, choose_size, record, validate
from app.semantic_editor import review_batch
from app.store import Store
from app.worker import Interrupted, Work, review_flags


def line(key, source, target=None, **attrs):
    region = dict(id=key, original=source, language='en', kind='dialogue', review=[])
    if target is not None:
        region.update(translation=target, translated_from=source)
    return region | attrs


def actor(source, **values):
    return dict(cue=source, speaker='', listener='', intent='statement',
                emotion='neutral', follows='independent') | values


class ModelSelectionTests(unittest.TestCase):
    @patch.object(Path, 'is_file', return_value=True)
    def test_automatic_choice_and_explicit_limits(self, _exists):
        for vision, light, heavy in [(False, 4300, 6200), (True, 5400, 7200)]:
            self.assertIsNone(choose_size({}, light - 1, vision=vision))
            self.assertEqual(choose_size({}, light, vision=vision), '2B')
            self.assertEqual(choose_size({}, heavy - 1, vision=vision), '2B')
            self.assertEqual(choose_size({}, heavy, vision=vision), '4B')
            self.assertIsNone(choose_size({'editorial_model':'4B'}, heavy - 1, vision=vision))
            self.assertEqual(choose_size({'editorial_model':'2B'}, heavy, vision=vision), '2B')
            self.assertIsNone(choose_size({'memory_floor_mib':heavy + 1}, heavy, vision=vision))

    def test_missing_or_incompatible_projector_cannot_enable_vision(self):
        with patch.object(Path, 'is_file', lambda f: '4B-mmproj' not in f.name):
            self.assertEqual(choose_size({}, 8000, vision=True), '2B')
            self.assertIsNone(choose_size({'editorial_model':'4B'}, 8000, vision=True))
            self.assertEqual(choose_size({}, 8000), '4B')
        with patch.object(Path, 'is_file', lambda f: 'mmproj' not in f.name):
            self.assertIsNone(choose_size({}, 8000, vision=True))


class Answers:
    """Respond to each submitted ID and validate the fixture against the actual model contract."""
    model_path = Path('test.gguf')
    backend = 'cpu'
    pid = 1

    def __init__(self):
        self.requests = []
        self.calls = []
        self.proposals = {}
        self.quotes = {}
        self.votes = {}
        self.cast = {}
        self.hook = None
        self.active = False

    def __enter__(self):
        if self.active:
            raise AssertionError('Concurrent inference sessions')
        self.active = True
        return self

    def __exit__(self, *args):
        self.active = False

    def ask(self, task, instructions, data, schema, **limits):
        if self.hook:
            self.hook(task, data)
        self.requests.append((task, data))
        self.calls.append({'task': task})
        if task == 'scene':
            values = {}
            for key, text in data['lines'].items():
                follows = 'continuation' if text.startswith('…') else 'independent'
                values[key] = actor(text, follows=follows) | self.cast.get(text, {})
            output = dict(event='', relationship='unsupported claim', reference='', lines=values)
        elif task in ('review', 'concise'):
            output = {}
            for key, item in data['conversation'].items():
                text = item['source']
                proposed = self.proposals.get(text)
                output[key] = dict(source_quote=self.quotes.get(text, text), meaning_es=proposed or item['draft'],
                                   issue='meaning' if proposed else 'faithful', action='correct' if proposed else 'keep')
        elif task == 'compare':
            output = {}
            pairs = data.get('options')
            if pairs is None:
                pairs = {k:dict(source=data['Japanese'][k],A=data['A'][k],B=data['B'][k]) for k in data['check_turns']}
            for key, item in pairs.items():
                text = item['source']
                chosen = 'A' if item['A'] == self.proposals[text] else 'B'
                output[key] = dict(quote=text, better=self.votes.get(text, chosen))
        else:
            raise AssertionError(task)
        if not validate(output, schema):
            raise AssertionError(f'Unexpected contract for {task}')
        return output


class SceneContractTests(unittest.TestCase):
    def test_furigana_for_a_place_does_not_authorize_a_person_substitution(self):
        from app.scene_checks import corroborate_topics, disputed_person
        question = line('q','駅（えき）はどこ？','¿Dónde está la estación?',language='ja')
        row = line('a','ここで待って。','Te espero aquí.',language='ja',
                   scene_line=dict(evidence='ここ',topic=dict(name='Eki',region='q',
                                   evidence='駅（えき）はどこ',reading_only=True)))
        rows = corroborate_topics([question,row])
        self.assertNotIn('topic',rows[-1]['scene_line'])
        self.assertIn('topic',row['scene_line'])
        self.assertFalse(disputed_person(row,'¡Qué suerte!'))
        self.assertFalse(disputed_person(row,'La puerta es muy fuerte.'))

    def test_new_subject_ends_the_previous_topic(self):
        rows = [line('a','蓮（れん）はどこ？',language='ja'),
                line('b','太郎が来た。', language='ja'), line('c','駅にいる。',language='ja')]
        scene = plan_scene(Answers(),1,rows)
        self.assertNotIn('topic',scene['lines']['c'])

    def test_faithful_label_does_not_veto_confirmed_local_changes_or_invite_rewrites(self):
        from app.scene_checks import localized_difference
        self.assertTrue(localized_difference('Pásalo a Leo.', 'Pásala a Leo.'))
        self.assertTrue(localized_difference('Cierra el techo.', 'Cierra la ventana.'))
        self.assertFalse(localized_difference('Qué considerado.', 'Te lo agradezco.'))
        self.assertFalse(localized_difference('Dámelo.', 'Rómpelo.'))
        self.assertFalse(localized_difference('Sí, vamos.', '¡Sí, vamos!'))
        self.assertFalse(localized_difference('Nunca te marches.', 'Te marches.'))
        row = line('a','Pass it to Leo.', 'Pásalo a Leo.')
        for better in (True, False):
            model = Mock(model_path=Path('test.gguf'))
            def answer(task,instructions,data,*args,**kwargs):
                if task=='review':
                    return {'1':dict(source_quote='Pass it', meaning_es='Pásala a Leo.',
                                     issue='faithful',action='keep')}
                self.assertEqual(task,'compare')
                proposed = 'A' if data['options']['1']['A']=='Pásala a Leo.' else 'B'
                return {'1':dict(quote='Pass it',better=proposed if better else 'tie')}
            model.ask.side_effect = answer
            report = review_batch(model,[row],{},review_flags,context=['The parcel arrived.'])['a']
            self.assertEqual(report['translation'],'Pásala a Leo.' if better else row['translation'])

    def test_unsupported_speech_acts_are_hidden_from_the_translator(self):
        from app.scene_director import apply_scene
        rows = [line('a', 'Where is Mio?'), line('b', 'I am sorry.'),
                line('c', 'これが地図だ。',language='ja'), line('d', 'Please come back.')]
        model = Answers()
        model.cast = {r['original']:dict(intent=intent) for r,intent in
                      zip(rows, ('refusal','request','refusal','request'),strict=True)}
        scene = plan_scene(model,1,rows)
        apply_scene(scene,rows)
        self.assertEqual([r['scene_line']['intent'] for r in rows], ['question','unknown','unknown','request'])
        self.assertEqual(rows[0]['scene_line']['intent_candidate'],'refusal')
        self.assertFalse(rows[1]['scene_hints'])
        self.assertFalse(rows[2]['scene_hints'])

    def test_third_party_shift_needs_a_quoted_reading_and_an_independent_vote(self):
        from app.scene_checks import disputed_person
        topic = dict(name='Rin', evidence='凛（りん）はどこ')
        row = line('a','公園にいるよ。','Te espero en el parque.', language='ja',
                   scene_line=dict(topic=topic,evidence='公園',source='公園にいるよ。'))
        for text in ('Voy a buscarte.', 'Te está esperando.', 'Voy contigo.', 'Estás leyendo un libro.'):
            self.assertTrue(disputed_person(row,text))
        self.assertFalse(disputed_person(row | {'original':'君を待っているよ。'}, 'Te espera.'))
        self.assertFalse(disputed_person(row | {'recipient_id':'p1'}, 'Te espera.'))
        self.assertFalse(disputed_person(row,'Rin está en el parque.'))
        initial = {'1':dict(source_quote='公園',meaning_es=row['translation'],issue='faithful',action='keep')}
        blind = {'1':dict(quote='公園',role='subject',spanish='Rin está en el parque.')}
        for agrees in (True,False):
            model = Mock(model_path=Path('test.gguf'))
            def answer(task, instructions, data, *args, **kwargs):
                if task == 'review':
                    return initial.copy()
                if task == 'referents':
                    self.assertNotIn(row['translation'],str(data))
                    return blind
                self.assertEqual(task,'compare')
                option = 'A' if data['options']['1']['A']==blind['1']['spanish'] else 'B'
                return {'1':dict(quote='公園',better=option if agrees else 'neither')}
            model.ask.side_effect = answer
            report = review_batch(model,[row],{},review_flags)['a']
            self.assertEqual(report['verified'],agrees)
            self.assertEqual(report['reference_check']['status'],'candidate')
            self.assertEqual(report['translation'],blind['1']['spanish'] if agrees else row['translation'])
        self.assertFalse(review_batch(Answers(),[row],{},review_flags,recheck=False)['a']['verified'])

    def test_ambiguous_labels_need_nearby_independent_evidence(self):
        from app.imaging import _contextual_latin_labels
        label = line('tag', 'NEXT FERRY', language='unknown', kind='art_text',
                     flags=['Idioma sin determinar', 'OCR con confianza baja'])
        neighbor = line('en', 'The ferry is leaving.')
        with patch('app.imaging._language_identifier') as identifier:
            ranking = identifier.return_value
            ranking.rank.return_value = [('en', .55), ('fr', .20)]
            for group in ([label], [label, line('en','Today is the day.')],
                          [label, neighbor, line('es', 'El ferry sale hoy.',language='es')],
                          [label, neighbor | {'language':'it'}]):
                _contextual_latin_labels(group)
                self.assertEqual(label['language'],'unknown')
            _contextual_latin_labels([label,neighbor])
            self.assertEqual(label['language'],'en')
            self.assertEqual(label['language_evidence']['region'],'en')
            self.assertEqual(label['flags'],['OCR con confianza baja'])

    def test_identical_proposal_cannot_overrule_unambiguous_contradictions(self):
        from app.visual_supervisor import _semantic_checks
        rows = [line('a', 'Do not enter.', 'Entra.'),
                line('b', 'She left.', 'Él se fue.'),
                line('c', 'Bring 3 bags.', 'Trae 2 bolsas.'),
                line('d', 'Ask Ana.', 'Pregunta mañana.'),
                line('e', 'Never mind.', 'Olvídalo.'),
                line('f', 'Bring it.', 'Tráelo.')]
        model = Answers()
        model.proposals = {r['original']:r['translation'] for r in (rows[0], rows[-1])}
        reports = review_batch(model, rows, {'Ana':'Ana'}, review_flags)
        self.assertEqual([k for k,v in reports.items() if v['verified']], ['e'])
        stale = rows[0] | {'semantic_review': {'translation':'Entra.', 'verified':True}}
        self.assertIn('wrong_dialogue', _semantic_checks(stale, 'es'))

    def test_protections_apply_to_shortening_and_joined_sentences(self):
        from app.language_checks import matching_terms
        from app.semantic_editor import safe_candidate
        model = Answers()
        samples = [line('a', '入らないで！', '¡No entres!', language='ja'),
                   line('b', '今すぐ行け！', '¡Ve ahora!', language='ja'),
                   line('c', 'Ask Ana.', 'Pregúntale a Ana.')]
        bad = ['¡Entra!', '¡Anda!', 'Pregunta mañana.']
        model.proposals = {r['original']:t for r,t in zip(samples, bad, strict=True)}
        reports = review_batch(model, samples, {'Ana':'Ana'}, review_flags, concise=True)
        for row in samples:
            self.assertEqual(reports[row['id']]['translation'], row['translation'])
            self.assertFalse(safe_candidate({'original':row['original']}, model.proposals[row['original']],
                                            {'Ana':'Ana'}, review_flags))
        self.assertEqual([task for task,_ in model.requests], ['concise'])
        self.assertEqual(matching_terms({'Ana':'Ana','光':'Hikaru'}, 'Banana. 光は？'), {'光':'Hikaru'})
        self.assertTrue(safe_candidate(samples[-1], '¡Díselo a Ana!', {'Ana':'Ana'}, review_flags))

    def test_mentions_are_not_speakers_and_confirmed_roles_take_precedence(self):
        model = Answers()
        rows = [line('a', 'Where is Noah?'), line('b', 'My name is Pia.'),
                line('c', 'Noah, come back!'), line('d', 'Hurry!', speaker_id='a', recipient_id='b')]
        model.cast = {r['original']: dict(speaker='Noah', listener='Noah') for r in rows}
        model.cast[rows[1]['original']] = dict(speaker='Pia')
        people = [{'id': 'a', 'name': 'Pia'}, {'id': 'b', 'name': 'Eli'}]
        scene = plan_scene(model, 8, rows, characters=people)
        turns = scene['lines']
        self.assertEqual((turns['a']['speaker'], turns['a']['listener']), ('', ''))
        self.assertTrue(turns['a']['uncertain'])
        self.assertEqual(turns['b']['speaker'], 'Pia')
        self.assertEqual(turns['c']['listener'], 'Noah')
        self.assertEqual((turns['d']['speaker'], turns['d']['listener']), ('Pia', 'Eli'))
        self.assertNotIn('relationship', scene['inferences'])
        self.assertEqual([f['value'] for f in scene['facts']], ['Pia'])

    def test_invented_cue_or_evidence_cannot_authorize_changes(self):
        model = Answers()
        row = line('blue', 'Bring the parcel.', 'Trae el paquete.')
        model.cast[row['original']] = dict(cue='other parcel', speaker='Ana')
        scene = plan_scene(model, 1, [row])
        self.assertFalse(scene['lines']['blue']['evidence'])
        self.assertEqual(relevant_evidence([scene], ['parcel']), [])
        model.quotes[row['original']] = 'other parcel'
        model.proposals[row['original']] = 'Lleva el paquete.'
        report = review_batch(model, [row], {}, review_flags)['blue']
        self.assertFalse(report['verified'])
        self.assertEqual(report['translation'], row['translation'])
        self.assertEqual([task for task, _ in model.requests], ['scene', 'review'])

    def test_malformed_finished_response_rejected_without_model_process(self):
        model = SceneModel({}, '2B')
        schema = record(ok={'type': 'string'})
        with patch.object(model, '_prompt_token_count', return_value=50), patch.object(model, '_request') as request:
            for payload in ('{"ok":"a","ok":"b"}', '{"ok":"ok","id":"other"}', '{"ok":12}', 'not json'):
                with self.subTest(payload=payload):
                    request.return_value = {'choices': [{'message': {'content': payload}, 'finish_reason': 'stop'}]}
                    with self.assertRaises(TranslationError):
                        model.ask('scene', 'test', {}, schema)
                    self.assertFalse(model.calls[-1]['valid'])

    def test_correction_requires_second_vote_and_unchanged_protected_values(self):
        model = Answers()
        samples = [
            line('a', 'Walk away!', 'Interrupción.'),
            line('b', 'Bring 2 keys.', 'Trae 2 llaves.'),
            line('c', 'Do not enter.', 'No entres.'),
            line('d', 'Find Miki.', 'Busca a Miki.', name_evidence=[{'kind': 'character', 'display': 'Miki'}]),
            line('e', 'The box is open.', 'La caja está abierta.'),
            line('f', 'Ask Ren.', 'Pregúntale a 蓮.', name_evidence=[{'kind': 'unresolved', 'alias': '蓮'}]),
        ]
        candidates = ['¡Vete!', 'Trae 3 llaves.', 'Entra.', 'Busca la costa.',
                      'La caja se abrió.', 'Pregúntale a otro.']
        model.proposals = {r['original']: proposal for r, proposal in zip(samples, candidates, strict=True)}
        model.votes[samples[4]['original']] = 'tie'
        reports = review_batch(model, samples, {}, review_flags)
        self.assertEqual(reports['a']['translation'], '¡Vete!')
        self.assertTrue(reports['a']['verified'])
        for row in samples[1:]:
            self.assertEqual(reports[row['id']]['translation'], row['translation'])
        self.assertFalse(reports['f']['verified'])
        ballot = model.requests[-1][1]['options']
        self.assertEqual({item['source'] for item in ballot.values()}, {'Walk away!', 'The box is open.'})

    def test_syntax_and_adjacent_turns_cannot_override_a_speaker_change(self):
        left = line('left', 'You should…', speaker_id='a', scene_line=actor('You should…', evidence='should'))
        right = line('right', '…take the map.', speaker_id='a',
                     scene_line=actor('…take the map.', evidence='map', follows='continuation'))
        self.assertTrue(can_join(left, right))
        for change in ({'speaker_id': 'b'}, {'kind': 'sign'}, {'manual_translation': True},
                       {'scene_line': right['scene_line'] | {'follows': 'reply'}},
                       {'scene_line': right['scene_line'] | {'follows': 'new_scene'}}):
            with self.subTest(change=change):
                self.assertFalse(can_join(left, right | change))


class PipelineTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='mika-editorial-')
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        source = root / 'story'
        source.mkdir()
        refs = ['a.png', 'b.png']
        # The worker starts at the OCR checkpoint. These are source fingerprints only.
        for ref in refs:
            (source / ref).write_bytes(ref.encode())
        self.store = Store(root / 'library')
        self.project, _ = self.store.add(source, refs, {'scene_batch': 3, 'source': 'en'})
        self.store.status(self.project, 'running')
        self.options = self.store.project(self.project)['options']
        self.answers = Answers()
        self.translator = Mock(backend='cpu', model_path=Path('translator.gguf'), last_warnings=[],
                               last_name_evidence=[], last_raw_translation='')
        sample = dict(ram_free=8000, vram_free=2600, gpu_temperature=52)
        monitor = Mock()
        monitor.sample.return_value = sample
        self.enterContext(patch('app.worker.Monitor', return_value=monitor))
        self.enterContext(patch.object(editorial, 'SceneModel', return_value=self.answers))
        self.enterContext(patch.object(editorial, 'choose_size', return_value='2B'))
        self.enterContext(patch.object(Work, 'model', return_value=self.translator))
        self.enterContext(patch.object(Work, 'load', side_effect=AssertionError('Unexpected image load')))
        self.enterContext(patch('app.imaging.detect_regions', side_effect=AssertionError('Unexpected OCR')))
        self.work = Work(self.store, self.project)
        self.seed(2, [], 'done')

    def seed(self, page_number, regions, phase='ocr', **extra):
        current = self.page(page_number)
        changes = dict(phase=phase, regions=regions, **extra)
        self.assertTrue(self.store.checkpoint(self.project, page_number, current['revision'], changes))
        return self.page(page_number)

    def page(self, page_number=1):
        return self.store.page(self.project, page_number)

    def test_second_reading_is_a_proposal_until_a_separate_vote(self):
        source = '公園で走ってるよ。'
        draft = 'Estás corriendo en el parque.'
        alternative = 'Rin está corriendo en el parque.'
        question = line('q','凛（りん）はどこ？','¿Dónde está Rin?',language='ja')
        row = line('a',source,language='ja',scene_line=dict(source=source,evidence='公園',
                   topic=dict(region='q',name='Rin',evidence='凛（りん）はどこ',reading_only=True)))
        page = self.seed(1,[question,row])
        self.translator.translate.side_effect = [draft, alternative]
        self.work.translate(page,self.options)
        attempted = self.page()['regions'][1]
        self.assertEqual(attempted['original'],source)
        self.assertEqual(attempted['translation'],draft)
        self.assertEqual(attempted['reference_option']['spanish'],alternative)
        self.assertEqual(self.translator.translate.call_args.args[0], 'Rinは' + source)
        self.assertEqual(self.translator.translate.call_args.args[3], [question['original']])
        self.assertEqual(self.page()['diagnostics']['translation_inferences'],2)
        self.answers.proposals[source] = alternative
        self.answers.votes[source] = 'neither'
        self.work.review(page,self.options)
        result = self.page()['regions'][1]
        self.assertEqual(result['translation'],draft)
        self.assertFalse(result['semantic_review']['verified'])
        self.assertEqual(result['semantic_review']['reason'],'no_consensus')
        comparison = self.answers.requests[-1][1]
        self.assertEqual(comparison['Japanese'],{'1':question['original'],'2':source})
        for script in ('A','B'):
            self.assertEqual(comparison[script]['1'],question['translation'])
        self.assertEqual({comparison[k]['2'] for k in ('A','B')},{alternative,draft})
        self.answers.votes.clear()
        result = review_batch(self.answers,[question,attempted],{},review_flags)['a']
        self.assertEqual(result['translation'],alternative)
        self.assertTrue(result['verified'])
        self.assertEqual(result['evidence'],source)
        self.assertNotEqual(result['comparison']['better'],result['reverse_comparison']['better'])
        self.answers.votes[source] = result['comparison']['better']
        biased = review_batch(self.answers,[question,attempted],{},review_flags)['a']
        self.assertEqual(biased['reason'],'order_disagreement')
        self.assertFalse(biased['verified'])
        self.assertEqual(biased['translation'],draft)

    def test_subject_expansion_requires_a_matching_name_and_an_omitted_argument(self):
        from app.scene_checks import explicit_reading
        question = line('q','蓮（れん）は今どこ？','¿Dónde está Ren?',language='ja')
        row = line('a','それじゃ、探しに行こう。','Entonces, vamos a buscarte.',language='ja',
                   scene_line=dict(evidence='探し',topic=dict(region='q',name='Ren',evidence='蓮（れん）は今どこ')))
        self.assertEqual(explicit_reading(row,[question])['expanded'],'それじゃ、Renを探しに行こう。')
        for change in ({'original':'カギを探しに行こう。'},{'original':'君を探しに行こう。'},
                       {'manual_translation':True},{'recipient_id':'r'},{'continuity':{'source':'other'}}):
            self.assertIsNone(explicit_reading(row | change,[question]))
        for change in ({'translation':'¿Dónde está la flor?'},{'skip':True},{'original':'誰？'},
                       {'name_evidence':[{'kind':'unresolved'}]}):
            self.assertIsNone(explicit_reading(row,[question | change]))

    def test_saved_memory_excludes_unverified_or_stale_drafts(self):
        from app.narrative import excerpts, memory_snippets, observations
        graphic = line('decoration','My name is George.', 'Me llamo Jorge.', editorial_preserve=True)
        self.assertEqual(excerpts([graphic]), [])
        self.assertEqual(memory_snippets('George?',[(1,[graphic])],[]), [])
        self.assertEqual(observations([graphic]), [])
        self.assertEqual(contextual_translation(graphic), '')
        row = line('a', 'Follow the river.', 'Sigue el río.', editorial={'category': 'dialogue'})
        self.seed(1, [row], 'review')
        self.assertEqual(self.store.page_memory(self.project, 1)[0]['excerpts'], [row['original']])
        verified = row | {'semantic_review': {'verified': True, 'translation': row['translation']}}
        self.assertEqual(contextual_translation(verified), row['translation'])
        for changes in ({'translation': 'Otro texto.'}, {'original': 'Follow the road.'},
                        {'review': ['check']}, {'refresh_translation': True}):
            self.assertEqual(contextual_translation(verified | changes), '')
        self.assertEqual(contextual_translation(row | {'manual_translation': True}), row['translation'])

    def test_history_is_source_bound_and_only_completed_scenes_are_retrievable(self):
        future = line('f', 'Bring the parcel.')
        self.seed(2, [future])
        page = self.seed(1, [line('s', 'Where is the parcel?')])
        editorial.direct(self.work, page, self.options)
        self.assertFalse(self.store.scene_history(self.project, 2))
        self.work.save(page, phase='done')
        self.assertFalse(self.store.scene_history(self.project, 1))
        history = self.store.scene_history(self.project, 2)
        self.assertEqual(relevant_evidence(history, ['parcel']), ['Where is the parcel?'])
        self.seed(1, [line('s', 'Where is the map?')], 'done')
        self.assertFalse(self.store.scene_history(self.project, 2))

    def test_progress_separates_preservation_translation_supervision_and_validation(self):
        saved = line('a', 'Open the gate.', 'Abre la puerta.')
        preserved = line('b', 'Cloud', 'Nube', editorial_preserve=True)
        self.seed(1, [saved, preserved], 'review', diagnostics={'supervision': {'pending': 1}})
        self.seed(2, [line('c', 'Farewell.')], 'ocr')
        counts = self.store.composition_counts(self.project)
        self.assertEqual((counts['detected'], counts['translated'], counts['composed']), (3, 1, 0))
        progress = self.store.editorial_progress(self.project)
        self.assertEqual(progress, dict(recognized=2, translated_pages=1, composing=0,
                                        supervised=1, validated=0, exceptions=1, preserved=1))

    def test_identity_with_different_punctuation_never_counts_as_translated(self):
        from PIL import Image
        row = line('r','Stop!','Stop.',box=[50,60,190,140],glyph_boxes=[[50,60,190,140]])
        page = self.seed(1,[row],'translated')
        with Image.new('RGB',(320,220),'white') as image:
            self.work.render(page,image=image)
        saved = self.page()
        self.assertEqual(saved['phase'],'review')
        self.assertEqual(saved['regions'][0]['preserved_reason'],'translation_identity')
        self.assertIn('coincide con el original',' '.join(saved['warnings']))
        self.assertEqual(self.store.composition_counts(self.project)['translated'],0)
        self.assertEqual(self.store.editorial_progress(self.project)['translated_pages'],0)

    def test_editorial_profile_change_reopens_secondary_but_not_confirmed_regions(self):
        credit = line('credit', 'Drawn by Sora', kind='credit')
        manual = line('fixed', 'Drawn by Nao', 'Dibujo de Nao', manual_translation=True, kind='credit')
        page = self.seed(1, [credit, manual])
        editorial.direct(self.work, page, self.options)
        self.assertTrue(page['regions'][0]['editorial_preserve'])
        self.work.save(page, phase='done')
        changed = self.store.options(self.project, {'editorial_profile': 'exhaustive'})
        self.assertEqual(changed, (1, 1))
        reopened = self.page()
        self.assertEqual(reopened['phase'], 'ocr')
        self.assertTrue(reopened['regions'][0]['refresh_translation'])
        self.assertFalse(reopened['regions'][1].get('refresh_translation'))
        editorial.direct(self.work, reopened, self.store.project(self.project)['options'])
        self.assertFalse(reopened['regions'][0]['editorial_preserve'])

    def test_reviews_all_clean_turns_once_beyond_four_and_keeps_user_edits(self):
        clean = [line(f'r{i}', f'Take parcel {i}.', f'Lleva el paquete {i}.') for i in range(8)]
        manual = line('edit', 'Wait!', '¡Espera!', manual_translation=True)
        saved = line('art', 'Gift', 'Regalo', editorial_preserve=True)
        page = self.seed(1, [*clean, manual, saved], 'translated')
        self.work.review(page, self.options)
        self.work.review(self.page(), self.options)
        result = self.page()
        self.assertEqual(result['diagnostics']['semantic'],
                         dict(eligible=8, evaluated=8, verified=8, changed=0))
        checked = [entry['source'] for task, data in self.answers.requests if task == 'review'
                   for entry in data['conversation'].values()]
        self.assertEqual(checked, [row['original'] for row in clean])
        self.assertEqual(result['regions'][-2:], [manual, saved])

    def test_interruption_releases_engine_then_resumes_at_first_unchecked_turn(self):
        rows = [line(f'r{i}', f'Parcel {i}.', f'Paquete {i}.') for i in range(7)]
        self.seed(1, rows, 'translated')

        def pause(task, data):
            if task == 'review' and len(self.answers.requests) == 1:
                self.store.status(self.project, 'pausing', ('running',))
                self.work.check()

        def publish(worker, page):
            if page['phase'] == 'translated':
                worker.save(page, phase='done')

        self.enterContext(patch.object(Work, 'render', publish))
        self.answers.hook = pause
        self.store.status(self.project, 'queued')
        self.work.run()
        self.assertEqual(self.store.project(self.project)['status'], 'paused')
        self.assertFalse(self.answers.active)
        self.assertIsNone(self.work.editorial_engine)
        paused = self.page()
        self.assertEqual(sum('semantic_review' in r for r in paused['regions']), 3)
        self.answers.hook = None
        reopened = Store(self.store.directory)
        reopened.recover()
        reopened.status(self.project, 'queued')
        Work(reopened, self.project).run()
        self.assertEqual(reopened.project(self.project)['status'], 'done')
        self.assertEqual(self.page()['diagnostics']['semantic']['verified'], 7)
        checked = [entry['source'] for task, data in self.answers.requests if task == 'review'
                   for entry in data['conversation'].values()]
        self.assertEqual(checked, [r['original'] for r in rows])
        self.translator.translate.assert_not_called()

    def test_director_interruption_reuses_only_complete_scene_groups(self):
        rows = [line(f'r{i}', f'Bring parcel {i}.') for i in range(7)]
        page = self.seed(1, rows)

        def interrupt(task, data):
            if task == 'scene' and len(self.answers.requests) == 1:
                self.store.status(self.project, 'pausing', ('running',))
                self.work.check()

        self.answers.hook = interrupt
        with self.assertRaises(Interrupted):
            editorial.direct(self.work, page, self.options)
        self.assertFalse(self.answers.active)
        self.assertIsNone(self.work.editorial_engine)
        saved = self.page()
        self.assertEqual(len(saved['diagnostics']['scenes']), 1)
        self.assertEqual(saved['phase'], 'ocr')
        self.answers.hook = None
        self.store.status(self.project, 'running')
        editorial.direct(Work(self.store, self.project), saved, self.options)
        sources = [text for task, data in self.answers.requests if task == 'scene' for text in data['lines'].values()]
        self.assertEqual(sources, [r['original'] for r in rows])
        self.assertEqual(len(self.page()['diagnostics']['scenes']), 3)
        for region in self.page()['regions']:
            self.assertEqual(region['scene_line']['source'], region['original'])

    def joined_pages(self):
        self.seed(2, [line('b', '…take the lantern.', speaker_id='same')])
        page = self.seed(1, [line('a', 'You should…', speaker_id='same')])
        self.translator.translate.return_value = 'Deberías llevar la linterna.'
        editorial.direct(self.work, page, self.options)
        self.work.translate(page, self.options)
        self.assertEqual(self.translator.translate.call_args.args[0], 'You should take the lantern.')
        self.assertNotIn('translation', self.page(2)['regions'][0])
        self.work.review(page, self.options)
        self.work.save(page, phase='done')
        return page

    def test_continuation_across_pages_is_translated_once_and_keeps_both_ids(self):
        page = self.joined_pages()
        following = self.page(2)
        editorial.direct(self.work, following, self.options)
        self.work.translate(following, self.options)
        self.assertEqual(self.translator.translate.call_count, 1)
        left, right = page['regions'][0], following['regions'][0]
        self.assertEqual((left['id'], right['id']), ('a', 'b'))
        self.assertEqual(left['continuity'], right['continuity'])
        self.assertEqual(left['translation'] + ' ' + right['translation'], self.translator.translate.return_value)
        self.assertEqual(self.store.scene_history(self.project, 2)[0]['pages'], [1, 2])

    def test_changed_following_ocr_invalidates_both_history_and_carry(self):
        self.joined_pages()
        following = self.seed(2, [line('b', '…carry the water.', speaker_id='same')])
        self.assertFalse(self.store.scene_history(self.project, 2))
        editorial.direct(self.work, following, self.options)
        self.assertNotIn('translation', following['regions'][0])

    def test_changed_following_speaker_blocks_old_carry(self):
        self.joined_pages()
        following = self.seed(2, [line('b', '…take the lantern.', speaker_id='other')])
        editorial.direct(self.work, following, self.options)
        self.assertNotIn('translation', following['regions'][0])

    def test_failed_rereview_must_not_count_the_old_verdict(self):
        row = line('a', 'Wait here.', 'Espera aquí.')
        page = self.seed(1, [row], 'translated')
        self.work.review(page, self.options)
        self.assertEqual(page['diagnostics']['semantic']['verified'], 1)
        revised = page['regions'][0] | {'translation': 'Ven aquí.'}
        page = self.seed(1, [revised], 'translated')

        def unavailable(task, data):
            raise TranslationError('simulated failure')

        self.answers.hook = unavailable
        self.work.review(page, self.options)
        self.assertEqual(page['diagnostics']['semantic']['verified'], 0)
        self.assertFalse(page['regions'][0].get('semantic_review', {}).get('verified'))
        self.assertTrue(page['diagnostics']['editorial_exceptions'])

    def test_same_page_correction_stores_the_revised_sentence_as_a_unit(self):
        page = self.seed(1, [line('a', 'You should…'), line('b', '…take the lantern.')])
        self.translator.translate.return_value = 'Deberías llevar el mapa.'
        self.answers.proposals['You should take the lantern.'] = 'Debes llevar la linterna.'
        editorial.direct(self.work, page, self.options)
        self.work.translate(page, self.options)
        self.work.review(page, self.options)
        saved = self.page()['regions']
        output = ' '.join(r['translation'] for r in saved)
        self.assertEqual(output, 'Debes llevar la linterna.')
        for row in saved:
            self.assertEqual(row['continuity']['translation'], output)
            self.assertEqual(row['semantic_review']['translation'], row['translation'])
            self.assertEqual(row['semantic_review']['region_id'], row['id'])

    def test_rejects_entire_correction_if_a_number_moves_to_a_different_balloon(self):
        page = self.seed(1, [line('a', 'Take these…'), line('b', '…2 blue lanterns.')])
        self.translator.translate.return_value = 'Llévate estas 2 linternas azules.'
        self.answers.proposals['Take these 2 blue lanterns.'] = 'Estas 2 linternas azules debes llevarte.'
        editorial.direct(self.work, page, self.options)
        self.work.translate(page, self.options)
        self.work.review(page, self.options)
        saved = self.page()['regions']
        self.assertEqual([r['translation'] for r in saved], [r['initial_translation'] for r in saved])
        self.assertEqual(' '.join(r['translation'] for r in saved), self.translator.translate.return_value)
        self.assertTrue(all(not r['semantic_review']['verified'] for r in saved))

    def test_second_page_cannot_overwrite_a_committed_sentence_part(self):
        first = self.joined_pages()
        following = self.page(2)
        editorial.direct(self.work, following, self.options)
        self.work.translate(following, self.options)
        self.answers.proposals['You should take the lantern.'] = 'Tendrías que llevar la lámpara.'
        self.work.review(following, self.options)
        self.assertEqual(first['regions'], self.page()['regions'])
        saved = self.page(2)['regions'][0]
        self.assertEqual(first['regions'][0]['translation'] + ' ' + saved['translation'],
                         self.translator.translate.return_value)
        self.assertFalse(saved['semantic_review']['verified'])


if __name__ == '__main__':
    unittest.main()
