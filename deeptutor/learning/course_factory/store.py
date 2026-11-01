"""Durable, owner-scoped persistence for Course Factory state.

Same conventions as :mod:`deeptutor.learning.storage`: a workspace-scoped
SQLite file, WAL journal, one JSON document per aggregate, compare-and-swap on
``version`` so two tabs cannot silently overwrite each other, and no second
database technology.

Two tables. ``courses`` holds the aggregate (revisions included, because a
revision is immutable and is therefore a value, not a row to be edited).
``jobs`` holds generation jobs so a status survives the request that started
it — and so a process that dies mid-generation leaves a truthful
``interrupted`` record instead of a course that looks like it generated itself.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import logging
from pathlib import Path
import sqlite3
import threading
import time
import uuid
from typing import Any, Callable, Iterator, TypeVar

from pydantic import ValidationError

from deeptutor.learning.course_factory.models import (
    ChunkManifest,
    Course,
    CourseGenerationJob,
    SourceChunk,
)
from deeptutor.services.path_service import get_path_service

logger = logging.getLogger(__name__)

_schema_lock = threading.RLock()
_initialized: set[Path] = set()
_T = TypeVar("_T")

DB_FILENAME = "course_factory.sqlite3"

#: A job in one of these states belongs to a request that is no longer running.
_UNFINISHED = ("queued", "running")


class CourseStoreError(RuntimeError):
    """Base error for durable course state."""


class CourseNotFound(CourseStoreError):
    status = 404

    def __init__(self, course_id: str) -> None:
        self.course_id = course_id
        super().__init__("That course was not found.")


class CourseConflict(CourseStoreError):
    status = 409


class CourseStore:
    """Workspace-scoped store for courses and their generation jobs."""

    def __init__(self, root: Path | None = None) -> None:
        if root is None:
            self._root = get_path_service().get_workspace_dir() / "learning" / "course_factory"
        else:
            self._root = Path(root)
        self._root.mkdir(parents=True, exist_ok=True)
        self._ensure_schema()

    @property
    def db_path(self) -> Path:
        return Path(self._root) / DB_FILENAME

    # ---- schema ----------------------------------------------------------

    def _ensure_schema(self) -> None:
        db_path = self.db_path.resolve()
        if db_path in _initialized:
            return
        with _schema_lock:
            if db_path in _initialized:
                return
            with sqlite3.connect(self.db_path, timeout=15.0) as conn:
                conn.executescript(
                    """
                    PRAGMA journal_mode = WAL;
                    PRAGMA foreign_keys = ON;

                    CREATE TABLE IF NOT EXISTS courses (
                        course_id TEXT PRIMARY KEY,
                        state_json TEXT NOT NULL,
                        version INTEGER NOT NULL,
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL,
                        owner_scope TEXT NOT NULL DEFAULT ''
                    );

                    CREATE TABLE IF NOT EXISTS jobs (
                        job_id TEXT PRIMARY KEY,
                        course_id TEXT NOT NULL,
                        revision INTEGER NOT NULL,
                        kind TEXT NOT NULL,
                        request_id TEXT NOT NULL,
                        state TEXT NOT NULL,
                        stage TEXT NOT NULL,
                        error_code TEXT NOT NULL DEFAULT '',
                        created_at REAL NOT NULL,
                        started_at REAL NOT NULL DEFAULT 0,
                        updated_at REAL NOT NULL,
                        finished_at REAL NOT NULL DEFAULT 0,
                        payload_json TEXT NOT NULL,
                        UNIQUE(course_id, kind, request_id)
                    );
                    CREATE INDEX IF NOT EXISTS idx_course_jobs_course
                        ON jobs(course_id, created_at DESC);

                    -- Retrieval units, keyed by an immutable source version.
                    -- The digest is part of the key, so a replaced document
                    -- writes a new set and historical citations keep resolving.
                    CREATE TABLE IF NOT EXISTS chunks (
                        chunk_id TEXT PRIMARY KEY,
                        owner_scope TEXT NOT NULL DEFAULT '',
                        kb_ref TEXT NOT NULL,
                        document_key TEXT NOT NULL,
                        source_digest TEXT NOT NULL,
                        section_id TEXT NOT NULL,
                        ordinal INTEGER NOT NULL,
                        chunker_version INTEGER NOT NULL,
                        extraction_fingerprint TEXT NOT NULL DEFAULT '',
                        structure_revision INTEGER NOT NULL DEFAULT 0,
                        pages_json TEXT NOT NULL,
                        spans_json TEXT NOT NULL,
                        chars INTEGER NOT NULL DEFAULT 0,
                        text TEXT NOT NULL,
                        created_at REAL NOT NULL,
                        UNIQUE(kb_ref, document_key, source_digest, section_id, ordinal, chunker_version)
                    );
                    CREATE INDEX IF NOT EXISTS idx_chunks_section
                        ON chunks(owner_scope, kb_ref, document_key, source_digest, chunker_version,
                                  section_id, ordinal);

                    CREATE TABLE IF NOT EXISTS chunk_manifests (
                        kb_ref TEXT NOT NULL,
                        document_key TEXT NOT NULL,
                        source_digest TEXT NOT NULL,
                        chunker_version INTEGER NOT NULL,
                        owner_scope TEXT NOT NULL DEFAULT '',
                        extraction_fingerprint TEXT NOT NULL DEFAULT '',
                        structure_revision INTEGER NOT NULL DEFAULT 0,
                        expected_chunks INTEGER NOT NULL DEFAULT 0,
                        persisted_chunks INTEGER NOT NULL DEFAULT 0,
                        complete INTEGER NOT NULL DEFAULT 0,
                        updated_at REAL NOT NULL,
                        PRIMARY KEY (kb_ref, document_key, source_digest, chunker_version)
                    );
                    """
                )
                conn.commit()
            _initialized.add(db_path)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    # ---- courses ---------------------------------------------------------

    def create(self, course: Course) -> Course:
        now = time.time()
        course = course.model_copy(
            update={"created_at": course.created_at or now, "updated_at": now, "version": 1}
        )
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "INSERT INTO courses (course_id, state_json, version, created_at, "
                    "updated_at, owner_scope) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        course.id,
                        json.dumps(course.model_dump(mode="json"), ensure_ascii=False),
                        course.version,
                        course.created_at,
                        course.updated_at,
                        str(self._root.resolve()),
                    ),
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return course

    def load(self, course_id: str) -> Course:
        if not course_id:
            raise CourseNotFound(str(course_id))
        with self._connect() as conn:
            row = conn.execute(
                "SELECT state_json FROM courses WHERE course_id = ?", (course_id,)
            ).fetchone()
        if row is None:
            raise CourseNotFound(course_id)
        try:
            return Course.model_validate(json.loads(row["state_json"]))
        except ValidationError as exc:  # pragma: no cover - corrupted store
            raise CourseStoreError("The stored course could not be read.") from exc

    def save(self, course: Course, *, expected_version: int) -> Course:
        """Compare-and-swap on ``version``; a stale writer is refused, not merged."""

        updated = course.model_copy(update={"version": expected_version + 1, "updated_at": time.time()})
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                cursor = conn.execute(
                    "UPDATE courses SET state_json = ?, version = ?, updated_at = ? "
                    "WHERE course_id = ? AND version = ?",
                    (
                        json.dumps(updated.model_dump(mode="json"), ensure_ascii=False),
                        updated.version,
                        updated.updated_at,
                        course.id,
                        expected_version,
                    ),
                )
                if cursor.rowcount != 1:
                    conn.rollback()
                    raise CourseConflict(
                        "This course changed in another tab. Reload it and try again."
                    )
                conn.commit()
            except CourseConflict:
                raise
            except Exception:
                conn.rollback()
                raise
        return updated

    def mutate(self, course_id: str, mutation: Callable[[Course], tuple[Course, _T]]) -> tuple[Course, _T]:
        course = self.load(course_id)
        next_course, result = mutation(course)
        return self.save(next_course, expected_version=course.version), result

    def list_courses(self) -> list[Course]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT state_json FROM courses ORDER BY updated_at DESC, course_id"
            ).fetchall()
        courses = []
        for row in rows:
            try:
                courses.append(Course.model_validate(json.loads(row["state_json"])))
            except ValidationError:  # pragma: no cover - corrupted store
                continue
        return courses

    def delete(self, course_id: str) -> None:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("DELETE FROM jobs WHERE course_id = ?", (course_id,))
                conn.execute("DELETE FROM courses WHERE course_id = ?", (course_id,))
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    # ---- jobs ------------------------------------------------------------

    def start_job(
        self,
        *,
        course_id: str,
        revision: int,
        kind: str,
        request_id: str,
        payload: dict[str, Any] | None = None,
    ) -> tuple[CourseGenerationJob, bool]:
        """Create or re-read one job for ``(course_id, kind, request_id)``.

        Returns ``(job, created)``. A retry with the same request id reads the
        existing record, which is what makes a double-submitted generate button
        a no-op instead of a second generation.
        """

        now = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT * FROM jobs WHERE course_id = ? AND kind = ? AND request_id = ?",
                    (course_id, kind, request_id),
                ).fetchone()
                if row is not None:
                    conn.rollback()
                    return self._job_from_row(row), False
                job = CourseGenerationJob(
                    id=f"job_{uuid.uuid4().hex[:16]}",
                    course_id=course_id,
                    revision=revision,
                    kind=kind,  # type: ignore[arg-type]
                    state="queued",
                    stage="queued",
                    request_id=request_id,
                    created_at=now,
                    updated_at=now,
                    progress=dict(payload or {}),
                )
                conn.execute(
                    "INSERT INTO jobs (job_id, course_id, revision, kind, request_id, state, "
                    "stage, error_code, created_at, started_at, updated_at, finished_at, "
                    "payload_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        job.id,
                        job.course_id,
                        job.revision,
                        job.kind,
                        job.request_id,
                        job.state,
                        job.stage,
                        "",
                        job.created_at,
                        0.0,
                        job.updated_at,
                        0.0,
                        json.dumps(job.model_dump(mode="json"), ensure_ascii=False),
                    ),
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return job, True

    def update_job(
        self,
        job_id: str,
        *,
        state: str | None = None,
        stage: str | None = None,
        error_code: str | None = None,
        progress: dict[str, Any] | None = None,
    ) -> CourseGenerationJob:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
                if row is None:
                    conn.rollback()
                    raise CourseStoreError("That generation job was not found.")
                job = self._job_from_row(row)
                now = time.time()
                patch: dict[str, Any] = {"updated_at": now}
                if state is not None:
                    patch["state"] = state
                    if state == "running":
                        patch["started_at"] = job.started_at or now
                    if state in ("succeeded", "failed", "cancelled", "interrupted"):
                        patch["finished_at"] = now
                if stage is not None:
                    patch["stage"] = stage
                if error_code is not None:
                    patch["error_code"] = error_code
                if progress is not None:
                    patch["progress"] = {**job.progress, **progress}
                job = job.model_copy(update=patch)
                conn.execute(
                    "UPDATE jobs SET state = ?, stage = ?, error_code = ?, updated_at = ?, "
                    "started_at = ?, finished_at = ?, payload_json = ? WHERE job_id = ?",
                    (
                        job.state,
                        job.stage,
                        job.error_code,
                        job.updated_at,
                        job.started_at,
                        job.finished_at,
                        json.dumps(job.model_dump(mode="json"), ensure_ascii=False),
                        job_id,
                    ),
                )
                conn.commit()
            except CourseStoreError:
                raise
            except Exception:
                conn.rollback()
                raise
        return job

    def get_job(self, job_id: str) -> CourseGenerationJob | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        return self._job_from_row(row) if row else None

    def list_jobs(self, course_id: str, *, limit: int = 20) -> list[CourseGenerationJob]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE course_id = ? ORDER BY created_at DESC LIMIT ?",
                (course_id, limit),
            ).fetchall()
        return [self._job_from_row(row) for row in rows]

    def latest_job(self, course_id: str, kind: str) -> CourseGenerationJob | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE course_id = ? AND kind = ? "
                "ORDER BY created_at DESC LIMIT 1",
                (course_id, kind),
            ).fetchone()
        return self._job_from_row(row) if row else None

    def reconcile_interrupted_jobs(self) -> list[CourseGenerationJob]:
        """Mark unfinished jobs from a dead process as ``interrupted``.

        This is reconciliation, not resumption: the partial work is discarded
        and the course returns to the state that preceded the attempt, so
        nothing half-generated can be approved. Called on service start-up.
        """

        now = time.time()
        recovered: list[CourseGenerationJob] = []
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM jobs WHERE state IN ({','.join('?' * len(_UNFINISHED))})",
                _UNFINISHED,
            ).fetchall()
            for row in rows:
                job = self._job_from_row(row).model_copy(
                    update={
                        "state": "interrupted",
                        "error_code": "interrupted",
                        "stage": "interrupted",
                        "updated_at": now,
                        "finished_at": now,
                    }
                )
                conn.execute(
                    "UPDATE jobs SET state = ?, stage = ?, error_code = ?, updated_at = ?, "
                    "finished_at = ?, payload_json = ? WHERE job_id = ?",
                    (
                        job.state,
                        job.stage,
                        job.error_code,
                        job.updated_at,
                        job.finished_at,
                        json.dumps(job.model_dump(mode="json"), ensure_ascii=False),
                        job.id,
                    ),
                )
                recovered.append(job)
            conn.commit()
        return recovered

    # ---- chunks ----------------------------------------------------------

    def put_chunks(
        self,
        chunks: list[SourceChunk],
        *,
        chunker_version: int,
        extraction_fingerprint: str,
        structure_revision: int,
    ) -> int:
        """Insert chunks, ignoring ones already stored for this identity.

        Idempotent by primary key: a repeated job delivery writes nothing, and a
        changed source version writes a separate set because its digest is part
        of the key.
        """

        if not chunks:
            return 0
        scope = str(self._root.resolve())
        now = time.time()
        inserted = 0
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                for chunk in chunks:
                    cursor = conn.execute(
                        "INSERT OR IGNORE INTO chunks (chunk_id, owner_scope, kb_ref, document_key,"
                        " source_digest, section_id, ordinal, chunker_version, extraction_fingerprint,"
                        " structure_revision, pages_json, spans_json, chars, text, created_at)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            chunk.id,
                            scope,
                            chunk.kb_ref,
                            chunk.document_key,
                            chunk.source_digest,
                            chunk.section_id,
                            chunk.ordinal,
                            chunker_version,
                            extraction_fingerprint,
                            structure_revision,
                            json.dumps(list(chunk.pages)),
                            json.dumps([[span.page, span.start, span.end] for span in chunk.spans]),
                            chunk.chars,
                            chunk.text,
                            now,
                        ),
                    )
                    inserted += cursor.rowcount if cursor.rowcount > 0 else 0
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return inserted

    def chunks_for_source(
        self,
        *,
        kb_ref: str,
        document_key: str,
        source_digest: str,
        chunker_version: int | None = None,
    ) -> list[SourceChunk]:
        """Every stored chunk of one source version, in section and document order."""

        scope = str(self._root.resolve())
        query = (
            "SELECT * FROM chunks WHERE owner_scope = ? AND kb_ref = ? AND document_key = ?"
            " AND source_digest = ?"
        )
        params: list[Any] = [scope, kb_ref, document_key, source_digest]
        if chunker_version is not None:
            query += " AND chunker_version = ?"
            params.append(chunker_version)
        query += " ORDER BY section_id, ordinal"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            SourceChunk(
                id=row["chunk_id"],
                kb_ref=row["kb_ref"],
                document_key=row["document_key"],
                source_digest=row["source_digest"],
                section_id=row["section_id"],
                ordinal=row["ordinal"],
                pages=json.loads(row["pages_json"]),
                spans=[
                    {"page": item[0], "start": item[1], "end": item[2]}
                    for item in json.loads(row["spans_json"])
                ],
                chars=row["chars"],
                text=row["text"],
            )
            for row in rows
        ]

    def count_chunks(
        self,
        *,
        kb_ref: str,
        document_key: str,
        source_digest: str,
        chunker_version: int,
    ) -> int:
        scope = str(self._root.resolve())
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS total FROM chunks WHERE owner_scope = ? AND kb_ref = ?"
                " AND document_key = ? AND source_digest = ? AND chunker_version = ?",
                (scope, kb_ref, document_key, source_digest, chunker_version),
            ).fetchone()
        return int(row["total"]) if row else 0

    def save_chunk_manifest(self, manifest: ChunkManifest) -> ChunkManifest:
        scope = str(self._root.resolve())
        stored = manifest.model_copy(update={"updated_at": time.time()})
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "INSERT INTO chunk_manifests (kb_ref, document_key, source_digest,"
                    " chunker_version, owner_scope, extraction_fingerprint, structure_revision,"
                    " expected_chunks, persisted_chunks, complete, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT(kb_ref, document_key, source_digest, chunker_version) DO UPDATE SET"
                    " extraction_fingerprint = excluded.extraction_fingerprint,"
                    " structure_revision = excluded.structure_revision,"
                    " expected_chunks = excluded.expected_chunks,"
                    " persisted_chunks = excluded.persisted_chunks,"
                    " complete = excluded.complete,"
                    " updated_at = excluded.updated_at",
                    (
                        stored.kb_ref,
                        stored.document_key,
                        stored.source_digest,
                        stored.chunker_version,
                        scope,
                        stored.extraction_fingerprint,
                        stored.structure_revision,
                        stored.expected_chunks,
                        stored.persisted_chunks,
                        1 if stored.complete else 0,
                        stored.updated_at,
                    ),
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return stored

    def chunk_manifest(
        self,
        *,
        kb_ref: str,
        document_key: str,
        source_digest: str,
        chunker_version: int,
    ) -> ChunkManifest | None:
        scope = str(self._root.resolve())
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM chunk_manifests WHERE owner_scope = ? AND kb_ref = ?"
                " AND document_key = ? AND source_digest = ? AND chunker_version = ?",
                (scope, kb_ref, document_key, source_digest, chunker_version),
            ).fetchone()
        if row is None:
            return None
        return ChunkManifest(
            kb_ref=row["kb_ref"],
            document_key=row["document_key"],
            source_digest=row["source_digest"],
            chunker_version=row["chunker_version"],
            extraction_fingerprint=row["extraction_fingerprint"],
            structure_revision=row["structure_revision"],
            expected_chunks=row["expected_chunks"],
            persisted_chunks=row["persisted_chunks"],
            complete=bool(row["complete"]),
            updated_at=row["updated_at"],
        )

    def count_chunks_by_section(
        self,
        *,
        kb_ref: str,
        document_key: str,
        source_digest: str,
        chunker_version: int,
    ) -> dict[str, int]:
        """Persisted chunk count per section: the retrieval-coverage input."""

        scope = str(self._root.resolve())
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT section_id, COUNT(*) AS total FROM chunks WHERE owner_scope = ?"
                " AND kb_ref = ? AND document_key = ? AND source_digest = ? AND chunker_version = ?"
                " GROUP BY section_id",
                (scope, kb_ref, document_key, source_digest, chunker_version),
            ).fetchall()
        return {row["section_id"]: int(row["total"]) for row in rows}

    @staticmethod
    def _job_from_row(row: sqlite3.Row) -> CourseGenerationJob:
        return CourseGenerationJob.model_validate(json.loads(row["payload_json"]))


__all__ = [
    "CourseConflict",
    "CourseNotFound",
    "CourseStore",
    "CourseStoreError",
    "DB_FILENAME",
]
