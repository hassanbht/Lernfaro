"""Book structure: where the chapters are, and how sure we are.

The phase before this one had no notion of book structure at all, so "a 50-page
PDF" meant "the first twelve pages". This module answers the question that
replaces it: which page ranges of this document are coherent units of material,
and on what evidence?

Evidence is used in a fixed order, strongest first:

1. the PDF's own outline/bookmarks (``bookmark``, high confidence);
2. numbered headings found at the top of pages (``heading``, low confidence);
3. a single whole-document section (``page_sequence``, low confidence).

Two rules matter more than the detection itself:

* A boundary is never invented to make a structure look complete. If the only
  evidence is "this is a page", the answer is one section, not twelve chapters.
* Detection is a *proposal*. It is stored with its method and confidence, it is
  reviewable, and an owner correction is a new structure revision that
  reprocessing does not overwrite.
"""

from __future__ import annotations

import logging
import re

from deeptutor.learning.course_factory import sources as src
from deeptutor.learning.course_factory.models import BookSection, SourcePin

logger = logging.getLogger(__name__)

MAX_SECTIONS = 200
MAX_TITLE = 200

#: "Chapter 3", "3.2 Title", "IV. Title", "فصل ۲ ...". Kept deliberately narrow:
#: a wide pattern turns every sentence that starts with a digit into a chapter.
_NUMBERED = re.compile(
    r"^(?:(?:chapter|kapitel|part|teil|section|abschnitt|فصل|بخش)\s+[\w\u06F0-\u06F9]+(?:\.[\w\u06F0-\u06F9]+)*"
    r"|[\dIVXLC\u06F0-\u06F9]+(?:\.[\d\u06F0-\u06F9]+)+\.?)"
    r"\s*[.:\-–]?\s+(\S.{1,120})$",
    re.IGNORECASE,
)


def _clip(value: str, limit: int = MAX_TITLE) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _toc_entries(pin: SourcePin) -> list[tuple[int, str, int]]:
    """``(level, title, page)`` from the document's own outline, or ``[]``.

    Read-only and failure-tolerant: a document without an outline, or one
    PyMuPDF cannot open, is not an error here - it just has no bookmark
    evidence.
    """

    try:
        import pymupdf

        path = src.ensure_unchanged(pin)
        with pymupdf.open(path) as document:
            toc = document.get_toc(simple=True) or []
    except Exception:
        logger.debug("%s: outline unavailable", pin.document_key, exc_info=True)
        return []
    entries: list[tuple[int, str, int]] = []
    for row in toc:
        if not isinstance(row, (list, tuple)) or len(row) < 3:
            continue
        try:
            level = int(row[0])
            page = int(row[2])
        except (TypeError, ValueError):
            continue
        title = _clip(str(row[1] or ""))
        if not title or not 1 <= page <= pin.page_count:
            continue
        entries.append((min(max(level, 1), 4), title, page))
    entries.sort(key=lambda item: (item[2], item[0]))
    return entries


def _from_entries(
    pin: SourcePin, entries: list[tuple[int, str, int]], *, detection: str, confidence: str
) -> list[BookSection]:
    """Turn ``(level, title, page)`` into non-overlapping siblings.

    A section ends where the next entry at the same or a higher level begins, so
    a chapter's range contains its subsections and two siblings never overlap.
    Entries that share a page are dropped after the first: two sections cannot
    both start at page 7 with a range of their own.
    """

    unique: list[tuple[int, str, int]] = []
    seen: set[int] = set()
    for level, title, page in entries:
        if page in seen:
            continue
        seen.add(page)
        unique.append((level, title, page))
    unique.sort(key=lambda item: item[2])

    sections: list[BookSection] = []
    stack: list[tuple[int, str]] = []  # (level, id)
    for index, (level, title, page) in enumerate(unique):
        while stack and stack[-1][0] >= level:
            stack.pop()
        parent_id = stack[-1][1] if stack else ""
        end = pin.page_count
        for later_level, _later_title, later_page in unique[index + 1 :]:
            if later_level <= level:
                end = max(page, later_page - 1)
                break
        section_id = f"s{len(sections) + 1}"
        sections.append(
            BookSection(
                id=section_id,
                kb_ref=pin.kb_ref,
                document_key=pin.document_key,
                source_digest=pin.source_digest,
                parent_id=parent_id,
                title=title,
                level=level,
                start_page=page,
                end_page=max(page, end),
                detection=detection,  # type: ignore[arg-type]
                confidence=confidence,  # type: ignore[arg-type]
            )
        )
        stack.append((level, section_id))
        if len(sections) >= MAX_SECTIONS:
            break
    return sections


def _heading_text(text: str) -> str:
    """The first line of a page, if it looks like a heading rather than prose."""

    for raw_line in str(text or "").splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line:
            continue
        if len(line) > 120 or len(line.split()) > 14:
            return ""
        if line.endswith((".", "!", "?", ",", ";", ":", "۔", "؟")):
            return ""
        match = _NUMBERED.match(line)
        if match:
            return line
        # A short unnumbered line at the top of a page is only weak evidence, so
        # it is accepted for detection but never raised to high confidence.
        return line if len(line) <= 70 else ""
    return ""


def _from_headings(pin: SourcePin, texts: dict[int, str]) -> list[BookSection]:
    entries: list[tuple[int, str, int]] = []
    for page in sorted(texts):
        heading = _heading_text(texts[page])
        if not heading:
            continue
        number = _NUMBERED.match(heading)
        level = 1
        if number:
            dots = heading.split()[0].count(".")
            level = min(max(dots + 1, 1), 4)
        entries.append((level, _clip(heading), page))
    if len(entries) < 2:
        return []
    return _from_entries(pin, entries, detection="heading", confidence="low")


def detect(
    pin: SourcePin, texts: dict[int, str], *, title: str = ""
) -> list[BookSection]:
    """Propose the book's structure for one pinned document.

    ``texts`` is the page text already read for this document; it is used only
    when the PDF has no outline of its own.
    """

    bookmarks = _toc_entries(pin)
    if bookmarks:
        sections = _from_entries(
            pin, bookmarks, detection="bookmark", confidence="high"
        )
        if sections:
            return sections
    sections = _from_headings(pin, texts)
    if sections:
        return sections
    return [
        BookSection(
            id="s1",
            kb_ref=pin.kb_ref,
            document_key=pin.document_key,
            source_digest=pin.source_digest,
            title=_clip(title or pin.title or pin.document_key),
            level=1,
            start_page=1,
            end_page=pin.page_count,
            detection="page_sequence",
            confidence="low",
        )
    ]


def unclassified(sections: list[BookSection], page_count: int) -> list[int]:
    """Pages no section covers, so they stay visible instead of disappearing."""

    covered = {page for page in range(1, page_count + 1) if any(s.covers(page) for s in sections)}
    return [page for page in range(1, page_count + 1) if page not in covered]


def apply_edits(
    sections: list[BookSection],
    payload: list[dict[str, object]],
    *,
    page_count: int,
    revision: int,
) -> list[BookSection]:
    """Apply owner corrections as a new structure revision.

    Only fields an owner may legitimately change are accepted: title, range,
    parent and exclusion. Detection method and confidence stay as they were
    found, so the record still says how the boundary originated.
    """

    by_id = {section.id: section for section in sections}
    updated: dict[str, BookSection] = {}
    for raw in payload:
        if not isinstance(raw, dict):
            continue
        section_id = str(raw.get("id") or "")
        section = by_id.get(section_id)
        if section is None:
            raise StructureError("section_unknown", "That section was not found.")
        title = _clip(str(raw.get("title", section.title)))
        try:
            start = int(raw.get("start_page", section.start_page))
            end = int(raw.get("end_page", section.end_page))
            level = int(raw.get("level", section.level))
        except (TypeError, ValueError) as exc:
            raise StructureError("section_invalid", "That section has an invalid range.") from exc
        if not 1 <= start <= end <= page_count:
            raise StructureError(
                "section_invalid", "A section must cover a real page range."
            )
        if not 1 <= level <= 4:
            raise StructureError("section_invalid", "That section level is not supported.")
        review = str(raw.get("review", section.review))
        if review not in ("detected", "reviewed", "excluded"):
            raise StructureError("section_invalid", "That review state is not supported.")
        updated[section_id] = section.model_copy(
            update={
                "title": title or section.title,
                "start_page": start,
                "end_page": end,
                "level": level,
                "review": review,
                "structure_revision": revision,
            }
        )
    merged = [updated.get(section.id, section) for section in sections]
    for section in merged:
        parent_id = str(
            next(
                (
                    raw.get("parent_id")
                    for raw in payload
                    if isinstance(raw, dict) and str(raw.get("id") or "") == section.id
                ),
                section.parent_id,
            )
            or ""
        )
        if parent_id and parent_id not in {item.id for item in merged}:
            raise StructureError("section_unknown", "That parent section was not found.")
        if parent_id == section.id:
            raise StructureError("section_invalid", "A section cannot contain itself.")
        parent = next((item for item in merged if item.id == parent_id), None)
        if parent is not None and parent.level >= section.level:
            raise StructureError(
                "section_invalid", "A subsection must be nested under a higher level."
            )
        if parent_id != section.parent_id:
            section = section.model_copy(update={"parent_id": parent_id})
            merged = [section if item.id == section.id else item for item in merged]
    _assert_no_sibling_overlap(merged)
    return merged


def _assert_no_sibling_overlap(sections: list[BookSection]) -> None:
    groups: dict[str, list[BookSection]] = {}
    for section in sections:
        groups.setdefault(section.parent_id, []).append(section)
    for siblings in groups.values():
        ordered = sorted(siblings, key=lambda item: item.start_page)
        for earlier, later in zip(ordered, ordered[1:]):
            if later.start_page <= earlier.end_page:
                raise StructureError(
                    "section_overlap", "Two sections in the same part cover the same page."
                )


def approve(sections: list[BookSection], *, revision: int) -> list[BookSection]:
    """Record that a human confirmed the structure; exclusions are preserved."""

    return [
        section.model_copy(update={"review": "reviewed", "structure_revision": revision})
        if section.review != "excluded"
        else section
        for section in sections
    ]


def selected(sections: list[BookSection]) -> list[BookSection]:
    """Sections that may feed generation: excluded material never does."""

    return [section for section in sections if section.review != "excluded"]


def payload(sections: list[BookSection], page_count: int) -> dict[str, object]:
    """Structure as the UI reads it: ranges, method, confidence, gaps."""

    return {
        "sections": [
            {
                "id": section.id,
                "parent_id": section.parent_id,
                "title": section.title,
                "level": section.level,
                "start_page": section.start_page,
                "end_page": section.end_page,
                "detection": section.detection,
                "confidence": section.confidence,
                "review": section.review,
                "structure_revision": section.structure_revision,
                "kb_ref": section.kb_ref,
                "document_key": section.document_key,
            }
            for section in sections
        ],
        "unclassified_pages": unclassified(sections, page_count),
        "page_count": page_count,
    }


class StructureError(ValueError):
    """A refusal with a stable code; the UI localizes it."""

    status = 422

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


__all__ = [
    "MAX_SECTIONS",
    "StructureError",
    "apply_edits",
    "approve",
    "detect",
    "payload",
    "selected",
    "unclassified",
]
