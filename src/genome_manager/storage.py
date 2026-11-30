import json
import sqlite3
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from filelock import FileLock, Timeout


@contextmanager
def collection(folder):
    root = Path(folder)
    marker = root / "collection.json"
    database = root / "catalog.sqlite"
    lockpath = root / ".genome-manager.lock"
    if root.resolve() != root.absolute() or not root.is_dir():
        raise ValueError("Wybierz istniejący katalog lokalny bez dowiązań.")
    for path in (marker, database, lockpath):
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError("Nieprawidłowa ścieżka w kolekcji.")
    if not marker.exists() and any(p != lockpath for p in root.iterdir()):
        raise ValueError("Nową kolekcję można założyć tylko w pustym folderze.")
    try:
        lock = FileLock(lockpath)
        lock.acquire(timeout=0)
    except Timeout as exc:
        raise ValueError("Kolekcja jest już otwarta do zapisu.") from exc
    try:
        if marker.exists():
            meta = json.loads(marker.read_text(encoding="utf-8"))
            if meta.get("format") != "Genome Manager 1" or not database.is_file():
                raise ValueError("Niekompletna lub nieobsługiwana kolekcja.")
            identifier = str(uuid.UUID(meta["uuid"]))
        else:
            if any(p != lockpath for p in root.iterdir()):
                raise ValueError("Folder zawiera pliki. Wybierz pusty folder.")
            identifier = str(uuid.uuid4())
            with closing(sqlite3.connect(database)) as conn, conn:
                conn.execute("CREATE TABLE collection(uuid TEXT PRIMARY KEY)")
                conn.execute("INSERT INTO collection VALUES (?)", (identifier,))
                conn.execute("CREATE TABLE job(id INTEGER PRIMARY KEY, state TEXT NOT NULL, progress INTEGER NOT NULL)")
            for name in ("metadata", "taxonomy", "genomes", "manifests", "checksums", "temp", "reports", "logs"):
                (root / name).mkdir()
            with marker.open("x", encoding="utf-8") as out:
                json.dump({"format": "Genome Manager 1", "uuid": identifier}, out)
        with closing(sqlite3.connect(database.as_uri() + "?mode=rw", uri=True)) as conn:
            if conn.execute("SELECT uuid FROM collection").fetchall() != [(identifier,)]:
                raise ValueError("Identyfikator bazy i kolekcji jest różny.")
            conn.execute("UPDATE job SET state='INTERRUPTED' WHERE state='RUNNING'")
            conn.commit()
            yield conn
    finally:
        lock.release()
