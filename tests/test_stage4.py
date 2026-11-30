import copy
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from importlib.resources import files
from pathlib import Path
from uuid import uuid4

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from genome_manager.snapshots import TaxonomyResolver, import_snapshot
from genome_manager.storage import collection
from genome_manager.ui import Window


def fixture():
    resource = files("genome_manager").joinpath("fixtures/viral_demo.json")
    return json.loads(resource.read_text(encoding="utf-8"))


class SnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def run_import(self, payload):
        temporary = tempfile.TemporaryDirectory()
        root = Path(temporary.name)
        with collection(root) as conn:
            result = import_snapshot(conn, payload)
        return temporary, root, result

    def test_complete_snapshot_resolves_merged_taxid_and_links_group(self):
        temporary, root, result = self.run_import(fixture())
        try:
            self.assertEqual((result.state, result.record_count, result.group_count), ("COMPLETE", 2, 1))
            with closing(sqlite3.connect(root / "catalog.sqlite")) as conn:
                row = conn.execute(
                    """SELECT taxid_original, taxid_resolved, taxid_status,
                              sequence_length, completeness, metadata_json
                       FROM observation WHERE accession='SYNTHETIC_VIRUS_0001'"""
                ).fetchone()
                self.assertEqual(row[:5], ("9001", "1001", "merged", 12000, "complete"))
                self.assertIn("Fictional segmented virus", row[5])
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM group_member").fetchone()[0], 2)
                state = conn.execute("SELECT state FROM snapshot WHERE id=?", (result.snapshot_id,)).fetchone()[0]
                self.assertEqual(state, "COMPLETE")
            with collection(root) as conn:
                repeated = import_snapshot(conn, fixture())
                self.assertTrue(repeated.reused)
                self.assertEqual(repeated.snapshot_id, result.snapshot_id)
                self.assertEqual(repeated.record_count, 2)
        finally:
            temporary.cleanup()

    def test_taxonomy_preserves_deleted_unknown_and_invalid_statuses(self):
        resolver = TaxonomyResolver(fixture()["taxonomy"])
        self.assertEqual(resolver.resolve("8001").status, "deleted")
        self.assertEqual(resolver.resolve("7001").status, "unknown")
        self.assertEqual(resolver.resolve("not-a-taxid").status, "invalid")

    def test_existing_v01_collection_migrates_without_losing_job_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            identifier = str(uuid4())
            (root / "collection.json").write_text(
                json.dumps({"format": "Genome Manager 1", "uuid": identifier}),
                encoding="utf-8",
            )
            with closing(sqlite3.connect(root / "catalog.sqlite")) as conn:
                conn.execute("CREATE TABLE collection(uuid TEXT PRIMARY KEY)")
                conn.execute("INSERT INTO collection VALUES (?)", (identifier,))
                conn.execute("CREATE TABLE job(id INTEGER PRIMARY KEY, state TEXT NOT NULL, progress INTEGER NOT NULL)")
                conn.execute("INSERT INTO job(state, progress) VALUES ('COMPLETED', 100)")
                conn.commit()
            with collection(root) as conn:
                self.assertEqual(conn.execute("SELECT version FROM schema_version").fetchone(), (3,))
                self.assertEqual(conn.execute("SELECT state, progress FROM job").fetchone(), ("COMPLETED", 100))
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM snapshot").fetchone(), (0,))
                self.assertEqual(
                    conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='object'").fetchone(),
                    (1,),
                )

    def test_ui_button_imports_fixture_and_reuses_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            win = Window()
            win.path = Path(tmp)
            win.snapshot.setEnabled(True)

            def click_and_wait():
                loop = QEventLoop()
                timeout = QTimer()
                timeout.setSingleShot(True)
                win.snapshot.click()
                timeout.start(10000)
                poll = QTimer()
                poll.timeout.connect(lambda: loop.quit() if win.job is None else None)
                poll.start(10)
                loop.exec()
                timeout.stop()
                poll.stop()
                self.app.processEvents()
                self.assertIsNone(win.job)
                return win.status.text()

            first = click_and_wait()
            self.assertIn("Snapshot COMPLETE", first)
            self.assertIn("rekordy 2", first)
            self.assertIn("grupy 1", first)
            self.assertEqual(win.bar.value(), 100)
            second = click_and_wait()
            self.assertIn("Ponowny import rozpoznany", second)
            with collection(tmp) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM snapshot").fetchone(), (1,))
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM observation").fetchone(), (2,))
            win.close()

    def test_repeated_page_keeps_prior_checkpoint_and_marks_incomplete(self):
        payload = fixture()
        payload["pages"][1]["records"] = copy.deepcopy(payload["pages"][0]["records"])
        payload["pages"][1]["groups"] = []
        temporary, root, result = self.run_import(payload)
        try:
            self.assertEqual(result.state, "INCOMPLETE")
            self.assertEqual((result.page_count, result.record_count), (1, 1))
            with closing(sqlite3.connect(root / "catalog.sqlite")) as conn:
                issue = conn.execute("SELECT code FROM snapshot_issue WHERE snapshot_id=?", (result.snapshot_id,)).fetchone()
                self.assertEqual(issue, ("repeated_page",))
        finally:
            temporary.cleanup()

    def test_broken_cursor_marks_incomplete(self):
        payload = fixture()
        payload["pages"][1]["cursor"] = "wrong-page"
        temporary, root, result = self.run_import(payload)
        try:
            self.assertEqual(result.state, "INCOMPLETE")
            self.assertEqual((result.page_count, result.record_count), (1, 1))
            self.assertIn("oczekiwano kursora", result.errors[0])
        finally:
            temporary.cleanup()

    def test_missing_page_is_preserved_as_partial_snapshot(self):
        payload = fixture()
        payload["pages"] = payload["pages"][:1]
        temporary, root, result = self.run_import(payload)
        try:
            self.assertEqual(result.state, "INCOMPLETE")
            self.assertEqual((result.page_count, result.record_count), (1, 1))
            self.assertIn("Brakuje strony", result.errors[0])
            with collection(root) as conn:
                repeated = import_snapshot(conn, payload)
            self.assertTrue(repeated.reused)
            self.assertEqual(repeated.errors, result.errors)
        finally:
            temporary.cleanup()

    def test_conflicting_record_rolls_back_page_and_keeps_snapshot_incomplete(self):
        payload = fixture()
        conflicting_record = copy.deepcopy(payload["pages"][0]["records"][0])
        conflicting_record["metadata"]["length"] = 999
        payload["pages"][1]["records"] = [conflicting_record]
        payload["pages"][1]["groups"] = []
        temporary, root, result = self.run_import(payload)
        try:
            self.assertEqual(result.state, "INCOMPLETE")
            self.assertEqual((result.page_count, result.record_count), (1, 1))
            self.assertIn("Sprzeczne metadane", result.errors[0])
        finally:
            temporary.cleanup()

    def test_group_cannot_reference_record_outside_snapshot(self):
        payload = fixture()
        payload["pages"][1]["groups"][0]["members"][1]["accession"] = "MISSING_RECORD"
        temporary, root, result = self.run_import(payload)
        try:
            self.assertEqual(result.state, "INCOMPLETE")
            self.assertEqual(result.group_count, 1)
            self.assertIn("spoza snapshotu", result.errors[0])
            with closing(sqlite3.connect(root / "catalog.sqlite")) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM group_member").fetchone()[0], 1)
        finally:
            temporary.cleanup()


if __name__ == "__main__":
    unittest.main()
