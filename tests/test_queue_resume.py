from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PIL import Image
from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QApplication

from app.auto_resume import ResourceWait, limits_for_pause
from app.store import Store
from app.ui import Studio


PAUSE = 'LaMa pendiente por RAM disponible (2900 MiB). Se necesitan 3800 MiB.'
SAFE = {'ram_free': 5100, 'gpu_temperature': 55, 'vram_free': 1800}


class ResourceHysteresisTests(unittest.TestCase):
    def test_reconstruction_requires_its_own_margin_and_continuous_safe_samples(self):
        limits = limits_for_pause(PAUSE, {'mode': 'quality', 'backend': 'vulkan', 'memory_floor_mib': 5800})
        self.assertEqual((limits.ram, limits.vram), (4184, 0))
        wait = ResourceWait('project', 2, limits, earliest=100)
        self.assertFalse(wait.ready(SAFE, 96))
        self.assertFalse(wait.ready(SAFE, 100))
        self.assertFalse(wait.ready(SAFE, 105))
        self.assertFalse(wait.ready(SAFE | {'ram_free': 4000}, 109))
        self.assertFalse(wait.ready(SAFE, 113))
        self.assertFalse(wait.ready(SAFE, 118))
        self.assertTrue(wait.ready(SAFE, 124))

    def test_thermal_and_vram_pauses_require_verifiable_recovery(self):
        limits = limits_for_pause('Pausa automática para liberar recursos. Última lectura de presión · GPU a 87 °C, 220 MiB de VRAM libre.',
                                  {'mode': 'quality', 'backend': 'auto', 'vram_floor_mib': 1100})
        self.assertFalse(limits.safe(SAFE | {'gpu_temperature': None}))
        self.assertFalse(limits.safe(SAFE | {'gpu_temperature': 81}))
        self.assertFalse(limits.safe(SAFE | {'vram_free': 1300}))
        self.assertTrue(limits.safe(SAFE))
        self.assertIsNone(limits_for_pause('Vulkan requiere un motor instalado y una GPU NVIDIA con VRAM disponible.', {}))
        self.assertIsNone(limits_for_pause('Sesión interrumpida. Se recuperó el último avance guardado.', {}))


class StudioQueueRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='mika-queue-test-')
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.source = root / 'sample.tif'
        with Image.new('RGB', (80, 110), '#ffffff') as first, Image.new('RGB', (80, 110), '#e3e3e3') as second:
            first.save(self.source, save_all=True, append_images=[second])
        self.store = Store(root / 'studio')
        self.identifier, _ = self.store.add(self.source, ['0', '1'])
        no_worker = patch.object(Studio, 'start_next')
        no_worker.start()
        self.addCleanup(no_worker.stop)
        self.window = Studio(self.store)
        self.window.timer.stop()
        self.window.resources_timer.stop()
        self.addCleanup(self.window.close)

    def pause_for_resources(self):
        self.store.status(self.identifier, 'paused', message=PAUSE)
        self.window.worker_id = self.identifier
        self.window.process_finished(0, QProcess.ExitStatus.NormalExit)
        self.assertTrue(self.store.settings()['queue_hold'])
        return self.window.resource_wait

    def test_resume_is_opt_in_and_repeated_pauses_back_off(self):
        wait = self.pause_for_resources()
        for offset in (0, 5, 11):
            self.window.resume_when_safe(SAFE, wait.earliest + offset)
        self.assertEqual(self.store.project(self.identifier)['status'], 'paused')
        self.window.auto_resume_setting.setChecked(True)
        self.window.apply_settings()
        self.assertTrue(self.store.settings()['auto_resume_resources'])
        for offset in (0, 5, 11):
            self.window.resume_when_safe(SAFE, wait.earliest + offset)
        self.assertEqual(self.store.project(self.identifier)['status'], 'queued')
        self.assertFalse(self.window.queue_hold)
        later = self.pause_for_resources()
        self.assertGreater(later.limits.ram, wait.limits.ram)
        self.window.resume_when_safe(SAFE, later.earliest - 1)
        self.assertEqual(later.samples, 0)
        self.assertEqual(self.store.project(self.identifier)['status'], 'paused')

    def test_manual_pause_cancels_a_racing_worker_resource_notification(self):
        self.store.status(self.identifier, 'running')
        self.window.auto_resume_enabled = True
        self.window.worker_id = self.identifier
        self.window.request_interrupt('pausing', self.identifier)
        self.store.status(self.identifier, 'paused', message=PAUSE)
        self.window.process_finished(0, QProcess.ExitStatus.NormalExit)
        self.assertIsNone(self.window.resource_wait)
        self.assertEqual(self.store.project(self.identifier)['status'], 'paused')

    def test_stop_cancels_an_already_deferred_resume(self):
        self.window.auto_resume_enabled = True
        wait = self.pause_for_resources()
        self.window.request_interrupt('stopping', self.identifier)
        self.window.resume_when_safe(SAFE, wait.earliest + 120)
        self.assertIsNone(self.window.resource_wait)
        self.assertEqual(self.store.project(self.identifier)['status'], 'stopped')

    def test_reopening_holds_queue_without_reviving_a_previous_automatic_pause(self):
        self.store.configure({'auto_resume_resources': True})
        self.pause_for_resources()
        self.window.close()
        reopened = Studio(self.store)
        self.addCleanup(reopened.close)
        self.assertTrue(reopened.auto_resume_enabled)
        self.assertTrue(reopened.queue_hold)
        self.assertIsNone(reopened.resource_wait)
        self.assertEqual(self.store.project(self.identifier)['status'], 'paused')

    def test_progress_distinguishes_detected_translated_published_and_recovered(self):
        regions = [{'id': 'dialogue', 'translation': 'Abrimos.'}, {'id': 'manual', 'manual': True, 'translation': 'Hola.'},
                   {'id': 'skipped', 'skip': True, 'translation': 'ZZ'}, {'id': 'empty'},
                   {'id': 'number', 'original': '10 kg', 'translation': '10 kg'},
                   {'id': 'logo', 'original': 'ROAD', 'translation': 'Road'}]
        published = {'render': [{'region_id': 'dialogue', 'recovered': True}, {'region_id': 'manual'}]}
        preliminary = {'render': [{'region_id': 'partial', 'recovered': True}]}
        self.store.checkpoint(self.identifier, 1, 0, {'phase': 'done', 'regions': regions, 'diagnostics': published,
                                                      'translated_image': str(self.source)})
        self.store.checkpoint(self.identifier, 2, 0, {'phase': 'translated', 'regions': [{'id': 'part', 'translation': 'Sí.'}],
                                                      'diagnostics': preliminary, 'translated_image': str(self.source)})
        self.assertEqual(self.store.composition_counts(self.identifier),
                         {'detected': 6, 'translated': 3, 'composed': 2, 'recovered': 1})
        self.window.composition_refresh = (None, 0)
        self.window.tick()
        self.assertIn('Validadas 1 · Pendientes 1', self.window.subline.text())
        self.assertIn('2 compuestas · 1 recuperadas', self.window.composition_label.text())
