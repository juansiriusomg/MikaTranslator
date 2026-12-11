from dataclasses import replace
import hashlib
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from app.reconstruction import (LAMA_IDENTITY, LamaDeferred, LamaReconstructor,
                                LamaUnavailable, _run_tile, repair_pattern_agreement,
                                repair_quality, structured_repair_context)
from app.repair_cache import MIGAN_IDENTITY, RepairCache
from scripts.install_ocr import install_asset
from tests.quality_reconstruction import samples


class ReconstructionTests(unittest.TestCase):
    def test_native_scale_and_padding_keep_every_unmasked_pixel(self):
        image = np.arange(91 * 113 * 3, dtype=np.uint8).reshape((91, 113, 3)) % 220
        mask = np.zeros(image.shape[:2], dtype=np.uint8)
        mask[26:65, 32:76] = 255
        expected = image.copy()
        expected[mask != 0] += 17

        def predict(session, tensors, **kwargs):
            self.assertEqual(tensors['image'].shape, (1, 3, 512, 512))
            self.assertEqual(tensors['mask'].shape, (1, 1, 512, 512))
            self.assertEqual(tensors['mask'].sum(), np.count_nonzero(mask))
            native = np.rint(tensors['image'][0].transpose(1, 2, 0) * 255).astype(np.uint8)
            np.testing.assert_array_equal(native[210:301, 199:312], image)
            return native + 17

        checkpoint = Mock()
        with (LamaReconstructor() as repair, patch.object(repair, '_model') as start,
              patch('app.reconstruction._run_tile', side_effect=predict)):
            result = repair.repair(image, mask, checkpoint=checkpoint)
        np.testing.assert_array_equal(result, expected)
        start.assert_called_once()
        self.assertEqual(checkpoint.call_count, 2)

    def test_mosaics_use_original_context_and_merge_only_masked_pixels(self):
        horizontal = np.indices((94, 765))[1] % 190
        image = np.repeat(horizontal[:, :, None], 3, axis=2).astype(np.uint8)
        mask = np.zeros(image.shape[:2], dtype=np.uint8)
        mask[39:61, 45:718] = 255
        expected = image.copy()
        expected[mask != 0] += 15

        def predict(session, tensors, **kwargs):
            return 15 + np.rint(tensors['image'][0].transpose(1, 2, 0) * 255).astype(np.uint8)

        with (LamaReconstructor() as repair, patch.object(repair, '_model'),
              patch('app.reconstruction._run_tile', side_effect=predict) as infer):
            result = repair.repair(image, mask)
        self.assertEqual(infer.call_count, 2)
        np.testing.assert_array_equal(result, expected)

    def test_disagreeing_mosaics_are_rejected_as_a_whole(self):
        image = np.zeros((94, 765, 3), dtype=np.uint8)
        mask = np.zeros(image.shape[:2], dtype=np.uint8)
        mask[39:61, 45:718] = 255
        with (LamaReconstructor() as repair, patch.object(repair, '_model'),
              patch('app.reconstruction._run_tile', side_effect=[
                  np.full((512, 512, 3), value, dtype=np.uint8) for value in (50, 130)
              ])):
            repair._session = object()
            with self.assertRaisesRegex(LamaUnavailable, 'discrepan'):
                repair.repair(image, mask)
            self.assertIsNone(repair._session)
        self.assertFalse(image.any())

    def test_insufficient_ram_defers_loading_and_empty_mask_returns_source(self):
        image = np.zeros((32, 30, 3), dtype=np.uint8)
        mask = np.zeros(image.shape[:2], dtype=np.uint8)
        with (LamaReconstructor() as repair, patch('app.reconstruction._open_session') as start,
              patch('app.reconstruction.psutil.virtual_memory', return_value=SimpleNamespace(available=2000*1024**2))):
            np.testing.assert_array_equal(repair.repair(image, mask), image)
            mask[8:20, 8:20] = 255
            with self.assertRaises(LamaDeferred):
                repair.repair(image, mask)
            start.assert_not_called()

    def test_checkpoint_interrupts_active_inference_with_its_original_exception(self):
        class Stopped(Exception):
            pass

        class WaitingSession:
            def run(self, outputs, inputs, *, run_options):
                deadline = monotonic() + 2
                while not run_options.terminate and monotonic() < deadline:
                    sleep(.02)
                raise RuntimeError('inference interrupted')

        with self.assertRaisesRegex(Stopped, 'paused'):
            _run_tile(WaitingSession(), {}, checkpoint=Mock(side_effect=Stopped('paused')),
                      timeout_seconds=3, running_mib=0)

    def test_quality_checks_repair_and_rejects_changed_artwork_or_flattened_texture(self):
        source = np.full((60, 80, 3), 220, dtype=np.uint8)
        mask = np.zeros(source.shape[:2], dtype=np.uint8)
        mask[12:45, 18:55] = 255
        clean = source.copy()
        source[mask != 0] = 15
        self.assertTrue(repair_quality(source, clean, mask).accepted)
        self.assertEqual(repair_quality(source, source.copy(), mask).reason, 'unchanged')
        clean[0, 0] = 0
        self.assertEqual(repair_quality(source, clean, mask).reason, 'outside_mask')
        clean[0, 0] = 220
        clean[mask != 0] = 75
        self.assertEqual(repair_quality(source, clean, mask).reason, 'boundary')
        clean[mask != 0] = 220
        noisy = (np.indices(mask.shape).sum(axis=0) % 2 == 0)
        noisy[:14, :] = noisy[43:, :] = False
        noisy[:, :20] = noisy[:, 53:] = False
        clean[noisy & (mask != 0)] = 135
        self.assertEqual(repair_quality(source, clean, mask).reason, 'texture')

        y, x = np.indices((60, 80))
        periodic = 220 - 90 * ((x+y) % 4 == 0)
        patterned = np.repeat(periodic[:, :, None], 3, axis=2).astype(np.uint8)
        source = patterned.copy()
        source[mask != 0] = 10
        self.assertTrue(repair_quality(source, patterned, mask).accepted)
        patterned[mask != 0] = 198
        self.assertEqual(repair_quality(source, patterned, mask).reason, 'texture')


    def test_structure_guard_distinguishes_line_art_and_hatching_from_smooth_color(self):
        for name, (background, original, ink, mask) in samples():
            with self.subTest(name=name):
                structured = name != 'degradado'
                self.assertEqual(structured_repair_context(original, mask), structured)
                telea = cv2.inpaint(original, mask, 3, cv2.INPAINT_TELEA)
                clean_agreement = repair_pattern_agreement(original, background, mask)
                telea_agreement = repair_pattern_agreement(original, telea, mask)
                if structured:
                    self.assertGreater(clean_agreement, .95)
                    self.assertLess(telea_agreement, .50)
                else:
                    self.assertIsNone(clean_agreement)
                    self.assertIsNone(telea_agreement)

    def test_masked_artificial_strokes_cannot_create_background_structure_evidence(self):
        image = np.full((80, 120, 3), 210, dtype=np.uint8)
        mask = np.zeros(image.shape[:2], dtype=np.uint8)
        mask[22:58, 30:96] = 255
        image[24:56:3, 32:94] = 0
        self.assertFalse(structured_repair_context(image, mask))
        self.assertIsNone(repair_pattern_agreement(image, image, mask))


class ReconstructionCacheTests(unittest.TestCase):
    def test_keys_keep_backend_weights_settings_mask_and_pipeline_independent(self):
        mask = np.zeros((12, 12), dtype=np.uint8)
        mask[2:5, 2:8] = 255
        image = np.zeros((12, 12, 3), dtype=np.uint8)
        candidates = (MIGAN_IDENTITY, LAMA_IDENTITY,
                      replace(LAMA_IDENTITY, model_version='revision-two'),
                      replace(LAMA_IDENTITY, weights_sha256='test-revision'),
                      replace(LAMA_IDENTITY, mask_version='new-mask'),
                      replace(LAMA_IDENTITY, pipeline_version='new-pipeline'),
                      replace(LAMA_IDENTITY, parameters=(('tile', 254),)))
        with TemporaryDirectory() as scratch:
            path = Path(scratch)
            cache = RepairCache(path)
            for index, identity in enumerate(candidates, 1):
                evaluator = Mock(return_value=np.full_like(image, index))
                result = cache.apply(image, mask, evaluator, identity=identity)
                self.assertTrue((result[mask != 0] == index).all())
                evaluator.assert_called_once()
                result = RepairCache(path).apply(image, mask, evaluator, identity=identity)
                self.assertTrue((result[mask != 0] == index).all())
                evaluator.assert_called_once()
            self.assertEqual(len(list(path.glob('*.rgb'))), len(candidates))
            self.assertEqual(replace(LAMA_IDENTITY, parameters=LAMA_IDENTITY.parameters[::-1]), LAMA_IDENTITY)

    def test_legacy_migan_key_is_usable_with_unchanged_identity(self):
        mask = np.zeros((12, 12), dtype=np.uint8)
        mask[2:5, 2:8] = 255
        image = np.zeros((12, 12, 3), dtype=np.uint8)
        prefix = b'mika:migan_pipeline_v2:masked-rgb-v1:' + str(image.shape).encode('ascii')
        legacy_key = hashlib.sha256(prefix + image.tobytes() + mask.tobytes()).hexdigest()
        with TemporaryDirectory() as scratch:
            path = Path(scratch)
            (path / (legacy_key + '.rgb')).write_bytes(b'\x19' * (np.count_nonzero(mask) * 3))
            processor = Mock(side_effect=AssertionError('Existing repaired pixels should be reused'))
            result = RepairCache(path).apply(image, mask, processor)
            self.assertTrue((result[mask != 0] == 25).all())
            self.assertTrue((result[mask == 0] == 0).all())


class ReconstructionInstallTests(unittest.TestCase):
    def test_model_specific_limit_is_enforced_before_replacing_a_weight(self):
        new_weight = b'known model data'
        expected = hashlib.sha256(new_weight).hexdigest()
        with TemporaryDirectory() as scratch:
            target = Path(scratch) / 'model.onnx'
            target.write_bytes(b'previous model data')
            with patch('scripts.install_ocr.urlopen', return_value=BytesIO(new_weight)):
                with self.assertRaisesRegex(RuntimeError, 'excede'):
                    install_asset(target, 'test-only', expected, max_bytes=len(new_weight) - 1)
            self.assertEqual(target.read_bytes(), b'previous model data')
            with patch('scripts.install_ocr.urlopen', return_value=BytesIO(new_weight)):
                install_asset(target, 'test-only', expected, max_bytes=len(new_weight))
            self.assertEqual(target.read_bytes(), new_weight)
            self.assertEqual(list(target.parent.iterdir()), [target])


if __name__ == '__main__':
    unittest.main()
