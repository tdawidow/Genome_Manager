import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication
from genome_manager.storage import collection
from genome_manager.ui import Window


class Stage3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def test_collection_lock_and_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with collection(root) as conn:
                with self.assertRaisesRegex(ValueError, "już otwarta"):
                    with collection(root):
                        self.fail()
                conn.execute("INSERT INTO job(state,progress) VALUES ('RUNNING',21)")
                conn.commit()
            with collection(root) as conn:
                self.assertEqual(conn.execute("SELECT state,progress FROM job").fetchone(),
                                 ("INTERRUPTED", 21))

    def test_existing_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "existing.txt"
            archive.write_text("original")
            with self.assertRaises(ValueError), collection(archive.parent):
                self.fail()
            self.assertEqual(list(archive.parent.iterdir()), [archive])
            self.assertEqual(archive.read_text(), "original")

    def test_window(self):
        for action in ("complete", "cancel", "close"):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as tmp:
                win = Window()
                win.path = Path(tmp)
                win.show()
                win.launch()
                loop = QEventLoop()
                win.job.finished.connect(loop.quit)
                ticks = []
                timer = QTimer()
                timer.timeout.connect(lambda: ticks.append(win.bar.value()))
                timer.start(50)
                if action != "complete":
                    QTimer.singleShot(500, win.close if action == "close" else win.cancel.click)
                timeout = QTimer()
                timeout.setSingleShot(True)
                timeout.timeout.connect(loop.quit)
                timeout.start(20000)
                loop.exec()
                timer.stop()
                timeout.stop()
                self.app.processEvents()
                self.assertIsNone(win.job)
                self.assertGreater(max(ticks), 0)
                with closing(sqlite3.connect(win.path / "catalog.sqlite")) as db:
                    state, progress = db.execute("SELECT state,progress FROM job").fetchone()
                if action == "complete":
                    self.assertEqual((state, progress), ("COMPLETED", 100))
                else:
                    self.assertEqual(state, "STOPPED")
                    self.assertLess(progress, 100)
                if action == "close":
                    self.assertFalse(win.isVisible())
                win.close()
