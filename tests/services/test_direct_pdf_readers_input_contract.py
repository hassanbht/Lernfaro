"""Phase 3.12: the direct PyMuPDF readers and their input-type contracts.

``pymupdf.open`` (and ``fitz.open(..., filetype="pdf")``) also opens HTML, SVG, FictionBook, zip comic
books and images, exposing them as ``is_pdf == False`` documents.  Phase 3.11 closed that for the shared
text boundary; these tests pin the direct readers that were audited, grouped by what their contract is:

* PDF-only paths refuse a document that is not a PDF, before any PDF-only call, whatever the file name:
  ``source_pages.build_pdf_documents``, ``source_visuals.page_image`` and its figure-reference
  discovery, ``reading.extract`` (PDF branch), ``reading.export`` (annotated PDF), and, as a no-op
  rather than an error, ``reading.page_render`` and the MinerU tiny-scan planner.
* paths whose contract is not PDF-only keep working (the reading text route, MinerU's pass-through).
* paths that already had a guarantee from their call path are pinned, not changed: the Research
  renderer (behind the text boundary) and ``extract_pdf_images`` (best-effort, empty for non-PDF).

Every input is constructed in memory; nothing here says anything about real-world documents.
"""

from __future__ import annotations

import io
from pathlib import Path
import subprocess
import sys
import textwrap
import zipfile

import pytest

pytest.importorskip("llama_index.core")
fitz = pytest.importorskip("fitz")
import pymupdf  # noqa: E402

from deeptutor.reading import ReadingStore  # noqa: E402
from deeptutor.reading.export import export_material  # noqa: E402
from deeptutor.reading.extract import extract_material  # noqa: E402
from deeptutor.reading.models import Annotation, ReadingError, Rect  # noqa: E402
from deeptutor.reading.page_render import page_has_render, page_render_record  # noqa: E402
from deeptutor.services.rag import source_visuals  # noqa: E402
from deeptutor.services.rag.source_pages import SourcePageError, build_pdf_documents  # noqa: E402
from deeptutor.utils import pdf_text  # noqa: E402
from deeptutor.utils.document_images import extract_pdf_images  # noqa: E402
from tests.services.rag.test_sorted_readers_shared_boundary import (  # noqa: E402
    _legacy_build_pdf_documents,
    _parsed,
    _snapshot,
)

_REPO = Path(__file__).resolve().parents[2]
_HTML = (
    b"<html><body><h1>Chapter</h1><p>Figure 1: caption about cells. Not a pdf.</p></body></html>"
)
_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200">'
    + b"".join(
        f'<rect x="{10 * i}" y="{10 * i}" width="8" height="8"/>'.encode() for i in range(12)
    )
    + b"</svg>"
)
_PNG = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 64, 64), False).tobytes("png")


def _zip(*members: tuple[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in members:
            archive.writestr(name, data)
    return buffer.getvalue()


_COMIC = _zip(("1.png", _PNG), ("2.png", _PNG), ("3.png", _PNG))  # opens as a 3-page book


def _pdf(pages: int = 1, label: str = "Figure 1: real pdf") -> bytes:
    doc = fitz.open()
    for n in range(pages):
        doc.new_page().insert_text((72, 100), f"{label} page {n + 1}", fontsize=12)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def _encrypted() -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Secret")
    return doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="u")


def _zero_page() -> bytes:
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [] /Count 0 >>"]
    out = io.BytesIO(b"%PDF-1.4\n")
    out.seek(0, io.SEEK_END)
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return out.getvalue()


# What MuPDF opens as something other than a PDF, each with the pages it exposes.
NON_PDF = {
    "html": (_HTML, 1),
    "svg": (_SVG, 1),
    "png": (_PNG, 1),
    "comic-zip": (_COMIC, 3),
}


@pytest.fixture
def kb(tmp_path: Path) -> Path:
    (tmp_path / "kb" / "raw").mkdir(parents=True)
    return tmp_path / "kb"


def _put(kb: Path, name: str, data: bytes) -> Path:
    path = kb / "raw" / name
    path.write_bytes(data)
    return path


# --------------------------------------------------------------- source_pages.build_pdf_documents


class TestBuildPdfDocuments:
    """PDF-only: it labels pages, counts images and drawings, and feeds a page catalog."""

    @pytest.mark.parametrize("kind", sorted(NON_PDF))
    @pytest.mark.parametrize("filename", ["doc.pdf", "doc.html", "doc.bin"])
    @pytest.mark.parametrize("located", ["none", "some", "all"])
    def test_a_non_pdf_is_refused_before_any_pdf_only_call_whether_zero_some_or_all_pages_are_located(
        self, kb, monkeypatch: pytest.MonkeyPatch, kind, filename, located
    ) -> None:
        data, pages = NON_PDF[kind]
        path = _put(kb, filename, data)
        count = {"none": 0, "some": 1, "all": pages}[located]
        blocks = [{"text": f"Parser {i}", "page_idx": i} for i in range(count)] or None
        requests: list[object] = []
        real = pdf_text.get_pdf_text_backend
        monkeypatch.setattr(pdf_text, "get_pdf_text_backend", lambda: requests.append(1) or real())
        labels: list[object] = []
        real_label = pymupdf.Page.get_label
        monkeypatch.setattr(
            pymupdf.Page, "get_label", lambda self: labels.append(self) or real_label(self)
        )

        with pytest.raises(SourcePageError) as info:
            build_pdf_documents(path, _parsed(blocks, "mineru"), kb)

        assert "not a PDF document" in str(info.value)
        assert isinstance(info.value, ValueError)  # what ``document_loader`` isolates per document
        assert requests == [] and labels == []  # no text was read to force it, no PDF-only call ran

    def test_the_legacy_reader_failed_later_with_an_assertion_or_accepted_the_file(
        self, kb
    ) -> None:
        # The oracle: before this phase an HTML file got as far as ``get_label()``.
        path = _put(kb, "doc.pdf", _HTML)

        with pytest.raises(AssertionError):
            _legacy_build_pdf_documents(path, _parsed(), kb)

    @pytest.mark.parametrize("name", ["doc.pdf", "doc.dat", "doc.png"])
    @pytest.mark.parametrize("pages_located", [[], [0, 1], [0, 1, 2]])
    def test_a_real_pdf_is_read_as_before_whatever_it_is_called(
        self, kb, name, pages_located
    ) -> None:
        path = _put(kb, name, _pdf(3))
        parsed = _parsed([{"text": f"Parser {i}", "page_idx": i} for i in pages_located] or None)

        new = build_pdf_documents(path, parsed, kb)
        old = _legacy_build_pdf_documents(path, parsed, kb)

        assert _snapshot(new) == _snapshot(old) and len(new) == 3

    def test_encrypted_damaged_and_zero_page_inputs_keep_their_behavior(self, kb) -> None:
        with pytest.raises(SourcePageError, match="Password protected"):
            build_pdf_documents(_put(kb, "locked.pdf", _encrypted()), _parsed(), kb)
        with pytest.raises(pymupdf.FileDataError):
            build_pdf_documents(_put(kb, "bad.pdf", b"%PDF-1.7 not really a pdf"), _parsed(), kb)
        assert build_pdf_documents(_put(kb, "zero.pdf", _zero_page()), _parsed(), kb) == []


# ------------------------------------------------------------------------------- source_visuals


class TestSourceVisuals:
    """PDF-only: ``page_image`` renders "the source page" of a PDF the learner is citing."""

    def test_a_real_pdf_page_is_rendered_and_still_gated_by_its_suffix(self, kb) -> None:
        _put(kb, "a.pdf", _pdf(2))
        _put(kb, "a.dat", _pdf(2))

        record, image = source_visuals.page_image(kb, "a.pdf", 2)

        assert record["page_number"] == 2 and record["mime_type"] == "image/png" and image
        with pytest.raises(ValueError, match="supports PDF sources"):
            source_visuals.page_image(kb, "a.dat", 1)  # the suffix gate is unchanged

    @pytest.mark.parametrize("kind", sorted(NON_PDF))
    def test_a_non_pdf_under_a_pdf_name_is_refused_instead_of_rendered(self, kb, kind) -> None:
        _put(kb, "x.pdf", NON_PDF[kind][0])

        with pytest.raises(ValueError, match="not a PDF document"):
            source_visuals.page_image(kb, "x.pdf", 1)

    def test_the_suffix_gate_still_answers_first_for_other_names(self, kb) -> None:
        _put(kb, "x.html", _HTML)

        with pytest.raises(ValueError, match="supports PDF sources"):
            source_visuals.page_image(kb, "x.html", 1)

    def test_encrypted_damaged_and_zero_page_sources_keep_their_messages(self, kb) -> None:
        _put(kb, "locked.pdf", _encrypted())
        _put(kb, "bad.pdf", b"%PDF-1.7 not really a pdf")
        _put(kb, "zero.pdf", _zero_page())

        with pytest.raises(ValueError, match="encrypted"):
            source_visuals.page_image(kb, "locked.pdf", 1)
        with pytest.raises(ValueError, match="could not be decoded"):
            source_visuals.page_image(kb, "bad.pdf", 1)
        with pytest.raises(ValueError, match="between 1 and 0"):
            source_visuals.page_image(kb, "zero.pdf", 1)

    def test_a_source_that_changes_type_between_the_digest_and_the_open_is_not_rendered(
        self, kb
    ) -> None:
        # The hash gate and the type gate are independent: a matching hash of an HTML file does not
        # make it a PDF.
        path = _put(kb, "x.pdf", _HTML)
        digest = source_visuals._sha256_file(path)

        with pytest.raises(ValueError, match="not a PDF document"):
            source_visuals.page_image(kb, "x.pdf", 1, expected_hash=digest)

    def test_figure_discovery_names_the_problem_instead_of_listing_pages_of_a_non_pdf(
        self, kb
    ) -> None:
        for kind in ("html", "comic-zip"):
            _put(kb, "x.pdf", NON_PDF[kind][0])

            result = source_visuals.retrieve_visual(
                kb, "kb", source_path="x.pdf", figure="Figure 1"
            )

            assert result.error == "page_unavailable" and "not a PDF document" in result.content
            assert result.images == []

    def test_figure_discovery_on_a_real_pdf_still_finds_the_page(self, kb) -> None:
        _put(kb, "x.pdf", _pdf(2, label="Figure 1: real pdf"))

        result = source_visuals.retrieve_visual(kb, "kb", source_path="x.pdf", figure="Figure 1")

        assert result.error in {"", "ambiguous_page"} and result.error != "page_unavailable"


# ------------------------------------------------------------------------------ reading engine


class TestReadingExtract:
    """The ``.pdf`` branch of ``extract_material`` stores a raw PDF view; the type must be one."""

    @pytest.mark.parametrize("kind", sorted(NON_PDF))
    def test_a_non_pdf_named_pdf_is_refused(self, tmp_path: Path, kind) -> None:
        path = tmp_path / "x.pdf"
        path.write_bytes(NON_PDF[kind][0])

        with pytest.raises(ReadingError, match="not a PDF document"):
            extract_material(path)

    def test_the_store_does_not_keep_a_refused_file(self, tmp_path: Path) -> None:
        store = ReadingStore(root=tmp_path / "materials")
        path = tmp_path / "x.pdf"
        path.write_bytes(_HTML)

        with pytest.raises(ReadingError, match="not a PDF document"):
            store.ingest(path)

        assert not any((tmp_path / "materials").glob("*/raw/*"))  # no raw view, no material

    def test_real_pdfs_extract_as_before_and_other_formats_keep_their_own_routes(
        self, tmp_path: Path
    ) -> None:
        pdf = tmp_path / "ok.pdf"
        pdf.write_bytes(_pdf(3))
        html = tmp_path / "page.html"  # a non-PDF format with its own, text, route
        html.write_bytes(_HTML)
        notes = tmp_path / "notes.md"
        notes.write_text("# Title\n\nSome notes about cells.\n", encoding="utf-8")

        extracted = extract_material(pdf)
        assert (extracted.extractor, extracted.render_mode, extracted.unit) == (
            "pymupdf",
            "pdf",
            "page",
        )
        assert len(extracted.units) == 3
        assert extract_material(html).extractor != "pymupdf"
        assert extract_material(notes).render_mode == "text"

    def test_encrypted_and_damaged_pdfs_keep_their_errors(self, tmp_path: Path) -> None:
        locked = tmp_path / "locked.pdf"
        locked.write_bytes(_encrypted())
        bad = tmp_path / "bad.pdf"
        bad.write_bytes(b"%PDF-1.7 not really a pdf")

        with pytest.raises(ReadingError, match="encrypted"):
            extract_material(locked)
        with pytest.raises(ReadingError, match="failed to read PDF"):
            extract_material(bad)


class TestReadingExport:
    """An annotated-PDF export of a stored original that is not a PDF used to "succeed" without notes."""

    @staticmethod
    def _stored_with_annotation(tmp_path: Path):
        store = ReadingStore(root=tmp_path / "materials")
        source = tmp_path / "ok.pdf"
        source.write_bytes(_pdf(2))
        manifest = store.ingest(source)
        store.save_annotation(
            manifest.material_id,
            Annotation(
                annotation_id="",
                locator=1,
                quote="real",
                note="n",
                rects=(Rect(0.1, 0.1, 0.8, 0.15),),
            ),
        )
        return store, manifest

    def test_a_real_pdf_export_is_unchanged(self, tmp_path: Path) -> None:
        store, manifest = self._stored_with_annotation(tmp_path)

        result = export_material(store, manifest.material_id, fmt="pdf")

        with pymupdf.open(stream=result.data, filetype="pdf") as doc:
            assert doc.is_pdf and doc.page_count == 2 and list(doc[0].annots())

    @pytest.mark.parametrize("kind", ["html", "svg", "png"])
    def test_a_stored_original_that_is_not_a_pdf_is_a_terminal_error_not_an_annotation_free_pdf(
        self, tmp_path: Path, kind
    ) -> None:
        store, manifest = self._stored_with_annotation(tmp_path)
        store.raw_path(manifest.material_id).write_bytes(
            NON_PDF[kind][0]
        )  # a pre-guard legacy store

        with pytest.raises(ReadingError, match="not a PDF document"):
            export_material(store, manifest.material_id, fmt="pdf")


class TestReadingPageRender:
    """Best-effort by contract: every failure is "no render"."""

    @staticmethod
    def _use(monkeypatch: pytest.MonkeyPatch, path: Path) -> None:
        monkeypatch.setattr(ReadingStore, "raw_path", lambda self, material_id: path)

    def test_a_drawn_pdf_page_still_renders(self, tmp_path: Path, monkeypatch) -> None:
        doc = fitz.open()
        page = doc.new_page()
        for index in range(10):
            page.draw_line(
                pymupdf.Point(72, 100 + index * 12), pymupdf.Point(300, 100 + index * 12)
            )
        path = tmp_path / "drawn.pdf"
        doc.save(path)
        self._use(monkeypatch, path)

        assert page_has_render("m", 1) is True
        assert page_render_record("m", 1)["mime_type"] == "image/jpeg"

    def test_a_vector_non_pdf_under_a_pdf_name_is_not_rendered_as_a_pdf_page(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        path = tmp_path / "vector.pdf"
        path.write_bytes(_SVG)
        with pymupdf.open(path) as probe:  # the precondition: it would pass the drawing gate
            assert not probe.is_pdf and len(probe[0].get_drawings()) >= 8
        self._use(monkeypatch, path)

        assert page_has_render("m", 1) is False
        assert page_render_record("m", 1) is None


# ----------------------------------------------------------------------------- MinerU planner

_PLAN_SCRIPT = textwrap.dedent(
    """
    import sys, tempfile
    from pathlib import Path
    import fitz
    from deeptutor.services.parsing.engines.mineru import normalization
    from deeptutor.services.parsing.engines.mineru.config import MinerUConfig

    tmp = Path(tempfile.mkdtemp())
    source = tmp / "scan.pdf"
    source.write_bytes(fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 64, 64), False).tobytes("png"))
    cfg = MinerUConfig(mode="cloud", normalize_tiny_scans=True, language="en", model_version="vlm")
    plan = normalization._plan(source)
    with normalization.working_copy(source, tmp / "out" / "n.pdf", cfg) as upload:
        print(plan, upload == source, source.read_bytes()[:4])
    """
)


class TestMinerUTinyScanPlanner:
    """Multi-format pipeline, PDF-only preprocessing: not applicable means "upload as it is"."""

    def test_a_tiny_image_under_a_pdf_name_is_passed_through_and_does_not_crash_the_process(
        self,
    ) -> None:
        # Run in a child process: on PyMuPDF 2.0 / MuPDF 1.28.5 the unguarded ``page.xref`` on this
        # input is an access violation, which would take the test run with it.
        done = subprocess.run(
            [sys.executable, "-W", "ignore", "-c", _PLAN_SCRIPT],
            cwd=_REPO,
            capture_output=True,
            text=True,
            timeout=120,
        )

        assert done.returncode == 0, done.stderr[-400:]
        assert done.stdout.strip().startswith("[] True")

    @pytest.mark.parametrize("kind", ["html", "svg", "comic-zip"])
    def test_other_non_pdf_sources_plan_no_change(self, tmp_path: Path, kind) -> None:
        from deeptutor.services.parsing.engines.mineru import normalization

        path = tmp_path / "x.pdf"
        path.write_bytes(NON_PDF[kind][0])

        assert normalization._plan(path) == []


# ------------------------------------------------- guaranteed by the call path, pinned not changed


class TestPathsCoveredByTheirCallers:
    @pytest.mark.parametrize("kind", ["html", "png"])
    def test_embedded_image_extraction_is_best_effort_and_empty_for_a_non_pdf(self, kind) -> None:
        result = extract_pdf_images(NON_PDF[kind][0])

        assert result.collection.images == () or list(result.collection.images) == []
        assert result.page_map == ()

    def test_the_research_renderer_is_never_reached_with_a_non_pdf(self) -> None:
        # ``read_pdf`` asks the text boundary about the same bytes before it renders anything.
        from deeptutor.services.research.primitives import ResearchError, read_pdf

        for kind in ("html", "svg", "comic-zip", "png"):
            with pytest.raises(ResearchError, match="unreadable or damaged"):
                read_pdf(NON_PDF[kind][0], None, True)
