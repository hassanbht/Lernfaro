import io
import sys
import types
from pathlib import Path

import pytest

from deeptutor.utils.document_extractor import CorruptDocumentError
from deeptutor.utils.pdf_text import (
    PdfTextBackend,
    PdfTextExtractionError,
    PdfTextResult,
    Pypdfium2TextBackend,
    PyMuPDFTextBackend,
)


def _make_pdf(labels: list[str]) -> bytes:
    pytest.importorskip("fitz")
    import fitz  # noqa: WPS433

    document = fitz.open()
    for label in labels:
        page = document.new_page()
        page.insert_text((72, 72), label)
    buffer = io.BytesIO()
    document.save(buffer)
    document.close()
    return buffer.getvalue()


def _make_encrypted_pdf(text: str = "Secret") -> bytes:
    pytest.importorskip("fitz")
    import fitz  # noqa: WPS433

    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    buffer = io.BytesIO()
    document.save(
        buffer,
        encryption=fitz.PDF_ENCRYPT_AES_256,
        owner_pw="owner",
        user_pw="secret",
    )
    document.close()
    return buffer.getvalue()


_FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "pdf_text"


def _fixture_path(name: str) -> Path:
    path = _FIXTURE_DIR / name
    if not path.is_file():
        pytest.fail(f"Required PDF fixture is missing: {path}")
    return path


def _read_fixture(name: str) -> bytes:
    path = _fixture_path(name)
    data = path.read_bytes()
    if not data.startswith(b"%PDF"):
        pytest.fail(f"PDF fixture is not a valid PDF: {path}")
    return data


@pytest.mark.skipif(
    __import__("importlib").util.find_spec("pypdfium2") is None,
    reason="pypdfium2 is not installed",
)
class TestPypdfium2TextBackend:
    def test_protocol_and_result_types(self) -> None:
        backend = Pypdfium2TextBackend()
        assert isinstance(backend, PdfTextBackend)
        assert backend.name == "pypdfium2"

    def test_single_page_extraction(self) -> None:
        data = _make_pdf(["Hello PDF world"])
        result = Pypdfium2TextBackend().extract_text(data, filename="sample.pdf")

        assert isinstance(result, PdfTextResult)
        assert result.page_count == 1
        assert result.pages[0].page_number == 1
        assert "Hello PDF world" in result.pages[0].text

    def test_multi_page_order_and_numbering(self) -> None:
        data = _make_pdf(["First page", "Second page", "Third page"])
        result = Pypdfium2TextBackend().extract_text(data, filename="pages.pdf")

        assert result.page_count == 3
        assert [page.page_number for page in result.pages] == [1, 2, 3]
        texts = [page.text for page in result.pages]
        assert any("First page" in text for text in texts)
        assert any("Second page" in text for text in texts)
        assert any("Third page" in text for text in texts)

    def test_empty_page_returns_empty_text(self) -> None:
        data = _make_pdf([""])
        result = Pypdfium2TextBackend().extract_text(data, filename="empty.pdf")

        assert result.page_count == 1
        assert result.pages[0].text.strip() == ""

    def test_malformed_pdf_raises_extraction_error(self) -> None:
        with pytest.raises(PdfTextExtractionError):
            Pypdfium2TextBackend().extract_text(b"not a pdf", filename="bad.pdf")

    def test_encrypted_pdf_without_password_raises_corrupt(self) -> None:
        data = _make_encrypted_pdf()
        with pytest.raises(CorruptDocumentError):
            Pypdfium2TextBackend().extract_text(data, filename="locked.pdf")

    def test_resource_cleanup_on_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        closed: list[bool] = []

        class FakeDocument:
            def __init__(self, _data: bytes) -> None:
                pass

            def __len__(self) -> int:
                return 1

            def get_page(self, _index: int) -> None:
                raise RuntimeError("boom")

            def close(self) -> None:
                closed.append(True)

        fake_module = types.SimpleNamespace(PdfDocument=FakeDocument)
        monkeypatch.setitem(sys.modules, "pypdfium2", fake_module)

        with pytest.raises(PdfTextExtractionError):
            Pypdfium2TextBackend().extract_text(b"%PDF-1.4", filename="fake.pdf")

        assert closed == [True]

    def test_parity_with_pymupdf_on_same_pdf(self) -> None:
        data = _make_pdf(["Alpha page", "Beta page"])

        pypdfium = Pypdfium2TextBackend().extract_text(data, filename="parity.pdf")
        pymupdf = PyMuPDFTextBackend().extract_text(data, filename="parity.pdf")

        assert pypdfium.page_count == pymupdf.page_count == 2
        for left, right in zip(pypdfium.pages, pymupdf.pages):
            assert left.page_number == right.page_number
            assert " ".join(left.text.split()) == " ".join(right.text.split())

    def test_rotated_page_extraction_and_order(self) -> None:
        pytest.importorskip("fitz")
        import fitz  # noqa: WPS433

        document = fitz.open()
        first = document.new_page()
        first.insert_text((72, 72), "Rotated page text")
        first.set_rotation(90)
        second = document.new_page()
        second.insert_text((72, 72), "Upright page text")
        buffer = io.BytesIO()
        document.save(buffer)
        document.close()
        data = buffer.getvalue()

        pypdfium = Pypdfium2TextBackend().extract_text(data, filename="rotated.pdf")
        pymupdf = PyMuPDFTextBackend().extract_text(data, filename="rotated.pdf")

        assert pypdfium.page_count == pymupdf.page_count == 2
        assert [page.page_number for page in pypdfium.pages] == [1, 2]
        assert any("Rotated page text" in page.text for page in pypdfium.pages)
        assert any("Upright page text" in page.text for page in pypdfium.pages)

    def test_large_document_page_count_and_order(self) -> None:
        labels = [f"Page {index} marker" for index in range(1, 26)]
        data = _make_pdf(labels)

        result = Pypdfium2TextBackend().extract_text(data, filename="large.pdf")

        assert result.page_count == 25
        assert [page.page_number for page in result.pages] == list(range(1, 26))
        assert "Page 1 marker" in result.pages[0].text
        assert "Page 25 marker" in result.pages[-1].text

    def test_whitespace_only_page(self) -> None:
        data = _make_pdf(["   "])

        result = Pypdfium2TextBackend().extract_text(data, filename="spaces.pdf")

        assert result.page_count == 1
        # Pypdfium2 preserves the single space; PyMuPDF adds a trailing newline.
        assert result.pages[0].text.strip() == ""

    def test_mixed_text_and_formula_like_content(self) -> None:
        data = _make_pdf(["E = m c^2", "sum_{i=1}^{n} i = n(n+1)/2", "Value: 42, result: 3.14"])

        result = Pypdfium2TextBackend().extract_text(data, filename="formula.pdf")
        text = "\n".join(page.text for page in result.pages)

        assert "E = m c^2" in text
        assert "sum_{i=1}^{n} i = n(n+1)/2" in text
        assert "42" in text
        assert "3.14" in text

    def test_truncated_pdf_raises_extraction_error(self) -> None:
        data = _make_pdf(["Hello"])
        truncated = data[:-50]

        with pytest.raises(PdfTextExtractionError):
            Pypdfium2TextBackend().extract_text(truncated, filename="truncated.pdf")

    def test_complex_two_column_reading_order(self) -> None:
        pytest.importorskip("fitz")
        import fitz  # noqa: WPS433

        document = fitz.open()
        page = document.new_page()
        page.insert_text((72, 72), "LEFT HEADING")
        page.insert_text((72, 96), "Left paragraph line one.")
        page.insert_text((72, 112), "Left paragraph line two.")
        page.insert_text((320, 72), "RIGHT HEADING")
        page.insert_text((320, 96), "Right paragraph line one.")
        page.insert_text((320, 112), "Right paragraph line two.")
        buffer = io.BytesIO()
        document.save(buffer)
        document.close()
        data = buffer.getvalue()

        pypdfium = Pypdfium2TextBackend().extract_text(data, filename="columns.pdf")
        pymupdf = PyMuPDFTextBackend().extract_text(data, filename="columns.pdf")

        assert pypdfium.page_count == pymupdf.page_count == 1
        for result in (pypdfium, pymupdf):
            text = "\n".join(page.text for page in result.pages)
            assert "LEFT HEADING" in text
            assert "RIGHT HEADING" in text
            assert text.index("LEFT HEADING") < text.index("RIGHT HEADING")
            assert text.index("Left paragraph line two.") < text.index("RIGHT HEADING")


    def test_persian_fixture_pypdfium_extracts_base_characters(self) -> None:
        data = _read_fixture("persian_mixed.pdf")

        result = Pypdfium2TextBackend().extract_text(data, filename="persian_mixed.pdf")

        assert result.page_count == 1
        assert [page.page_number for page in result.pages] == [1]
        text = "\n".join(page.text for page in result.pages)

        for expected in [
            "سلام",
            "دنيا",
            "این",
            "یک",
            "آزمون",
            "متن",
            "فارسی",
            "است",
            "شناسه",
            "تاریخ",
            "مقدار",
            "فرمول",
            "مجموع",
            "پاراگراف",
            "دوم",
        ]:
            assert expected in text, expected

        assert "ABC" in text
        assert "123" in text
        assert "2026-10-22" in text or ("2026" in text and "10" in text and "22" in text)
        assert "42" in text
        assert "E = m c^2" in text
        assert "i=1" in text
        assert text.index("پاراگراف") > text.index("فرمول")

    def test_persian_fixture_pymupdf_uses_presentation_forms(self) -> None:
        data = _read_fixture("persian_mixed.pdf")

        result = PyMuPDFTextBackend().extract_text(data, filename="persian_mixed.pdf")

        assert result.page_count == 1
        text = "\n".join(page.text for page in result.pages)

        assert "ABC" in text
        assert "123" in text
        assert "42" in text
        assert "E = m c^2" in text
        assert "\u0633\ufefc\u0645" in text
        assert "سلام" not in text
