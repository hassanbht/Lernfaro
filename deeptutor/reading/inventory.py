"""Read-only inventory of a reading store: do the recorded format, the file name and the bytes agree?

Phase 3.14. Phase 3.13 made every PDF-specific use of a stored original check that the bytes are a
PDF. Originals stored before that check may disagree with their record, and nothing records which. This
module classifies them **without changing anything**, so the owner can see the size of the problem before
deciding on any remediation (none is done or offered here).

Access model, deliberately not the application services:

* The caller names the store root. There is no default, no discovery and no walk above it.
* ``ReadingStore`` and ``ReadingCatalogStore`` are not used: the catalog constructor creates the
  directory, creates tables and runs migrations. The catalog file is opened with SQLite's
  ``mode=ro`` and ``query_only``; only the columns needed for classification are selected.
* Only the immediate children of the root that look like a material directory are entered, and inside
  one only ``manifest.json`` and ``raw/``. Symlinks are never followed, ``.git``, ``develop`` and every
  other directory are never entered, and a root that is or sits inside either is refused.
* Each original is read once to hash it (streamed, one chunk in memory) and opened once with the
  engine the reading layer uses (PyMuPDF, the verdict of ``Document.is_pdf``). No page is loaded and no
  text is extracted. Nothing is cached across runs; the per-run table is dropped on return.

A "non-PDF" verdict is only given for content positively identified as something else. A file the
engine cannot open is reported as unreadable, never as a non-PDF. The report names the method and its
limits (see :data:`VERIFICATION`).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from typing import Any, Iterator
import zipfile

SCHEMA = "reading-store-inventory/1"
CATALOG_NAME = "_catalog.sqlite3"
MANIFEST_NAME = "manifest.json"
RAW_DIR = "raw"
HASH_CHUNK = 1024 * 1024
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
HEADER_BYTES = 512

# Mirrors ``deeptutor.reading.store._CONTENT_ID_RE`` (a test keeps the two equal).
_CONTENT_DIR_RE = re.compile(r"^[0-9a-f]{8,64}$")
_RENDER_MODES = ("text", "pdf", "epub", "video", "audio")
_REFUSED_ROOT_PARTS = frozenset({".git", "develop"})
_CATALOG_COLUMNS = ("material_id", "content_id", "filename", "mime", "render_mode", "source_kind")

#: Primary classifications. Every record that is classified gets exactly one.
CONSISTENT_PDF = "consistent_pdf"
EXPECTED_PDF_BUT_NON_PDF = "expected_pdf_but_non_pdf"
PDF_CONTENT_METADATA_MISMATCH = "pdf_content_metadata_mismatch"
PDF_CONTENT_EXTENSION_MISMATCH = "pdf_content_extension_mismatch"
METADATA_EXTENSION_MISMATCH = "metadata_extension_mismatch"
ENCRYPTED_PDF = "encrypted_pdf"
UNREADABLE_OR_MALFORMED = "unreadable_or_malformed"
MISSING_FILE = "missing_file"
UNKNOWN = "unknown"
MULTI_FORMAT_CONSISTENT = "multi_format_consistent"
#: Added to the proposed taxonomy: the bytes are positively another non-PDF format than the record
#: says (an EPUB record over HTML, say). Not a PDF-safety problem, but it must not be called consistent.
NON_PDF_FORMAT_MISMATCH = "non_pdf_format_mismatch"

CLASSIFICATIONS: tuple[str, ...] = (
    CONSISTENT_PDF,
    EXPECTED_PDF_BUT_NON_PDF,
    PDF_CONTENT_METADATA_MISMATCH,
    PDF_CONTENT_EXTENSION_MISMATCH,
    METADATA_EXTENSION_MISMATCH,
    ENCRYPTED_PDF,
    UNREADABLE_OR_MALFORMED,
    MISSING_FILE,
    UNKNOWN,
    MULTI_FORMAT_CONSISTENT,
    NON_PDF_FORMAT_MISMATCH,
)

VERIFICATION = {
    "pdf": (
        "Document.is_pdf of the document PyMuPDF opens from the stored file, the same verdict the reading "
        "engine applies before a PDF-specific use (Phases 3.11-3.13). Not a '%PDF-' prefix test: a repairable "
        "PDF with leading bytes is a PDF, HTML or an image under a '.pdf' name is not."
    ),
    "encrypted": "is_encrypted and a blank password is refused, as in the reading extractor.",
    "other_formats": (
        "A non-PDF verdict needs a positive identification: an engine-opened non-PDF document (HTML, SVG, "
        "image, ...), an EPUB or Office zip structure, or an audio/video container signature. A signature "
        "names a container family, not a decodable stream; audio and video are not told apart."
    ),
    "limits": (
        "A file the engine cannot open and that matches none of those is reported as unreadable (for a PDF "
        "record) or unknown, never as a non-PDF. Nothing is decoded, repaired or text-extracted. Synthetic "
        "tests do not establish how real documents behave."
    ),
}


class InventoryError(Exception):
    """The inventory could not start (bad root, bad destination); nothing was scanned."""


@dataclass(slots=True)
class InventoryReport:
    summary: dict[str, Any]
    entries: list[dict[str, Any]]
    skipped: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "read_only": True,
            "summary": self.summary,
            "verification": VERIFICATION,
            "entries": self.entries,
            "skipped": self.skipped,
            "errors": self.errors,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False, sort_keys=False)

    def iter_jsonl(self) -> Iterator[str]:
        for entry in self.entries:
            yield json.dumps({"type": "entry", **entry}, ensure_ascii=False)
        for item in self.skipped:
            yield json.dumps({"type": "skipped", **item}, ensure_ascii=False)
        yield json.dumps(
            {"type": "summary", "schema": SCHEMA, "summary": self.summary, "errors": self.errors},
            ensure_ascii=False,
        )


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------


def inventory_store(root: Path | str) -> InventoryReport:
    """Classify every material record under *root*. Reads only; raises before scanning on a bad root."""
    base = _validated_root(root)
    try:
        import pymupdf
    except ImportError as exc:  # pragma: no cover - pymupdf is a core dependency
        raise InventoryError("PyMuPDF is required to verify PDF documents") from exc

    errors: list[str] = []
    skipped: list[dict[str, Any]] = []
    content_dirs = _scan_top_level(base, skipped, errors)
    catalog_rows = _read_catalog(base, errors)

    records = _build_records(base, content_dirs, catalog_rows, errors)
    inspected: dict[
        str, dict[str, Any] | None
    ] = {}  # this run only; one read and one open per directory
    entries: list[dict[str, Any]] = []
    for record in records:
        directory = record["content_id"]
        if directory not in inspected:
            inspected[directory] = _inspect_directory(base, directory, pymupdf, errors)
        _classify_into(record, inspected[directory], entries, skipped)
    _mark_duplicates(entries)
    summary = _summarise(
        entries, skipped, errors, distinct_files=sum(1 for v in inspected.values() if v)
    )
    return InventoryReport(summary=summary, entries=entries, skipped=skipped, errors=errors)


def _validated_root(root: Path | str | None) -> Path:
    if root is None or not str(root).strip():
        raise InventoryError("an explicit store root is required; there is no default")
    candidate = Path(root)
    if not candidate.exists():
        raise InventoryError("the store root does not exist (it is not created)")
    if not candidate.is_dir():
        raise InventoryError("the store root is not a directory")
    real = Path(os.path.realpath(candidate))
    if any(part.lower() in _REFUSED_ROOT_PARTS for part in real.parts):
        raise InventoryError("refusing a root that is or lies inside '.git' or 'develop'")
    return real


# ---------------------------------------------------------------------------
# top level, catalog, records
# ---------------------------------------------------------------------------


def _scan_top_level(base: Path, skipped: list[dict[str, Any]], errors: list[str]) -> list[str]:
    found: list[str] = []
    try:
        with os.scandir(base) as scan:
            entries = sorted(scan, key=lambda item: item.name)
    except OSError as exc:
        errors.append(f"cannot list the store root ({type(exc).__name__})")
        return found
    for entry in entries:
        name = entry.name
        if name == CATALOG_NAME or name.startswith(CATALOG_NAME + "-"):
            continue  # the catalog and its sidecar files: read through the read-only connection
        if _is_link(entry):
            skipped.append(_skip(name, "symlink_not_followed"))
        elif not entry.is_dir(follow_symlinks=False):
            skipped.append(_skip(name, "unrelated_file"))
        elif _CONTENT_DIR_RE.fullmatch(name):
            found.append(name)
        elif name.startswith(".") and name.endswith((".staging", ".backup")):
            skipped.append(_skip(name, "transient_staging_directory"))
        else:
            skipped.append(_skip(name, "unrelated_directory_not_entered"))
    return found


def _is_link(entry: os.DirEntry) -> bool:
    if entry.is_symlink():
        return True
    junction = getattr(entry, "is_junction", None)
    return bool(junction and junction())


def _read_catalog(base: Path, errors: list[str]) -> list[dict[str, Any]]:
    path = base / CATALOG_NAME
    if path.is_symlink() or not path.is_file():
        return []
    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=5)
        connection.execute("PRAGMA query_only = ON")
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'reading_materials'"
        ).fetchone()
        if table is None:
            errors.append("the catalog has no reading_materials table; manifests only")
            return []
        present = {row[1] for row in connection.execute("PRAGMA table_info(reading_materials)")}
        wanted = [column for column in _CATALOG_COLUMNS if column in present]
        if "material_id" not in wanted or "content_id" not in wanted:
            errors.append("the catalog lacks material_id/content_id; manifests only")
            return []
        rows = connection.execute(
            f"SELECT {', '.join(wanted)} FROM reading_materials ORDER BY material_id"
        ).fetchall()
        return [dict(zip(wanted, row, strict=True)) for row in rows]
    except sqlite3.Error as exc:
        errors.append(
            f"the catalog could not be read read-only ({type(exc).__name__}); manifests only"
        )
        return []
    finally:
        if connection is not None:
            connection.close()


def _read_manifest(base: Path, directory: str, errors: list[str]) -> dict[str, Any] | None:
    path = base / directory / MANIFEST_NAME
    try:
        if path.is_symlink() or not path.is_file():
            return None
        if path.stat().st_size > MAX_MANIFEST_BYTES:
            errors.append(
                f"{directory}: manifest.json is larger than {MAX_MANIFEST_BYTES} bytes; ignored"
            )
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        errors.append(f"{directory}: manifest.json unreadable ({type(exc).__name__})")
        return None
    return data if isinstance(data, dict) else None


def _build_records(
    base: Path,
    content_dirs: list[str],
    catalog_rows: list[dict[str, Any]],
    errors: list[str],
) -> list[dict[str, Any]]:
    by_content: dict[str, list[dict[str, Any]]] = {}
    for row in catalog_rows:
        content_id = str(row.get("content_id") or "").strip().lower()
        if not _CONTENT_DIR_RE.fullmatch(content_id):
            errors.append("a catalog row has an invalid content_id; it was skipped")
            continue
        by_content.setdefault(content_id, []).append(row)

    manifests = {directory: _read_manifest(base, directory, errors) for directory in content_dirs}
    records: list[dict[str, Any]] = []
    for directory in sorted(set(content_dirs) | set(by_content)):
        manifest = manifests.get(directory)
        rows = by_content.get(directory) or [None]
        for row in rows:
            records.append(_record(directory, manifest, row, shared=len(rows)))
    return records


def _record(
    directory: str,
    manifest: dict[str, Any] | None,
    row: dict[str, Any] | None,
    *,
    shared: int,
) -> dict[str, Any]:
    m = manifest or {}
    r = row or {}
    manifest_mode = _manifest_mode(m) if manifest else None
    catalog_mode = str(r.get("render_mode") or "") or None
    mode = (
        catalog_mode or manifest_mode
    )  # the catalog row wins, exactly as ReadingStore._load_manifest does
    if mode is not None and mode not in _RENDER_MODES:
        mode = None
    extractor = str(m.get("extractor") or "")
    source_kind = str(r.get("source_kind") or "")
    remote = (
        source_kind in {"web", "youtube", "bilibili"}
        or extractor.startswith(("youtube-", "bilibili-"))
        or str(m.get("source_type") or "") == "url_snapshot"
    )
    return {
        "material_id": str(r.get("material_id") or m.get("material_id") or directory),
        "content_id": directory,
        "mode": mode,
        "manifest_mode": manifest_mode,
        "catalog_mode": catalog_mode,
        "mime": str(r.get("mime") or m.get("mime") or "").strip().lower(),
        "extension": _extension(str(r.get("filename") or m.get("filename") or "")),
        "remote": remote,
        "has_record": bool(manifest) or bool(row),
        "shared": shared,
    }


def _manifest_mode(data: dict[str, Any]) -> str:
    """The manifest's mode with ``MaterialManifest.from_dict``'s fallback for a missing or odd value."""
    mode = str(data.get("render_mode") or "")
    if mode not in _RENDER_MODES:
        return "pdf" if data.get("has_raw_view") else "text"
    return mode


# ---------------------------------------------------------------------------
# inspecting one stored original
# ---------------------------------------------------------------------------


def _inspect_directory(
    base: Path, directory: str, pymupdf, errors: list[str]
) -> dict[str, Any] | None:
    """Hash and open the first file under ``raw/``; ``None`` when there is no original to inspect."""
    raw_dir = base / directory / RAW_DIR
    try:
        if raw_dir.is_symlink() or not raw_dir.is_dir():
            return None
        if not _inside(base, raw_dir):  # a junction or mount that leads out of the store
            errors.append(f"{directory}: raw/ resolves outside the store; not entered")
            return {"error": "outside_store", "path": None, "files_in_raw": 0}
        with os.scandir(raw_dir) as scan:
            candidates = sorted(scan, key=lambda item: item.name)
    except OSError as exc:
        errors.append(f"{directory}: raw/ could not be listed ({type(exc).__name__})")
        return {"error": "io_error", "path": None, "files_in_raw": 0}

    files = [
        item for item in candidates if item.is_file(follow_symlinks=False) and not _is_link(item)
    ]
    links = [item for item in candidates if _is_link(item)]
    if not files:
        if links:  # an original that is only a link is not inspected, and is not "missing" either
            errors.append(f"{directory}: raw/ holds only links; they are not followed")
            return {
                "error": "link_not_followed",
                "path": None,
                "files_in_raw": 0,
                "links_in_raw": len(links),
            }
        return None
    chosen = files[0]
    result: dict[str, Any] = {
        "path": f"{directory}/{RAW_DIR}/{_clean(chosen.name)}",
        "files_in_raw": len(files),
        "links_in_raw": len(links),
    }
    result.update(_read_and_open(Path(chosen.path), pymupdf))
    return result


def _read_and_open(path: Path, pymupdf) -> dict[str, Any]:
    out: dict[str, Any] = {}
    digest = hashlib.sha256()
    header = b""
    total = 0
    try:
        with open(path, "rb") as handle:
            while True:
                chunk = handle.read(HASH_CHUNK)
                if not chunk:
                    break
                if not header:
                    header = chunk[:HEADER_BYTES]
                digest.update(chunk)
                total += len(chunk)
    except PermissionError:
        out["error"] = "access_denied"
        return out
    except OSError:
        out["error"] = "io_error"
        return out
    out["size"] = total
    out["sha256"] = digest.hexdigest()
    if total == 0:
        out["error"] = "empty_file"
        return out

    engine: dict[str, Any] = {"opened": False, "is_pdf": None, "format": None, "error": None}
    encrypted = False
    try:
        with pymupdf.open(path) as document:  # one open; closed on success and on failure
            is_pdf = bool(document.is_pdf)
            needs_password = bool(
                is_pdf and document.is_encrypted and not document.authenticate("")
            )
            fmt = (
                None
                if is_pdf
                else _clean(str((document.metadata or {}).get("format") or ""), 40) or None
            )
        # Recorded only after every read succeeded: a fault part-way is "could not classify".
        engine.update(opened=True, is_pdf=is_pdf, format=fmt)
        encrypted = needs_password
    except Exception as exc:  # noqa: BLE001 - any engine failure means "could not classify", not "not a PDF"
        engine["error"] = type(
            exc
        ).__name__  # the message names the absolute path, so it is not kept
    out["engine"] = engine
    out["encrypted"] = encrypted

    signature = _signature(path, header)
    out["signature"] = signature
    out["pdf_header_present"] = b"%PDF-" in header
    if engine["is_pdf"]:
        out["family"], out["method"] = "pdf", "pymupdf_document_open"
    elif engine["opened"]:
        out["family"] = _engine_family(engine["format"])
        out["method"] = "pymupdf_document_open"
    elif signature:
        out["family"], out["method"] = signature["family"], signature["method"]
    else:
        out["family"], out["method"] = None, "none"
    return out


def _engine_family(fmt: str | None) -> str:
    text = (fmt or "").lower()
    if text.startswith(("html", "xhtml")):
        return "html"
    if text.startswith("svg"):
        return "svg"
    if text.startswith("image"):
        return "image"
    if text.startswith("epub"):
        return "epub"
    return "other_engine_document"


def _signature(path: Path, header: bytes) -> dict[str, str] | None:
    """Container identification for files the engine cannot open (zip structure, media signatures)."""
    if header[:4] == b"PK\x03\x04" or header[:4] == b"PK\x05\x06":
        return _zip_signature(path)
    head = header[:16]
    checks = (
        (head[4:8] == b"ftyp", "mp4_family"),
        (head[:4] == b"\x1a\x45\xdf\xa3", "matroska_webm"),
        (head[:4] == b"OggS", "ogg"),
        (head[:4] == b"fLaC", "flac"),
        (head[:4] == b"RIFF" and head[8:12] in {b"WAVE", b"AVI "}, "riff_wave_avi"),
        (
            head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0),
            "mp3",
        ),
    )
    for matched, name in checks:
        if matched:
            return {"family": "av", "method": "magic_signature", "detail": name}
    return None


def _zip_signature(path: Path) -> dict[str, str] | None:
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            epub = False
            if "mimetype" in names:
                with archive.open("mimetype") as entry:
                    epub = entry.read(64).strip() == b"application/epub+zip"
            epub = epub or "META-INF/container.xml" in names
            if epub:
                return {"family": "epub", "method": "container_structure", "detail": "epub"}
            if "[Content_Types].xml" in names and any(
                name.startswith(("ppt/", "word/", "xl/")) for name in names
            ):
                return {"family": "office", "method": "container_structure", "detail": "ooxml"}
            return {"family": "zip_archive", "method": "container_structure", "detail": "zip"}
    except (zipfile.BadZipFile, OSError, RuntimeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# classification
# ---------------------------------------------------------------------------

_EXT_FAMILY = {
    ".pdf": "pdf",
    ".epub": "epub",
    **dict.fromkeys(
        (
            ".mp4",
            ".m4v",
            ".mov",
            ".webm",
            ".mkv",
            ".avi",
            ".mp3",
            ".m4a",
            ".wav",
            ".ogg",
            ".oga",
            ".flac",
            ".aac",
            ".opus",
        ),
        "av",
    ),
}


def _extension(filename: str) -> str:
    return Path(filename.replace("\\", "/")).suffix.lower()[:16]


def _mode_family(mode: str | None) -> str | None:
    return {"pdf": "pdf", "epub": "epub", "video": "av", "audio": "av", "text": "text"}.get(
        mode or ""
    )


def _ext_agrees(mode: str | None, extension: str) -> bool | None:
    family = _mode_family(mode)
    if family is None or not extension:
        return None
    return _EXT_FAMILY.get(extension, "text") == family  # any other extension is "text-like"


def _mime_family(mime: str) -> str | None:
    if not mime or mime == "application/octet-stream":
        return None
    if mime == "application/pdf":
        return "pdf"
    if mime in {"application/epub+zip", "application/epub"}:
        return "epub"
    if mime.startswith(("video/", "audio/")):
        return "av"
    return "text"


def _classify_into(
    record: dict[str, Any],
    evidence: dict[str, Any] | None,
    entries: list[dict[str, Any]],
    skipped: list[dict[str, Any]],
) -> None:
    mode = record["mode"]
    findings: list[str] = []
    if (
        record["manifest_mode"]
        and record["catalog_mode"]
        and record["manifest_mode"] != record["catalog_mode"]
    ):
        findings.append("catalog_and_manifest_render_modes_differ")
    if record["shared"] > 1:
        findings.append("content_shared_by_several_records")

    if evidence is None:
        raw_expected = mode in {"pdf", "epub", "video", "audio"} and not record["remote"]
        if raw_expected:
            entries.append(_entry(record, None, MISSING_FILE, {"method": "none"}, findings))
        else:
            reason = "remote_source_no_original" if record["remote"] else "no_original_stored"
            skipped.append(_skip(record["material_id"], reason, record["content_id"]))
        return

    if evidence.get("files_in_raw", 1) > 1:
        findings.append("raw_directory_holds_several_files")
    if evidence.get("links_in_raw"):
        findings.append("raw_directory_holds_links_not_followed")
    ext_ok = _ext_agrees(mode, record["extension"])
    if ext_ok is False:
        findings.append("extension_disagrees_with_recorded_format")
    mime_family, mode_family = _mime_family(record["mime"]), _mode_family(mode)
    if mime_family and mode_family and mime_family != mode_family:
        findings.append("mime_disagrees_with_recorded_format")
    if not record["has_record"]:
        findings.append("no_manifest_or_catalog_record")

    proof = _evidence(evidence)
    error = evidence.get("error")
    family = evidence.get("family")
    if error:
        proof["error"] = error
        primary = UNREADABLE_OR_MALFORMED
    elif evidence.get("encrypted"):
        primary = ENCRYPTED_PDF
    elif family == "pdf":
        primary = _classify_pdf(record)
    elif family is not None:
        primary = _classify_other(mode, family)
    elif mode == "pdf":
        primary = UNREADABLE_OR_MALFORMED
        proof["error"] = "engine_could_not_open"
        if evidence.get("pdf_header_present"):
            findings.append("pdf_header_present_but_engine_could_not_open")
    elif mode is None:
        primary = UNKNOWN
    elif ext_ok is False:
        primary = METADATA_EXTENSION_MISMATCH
    else:
        primary = UNKNOWN
    entries.append(_entry(record, evidence, primary, proof, findings))


def _classify_pdf(record: dict[str, Any]) -> str:
    if record["mode"] is None:
        return UNKNOWN
    if record["mode"] != "pdf":
        return PDF_CONTENT_METADATA_MISMATCH
    if record["extension"] != ".pdf":
        return PDF_CONTENT_EXTENSION_MISMATCH
    return CONSISTENT_PDF


def _classify_other(mode: str | None, family: str) -> str:
    if mode is None or family == "zip_archive":
        return UNKNOWN
    if mode == "pdf":
        return EXPECTED_PDF_BUT_NON_PDF
    if mode == "text":
        return MULTI_FORMAT_CONSISTENT
    if (mode == "epub" and family == "epub") or (mode in {"video", "audio"} and family == "av"):
        return MULTI_FORMAT_CONSISTENT
    return NON_PDF_FORMAT_MISMATCH


def _evidence(evidence: dict[str, Any]) -> dict[str, Any]:
    engine = evidence.get("engine") or {}
    signature = evidence.get("signature") or {}
    return {
        "method": evidence.get("method", "none"),
        "content_family": evidence.get("family"),
        "engine_opened": engine.get("opened"),
        "engine_is_pdf": engine.get("is_pdf"),
        "engine_format": engine.get("format"),
        "engine_error": engine.get("error"),
        "signature": signature.get("detail"),
    }


def _entry(
    record: dict[str, Any],
    evidence: dict[str, Any] | None,
    primary: str,
    proof: dict[str, Any],
    findings: list[str],
) -> dict[str, Any]:
    evidence = evidence or {}
    return {
        "material_id": _clean(record["material_id"]),
        "content_id": record["content_id"],
        "path": evidence.get("path"),
        "recorded_render_mode": record["mode"],
        "recorded_mime": _clean(record["mime"], 60) or None,
        "extension": record["extension"] or None,
        "size_bytes": evidence.get("size"),
        "sha256": evidence.get("sha256"),
        "classification": primary,
        "evidence": proof,
        "overlapping_findings": findings,
    }


def _mark_duplicates(entries: list[dict[str, Any]]) -> None:
    owners: dict[str, set[str]] = {}
    for entry in entries:
        if entry["sha256"]:
            owners.setdefault(entry["sha256"], set()).add(entry["content_id"])
    for entry in entries:
        if entry["sha256"] and len(owners[entry["sha256"]]) > 1:
            entry["overlapping_findings"].append("identical_bytes_in_several_directories")


def _summarise(
    entries: list[dict[str, Any]],
    skipped: list[dict[str, Any]],
    errors: list[str],
    *,
    distinct_files: int,
) -> dict[str, Any]:
    primary = Counter(entry["classification"] for entry in entries)
    overlapping = Counter(finding for entry in entries for finding in entry["overlapping_findings"])
    reasons = Counter(item["reason"] for item in skipped)
    return {
        "records_classified": len(entries),
        "records_skipped": len(skipped),
        "distinct_original_files_read": distinct_files,
        "classifications": {name: primary.get(name, 0) for name in CLASSIFICATIONS},
        "overlapping_findings": dict(sorted(overlapping.items())),
        "skipped_by_reason": dict(sorted(reasons.items())),
        "inventory_errors": len(errors),
    }


# ---------------------------------------------------------------------------
# text and file output
# ---------------------------------------------------------------------------

_HEADLINES = (
    (CONSISTENT_PDF, "verified PDFs, consistent with their record"),
    (EXPECTED_PDF_BUT_NON_PDF, "recorded as PDF, content positively another format"),
    (PDF_CONTENT_METADATA_MISMATCH, "content is a PDF, recorded format is not"),
    (PDF_CONTENT_EXTENSION_MISMATCH, "content is a PDF, file extension is not .pdf"),
    (
        METADATA_EXTENSION_MISMATCH,
        "recorded format and extension disagree, content not established",
    ),
    (ENCRYPTED_PDF, "encrypted PDFs (password needed)"),
    (UNREADABLE_OR_MALFORMED, "unreadable or malformed (not shown to be non-PDF)"),
    (MISSING_FILE, "original referenced but absent"),
    (UNKNOWN, "unknown (evidence insufficient)"),
    (MULTI_FORMAT_CONSISTENT, "intentional non-PDF materials, consistent"),
    (NON_PDF_FORMAT_MISMATCH, "content is another non-PDF format than recorded"),
)
_CONSISTENT = {CONSISTENT_PDF, MULTI_FORMAT_CONSISTENT}


def format_text(report: InventoryReport, *, root_label: str = "") -> str:
    summary = report.summary
    lines = [
        f"Reading store inventory ({SCHEMA}) - read-only",
        "The only output-side effect is this report; no stored file, record or schema was changed.",
    ]
    if root_label:
        lines.append(f"store root: {root_label}")
    lines += [
        f"records classified: {summary['records_classified']}   skipped: {summary['records_skipped']}"
        f"   original files read: {summary['distinct_original_files_read']}"
        f"   inventory errors: {summary['inventory_errors']}",
        "",
        "Primary classifications (each record counted once):",
    ]
    for name, text in _HEADLINES:
        lines.append(f"  {summary['classifications'][name]:>6}  {name}: {text}")
    if summary["overlapping_findings"]:
        lines += [
            "",
            "Overlapping findings (a record may carry several; not part of the counts above):",
        ]
        lines += [
            f"  {count:>6}  {name}" for name, count in summary["overlapping_findings"].items()
        ]
    if summary["skipped_by_reason"]:
        lines += ["", "Skipped:"]
        lines += [f"  {count:>6}  {name}" for name, count in summary["skipped_by_reason"].items()]
    flagged = [entry for entry in report.entries if entry["classification"] not in _CONSISTENT]
    if flagged:
        lines += [
            "",
            "Records needing attention (id, classification, recorded mode, extension, size, method):",
        ]
        for entry in flagged:
            lines.append(
                "  {id}  {cls}  mode={mode}  ext={ext}  size={size}  via={via}".format(
                    id=entry["material_id"],
                    cls=entry["classification"],
                    mode=entry["recorded_render_mode"],
                    ext=entry["extension"],
                    size=entry["size_bytes"],
                    via=entry["evidence"].get("method"),
                )
            )
    if report.errors:
        lines += ["", "Inventory errors:"] + [f"  {message}" for message in report.errors]
    lines += ["", "Method: " + VERIFICATION["pdf"], "Limits: " + VERIFICATION["limits"]]
    return "\n".join(lines) + "\n"


def write_report(text: str, destination: Path | str, store_root: Path | str) -> Path:
    """Create *destination* (exclusively) with *text*; refuse anything inside the audited store."""
    root = _validated_root(store_root)
    target = Path(destination)
    parent = Path(os.path.realpath(target.parent))
    if not parent.is_dir():
        raise InventoryError("the report destination's folder does not exist (it is not created)")
    final = parent / target.name
    if _inside(root, final) or os.path.normcase(str(final)) == os.path.normcase(str(root)):
        raise InventoryError("the report must be written outside the audited store")
    if target.is_symlink() or final.exists():
        raise InventoryError("the report destination already exists; choose a new file")
    try:
        with open(final, "x", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except OSError as exc:
        raise InventoryError(f"the report could not be written ({type(exc).__name__})") from exc
    return final


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def _inside(base: Path, candidate: Path) -> bool:
    real = os.path.normcase(os.path.realpath(candidate))
    root = os.path.normcase(str(base))
    try:
        return os.path.commonpath([root, real]) == root and real != root
    except ValueError:
        return False


def _skip(name: str, reason: str, content_id: str | None = None) -> dict[str, Any]:
    item = {"name": _clean(name), "reason": reason}
    if content_id and content_id != name:
        item["content_id"] = content_id
    return item


def _clean(value: str, limit: int = 120) -> str:
    return "".join(ch if ch.isprintable() else "?" for ch in value)[:limit]


__all__ = [
    "CLASSIFICATIONS",
    "InventoryError",
    "InventoryReport",
    "SCHEMA",
    "VERIFICATION",
    "format_text",
    "inventory_store",
    "write_report",
]
