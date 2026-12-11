from io import BytesIO
import unittest

from PIL import Image

from app.imaging import _language, _language_identifier, detect_regions
from tests.composition_fixtures import composition_cases, holdout_cases


class EffectOCRRecoveryTests(unittest.TestCase):
    def test_clipped_mimetic_recovers_kana_and_separate_page_coordinates(self):
        fixture = next(case for case in composition_cases() if case.name == "fragmented_outlined_black")
        with fixture.source, fixture.clean, BytesIO() as encoded:
            fixture.source.save(encoded, "JPEG", quality=99, optimize=True)
            encoded.seek(0)
            with Image.open(encoded) as image:
                (result,) = detect_regions(image, "rtl", "auto", hybrid=True)
        self.assertEqual(result["original"], "ドキドキ")
        self.assertEqual(result["raw_ocr"], "キドキ")
        self.assertEqual(result["kind"], "sfx")
        self.assertEqual(result["ocr_recovery"]["corroborating_views"], 2)
        self.assertEqual(len(result["glyph_boxes"]), 4)
        self.assertEqual(result["glyph_boxes"][0][0], result["box"][0])
        self.assertTrue(all(a[2] < b[0] for a,b in zip(result["glyph_boxes"], result["glyph_boxes"][1:])))

    def test_rotated_effect_requires_two_polarities_for_small_kana(self):
        fixture = next(case for case in holdout_cases() if case.name == "holdout_oblique_sound")
        with fixture.source, fixture.clean, BytesIO() as encoded:
            fixture.source.save(encoded, "JPEG", quality=99, optimize=True)
            encoded.seek(0)
            with Image.open(encoded) as image:
                (result,) = detect_regions(image, "rtl", "auto", hybrid=True)
        self.assertEqual(result["original"], "ガチャ")
        self.assertEqual(result["raw_ocr"], "ガチヤ")
        self.assertEqual(result["kind"], "sfx")
        self.assertEqual(result["ocr_recovery"]["code"], "small_kana")
        self.assertEqual(result["ocr_recovery"]["corroborating_views"], 2)
        from tests.quality_workflow import overlap
        self.assertGreater(overlap(result["box"], fixture.regions[0]["box"]), .55)

    def test_fragmented_effect_combines_only_confirmed_glyphs(self):
        fixture = next(case for case in holdout_cases() if case.name == "holdout_separate_sound")
        with fixture.source, fixture.clean, BytesIO() as encoded:
            fixture.source.save(encoded, "JPEG", quality=99, optimize=True)
            encoded.seek(0)
            trace = {}
            with Image.open(encoded) as image:
                (result,) = detect_regions(image, "rtl", "auto", hybrid=True, trace=trace)
        self.assertEqual((result["raw_ocr"],result["original"]), ("ザザ","ザワザワ"))
        self.assertEqual(result["ocr_recovery"]["code"], "staggered_effect")
        self.assertEqual(len(result["glyph_boxes"]), 4)
        self.assertEqual(len(trace["groups"]), 1)
        self.assertEqual(len(trace["groups"][0]["detection_ids"]), 2)

    def test_short_but_specific_english_keeps_legitimate_ambiguous_signs(self):
        if _language_identifier() is None:
            self.skipTest("El identificador local de idioma es opcional")
        self.assertEqual(_language("Give me a minute.", "", False), "en")
        self.assertEqual(_language("STATION", "", False), "unknown")
        self.assertEqual(_language("Je suis ici.", "", False), "fr")
