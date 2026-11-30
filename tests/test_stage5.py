import gzip
import hashlib
import os
import sqlite3
import tempfile
import unittest
import zipfile
from collections import namedtuple
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from genome_manager.object_store import import_local_files
from genome_manager.storage import collection, ensure_schema
from genome_manager.ui import Window


FASTA = b">seq1 example\nACGTNRY\n>seq2\nTTAA\n"


class ObjectStoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def test_fasta_import_is_content_addressed_and_repeat_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source = base / "sample.fna"
            root = base / "collection"
            root.mkdir()
            source.write_bytes(FASTA)
            digest = hashlib.sha256(FASTA).hexdigest()

            with collection(root) as conn:
                first = import_local_files(conn, root, [source])
                self.assertEqual((first.added_count, first.existing_count, first.errors), (1, 0, ()))
                stored = conn.execute(
                    "SELECT size_bytes, relative_path, file_format FROM object WHERE sha256=?",
                    (digest,),
                ).fetchone()
                self.assertEqual(stored[0], len(FASTA))
                self.assertEqual(stored[1], f"genomes/{digest[:2]}/{digest[2:4]}/{digest}.fasta")
                self.assertEqual(stored[2], "fasta")
                validation = conn.execute(
                    "SELECT status, details_json FROM object_validation WHERE object_sha256=?",
                    (digest,),
                ).fetchone()
                self.assertEqual(validation[0], "VALID")
                self.assertIn('"record_count": 2', validation[1])
                self.assertEqual((root / stored[1]).read_bytes(), FASTA)

            with collection(root) as conn:
                second = import_local_files(conn, root, [source])
                self.assertEqual((second.added_count, second.existing_count), (0, 1))
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM object").fetchone(), (1,))
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM object_source").fetchone(), (1,))

    def test_existing_v02_collection_keeps_snapshot_during_schema_upgrade(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            identifier = "f99e42c3-e1fa-4d93-87d7-5c0e5a078a28"
            (root / "collection.json").write_text(
                '{"format":"Genome Manager 1","uuid":"' + identifier + '"}',
                encoding="utf-8",
            )
            with closing(sqlite3.connect(root / "catalog.sqlite")) as conn:
                conn.execute("CREATE TABLE collection(uuid TEXT PRIMARY KEY)")
                conn.execute("INSERT INTO collection VALUES (?)", (identifier,))
                conn.execute("CREATE TABLE job(id INTEGER PRIMARY KEY, state TEXT NOT NULL, progress INTEGER NOT NULL)")
                conn.commit()
                ensure_schema(conn)
                conn.execute(
                    """INSERT INTO snapshot
                       (id, source, source_version, taxonomy_version, state, content_hash)
                       VALUES ('snap-1', 'NCBI', 'release-1', 'tax-1', 'COMPLETE', 'hash-1')"""
                )
                conn.execute("UPDATE schema_version SET version=2")
                for table in ("object_source", "object_validation", "publish_intent", "object"):
                    conn.execute(f"DROP TABLE {table}")
                conn.commit()

            with collection(root) as conn:
                self.assertEqual(conn.execute("SELECT version FROM schema_version").fetchone(), (3,))
                self.assertEqual(
                    conn.execute("SELECT source, state, content_hash FROM snapshot WHERE id='snap-1'").fetchone(),
                    ("NCBI", "COMPLETE", "hash-1"),
                )
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM object").fetchone(), (0,))

    def test_corrupt_gzip_is_rejected_without_publishing(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source = base / "bad.fasta.gz"
            root = base / "collection"
            root.mkdir()
            compressed = bytearray(gzip.compress(FASTA))
            compressed[-8] ^= 0x01
            source.write_bytes(compressed)

            with collection(root) as conn:
                result = import_local_files(conn, root, [source])
                self.assertEqual(result.added_count, 0)
                self.assertEqual(len(result.errors), 1)
                self.assertIn("GZIP lub CRC", result.errors[0])
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM object").fetchone(), (0,))
            self.assertEqual(list((root / "temp").iterdir()), [])
            self.assertEqual(source.read_bytes(), compressed)

    def test_valid_gzip_is_validated_and_stored_as_gzip(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source = base / "sample.fasta.gz"
            root = base / "collection"
            root.mkdir()
            compressed = gzip.compress(FASTA)
            source.write_bytes(compressed)
            digest = hashlib.sha256(compressed).hexdigest()

            with collection(root) as conn:
                result = import_local_files(conn, root, [source])
                self.assertEqual((result.added_count, result.errors), (1, ()))
                row = conn.execute(
                    "SELECT relative_path, file_format FROM object WHERE sha256=?", (digest,)
                ).fetchone()
                self.assertTrue(row[0].endswith(f"{digest}.fasta.gz"))
                self.assertEqual(row[1], "fasta_gzip")
                self.assertEqual(gzip.decompress((root / row[0]).read_bytes()), FASTA)

    def test_zip_imports_fasta_without_extracting_archive_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source = base / "sequences.zip"
            root = base / "collection"
            root.mkdir()
            with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("nested/virus.fa", FASTA)
                archive.writestr("readme.txt", "not a genome")

            with collection(root) as conn:
                result = import_local_files(conn, root, [source])
                self.assertEqual((result.added_count, result.errors), (1, ()))
                row = conn.execute("SELECT relative_path FROM object").fetchone()
                self.assertEqual((root / row[0]).read_bytes(), FASTA)
                self.assertEqual(
                    conn.execute("SELECT member_name FROM object_source").fetchone(),
                    ("nested/virus.fa",),
                )
            self.assertFalse((base / "nested").exists())

    def test_zip_traversal_path_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source = base / "unsafe.zip"
            root = base / "collection"
            root.mkdir()
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("../outside.fa", FASTA)

            with collection(root) as conn:
                result = import_local_files(conn, root, [source])
                self.assertEqual(result.added_count, 0)
                self.assertEqual(len(result.errors), 1)
                self.assertIn("Nieprawidłowa ścieżka", result.errors[0])
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM object").fetchone(), (0,))
            self.assertFalse((base / "outside.fa").exists())

    def test_low_disk_space_is_reported_before_staging(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source = base / "sample.fa"
            root = base / "collection"
            root.mkdir()
            source.write_bytes(FASTA)
            disk_usage = namedtuple("DiskUsage", "total used free")

            with collection(root) as conn:
                with patch(
                    "genome_manager.object_store.shutil.disk_usage",
                    return_value=disk_usage(100, 100, 0),
                ):
                    result = import_local_files(conn, root, [source])
                self.assertEqual(result.added_count, 0)
                self.assertIn("Za mało wolnego miejsca", result.errors[0])
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM object").fetchone(), (0,))
            self.assertEqual(list((root / "temp").iterdir()), [])
            self.assertEqual(source.read_bytes(), FASTA)

    def test_pending_publication_recovers_when_move_was_interrupted(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source = base / "sample.fa"
            root = base / "collection"
            root.mkdir()
            source.write_bytes(FASTA)

            with collection(root) as conn:
                with patch("genome_manager.object_store.os.replace", side_effect=OSError("simulated interruption")):
                    result = import_local_files(conn, root, [source])
                self.assertEqual(result.added_count, 0)
                self.assertTrue(result.errors)
                self.assertEqual(conn.execute("SELECT state FROM publish_intent").fetchone(), ("PENDING",))
                staged = list((root / "temp").glob("import-*.part"))
                self.assertEqual(len(staged), 1)
                self.assertEqual(staged[0].read_bytes(), FASTA)

            with collection(root) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM object").fetchone(), (1,))
                self.assertEqual(conn.execute("SELECT state FROM publish_intent").fetchone(), ("COMPLETED",))
                target = conn.execute("SELECT relative_path FROM object").fetchone()[0]
                self.assertEqual((root / target).read_bytes(), FASTA)
                self.assertEqual(list((root / "temp").iterdir()), [])

    def test_pending_publication_recovers_when_move_finished_before_database_commit(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source = base / "sample.fa"
            root = base / "collection"
            root.mkdir()
            source.write_bytes(FASTA)

            with self.assertRaises(sqlite3.OperationalError):
                with collection(root) as conn:
                    with patch(
                        "genome_manager.object_store._finalize_publication",
                        side_effect=sqlite3.OperationalError("simulated interruption"),
                    ):
                        import_local_files(conn, root, [source])
                    self.fail("symulowany błąd powinien przerwać import")

            with collection(root) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM object").fetchone(), (1,))
                self.assertEqual(conn.execute("SELECT state FROM publish_intent").fetchone(), ("COMPLETED",))
                target = conn.execute("SELECT relative_path FROM object").fetchone()[0]
                self.assertEqual((root / target).read_bytes(), FASTA)

    def test_ui_import_button_imports_selected_fasta(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source = base / "sample.fa"
            root = base / "collection"
            root.mkdir()
            source.write_bytes(FASTA)
            win = Window()
            win.path = root
            win.launch_import([source])

            loop = QEventLoop()
            poll = QTimer()
            poll.timeout.connect(lambda: loop.quit() if win.job is None else None)
            poll.start(10)
            timeout = QTimer()
            timeout.setSingleShot(True)
            timeout.timeout.connect(loop.quit)
            timeout.start(10000)
            loop.exec()
            poll.stop()
            timeout.stop()
            self.app.processEvents()

            self.assertIsNone(win.job)
            self.assertIn("dodano 1", win.status.text())
            self.assertEqual(win.bar.value(), 100)
            with closing(sqlite3.connect(root / "catalog.sqlite")) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM object").fetchone(), (1,))
            win.close()


if __name__ == "__main__":
    unittest.main()
