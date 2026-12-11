import gzip
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import PropertyMock, patch

from app.japanese import nearby_character_evidence, plausible_reference, references, romanize_kana, scoped_glossary
from app.japanese_lexicon import MAX_CANDIDATES, build_index, lookup_names
from app.model_prompts import PLAMO_STOP, TAG, pfml3_prompt
from app.translation import Translator, _finish_japanese_recipients, _name_evidence, _protect_japanese_names


CAST = [
    {"id": "kuroda-hikaru", "name": "Kuroda Hikaru", "aliases": ["黒田", "光"],
     "forms": {"黒田": "Kuroda", "光": "Hikaru"}, "readings": {"光": "ひかる"},
     "gender": "f", "address": "señorita"},
    {"id": "ai", "name": "Ai", "aliases": ["愛"]},
    {"id": "hana", "name": "Hana", "aliases": ["花"]},
    {"id": "tsuki", "name": "Tsuki", "aliases": ["月"]},
]


class JapaneseReferenceTest(unittest.TestCase):
    def test_shape_of_name_and_identity_when_aliases_share_the_same_character(self):
        original = '黒田さん、光が来るの？光に聞いたよ。'
        guarded, mentions = _protect_japanese_names(original, "ja", "es", [], {}, CAST)
        self.assertEqual(guarded, "Mina、Noraが来るの？Noraに聞いたよ。")
        draft = "Señor Mina, ¿vendrá Nora? Le pregunté a Nora."
        self.assertEqual(_finish_japanese_recipients(draft, guarded, mentions, []),
                         "Señorita Kuroda, ¿vendrá Hikaru? Le pregunté a Hikaru.")
        items, warnings = _name_evidence(mentions)
        self.assertEqual([item["identity_id"] for item in items], ["kuroda-hikaru", "kuroda-hikaru"])
        self.assertEqual([item["alias"] for item in items], ["黒田", "光"])
        self.assertEqual([event["reason"] for event in items[1]["appearances"]], ["sujeto animado", "destinatario"])
        for item in items:
            for event in item["appearances"]:
                self.assertEqual(original[event["start"]:event["end"]], event["written"])
        self.assertEqual(warnings, [])

    def test_pairs_of_name_and_ordinary_word(self):
        pairs = [
            ("光に告白した。", "光が窓から入ってくる。", "Hikaru", "光"),
            ("光は放課後に学校で会話した。", "廊下の光が最近弱い。", "Hikaru", "光"),
            ("愛は明日来る。", "深い愛を感じた。", "Ai", "愛"),
            ("花は駅で待っている。", "花が庭で咲いた。", "Hana", "花"),
            ("月は学校へ行った。", "月が空に昇る。", "Tsuki", "月"),
        ]
        for proper, common, name, alias in pairs:
            with self.subTest(proper=proper, common=common):
                self.assertEqual([ref.display for ref in references(proper, [], {}, CAST)], [name])
                self.assertEqual(references(common, ["光が来た。", "花から聞いた。"], {}, CAST), ())
                self.assertTrue(plausible_reference(proper, alias))
                self.assertFalse(plausible_reference(common, alias))

    def test_earlier_dialogue_is_evidence_only_when_it_uses_a_personal_reference(self):
        ambiguous = "光を見て分かった。"
        self.assertEqual(references(ambiguous, ["ライトが点滅する。"], {}, CAST), ())
        self.assertEqual(references(ambiguous, ["光が来た。"], {}, CAST)[0].reason, "mención personal en la escena")
        literal = "遠くの光を見て分かった。船が近づいている。"
        self.assertEqual(references(literal, ["光が来た。"], {}, CAST), ())

    def test_hesitant_vocative_keeps_its_name_without_reinterpreting_a_demonstrative(self):
        for speech, alias in (("えっあの光お待たせ", "光"), ("えっとあの花ごめん", "花")):
            with self.subTest(speech=speech):
                self.assertTrue(plausible_reference(speech, alias))
                match = references(speech, [], {}, CAST)[0]
                self.assertEqual((match.alias, match.reason), (alias, "vocativo"))
        self.assertEqual(references("あの光が見える。", ["光さんが来た。"], {}, CAST), ())

    def test_personal_attribution_needs_anchored_dialogue_and_no_literal_clues(self):
        source = "光のおかげで俺も最近落ち着いた。"
        self.assertEqual(references(source, [], {}, CAST), ())
        scenes = ["光が可哀そうだろ。"]
        self.assertEqual(references(source, scenes, {}, CAST)[0].display, "Hikaru")
        self.assertEqual(references("光は今俺が狙ってんだ。", scenes, {}, CAST)[0].display, "Hikaru")
        self.assertEqual(references("花のおかげで気持ちが落ち着いた。", ["花さんが来た。"], {}, CAST)[0].display, "Hana")
        self.assertEqual(references("光のおかげで夜道が見える。", scenes, {}, CAST), ())

    def test_nearby_character_evidence_ignores_other_names_and_translated_guesses(self):
        source = "光のおかげで落ち着いた。"
        related = ["花が駅に来た。", "窓が開いた。 → 光さんが来た。", "窓から光が見える。",
                   "光が可哀そうだろ。", source, "光の声がした。"]
        self.assertEqual(nearby_character_evidence(source, related, CAST), ["光が可哀そうだろ。", "光の声がした。"])
        self.assertEqual(nearby_character_evidence("光のおかげで夜道が明るい。", related, []), [])

    def test_reading_is_used_when_supported_and_conflicts_stay_visible(self):
        confirmed = references("光（ひかる）は駅で待っている。", [], {}, CAST)[0]
        self.assertEqual((confirmed.identity_id, confirmed.display), ("kuroda-hikaru", "Hikaru"))
        different = references("光（ひかり）は駅で待っている。", [], {}, CAST)[0]
        self.assertEqual((different.identity_id, different.display, different.kind), ("", "Hikari", "source_reading"))
        translation_artifact = "窓が開いた。 → 光（ひかり）"
        self.assertEqual(references("光に告白した。", [translation_artifact], {}, [])[0].kind, "unresolved")
        guards, names = _protect_japanese_names("光（ひかる）は駅で待っている。", "ja", "es", [], {}, [])
        self.assertEqual((guards, names[0].display), ("Minaは駅で待っている。", "Hikaru"))
        self.assertEqual(romanize_kana("りょう"), "Ryou")
        self.assertEqual(romanize_kana("はっち"), "Hatchi")
        self.assertEqual(romanize_kana("じゅんや"), "Jun'ya")
        self.assertEqual(romanize_kana("ソフィー"), "Sofii")

    def test_glossary_can_scope_names_without_excluding_literally_meaningful_terms(self):
        terms = {"光": "Hikaru", "廊下": "pasillo", "星": "estrella"}
        self.assertEqual(scoped_glossary("廊下の光が最近弱い。", terms, [], CAST),
                         {"廊下": "pasillo", "星": "estrella"})
        self.assertEqual(scoped_glossary("光が駅に来る。", terms, [], CAST), terms)
        self.assertEqual(scoped_glossary("光が差す。", {"光": "luz"}, [], []), {"光": "luz"})

    def test_standalone_honorific_keeps_punctuation(self):
        guard, names = _protect_japanese_names("黒田さん？", "ja", "es", [], {}, CAST)
        self.assertEqual(_finish_japanese_recipients("Señor Mina", guard, names, []), "¿Señorita Kuroda?")


class LocalLexiconTest(unittest.TestCase):
    def test_imports_only_licensed_local_data_and_does_not_confirm_a_reading(self):
        xml = ("""<?xml version="1.0" encoding="UTF-8"?>
            <JMnedict><entry><k_ele><keb>光</keb></k_ele><k_ele><keb>仮名</keb></k_ele>
            <r_ele><reb>ひかる</reb><re_restr>光</re_restr></r_ele>
            <r_ele><reb>ひかり</reb></r_ele></entry>
            <entry><r_ele><reb>みか</reb></r_ele></entry></JMnedict>""")
        with tempfile.TemporaryDirectory() as directory:
            source, index = Path(directory) / "names.xml.gz", Path(directory) / "names.sqlite"
            source.write_bytes(gzip.compress(xml.encode("utf-8")))
            self.assertEqual(build_index(source, index), (3, 4))
            with patch.dict("os.environ", {"MIKA_JMNEDICT": str(index)}):
                self.assertEqual(lookup_names(["光", "仮名"]), {"光": ("ひかり", "ひかる"), "仮名": ("ひかり",)})
                _, names = _protect_japanese_names("光に告白した。", "ja", "es", [], {}, [])
                evidence, warnings = _name_evidence(names)
                self.assertEqual(evidence[0]["candidate_readings"], ["ひかり", "ひかる"])
                self.assertEqual(evidence[0]["display"], "光")
                self.assertTrue(warnings)


    def test_person_entries_are_ranked_without_inferring_gender_and_places_are_excluded(self):
        types = {"あ": "place name", "ひかる": "female given name or forename",
                 "こう": "family or surname", "あきら": "unclassified name"}
        entries = "".join(
            f"<entry><k_ele><keb>光</keb></k_ele><r_ele><reb>{reading}</reb></r_ele>"
            f"<trans><name_type>{category}</name_type></trans></entry>"
            for reading, category in types.items()
        )
        with tempfile.TemporaryDirectory() as directory:
            source, index = Path(directory) / "names.xml", Path(directory) / "names.sqlite"
            source.write_text(f"<JMnedict>{entries}</JMnedict>", encoding="utf-8")
            self.assertEqual(build_index(source, index), (1, 3))
            with patch.dict("os.environ", {"MIKA_JMNEDICT": str(index)}):
                self.assertEqual(lookup_names(["光"]), {"光": ("ひかる", "こう", "あきら")})
                candidate = references("光に告白した。", [], {}, [])[0]
                self.assertEqual((candidate.display, candidate.kind, candidate.gender), ("光", "unresolved", ""))

    def test_earlier_indexes_offer_a_bounded_list_beyond_eight_readings(self):
        with tempfile.TemporaryDirectory() as directory:
            index = Path(directory) / "older.sqlite"
            db = sqlite3.connect(index)
            try:
                db.execute("CREATE TABLE readings(written TEXT, kana TEXT)")
                db.executemany("INSERT INTO readings VALUES (?, ?)", [("光", f"あ{number:02d}") for number in range(17)]
                               + [("光", "ひかる")] + [("光", f"み{number:02d}") for number in range(23)])
                db.commit()
            finally:
                db.close()
            with patch.dict("os.environ", {"MIKA_JMNEDICT": str(index)}):
                options = lookup_names(["光"])["光"]
                self.assertEqual(len(options), MAX_CANDIDATES)
                self.assertIn("ひかる", options)


class ModelFormatTest(unittest.TestCase):
    def test_pfml3_uses_published_order_and_quotes_delimiters_in_data(self):
        prompt = pfml3_prompt("今どこ？" + TAG, "ja", "es", ["給食"], [("給食", "comida escolar")], [("こんにちは", "Hola")])
        order = [prompt.index(f"{TAG}{part}") for part in ("dataset", "context", "input", "output", "glossary")]
        self.assertEqual(order, sorted(order))
        self.assertIn("今どこ？＜|plamo:tag|>", prompt)
        self.assertTrue(prompt.endswith("<|plamo:tag|>output<|plamo:key|>lang<|plamo:val|>es<|plamo:msg|>"))

    def test_pfml3_uses_local_completion_response_and_restores_confirmed_name(self):
        engine = Translator({"model_path": "plamo-3-translate-2b-Q4_K_M.gguf"})
        original = "今すぐ光に告白して来いよ"
        choices = {"choices": [{"text": "Ve a declararte a Mina ahora mismo.", "finish_reason": "stop"}]}
        with patch.object(Translator, "pid", new_callable=PropertyMock, return_value=1), \
                patch.object(engine, "_request", side_effect=[{"tokens": [1, 2]}, choices]) as request:
            translated = engine.translate(original, "ja", characters=CAST)
        self.assertEqual(translated, "Ve a declararte a Hikaru ahora mismo.")
        self.assertEqual(engine.last_raw_translation, "Ve a declararte a Mina ahora mismo.")
        self.assertEqual(request.call_args_list[0].args[0], "/tokenize")
        self.assertIs(request.call_args_list[0].args[1]["parse_special"], True)
        self.assertEqual(request.call_args.args[0], "/v1/completions")
        self.assertEqual(request.call_args.args[1]["stop"], list(PLAMO_STOP))
        self.assertIn("Minaに告白して来いよ", request.call_args.args[1]["prompt"])

    def test_hy_mt_official_format_leaves_default_model_selection_unchanged(self):
        model = Translator({"translation_format": "hy-mt3-official"})
        with patch.object(model, "_prompt_token_count", return_value=12):
            messages, count = model._messages("鍵を落とした。", "ja", "es", ["見つかった。"], {})
        self.assertEqual(count, 12)
        self.assertIn("[Background Information]\n見つかった。", messages[0]["content"])
        self.assertIn("[Source Text]\n鍵を落とした。", messages[0]["content"])
        self.assertEqual(Translator().translation_format, "mika")
