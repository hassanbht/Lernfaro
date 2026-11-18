"""Approval is refused when the draft's pinned source is gone or unreadable.

Phase 4.16.6 proved the happy path (generate -> review -> approve -> published
item) and relied on unit tests for the refusals. These are integration tests
over the real ``approve_draft`` transaction and a real ``LearningStore``: the
source is unresolvable, so nothing may be published, no citation may reach a
learner, and unrelated drafts must be left exactly as they were.

``approve_draft`` re-resolves the pinned source through the multi-user
knowledge-access layer, which requires an authenticated identity. The tests
therefore bind a learner identity (via the shared ``mu_isolated_root`` /
``as_user`` fixtures) before calling it. Production authorization is not
weakened: an unset context still raises ``MissingIdentityError``.
"""

from __future__ import annotations

import pytest

from deeptutor.learning import question_drafting
from deeptutor.learning.models import (
    LearningProgress,
    QuestionDraft,
    QuestionDraftOption,
)
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import LearningStore

PATH = "topic_stale_approval"


def _draft(draft_id: str, *, document_key: str = "missing.pdf", page: int = 1) -> QuestionDraft:
    return QuestionDraft(
        draft_id=draft_id,
        batch_id="batch-1",
        knowledge_point_id=f"{PATH}_m0_kp0",
        language="en",
        prompt="Which statement does the source make?",
        options=[
            QuestionDraftOption(text="A statement from the source.", correct=True),
            QuestionDraftOption(text="A statement from elsewhere.", correct=False),
        ],
        explanation="The first option restates the page.",
        hints=["Re-read the page."],
        difficulty="easy",
        evidence=[
            {
                "ref": {
                    "kb_ref": "account:kb:no-such-library",
                    "document_key": document_key,
                    "page_index": page - 1,
                    "page_label": str(page),
                },
                "quote": "A statement from the source.",
            }
        ],
        source={
            "kind": "pdf_pages",
            "kb_ref": "account:kb:no-such-library",
            "document_key": document_key,
            "pages": [page],
            "source_digest": "0" * 64,
        },
        status="needs_review",
        revision=1,
    )


@pytest.fixture
def service(tmp_path, mu_isolated_root) -> LearningService:
    return LearningService(LearningStore(root=tmp_path))


def _path(service: LearningService, drafts: list[QuestionDraft]) -> LearningProgress:
    progress = LearningProgress(book_id=PATH, name="Stale approval")
    progress.question_drafts = drafts
    service.store.save(progress)
    return progress


def _approve(service, path_id: str, draft_id: str, expected_revision=None):
    return question_drafting.approve_draft(
        service, path_id=path_id, draft_id=draft_id, expected_revision=expected_revision
    )


def test_approval_refuses_a_source_that_no_longer_resolves(service, mu_isolated_root, as_user):
    _path(service, [_draft("draft-gone")])

    with as_user("learner"):
        with pytest.raises(question_drafting.DraftingConflict) as refusal:
            _approve(service, PATH, "draft-gone", None)
    assert refusal.value.code == "stale_source"

    stored = service.store.load(PATH)
    assert stored is not None
    # Nothing was published, and the draft is closed as stale rather than left
    # approvable, so a second attempt cannot succeed later by accident.
    assert stored.practice_items == []
    assert [draft.status for draft in stored.question_drafts] == ["stale_source"]
    assert stored.question_drafts[0].approved_item_id == ""


def test_a_repeated_approval_still_publishes_nothing(service, mu_isolated_root, as_user):
    _path(service, [_draft("draft-gone")])

    for _attempt in range(2):
        with as_user("learner"):
            with pytest.raises(question_drafting.DraftingConflict):
                _approve(service, PATH, "draft-gone", None)
        stored = service.store.load(PATH)
        assert stored is not None
        assert stored.practice_items == []


def test_an_unreachable_page_locator_is_refused_too(service, mu_isolated_root, as_user):
    _path(service, [_draft("draft-page", page=99)])

    with as_user("learner"):
        with pytest.raises(question_drafting.DraftingConflict) as refusal:
            _approve(service, PATH, "draft-page", None)
    assert refusal.value.code == "stale_source"
    stored = service.store.load(PATH)
    assert stored is not None and stored.practice_items == []


def test_a_stale_refusal_leaves_unrelated_drafts_untouched(service, mu_isolated_root, as_user):
    """A refusal is scoped to the draft that cited the gone source."""

    _path(
        service,
        [
            _draft("draft-gone", document_key="missing.pdf"),
            _draft("draft-other", document_key="also-missing.pdf"),
        ],
    )

    with as_user("learner"):
        with pytest.raises(question_drafting.DraftingConflict):
            _approve(service, PATH, "draft-gone", None)

    stored = service.store.load(PATH)
    assert stored is not None
    statuses = {draft.draft_id: draft.status for draft in stored.question_drafts}
    assert statuses == {"draft-gone": "stale_source", "draft-other": "needs_review"}
    # No attempt, evidence or schedule record was created either.
    assert stored.quiz_attempts == []
    assert stored.repetition_states == {}
