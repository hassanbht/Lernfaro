"""Learner-authored practice questions for Adaptive Practice & Review.

A learner may add a multiple-choice question to one of their own objectives,
optionally citing a page of a PDF in a knowledge base they can already read.
This module owns only validation and storage of that item. It never grades,
never records an attempt and never touches mastery or review state: an item is
inert until it is *practised*, and practising goes through the same
``register_question`` / ``grade_interaction`` path as every other question.

Trust boundary: everything here is learner-authored. Nothing is labelled
verified. A citation records what the server could check at authoring time (the
PDF exists, the learner may read it, the page exists, an optional excerpt is on
that page) and is re-checked whenever the question is practised or graded, so a
changed or removed source invalidates the item instead of silently shifting.

Hint safety checks are deterministic string rules. They reject a hint that
repeats the correct option's text, names the correct option's label, or repeats
the explanation. They cannot prove a hint is *semantically* non-revealing.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
import time
from typing import Any
import unicodedata
import uuid

from deeptutor.learning.models import PendingOption, PracticeItem
from deeptutor.learning.pending import positional_label
from deeptutor.learning.policy import find_knowledge_point

MAX_PROMPT = 1500
MAX_OPTION = 300
MAX_EXPLANATION = 1500
MAX_HINT = 400
MAX_QUOTE = 300
MIN_OPTIONS, MAX_OPTIONS = 2, 6
MAX_HINTS = 2
MAX_ITEMS_PER_OBJECTIVE = 20
MAX_ITEMS_PER_PATH = 200
DIFFICULTIES = ("easy", "medium", "hard")

CITATION_AVAILABLE = "available"
CITATION_CHANGED = "changed"
CITATION_UNAVAILABLE = "unavailable"


class AuthoringError(ValueError):
    """A refusal with a stable machine code the UI localizes."""

    status = 422

    def __init__(self, code: str, message: str, field: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.field = field


class AuthoringNotFound(AuthoringError):
    status = 404


class AuthoringConflict(AuthoringError):
    status = 409


@dataclass(frozen=True)
class ValidatedItem:
    prompt: str
    options: list[PendingOption]
    expected_label: str
    explanation: str
    hints: list[str]
    difficulty: str


def _norm(text: str) -> str:
    """Case-, accent- and punctuation-insensitive form used for every comparison."""

    decomposed = unicodedata.normalize("NFKD", str(text or "")).casefold()
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[\W_]+", " ", plain).strip()


def _contains_phrase(haystack: str, phrase: str) -> bool:
    if not phrase:
        return False
    return re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", haystack) is not None


def hint_reveals_answer(
    hint: str, *, correct_body: str, correct_label: str, explanation: str
) -> bool:
    """True when a hint repeats the key, names the correct option or copies the explanation."""

    text = _norm(hint)
    if not text:
        return False
    if _contains_phrase(text, _norm(correct_body)):
        return True
    label = re.escape(correct_label.casefold())
    if re.search(rf"\b(?:option|choice|letter|answer)\s*(?:is|:)?\s*\(?{label}\)?(?!\w)", text):
        return True
    reasoning = _norm(explanation)
    if len(reasoning) < 12:
        return False
    return reasoning in text or (len(text) >= 12 and text in reasoning)


def validate_item(
    *,
    prompt: str,
    options: list[tuple[str, bool]],
    explanation: str,
    hints: list[str],
    difficulty: str | None,
) -> ValidatedItem:
    prompt = str(prompt or "").strip()
    explanation = str(explanation or "").strip()
    if not prompt or len(prompt) > MAX_PROMPT:
        raise AuthoringError("prompt_invalid", "The question text is empty or too long.", "prompt")
    if not explanation or len(explanation) > MAX_EXPLANATION:
        raise AuthoringError(
            "explanation_invalid", "The explanation is empty or too long.", "explanation"
        )
    if not MIN_OPTIONS <= len(options) <= MAX_OPTIONS:
        raise AuthoringError("option_count", "Provide between two and six options.", "options")
    bodies = [str(text or "").strip() for text, _ in options]
    if any(not body or len(body) > MAX_OPTION for body in bodies):
        raise AuthoringError("option_invalid", "An option is empty or too long.", "options")
    if len({_norm(body) for body in bodies}) != len(bodies):
        raise AuthoringError("duplicate_options", "Options must be different.", "options")
    marked = [index for index, (_, correct) in enumerate(options) if correct]
    if len(marked) != 1:
        raise AuthoringError("need_one_correct", "Mark exactly one option as correct.", "options")
    tier = (difficulty or "").strip().lower()
    if tier and tier not in DIFFICULTIES:
        raise AuthoringError("difficulty_invalid", "Unknown difficulty.", "difficulty")

    clean = [str(hint or "").strip() for hint in hints]
    if len(clean) > MAX_HINTS or any(not hint or len(hint) > MAX_HINT for hint in clean):
        raise AuthoringError("hint_invalid", "Hints are empty or too long.", "hints")
    if len({_norm(hint) for hint in clean}) != len(clean):
        raise AuthoringError("hint_invalid", "The two hints must differ.", "hints")

    labelled = [
        PendingOption(label=positional_label(index), body=body) for index, body in enumerate(bodies)
    ]
    expected = labelled[marked[0]]
    for hint in clean:
        if hint_reveals_answer(
            hint,
            correct_body=expected.body,
            correct_label=expected.label,
            explanation=explanation,
        ):
            raise AuthoringError(
                "hint_reveals_answer",
                "A hint must not contain the answer, name the correct option, or copy the explanation.",
                "hints",
            )
    return ValidatedItem(prompt, labelled, expected.label, explanation, clean, tier)


# --------------------------------------------------------------------------
# Citations
# --------------------------------------------------------------------------


def _source_modules():
    from deeptutor.services.rag import source_pages

    return source_pages


def _page_count(path) -> int:
    import pymupdf

    with pymupdf.open(path) as document:
        return int(document.page_count)


def _page_label(path, page_index: int) -> str:
    import pymupdf

    with pymupdf.open(path) as document:
        try:
            return str(document[page_index].get_label() or "")
        except Exception:
            return ""


def build_citation(*, kb_ref: str, document_key: str, page: int, quote: str = "") -> dict[str, Any]:
    """Verify and record a citation to one physical PDF page.

    Access is the learner's ordinary knowledge-base visibility only. This never
    widens access: a KB or file the learner cannot read is "unavailable",
    exactly like one that does not exist.
    """

    source_pages = _source_modules()
    from deeptutor.multi_user.knowledge_access import resolve_kb_document_path

    path = resolve_kb_document_path(kb_ref, document_key)
    if path is None or path.suffix.lower() != ".pdf":
        raise AuthoringNotFound(
            "source_unavailable", "That PDF is unavailable or you may not read it.", "source"
        )
    try:
        count = _page_count(path)
    except Exception as exc:
        raise AuthoringError("source_unreadable", "That PDF could not be read.", "source") from exc
    if not 1 <= page <= count:
        raise AuthoringError(
            "page_out_of_range", "That page does not exist in the document.", "source"
        )
    excerpt = re.sub(r"\s+", " ", str(quote or "")).strip()
    if len(excerpt) > MAX_QUOTE:
        raise AuthoringError("quote_invalid", "The excerpt is too long.", "source")
    quote_matched = False
    if excerpt:
        text = source_pages.native_page_texts(path, [page]).get(page, "")
        if _norm(excerpt) not in _norm(text):
            raise AuthoringError(
                "quote_not_on_page", "That excerpt was not found on the cited page.", "source"
            )
        quote_matched = True
    ref = source_pages.SourceRef(
        kb_ref=kb_ref,
        document_key=document_key,
        source_digest=source_pages.source_digest(path),
        page_index=page - 1,
        page_label=_page_label(path, page - 1),
    )
    return {
        "ref": ref.model_dump(mode="json"),
        "quote_matched": quote_matched,
        "verified_at": time.time(),
    }


def citation_status(citation: dict[str, Any], cache: dict | None = None) -> str:
    """Whether the cited page can still be read, unchanged, by the current learner.

    ``cache`` lets one request share a result per document (the whole PDF is
    hashed once, not once per cited page).
    """

    if not citation:
        return CITATION_AVAILABLE
    source_pages = _source_modules()
    ref_data = citation.get("ref") or {}
    key = (ref_data.get("kb_ref"), ref_data.get("document_key"), ref_data.get("source_digest"))
    if cache is not None and key in cache:
        return cache[key]
    try:
        ref = source_pages.SourceRef.model_validate(ref_data)
        source_pages.resolve_source(ref)
        status = CITATION_AVAILABLE
    except source_pages.SourcePageError as exc:
        status = CITATION_CHANGED if "changed" in str(exc) else CITATION_UNAVAILABLE
    except Exception:
        status = CITATION_UNAVAILABLE
    if cache is not None:
        cache[key] = status
    return status


def public_citation(citation: dict[str, Any], cache: dict | None = None) -> dict[str, Any] | None:
    """The learner-visible citation; a link only while the source is readable."""

    if not citation:
        return None
    source_pages = _source_modules()
    status = citation_status(citation, cache)
    try:
        ref = source_pages.SourceRef.model_validate(citation["ref"])
    except Exception:
        return {"status": CITATION_UNAVAILABLE}
    result: dict[str, Any] = {
        "status": status,
        "document": ref.document_key,
        "page": ref.page_index + 1,
        "page_label": ref.page_label,
        "quote_matched": bool(citation.get("quote_matched")),
    }
    if status == CITATION_AVAILABLE:
        public = source_pages.public_source(ref)
        result["url"] = public["url"]
        result["preview_url"] = public["preview_url"]
    return result


# --------------------------------------------------------------------------
# Storage (the one path aggregate; no separate question bank)
# --------------------------------------------------------------------------


def _signature(kp_id: str, prompt: str, options: list[PendingOption]) -> tuple:
    return (kp_id, _norm(prompt), tuple(sorted(_norm(option.body) for option in options)))


def new_item(
    *,
    objective_id: str,
    item: ValidatedItem,
    citation: dict[str, Any] | None = None,
    origin: str = "learner_authored",
    draft_id: str = "",
    course_context: dict[str, Any] | None = None,
) -> PracticeItem:
    return PracticeItem(
        item_id=uuid.uuid4().hex,
        knowledge_point_id=objective_id,
        prompt=item.prompt,
        options=item.options,
        expected_label=item.expected_label,
        explanation=item.explanation,
        hints=item.hints,
        difficulty=item.difficulty,
        origin=origin,
        citation=citation or {},
        course_context=dict(course_context or {}),
        draft_id=draft_id,
    )


def add_item_in_tx(tx, created: PracticeItem) -> None:
    """Append ``created`` inside an open path transaction, enforcing every limit.

    Shared by hand authoring and draft approval so both publish through one
    rule set: the objective must exist, per-objective and per-path limits hold,
    and an identical live question is refused.
    """

    objective_id = created.knowledge_point_id
    kp, _module_id, _module_name = find_knowledge_point(tx.progress, objective_id)
    if kp is None:
        raise AuthoringNotFound("objective_not_found", "That objective was not found.")
    live = [p for p in tx.progress.practice_items if p.status == "published"]
    if len(live) >= MAX_ITEMS_PER_PATH or (
        sum(1 for p in live if p.knowledge_point_id == objective_id) >= MAX_ITEMS_PER_OBJECTIVE
    ):
        raise AuthoringConflict("item_limit", "This objective has reached its question limit.")
    signature = _signature(objective_id, created.prompt, created.options)
    if any(_signature(p.knowledge_point_id, p.prompt, p.options) == signature for p in live):
        raise AuthoringConflict("duplicate_item", "That question already exists.")
    tx.progress.practice_items.append(created)
    tx.touch()


def create_item(
    service,
    *,
    path_id: str,
    objective_id: str,
    item: ValidatedItem,
    citation: dict[str, Any] | None = None,
) -> PracticeItem:
    """Publish a validated item. Not an attempt: no evidence, mastery or schedule change."""

    created = new_item(objective_id=objective_id, item=item, citation=citation)
    try:
        service.store.mutate(path_id, lambda tx: add_item_in_tx(tx, created))
    except KeyError as exc:
        raise AuthoringNotFound("path_not_found", "That learning path was not found.") from exc
    return created


def public_item(item: PracticeItem, cache: dict | None = None) -> dict[str, Any]:
    """Management view: never the key, the explanation or the hint text."""

    return {
        "item_id": item.item_id,
        "objective_id": item.knowledge_point_id,
        "prompt": item.prompt,
        "option_count": len(item.options),
        "hint_count": len(item.hints),
        "difficulty": item.difficulty,
        "origin": item.origin,
        "status": item.status,
        "citation": public_citation(item.citation, cache),
        "created_at": item.created_at,
    }


def list_items(service, path_id: str, objective_id: str = "") -> list[dict[str, Any]]:
    progress = service.store.load(path_id)
    if progress is None:
        raise AuthoringNotFound("path_not_found", "That learning path was not found.")
    cache: dict = {}
    return [
        public_item(item, cache)
        for item in progress.practice_items
        if item.status == "published"
        and (not objective_id or item.knowledge_point_id == objective_id)
    ]


def retire_item(service, path_id: str, item_id: str) -> None:
    def retire(tx):
        for item in tx.progress.practice_items:
            if item.item_id == item_id and item.status == "published":
                item.status = "retired"
                tx.touch()
                return
        raise AuthoringNotFound("item_not_found", "That question was not found.")

    try:
        service.store.mutate(path_id, retire)
    except KeyError as exc:
        raise AuthoringNotFound("path_not_found", "That learning path was not found.") from exc
