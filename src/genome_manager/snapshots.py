"""Import deterministic metadata snapshots from local JSON payloads."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass


class SnapshotFormatError(ValueError):
    pass


@dataclass(frozen=True)
class TaxonomyResolution:
    original: str | None
    resolved: str | None
    status: str


class TaxonomyResolver:
    def __init__(self, taxonomy: dict):
        self.current_ids = {str(value) for value in taxonomy.get("current_ids", [])}
        self.merged = {str(key): str(value) for key, value in taxonomy.get("merged", {}).items()}
        self.deleted = {str(value) for value in taxonomy.get("deleted_ids", [])}
        self.version = str(taxonomy.get("version", "unknown"))

    def resolve(self, value) -> TaxonomyResolution:
        if value is None or value == "":
            return TaxonomyResolution(None, None, "unknown")
        original = str(value).strip()
        if not original.isdecimal() or int(original) <= 0:
            return TaxonomyResolution(original, None, "invalid")

        current = original
        visited = set()
        was_merged = False
        while True:
            if current in self.deleted:
                return TaxonomyResolution(original, None, "deleted")
            if current in self.current_ids:
                return TaxonomyResolution(original, current, "merged" if was_merged else "current")
            if current in visited:
                return TaxonomyResolution(original, None, "cycle")
            visited.add(current)
            target = self.merged.get(current)
            if target is None:
                return TaxonomyResolution(original, None, "unknown")
            current = target
            was_merged = True


@dataclass(frozen=True)
class SnapshotResult:
    snapshot_id: str
    source: str
    state: str
    record_count: int
    group_count: int
    page_count: int
    errors: tuple[str, ...]
    reused: bool = False


class _PageProblem(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _cursor(value) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise _PageProblem("invalid_cursor", "Kursor strony musi być niepustym tekstem albo null.")
    return value


def _record_key(record: dict) -> tuple[str, str, int]:
    namespace = record.get("namespace")
    accession = record.get("accession")
    version = record.get("version")
    if not isinstance(namespace, str) or not namespace.strip():
        raise _PageProblem("invalid_record", "Rekord nie ma przestrzeni identyfikatorów.")
    if not isinstance(accession, str) or not accession.strip():
        raise _PageProblem("invalid_record", "Rekord nie ma accession.")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise _PageProblem("invalid_record", f"Nieprawidłowa wersja rekordu {accession}.")
    return namespace.strip(), accession.strip(), version


def _normalize_metadata(metadata: dict) -> tuple[str, int | None, str | None]:
    raw_length = metadata.get("length")
    if isinstance(raw_length, int) and not isinstance(raw_length, bool) and raw_length >= 0:
        length = raw_length
    elif isinstance(raw_length, str) and raw_length.isdecimal():
        length = int(raw_length)
    else:
        length = None
    raw_completeness = metadata.get("completeness")
    completeness = raw_completeness.strip().casefold() if isinstance(raw_completeness, str) and raw_completeness.strip() else None
    normalized = {"sequence_length": length, "completeness": completeness}
    return _canonical_json(normalized), length, completeness


def _add_issue(conn, snapshot_id: str, code: str, detail: str):
    conn.execute(
        "INSERT INTO snapshot_issue(snapshot_id, code, detail) VALUES (?, ?, ?)",
        (snapshot_id, code, detail),
    )


def _counts(conn, snapshot_id: str) -> tuple[int, int, int]:
    record_count = conn.execute(
        "SELECT COUNT(*) FROM observation WHERE snapshot_id=?", (snapshot_id,)
    ).fetchone()[0]
    group_count = conn.execute(
        "SELECT COUNT(*) FROM genome_group WHERE snapshot_id=?", (snapshot_id,)
    ).fetchone()[0]
    page_count = conn.execute(
        "SELECT COUNT(*) FROM snapshot_page WHERE snapshot_id=?", (snapshot_id,)
    ).fetchone()[0]
    return record_count, group_count, page_count


def _result(conn, snapshot_id: str, source: str, errors=(), reused=False) -> SnapshotResult:
    state = conn.execute("SELECT state FROM snapshot WHERE id=?", (snapshot_id,)).fetchone()[0]
    if reused:
        errors = tuple(
            row[0] for row in conn.execute(
                "SELECT detail FROM snapshot_issue WHERE snapshot_id=? ORDER BY id",
                (snapshot_id,),
            ).fetchall()
        )
    record_count, group_count, page_count = _counts(conn, snapshot_id)
    return SnapshotResult(
        snapshot_id=snapshot_id,
        source=source,
        state=state,
        record_count=record_count,
        group_count=group_count,
        page_count=page_count,
        errors=tuple(errors),
        reused=reused,
    )


def import_snapshot(conn, payload: dict) -> SnapshotResult:
    """Store pages from a fixture, checkpointing each valid page separately."""
    if not isinstance(payload, dict):
        raise SnapshotFormatError("Główny element fixture musi być obiektem JSON.")
    source = payload.get("source")
    source_version = payload.get("source_version")
    taxonomy_data = payload.get("taxonomy")
    pages = payload.get("pages")
    if not all(isinstance(value, str) and value.strip() for value in (source, source_version)):
        raise SnapshotFormatError("Fixture wymaga pól source i source_version.")
    if not isinstance(taxonomy_data, dict) or not isinstance(pages, list):
        raise SnapshotFormatError("Fixture wymaga obiektu taxonomy i listy pages.")

    content_hash = _sha256(_canonical_json(payload))
    existing = conn.execute(
        "SELECT id FROM snapshot WHERE source=? AND content_hash=?", (source, content_hash)
    ).fetchone()
    if existing:
        return _result(conn, existing[0], source, reused=True)

    snapshot_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{source}:{content_hash}"))
    taxonomy = TaxonomyResolver(taxonomy_data)
    conn.execute(
        """INSERT INTO snapshot(id, source, source_version, taxonomy_version, state, content_hash)
           VALUES (?, ?, ?, ?, 'INCOMPLETE', ?)""",
        (snapshot_id, source.strip(), source_version.strip(), taxonomy.version, content_hash),
    )
    conn.commit()

    errors = []
    seen_cursors = set()
    seen_pages = set()
    expected_cursor = None
    group_definitions = {}
    page_count = 0

    if not pages:
        errors.append("Fixture nie zawiera stron.")
        with conn:
            _add_issue(conn, snapshot_id, "empty_snapshot", errors[-1])

    for page_number, page in enumerate(pages, start=1):
        try:
            if not isinstance(page, dict):
                raise _PageProblem("invalid_page", f"Strona {page_number} nie jest obiektem JSON.")
            request_cursor = _cursor(page.get("cursor"))
            next_cursor = _cursor(page.get("next_cursor"))
            if request_cursor != expected_cursor:
                raise _PageProblem(
                    "cursor_mismatch",
                    f"Strona {page_number}: oczekiwano kursora {expected_cursor!r}, otrzymano {request_cursor!r}.",
                )
            cursor_key = request_cursor or ""
            if cursor_key in seen_cursors:
                raise _PageProblem("repeated_cursor", f"Kursor strony {request_cursor!r} powtórzył się.")
            if next_cursor is not None and next_cursor in seen_cursors:
                raise _PageProblem("pagination_cycle", f"Paginacja wraca do kursora {next_cursor!r}.")

            page_fingerprint = {"records": page.get("records", []), "groups": page.get("groups", [])}
            page_hash = _sha256(_canonical_json(page_fingerprint))
            if page_hash in seen_pages:
                raise _PageProblem("repeated_page", f"Strona {page_number} powtarza wcześniejszą stronę.")
            if next_cursor is None and page_number != len(pages):
                raise _PageProblem("trailing_pages", "Fixture zawiera strony po końcu paginacji.")

            records = page.get("records", [])
            groups = page.get("groups", [])
            if not isinstance(records, list) or not isinstance(groups, list):
                raise _PageProblem("invalid_page", f"Strona {page_number}: records i groups muszą być listami.")

            normalized_records = []
            for record in records:
                if not isinstance(record, dict):
                    raise _PageProblem("invalid_record", f"Strona {page_number}: rekord nie jest obiektem.")
                namespace, accession, version = _record_key(record)
                metadata = record.get("metadata", {})
                if not isinstance(metadata, dict):
                    raise _PageProblem("invalid_record", f"Metadane rekordu {accession} muszą być obiektem.")
                resolution = taxonomy.resolve(record.get("taxid"))
                metadata_json = _canonical_json(metadata)
                normalized_json, sequence_length, completeness = _normalize_metadata(metadata)
                normalized_records.append(
                    (namespace, accession, version, resolution, metadata_json,
                     normalized_json, sequence_length, completeness)
                )

            normalized_groups = []
            page_group_definitions = {}
            for group in groups:
                if not isinstance(group, dict) or not isinstance(group.get("group_id"), str):
                    raise _PageProblem("invalid_group", f"Strona {page_number}: grupa nie ma group_id.")
                group_id = group["group_id"].strip()
                if not group_id:
                    raise _PageProblem("invalid_group", f"Strona {page_number}: pusty group_id.")
                members = group.get("members", [])
                expected_members = group.get("expected_members", members)
                if not isinstance(members, list) or not isinstance(expected_members, list):
                    raise _PageProblem("invalid_group", f"Grupa {group_id}: members muszą być listami.")
                definition = {
                    "declared_state": group.get("declared_state"),
                    "members": members,
                    "expected_members": expected_members,
                }
                previous = page_group_definitions.get(group_id, group_definitions.get(group_id))
                if previous is not None and previous != definition:
                    raise _PageProblem("group_conflict", f"Sprzeczna definicja grupy {group_id}.")
                page_group_definitions[group_id] = definition
                normalized_groups.append((group_id, definition))

            with conn:
                for (namespace, accession, version, resolution, metadata_json,
                     normalized_json, sequence_length, completeness) in normalized_records:
                    conn.execute(
                        "INSERT OR IGNORE INTO record(namespace, accession) VALUES (?, ?)",
                        (namespace, accession),
                    )
                    conn.execute(
                        """INSERT OR IGNORE INTO record_version(namespace, accession, version)
                           VALUES (?, ?, ?)""",
                        (namespace, accession, version),
                    )
                    values = (
                        resolution.original,
                        resolution.resolved,
                        resolution.status,
                        metadata_json,
                    )
                    previous = conn.execute(
                        """SELECT taxid_original, taxid_resolved, taxid_status, metadata_json
                           FROM observation WHERE snapshot_id=? AND namespace=? AND accession=? AND version=?""",
                        (snapshot_id, namespace, accession, version),
                    ).fetchone()
                    if previous is not None and previous != values:
                        raise _PageProblem(
                            "record_conflict",
                            f"Sprzeczne metadane dla {namespace}:{accession}.{version} w tym snapshotcie.",
                        )
                    conn.execute(
                        """INSERT OR IGNORE INTO observation
                           (snapshot_id, namespace, accession, version, taxid_original,
                            taxid_resolved, taxid_status, metadata_json, normalized_json,
                            sequence_length, completeness)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (snapshot_id, namespace, accession, version, *values,
                         normalized_json, sequence_length, completeness),
                    )
                conn.execute(
                    """INSERT INTO snapshot_page(snapshot_id, page_number, cursor_key,
                       next_cursor, content_hash) VALUES (?, ?, ?, ?, ?)""",
                    (snapshot_id, page_number, cursor_key, next_cursor, page_hash),
                )
            seen_cursors.add(cursor_key)
            seen_pages.add(page_hash)
            group_definitions.update(normalized_groups)
            page_count += 1
            expected_cursor = next_cursor

        except _PageProblem as problem:
            errors.append(problem.detail)
            with conn:
                _add_issue(conn, snapshot_id, problem.code, problem.detail)
            break

    if not errors and expected_cursor is not None:
        errors.append(f"Brakuje strony dla kursora {expected_cursor!r}; snapshot jest częściowy.")
        with conn:
            _add_issue(conn, snapshot_id, "missing_page", errors[-1])

    for group_id, definition in group_definitions.items():
        try:
            members = definition["members"]
            expected_members = definition["expected_members"]
            expected_keys = set()
            for member in expected_members:
                namespace, accession, version = _record_key(
                    {"namespace": member.get("namespace", "nuccore"), **member}
                )
                expected_keys.add((namespace, accession, version))
            member_rows = []
            member_keys = set()
            for member in members:
                namespace, accession, version = _record_key(
                    {"namespace": member.get("namespace", "nuccore"), **member}
                )
                key = (namespace, accession, version)
                if key in member_keys:
                    raise _PageProblem("duplicate_group_member", f"Grupa {group_id} powtarza członka {accession}.{version}.")
                member_keys.add(key)
                member_rows.append((namespace, accession, version, member.get("segment_label")))
        except (_PageProblem, AttributeError, TypeError) as problem:
            detail = problem.detail if isinstance(problem, _PageProblem) else f"Nieprawidłowa grupa {group_id}."
            code = problem.code if isinstance(problem, _PageProblem) else "invalid_group"
            errors.append(detail)
            with conn:
                _add_issue(conn, snapshot_id, code, detail)
            continue

        group_errors = []
        with conn:
            conn.execute(
                """INSERT INTO genome_group(snapshot_id, group_id, declared_state,
                   expected_members_json) VALUES (?, ?, ?, ?)""",
                (snapshot_id, group_id, definition["declared_state"], _canonical_json(expected_members)),
            )
            observed_keys = set()
            missing_records = set()
            for namespace, accession, version, segment_label in member_rows:
                observed = conn.execute(
                    """SELECT 1 FROM observation WHERE snapshot_id=? AND namespace=?
                       AND accession=? AND version=?""",
                    (snapshot_id, namespace, accession, version),
                ).fetchone()
                key = (namespace, accession, version)
                if observed is None:
                    missing_records.add(key)
                    continue
                observed_keys.add(key)
                conn.execute(
                    """INSERT INTO group_member(snapshot_id, group_id, namespace,
                       accession, version, segment_label) VALUES (?, ?, ?, ?, ?, ?)""",
                    (snapshot_id, group_id, namespace, accession, version, segment_label),
                )
            missing = expected_keys - observed_keys
            unexpected = observed_keys - expected_keys if expected_keys else set()
            if missing_records:
                group_errors.append(("group_member_missing", f"Grupa {group_id} wskazuje {len(missing_records)} rekordów spoza snapshotu."))
            if missing:
                group_errors.append(("group_member_missing", f"Grupa {group_id} nie zawiera {len(missing)} oczekiwanych członków."))
            if unexpected:
                group_errors.append(("unexpected_group_member", f"Grupa {group_id} zawiera {len(unexpected)} nieoczekiwanych członków."))
            for code, detail in group_errors:
                _add_issue(conn, snapshot_id, code, detail)
        errors.extend(detail for _, detail in group_errors)

    state = "COMPLETE" if not errors and page_count == len(pages) and expected_cursor is None else "INCOMPLETE"
    with conn:
        conn.execute(
            """UPDATE snapshot SET state=?, page_count=?, record_count=?, group_count=? WHERE id=?""",
            (state, *_counts(conn, snapshot_id), snapshot_id),
        )
    return _result(conn, snapshot_id, source, errors)
