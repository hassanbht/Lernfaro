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
from deeptutor.learning import practice, practice_authoring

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
