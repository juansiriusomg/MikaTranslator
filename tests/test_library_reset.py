from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QMessageBox, QPlainTextEdit

from app.exporting import export
from app.imaging import unread_balloon_count
from app.store import Store
from app.ui import Studio
from tests.fixtures import create_fixtures


class LibraryResetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix='mika-reset-test-')
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.store = Store(self.root / 'data')
        self.source = create_fixtures(self.root / 'source')['multi_pdf']
        self.cast = [{'name': 'Torii', 'aliases': ['鳥居', '葵'], 'gender': 'f', 'address': 'señorita'}]
        self.identifier, _ = self.store.add(self.source, ['0', '1'], {'characters': self.cast})

    def test_start_over_replaces_ocr_and_keeps_archive_and_confirmed_cast(self):
        identifier = self.identifier
        original_bytes = self.source.read_bytes()
        published = self.store.illustration(identifier) / 'page.png'
        published.write_bytes(b'previous render')
        region = {'id': 'old', 'original': 'Salted key', 'translation': 'Llave', 'manual_translation': True}
        self.store.edit_regions(identifier, 1, [region])
        self.store.checkpoint(identifier, 1, 1, {'phase': 'done', 'translated_image': str(published)})
        self.store.remember(identifier, 'Map', 'Mapa')
        self.store.replace_notes(identifier, [('escena', 'En la torre', 1, 'old', True)])
        self.store.status(identifier, 'review')
        fresh = self.store.archive(identifier, restart=True)
        self.assertNotEqual(identifier, fresh)
        self.assertEqual([p['id'] for p in self.store.projects()], [fresh])
        self.assertEqual(self.store.project(fresh)['options']['characters'], self.cast)
        self.assertEqual(self.store.project(fresh)['status'], 'ready')
        self.assertEqual([p['ref'] for p in self.store.pages(fresh)], ['0', '1'])
        self.assertTrue(all(p['phase'] == 'pending' and p['translated_image'] is None for p in self.store.pages(fresh)))
        self.assertFalse(self.store.page(fresh, 1)['regions'])
        self.assertFalse(self.store.glossary(fresh))
        self.assertFalse(self.store.search_dialogues(identifier, 3, {'salted'}))
        self.assertEqual(published.read_bytes(), b'previous render')
        self.assertEqual(self.source.read_bytes(), original_bytes)
        with self.assertRaises(ValueError):
            self.store.restore_archive(identifier)
        self.store.archive(fresh)
        self.assertTrue(self.store.restore_archive(identifier))
        self.assertEqual(self.store.glossary(identifier), {'Map': 'Mapa'})
        self.assertEqual(self.store.narrative_notes(identifier)[0]['description'], 'En la torre')
        self.assertEqual(self.store.page(identifier, 1)['regions'], [region])
        self.assertEqual(self.store.search_dialogues(identifier, 3, {'salted'})[0]['translation'], 'Llave')

    def test_clear_is_atomic_and_reimport_has_no_old_progress(self):
        second_source = self.source.with_name('english.pdf')
        second, _ = self.store.add(second_source, ['0'])
        self.store.status(second, 'running')
        with self.assertRaises(ValueError):
            self.store.archive()
        self.assertEqual(len(self.store.projects()), 2)
        self.assertFalse(self.store.archives())
        self.store.status(second, 'paused')
        self.store.checkpoint(second, 1, 0, {'phase': 'rendering'})
        with self.assertRaisesRegex(ValueError, 'recomposición'):
            self.store.archive()
        self.store.checkpoint(second, 1, 0, {'phase': 'pending'})
        self.assertEqual(self.store.archive(), 2)
        self.assertFalse(self.store.projects())
        same, created = self.store.add(self.source, ['0', '1'])
        self.assertTrue(created)
        self.assertEqual(self.store.project(same)['options']['characters'], self.cast)
        with self.assertRaisesRegex(ValueError, 'fuera de las obras'):
            export(self.store, same, second_source, 'pdf')

    def test_clear_library_button_resets_visible_library(self):
        window = Studio(self.store)
        self.addCleanup(window.close)
        window.editor.set_page((self.identifier, 1), [{'id': 'line'}],
                               ['line: Traducción pendiente.', 'Posible globo omitido.'], (950, 800))
        self.assertEqual(window.editor.warning_button.text(), 'Ver advertencias (2)')
        displayed = []
        with patch('app.editor.QDialog.exec', lambda dialog: displayed.append(dialog.findChild(QPlainTextEdit).toPlainText())):
            window.editor.warning_button.click()
        self.assertEqual(displayed, ['Región 1 · Traducción pendiente.\n\nPosible globo omitido.'])
        with patch('app.ui.QMessageBox.question', return_value=QMessageBox.StandardButton.Yes):
            window.clear_library_button.click()
        QApplication.processEvents()
        self.assertEqual(window.library.count(), 0)
        self.assertEqual(window.title.text(), 'Tu biblioteca')
        self.assertEqual(window.pages.count(), 0)
        self.assertTrue(self.source.is_file())

    def test_permanent_removal_is_limited_to_the_archived_work(self):
        previous = self.store.illustration(self.identifier)
        managed = previous / '00001-123456789a.png'
        managed.write_bytes(b'old render')
        unknown = previous / 'other.txt'
        unknown.write_bytes(b'kept')
        user_export = self.root / 'export.pdf'
        user_export.write_bytes(b'export')
        self.assertFalse(self.store.delete_archive(self.identifier))
        self.store.archive(self.identifier)
        self.assertTrue(self.store.delete_archive(self.identifier))
        self.assertFalse(self.store.archives())
        self.assertFalse(managed.exists())
        self.assertEqual(unknown.read_bytes(), b'kept')
        self.assertEqual(user_export.read_bytes(), b'export')
        self.assertTrue(self.source.exists())

    def test_unread_balloon_guard_when_ocr_misses_dialogue(self):
        from PIL import Image, ImageDraw, ImageFont

        with Image.new('RGB', (950, 800), '#aaaaaa') as image:
            draw = ImageDraw.Draw(image)
            draw.ellipse((490, 72, 744, 400), outline='black', fill='white', width=4)
            draw.text((616, 235), 'NEED HELP', font=ImageFont.load_default(27), fill='black', anchor='mm')
            self.assertEqual(unread_balloon_count(image, []), 1)
            self.assertEqual(unread_balloon_count(image, [{'box': [520, 210, 712, 260]}]), 0)
