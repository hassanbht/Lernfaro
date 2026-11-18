"""Course Factory practice: evidence resolution, provenance and revision pinning.

These tests exercise the real resolution rules over constructed aggregates: no
PDF, no provider and no HTTP. What they prove is which concept and which
evidence a draft may use, what the readiness view reports from persisted state,
and that an approval pinned to an older course revision is refused. The live
browser suite covers the PDF, provider and HTTP path end to end.

Nothing here asserts educational quality, and nothing here fakes evidence: the
citations these aggregates carry are the same shape the course service writes
after it has verified a quote.
"""

from __future__ import annotations

import pytest

from deeptutor.learning import practice as practice_module
from deeptutor.learning import question_drafting as drafting
from deeptutor.learning.course_factory import practice as course_practice
from deeptutor.learning.course_factory.models import (
    Course,
    CourseOutline,
    CourseRevision,
    Evidence,
    OutlineConcept,
    OutlineModule,
    OutlineObjective,
    SourcePin,
)
from deeptutor.learning.models import (
    CourseConceptRef,
    KnowledgePoint,
    LearningModule,
    LearningProgress,
    PracticeItem,
    PendingOption,
    QuestionDraft,
)

DIGEST = "a" * 64


def _evidence(evidence_id: str, page: int, *, verified: bool = True, document: str = "notes.pdf"):
    return Evidence(
        id=evidence_id,
        kb_ref="kb1",
        document_key=document,
        page=page,
        quote=f"quote {evidence_id}",
        verified=verified,
    )


def _course(
    *,
    concept_id: str = "c1",
    evidence: list[Evidence] | None = None,
    modules: list[OutlineModule] | None = None,
    published: bool = True,
) -> Course:
    if modules is None:
        modules = [
            OutlineModule(
                id="m1",
                title="Module one",
                order=0,
                objectives=[OutlineObjective(id="o1", text="Explain glycolysis", concept_ids=[concept_id])],
                concepts=[
                    OutlineConcept(id=concept_id, name="Glycolysis", evidence_ids=[]),
                ],
            )
        ]
    revision = CourseRevision(
        number=1,
        state="published" if published else "approved",
        outline=CourseOutline(title="Course", modules=modules),
        evidence=evidence if evidence is not None else [_evidence("e1", 1), _evidence("e2", 2)],
        published_at=1.0 if published else 0.0,
    )
    return Course(
        id="course_1",
        title="Course",
        state="published" if published else "ready_for_publication",
        sources=[
            SourcePin(
                kb_ref="kb1",
                document_key="notes.pdf",
                title="Notes",
                source_digest=DIGEST,
                page_count=10,
            )
        ],
        current_revision=1,
        published_revision=1 if published else 0,
        revisions=[revision],
    )


def _kp(kp_id: str = "p1", *, module_id: str = "m1", concept_id: str = "c1") -> KnowledgePoint:
    return KnowledgePoint(
        id=kp_id,
        name="Glycolysis",
        type="concept",
        module_id="course_1_m0",
        course_id="course_1",
        course_module_id=module_id,
        course_concept_id=concept_id,
    )


def _progress(
    *,
    items: list[PracticeItem] | None = None,
    drafts: list[QuestionDraft] | None = None,
    revision: int = 1,
    kps: list[KnowledgePoint] | None = None,
) -> LearningProgress:
    kps = kps if kps is not None else [_kp()]
    return LearningProgress(
        book_id="course-course_1",
        source_course_id="course_1",
        source_course_revision=revision,
        modules=[
            LearningModule(
                id="course_1_m0",
                name="Module one",
                order=0,
                knowledge_points=kps,
            )
        ],
        practice_items=items or [],
        question_drafts=drafts or [],
    )


class _Learning:
    """The one collaborator readiness needs: a store that returns a path."""

    def __init__(self, progress: LearningProgress | None) -> None:
        self.store = self
        self._progress = progress

    def load(self, _path_id: str):
        return self._progress

    def list_interactions(self, _path_id: str, limit: int = 0):
        return []


def _item(*, revision: int = 1, item_id: str = "item1") -> PracticeItem:
    return PracticeItem(
        item_id=item_id,
        knowledge_point_id="p1",
        prompt="Which process splits glucose?",
        options=[
            PendingOption(label="A", body="Glycolysis"),
            PendingOption(label="B", body="The Krebs cycle"),
        ],
        expected_label="A",
        explanation="Glycolysis splits glucose in the cytoplasm.",
        hints=["Re-read page 1."],
        difficulty="easy",
        origin="learner_approved_ai_draft",
        course_context={
            "course_id": "course_1",
            "course_revision": revision,
            "course_module_id": "m1",
            "course_concept_id": "c1",
        },
    )


def _draft(*, draft_id: str = "d1", context: dict | None = None) -> QuestionDraft:
    return QuestionDraft(
        draft_id=draft_id,
        batch_id="batch1",
        knowledge_point_id="p1",
        language="en",
        prompt="Which process splits glucose?",
        options=[{"text": "Glycolysis", "correct": True}],
        explanation="Glycolysis splits glucose.",
        hints=["h1", "h2"],
        evidence=[],
        course_context=context
        if context is not None
        else {
            "course_id": "course_1",
            "course_revision": 1,
            "course_module_id": "m1",
            "course_concept_id": "c1",
        },
    )


# ---------------------------------------------------------------------------
# Evidence resolution
# ---------------------------------------------------------------------------


def test_a_concept_resolves_to_its_own_verified_evidence():
    target = course_practice.resolve_target(_course(), "m1", "c1")
    assert [item.id for item in target.evidence] == ["e1", "e2"]
    assert target.pages == [1, 2]
    assert target.pin.source_digest == DIGEST
    assert "Explain glycolysis" in target.objective_name


def test_unverified_evidence_is_not_usable():
    course = _course(evidence=[_evidence("e1", 1, verified=False)])
    with pytest.raises(course_practice.CoursePracticeError) as excinfo:
        course_practice.resolve_target(course, "m1", "c1")
    assert excinfo.value.code == "insufficient_evidence"


def test_a_concept_supported_by_two_documents_fails_closed():
    course = _course(
        evidence=[_evidence("e1", 1), _evidence("e2", 2, document="other.pdf")],
    )
    course.sources.append(
        SourcePin(
            kb_ref="kb1",
            document_key="other.pdf",
            title="Other",
            source_digest="b" * 64,
            page_count=4,
        )
    )
    with pytest.raises(course_practice.CoursePracticeError) as excinfo:
        course_practice.resolve_target(course, "m1", "c1")
    assert excinfo.value.code == "ambiguous_evidence"


def test_a_duplicated_concept_id_is_ambiguous():
    modules = [
        OutlineModule(
            id="m1",
            title="One",
            order=0,
            concepts=[OutlineConcept(id="c1", name="Glycolysis")],
        ),
        OutlineModule(
            id="m2",
            title="Two",
            order=1,
            concepts=[OutlineConcept(id="c1", name="Glycolysis again")],
        ),
    ]
    course = _course(modules=modules)
    with pytest.raises(course_practice.CoursePracticeError) as excinfo:
        course_practice.resolve_target(course, "m1", "c1")
    assert excinfo.value.code == "ambiguous_concept"


def test_an_unknown_concept_or_module_is_not_found():
    course = _course()
    with pytest.raises(course_practice.CoursePracticeError) as missing_module:
        course_practice.resolve_target(course, "m9", "c1")
    assert missing_module.value.status == 404
    with pytest.raises(course_practice.CoursePracticeError) as missing_concept:
        course_practice.resolve_target(course, "m1", "c9")
    assert missing_concept.value.status == 404


def test_an_unpublished_course_cannot_be_drafted_for():
    with pytest.raises(course_practice.CoursePracticeError) as excinfo:
        course_practice.resolve_target(_course(published=False), "m1", "c1")
    assert excinfo.value.code == "not_published"
    assert excinfo.value.status == 404


def test_evidence_beyond_the_page_budget_is_reported_not_dropped_silently():
    course = _course(
        evidence=[_evidence(f"e{index}", index) for index in range(1, 6)],
    )
    target = course_practice.resolve_target(course, "m1", "c1")
    assert target.pages == [1, 2, 3]
    assert target.omitted_pages == [4, 5]


# ---------------------------------------------------------------------------
# Stable identity
# ---------------------------------------------------------------------------


def test_the_knowledge_point_is_resolved_through_its_stable_ref():
    assert course_practice.knowledge_point_for(_progress(), "course_1", "m1", "c1").id == "p1"


def test_a_concept_identity_from_another_module_does_not_match():
    with pytest.raises(course_practice.CoursePracticeError) as excinfo:
        course_practice.knowledge_point_for(_progress(), "course_1", "m2", "c1")
    assert excinfo.value.code == "concept_not_learnable"


def test_two_knowledge_points_claiming_one_concept_are_ambiguous():
    progress = _progress(kps=[_kp("p1"), _kp("p2")])
    with pytest.raises(course_practice.CoursePracticeError) as excinfo:
        course_practice.knowledge_point_for(progress, "course_1", "m1", "c1")
    assert excinfo.value.code == "ambiguous_concept"


def test_a_knowledge_point_without_a_ref_is_never_matched_by_name():
    kp = KnowledgePoint(id="p1", name="Glycolysis", type="concept", module_id="course_1_m0")
    progress = _progress(kps=[kp])
    with pytest.raises(course_practice.CoursePracticeError):
        course_practice.knowledge_point_for(progress, "course_1", "m1", "c1")


def test_a_partial_course_concept_ref_is_refused_by_the_model():
    with pytest.raises(ValueError):
        CourseConceptRef(course_id="course_1", course_module_id="m1", course_concept_id="")


# ---------------------------------------------------------------------------
# Readiness
# ---------------------------------------------------------------------------


def _unit(report: dict, concept_id: str = "c1") -> dict:
    return next(unit for unit in report["units"] if unit["concept_id"] == concept_id)


def test_readiness_reports_absence_of_practice_without_inventing_coverage():
    report = course_practice.readiness(_course(), _Learning(None))
    unit = _unit(report)
    assert unit["state"] == course_practice.STATE_NO_PRACTICE
    assert unit["evidence_count"] == 2
    assert report["with_published"] == 0
    assert report["path_exists"] is False


def test_a_pending_draft_is_not_counted_as_coverage():
    report = course_practice.readiness(_course(), _Learning(_progress(drafts=[_draft()])))
    unit = _unit(report)
    assert unit["state"] == course_practice.STATE_DRAFT_PENDING
    assert report["with_published"] == 0
    assert report["awaiting_review"] == 1


def test_a_published_item_for_the_current_revision_is_coverage():
    report = course_practice.readiness(_course(), _Learning(_progress(items=[_item()])))
    assert _unit(report)["state"] == course_practice.STATE_PUBLISHED
    assert report["with_published"] == 1


def test_an_item_pinned_to_an_older_revision_needs_review_not_coverage():
    report = course_practice.readiness(
        _course(), _Learning(_progress(items=[_item(revision=1)], revision=2))
    )
    unit = _unit(report)
    assert unit["state"] == course_practice.STATE_NEEDS_REVISION_REVIEW
    assert report["with_published"] == 0
    assert report["needs_revision_review"] == 1


def test_a_concept_without_verified_evidence_reports_no_evidence():
    course = _course(evidence=[_evidence("e1", 1, verified=False)])
    assert _unit(course_practice.readiness(course, _Learning(None)))["state"] == (
        course_practice.STATE_NO_EVIDENCE
    )


def test_readiness_ignores_another_courses_items():
    other = _item()
    other.course_context = {**other.course_context, "course_id": "course_2"}
    report = course_practice.readiness(_course(), _Learning(_progress(items=[other])))
    assert report["with_published"] == 0


# ---------------------------------------------------------------------------
# Revision pinning
# ---------------------------------------------------------------------------


class _StubCourseStore:
    def __init__(self, course: Course | None, error: Exception | None = None) -> None:
        self.course = course
        self.error = error

    def load(self, _course_id: str):
        if self.error is not None:
            raise self.error
        return self.course


def test_a_current_revision_passes_revalidation():
    context = {"course_id": "course_1", "course_revision": 1}
    assert course_practice.require_current_revision(context, _StubCourseStore(_course())) == context


def test_a_stale_revision_is_refused():
    context = {"course_id": "course_1", "course_revision": 1}
    moved = _course()
    moved.published_revision = 2
    with pytest.raises(course_practice.CoursePracticeError) as excinfo:
        course_practice.require_current_revision(context, _StubCourseStore(moved))
    assert excinfo.value.code == "stale_revision"
    assert excinfo.value.status == 409


def test_a_course_that_is_gone_is_refused_without_leaking_why():
    with pytest.raises(course_practice.CoursePracticeError) as excinfo:
        course_practice.require_current_revision(
            {"course_id": "course_1", "course_revision": 1}, _StubCourseStore(None, KeyError("x"))
        )
    assert excinfo.value.code == "course_unavailable"


def test_approval_checks_the_course_revision_before_touching_the_source(monkeypatch):
    """The revision guard runs first, so a stale approval never reaches the PDF."""

    progress = _progress(drafts=[_draft()])
    service = _Learning(progress)

    def refuse(context):
        raise course_practice.CoursePracticeConflict(
            "stale_revision", "The course was revised after this draft was generated."
        )

    monkeypatch.setattr(course_practice, "require_current_revision", refuse)
    with pytest.raises(course_practice.CoursePracticeError) as excinfo:
        drafting.approve_draft(service, path_id="course-course_1", draft_id="d1", expected_revision=None)
    assert excinfo.value.code == "stale_revision"


# ---------------------------------------------------------------------------
# Learner availability
# ---------------------------------------------------------------------------


def test_a_revision_stale_item_leaves_the_practice_bank():
    progress = _progress(items=[_item(revision=1)], revision=2)
    bank, stale = practice_module._bank(_Learning(progress), progress, "course-course_1")
    assert bank == {}
    assert "p1" in stale
