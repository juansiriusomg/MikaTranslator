import unittest
from unittest.mock import PropertyMock, patch

from app.translation import Translator, _finish_japanese_recipients, _protect_japanese_names


CAST = [
    {"id": "nami", "name": "Nami", "aliases": ["波"], "gender": "f", "address": "señorita"},
    {"id": "morita", "name": "Morita", "aliases": ["森田"], "gender": "m", "address": "señor"},
]


class OpponentTranslationTest(unittest.TestCase):
    def finish(self, source, draft):
        guarded, names = _protect_japanese_names(source, "ja", "es", [], {}, CAST)
        warnings = []
        output = _finish_japanese_recipients(draft, guarded, names, [], warnings=warnings)
        return output, warnings

    def test_keeps_person_as_opponent_and_preserves_inflection(self):
        for source, draft, expected in (
            ("波に負けたんだから練習しよう。", "Como perdiste a Mina, vamos a practicar.", "Como perdiste contra Nami, vamos a practicar."),
            ("波にはもう負けない。", "Ya no perderé a Mina.", "Ya no perderé contra Nami."),
            ("森田さんにも負けた。", "También perdí al señor Mina.", "También perdí contra el señor Morita."),
            ("波さんに負けなかった。", "No perdiste a la señorita Mina.", "No perdiste contra la señorita Nami."),
            ("決勝で、波にまた負けるかも。", "En la final, quizá pierda a Mina otra vez.", "En la final, quizá pierda contra Nami otra vez."),
        ):
            with self.subTest(source=source):
                self.assertEqual(self.finish(source, draft), (expected, []))

    def test_leaves_ordinary_loss_and_already_correct_competition_unchanged(self):
        for source, draft, expected in (
            ("森田を昨日失った。", "Ayer perdí a Mina.", "Ayer perdí a Morita."),
            ("波に負けた。", "Mina me ganó.", "Nami me ganó."),
            ("波に負けた。", "Perdí ante Mina.", "Perdí ante Nami."),
            ("森田に負けた。", "Perdí la final contra Mina.", "Perdí la final contra Morita."),
        ):
            with self.subTest(source=source):
                self.assertEqual(self.finish(source, draft), (expected, []))

    def test_requests_review_when_the_same_name_has_two_different_roles(self):
        source = "森田に負けたし、森田を失った。"
        draft = "Perdí a Mina y también perdí a Mina."
        output, warnings = self.finish(source, draft)
        self.assertEqual(output, "Perdí a Morita y también perdí a Morita.")
        self.assertEqual(len(warnings), 1)
        self.assertIn("oponente", warnings[0])

    def test_raw_model_output_is_retained_for_the_audit(self):
        source = "波に負けたんだから練習しよう。"
        draft = "Como perdiste a Mina, vamos a practicar."
        engine = Translator({"translation_format": "pfml3"})
        response = {"choices": [{"text": draft, "finish_reason": "stop"}]}
        with patch.object(Translator, "pid", new_callable=PropertyMock, return_value=1), \
                patch.object(engine, "_request", side_effect=[{"tokens": [1, 2]}, response]):
            translated = engine.translate(source, "ja", characters=CAST)
        self.assertEqual(engine.last_raw_translation, draft)
        self.assertEqual(translated, "Como perdiste contra Nami, vamos a practicar.")
        self.assertEqual(engine.last_name_evidence[0]["appearances"][0]["reason"], "oponente")
        self.assertEqual(engine.last_warnings, [])
