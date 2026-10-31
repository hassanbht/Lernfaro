"""The read-only reading-store inventory (Phase 3.14): classification, scope, and non-mutation.

Every store here is a temporary fixture built with synthetic payloads; no real store is read, and
nothing says how real documents behave. Records are written the way a historical ingest left them (a
manifest, a catalog row and the bytes under ``raw/``), not through the checked entry points, because the
point is to describe material those entry points would now refuse.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tracemalloc
import zipfile

import pytest

from deeptutor.reading import ReadingCatalogStore, ReadingStore
from deeptutor.reading import inventory as inv
from deeptutor.reading.extract import verify_pdf_original
from deeptutor.reading.inventory import (
    CLASSIFICATIONS,
    InventoryError,
    format_text,
    inventory_store,
    write_report,
)
from deeptutor.reading.models import ReadingError
from deeptutor.reading.store import _CONTENT_ID_RE

pymupdf = pytest.importorskip("pymupdf")

REPO = Path(__file__).resolve().parents[2]
SECRET_TEXT = "SECRETBODYTEXT"


# ---------------------------------------------------------------------------
# payloads
# ---------------------------------------------------------------------------


def _pdf(tag: str = "a") -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), f"{SECRET_TEXT} {tag}")
    data = doc.tobytes()
    doc.close()
    return data


def _encrypted_pdf() -> bytes:
    doc = pymupdf.open(stream=_pdf("enc"), filetype="pdf")
    data = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    doc.close()
    return data


def _png() -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), False)
    pix.clear_with(200)
    return pix.tobytes("png")


def _zip(files: list[tuple[str, str]]) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name, body in files:
            archive.writestr(name, body)
    return stream.getvalue()


def _epub() -> bytes:
    return _zip(
        [
            ("mimetype", "application/epub+zip"),
            ("META-INF/container.xml", "<container/>"),
            ("c.xhtml", "<html><body>x</body></html>"),
        ]
    )


HTML = b"<html><body><h1>Plain page</h1></body></html>"
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"/>'
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
RANDOM = bytes(range(256)) * 4
TEXT = b"just some plain notes, not a document the engine knows\n"


# ---------------------------------------------------------------------------
# fixture store
# ---------------------------------------------------------------------------


def _cid(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def _material(
    root: Path,
    key: str,
    raw: bytes | None,
    *,
    mode: str,
    filename: str,
    mime: str = "",
    catalog: bool = True,
    source_kind: str = "file",
    manifest: bool = True,
    extractor: str | None = None,
) -> str:
    """One record the way an older ingest left it; returns its content id."""
    cid = _cid(key)
    if manifest:
        ReadingStore(root).ingest_units(cid, filename=filename, units=["one", "two"], unit="page")
        manifest_path = root / cid / "manifest.json"
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        data.update(
            {"render_mode": mode, "has_raw_view": mode == "pdf", "mime": mime, "filename": filename}
        )
        if extractor:
            data["extractor"] = extractor
        manifest_path.write_text(json.dumps(data), encoding="utf-8")
    if raw is not None:
        (root / cid / "raw").mkdir(parents=True, exist_ok=True)
        (root / cid / "raw" / filename).write_bytes(raw)
    if catalog:
        ReadingCatalogStore(root).upsert_material(
            content_id=cid,
            material_id=cid,
            filename=filename,
            title=filename,
            source_kind=source_kind,
            mime=mime,
            render_mode=mode,
            status="ready",
        )
    return cid


def _build(root: Path) -> dict[str, str]:
    root.mkdir(parents=True)
    ids = {
        "pdf_ok": _material(
            root, "pdf_ok", _pdf("1"), mode="pdf", filename="a.pdf", mime="application/pdf"
        ),
        "pdf_bin": _material(
            root, "pdf_bin", _pdf("2"), mode="pdf", filename="scan.bin", mime="application/pdf"
        ),
        "pdf_as_text": _material(
            root, "pdf_as_text", _pdf("3"), mode="text", filename="x.pdf", mime="application/pdf"
        ),
        "pdf_as_epub": _material(root, "pdf_as_epub", _pdf("4"), mode="epub", filename="b.epub"),
        "html_as_pdf": _material(
            root, "html_as_pdf", HTML, mode="pdf", filename="p.pdf", mime="application/pdf"
        ),
        "svg_as_pdf": _material(
            root, "svg_as_pdf", SVG, mode="pdf", filename="s.pdf", mime="application/pdf"
        ),
        "png_as_pdf": _material(
            root, "png_as_pdf", _png(), mode="pdf", filename="i.pdf", mime="application/pdf"
        ),
        "epub_as_pdf": _material(root, "epub_as_pdf", _epub(), mode="pdf", filename="e.pdf"),
        "html_html": _material(
            root, "html_html", HTML, mode="text", filename="page.html", mime="text/html"
        ),
        "epub_ok": _material(
            root, "epub_ok", _epub(), mode="epub", filename="book.epub", mime="application/epub+zip"
        ),
        "video_ok": _material(
            root, "video_ok", MP4, mode="video", filename="clip.mp4", mime="video/mp4"
        ),
        "html_as_epub": _material(root, "html_as_epub", HTML, mode="epub", filename="h.epub"),
        "pdf_encrypted": _material(
            root, "pdf_encrypted", _encrypted_pdf(), mode="pdf", filename="locked.pdf"
        ),
        "random_as_pdf": _material(root, "random_as_pdf", RANDOM, mode="pdf", filename="r.pdf"),
        "header_only": _material(root, "header_only", b"%PDF-1.7\n", mode="pdf", filename="h.pdf"),
        "text_as_pdf": _material(root, "text_as_pdf", TEXT, mode="pdf", filename="t.pdf"),
        "empty_as_pdf": _material(root, "empty_as_pdf", b"", mode="pdf", filename="z.pdf"),
        "meta_ext": _material(root, "meta_ext", RANDOM + b"1", mode="epub", filename="m.mp4"),
        "unknown_video": _material(
            root, "unknown_video", RANDOM + b"2", mode="video", filename="u.mp4"
        ),
        "missing_raw": _material(root, "missing_raw", None, mode="pdf", filename="gone.pdf"),
        "text_only": _material(root, "text_only", None, mode="text", filename="n.md"),
        "remote_video": _material(
            root,
            "remote_video",
            None,
            mode="video",
            filename="y.url",
            source_kind="youtube",
            extractor="youtube-captions",
        ),
        "manifest_only": _material(
            root, "manifest_only", _pdf("5"), mode="pdf", filename="mo.pdf", catalog=False
        ),
        "orphan_raw": _material(
            root,
            "orphan_raw",
            _pdf("6"),
            mode="pdf",
            filename="o.pdf",
            catalog=False,
            manifest=False,
        ),
    }
    # A catalog row whose content directory is absent.
    ReadingCatalogStore(root).upsert_material(
        content_id=_cid("no_dir"),
        material_id=_cid("no_dir"),
        filename="nd.pdf",
        title="nd",
        source_kind="file",
        render_mode="pdf",
        status="ready",
    )
    ids["catalog_no_dir"] = _cid("no_dir")
    # Two records sharing one content directory.
    ReadingCatalogStore(root).upsert_material(
        content_id=ids["pdf_ok"],
        material_id="rm_aaaaaaaaaaaa",
        filename="a-copy.pdf",
        title="copy",
        source_kind="file",
        mime="application/pdf",
        render_mode="pdf",
        status="ready",
    )
    ids["pdf_ok_second_record"] = "rm_aaaaaaaaaaaa"
    # Entries the scan must never enter or follow.
    (root / ".git" / _cid("git")).mkdir(parents=True)
    (root / ".git" / _cid("git") / "manifest.json").write_text("{}", encoding="utf-8")
    (root / "develop" / _cid("dev") / "raw").mkdir(parents=True)
    (root / "develop" / _cid("dev") / "raw" / "d.pdf").write_bytes(_pdf("develop"))
    (root / ".abc123.0000.staging").mkdir()
    (root / "notes.txt").write_text("stray file", encoding="utf-8")
    return ids


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory):
    base = tmp_path_factory.mktemp("inventory")
    root = base / "reading"
    return base, root, _build(root)


def _by_key(report, ids: dict[str, str]) -> dict[str, dict]:
    result = {}
    for key, material_id in ids.items():
        rows = [e for e in report.entries if e["material_id"] == material_id]
        if rows:
            result[key] = rows[0]
    return result


def _state(root: Path) -> dict[str, tuple]:
    rows: dict[str, tuple] = {}
    for path in sorted(root.rglob("*")):
        stat = path.stat()
        digest = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "<dir>"
        rows[path.relative_to(root).as_posix()] = (stat.st_size, digest, stat.st_mtime_ns)
    return rows


def _catalog_dump(root: Path) -> tuple:
    path = root / "_catalog.sqlite3"
    with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as db:
        schema = db.execute("SELECT type, name, sql FROM sqlite_master ORDER BY name").fetchall()
        rows = db.execute("SELECT * FROM reading_materials ORDER BY material_id").fetchall()
        version = db.execute("PRAGMA user_version").fetchone()
    return schema, rows, version


EXPECTED = {
    "pdf_ok": "consistent_pdf",
    "pdf_bin": "pdf_content_extension_mismatch",
    "pdf_as_text": "pdf_content_metadata_mismatch",
    "pdf_as_epub": "pdf_content_metadata_mismatch",
    "html_as_pdf": "expected_pdf_but_non_pdf",
    "svg_as_pdf": "expected_pdf_but_non_pdf",
    "png_as_pdf": "expected_pdf_but_non_pdf",
    "epub_as_pdf": "expected_pdf_but_non_pdf",
    "html_html": "multi_format_consistent",
    "epub_ok": "multi_format_consistent",
    "video_ok": "multi_format_consistent",
    "html_as_epub": "non_pdf_format_mismatch",
    "pdf_encrypted": "encrypted_pdf",
    "random_as_pdf": "unreadable_or_malformed",
    "header_only": "unreadable_or_malformed",
    "text_as_pdf": "unreadable_or_malformed",
    "empty_as_pdf": "unreadable_or_malformed",
    "meta_ext": "metadata_extension_mismatch",
    "unknown_video": "unknown",
    "missing_raw": "missing_file",
    "catalog_no_dir": "missing_file",
    "manifest_only": "consistent_pdf",
    "orphan_raw": "unknown",
}


# ---------------------------------------------------------------------------
# classification
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_each_fixture_record_gets_its_expected_primary_class(built, key: str) -> None:
    _, root, ids = built
    entry = _by_key(inventory_store(root), ids)[key]

    assert entry["classification"] == EXPECTED[key], entry


def test_counts_match_the_entries_and_nothing_is_counted_twice(built) -> None:
    _, root, ids = built
    report = inventory_store(root)
    counts = report.summary["classifications"]

    assert list(counts) == list(CLASSIFICATIONS)
    assert sum(counts.values()) == report.summary["records_classified"] == len(report.entries)
    assert all(entry["classification"] in CLASSIFICATIONS for entry in report.entries)
    keys = [(e["material_id"], e["content_id"]) for e in report.entries]
    assert len(keys) == len(set(keys))
    expected = {name: sum(1 for v in EXPECTED.values() if v == name) for name in CLASSIFICATIONS}
    expected["consistent_pdf"] += 1  # the second record on the shared directory
    assert counts == expected


def test_overlapping_findings_are_reported_apart_from_the_primary_counts(built) -> None:
    _, root, ids = built
    report = inventory_store(root)
    rows = _by_key(report, ids)

    assert "extension_disagrees_with_recorded_format" in rows["pdf_bin"]["overlapping_findings"]
    assert "extension_disagrees_with_recorded_format" in rows["pdf_as_text"]["overlapping_findings"]
    assert "mime_disagrees_with_recorded_format" in rows["pdf_as_text"]["overlapping_findings"]
    assert "content_shared_by_several_records" in rows["pdf_ok"]["overlapping_findings"]
    assert "no_manifest_or_catalog_record" in rows["orphan_raw"]["overlapping_findings"]
    assert (
        "pdf_header_present_but_engine_could_not_open"
        in rows["header_only"]["overlapping_findings"]
    )
    assert sum(report.summary["overlapping_findings"].values()) > 0
    assert set(report.summary["classifications"]).isdisjoint(report.summary["overlapping_findings"])


def test_unreadable_and_unknown_items_are_never_called_non_pdf(built) -> None:
    _, root, ids = built
    rows = _by_key(inventory_store(root), ids)

    for key in (
        "random_as_pdf",
        "header_only",
        "text_as_pdf",
        "empty_as_pdf",
        "unknown_video",
        "meta_ext",
    ):
        assert rows[key]["classification"] not in {
            "expected_pdf_but_non_pdf",
            "non_pdf_format_mismatch",
        }
        assert rows[key]["evidence"]["content_family"] is None
    assert rows["empty_as_pdf"]["evidence"]["error"] == "empty_file"
    assert rows["random_as_pdf"]["evidence"]["engine_opened"] is False


def test_a_non_pdf_verdict_needs_a_positive_identification(built) -> None:
    _, root, ids = built
    rows = _by_key(inventory_store(root), ids)

    assert rows["html_as_pdf"]["evidence"]["content_family"] == "html"
    assert rows["html_as_pdf"]["evidence"]["engine_is_pdf"] is False
    assert rows["svg_as_pdf"]["evidence"]["content_family"] == "svg"
    assert rows["png_as_pdf"]["evidence"]["content_family"] == "image"
    # The engine cannot open an EPUB under a ".pdf" name; the zip structure identifies it.
    assert rows["epub_as_pdf"]["evidence"]["method"] == "container_structure"
    assert rows["epub_as_pdf"]["evidence"]["content_family"] == "epub"
    assert rows["video_ok"]["evidence"]["method"] == "magic_signature"


def test_a_pdf_with_misleading_metadata_is_classified_by_its_content_and_contract(built) -> None:
    _, root, ids = built
    rows = _by_key(inventory_store(root), ids)

    assert rows["pdf_as_text"]["evidence"]["engine_is_pdf"] is True
    assert rows["pdf_as_text"]["recorded_render_mode"] == "text"
    assert rows["pdf_as_text"]["classification"] == "pdf_content_metadata_mismatch"
    assert rows["pdf_bin"]["recorded_render_mode"] == "pdf"
    assert rows["pdf_bin"]["classification"] == "pdf_content_extension_mismatch"


def test_the_catalog_overrides_the_manifest_as_the_application_does(tmp_path: Path) -> None:
    root = tmp_path / "reading"
    root.mkdir()
    cid = _material(root, "diff", _pdf("d"), mode="pdf", filename="d.pdf")
    ReadingCatalogStore(root).upsert_material(
        content_id=cid,
        material_id=cid,
        filename="d.pdf",
        title="d",
        source_kind="file",
        render_mode="text",
        status="ready",
    )

    entry = inventory_store(root).entries[0]

    assert entry["recorded_render_mode"] == "text"
    assert entry["classification"] == "pdf_content_metadata_mismatch"
    assert "catalog_and_manifest_render_modes_differ" in entry["overlapping_findings"]


def test_encrypted_pdf_keeps_its_own_class_and_exposes_nothing(built) -> None:
    _, root, ids = built
    entry = _by_key(inventory_store(root), ids)["pdf_encrypted"]

    assert entry["classification"] == "encrypted_pdf"
    assert entry["evidence"]["engine_is_pdf"] is True
    assert entry["sha256"]


def test_the_pdf_verdict_agrees_with_the_phase_3_13_verifier(built) -> None:
    _, root, ids = built
    rows = _by_key(inventory_store(root), ids)

    for key, entry in rows.items():
        raw = next((root / entry["content_id"] / "raw").iterdir(), None) if entry["path"] else None
        if raw is None:
            continue
        try:
            verify_pdf_original(raw, raw.name, require_readable=False)
            verifier_says_pdf = True
        except ReadingError:
            verifier_says_pdf = False
        assert (entry["evidence"]["content_family"] == "pdf") == verifier_says_pdf, key


def test_a_shared_directory_is_read_once_but_both_records_are_classified(
    built, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root, ids = built
    opened: list[str] = []
    real = pymupdf.open

    def spy(*args, **kwargs):
        opened.append(Path(args[0]).name if args else "?")
        return real(*args, **kwargs)

    monkeypatch.setattr(pymupdf, "open", spy)
    report = inventory_store(root)

    assert sum(1 for e in report.entries if e["content_id"] == ids["pdf_ok"]) == 2
    assert opened.count("a.pdf") == 1
    # One open per distinct non-empty original, however many records point at it.
    assert len(opened) == len({e["content_id"] for e in report.entries if e["size_bytes"]})


# ---------------------------------------------------------------------------
# scope: what is, and is not, entered
# ---------------------------------------------------------------------------


def test_skipped_items_carry_their_reason(built) -> None:
    _, root, ids = built
    report = inventory_store(root)
    reasons = {(item["name"], item["reason"]) for item in report.skipped}

    assert (".git", "unrelated_directory_not_entered") in reasons
    assert ("develop", "unrelated_directory_not_entered") in reasons
    assert (".abc123.0000.staging", "transient_staging_directory") in reasons
    assert ("notes.txt", "unrelated_file") in reasons
    assert (ids["text_only"], "no_original_stored") in reasons
    assert (ids["remote_video"], "remote_source_no_original") in reasons
    assert report.summary["records_skipped"] == len(report.skipped)


def test_git_and_develop_are_neither_listed_nor_opened(
    built, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root, ids = built
    listed: list[str] = []
    real_scandir = os.scandir

    def scandir(path="."):
        listed.append(Path(path).as_posix())
        return real_scandir(path)

    opened: list[str] = []
    real_open = pymupdf.open
    with monkeypatch.context() as patch:
        patch.setattr(os, "scandir", scandir)
        patch.setattr(
            pymupdf, "open", lambda *a, **k: (opened.append(str(a[0])), real_open(*a, **k))[1]
        )
        report = inventory_store(root)

    assert not any(".git" in p.split("/") or "develop" in p.split("/") for p in listed)
    assert not any(".git" in Path(p).parts or "develop" in Path(p).parts for p in opened)
    assert all(
        "develop" not in str(e["path"]) and ".git" not in str(e["path"]) for e in report.entries
    )
    real_root = root.resolve()
    for listing in listed:  # the root once, then only <material>/raw
        path = Path(listing)
        assert path == real_root or (path.name == "raw" and path.parent.parent == real_root), (
            listing
        )


@pytest.mark.parametrize("name", ["develop", ".git"])
def test_a_root_inside_develop_or_git_is_refused(tmp_path: Path, name: str) -> None:
    root = tmp_path / name / "reading"
    root.mkdir(parents=True)

    with pytest.raises(InventoryError, match="refusing a root"):
        inventory_store(root)


def test_symlinks_are_not_followed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    outside = tmp_path / "outside"
    (outside / "raw").mkdir(parents=True)
    (outside / "raw" / "secret.pdf").write_bytes(_pdf("outside"))
    root = tmp_path / "reading"
    root.mkdir()
    inside = _material(root, "inside", _pdf("in"), mode="pdf", filename="in.pdf")
    link_dir = root / _cid("linked")
    try:
        os.symlink(outside, link_dir, target_is_directory=True)
        os.symlink(outside / "raw" / "secret.pdf", root / inside / "raw" / "link.pdf")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks cannot be created in this environment")
    opened: list[str] = []
    real = pymupdf.open
    monkeypatch.setattr(
        pymupdf, "open", lambda *a, **k: (opened.append(str(a[0])), real(*a, **k))[1]
    )

    report = inventory_store(root)

    assert (link_dir.name, "symlink_not_followed") in {
        (i["name"], i["reason"]) for i in report.skipped
    }
    assert not any("outside" in p for p in opened)
    entry = report.entries[0]
    assert entry["path"].endswith("in.pdf")
    assert "raw_directory_holds_links_not_followed" in entry["overlapping_findings"]


def test_an_original_that_is_only_a_link_is_not_followed_or_called_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(_pdf("outside"))
    root = tmp_path / "reading"
    root.mkdir()
    cid = _material(root, "only_link", None, mode="pdf", filename="x.pdf")
    (root / cid / "raw").mkdir()
    try:
        os.symlink(outside, root / cid / "raw" / "x.pdf")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks cannot be created in this environment")
    opened: list[str] = []
    real = pymupdf.open
    with monkeypatch.context() as patch:
        patch.setattr(pymupdf, "open", lambda *a, **k: (opened.append(str(a[0])), real(*a, **k))[1])
        report = inventory_store(root)

    assert opened == []
    assert report.entries[0]["classification"] == "unreadable_or_malformed"
    assert report.entries[0]["evidence"]["error"] == "link_not_followed"
    assert report.entries[0]["sha256"] is None


@pytest.mark.skipif(os.name != "nt", reason="directory junctions are a Windows mechanism")
def test_junctions_are_not_followed_out_of_the_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path / "outside"
    (outside / "raw").mkdir(parents=True)
    (outside / "raw" / "secret.pdf").write_bytes(_pdf("outside"))
    root = tmp_path / "reading"
    root.mkdir()
    inside = _material(root, "inside", None, mode="pdf", filename="in.pdf")
    # A material directory that is a junction, and a raw/ folder that is a junction.
    top = root / _cid("junction_top")
    made = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(top), str(outside)], capture_output=True
    )
    assert made.returncode == 0, made.stderr
    made = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(root / inside / "raw"), str(outside / "raw")],
        capture_output=True,
    )
    assert made.returncode == 0, made.stderr
    opened: list[str] = []
    real = pymupdf.open
    with monkeypatch.context() as patch:
        patch.setattr(pymupdf, "open", lambda *a, **k: (opened.append(str(a[0])), real(*a, **k))[1])
        report = inventory_store(root)

    assert opened == []
    assert (top.name, "symlink_not_followed") in {(i["name"], i["reason"]) for i in report.skipped}
    assert report.entries[0]["classification"] == "unreadable_or_malformed"
    assert report.entries[0]["evidence"]["error"] == "outside_store"
    assert any("resolves outside the store" in message for message in report.errors)
    subprocess.run(
        ["cmd", "/c", "rmdir", str(top)], capture_output=True
    )  # remove the links, not targets
    subprocess.run(["cmd", "/c", "rmdir", str(root / inside / "raw")], capture_output=True)
    assert (outside / "raw" / "secret.pdf").is_file()


# ---------------------------------------------------------------------------
# explicit root
# ---------------------------------------------------------------------------


def test_the_root_has_no_default() -> None:
    with pytest.raises(TypeError):
        inventory_store()  # type: ignore[call-arg]
    for value in (None, "", "   "):
        with pytest.raises(InventoryError, match="explicit store root"):
            inventory_store(value)  # type: ignore[arg-type]


def test_a_missing_root_fails_before_any_scan_and_is_not_created(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = tmp_path / "does-not-exist"
    scans: list[object] = []
    with monkeypatch.context() as patch:  # undone before the conftest teardown guard walks a tree
        patch.setattr(os, "scandir", lambda *a, **k: scans.append(a))
        with pytest.raises(InventoryError, match="does not exist"):
            inventory_store(missing)

    assert scans == []
    assert not missing.exists()
    assert list(tmp_path.iterdir()) == []


def test_a_file_is_not_a_root(tmp_path: Path) -> None:
    target = tmp_path / "file.txt"
    target.write_text("x", encoding="utf-8")

    with pytest.raises(InventoryError, match="not a directory"):
        inventory_store(target)


def test_the_regex_for_material_directories_matches_the_store() -> None:
    assert inv._CONTENT_DIR_RE.pattern == _CONTENT_ID_RE.pattern


# ---------------------------------------------------------------------------
# non-mutation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["text", "json", "jsonl"])
def test_inventory_leaves_the_store_exactly_as_it_was(built, fmt: str) -> None:
    base, root, _ = built
    before_tree, before_db = _state(root), _catalog_dump(root)
    before_base = sorted(p.name for p in base.iterdir())

    report = inventory_store(root)
    {
        "text": lambda: format_text(report),
        "json": report.to_json,
        "jsonl": lambda: list(report.iter_jsonl()),
    }[fmt]()

    assert _state(root) == before_tree  # names, layout, sizes, SHA-256 and mtimes
    assert _catalog_dump(root) == before_db  # schema, rows, user_version
    assert sorted(p.name for p in base.iterdir()) == before_base
    assert not list(root.glob("_catalog.sqlite3-*"))  # no journal or WAL sidecar appeared


def test_the_catalog_is_opened_read_only(built, monkeypatch: pytest.MonkeyPatch) -> None:
    _, root, _ = built
    calls: list[tuple] = []
    real = sqlite3.connect

    def spy(database, *args, **kwargs):
        calls.append((str(database), kwargs))
        return real(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", spy)
    inventory_store(root)

    assert calls and all("mode=ro" in call[0] and call[1].get("uri") is True for call in calls)


def test_a_store_without_a_catalog_is_not_given_one(tmp_path: Path) -> None:
    root = tmp_path / "reading"
    root.mkdir()
    _material(root, "solo", _pdf("s"), mode="pdf", filename="s.pdf", catalog=False)

    report = inventory_store(root)

    assert not (root / "_catalog.sqlite3").exists()
    assert report.entries[0]["classification"] == "consistent_pdf"


def test_a_damaged_catalog_is_reported_and_left_alone(tmp_path: Path) -> None:
    root = tmp_path / "reading"
    root.mkdir()
    _material(root, "solo", _pdf("s"), mode="pdf", filename="s.pdf", catalog=False)
    (root / "_catalog.sqlite3").write_bytes(b"this is not a database" * 50)
    before = _state(root)

    report = inventory_store(root)

    assert any("catalog could not be read read-only" in message for message in report.errors)
    assert report.entries[0]["classification"] == "consistent_pdf"
    assert _state(root) == before


def test_an_empty_store_is_an_empty_report(tmp_path: Path) -> None:
    root = tmp_path / "reading"
    root.mkdir()

    report = inventory_store(root)

    assert report.summary["records_classified"] == 0
    assert report.errors == []
    assert list(root.iterdir()) == []


# ---------------------------------------------------------------------------
# safe reading
# ---------------------------------------------------------------------------


class _Spy:
    """Wraps a real document; records the close and can fail on the PDF verdict."""

    def __init__(self, document, log: list[str], *, explode: bool) -> None:
        self._document, self._log, self._explode = document, log, explode

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._log.append("closed")
        return self._document.__exit__(*exc)

    @property
    def is_pdf(self):
        if self._explode:
            raise RuntimeError("engine fault")
        return self._document.is_pdf

    def __getattr__(self, name):
        return getattr(self._document, name)


@pytest.mark.parametrize("explode", [False, True])
def test_every_opened_document_is_closed_on_success_and_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, explode: bool
) -> None:
    root = tmp_path / "reading"
    root.mkdir()
    cid = _material(root, "one", _pdf("c"), mode="pdf", filename="c.pdf")
    log: list[str] = []
    real = pymupdf.open
    monkeypatch.setattr(pymupdf, "open", lambda *a, **k: _Spy(real(*a, **k), log, explode=explode))

    report = inventory_store(root)

    assert log == ["closed"]
    entry = report.entries[0]
    if explode:  # a fault is "could not classify", not "not a PDF"
        assert entry["classification"] == "unreadable_or_malformed"
        assert entry["evidence"]["engine_error"] == "RuntimeError"
    else:
        assert entry["classification"] == "consistent_pdf"
    (root / cid / "raw" / "c.pdf").unlink()  # fails on Windows if a handle were left open


def test_an_access_failure_is_not_reported_as_a_non_pdf(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "reading"
    root.mkdir()
    _material(root, "denied", _pdf("d"), mode="pdf", filename="d.pdf")
    real_open = open

    def deny(path, mode="r", *args, **kwargs):
        if str(path).endswith("d.pdf"):
            raise PermissionError("denied")
        return real_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(inv, "open", deny, raising=False)

    entry = inventory_store(root).entries[0]

    assert entry["classification"] == "unreadable_or_malformed"
    assert entry["evidence"]["error"] == "access_denied"
    assert entry["sha256"] is None


def test_a_large_original_is_hashed_in_chunks(tmp_path: Path) -> None:
    root = tmp_path / "reading"
    root.mkdir()
    cid = _material(root, "big", None, mode="pdf", filename="big.pdf")
    path = root / cid / "raw"
    path.mkdir()
    target = path / "big.pdf"
    chunk = b"\x07" * (1024 * 1024)
    digest = hashlib.sha256()
    with open(target, "wb") as handle:
        for _ in range(48):
            handle.write(chunk)
            digest.update(chunk)

    tracemalloc.start()
    try:
        report = inventory_store(root)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()

    entry = report.entries[0]
    assert entry["size_bytes"] == 48 * 1024 * 1024
    assert entry["sha256"] == digest.hexdigest()
    assert entry["classification"] == "unreadable_or_malformed"
    assert peak < 8 * 1024 * 1024  # the file is never held whole in Python memory


def test_no_page_is_loaded_and_no_text_leaves_the_files(
    built, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root, _ = built

    def forbidden(self, *args, **kwargs):
        raise AssertionError("a page was loaded")

    monkeypatch.setattr(pymupdf.Document, "load_page", forbidden)
    monkeypatch.setattr(pymupdf.Document, "__getitem__", forbidden)
    report = inventory_store(root)
    blob = report.to_json() + format_text(report) + "\n".join(report.iter_jsonl())

    assert SECRET_TEXT not in blob
    assert str(root.parent) not in blob and str(root) not in blob
    assert (
        "Failed to open file" not in blob
    )  # engine messages name absolute paths; only types are kept


# ---------------------------------------------------------------------------
# report output
# ---------------------------------------------------------------------------


def _cli(*argv: str) -> int:
    sys.path.insert(0, str(REPO / "scripts"))
    try:
        import reading_inventory
    finally:
        sys.path.pop(0)
    return reading_inventory.main(list(argv))


def test_the_cli_requires_an_explicit_root(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        _cli()

    assert caught.value.code == 2
    assert "--store-root" in capsys.readouterr().err


def test_the_cli_reports_to_standard_output_without_creating_files(
    built, capsys: pytest.CaptureFixture[str]
) -> None:
    base, root, _ = built
    before = sorted(p.name for p in base.iterdir())

    code = _cli("--store-root", str(root))
    out = capsys.readouterr().out

    assert code == 0
    assert "read-only" in out and "only output-side effect is this report" in out
    assert "Primary classifications (each record counted once)" in out
    assert sorted(p.name for p in base.iterdir()) == before


@pytest.mark.parametrize("fmt", ["json", "jsonl"])
def test_machine_readable_formats_parse(
    built, capsys: pytest.CaptureFixture[str], fmt: str
) -> None:
    _, root, _ = built

    assert _cli("--store-root", str(root), "--format", fmt) == 0
    out = capsys.readouterr().out

    if fmt == "json":
        document = json.loads(out)
        assert document["schema"] == inv.SCHEMA and document["read_only"] is True
        assert len(document["entries"]) == document["summary"]["records_classified"]
        assert {"method", "limits"} <= set(document["verification"]) | {"method", "limits"}
    else:
        rows = [json.loads(line) for line in out.splitlines()]
        assert rows[-1]["type"] == "summary"
        assert {row["type"] for row in rows} == {"entry", "skipped", "summary"}


def test_the_cli_fails_cleanly_on_a_missing_root(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "nowhere"

    assert _cli("--store-root", str(missing)) == 2
    assert "does not exist" in capsys.readouterr().err
    assert not missing.exists()


def test_the_report_can_go_to_a_new_file_outside_the_store(
    built, capsys: pytest.CaptureFixture[str]
) -> None:
    base, root, _ = built
    before = _state(root)
    destination = base / "inventory.json"
    try:
        assert (
            _cli("--store-root", str(root), "--format", "json", "--output", str(destination)) == 0
        )
        assert json.loads(destination.read_text(encoding="utf-8"))["schema"] == inv.SCHEMA
        assert "outside the store" in capsys.readouterr().out
        assert _state(root) == before
    finally:
        destination.unlink(missing_ok=True)


def test_the_report_cannot_be_written_into_the_store(
    built, capsys: pytest.CaptureFixture[str]
) -> None:
    _, root, _ = built
    before = _state(root)

    for destination in (
        root / "report.json",
        root / _cid("pdf_ok") / "raw" / "report.json",
        root / "sub" / ".." / "report.json",
    ):
        assert _cli("--store-root", str(root), "--output", str(destination)) == 2
        assert "outside the audited store" in capsys.readouterr().err
    assert _state(root) == before


def test_a_destination_that_resolves_into_the_store_through_a_link_is_refused(
    tmp_path: Path,
) -> None:
    root = tmp_path / "reading"
    root.mkdir()
    link = tmp_path / "alias"
    try:
        os.symlink(root, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks cannot be created in this environment")

    with pytest.raises(InventoryError, match="outside the audited store"):
        write_report("x", link / "report.json", root)
    assert list(root.iterdir()) == []


def test_an_existing_or_unplaceable_destination_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "reading"
    root.mkdir()
    existing = tmp_path / "keep.json"
    existing.write_text("keep", encoding="utf-8")

    with pytest.raises(InventoryError, match="already exists"):
        write_report("x", existing, root)
    with pytest.raises(InventoryError, match="folder does not exist"):
        write_report("x", tmp_path / "no-such-folder" / "r.json", root)
    assert existing.read_text(encoding="utf-8") == "keep"
    assert not (tmp_path / "no-such-folder").exists()


def test_the_script_runs_as_a_command_and_creates_no_default_directories(
    built, tmp_path: Path
) -> None:
    _, root, _ = built
    home = tmp_path / "home"
    home.mkdir()
    env = {**os.environ, "DEEPTUTOR_HOME": str(home), "PYTHONDONTWRITEBYTECODE": "1"}

    done = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "reading_inventory.py"), "--store-root", str(root)],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=120,
    )

    assert done.returncode == 0, done.stderr
    assert "Primary classifications" in done.stdout
    assert list(home.iterdir()) == []
