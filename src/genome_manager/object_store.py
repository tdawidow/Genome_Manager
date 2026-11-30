"""Validate local FASTA files and publish them into a collection safely."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import uuid
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


VALIDATOR_VERSION = "fasta-iupac-v1"
BLOCK_SIZE = 1024 * 1024
SPACE_RESERVE_BYTES = 16 * 1024 * 1024
MAX_MEMBER_BYTES = 20 * 1024**3
MAX_ARCHIVE_BYTES = 100 * 1024**3
MAX_ARCHIVE_MEMBERS = 10_000
MAX_FASTA_LINE_BYTES = 16 * 1024**2
MAX_DECOMPRESSED_FASTA_BYTES = 100 * 1024**3
MAX_FASTA_RECORDS = 2_000_000
MAX_IDENTIFIER_BYTES = 4 * 1024
SUPPORTED_FASTA_SUFFIXES = (".fasta", ".fna", ".fa", ".fas")
FASTA_ALPHABET = frozenset(b"ACGTURYSWKMBDHVNacgturyswkmbdhvn")


class ImportRejected(ValueError):
    """The selected file failed a format or safety check."""


class ImportCancelled(Exception):
    """The user stopped an import before its object was published."""


class RecoveryRequired(RuntimeError):
    """A pending publication needs attention before collection use can continue."""


@dataclass(frozen=True)
class ImportedObject:
    state: str
    sha256: str
    source_name: str
    member_name: str
    size_bytes: int
    record_count: int
    base_count: int


@dataclass(frozen=True)
class ImportSummary:
    objects: tuple[ImportedObject, ...]
    errors: tuple[str, ...]
    cancelled: bool = False

    @property
    def added_count(self) -> int:
        return sum(item.state == "IMPORTED" for item in self.objects)

    @property
    def existing_count(self) -> int:
        return sum(item.state == "ALREADY_PRESENT" for item in self.objects)


def import_local_files(conn, collection_root, selected_paths, stop_event=None, progress=None) -> ImportSummary:
    """Import FASTA, GZIP FASTA, or FASTA members from ZIP files."""
    root = Path(collection_root)
    collection_id = _collection_id(conn, root)
    objects = []
    errors = []
    cancelled = False
    paths = [Path(path) for path in selected_paths]

    for index, source_path in enumerate(paths, start=1):
        if stop_event is not None and stop_event.is_set():
            cancelled = True
            break
        try:
            def report_fraction(fraction):
                if progress is not None:
                    progress(int(100 * ((index - 1 + fraction) / max(len(paths), 1))))

            if source_path.name.casefold().endswith(".zip"):
                imported, source_errors = _import_zip(
                    conn, root, collection_id, source_path, stop_event, report_fraction
                )
                objects.extend(imported)
                errors.extend(source_errors)
            else:
                objects.append(
                    _import_file(
                        conn, root, collection_id, source_path, stop_event, report_fraction
                    )
                )
        except ImportCancelled:
            cancelled = True
            break
        except (ImportRejected, OSError, zipfile.BadZipFile, RuntimeError, EOFError, zlib.error) as exc:
            errors.append(f"{source_path.name}: {exc}")
        if progress is not None:
            progress(int(100 * index / max(len(paths), 1)))

    return ImportSummary(tuple(objects), tuple(errors), cancelled)


def recover_pending_publications(conn, collection_root, collection_id: str) -> None:
    """Finish any staged object whose atomic move or database commit was interrupted."""
    root = Path(collection_root)
    _verify_collection(conn, root, collection_id)
    rows = conn.execute(
        """SELECT id, object_sha256, staging_path, target_path, size_bytes,
                  file_format, source_sha256, source_name, member_name, details_json
           FROM publish_intent WHERE state IN ('PENDING','RECOVERY_REQUIRED')
           ORDER BY created_at, id"""
    ).fetchall()

    for row in rows:
        (intent_id, digest, staging_rel, target_rel, size_bytes, file_format,
         source_digest, source_name, member_name, details_json) = row
        try:
            staging = _safe_path(root, staging_rel)
            target = _safe_path(root, target_rel)
            _verify_collection(conn, root, collection_id)

            if target.is_file() and _matches_object(target, digest, size_bytes):
                _remove_if_present(staging)
            elif staging.is_file() and _matches_object(staging, digest, size_bytes):
                if target.exists():
                    raise ImportRejected("Plik docelowy istnieje i ma inną zawartość.")
                _ensure_parent(root, target_rel)
                os.replace(staging, target)
                _sync_directory(target.parent)
            else:
                raise ImportRejected("Brakuje zgodnego pliku stagingu i pliku docelowego.")

            _finalize_publication(
                conn,
                intent_id,
                digest,
                size_bytes,
                target_rel,
                file_format,
                source_digest,
                source_name,
                member_name,
                details_json,
            )
        except (OSError, ImportRejected, sqlite3.Error) as exc:
            detail = str(exc)
            with conn:
                conn.execute(
                    "UPDATE publish_intent SET state='RECOVERY_REQUIRED', error=? WHERE id=?",
                    (detail, intent_id),
                )
            raise RecoveryRequired(
                f"Nie udało się odzyskać zapisu {digest[:12]}. Szczegóły: {detail}"
            ) from exc


def _import_file(conn, root, collection_id, source_path, stop_event, progress=None) -> ImportedObject:
    if _is_reparse_point(source_path) or not source_path.is_file():
        raise ImportRejected("Wybierz zwykły plik, bez dowiązań i skrótów.")
    suffix = _fasta_suffix(source_path.name)
    if suffix is None:
        raise ImportRejected("Obsługiwane formaty to FASTA, FASTA.GZ i ZIP.")
    expected_size = source_path.stat().st_size
    with source_path.open("rb") as source:
        imported = _stage_and_publish(
            conn,
            root,
            collection_id,
            source,
            expected_size,
            suffix,
            source_path.name,
            "",
            None,
            stop_event,
            progress=(
                (lambda current, total: progress(0.8 * min(current / max(total, 1), 1.0)))
                if progress is not None else None
            ),
        )
    if progress is not None:
        progress(1.0)
    return imported


def _import_zip(conn, root, collection_id, archive_path, stop_event, progress=None):
    if _is_reparse_point(archive_path) or not archive_path.is_file():
        raise ImportRejected("Wybierz zwykły plik ZIP, bez dowiązań i skrótów.")
    if archive_path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ImportRejected("Archiwum ZIP przekracza limit rozmiaru 100 GiB.")
    source_digest = _hash_file(
        archive_path,
        stop_event=stop_event,
        progress=(
            (lambda current, total: progress(0.1 * current / max(total, 1)))
            if progress is not None else None
        ),
    )
    imported = []
    errors = []

    with zipfile.ZipFile(archive_path, "r") as archive:
        members = _validate_archive_members(archive.infolist())
        if not members:
            raise ImportRejected("Archiwum ZIP nie zawiera obsługiwanych plików FASTA.")

        member_weights = [max(info.file_size, 1) for info, _ in members]
        total_weight = sum(member_weights)
        completed_weight = 0
        for (info, suffix), member_weight in zip(members, member_weights):
            if stop_event is not None and stop_event.is_set():
                raise ImportCancelled
            try:
                with archive.open(info, "r") as source:
                    imported.append(
                        _stage_and_publish(
                            conn,
                            root,
                            collection_id,
                            source,
                            info.file_size,
                            suffix,
                            archive_path.name,
                            info.filename,
                            source_digest,
                            stop_event,
                            progress=(
                                (lambda current, total, base=completed_weight, weight=member_weight:
                                    progress(0.1 + 0.7 * (base + min(current, max(total, 1))) / total_weight))
                                if progress is not None else None
                            ),
                        )
                    )
            except ImportCancelled:
                raise
            except (ImportRejected, OSError, RuntimeError, EOFError, zlib.error, zipfile.BadZipFile) as exc:
                errors.append(f"{archive_path.name} [{info.filename}]: {exc}")
            completed_weight += member_weight
            if progress is not None:
                progress(0.1 + 0.7 * completed_weight / total_weight)

    if progress is not None:
        progress(1.0)
    return imported, errors


def _validate_archive_members(infos):
    if len(infos) > MAX_ARCHIVE_MEMBERS:
        raise ImportRejected(f"ZIP zawiera więcej niż {MAX_ARCHIVE_MEMBERS} elementów.")
    declared_size = 0
    seen_names = set()
    fasta_members = []

    for info in infos:
        _validate_member_name(info)
        name_key = info.filename.casefold()
        if name_key in seen_names:
            raise ImportRejected(f"ZIP powtarza nazwę elementu {info.filename!r}.")
        seen_names.add(name_key)

        if info.is_dir():
            continue
        if info.flag_bits & 0x1:
            raise ImportRejected(f"ZIP zawiera zaszyfrowany element {info.filename!r}.")
        declared_size += info.file_size
        if info.file_size > MAX_MEMBER_BYTES:
            raise ImportRejected(f"Element {info.filename!r} przekracza limit rozmiaru.")
        if declared_size > MAX_ARCHIVE_BYTES:
            raise ImportRejected("Łączny rozmiar elementów ZIP przekracza limit 100 GiB.")

        suffix = _fasta_suffix(PurePosixPath(info.filename).name)
        if suffix:
            fasta_members.append((info, suffix))

    return fasta_members


def _validate_member_name(info):
    name = info.filename
    parts = name.rstrip("/").split("/")
    mode = info.external_attr >> 16
    member_type = stat.S_IFMT(mode)
    if (
        not name
        or "\\" in name
        or "\x00" in name
        or name.startswith("/")
        or any(":" in part for part in parts)
        or any(part in ("", ".", "..") for part in parts)
        or stat.S_ISLNK(mode)
        or member_type not in (0, stat.S_IFREG, stat.S_IFDIR)
        or (info.is_dir() and member_type not in (0, stat.S_IFDIR))
        or (not info.is_dir() and member_type == stat.S_IFDIR)
        or info.file_size < 0
        or info.compress_size < 0
    ):
        raise ImportRejected(f"Nieprawidłowa ścieżka elementu ZIP {name!r}.")


def _stage_and_publish(
    conn,
    root,
    collection_id,
    source,
    expected_size,
    suffix,
    source_name,
    member_name,
    source_digest,
    stop_event,
    progress=None,
) -> ImportedObject:
    _verify_collection(conn, root, collection_id)
    _check_free_space(root, expected_size)
    staging_rel = f"temp/import-{uuid.uuid4()}.part"
    staging = _safe_path(root, staging_rel)
    _ensure_parent(root, staging_rel)

    try:
        digest, size_bytes = _copy_to_staging(
            source, staging, expected_size, MAX_MEMBER_BYTES, stop_event, progress
        )
        details = _validate_fasta(staging, suffix, stop_event)
        if stop_event is not None and stop_event.is_set():
            raise ImportCancelled
        _verify_collection(conn, root, collection_id)
        source_digest = source_digest or digest
        return _publish_staged(
            conn,
            root,
            collection_id,
            staging,
            staging_rel,
            digest,
            size_bytes,
            suffix,
            source_digest,
            source_name,
            member_name,
            details,
            stop_event,
        )
    finally:
        if staging.exists():
            try:
                pending = conn.execute(
                    "SELECT 1 FROM publish_intent WHERE staging_path=? AND state IN ('PENDING','RECOVERY_REQUIRED')",
                    (staging_rel,),
                ).fetchone()
            except sqlite3.Error:
                # If the intent cannot be inspected, keep the staged bytes for recovery.
                pending = True
            if not pending:
                _remove_if_present(staging)


def _copy_to_staging(source, destination, expected_size, byte_limit, stop_event, progress=None):
    digest = hashlib.sha256()
    size_bytes = 0
    try:
        with destination.open("xb") as staged:
            while True:
                if stop_event is not None and stop_event.is_set():
                    raise ImportCancelled
                chunk = source.read(BLOCK_SIZE)
                if not chunk:
                    break
                size_bytes += len(chunk)
                if size_bytes > byte_limit:
                    raise ImportRejected("Plik przekracza limit rozmiaru po odczycie.")
                digest.update(chunk)
                staged.write(chunk)
                if progress is not None:
                    progress(size_bytes, expected_size)
            staged.flush()
            os.fsync(staged.fileno())
    except Exception:
        _remove_if_present(destination)
        raise

    if size_bytes != expected_size:
        _remove_if_present(destination)
        raise ImportRejected("Rozmiar pliku zmienił się podczas odczytu.")
    if progress is not None:
        progress(size_bytes, max(expected_size, 1))
    return digest.hexdigest(), size_bytes


def _validate_fasta(path, suffix, stop_event=None):
    compressed = suffix == ".fasta.gz"
    records = 0
    total_bases = 0
    current_length = 0
    identifiers = set()
    minimum_length = None
    maximum_length = 0

    decompressed_size = 0
    try:
        opener = gzip.open if compressed else open
        with opener(path, "rb") as fasta:
            while True:
                if stop_event is not None and stop_event.is_set():
                    raise ImportCancelled
                raw_line = fasta.readline(MAX_FASTA_LINE_BYTES + 1)
                if not raw_line:
                    break
                if len(raw_line) > MAX_FASTA_LINE_BYTES:
                    raise ImportRejected("Linia FASTA przekracza limit 16 MiB.")
                decompressed_size += len(raw_line)
                if decompressed_size > MAX_DECOMPRESSED_FASTA_BYTES:
                    raise ImportRejected("Rozpakowany FASTA przekracza limit 100 GiB.")
                line = raw_line.strip()
                if not line:
                    continue
                if line.startswith(b">"):
                    if records and current_length == 0:
                        raise ImportRejected("Rekord FASTA nie zawiera sekwencji.")
                    header = line[1:].strip()
                    if not header or b"\x00" in header:
                        raise ImportRejected("Nagłówek FASTA jest pusty lub nieprawidłowy.")
                    if len(header.split(None, 1)[0]) > MAX_IDENTIFIER_BYTES:
                        raise ImportRejected("Identyfikator FASTA przekracza limit 4 KiB.")
                    try:
                        identifier = header.split(None, 1)[0].decode("utf-8")
                    except UnicodeDecodeError as exc:
                        raise ImportRejected("Identyfikator FASTA nie jest poprawnym UTF-8.") from exc
                    if identifier in identifiers:
                        raise ImportRejected(f"Powtórzony identyfikator FASTA {identifier!r}.")
                    if records >= MAX_FASTA_RECORDS:
                        raise ImportRejected("Plik zawiera więcej niż 2 000 000 rekordów FASTA.")
                    identifiers.add(identifier)
                    if records:
                        minimum_length = current_length if minimum_length is None else min(minimum_length, current_length)
                        maximum_length = max(maximum_length, current_length)
                    records += 1
                    current_length = 0
                    continue

                if not records:
                    raise ImportRejected("Sekwencja FASTA pojawia się przed pierwszym nagłówkiem.")
                invalid = next((base for base in line if base not in FASTA_ALPHABET), None)
                if invalid is not None:
                    raise ImportRejected(f"Niedozwolony znak w sekwencji FASTA: {chr(invalid)!r}.")
                current_length += len(line)
                total_bases += len(line)

    except (gzip.BadGzipFile, EOFError, zlib.error) as exc:
        raise ImportRejected(f"Błąd GZIP lub CRC: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise ImportRejected("Dane FASTA zawierają nieprawidłowe kodowanie.") from exc

    if records == 0 or current_length == 0:
        raise ImportRejected("Plik FASTA nie zawiera kompletnego rekordu z sekwencją.")
    minimum_length = current_length if minimum_length is None else min(minimum_length, current_length)
    maximum_length = max(maximum_length, current_length)
    return {
        "record_count": records,
        "base_count": total_bases,
        "min_sequence_length": minimum_length,
        "max_sequence_length": maximum_length,
    }


def _publish_staged(
    conn,
    root,
    collection_id,
    staging,
    staging_rel,
    digest,
    size_bytes,
    suffix,
    source_digest,
    source_name,
    member_name,
    details,
    stop_event=None,
):
    _verify_collection(conn, root, collection_id)
    if stop_event is not None and stop_event.is_set():
        raise ImportCancelled
    file_format = "fasta_gzip" if suffix.endswith(".gz") else "fasta"
    existing = conn.execute(
        "SELECT size_bytes, relative_path, file_format FROM object WHERE sha256=?",
        (digest,),
    ).fetchone()
    target_rel = existing[1] if existing else _object_path(digest, suffix)
    target = _safe_path(root, target_rel)

    if target.exists():
        if not _matches_object(target, digest, size_bytes, stop_event):
            raise ImportRejected("Plik o tej samej sumie istnieje w magazynie z błędną zawartością.")
        _save_object_records(
            conn, digest, size_bytes, target_rel, file_format,
            source_digest, source_name, member_name, details,
        )
        return _import_result("ALREADY_PRESENT", digest, source_name, member_name, size_bytes, details)

    if existing and (existing[0] != size_bytes or existing[2] != file_format):
        raise ImportRejected("W bazie jest sprzeczny opis istniejącego obiektu.")

    intent_id = str(uuid.uuid4())
    with conn:
        conn.execute(
            """INSERT INTO publish_intent
               (id, object_sha256, staging_path, target_path, size_bytes, file_format,
                source_sha256, source_name, member_name, details_json, state)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING')""",
            (intent_id, digest, staging_rel, target_rel, size_bytes, file_format,
             source_digest, source_name, member_name, json.dumps(details, sort_keys=True)),
        )

    _verify_collection(conn, root, collection_id)
    _ensure_parent(root, target_rel)
    os.replace(staging, target)
    _sync_directory(target.parent)
    _finalize_publication(
        conn,
        intent_id,
        digest,
        size_bytes,
        target_rel,
        file_format,
        source_digest,
        source_name,
        member_name,
        json.dumps(details, sort_keys=True),
    )
    return _import_result("IMPORTED", digest, source_name, member_name, size_bytes, details)


def _finalize_publication(
    conn,
    intent_id,
    digest,
    size_bytes,
    target_rel,
    file_format,
    source_digest,
    source_name,
    member_name,
    details_json,
):
    with conn:
        existing = conn.execute(
            "SELECT size_bytes, relative_path, file_format FROM object WHERE sha256=?",
            (digest,),
        ).fetchone()
        if existing and existing != (size_bytes, target_rel, file_format):
            raise ImportRejected("Wpis obiektu w bazie koliduje z publikacją.")
        conn.execute(
            """INSERT OR IGNORE INTO object(sha256, size_bytes, relative_path, file_format)
               VALUES (?, ?, ?, ?)""",
            (digest, size_bytes, target_rel, file_format),
        )
        _save_source_and_validation(
            conn, digest, source_digest, source_name, member_name, details_json
        )
        conn.execute(
            "UPDATE publish_intent SET state='COMPLETED', error=NULL WHERE id=?",
            (intent_id,),
        )


def _save_object_records(
    conn, digest, size_bytes, target_rel, file_format,
    source_digest, source_name, member_name, details,
):
    with conn:
        existing = conn.execute(
            "SELECT size_bytes, relative_path, file_format FROM object WHERE sha256=?",
            (digest,),
        ).fetchone()
        if existing and existing != (size_bytes, target_rel, file_format):
            raise ImportRejected("Wpis obiektu w bazie koliduje z plikiem w magazynie.")
        conn.execute(
            """INSERT OR IGNORE INTO object(sha256, size_bytes, relative_path, file_format)
               VALUES (?, ?, ?, ?)""",
            (digest, size_bytes, target_rel, file_format),
        )
        _save_source_and_validation(
            conn, digest, source_digest, source_name, member_name,
            json.dumps(details, sort_keys=True),
        )


def _save_source_and_validation(conn, digest, source_digest, source_name, member_name, details_json):
    conn.execute(
        """INSERT OR IGNORE INTO object_source
           (object_sha256, source_sha256, source_name, member_name)
           VALUES (?, ?, ?, ?)""",
        (digest, source_digest, source_name, member_name),
    )
    conn.execute(
        """INSERT OR IGNORE INTO object_validation
           (object_sha256, validator_version, status, details_json)
           VALUES (?, ?, 'VALID', ?)""",
        (digest, VALIDATOR_VERSION, details_json),
    )


def _import_result(state, digest, source_name, member_name, size_bytes, details):
    return ImportedObject(
        state=state,
        sha256=digest,
        source_name=source_name,
        member_name=member_name,
        size_bytes=size_bytes,
        record_count=details["record_count"],
        base_count=details["base_count"],
    )


def _collection_id(conn, root):
    row = conn.execute("SELECT uuid FROM collection").fetchone()
    if row is None:
        raise ImportRejected("Brak identyfikatora kolekcji w bazie.")
    _verify_collection(conn, root, row[0])
    return row[0]


def _verify_collection(conn, root, expected_id):
    if _is_reparse_point(root) or not root.is_dir():
        raise ImportRejected("Katalog kolekcji jest niedostępny lub zmienił się.")
    marker = _safe_path(root, "collection.json")
    database = _safe_path(root, "catalog.sqlite")
    try:
        metadata = json.loads(marker.read_text(encoding="utf-8"))
        database_id = conn.execute("SELECT uuid FROM collection").fetchone()
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise ImportRejected("Nie można ponownie potwierdzić identyfikatora kolekcji.") from exc
    if metadata.get("uuid") != expected_id or database_id != (expected_id,) or not database.is_file():
        raise ImportRejected("Identyfikator kolekcji lub zamontowany dysk uległ zmianie.")


def _check_free_space(root, expected_size):
    free_bytes = shutil.disk_usage(root).free
    required = expected_size + SPACE_RESERVE_BYTES
    if free_bytes < required:
        raise OSError(28, f"Za mało wolnego miejsca. Potrzeba około {required} bajtów.")


def _fasta_suffix(filename):
    name = filename.casefold()
    if name.endswith(".gz"):
        if name[:-3].endswith(SUPPORTED_FASTA_SUFFIXES):
            return ".fasta.gz"
        return None
    if name.endswith(SUPPORTED_FASTA_SUFFIXES):
        return ".fasta"
    return None


def _object_path(digest, suffix):
    extension = ".fasta.gz" if suffix.endswith(".gz") else ".fasta"
    return PurePosixPath("genomes", digest[:2], digest[2:4], f"{digest}{extension}").as_posix()


def _validate_relative_path(relative_path):
    if not isinstance(relative_path, str) or "\\" in relative_path or "\x00" in relative_path:
        raise ImportRejected("Nieprawidłowa ścieżka względna kolekcji.")
    path = PurePosixPath(relative_path)
    if (
        path.is_absolute()
        or not path.parts
        or any(part in ("", ".", "..") or ":" in part for part in path.parts)
    ):
        raise ImportRejected("Ścieżka wykracza poza katalog kolekcji.")
    return path


def _safe_path(root, relative_path):
    relative = _validate_relative_path(relative_path)
    root = Path(root)
    current = root
    for part in relative.parts:
        current = current / part
        if _is_reparse_point(current):
            raise ImportRejected("Ścieżka zawiera dowiązanie lub reparse point.")
    resolved_root = root.resolve()
    resolved_target = current.resolve(strict=False)
    if resolved_target != resolved_root and resolved_root not in resolved_target.parents:
        raise ImportRejected("Ścieżka wykracza poza katalog kolekcji.")
    return current


def _ensure_parent(root, relative_path):
    relative = _validate_relative_path(relative_path)
    current = Path(root)
    for part in relative.parts[:-1]:
        current = current / part
        if current.exists():
            if _is_reparse_point(current) or not current.is_dir():
                raise ImportRejected("Katalog docelowy jest nieprawidłowy.")
        else:
            current.mkdir()
        if _is_reparse_point(current):
            raise ImportRejected("Katalog docelowy zawiera dowiązanie lub reparse point.")


def _is_reparse_point(path):
    path = Path(path)
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    if is_junction is not None and is_junction():
        return True
    try:
        attributes = path.stat(follow_symlinks=False).st_file_attributes
    except (AttributeError, FileNotFoundError, OSError):
        return False
    return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _matches_object(path, digest, size_bytes, stop_event=None):
    path = Path(path)
    if _is_reparse_point(path) or not path.is_file() or path.stat().st_size != size_bytes:
        return False
    return _hash_file(path, stop_event=stop_event) == digest


def _hash_file(path, stop_event=None, progress=None):
    digest = hashlib.sha256()
    path = Path(path)
    expected_size = path.stat().st_size
    size_bytes = 0
    with path.open("rb") as source:
        while chunk := source.read(BLOCK_SIZE):
            if stop_event is not None and stop_event.is_set():
                raise ImportCancelled
            digest.update(chunk)
            size_bytes += len(chunk)
            if progress is not None:
                progress(size_bytes, expected_size)
    return digest.hexdigest()


def _remove_if_present(path):
    try:
        Path(path).unlink()
    except FileNotFoundError:
        pass


def _sync_directory(path):
    try:
        descriptor = os.open(path, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except OSError:
        # Windows does not support opening directories for fsync.
        pass
