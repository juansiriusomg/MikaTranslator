from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

import numpy as np

from tests.composition_fixtures import composition_cases
from tests.quality_composition import audit_database, measure_pages


def _region(identifier, **changes):
    return {"id": identifier, "original": "Anotación de prueba", "translation": "Traducción sintética",
            "kind": "dialogue"} | changes


class CompositionMeasurementTests(unittest.TestCase):
    def test_maintains_independent_denominators_and_disambiguates_attempts(self):
        regions = [_region("a"), _region("b"), _region("c", skip=True), _region("d", original="", translation="")]
        warning = "b: se conservó el texto original porque la limpieza requiere revisión."
        diagnostics = {
            "render": [{"region_id": "a"}],
            "composition": [{"region_id": "b", "status": "pending", "reason": "resource_deferred",
                             "attempts": [{"stage": "mask", "fragment": 0, "reason": "mask_excessive",
                                           "candidates": [{"method": "ctd", "reason": "mask_insufficient",
                                                           "text": "Cita privada"}]},
                                          {"stage": "repair", "reason": "resource_deferred"}]}],
            "audit": [{"code": "unread_art", "box": [0, 0, 12, 14], "message": "Descripción"}],
        }
        measured = measure_pages([(1, "review", regions, [warning, warning], diagnostics, {})])

        self.assertEqual(measured["stages"]["regions"], 4)
        self.assertEqual(measured["stages"]["active_translation"], 2)
        self.assertEqual(measured["stages"]["duplicate_warning_occurrences"], 1)
        self.assertEqual(measured["active_composition_proportion"], .5)
        self.assertEqual(measured["active_unplaced_reasons"], {"resource_deferred": 1})
        self.assertEqual(measured["attempt_reasons"], {"mask_excessive": 1, "mask_insufficient": 1, "resource_deferred": 1})
        self.assertEqual(measured["terminal_reasons"]["excluded"], 1)
        self.assertEqual(measured["terminal_reasons"]["missing_source"], 1)
        self.assertEqual(measured["candidate_audit_findings"], {"unread_art": 1})
        self.assertFalse(measured["independent_annotations"])
        self.assertNotIn("Cita privada", json.dumps(measured))

    def test_without_legacy_render_trace_stays_unverified(self):
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "studio.db"
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.execute("CREATE TABLE projects (id TEXT, options TEXT)")
                connection.execute("CREATE TABLE pages (project_id TEXT, number INT, phase TEXT, regions TEXT, warnings TEXT)")
                connection.execute("INSERT INTO projects VALUES ('demo', '{}')")
                connection.execute("INSERT INTO pages VALUES ('demo', 1, 'done', ?, '[]')",
                                   (json.dumps([_region("a")]),))
            before = database.read_bytes()

            measure = audit_database(database)

            self.assertEqual(database.read_bytes(), before)
        self.assertEqual(measure["stages"]["active_translation"], 1)
        self.assertEqual(measure["stages"]["active_composition_unverified"], 1)
        self.assertEqual(measure["terminal_reasons"], {"legacy_render_unverified": 1})
        self.assertIsNone(measure["active_composition_proportion"])

    def test_fixture_reference_separates_ink_and_protected_lines(self):
        labels = []
        for fixture in composition_cases():
            labels.append(fixture.name)
            with fixture.source, fixture.clean:
                differs = np.any(np.asarray(fixture.source) != np.asarray(fixture.clean), axis=2)
                self.assertTrue(differs.any(), fixture.name)
                self.assertFalse(np.any(differs & ~fixture.ink), fixture.name)
                self.assertFalse(np.any(fixture.ink_support & fixture.protected), fixture.name)
                self.assertFalse(np.any(fixture.ink & ~fixture.authorized), fixture.name)
        self.assertEqual(len(labels), len(set(labels)))
        self.assertIn("wide_texture", labels)


if __name__ == "__main__":
    unittest.main()
