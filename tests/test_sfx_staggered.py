from __future__ import annotations

from io import BytesIO
from unittest.mock import Mock
import unittest

from PIL import Image

from app.imaging import _ocr_engine
from app.sfx_staggered import recover_staggered_effects
from tests.composition_fixtures import holdout_cases


def _anchor(identifier, box, text="ザ", confidence=.98):
    return {"id": identifier, "box": box, "original": text, "kind": "art_text",
            "language": "ja", "vertical": False, "confidence": confidence}


class StaggeredEffectTests(unittest.TestCase):
    def setUp(self):
        for case in holdout_cases():
            if case.name == "holdout_separate_sound":
                self.fixture = case
                break
            case.source.close()
            case.clean.close()
        self.addCleanup(self.fixture.source.close)
        self.addCleanup(self.fixture.clean.close)
        self.anchors = [_anchor("right", [431, 154, 570, 283]),
                        _anchor("left", [122, 165, 217, 269], confidence=.603)]

    def test_real_local_recrop_recovers_all_four_glyphs(self):
        engine = _ocr_engine()

        def recognize(image):
            _, text, confidence = engine(image, use_det=False, use_cls=False, use_rec=True)
            return (text[0], confidence[0]) if text and confidence else ("", 0.0)

        count = Mock(wraps=recognize)
        with BytesIO() as jpeg:
            self.fixture.source.save(jpeg, "JPEG", quality=99, optimize=True)
            jpeg.seek(0)
            with Image.open(jpeg) as page:
                before = page.tobytes()
                results = recover_staggered_effects(page, self.anchors, count)

                self.assertEqual(page.tobytes(), before)
        self.assertEqual(len(results), 1)
        result, = results
        self.assertEqual(result["text"], "ザワザワ")
        self.assertEqual(result["region_ids"], ("left", "right"))
        self.assertGreaterEqual(result["confidence"], .94)
        self.assertLessEqual(count.call_count, 6)
        boxes = result["glyph_boxes"]
        self.assertEqual(len(boxes), 4)
        self.assertTrue(all(first[2] < second[0] for first, second in zip(boxes, boxes[1:])))
        for left, top, right, bottom in boxes:
            self.assertTrue(self.fixture.ink[top:bottom, left:right].any())

    def test_does_not_add_kana_where_only_original_anchors_are_visible(self):
        recognize = Mock(return_value=("ザワザワ", .99))
        with self.fixture.source.copy() as partial:
            for bounds in ((283, 190, 381, 306), (617, 190, 722, 306)):
                with self.fixture.clean.crop(bounds) as background:
                    partial.paste(background, bounds[:2])
            self.assertEqual(recover_staggered_effects(partial, self.anchors, recognize), [])
        recognize.assert_not_called()

    def test_does_not_replace_existing_neighbor(self):
        neighbor = _anchor("neighbor", [290, 204, 372, 287], text="メモ")
        recognize = Mock(return_value=("ザワザワ", .99))
        regions = self.anchors + [neighbor]

        self.assertEqual(recover_staggered_effects(self.fixture.source, regions, recognize), [])
        recognize.assert_not_called()

    def test_disagrees_with_existing_kana_even_if_the_new_effect_looks_known(self):
        anchors = [self.anchors[0], self.anchors[1] | {"original": "ゴ"}]
        recognize = Mock(return_value=("ザワザワ", .99))

        self.assertEqual(recover_staggered_effects(self.fixture.source, anchors, recognize), [])
        self.assertLessEqual(recognize.call_count, 8)

    def test_two_disagreeing_readings_remain_unconfirmed_under_the_page_budget(self):
        recognize = Mock(side_effect=[("ザワザワ", .96), ("ザーザー", .99)] * 4)

        self.assertEqual(recover_staggered_effects(self.fixture.source, self.anchors, recognize, limit=20), [])
        self.assertGreaterEqual(recognize.call_count, 2)
        self.assertLessEqual(recognize.call_count, 8)
