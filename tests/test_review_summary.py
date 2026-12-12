from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit, QTreeWidget

from app.review_summary import group_review_warnings, read_review_summary
from app.store import Store
from app.ui import Studio


class ReviewSummaryTests(unittest.TestCase):
    def test_groups_actionable_warnings_without_duplicate_counts(self):
        missing = "El control de cobertura encontró un posible globo con texto sin OCR."
        residual = "r0013: La auditoría detectó posibles restos del texto original después de componer."
        lack_of_room = "r0012: la traducción no cabe con un tamaño legible."
        blend_failed = "recovered-0001: se conservó el texto original porque la limpieza requiere revisión."
        groups = group_review_warnings([
            {"number": 5, "phase": "review", "warnings": [blend_failed, lack_of_room, lack_of_room,
                                                          "r0001: Texto sobre una ilustración. Comprueba si es decorativo."]},
            {"number": 2, "phase": "review", "warnings": [missing, residual]},
            {"number": 6, "phase": "done", "warnings": [lack_of_room]},
            {"number": 9, "phase": "error", "warnings": ["Falló la edición gráfica."]},
        ])
        by_cause = {group["cause"]: group["pages"] for group in groups}
        self.assertEqual(by_cause, {"processing": [(9, ["Falló la edición gráfica."])],
                                   "omission": [(2, [missing])], "lettering": [(5, [lack_of_room])],
                                   "repair": [(5, [blend_failed])], "residual": [(2, [residual])]})
        self.assertEqual(groups[0]["cause"], "processing")

    def test_keeps_unclassified_and_missing_details_visible(self):
        unknown = "Aviso antiguo de una etapa no registrada."
        groups = group_review_warnings([
            {"number": 12, "phase": "review", "warnings": [unknown]},
            {"number": 2, "phase": "error", "warnings": []},
            {"number": 1, "phase": "pending", "warnings": [unknown]},
        ])
        self.assertEqual(groups[0]["pages"][0][0], 2)
        self.assertTrue(groups[0]["pages"][0][1])
        self.assertEqual(groups[1]["pages"], [(12, [unknown])])

    def test_dialog_groups_saved_warnings_and_opens_chosen_page(self):
        application = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory(prefix="mika-review-test-") as directory:
            root = Path(directory)
            source = root / "muestra.pdf"
            with Image.new("RGB", (90, 110), "white") as image:
                image.save(source, "PDF", save_all=True, append_images=[image])
            store = Store(root / "data")
            identifier, _ = store.add(source, ["0", "1"])
            store.checkpoint(identifier, 1, 0, {"phase": "done"})
            warning = "r0003: el texto se superpone con otra región."
            store.checkpoint(identifier, 2, 0, {"phase": "review", "warnings": [warning]})
            store.status(identifier, "review")
            window = Studio(store)
            window.show()
            try:
                application.processEvents()
                self.assertTrue(window.review_summary_button.isVisible())
                self.assertEqual(window.page_number, 1)
                self.assertEqual(read_review_summary(store, identifier)[0]["pages"], [(2, [warning])])

                def open_affected_page(dialog):
                    tree = dialog.findChild(QTreeWidget, "reviewSummaryTree")
                    group = tree.topLevelItem(0)
                    self.assertEqual(group.text(0), "Superposición")
                    entry = group.child(0)
                    tree.setCurrentItem(entry)
                    self.assertEqual(dialog.findChild(QPlainTextEdit).toPlainText(), warning)
                    tree.itemActivated.emit(entry, 0)
                    return int(dialog.result())

                with patch.object(window, "submit", side_effect=lambda key, task, callback: callback(key, task())), \
                        patch.object(QDialog, "exec", new=open_affected_page):
                    window.review_summary_button.click()
                self.assertEqual(window.page_number, 2)
            finally:
                window.close()
