import sys
import threading
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (QApplication, QFileDialog, QLabel, QProgressBar,
                               QPushButton, QVBoxLayout, QWidget)

from .storage import collection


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


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Genome Manager 0.1")
        self.path = None
        self.job = None
        self.closing = False
        layout = QVBoxLayout(self)
        self.folder = QPushButton("Wybierz folder kolekcji")
        self.location = QLabel("Wybierz pusty folder lub kolekcję Genome Manager.")
        self.start = QPushButton("Uruchom zadanie testowe")
        self.cancel = QPushButton("Zatrzymaj")
        self.bar = QProgressBar()
        self.status = QLabel("Gotowy")
        for widget in (self.folder, self.location, self.start, self.bar, self.cancel, self.status):
            layout.addWidget(widget)
        self.start.setEnabled(False)
        self.cancel.setEnabled(False)
        self.folder.clicked.connect(self.choose)
        self.start.clicked.connect(self.launch)
        self.cancel.clicked.connect(self.stop)

    def choose(self):
        folder = QFileDialog.getExistingDirectory(self, "Folder kolekcji testowej")
        if folder:
            self.path = Path(folder)
            self.location.setText(folder)
            self.start.setEnabled(True)

    def launch(self):
        self.job = Job(self.path)
        self.bar.setValue(0)
        self.start.setEnabled(False)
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
