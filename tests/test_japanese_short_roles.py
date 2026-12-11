import unittest

from app.japanese import nearby_character_evidence, plausible_reference
from app.translation import _finish_japanese_recipients, _japanese_source_for_model, _protect_japanese_names


CAST = [
    {"id": "hana", "name": "Hana", "aliases": ["花"]},
    {"id": "tsuki", "name": "Tsuki", "aliases": ["月"]},
]


class ShortJapaneseRolesTest(unittest.TestCase):
    def protected(self, source, context=()):
        return _protect_japanese_names(source, "ja", "es", context, {}, CAST)

    def test_adds_subject_particle_for_confirmed_person_before_a_place(self):
        original = "花駅前にいるの見える？"
        self.assertEqual(self.protected(original), (original, ()))
        guarded, names = self.protected(original, ["さっき花が来た。"])
        self.assertEqual(names[0].appearances[0].reason, "sujeto con lugar")
        self.assertEqual(_japanese_source_for_model(guarded, names), "Minaが駅前にいるの見える？")
        attachment = "¿Ves que está frente a la estación Mina?"
        self.assertEqual(_finish_japanese_recipients(attachment, guarded, names, []),
                         "¿Ves que Hana está frente a la estación?")
        already_correct = "¿Ves a Mina frente a la estación?"
        self.assertEqual(_finish_japanese_recipients(already_correct, guarded, names, []),
                         "¿Ves a Hana frente a la estación?")

    def test_hortative_uses_independent_context_before_turning_a_name_into_a_vocative(self):
        source = "じゃあ月帰ろうよ。"
        self.assertEqual(self.protected(source), (source, ()))
        self.assertTrue(plausible_reference(source, "月"))
        notes = nearby_character_evidence(source, ["花が来た。", "月が校門前にいる。"], CAST)
        self.assertEqual(notes, ["月が校門前にいる。"])
        guarded, names = self.protected(source, notes)
        self.assertEqual(names[0].appearances[0].reason, "vocativo exhortativo")
        self.assertEqual(_japanese_source_for_model(guarded, names), "じゃあ、Mina、帰ろうよ。")
        for draft, expected in (
            ("Bueno, volvamos a Mina.", "Bueno, volvamos, Tsuki."),
            ("¡Vamos a Mina!", "¡Vamos, Tsuki!"),
            ("Bueno, Mina, regresemos.", "Bueno, Tsuki, regresemos."),
        ):
            with self.subTest(draft=draft):
                self.assertEqual(_finish_japanese_recipients(draft, guarded, names, notes), expected)

    def test_literal_objects_and_explicit_destinations_stay_unprotected(self):
        destination_scene = ["月さんが来た。", "宇宙船で月へ行く。"]
        implied_destination = "じゃあ月行こうぜ。"
        self.assertEqual(self.protected(implied_destination, destination_scene), (implied_destination, ()))
        for literal in ("じゃあ月に行こうぜ。", "花が校門前に咲いているよ。", "じゃあ公園の花行こう。"):
            with self.subTest(literal=literal):
                self.assertEqual(self.protected(literal, ["月さんが来た。", "花さんを見た。"]), (literal, ()))
