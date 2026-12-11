from __future__ import annotations

import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from app.ctd_mask import CTDMask, INPUT_SIZE, _prepare_rgb, _restore_probabilities, _valid_weight, bounded_mask


class BoundedMaskTests(unittest.TestCase):
    def setUp(self):
        self.support = np.zeros((60, 84), dtype=np.uint8)
        self.support[10:50, 11:73] = 255
        self.prediction = np.zeros(self.support.shape, dtype=np.float32)
        self.prediction[20:38, 17:25] = .79
        self.prediction[20:38, 32:44] = .92

    def test_only_supported_components_with_a_confident_core_are_selected(self):
        self.prediction[26:31, 47:51] = .58
        self.prediction[5:7, 7:9] = .78
        mask = bounded_mask(self.prediction, self.support)
        self.assertIsNotNone(mask)
        self.assertEqual(mask.dtype, np.uint8)
        self.assertEqual(set(np.unique(mask)), {0, 255})
        self.assertEqual(np.count_nonzero(mask), 360)
        self.assertFalse(np.any(mask[self.support == 0]))
        self.assertFalse(np.any(mask[26:31, 47:51]))

    def test_large_bleed_is_rejected_instead_of_cropped_into_a_false_confidence(self):
        self.prediction[0:18, 76:83] = .84
        self.assertIsNone(bounded_mask(self.prediction, self.support))

    def test_weak_dense_and_invalid_predictions_are_rejected(self):
        self.assertIsNone(bounded_mask(np.minimum(self.prediction, .66), self.support))
        self.assertIsNone(bounded_mask(np.where(self.support, .95, .03), self.support))
        self.prediction[20, 20] = np.nan
        self.assertIsNone(bounded_mask(self.prediction, self.support))


class PreprocessingTests(unittest.TestCase):
    def test_rgb_order_and_bottom_padding(self):
        rgb = np.empty((12, 24, 3), dtype=np.uint8)
        rgb[:, :] = [237, 91, 23]
        tensor, size = _prepare_rgb(rgb)
        self.assertEqual(tensor.shape, (1, 3, INPUT_SIZE, INPUT_SIZE))
        self.assertEqual(size, (INPUT_SIZE, INPUT_SIZE // 2))
        np.testing.assert_allclose(tensor[0, :, 0, 0], rgb[0, 0] / 255)
        self.assertFalse(tensor[0, :, size[1]:].any())

    def test_projection_discards_padded_mask_and_ignores_other_outputs(self):
        output = np.zeros((1, 1, 16, 16), dtype=np.float32)
        output[0, 0, :8, :] = .80
        output[0, 0, 8:, :] = .20
        boxes = np.zeros((1, 30, 6), dtype=np.float32)
        restored = _restore_probabilities([boxes, output], (INPUT_SIZE // 2, INPUT_SIZE // 2), (8, 8))
        self.assertEqual(restored.shape, (8, 8))
        self.assertGreater(restored.min(), .79)
        self.assertIsNone(_restore_probabilities([output, output], (INPUT_SIZE, INPUT_SIZE), (8, 8)))


class OptionalModelTests(unittest.TestCase):
    def test_only_matching_bytes_reach_session_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            weight = Path(directory) / 'model.onnx'
            expected = b'known'
            weight.write_bytes(b'alter')
            with (patch('app.ctd_mask.MODEL_BYTES', len(expected)),
                  patch('app.ctd_mask.MODEL_SHA', hashlib.sha256(expected).hexdigest()),
                  patch('app.ctd_mask._load_session') as load):
                rgb = np.zeros((30, 30, 3), dtype=np.uint8)
                support = np.full(rgb.shape[:2], 255, dtype=np.uint8)
                with CTDMask(weight, minimum_available_mib=0) as candidate:
                    self.assertIsNone(candidate.suggest(rgb, support))
                load.assert_not_called()
                weight.write_bytes(expected)
                self.assertTrue(_valid_weight(weight))

    def test_bounded_model_can_be_released_then_reopened(self):
        shape = (60, 84)
        image = np.zeros((*shape, 3), dtype=np.uint8)
        support = np.zeros(shape, dtype=np.uint8)
        support[10:50, 11:73] = 255
        prediction = np.zeros(shape, dtype=np.float32)
        prediction[20:40, 20:34] = .83
        with (patch('app.ctd_mask._valid_weight', return_value=True) as verify,
              patch('app.ctd_mask._load_session') as load,
              patch('app.ctd_mask._infer', return_value=[]),
              patch('app.ctd_mask._restore_probabilities', return_value=prediction)):
            with CTDMask(minimum_available_mib=0) as candidate:
                self.assertEqual(verify.call_count, 0)
                mask = candidate.suggest(image, support)
                self.assertEqual(np.count_nonzero(mask), 280)
                candidate.suggest(image, support)
                self.assertEqual(load.call_count, 1)
                candidate.close()
                np.testing.assert_array_equal(candidate.suggest(image, support), mask)
                self.assertEqual(verify.call_count, 2)
                self.assertEqual(load.call_count, 2)
            self.assertIsNone(candidate._session)

    def test_memory_and_geometry_preflight_avoid_loading(self):
        with (patch('app.ctd_mask._valid_weight') as verify,
              patch('app.ctd_mask.psutil.virtual_memory') as memory):
            memory.return_value.available = 2 * 1024 ** 3
            image = np.zeros((64, 32, 3), dtype=np.uint8)
            support = np.full(image.shape[:2], 255, dtype=np.uint8)
            candidate = CTDMask()
            self.assertIsNone(candidate.suggest(image, support))
            self.assertIsNone(candidate.suggest(image, support.T))
            verify.assert_not_called()


if __name__ == '__main__':
    unittest.main()
