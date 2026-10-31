"""Phase 3.11: the Research reader refuses non-PDF bytes that reach it through the shared boundary.

``read_paper`` already requires ``%PDF-`` at byte 0 before it calls ``read_pdf``; ``read_pdf`` itself
(called with bytes from anywhere else) relied on the engine.  Since the PyMuPDF adapter now refuses
documents MuPDF opens as another format, ``read_pdf`` gives a controlled ``ResearchError`` for them,
with no library message and no page text.  Constructed in-memory inputs only.
"""

from __future__ import annotations

import io

import pytest

from deeptutor.services.research.primitives import ResearchError, read_pdf

fitz = pytest.importorskip("fitz")

_HTML = b"<html><body><p>Figure 1: a caption that is not a PDF</p></body></html>"


def _pdf() -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 100), "Real research page", fontsize=12)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize("pages", [None, [1]])
@pytest.mark.parametrize("figures", [False, True])
def test_html_is_a_controlled_unreadable_error_not_page_evidence(pages, figures) -> None:
    with pytest.raises(ResearchError) as info:
        read_pdf(_HTML, pages, figures)

    assert "unreadable or damaged" in str(info.value)
    assert "caption" not in str(info.value) and "<html" not in str(info.value)
    assert info.value.__cause__ is not None  # the boundary error, not shown to the caller


def test_a_real_pdf_is_still_read() -> None:
    result, _ = read_pdf(_pdf(), None, False)

    assert "Real research page" in str(result)
