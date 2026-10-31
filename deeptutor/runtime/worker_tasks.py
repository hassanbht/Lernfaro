"""Fixed, importable tasks executed through :mod:`isolated_worker`."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def inspect_pdf_images(source_path: str) -> dict[str, Any]:
    """Image evidence for one PDF, from the call ``_extract_pdf`` itself makes.

    ``lines`` are the generated lines that call adds to the page text for these
    images (one marker per extracted image, plus the "images left out" note when
    there is one); ``images`` counts the images found, extracted or skipped by a
    budget.  Primitives only, so the result crosses the worker boundary as is.
    """
    from deeptutor.utils.document_images import build_marker, extract_pdf_images

    collection = extract_pdf_images(Path(source_path).read_bytes()).collection
    lines = [build_marker(image) for image in collection.images]
    note = collection.summary_note()
    if collection.images and note:
        lines.append(note)
    skipped = (
        collection.skipped_vector
        + collection.skipped_other
        + collection.skipped_budget
        + collection.skipped_page_budget
    )
    return {"lines": lines, "images": len(collection.images) + skipped}


def extract_document_text(
    source_path: str,
    *,
    filename_hint: str | None = None,
    max_bytes: int | None,
    max_chars: int | None,
) -> str:
    from deeptutor.utils.document_extractor import extract_text_from_path

    return extract_text_from_path(
        source_path,
        filename_hint=filename_hint,
        max_bytes=max_bytes,
        max_chars=max_chars,
    )


def extract_document_to_markdown(
    source_path: str,
    output_path: str,
    *,
    max_bytes: int | None,
    max_chars: int | None,
) -> None:
    source = Path(source_path)
    text = extract_document_text(
        source_path,
        max_bytes=max_bytes,
        max_chars=max_chars,
    )
    if source.suffix.lower() == ".bib":
        from deeptutor.utils.bibtex_converter import bibtex_to_markdown

        text = bibtex_to_markdown(text, source.stem)
    Path(output_path).write_text(text, encoding="utf-8")


def test_allocate_bytes(size: int) -> int:
    """Small deterministic task used by the parent-memory regression test."""

    payload = bytearray(size)
    for offset in range(0, size, 4096):
        payload[offset] = 1
    if payload:
        payload[-1] = 1
    return len(payload)


__all__ = ["extract_document_text", "extract_document_to_markdown", "inspect_pdf_images"]
