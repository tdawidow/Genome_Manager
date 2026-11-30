import sys
import threading
import json
from importlib.resources import files
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (QApplication, QFileDialog, QLabel, QProgressBar,
                               QPushButton, QVBoxLayout, QWidget)

from .storage import collection
from .snapshots import import_snapshot
from .object_store import import_local_files


class Job(QThread):
    progress = Signal(int)
    status = Signal(str)

    def __init__(self, path):
        super().__init__()
        self.path = path
        self.stop = threading.Event()

    def run(self):
        try:
            with collection(self.path) as conn:
                row = conn.execute("INSERT INTO job(state,progress) VALUES ('RUNNING',0)")
                conn.commit()
                self.status.emit("Zadanie testowe w toku")
                value = 0
                while value < 100 and not self.stop.wait(0.1):
                    value += 1
                    conn.execute("UPDATE job SET progress=? WHERE id=?", (value, row.lastrowid))
                    conn.commit()
                    self.progress.emit(value)
                state = "COMPLETED" if value == 100 else "STOPPED"
                conn.execute("UPDATE job SET state=? WHERE id=?", (state, row.lastrowid))
                conn.commit()
                self.status.emit("Ukończono" if value == 100 else "Zatrzymano")
        except Exception as exc:
            self.status.emit(f"Błąd: {exc}")


class SnapshotJob(QThread):
    progress = Signal(int)
    status = Signal(str)

    def __init__(self, path):
        super().__init__()
        self.path = path
        self.stop = threading.Event()

    def run(self):
        try:
            self.progress.emit(10)
            if self.stop.is_set():
                self.status.emit("Zatrzymano")
                return
            fixture = files("genome_manager").joinpath("fixtures/viral_demo.json")
            payload = json.loads(fixture.read_text(encoding="utf-8"))
            with collection(self.path) as conn:
                result = import_snapshot(conn, payload)
            self.progress.emit(100)
            reused = " Ponowny import rozpoznany." if result.reused else ""
            detail = f"Snapshot {result.state}: rekordy {result.record_count}, grupy {result.group_count}.{reused}"
            if result.errors:
                detail += f" {result.errors[0]}"
            self.status.emit(detail)
        except Exception as exc:
            self.status.emit(f"Błąd snapshotu: {exc}")


class FastaImportJob(QThread):
    progress = Signal(int)
    status = Signal(str)

    def __init__(self, path, selected_paths):
        super().__init__()
        self.path = path
        self.selected_paths = [Path(item) for item in selected_paths]
        self.stop = threading.Event()

    def run(self):
        try:
            with collection(self.path) as conn:
                result = import_local_files(
                    conn,
                    self.path,
                    self.selected_paths,
                    stop_event=self.stop,
                    progress=self._report_progress,
                )
            prefix = "Import zatrzymany" if result.cancelled else "Import zakończony"
            message = (
                f"{prefix}: dodano {result.added_count}, "
                f"już obecne {result.existing_count}, błędy {len(result.errors)}."
            )
            if result.errors:
                message += f" {result.errors[0]}"
            self.status.emit(message)
        except Exception as exc:
            self.status.emit(f"Błąd importu: {exc}")

    def _report_progress(self, percent):
        self.progress.emit(percent)


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Genome Manager 0.3")
        self.path = None
        self.job = None
        self.closing = False
        layout = QVBoxLayout(self)
        self.folder = QPushButton("Wybierz folder kolekcji")
        self.location = QLabel("Wybierz pusty folder lub kolekcję Genome Manager.")
        self.start = QPushButton("Uruchom zadanie testowe")
        self.snapshot = QPushButton("Wczytaj syntetyczny snapshot")
        self.import_button = QPushButton("Importuj FASTA / ZIP")
        self.cancel = QPushButton("Zatrzymaj")
        self.bar = QProgressBar()
        self.status = QLabel("Gotowy")
        self.status.setWordWrap(True)
        for widget in (self.folder, self.location, self.start, self.snapshot,
                       self.import_button,
                       self.bar, self.cancel, self.status):
            layout.addWidget(widget)
        self.start.setEnabled(False)
        self.snapshot.setEnabled(False)
        self.import_button.setEnabled(False)
        self.cancel.setEnabled(False)
        self.folder.clicked.connect(self.choose)
        self.start.clicked.connect(self.launch)
        self.snapshot.clicked.connect(self.launch_snapshot)
        self.import_button.clicked.connect(self.choose_import_files)
        self.cancel.clicked.connect(self.stop)

    def choose(self):
        folder = QFileDialog.getExistingDirectory(self, "Folder kolekcji testowej")
        if folder:
            self.path = Path(folder)
            self.location.setText(folder)
            self.start.setEnabled(True)
            self.snapshot.setEnabled(True)
            self.import_button.setEnabled(True)

    def launch(self):
        self._start_job(Job(self.path))

    def launch_snapshot(self):
        self._start_job(SnapshotJob(self.path))

    def choose_import_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Wybierz pliki FASTA lub archiwa ZIP",
            "",
            "FASTA i ZIP (*.fasta *.fna *.fa *.fas *.fasta.gz *.fna.gz *.fa.gz *.fas.gz *.zip);;Wszystkie pliki (*)",
        )
        if paths:
            self.launch_import(paths)

    def launch_import(self, paths):
        self._start_job(FastaImportJob(self.path, paths))

    def _start_job(self, job):
        self.job = job
        self.bar.setValue(0)
        self.start.setEnabled(False)
        self.snapshot.setEnabled(False)
        self.import_button.setEnabled(False)
        self.folder.setEnabled(False)
        self.cancel.setEnabled(True)
        self.job.status.connect(self.status.setText)
        self.job.progress.connect(self.bar.setValue)
        self.job.finished.connect(self.finished)
        self.job.start()

    def stop(self):
        if self.job:
            self.job.stop.set()
            self.cancel.setEnabled(False)

    def finished(self):
        self.job.wait()
        self.job.deleteLater()
        self.job = None
        self.start.setEnabled(True)
        self.snapshot.setEnabled(True)
        self.import_button.setEnabled(True)
        self.folder.setEnabled(True)
        self.cancel.setEnabled(False)
        if self.closing:
            self.close()

    def closeEvent(self, event):
        if self.job:
            self.closing = True
            self.stop()
            event.ignore()
        else:
            event.accept()


def main():
    app = QApplication(sys.argv)
    win = Window()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
