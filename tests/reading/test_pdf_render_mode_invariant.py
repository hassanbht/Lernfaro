"""PDF render mode is strict: bytes that will be opened as a PDF must be one.

Phase 3.13. ``ReadingStore.ingest_units(render_mode="pdf", raw_data=...)`` used to store any
bytes and record them as a PDF with a raw view, and the readers of stored originals trusted that
record. These tests pin the contract after the change:

* declaring PDF is checked against the document, never against a name, a MIME label or the mode;
* the check opens the data once, touches no page, and happens before anything is staged;
* the other render modes and the other ingest routes are not made PDF-only;
* an original stored before the check existed (a record that says PDF over HTML, SVG or image
  bytes) is refused at each PDF-specific use, and the stored files are never changed.

Fixtures are synthetic and built in memory; they say nothing about real-world PDFs.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import zipfile

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import reading
from deeptutor.reading import Annotation, ReadingError, ReadingStore, export_material
from deeptutor.reading.extract import verify_pdf_original
from deeptutor.reading.page_render import page_has_render, page_render_record
from deeptutor.reading.store import MANIFEST_NAME, RAW_DIR, content_hash
from deeptutor.services.path_service import PathService

pymupdf = pytest.importorskip("pymupdf")


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


def _pdf(pages: int = 1, tag: str = "a") -> bytes:
    doc = pymupdf.open()
    for number in range(1, pages + 1):
        page = doc.new_page()
        page.insert_textbox(
            pymupdf.Rect(50, 50, 545, 780), f"Body {tag} page {number} text", fontsize=11
        )
    data = doc.tobytes()
    doc.close()
    return data


def _encrypted_pdf() -> bytes:
    doc = pymupdf.open(stream=_pdf(tag="enc"), filetype="pdf")
    data = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    doc.close()
    return data


def _png() -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), False)
    pix.clear_with(200)
    return pix.tobytes("png")


HTML = b"<html><body><h1>Not a PDF</h1><p>Plain page.</p></body></html>"
SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100">'
    b'<rect width="50" height="50"/></svg>'
)
RANDOM = bytes(range(256)) * 4
NOT_PDF_BYTES = {"html": HTML, "svg": SVG, "png": _png()}
# MuPDF cannot open these at all; they fail as unreadable, not as "another format".
UNREADABLE_BYTES = {
    "random": RANDOM,
    "header-only": b"%PDF-1.7\n",
    "header-plus-garbage": b"%PDF-1.4\n" + b"\x00\xff" * 200,
}
MID = "a1" * 8


@pytest.fixture
def reading_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """A real per-user store rooted in a temp DEEPTUTOR_HOME."""
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path))
    PathService.reset_instance()
    yield tmp_path
    PathService.reset_instance()


@pytest.fixture
def store(tmp_path: Path) -> ReadingStore:
    return ReadingStore(root=tmp_path / "materials")


@pytest.fixture
def client(reading_home: Path):
    app = FastAPI()
    app.include_router(reading.router, prefix="/api/reading")
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def opens(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every ``pymupdf.open`` that names data to open (building a blank document is ignored)."""
    calls: list[str] = []
    real_open = pymupdf.open

    def counting(*args, **kwargs):
        if args or kwargs:
            calls.append("stream" if "stream" in kwargs else "path")
        return real_open(*args, **kwargs)

    monkeypatch.setattr(pymupdf, "open", counting)
    return calls


def _tree(root: Path) -> dict[str, str]:
    """Every file under *root* by relative path with its digest; directories are listed too."""
    rows: dict[str, str] = {}
    if not root.exists():
        return rows
    for path in sorted(root.rglob("*")):
        key = path.relative_to(root).as_posix()
        rows[key] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "<dir>"
    return rows


def _legacy_pdf_record(
    store: ReadingStore,
    raw: bytes,
    *,
    material_id: str | None = None,
    raw_name: str = "legacy.pdf",
    pages: int = 2,
) -> str:
    """A record as stored before ingestion checked the type: PDF mode over *raw*.

    Written the way a historical ingest left it (text units, manifest with ``render_mode`` and
    ``has_raw_view`` set, the bytes under ``raw/``), not through the checked entry points.
    """
    mid = material_id or content_hash(raw)
    store.ingest_units(
        mid,
        filename=raw_name,
        units=[f"unit {index}" for index in range(1, pages + 1)],
        unit="page",
        mime="application/pdf",
    )
    manifest_path = store.root / mid / MANIFEST_NAME
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    data.update({"render_mode": "pdf", "has_raw_view": True, "mime": "application/pdf"})
    manifest_path.write_text(json.dumps(data), encoding="utf-8")
    raw_dir = store.root / mid / RAW_DIR
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / raw_name).write_bytes(raw)
    return mid


def _mark(store: ReadingStore, material_id: str) -> None:
    store.save_annotation(
        material_id,
        Annotation(annotation_id="", locator=1, kind="note", note="a note on page one"),
    )


# ---------------------------------------------------------------------------
# A. ingest_units under PDF render mode
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("pages", [1, 3])
def test_a_real_pdf_is_stored_with_a_raw_view(store: ReadingStore, pages: int) -> None:
    data = _pdf(pages)

    manifest = store.ingest_units(
        MID,
        filename="paper.pdf",
        units=[f"page {n}" for n in range(1, pages + 1)],
        unit="page",
        mime="application/pdf",
        render_mode="pdf",
        raw_data=data,
    )

    assert (manifest.render_mode, manifest.has_raw_view, manifest.unit_count) == (
        "pdf",
        True,
        pages,
    )
    assert store.raw_path(MID).read_bytes() == data


@pytest.mark.parametrize("filename", ["paper.html", "paper.bin", "paper.txt", "paper", "PAPER.PDF"])
def test_content_decides_not_the_filename_for_a_real_pdf(
    store: ReadingStore, filename: str
) -> None:
    manifest = store.ingest_units(
        MID,
        filename=filename,
        units=["page 1"],
        unit="page",
        render_mode="pdf",
        raw_data=_pdf(),
    )

    assert manifest.render_mode == "pdf"
    assert manifest.filename == filename
    assert store.raw_path(MID).read_bytes()[:5] == b"%PDF-"


@pytest.mark.parametrize("filename", ["fake.pdf", "fake.html", "fake"])
@pytest.mark.parametrize("kind", sorted(NOT_PDF_BYTES))
def test_non_pdf_bytes_cannot_enter_pdf_mode_under_any_name(
    store: ReadingStore, kind: str, filename: str
) -> None:
    with pytest.raises(ReadingError, match="not a PDF document"):
        store.ingest_units(
            MID,
            filename=filename,
            units=["page 1"],
            unit="page",
            mime="application/pdf",
            render_mode="pdf",
            raw_data=NOT_PDF_BYTES[kind],
        )

    # Nothing was staged, written or recorded.
    assert not store.exists(MID)
    assert not store.root.exists() or list(store.root.iterdir()) == []


@pytest.mark.parametrize("kind", sorted(UNREADABLE_BYTES))
def test_bytes_mupdf_cannot_open_fail_as_unreadable_with_the_cause_kept(
    store: ReadingStore, kind: str
) -> None:
    with pytest.raises(ReadingError, match="failed to read PDF") as caught:
        store.ingest_units(
            MID,
            filename="broken.pdf",
            units=["page 1"],
            unit="page",
            render_mode="pdf",
            raw_data=UNREADABLE_BYTES[kind],
        )

    assert caught.value.__cause__ is not None
    assert not store.exists(MID)


def test_empty_bytes_are_still_refused_before_any_open(
    store: ReadingStore, opens: list[str]
) -> None:
    with pytest.raises(ReadingError, match="require playable source bytes"):
        store.ingest_units(
            MID, filename="empty.pdf", units=["x"], unit="page", render_mode="pdf", raw_data=b""
        )

    assert opens == []


def test_an_encrypted_pdf_keeps_the_classification_ingest_gives_it(
    store: ReadingStore, tmp_path: Path
) -> None:
    data = _encrypted_pdf()
    source = tmp_path / "locked.pdf"
    source.write_bytes(data)
    with pytest.raises(ReadingError) as via_ingest:
        ReadingStore(root=tmp_path / "other").ingest(source)

    with pytest.raises(ReadingError) as via_units:
        store.ingest_units(
            MID, filename="locked.pdf", units=["x"], unit="page", render_mode="pdf", raw_data=data
        )

    assert "encrypted and cannot be read" in str(via_ingest.value)
    assert str(via_units.value) == str(via_ingest.value)
    assert not store.exists(MID)


def test_layouts_the_engine_accepts_are_accepted_too(store: ReadingStore) -> None:
    data = _pdf(2)
    layouts = {
        "junk-before-the-header": b"junk\n" * 20 + data,
        "truncated": data[: len(data) // 2],
    }
    for index, (name, payload) in enumerate(layouts.items()):
        # The engine repairs these, so the boundary does not second-guess it; ``ingest`` of the
        # same bytes under a ``.pdf`` name makes the same call.
        manifest = store.ingest_units(
            f"{index:02d}" * 8,
            filename=f"{name}.pdf",
            units=["x"],
            unit="page",
            render_mode="pdf",
            raw_data=payload,
        )
        assert manifest.render_mode == "pdf", name


def test_the_check_opens_the_data_once_from_memory(store: ReadingStore, opens: list[str]) -> None:
    store.ingest_units(
        MID, filename="a.pdf", units=["x"], unit="page", render_mode="pdf", raw_data=_pdf(3)
    )

    assert opens == ["stream"]


def test_the_check_touches_no_page(store: ReadingStore, monkeypatch: pytest.MonkeyPatch) -> None:
    # A tiny image under a PDF name crashes the interpreter on the first page attribute (3.12), so
    # the verdict is read from the document alone.
    valid = _pdf(2)  # built before the patch: creating a document loads its pages

    def forbidden(self, *args, **kwargs):
        raise AssertionError("a page was loaded while validating the type")

    monkeypatch.setattr(pymupdf.Document, "load_page", forbidden)
    monkeypatch.setattr(pymupdf.Document, "__getitem__", forbidden)

    with pytest.raises(ReadingError, match="not a PDF document"):
        verify_pdf_original(_png(), "tiny.pdf")
    verify_pdf_original(valid, "ok.pdf")


def test_a_refused_replacement_leaves_the_stored_material_untouched(
    store: ReadingStore,
) -> None:
    store.ingest_units(
        MID,
        filename="v1.pdf",
        units=["one"],
        unit="page",
        render_mode="pdf",
        raw_data=_pdf(tag="v1"),
    )
    before = _tree(store.root)

    with pytest.raises(ReadingError, match="not a PDF document"):
        store.ingest_units(
            MID, filename="v2.pdf", units=["two"], unit="page", render_mode="pdf", raw_data=HTML
        )

    assert _tree(store.root) == before
    assert store.manifest(MID).revision == 1


@pytest.mark.parametrize("raw", sorted(NOT_PDF_BYTES))
def test_a_carried_original_is_checked_when_it_is_what_will_be_viewed(
    store: ReadingStore, raw: str
) -> None:
    mid = _legacy_pdf_record(store, NOT_PDF_BYTES[raw])
    before = _tree(store.root)

    with pytest.raises(ReadingError, match="not a PDF document"):
        store.ingest_units(
            mid,
            filename="legacy.pdf",
            units=["better text"],
            unit="page",
            render_mode="pdf",
            carry_source=True,
        )

    assert _tree(store.root) == before


def test_a_carried_real_pdf_is_accepted_and_opened_once(
    store: ReadingStore, opens: list[str]
) -> None:
    store.ingest_units(
        MID, filename="a.pdf", units=["draft"], unit="page", render_mode="pdf", raw_data=_pdf()
    )
    del opens[:]

    manifest = store.ingest_units(
        MID, filename="a.pdf", units=["final"], unit="page", render_mode="pdf", carry_source=True
    )

    assert manifest.revision == 2
    assert opens == ["path"]


# -- the other modes and routes are not made PDF-only ------------------------------------------


def test_text_and_media_modes_keep_accepting_non_pdf_bytes(
    store: ReadingStore, opens: list[str]
) -> None:
    store.ingest_units("b2" * 8, filename="note.md", units=["text only"], unit="section")
    video = store.ingest_units(
        "c3" * 8,
        filename="clip.mp4",
        units=["transcript"],
        unit="segment",
        mime="video/mp4",
        render_mode="video",
        raw_data=HTML,
    )
    audio = store.ingest_units(
        "d4" * 8,
        filename="talk.mp3",
        units=["transcript"],
        unit="segment",
        mime="audio/mpeg",
        render_mode="audio",
        raw_data=SVG,
    )

    assert (video.render_mode, video.has_raw_view) == ("video", False)
    assert (audio.render_mode, audio.has_raw_view) == ("audio", False)
    assert opens == []


def test_pdf_mode_is_not_silently_downgraded_when_validation_fails(store: ReadingStore) -> None:
    with pytest.raises(ReadingError):
        store.ingest_units(
            MID, filename="x.pdf", units=["x"], unit="page", render_mode="pdf", raw_data=HTML
        )

    # No text-mode or other-engine record was left behind in its place.
    assert not store.exists(MID)
    assert store.list_materials() == []


def test_unsupported_modes_and_missing_bytes_keep_their_existing_errors(
    store: ReadingStore,
) -> None:
    with pytest.raises(ReadingError, match="unsupported render mode"):
        store.ingest_units(MID, filename="x", units=["x"], render_mode="docx", raw_data=_pdf())
    with pytest.raises(ReadingError, match="pdf materials require playable source bytes"):
        store.ingest_units(MID, filename="x.pdf", units=["x"], unit="page", render_mode="pdf")


# ---------------------------------------------------------------------------
# B. ingest(): the path that parses local documents
# ---------------------------------------------------------------------------


def _epub(path: Path) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:'
            'container"><rootfiles><rootfile full-path="c.opf" media-type="application/'
            'oebps-package+xml"/></rootfiles></container>',
        )
        archive.writestr(
            "c.opf",
            '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
            '<manifest><item id="one" href="one.xhtml" media-type="application/xhtml+xml"/>'
            '</manifest><spine><itemref idref="one"/></spine></package>',
        )
        archive.writestr(
            "one.xhtml",
            "<html xmlns='http://www.w3.org/1999/xhtml'><body><h1>One</h1><p>Epub text.</p>"
            "</body></html>",
        )
    return path


def _pptx(path: Path) -> Path:
    pptx = pytest.importorskip("pptx")
    from pptx.util import Inches

    deck = pptx.Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1)).text_frame.text = "Slide A"
    deck.save(path)
    return path


@pytest.fixture
def verifier_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Calls of the store's own type check (the extractor's check is a separate, earlier one)."""
    import deeptutor.reading.store as store_module

    calls: list[str] = []
    real = store_module.verify_pdf_original

    def counting(source, name, **kwargs):
        calls.append(name)
        return real(source, name, **kwargs)

    monkeypatch.setattr(store_module, "verify_pdf_original", counting)
    return calls


def test_html_bytes_named_pdf_are_refused_by_ingest(store: ReadingStore, tmp_path: Path) -> None:
    source = tmp_path / "page.pdf"
    source.write_bytes(HTML)

    with pytest.raises(ReadingError, match="not a PDF document"):
        store.ingest(source)

    assert not store.exists(content_hash(HTML))


@pytest.mark.parametrize(
    ("name", "builder", "render_mode", "extractor"),
    [
        ("notes.md", lambda p: p.write_bytes(b"# Title\n\nMarkdown body text.\n"), "text", "text"),
        ("page.html", lambda p: p.write_bytes(HTML), "text", "text"),
        ("book.epub", _epub, "epub", None),
        ("deck.pptx", _pptx, "text", None),
    ],
)
def test_supported_multi_format_routes_never_reach_the_pdf_handler(
    store: ReadingStore,
    tmp_path: Path,
    verifier_calls: list[str],
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    builder,
    render_mode: str,
    extractor: str | None,
) -> None:
    import deeptutor.reading.extract as extract_module

    def no_pdf(source):
        raise AssertionError(f"{source.name} was routed to the PDF extractor")

    monkeypatch.setattr(extract_module, "_extract_pdf", no_pdf)
    source = tmp_path / name
    builder(source)

    manifest = store.ingest(source)

    assert manifest.render_mode == render_mode
    assert manifest.has_raw_view is False
    if extractor:
        assert manifest.extractor == extractor
    assert verifier_calls == []


def test_a_first_pdf_upload_is_validated_by_extraction_alone(
    store: ReadingStore, tmp_path: Path, verifier_calls: list[str]
) -> None:
    source = tmp_path / "paper.pdf"
    source.write_bytes(_pdf(2, tag="first"))

    manifest = store.ingest(source)

    assert manifest.render_mode == "pdf"
    assert verifier_calls == []


def test_a_duplicate_pdf_upload_is_checked_once_and_returns_the_stored_material(
    store: ReadingStore, tmp_path: Path, verifier_calls: list[str], opens: list[str]
) -> None:
    source = tmp_path / "paper.pdf"
    source.write_bytes(_pdf(2, tag="dup"))
    first = store.ingest(source)
    del verifier_calls[:], opens[:]

    again = store.ingest(source)

    assert again == first
    assert verifier_calls == ["paper.pdf"]
    assert opens == ["stream"]


def test_a_duplicate_upload_of_a_legacy_non_pdf_is_refused_without_touching_it(
    store: ReadingStore, tmp_path: Path
) -> None:
    mid = _legacy_pdf_record(store, HTML)
    before = _tree(store.root)
    source = tmp_path / "again.pdf"
    source.write_bytes(HTML)

    with pytest.raises(ReadingError, match="not a PDF document"):
        store.ingest(source)

    assert _tree(store.root) == before
    assert store.manifest(mid).render_mode == "pdf"  # reclassifying it is not this call's job


def test_a_real_pdf_under_a_text_name_follows_the_declared_route(
    store: ReadingStore, tmp_path: Path
) -> None:
    # Documents current behaviour, not an endorsement: ``ingest`` routes by the declared suffix, so
    # PDF bytes named ``.txt`` become a text material and never reach the PDF handler. The
    # inverse mix-up (non-PDF bytes under a PDF name) is the one this phase closes.
    source = tmp_path / "paper.txt"
    source.write_bytes(_pdf(tag="txt"))

    manifest = store.ingest(source)

    assert (manifest.render_mode, manifest.extractor, manifest.has_raw_view) == (
        "text",
        "text",
        False,
    )


# ---------------------------------------------------------------------------
# C. stored originals that predate the check
# ---------------------------------------------------------------------------


def test_a_stored_real_pdf_still_exports_with_and_without_marks(store: ReadingStore) -> None:
    data = _pdf(2, tag="ok")
    mid = _legacy_pdf_record(store, data, raw_name="ok.pdf")

    plain = export_material(store, mid, fmt="pdf")
    _mark(store, mid)
    marked = export_material(store, mid, fmt="pdf")

    assert plain.media_type == marked.media_type == "application/pdf"
    assert plain.data == data
    with pymupdf.open(stream=marked.data, filetype="pdf") as doc:
        assert [a.info.get("content") for a in doc[0].annots()] == ["a note on page one"]


@pytest.mark.parametrize("kind", sorted(NOT_PDF_BYTES))
def test_pdf_export_refuses_a_stored_non_pdf_with_or_without_marks(
    store: ReadingStore, kind: str
) -> None:
    mid = _legacy_pdf_record(store, NOT_PDF_BYTES[kind])
    before = _tree(store.root)

    for fmt in ("pdf", "auto"):
        with pytest.raises(ReadingError, match="not a PDF document"):
            export_material(store, mid, fmt=fmt)

    assert _tree(store.root) == before


@pytest.mark.parametrize("kind", sorted(NOT_PDF_BYTES))
def test_pdf_export_with_marks_refuses_a_stored_non_pdf(store: ReadingStore, kind: str) -> None:
    mid = _legacy_pdf_record(store, NOT_PDF_BYTES[kind])
    _mark(store, mid)
    before = _tree(store.root)

    with pytest.raises(ReadingError, match="not a PDF document"):
        export_material(store, mid, fmt="pdf")

    assert _tree(store.root) == before


def test_markdown_export_of_a_legacy_record_still_works(store: ReadingStore) -> None:
    mid = _legacy_pdf_record(store, HTML)

    result = export_material(store, mid, fmt="markdown")

    assert result.media_type.startswith("text/markdown")
    assert b"legacy" in result.data.lower()


def test_export_checks_the_original_with_a_single_open(
    store: ReadingStore, opens: list[str]
) -> None:
    mid = _legacy_pdf_record(store, _pdf(2, tag="exp"), raw_name="exp.pdf")

    export_material(store, mid, fmt="pdf")
    assert opens == ["stream"]

    _mark(store, mid)
    del opens[:]
    result = export_material(store, mid, fmt="pdf")

    # With marks the one document the export draws on is the one that was checked.
    assert opens == ["path"]
    assert result.data[:5] == b"%PDF-"


@pytest.mark.parametrize("kind", sorted(NOT_PDF_BYTES))
def test_page_render_declines_a_stored_non_pdf_and_leaves_it(reading_home: Path, kind: str) -> None:
    store = ReadingStore()
    mid = _legacy_pdf_record(store, NOT_PDF_BYTES[kind])
    before = _tree(store.root)

    assert page_render_record(mid, 1) is None
    assert page_has_render(mid, 1) is False
    assert _tree(store.root) == before


@pytest.mark.parametrize("kind", sorted(NOT_PDF_BYTES))
def test_refresh_declines_a_stored_non_pdf_without_writing(store: ReadingStore, kind: str) -> None:
    mid = _legacy_pdf_record(store, NOT_PDF_BYTES[kind])
    before = _tree(store.root)

    with pytest.raises(ReadingError, match="not a PDF document"):
        store.refresh_document(mid)

    assert _tree(store.root) == before


# -- the viewer's raw route ---------------------------------------------------------------------


def _raw_url(material_id: str, suffix: str = "raw") -> str:
    return f"/api/reading/materials/{material_id}/{suffix}"


@pytest.mark.parametrize("kind", sorted(NOT_PDF_BYTES))
@pytest.mark.parametrize("suffix", ["raw", "render"])
def test_the_viewer_route_refuses_a_stored_non_pdf_as_a_pdf(
    client: TestClient, reading_home: Path, kind: str, suffix: str
) -> None:
    store = ReadingStore()
    mid = _legacy_pdf_record(store, NOT_PDF_BYTES[kind])
    before = _tree(store.root)

    response = client.get(_raw_url(mid, suffix))

    assert response.status_code == 400
    assert "not a PDF document" in response.json()["detail"]
    assert response.headers.get("content-type", "").startswith("application/json")
    assert _tree(store.root) == before


def test_the_viewer_route_still_serves_a_stored_pdf_with_ranges(
    client: TestClient, reading_home: Path
) -> None:
    store = ReadingStore()
    data = _pdf(3, tag="serve")
    mid = _legacy_pdf_record(store, data, raw_name="serve.pdf")

    full = client.get(_raw_url(mid))
    partial = client.get(_raw_url(mid), headers={"Range": "bytes=0-99"})

    assert full.status_code == 200
    assert full.headers["content-type"] == "application/pdf"
    assert full.content == data
    assert partial.status_code == 206
    assert len(partial.content) == 100


def test_the_viewer_route_serves_a_real_pdf_stored_under_another_name(
    client: TestClient, reading_home: Path
) -> None:
    store = ReadingStore()
    data = _pdf(tag="named")
    mid = _legacy_pdf_record(store, data, raw_name="scan.bin")

    assert client.get(_raw_url(mid)).content == data


def test_the_viewer_route_checks_each_request_and_keeps_no_cache(
    client: TestClient, reading_home: Path, opens: list[str]
) -> None:
    store = ReadingStore()
    mid = _legacy_pdf_record(store, _pdf(tag="cache"), raw_name="cache.pdf")
    del opens[:]

    client.get(_raw_url(mid))
    client.get(_raw_url(mid), headers={"Range": "bytes=0-9"})

    assert opens == ["path", "path"]


def test_text_and_media_materials_are_not_checked_as_pdfs(
    client: TestClient, reading_home: Path, opens: list[str]
) -> None:
    store = ReadingStore()
    store.ingest_units(
        "e5" * 8,
        filename="clip.mp4",
        units=["transcript"],
        unit="segment",
        mime="video/mp4",
        render_mode="video",
        raw_data=HTML,
    )
    store.ingest_units("f6" * 8, filename="note.md", units=["text only"], unit="section")

    video = client.get(_raw_url("e5" * 8))
    text = client.get(_raw_url("f6" * 8))

    assert video.status_code == 200
    assert video.content == HTML
    assert text.status_code == 404
    assert opens == []


# ---------------------------------------------------------------------------
# D. no engine switching
# ---------------------------------------------------------------------------


def test_the_reading_checks_never_consult_the_text_backend_registry(
    store: ReadingStore, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from deeptutor.utils import pdf_text

    def forbidden():
        raise AssertionError("the PDF text backend registry was consulted")

    monkeypatch.setattr(pdf_text, "get_pdf_text_backend", forbidden)

    store.ingest_units(
        MID, filename="a.pdf", units=["x"], unit="page", render_mode="pdf", raw_data=_pdf()
    )
    with pytest.raises(ReadingError):
        store.ingest_units(
            "b7" * 8, filename="b.pdf", units=["x"], unit="page", render_mode="pdf", raw_data=HTML
        )
    export_material(store, MID, fmt="pdf")


def test_the_verifier_accepts_a_path_or_any_bytes_like(tmp_path: Path) -> None:
    source = tmp_path / "x.pdf"
    source.write_bytes(_pdf(2))

    assert verify_pdf_original(source, "x.pdf") is None
    assert verify_pdf_original(source.read_bytes(), "x.pdf") is None
    assert verify_pdf_original(bytearray(source.read_bytes()), "x.pdf") is None
