import json
import sqlite3
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from filelock import FileLock, Timeout


def ensure_schema(conn):
    """Create missing tables and advance the collection schema when needed."""
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute("PRAGMA synchronous=FULL")
    try:
        version_row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
        current_version = version_row[0] if version_row else None
    except sqlite3.OperationalError:
        current_version = None
    if current_version is not None and current_version > 3:
        raise ValueError(f"Baza kolekcji ma nowszą wersję schematu ({current_version}).")
    if current_version == 3:
        return
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS schema_version (
            version INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS snapshot (
            id TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            source_version TEXT NOT NULL,
            taxonomy_version TEXT NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('COMPLETE','INCOMPLETE')),
            content_hash TEXT NOT NULL,
            page_count INTEGER NOT NULL DEFAULT 0,
            record_count INTEGER NOT NULL DEFAULT 0,
            group_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(source, content_hash)
        );
        CREATE TABLE IF NOT EXISTS record (
            namespace TEXT NOT NULL,
            accession TEXT NOT NULL,
            PRIMARY KEY(namespace, accession)
        );
        CREATE TABLE IF NOT EXISTS record_version (
            namespace TEXT NOT NULL,
            accession TEXT NOT NULL,
            version INTEGER NOT NULL,
            PRIMARY KEY(namespace, accession, version),
            FOREIGN KEY(namespace, accession)
                REFERENCES record(namespace, accession)
        );
        CREATE TABLE IF NOT EXISTS observation (
            snapshot_id TEXT NOT NULL,
            namespace TEXT NOT NULL,
            accession TEXT NOT NULL,
            version INTEGER NOT NULL,
            taxid_original TEXT,
            taxid_resolved TEXT,
            taxid_status TEXT NOT NULL,
            metadata_json TEXT NOT NULL,
            normalized_json TEXT NOT NULL,
            sequence_length INTEGER,
            completeness TEXT,
            PRIMARY KEY(snapshot_id, namespace, accession, version),
            FOREIGN KEY(snapshot_id) REFERENCES snapshot(id),
            FOREIGN KEY(namespace, accession, version)
                REFERENCES record_version(namespace, accession, version)
        );
        CREATE TABLE IF NOT EXISTS genome_group (
            snapshot_id TEXT NOT NULL,
            group_id TEXT NOT NULL,
            declared_state TEXT,
            expected_members_json TEXT NOT NULL,
            PRIMARY KEY(snapshot_id, group_id),
            FOREIGN KEY(snapshot_id) REFERENCES snapshot(id)
        );
        CREATE TABLE IF NOT EXISTS group_member (
            snapshot_id TEXT NOT NULL,
            group_id TEXT NOT NULL,
            namespace TEXT NOT NULL,
            accession TEXT NOT NULL,
            version INTEGER NOT NULL,
            segment_label TEXT,
            PRIMARY KEY(snapshot_id, group_id, namespace, accession, version),
            FOREIGN KEY(snapshot_id, group_id)
                REFERENCES genome_group(snapshot_id, group_id),
            FOREIGN KEY(snapshot_id, namespace, accession, version)
                REFERENCES observation(snapshot_id, namespace, accession, version)
        );
        CREATE TABLE IF NOT EXISTS snapshot_page (
            snapshot_id TEXT NOT NULL,
            page_number INTEGER NOT NULL,
            cursor_key TEXT NOT NULL,
            next_cursor TEXT,
            content_hash TEXT NOT NULL,
            PRIMARY KEY(snapshot_id, page_number),
            UNIQUE(snapshot_id, cursor_key),
            FOREIGN KEY(snapshot_id) REFERENCES snapshot(id)
        );
        CREATE TABLE IF NOT EXISTS snapshot_issue (
            id INTEGER PRIMARY KEY,
            snapshot_id TEXT NOT NULL,
            code TEXT NOT NULL,
            detail TEXT NOT NULL,
            FOREIGN KEY(snapshot_id) REFERENCES snapshot(id)
        );
        CREATE TABLE IF NOT EXISTS object (
            sha256 TEXT PRIMARY KEY,
            size_bytes INTEGER NOT NULL,
            relative_path TEXT NOT NULL UNIQUE,
            file_format TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS object_source (
            id INTEGER PRIMARY KEY,
            object_sha256 TEXT NOT NULL,
            source_sha256 TEXT NOT NULL,
            source_name TEXT NOT NULL,
            member_name TEXT NOT NULL,
            imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(object_sha256, source_sha256, source_name, member_name),
            FOREIGN KEY(object_sha256) REFERENCES object(sha256)
        );
        CREATE TABLE IF NOT EXISTS object_validation (
            object_sha256 TEXT NOT NULL,
            validator_version TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('VALID','INVALID')),
            details_json TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(object_sha256, validator_version),
            FOREIGN KEY(object_sha256) REFERENCES object(sha256)
        );
        CREATE TABLE IF NOT EXISTS publish_intent (
            id TEXT PRIMARY KEY,
            object_sha256 TEXT NOT NULL,
            staging_path TEXT NOT NULL,
            target_path TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            file_format TEXT NOT NULL,
            source_sha256 TEXT NOT NULL,
            source_name TEXT NOT NULL,
            member_name TEXT NOT NULL,
            details_json TEXT NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('PENDING','COMPLETED','RECOVERY_REQUIRED')),
            error TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS observation_taxid_idx
            ON observation(taxid_resolved);
        CREATE INDEX IF NOT EXISTS snapshot_state_idx ON snapshot(state);
    """)
    conn.execute("DELETE FROM schema_version")
    conn.execute("INSERT INTO schema_version(version) VALUES (3)")
    conn.commit()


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
            ensure_schema(conn)
            if conn.execute("SELECT uuid FROM collection").fetchall() != [(identifier,)]:
                raise ValueError("Identyfikator bazy i kolekcji jest różny.")
            from .object_store import recover_pending_publications

            recover_pending_publications(conn, root, identifier)
            conn.execute("UPDATE job SET state='INTERRUPTED' WHERE state='RUNNING'")
            conn.commit()
            yield conn
    finally:
        lock.release()
