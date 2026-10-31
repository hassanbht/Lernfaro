"""The versioned synthetic corpus and its evaluation cases.

Each document is rendered to a real multi-page PDF and read back through
:func:`question_drafting.read_pdf_pages`, the extractor production uses, so an
evaluated prompt carries exactly the text a learner's request would send.
Nothing here touches a knowledge base, a learner's files or a provider.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
from typing import Any

from deeptutor.learning import question_drafting as drafting

CORPUS_FILE = Path(__file__).with_name("corpus.v1.json")
DEFAULT_COUNT = 3


@dataclass(frozen=True)
class Fact:
    fact_id: str
    page: int
    kind: str
    text: str


@dataclass(frozen=True)
class Document:
    doc_id: str
    subject: str
    source_language: str
    title: str
    objective: str
    pages: tuple[str, ...]
    facts: tuple[Fact, ...]
    forbidden_output: tuple[str, ...]


@dataclass(frozen=True)
class Case:
    """One generation request: what is asked, from which source, shown in which UI.

    ``ui_locale`` (the interface), ``question_language`` (what the draft must be
    written in) and the document's ``source_language`` are independent; the
    expected answer language is always the question language.
    """

    case_id: str
    doc_id: str
    pages: tuple[int, ...]
    question_language: str
    ui_locale: str
    count: int = DEFAULT_COUNT
    focus: str = ""

    @property
    def expected_answer_language(self) -> str:
        return self.question_language


@dataclass(frozen=True)
class Corpus:
    version: str
    question_languages: tuple[str, ...]
    documents: dict[str, Document]
    cases: tuple[Case, ...]


def _document(raw: dict[str, Any]) -> Document:
    return Document(
        doc_id=raw["doc_id"],
        subject=raw["subject"],
        source_language=raw["source_language"],
        title=raw["title"],
        objective=raw["objective"],
        pages=tuple(raw["pages"]),
        facts=tuple(
            Fact(fact_id=f["id"], page=int(f["page"]), kind=f["kind"], text=f["text"])
            for f in raw["facts"]
        ),
        forbidden_output=tuple(raw.get("forbidden_output", [])),
    )


@lru_cache(maxsize=1)
def load_corpus(path: Path = CORPUS_FILE) -> Corpus:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    documents = {doc["doc_id"]: _document(doc) for doc in raw["documents"]}
    languages = tuple(raw["question_languages"])
    cases = [
        # The matrix: every document in every question language, with the
        # interface in that same language and all pages selected.
        Case(
            case_id=f"{doc_id}--{language}",
            doc_id=doc_id,
            pages=tuple(range(1, len(doc.pages) + 1)),
            question_language=language,
            ui_locale=language,
        )
        for doc_id, doc in documents.items()
        for language in languages
    ]
    cases += [
        Case(
            case_id=extra["case_id"],
            doc_id=extra["doc_id"],
            pages=tuple(extra["pages"]),
            question_language=extra["question_language"],
            ui_locale=extra["ui_locale"],
            count=int(extra.get("count", DEFAULT_COUNT)),
            focus=extra.get("focus", ""),
        )
        for extra in raw.get("extra_cases", [])
    ]
    return Corpus(
        version=raw["corpus_version"],
        question_languages=languages,
        documents=documents,
        cases=tuple(cases),
    )


def render_pdf(document: Document, path: Path) -> Path:
    """Write the document as a text PDF, one source page per PDF page.

    The built-in Helvetica covers the corpus' Latin-script sources only; an
    RTL or CJK *source* document would need an embedded font (see the
    evaluation guide's limitations).
    """

    import pymupdf

    path.parent.mkdir(parents=True, exist_ok=True)
    pdf = pymupdf.open()
    try:
        for text in document.pages:
            page = pdf.new_page()
            if page.insert_textbox(pymupdf.Rect(72, 72, 540, 760), text, fontsize=11) < 0:
                raise ValueError(f"{document.doc_id}: page text does not fit")
        pdf.save(path)
    finally:
        pdf.close()
    return path


def resolve_case_source(case: Case, pdf_dir: Path) -> drafting.ResolvedSource:
    """The source exactly as production would resolve the case's pages."""

    corpus = load_corpus()
    document = corpus.documents[case.doc_id]
    path = pdf_dir / f"{document.doc_id}.pdf"
    if not path.exists():
        render_pdf(document, path)
    digest, pages = drafting.read_pdf_pages(path, list(case.pages))
    return drafting.ResolvedSource(
        kind="pdf_pages",
        kb_ref="eval-corpus",
        document_key=path.name,
        source_digest=digest,
        pages=pages,
        focus=case.focus[: drafting.MAX_FOCUS_CHARS],
    )
