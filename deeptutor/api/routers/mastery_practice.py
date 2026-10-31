"""Adaptive Practice & Review HTTP boundary.

A thin adapter over :mod:`deeptutor.learning.practice`. It is mounted with the
same learning-surface dependency (and therefore the same authentication and
adults-only gate) as the Mastery Path router, and it resolves the learner's
store through that router's :func:`get_learning_service`, so a path or session
belonging to another account is simply not found: there is no account id here.
"""

from __future__ import annotations

import asyncio
import re
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from deeptutor.api.routers import mastery_path
from deeptutor.learning import practice, practice_authoring, question_drafting

router = APIRouter()

_ID = re.compile(r"[A-Za-z0-9_.:-]{1,160}")

_STATUS = (
    (practice.PracticeNotFound, 404),
    (practice.PracticeExpired, 410),
    (practice.PracticeConflict, 409),
    (practice.PracticeUnavailable, 409),
    (practice.PracticeUnreadableAnswer, 422),
)


class _Strict(BaseModel):
    # Unknown fields (mastery, review state, attempt outcomes...) are refused.
    model_config = {"extra": "forbid"}


class StartPracticeRequest(_Strict):
    path_id: str = Field(default="", max_length=128)
    objective_id: str = Field(default="", max_length=128)
    previous_path_id: str = Field(default="", max_length=128)
    previous_session_id: str = Field(default="", max_length=160)


class AnswerRequest(_Strict):
    answer: str = Field(min_length=1, max_length=2000)


class HintRequest(_Strict):
    level: int = Field(ge=1, le=practice_authoring.MAX_HINTS)


class OptionInput(_Strict):
    text: str = Field(max_length=practice_authoring.MAX_OPTION)
    correct: bool = False


class SourceInput(_Strict):
    kb_ref: str = Field(min_length=1, max_length=200)
    document_key: str = Field(min_length=1, max_length=500)
    page: int = Field(ge=1, le=100000)
    quote: str = Field(default="", max_length=practice_authoring.MAX_QUOTE * 2)


class AuthorRequest(_Strict):
    path_id: str = Field(min_length=1, max_length=128)
    objective_id: str = Field(min_length=1, max_length=128)
    question_type: Literal["choice"] = "choice"
    prompt: str = Field(max_length=practice_authoring.MAX_PROMPT * 2)
    options: list[OptionInput] = Field(max_length=practice_authoring.MAX_OPTIONS * 2)
    explanation: str = Field(max_length=practice_authoring.MAX_EXPLANATION * 2)
    hints: list[Annotated[str, Field(max_length=practice_authoring.MAX_HINT * 2)]] = Field(
        default_factory=list, max_length=practice_authoring.MAX_HINTS + 2
    )
    difficulty: str | None = Field(default=None, max_length=16)
    source: SourceInput | None = None


def _service():
    return mastery_path.get_learning_service()


def _check_ids(*values: str) -> None:
    for value in values:
        if value and not _ID.fullmatch(value):
            raise HTTPException(status_code=404, detail="Not found")


async def _run(func) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(func)
    except practice_authoring.AuthoringError as exc:
        raise HTTPException(
            status_code=exc.status,
            detail={"code": exc.code, "field": exc.field, "message": str(exc)},
        ) from exc
    except practice.PracticeUnavailable as exc:
        raise HTTPException(
            status_code=409, detail={"code": exc.code, "message": str(exc)}
        ) from exc
    except practice.PracticeError as exc:
        for kind, status in _STATUS:
            if isinstance(exc, kind):
                raise HTTPException(status_code=status, detail=str(exc)) from exc
        raise


@router.get("/overview")
async def practice_overview() -> dict[str, Any]:
    """Due reviews and the recommended objective, from the learner's own records."""

    return await _run(lambda: practice.overview(_service()))


@router.post("/start")
async def start_practice(body: StartPracticeRequest) -> dict[str, Any]:
    if bool(body.path_id) != bool(body.objective_id):
        raise HTTPException(status_code=422, detail="path_id and objective_id go together")
    _check_ids(body.path_id, body.objective_id, body.previous_path_id, body.previous_session_id)
    return await _run(
        lambda: practice.start(
            _service(),
            path_id=body.path_id,
            objective_id=body.objective_id,
            previous_path_id=body.previous_path_id,
            previous_session_id=body.previous_session_id,
        )
    )


@router.get("/sessions/{path_id}/{session_id}")
async def get_practice_session(path_id: str, session_id: str) -> dict[str, Any]:
    _check_ids(path_id, session_id)
    return await _run(lambda: practice.get_session(_service(), path_id, session_id))


@router.post("/sessions/{path_id}/{session_id}/answer")
async def answer_practice(path_id: str, session_id: str, body: AnswerRequest) -> dict[str, Any]:
    _check_ids(path_id, session_id)
    return await _run(
        lambda: practice.submit_answer(
            _service(), path_id=path_id, session_id=session_id, answer=body.answer
        )
    )


@router.post("/sessions/{path_id}/{session_id}/hint")
async def request_hint(path_id: str, session_id: str, body: HintRequest) -> dict[str, Any]:
    """Reveal one learner-authored hint. Not an attempt; changes no learning record."""

    _check_ids(path_id, session_id)
    return await _run(
        lambda: practice.reveal_hint(
            _service(), path_id=path_id, session_id=session_id, level=body.level
        )
    )


@router.post("/items", status_code=201)
async def create_practice_item(body: AuthorRequest) -> dict[str, Any]:
    """Add a learner-authored multiple-choice question to the learner's own objective.

    Validated on the server, owned by the authenticated learner's store, and
    inert until practised: no attempt, evidence, mastery or schedule change.
    """

    _check_ids(body.path_id, body.objective_id)

    def work() -> dict[str, Any]:
        item = practice_authoring.validate_item(
            prompt=body.prompt,
            options=[(option.text, option.correct) for option in body.options],
            explanation=body.explanation,
            hints=body.hints,
            difficulty=body.difficulty,
        )
        citation = (
            practice_authoring.build_citation(
                kb_ref=body.source.kb_ref,
                document_key=body.source.document_key,
                page=body.source.page,
                quote=body.source.quote,
            )
            if body.source
            else None
        )
        created = practice_authoring.create_item(
            _service(),
            path_id=body.path_id,
            objective_id=body.objective_id,
            item=item,
            citation=citation,
        )
        return {"item": practice_authoring.public_item(created)}

    return await _run(work)


@router.get("/items")
async def list_practice_items(path_id: str, objective_id: str = "") -> dict[str, Any]:
    """The learner's authored questions: never the key, explanation or hint text."""

    _check_ids(path_id, objective_id)
    return await _run(
        lambda: {"items": practice_authoring.list_items(_service(), path_id, objective_id)}
    )


@router.delete("/items/{path_id}/{item_id}")
async def retire_practice_item(path_id: str, item_id: str) -> dict[str, Any]:
    _check_ids(path_id, item_id)

    def work() -> dict[str, Any]:
        practice_authoring.retire_item(_service(), path_id, item_id)
        return {"status": "retired"}

    return await _run(work)


# --------------------------------------------------------------------------
# AI question drafts: generated on request, reviewed and approved by the learner
# --------------------------------------------------------------------------


class PdfPagesSource(_Strict):
    kind: Literal["pdf_pages"]
    kb_ref: str = Field(min_length=1, max_length=200)
    document_key: str = Field(min_length=1, max_length=500)
    pages: list[Annotated[int, Field(ge=1, le=100000)]] = Field(
        min_length=1, max_length=question_drafting.MAX_PAGES
    )
    focus: str = Field(default="", max_length=question_drafting.MAX_FOCUS_CHARS * 2)


class NotebookBlockSource(_Strict):
    kind: Literal["notebook_block"]
    doc_id: str = Field(min_length=1, max_length=64)
    block_id: str = Field(min_length=1, max_length=80)
    focus: str = Field(default="", max_length=question_drafting.MAX_FOCUS_CHARS * 2)


class GenerateDraftsRequest(_Strict):
    path_id: str = Field(min_length=1, max_length=128)
    objective_id: str = Field(min_length=1, max_length=128)
    language: str = Field(min_length=2, max_length=16)
    count: int = Field(default=3, ge=1, le=question_drafting.MAX_QUESTIONS)
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")
    source: Annotated[PdfPagesSource | NotebookBlockSource, Field(discriminator="kind")]


class EvidenceInput(_Strict):
    page: int = Field(ge=1, le=100000)
    quote: str = Field(min_length=1, max_length=practice_authoring.MAX_QUOTE * 2)


class UpdateDraftRequest(_Strict):
    revision: int = Field(ge=1)
    objective_id: str = Field(min_length=1, max_length=128)
    prompt: str = Field(max_length=practice_authoring.MAX_PROMPT * 2)
    options: list[OptionInput] = Field(max_length=practice_authoring.MAX_OPTIONS * 2)
    explanation: str = Field(max_length=practice_authoring.MAX_EXPLANATION * 2)
    hints: list[Annotated[str, Field(max_length=practice_authoring.MAX_HINT * 2)]] = Field(
        default_factory=list, max_length=practice_authoring.MAX_HINTS + 2
    )
    difficulty: str | None = Field(default=None, max_length=16)
    evidence: list[EvidenceInput] = Field(min_length=1, max_length=3)


class ApproveDraftRequest(_Strict):
    revision: int | None = Field(default=None, ge=1)


@router.get("/drafting/status")
async def drafting_status() -> dict[str, Any]:
    """Whether AI drafting is enabled here. Reads configuration; contacts no provider."""

    return question_drafting.drafting_status()


@router.get("/drafting/objectives")
async def drafting_objectives() -> dict[str, Any]:
    """The learner's own objectives a draft can be filed under (names only)."""

    return await _run(lambda: {"objectives": question_drafting.list_objectives(_service())})


@router.post("/drafts/generate", status_code=201)
async def generate_drafts(body: GenerateDraftsRequest) -> dict[str, Any]:
    """Draft questions from a source the learner can read. Nothing is published."""

    _check_ids(body.path_id, body.objective_id)
    source = body.source
    if isinstance(source, PdfPagesSource):

        def resolve():
            return question_drafting.resolve_pdf_pages(
                source.kb_ref, source.document_key, source.pages, focus=source.focus
            )

    else:

        def resolve():
            return question_drafting.resolve_notebook_block(
                source.doc_id, source.block_id, focus=source.focus
            )

    try:
        return await question_drafting.generate_drafts(
            _service(),
            path_id=body.path_id,
            objective_id=body.objective_id,
            language=body.language,
            count=body.count,
            request_id=body.request_id,
            resolve_source=resolve,
        )
    except practice_authoring.AuthoringError as exc:
        raise HTTPException(
            status_code=exc.status,
            detail={"code": exc.code, "field": exc.field, "message": str(exc)},
        ) from exc


@router.get("/drafts")
async def list_drafts(path_id: str, include_closed: bool = False) -> dict[str, Any]:
    _check_ids(path_id)
    return await _run(
        lambda: {
            "drafts": question_drafting.list_drafts(
                _service(), path_id, include_closed=include_closed
            )
        }
    )


@router.patch("/drafts/{path_id}/{draft_id}")
async def update_draft(path_id: str, draft_id: str, body: UpdateDraftRequest) -> dict[str, Any]:
    _check_ids(path_id, draft_id, body.objective_id)
    return await _run(
        lambda: {
            "draft": question_drafting.update_draft(
                _service(),
                path_id=path_id,
                draft_id=draft_id,
                expected_revision=body.revision,
                prompt=body.prompt,
                options=[(option.text, option.correct) for option in body.options],
                explanation=body.explanation,
                hints=body.hints,
                difficulty=body.difficulty,
                objective_id=body.objective_id,
                evidence=[(row.page, row.quote) for row in body.evidence],
            )
        }
    )


@router.post("/drafts/{path_id}/{draft_id}/approve")
async def approve_draft(path_id: str, draft_id: str, body: ApproveDraftRequest) -> dict[str, Any]:
    """Publish a reviewed draft as a practice question. Not an attempt; no mastery change."""

    _check_ids(path_id, draft_id)
    return await _run(
        lambda: question_drafting.approve_draft(
            _service(), path_id=path_id, draft_id=draft_id, expected_revision=body.revision
        )
    )


@router.post("/drafts/{path_id}/{draft_id}/reject")
async def reject_draft(path_id: str, draft_id: str) -> dict[str, Any]:
    _check_ids(path_id, draft_id)
    return await _run(
        lambda: {"draft": question_drafting.reject_draft(_service(), path_id, draft_id)}
    )


@router.delete("/drafts/{path_id}/{draft_id}")
async def delete_draft(path_id: str, draft_id: str) -> dict[str, Any]:
    _check_ids(path_id, draft_id)

    def work() -> dict[str, Any]:
        question_drafting.delete_draft(_service(), path_id, draft_id)
        return {"status": "deleted"}

    return await _run(work)
