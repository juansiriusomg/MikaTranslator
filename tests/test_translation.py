import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, PropertyMock, patch

from app.translation import LightTranslator, Reviewer, TranslationError, TranslationResourceError, Translator
from app.translation import (_finish_japanese_recipients, _make_wanted_actor_explicit, _neutralize_unverified_titles,
                             _protect_japanese_names, _restore_japanese_names)


def hypothesis(text):
    return SimpleNamespace(hypotheses=[[text, "</s>"]])


class LightTranslationTest(unittest.TestCase):
    def provider(self, *results):
        provider = LightTranslator()
        provider._active = True
        provider._source_tokens = Mock()
        provider._source_tokens.encode.side_effect = lambda sentence, out_type: [sentence]
        provider._target_tokens = Mock()
        provider._target_tokens.decode.side_effect = lambda tokens: tokens[0]
        provider._engine = Mock()
        provider._engine.translate_batch.return_value = results
        self.addCleanup(provider.close)
        return provider

    def test_translates_both_sentences_of_one_region(self):
        provider = self.provider(hypothesis("Encontramos la llave."), hypothesis("Guárdala bien."))
        with patch.object(provider, "supports", return_value=True), patch.object(provider, "_load"):
            translated = provider.translate("We found the key.\nKeep it safe.", "en")

        self.assertEqual(translated, "Encontramos la llave. Guárdala bien.")
        batches = provider._engine.translate_batch.call_args.args[0]
        self.assertEqual(batches, [["We found the key."], ["Keep it safe."]])

    def test_abbreviations_and_visual_line_wraps_stay_inside_sentences(self):
        provider = self.provider(hypothesis("El Dr. García llegó."), hypothesis("Abre la puerta."))
        with patch.object(provider, "supports", return_value=True), patch.object(provider, "_load"):
            provider.translate("Dr. Garcia\narrived. Open the\ndoor.", "en")

        batches = provider._engine.translate_batch.call_args.args[0]
        self.assertEqual(batches, [["Dr. Garcia arrived."], ["Open the door."]])

    def test_japanese_sentences_split_without_whitespace(self):
        provider = self.provider(hypothesis("Encontramos la llave."), hypothesis("Cuídala."))
        with patch.object(provider, "supports", return_value=True), patch.object(provider, "_load"):
            provider.translate("鍵を見つけた。大事に\nしてね。", "ja")

        batches = provider._engine.translate_batch.call_args.args[0]
        self.assertEqual(batches, [["鍵を見つけた。"], ["大事に してね。"]])

    def test_negative_answer_is_distinct_from_number_abbreviation(self):
        provider = self.provider(hypothesis("No."), hypothesis("Pregunta al número 7."))
        with patch.object(provider, "supports", return_value=True), patch.object(provider, "_load"):
            provider.translate("No. Ask No. 7.", "en")

        batches = provider._engine.translate_batch.call_args.args[0]
        self.assertEqual(batches, [["No."], ["Ask No. 7."]])

    def test_omitted_model_results_do_not_become_partial_translations(self):
        provider = self.provider(hypothesis("Encontramos la llave."))
        with patch.object(provider, "supports", return_value=True), patch.object(provider, "_load"):
            with self.assertRaisesRegex(TranslationError, "omitió frases"):
                provider.translate("We found the key. Keep it safe.", "en")

    def test_honors_a_confirmed_name_inside_a_japanese_dialogue(self):
        provider = self.provider(hypothesis("Ve a confesarte a Mina ahora mismo."))
        with patch.object(provider, "supports", return_value=True), patch.object(provider, "_load"):
            translated = provider.translate("今すぐ光に告白して来いよ", "ja", glossary={"光": "Kuroda"})

        self.assertEqual(translated, "Ve a declararte a Kuroda ahora mismo.")
        self.assertEqual(provider.last_name_evidence, [
            {"source": "光", "display": "Kuroda", "kind": "glossary", "evidence": "光 → Kuroda"},
        ])
        batches = provider._engine.translate_batch.call_args.args[0]
        self.assertEqual(batches, [["今すぐMinaに告白しに行けよ"]])


class JapaneseNamesTest(unittest.TestCase):
    dialogue = "今すぐ光に告白して来いよ"

    def protected(self, original=None, context=None, glossary=None):
        return _protect_japanese_names(original or self.dialogue, "ja", "es", context, glossary)

    def test_an_ambiguous_name_stays_in_the_original_script(self):
        text, names = self.protected(context=["光が教室で待っている。"])
        self.assertEqual(text, "今すぐMinaに告白して来いよ")
        self.assertEqual(names[0].kind, "unresolved")
        self.assertEqual(_restore_japanese_names("Ve a declararte a Mina ahora mismo.", names),
                         "Ve a declararte a 光 ahora mismo.")

    def test_requires_written_evidence_for_a_kana_reading(self):
        _, names = self.protected(context=["P. 5: 光（ひかる）が教室で待っている。"])
        self.assertEqual((names[0].display, names[0].kind, names[0].evidence),
                         ("Hikaru", "context_reading", "光（ひかる）"))
        _, names = self.protected(original="今すぐ光（ヒカリ）に告白してこいよ")
        self.assertEqual((names[0].display, names[0].kind, names[0].evidence),
                         ("Hikari", "source_reading", "光（ヒカリ）"))

    def test_prior_translations_and_conflicting_kana_are_not_authority(self):
        for context in (["光が来た。 → Llegó 光（Kuroda）."], ["光（ひかる）", "光（ひかり）"]):
            with self.subTest(context=context):
                _, names = self.protected(context=context)
                self.assertEqual(names[0].display, "光")
                self.assertEqual(names[0].kind, "unresolved")

    def test_protects_names_in_personal_speech_and_keeps_literal_light(self):
        _, names = self.protected(original="葵に告白してこい。恵に好きだって言ってこい。")
        self.assertEqual([name.display for name in names], ["葵", "恵"])
        literal = "トンネルの先に小さな光が見えた。"
        self.assertEqual(self.protected(original=literal), (literal, ()))

    def test_refuses_missing_or_duplicated_names(self):
        _, names = self.protected()
        for translation in ("Ve a confesarte a la luz.", "Ve a ver a Mina y a Mina."):
            with self.subTest(translation=translation), self.assertRaisesRegex(TranslationError, "perdió o duplicó"):
                _restore_japanese_names(translation, names)

    def test_preserves_urgency_and_direction_of_the_imperative(self):
        text, names = self.protected()
        self.assertEqual(_finish_japanese_recipients("¡Ve ahora a declararte con Mina!", text, names, None),
                         "Ve a declararte a 光 ahora mismo.")
        self.assertEqual(_finish_japanese_recipients("Confiesa a Mina.", text, names, ["事件の真実を話すんだ。"]),
                         "Ve a confesárselo a 光 ahora mismo.")

    def test_recipient_grammar_edit_is_scoped(self):
        text, names = self.protected(original="明日、葵に告白してこい。")
        self.assertEqual(_finish_japanese_recipients("Ve a declararte con Mina mañana.", text, names, None),
                         "Ve a declararte a 葵 mañana.")
        literal = "Confiesa a la policía ahora."
        self.assertEqual(_finish_japanese_recipients(literal, "警察に告白してこい。", (), None), literal)

    def test_future_works_can_confirm_different_names_and_treatments(self):
        cast = [{'name': 'Torii', 'aliases': ['鳥居', '葵'], 'gender': 'f', 'address': 'señorita'},
                {'name': 'Ando', 'aliases': ['安藤'], 'gender': 'm', 'address': 'señor'},
                {'name': 'Yamada', 'aliases': ['山田'], 'gender': '', 'address': ''}]
        for source, draft, expected in (
            ('葵いるでしょ？', '¿Mina está ahí?', 'Torii está ahí, ¿verdad?'),
            ('葵に話しかけんなよ…', 'No hables con Mina.', 'No le hables a Torii…'),
            ('鳥居さんに聞いた。', 'Le pregunté al señor Mina.', 'Le pregunté a la señorita Torii.'),
            ('安藤さんが来た。', 'Vino la señorita Mina.', 'Vino el señor Ando.'),
            ('山田さんから聞いた。', 'Me enteré del señor Mina.', 'Me enteré de Yamada.'),
        ):
            with self.subTest(source=source):
                protected, names = _protect_japanese_names(source, 'ja', 'es', [], {}, cast)
                self.assertEqual(names[0].kind, 'character')
                self.assertEqual(_finish_japanese_recipients(draft, protected, names, []), expected)
        literal = '庭に青い光が差している。'
        other_cast = [{'name':'Natsuki', 'aliases':['光'], 'gender':'n', 'address':''}]
        self.assertEqual(_protect_japanese_names(literal, 'ja', 'es', [], {}, other_cast), (literal, ()))

    def test_unconfirmed_san_is_not_a_gendered_title_in_a_new_work(self):
        self.assertEqual(_neutralize_unverified_titles('山田さんを見た。', 'Vi al señor Yamada.'), 'Vi a Yamada.')
        self.assertEqual(_neutralize_unverified_titles('レオナさんが来た。', 'Llegó la señorita Leona.'), 'Llegó Leona.')
        self.assertEqual(_neutralize_unverified_titles('店員さんが来た。', 'Vino el señor de la tienda.'), 'Vino el señor de la tienda.')

    def test_wanted_actor_is_explicit_for_intransitive_action_but_not_a_recipient(self):
        cast = [{'name': 'Aoki', 'aliases': ['青木'], 'gender': 'f', 'address': 'señorita'}]
        for original, expected in (
            ('青木さんに明日早く来てほしい', 'Minaが明日早く来てほしい'),
            ('青木さんに会いに来てほしい', 'Minaに会いに来てほしい'),
            ('青木さんに話しに行ってほしい', 'Minaに話しに行ってほしい'),
        ):
            with self.subTest(original=original):
                guarded, names = _protect_japanese_names(original, 'ja', 'es', [], {}, cast)
                self.assertEqual(_make_wanted_actor_explicit(guarded, names), expected)

        guarded, names = _protect_japanese_names('青木さんに明日早く来てほしい', 'ja', 'es', [], {}, cast)
        self.assertEqual(_finish_japanese_recipients('Quiero que vengas pronto mañana, la señora Mina.', guarded, names, []),
                         'Quiero que la señorita Aoki venga pronto mañana.')
        self.assertEqual(_finish_japanese_recipients('Que venga antes con la señora Mina, por favor.', guarded, names, []),
                         'Que la señorita Aoki venga antes, por favor.')
        self.assertEqual(_finish_japanese_recipients('Señorita Mina, que vengas pronto mañana.', guarded, names, []),
                         'Que la señorita Aoki venga pronto mañana.')


class ReviewerTest(unittest.TestCase):
    def review(self, result, initial, *, original="彼女は鍵を見つけた。", alternative=None,
               context=None, token_counts=(110,), finish_reason="stop"):
        reviewer = Reviewer()
        content = json.dumps(result, ensure_ascii=False) if isinstance(result, dict) else result
        response = {"choices": [{"finish_reason": finish_reason, "message": {"content": content}}]}
        with (
            patch.object(Reviewer, "pid", new_callable=PropertyMock, return_value=123),
            patch.object(reviewer, "_prompt_token_count", side_effect=token_counts),
            patch.object(reviewer, "_request", return_value=response) as request,
        ):
            reviewed = reviewer.review(original, initial, alternative, source="ja", context=context)
        return reviewed, request.call_args.args[1]

    def test_accepts_alternative_with_literal_source_evidence(self):
        candidate = {
            "decision": "alternative", "translation": "Ella encontró la llave.",
            "justification": "彼女 indica que el sujeto es femenino.",
            "evidence": "彼女", "evidence_from": "original",
        }
        result, payload = self.review(candidate, "Él encontró la llave.", alternative="Ella encontró la llave.")
        self.assertEqual(result, {**candidate, "verified": True})
        schema = payload["response_format"]["json_schema"]["schema"]
        self.assertEqual(set(schema["required"]), set(candidate))
        self.assertFalse(schema["additionalProperties"])

    def test_rejects_invented_evidence_or_alternative(self):
        candidate = {
            "decision": "alternative", "translation": "Ella encontró la llave.",
            "justification": "El original indica que el sujeto es femenino.",
            "evidence": "主人公", "evidence_from": "original",
        }
        initial = "Él encontró la llave."
        for result, alternative in [(candidate, candidate["translation"]),
                                    ({**candidate, "evidence": "彼女"}, "Ella halló la llave.")]:
            with self.subTest(result=result, alternative=alternative):
                reviewed, _ = self.review(result, initial, alternative=alternative)
                self.assertEqual(reviewed["decision"], "keep")
                self.assertEqual(reviewed["translation"], initial)
                self.assertFalse(reviewed["verified"])

    def test_context_evidence_must_be_in_the_sent_prompt(self):
        candidate = {
            "decision": "revise", "translation": "Ella tenía la llave.",
            "justification": "La escena anterior identifica los pronombres de Mina.",
            "evidence": "pronombres femeninos", "evidence_from": "context",
        }
        initial = "Él tenía la llave."
        context = ["Mina usa pronombres femeninos."]
        kept, _ = self.review(candidate, initial, context=context)
        dropped, payload = self.review(candidate, initial, context=context, token_counts=(4096, 100))
        self.assertTrue(kept["verified"])
        self.assertEqual(dropped["translation"], initial)
        self.assertFalse(dropped["verified"])
        self.assertEqual(json.loads(payload["messages"][-1]["content"])["context"], [])

    def test_retains_initial_on_malformed_or_truncated_output(self):
        for content, finish_reason in [("{", "stop"), ("{}", "length")]:
            with self.subTest(finish_reason=finish_reason):
                reviewed, _ = self.review(content, "Ella encontró la llave.", finish_reason=finish_reason)
                self.assertEqual(reviewed["decision"], "keep")
                self.assertEqual(reviewed["translation"], "Ella encontró la llave.")
                self.assertFalse(reviewed["verified"])

    def test_a_keep_claim_never_counts_as_a_verified_correction(self):
        initial = "Quédate con la llave."
        candidate = {
            "decision": "keep", "translation": initial,
            "justification": "La traducción incluye todas las acciones del original.",
            "evidence": "", "evidence_from": "none",
        }
        result, _ = self.review(candidate, initial, original="Keep the key and give me the map.")
        self.assertEqual(result["translation"], initial)
        self.assertNotEqual(result["justification"], candidate["justification"])
        self.assertFalse(result["verified"])


class ModelMemoryTest(unittest.TestCase):
    def set_model_size(self, translator, file_bytes):
        translator.model_path = Mock(suffix=".gguf")
        translator.model_path.is_file.return_value = True
        translator.model_path.stat.return_value.st_size = file_bytes

    def test_large_model_is_rejected_before_launch_with_a_zero_user_floor(self):
        translator = Translator({"memory_floor_mib": 0, "backend": "cpu"})
        self.set_model_size(translator, 8 * (1024 ** 3))
        with (
            patch("psutil.virtual_memory", return_value=SimpleNamespace(available=4 * (1024 ** 3))),
            patch.object(translator, "_start") as start,
        ):
            with self.assertRaises(TranslationResourceError):
                translator.__enter__()
            start.assert_not_called()

    def test_small_default_artifact_passes_with_four_gib_available(self):
        translator = Translator({"context_tokens": 1536, "backend": "cpu"})
        self.set_model_size(translator, 1_348_432_160)
        with patch("psutil.virtual_memory", return_value=SimpleNamespace(available=4 * (1024 ** 3))):
            translator._validate_model_and_memory()


if __name__ == "__main__":
    unittest.main()
