"""Learner-authored practice questions, hints and PDF citations (Phase 4.15.1).

Runs over a real LearningStore, a real LearningService and a real synthetic PDF.
Knowledge-base visibility is the only thing faked: the resolver maps one
knowledge base (``kb1``) to a temp file and returns ``None`` for anything else,
which is exactly how a foreign or missing KB looks to the learner.
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pymupdf
import pytest

from deeptutor.api.routers.mastery_practice import router
from deeptutor.learning import practice
from deeptutor.learning import practice_authoring as authoring
from deeptutor.learning.models import InteractionStatus
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import LearningStore
from deeptutor.learning.tests.test_practice import (
    PATH,
    _make_path,
    _seed_bank,
)

PAGE_ONE = "Photosynthesis happens in the chloroplast of a plant cell."
PAGE_TWO = "The Krebs cycle runs in the mitochondrial matrix and releases carbon dioxide."
EXPLANATION = "Cellular respiration finishes the breakdown of glucose inside mitochondria."
HINT_ONE = "Think about which organelle is called the powerhouse of the cell."
HINT_TWO = "Respiration, unlike photosynthesis, happens in the organelle with a double membrane."
BASE = "/api/mastery-paths/practice"


def _write_pdf(path: Path, pages: list[str]) -> None:
    document = pymupdf.open()
    for text in pages:
        page = document.new_page()
        page.insert_text((72, 72), text, fontsize=11)
    document.save(path)
    document.close()


@pytest.fixture
def service(tmp_path):
    return LearningService(LearningStore(root=tmp_path / "store"))


@pytest.fixture
def pdf(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "notes.pdf"
    _write_pdf(path, [PAGE_ONE, PAGE_TWO, "Closing remarks."])

    def resolve(kb_ref: str, document_key: str):
        if kb_ref == "kb1" and document_key == "notes.pdf" and path.exists():
            return path
        return None

    monkeypatch.setattr("deeptutor.multi_user.knowledge_access.resolve_kb_document_path", resolve)
    return path


def _item(**overrides):
    values = dict(
        prompt="Where does the Krebs cycle take place?",
        options=[("Mitochondrial matrix", True), ("Chloroplast stroma", False), ("Nucleus", False)],
        explanation=EXPLANATION,
        hints=[HINT_ONE, HINT_TWO],
        difficulty="medium",
    )
    values.update(overrides)
    return authoring.validate_item(**values)


def _publish(service, objective="kp1", citation=None, **overrides):
    return authoring.create_item(
        service, path_id=PATH, objective_id=objective, item=_item(**overrides), citation=citation
    )


def _state(service):
    progress = service.store.load(PATH)
    return (
        len(progress.quiz_attempts),
        dict(progress.mastery_levels),
        {k: v.model_dump() for k, v in progress.repetition_states.items()},
        len(progress.learning_evidence),
        [t.model_dump() for t in progress.review_queue],
    )


def _label(session, body):
    return next(o["label"] for o in session["question"]["options"] if o["body"] == body)


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------


def test_a_valid_item_gets_positional_labels_and_one_key():
    item = _item()
    assert [o.label for o in item.options] == ["A", "B", "C"]
    assert item.expected_label == "A"
    assert item.hints == [HINT_ONE, HINT_TWO]


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"prompt": "  "}, "prompt_invalid"),
        ({"prompt": "x" * 1501}, "prompt_invalid"),
        ({"explanation": ""}, "explanation_invalid"),
        ({"options": [("Only one", True)]}, "option_count"),
        ({"options": [(f"o{i}", i == 0) for i in range(7)]}, "option_count"),
        ({"options": [("A thing", True), ("a  THING", False)]}, "duplicate_options"),
        ({"options": [("One", False), ("Two", False)]}, "need_one_correct"),
        ({"options": [("One", True), ("Two", True)]}, "need_one_correct"),
        ({"options": [("One", True), ("", False)]}, "option_invalid"),
        ({"difficulty": "extreme"}, "difficulty_invalid"),
        ({"hints": [HINT_ONE, HINT_ONE]}, "hint_invalid"),
        ({"hints": [HINT_ONE, HINT_TWO, "third"]}, "hint_invalid"),
        ({"hints": [""]}, "hint_invalid"),
    ],
)
def test_invalid_items_are_rejected_with_a_stable_code(overrides, code):
    with pytest.raises(authoring.AuthoringError) as caught:
        _item(**overrides)
    assert caught.value.code == code


@pytest.mark.parametrize(
    "hint",
    [
        "It happens in the Mitochondrial matrix.",
        "mitochondrial   MATRIX is where to look",
        "The answer is A.",
        "Choose option a.",
        "Cellular respiration finishes the breakdown of glucose inside mitochondria.",
    ],
)
def test_hints_that_reveal_the_answer_are_rejected(hint):
    with pytest.raises(authoring.AuthoringError) as caught:
        _item(hints=[hint])
    assert caught.value.code == "hint_reveals_answer"


def test_hint_check_is_conservative_and_not_a_semantic_proof():
    assert _item(hints=["Which organelle runs aerobic respiration?"]).hints
    # A paraphrase is NOT detected: string checks cannot prove non-disclosure.
    assert _item(hints=["It is the compartment inside the energy organelle."]).hints


# --------------------------------------------------------------------------
# Creation does not touch learning state
# --------------------------------------------------------------------------


def test_publishing_a_question_changes_no_attempt_mastery_or_schedule(service):
    _make_path(service)
    _seed_bank(service, results=(True,))
    before = _state(service)

    created = _publish(service)

    assert _state(service) == before
    assert created.origin == "learner_authored"
    assert created.citation == {}
    assert service.store.get_active_interaction(PATH) is None


def test_duplicates_unknown_objectives_and_missing_paths_are_refused(service):
    _make_path(service)
    _publish(service)
    with pytest.raises(authoring.AuthoringConflict) as dup:
        _publish(service)
    assert dup.value.code == "duplicate_item"
    with pytest.raises(authoring.AuthoringNotFound) as unknown:
        _publish(service, objective="nope")
    assert unknown.value.code == "objective_not_found"
    with pytest.raises(authoring.AuthoringNotFound):
        authoring.create_item(
            service, path_id="missing", objective_id="kp1", item=_item(), citation=None
        )


def test_per_objective_limit(service, monkeypatch):
    _make_path(service)
    monkeypatch.setattr(authoring, "MAX_ITEMS_PER_OBJECTIVE", 2)
    _publish(service, prompt="one?")
    _publish(service, prompt="two?")
    with pytest.raises(authoring.AuthoringConflict) as caught:
        _publish(service, prompt="three?")
    assert caught.value.code == "item_limit"


def test_management_view_never_carries_key_explanation_or_hint_text(service):
    _make_path(service)
    _publish(service)
    text = json.dumps(authoring.list_items(service, PATH))
    for secret in (EXPLANATION, HINT_ONE, HINT_TWO, "expected", "Mitochondrial matrix"):
        assert secret not in text
    assert authoring.list_items(service, PATH)[0]["hint_count"] == 2


def test_retiring_an_item_removes_it_from_practice(service):
    _make_path(service)
    item = _publish(service)
    assert practice.start(service)["session"] is not None
    service.abandon_active_question(PATH)
    authoring.retire_item(service, PATH, item.item_id)
    assert authoring.list_items(service, PATH) == []
    assert practice.start(service)["session"] is None
    with pytest.raises(authoring.AuthoringNotFound):
        authoring.retire_item(service, PATH, item.item_id)


# --------------------------------------------------------------------------
# Availability and practice
# --------------------------------------------------------------------------


def test_due_objective_without_a_question_is_explained_then_becomes_practicable(service):
    from deeptutor.learning.tests.test_practice import _make_due

    _make_path(service)
    _seed_bank(service, results=(True,))
    _make_due(service)
    with service.store._connect() as conn:
        conn.execute("DELETE FROM mastery_interactions WHERE path_id = ?", (PATH,))
        conn.commit()

    overview = practice.overview(service)
    assert overview["due"][0]["availability"] == "needs_question"
    assert overview["due"][0]["practicable"] is False
    assert [t["objective_id"] for t in overview["authorable"]] == ["kp1"]
    with pytest.raises(practice.PracticeNoQuestion):
        practice.start(service, path_id=PATH, objective_id="kp1")
    due_before = overview["due"][0]["due_at"]
    state_before = _state(service)

    _publish(service)

    overview = practice.overview(service)
    assert overview["due"][0]["availability"] == "ready"
    assert overview["due"][0]["due_at"] == due_before  # the due record is untouched
    assert _state(service) == state_before
    session = practice.start(service)["session"]
    assert session["kind"] == "due_review"
    assert session["origin"] == "learner_authored"


def test_an_untouched_objective_becomes_practicable_after_authoring(service):
    _make_path(service)
    assert practice.start(service)["session"] is None
    assert [t["availability"] for t in practice.overview(service)["authorable"]] == [
        "needs_question"
    ]
    _publish(service)
    session = practice.start(service)["session"]
    assert session["objective"]["id"] == "kp1"
    assert session["difficulty"]["reason_key"] == "noEvidence"
    assert session["evidence"] == {"attempts": 0, "strength": "limited"}


def test_tutor_question_marks_the_path_as_blocked(service):
    from deeptutor.learning.tests.test_practice import _question

    _make_path(service)
    _publish(service)
    service.register_question(PATH, _question(prompt="tutor"), session_id="chat-9")
    assert practice.overview(service)["blocked_paths"] == [PATH]


def test_session_payload_keeps_key_explanation_and_hint_text_server_side(service):
    _make_path(service)
    _publish(service)
    session = practice.start(service)["session"]
    for payload in (session, practice.get_session(service, PATH, session["session_id"])):
        text = json.dumps(payload)
        for secret in (EXPLANATION, HINT_ONE, HINT_TWO, "expected_answer", "explanation"):
            assert secret not in text
        assert payload["hints"] == {"available": 2, "revealed": []}
        assert payload["origin"] == "learner_authored"
        assert payload["citation"] is None


# --------------------------------------------------------------------------
# Hints
# --------------------------------------------------------------------------


def _hint(service, session, level):
    return practice.reveal_hint(
        service, path_id=PATH, session_id=session["session_id"], level=level
    )


def test_hints_reveal_in_order_idempotently_and_change_no_learning_record(service):
    _make_path(service)
    _seed_bank(service, results=(True,))
    _publish(service)
    before = _state(service)
    session = practice.start(service, path_id=PATH, objective_id="kp1")["session"]

    with pytest.raises(practice.PracticeConflict):
        _hint(service, session, 2)  # not before hint 1
    first = _hint(service, session, 1)
    assert first["text"] == HINT_ONE and first["remaining"] == 1
    assert _hint(service, session, 1)["revealed"] == [HINT_ONE]  # idempotent
    second = _hint(service, session, 2)
    assert second["text"] == HINT_TWO and second["remaining"] == 0
    with pytest.raises(practice.PracticeNotFound):
        _hint(service, session, 3)

    assert _state(service) == before
    reloaded = practice.get_session(service, PATH, session["session_id"])
    assert reloaded["hints"] == {"available": 2, "revealed": [HINT_ONE, HINT_TWO]}
    assert "feedback" not in reloaded
    interaction = service.store.get_interaction(PATH, session["session_id"])
    assert interaction.status != InteractionStatus.GRADED


def test_neither_hint_contains_the_key_or_correct_option_text(service):
    _make_path(service)
    _publish(service)
    session = practice.start(service)["session"]
    texts = [_hint(service, session, 1)["text"], _hint(service, session, 2)["text"]]
    for text in texts:
        assert "mitochondrial matrix" not in text.casefold()
        assert "answer is" not in text.casefold()


def test_a_question_without_hints_offers_none_and_invents_none(service):
    _make_path(service)
    _publish(service, hints=[])
    session = practice.start(service)["session"]
    assert session["hints"] == {"available": 0, "revealed": []}
    with pytest.raises(practice.PracticeNotFound):
        _hint(service, session, 1)


def test_hints_are_refused_after_the_answer_is_graded(service):
    _make_path(service)
    _publish(service)
    session = practice.start(service)["session"]
    practice.submit_answer(
        service,
        path_id=PATH,
        session_id=session["session_id"],
        answer=_label(session, "Nucleus"),
    )
    with pytest.raises(practice.PracticeConflict):
        _hint(service, session, 1)


def test_a_hinted_answer_is_recorded_as_assisted_not_independent(service):
    _make_path(service)
    _publish(service)
    session = practice.start(service)["session"]
    _hint(service, session, 1)
    result = practice.submit_answer(
        service,
        path_id=PATH,
        session_id=session["session_id"],
        answer=_label(session, "Mitochondrial matrix"),
    )
    progress = service.store.load(PATH)
    assert result["feedback"]["outcome"] == "correct"
    assert result["feedback"]["hints_used"] == 1
    assert progress.quiz_attempts[-1].independent is False
    assert progress.learning_evidence[-1].hints_used == 1
    assert (progress.learning_evidence[-1].quality or 1.0) <= 0.6


def test_an_unhinted_correct_answer_stays_independent(service):
    _make_path(service)
    _publish(service)
    session = practice.start(service)["session"]
    practice.submit_answer(
        service,
        path_id=PATH,
        session_id=session["session_id"],
        answer=_label(session, "Mitochondrial matrix"),
    )
    assert service.store.load(PATH).quiz_attempts[-1].independent is True


def test_hint_text_is_not_exposed_by_any_mastery_progress_endpoint(service, tmp_path, monkeypatch):
    """Every learner-facing Mastery Path read path, with a hint requested."""

    from deeptutor.api.routers import mastery_path

    _make_path(service)
    _publish(service)
    session = practice.start(service)["session"]
    _hint(service, session, 1)

    monkeypatch.setattr(
        "deeptutor.api.routers.mastery_path.LearningStore",
        lambda root=None: LearningStore(root=tmp_path / "store"),
    )
    app = FastAPI()
    app.include_router(mastery_path.router, prefix="/api/mastery-paths")
    client = TestClient(app)
    seen = 0
    for url in (
        f"/api/mastery-paths/progress/{PATH}",
        f"/api/mastery-paths/progress/{PATH}/map",
        f"/api/mastery-paths/progress/{PATH}/board",
        f"/api/mastery-paths/progress/{PATH}/objectives/kp1",
        f"/api/mastery-paths/progress/{PATH}/events",
        "/api/mastery-paths/progress",
        "/api/mastery-paths/topics",
    ):
        response = client.get(url)
        if response.status_code != 200:
            continue
        seen += 1
        for secret in (HINT_ONE, HINT_TWO, EXPLANATION, "expected_answer"):
            assert secret not in response.text, (url, secret)
    assert seen >= 4


# --------------------------------------------------------------------------
# Source citations (real synthetic PDF)
# --------------------------------------------------------------------------


def test_citation_records_the_real_page_and_builds_a_viewer_link(pdf):
    citation = authoring.build_citation(
        kb_ref="kb1",
        document_key="notes.pdf",
        page=2,
        quote="Krebs cycle runs in the mitochondrial",
    )
    assert citation["ref"]["page_index"] == 1
    assert citation["quote_matched"] is True
    public = authoring.public_citation(citation)
    assert public["status"] == "available"
    assert public["page"] == 2
    assert public["url"].endswith("/files/notes.pdf#page=2")
    assert "page=2" in public["preview_url"]
    assert public["document"] == "notes.pdf"


def test_page_level_verification_rejects_the_wrong_page_and_missing_excerpts(pdf):
    with pytest.raises(authoring.AuthoringError) as wrong:
        authoring.build_citation(
            kb_ref="kb1", document_key="notes.pdf", page=1, quote="Krebs cycle runs"
        )
    assert wrong.value.code == "quote_not_on_page"
    with pytest.raises(authoring.AuthoringError) as out:
        authoring.build_citation(kb_ref="kb1", document_key="notes.pdf", page=4)
    assert out.value.code == "page_out_of_range"
    with pytest.raises(authoring.AuthoringError) as zero:
        authoring.build_citation(kb_ref="kb1", document_key="notes.pdf", page=0)
    assert zero.value.code == "page_out_of_range"


def test_foreign_missing_and_traversing_sources_are_not_citable(pdf):
    for kb, key in (
        ("someone-elses-kb", "notes.pdf"),
        ("kb1", "other.pdf"),
        ("kb1", "../notes.pdf"),
    ):
        with pytest.raises(authoring.AuthoringNotFound) as caught:
            authoring.build_citation(kb_ref=kb, document_key=key, page=1)
        assert caught.value.code == "source_unavailable"


def test_a_cited_question_is_practised_and_graded_while_the_source_is_unchanged(service, pdf):
    _make_path(service)
    citation = authoring.build_citation(
        kb_ref="kb1", document_key="notes.pdf", page=2, quote="mitochondrial matrix"
    )
    _publish(service, citation=citation)
    session = practice.start(service)["session"]
    assert session["citation"]["page"] == 2
    # Open book would defeat retrieval: no page link until the answer is graded.
    assert "url" not in session["citation"] and "preview_url" not in session["citation"]
    assert session["origin"] == "learner_authored"
    result = practice.submit_answer(
        service,
        path_id=PATH,
        session_id=session["session_id"],
        answer=_label(session, "Mitochondrial matrix"),
    )
    assert result["feedback"]["outcome"] == "correct"
    assert result["citation"]["status"] == "available"
    assert result["citation"]["url"].endswith("#page=2")
    reloaded = practice.get_session(service, PATH, session["session_id"])
    assert reloaded["citation"]["url"].endswith("#page=2")


def test_a_changed_source_invalidates_the_question_and_blocks_grading(service, pdf):
    _make_path(service)
    citation = authoring.build_citation(kb_ref="kb1", document_key="notes.pdf", page=2)
    _publish(service, citation=citation)
    session = practice.start(service)["session"]
    attempts = len(service.store.load(PATH).quiz_attempts)

    _write_pdf(pdf, [PAGE_ONE, "A different second page now.", "Closing remarks."])

    with pytest.raises(practice.PracticeSourceChanged):
        practice.submit_answer(service, path_id=PATH, session_id=session["session_id"], answer="A")
    assert len(service.store.load(PATH).quiz_attempts) == attempts
    shown = practice.get_session(service, PATH, session["session_id"])["citation"]
    assert shown["status"] == "changed" and "url" not in shown

    service.abandon_active_question(PATH)
    overview = practice.overview(service)
    assert overview["authorable"][0]["availability"] == "source_changed"
    with pytest.raises(practice.PracticeSourceChanged):
        practice.start(service, path_id=PATH, objective_id="kp1")
    assert practice.start(service)["session"] is None


def test_an_open_question_whose_source_changed_does_not_trap_the_path(service, pdf):
    _make_path(service)
    original = pdf.read_bytes()
    _publish(
        service, citation=authoring.build_citation(kb_ref="kb1", document_key="notes.pdf", page=2)
    )
    session = practice.start(service)["session"]
    _hint(service, session, 1)
    before = _state(service)

    _write_pdf(pdf, [PAGE_ONE, "A different second page now.", "Closing remarks."])
    overview = practice.overview(service)  # a read never closes anything
    assert overview["resumable"]["session_id"] == session["session_id"]

    result = practice.start(service)
    assert result["session"] is None
    assert practice.overview(service)["authorable"][0]["availability"] == "source_changed"
    closed = service.store.get_interaction(PATH, session["session_id"])
    assert closed.status == InteractionStatus.ABANDONED
    assert service.store.get_active_interaction(PATH) is None
    assert _state(service) == before
    with pytest.raises(practice.PracticeExpired):
        practice.submit_answer(service, path_id=PATH, session_id=session["session_id"], answer="A")
    with pytest.raises(practice.PracticeSourceChanged):
        practice.start(service, path_id=PATH, objective_id="kp1")

    # The same bytes again: the item is practicable, as a fresh question.
    pdf.write_bytes(original)
    again = practice.start(service, path_id=PATH, objective_id="kp1")["session"]
    assert again["session_id"] != session["session_id"]
    assert again["hints"] == {"available": 2, "revealed": []}


def test_a_selected_start_on_the_path_also_closes_an_ungradeable_open_question(service, pdf):
    _make_path(service, {"kp1": "m1", "kp2": "m1"})
    _publish(
        service, citation=authoring.build_citation(kb_ref="kb1", document_key="notes.pdf", page=2)
    )
    _publish(service, objective="kp2", prompt="Which organelle holds chlorophyll?")
    session = practice.start(service, path_id=PATH, objective_id="kp1")["session"]
    pdf.unlink()

    other = practice.start(service, path_id=PATH, objective_id="kp2")["session"]
    assert other["objective"]["id"] == "kp2"
    assert other["session_id"] != session["session_id"]
    assert (
        service.store.get_interaction(PATH, session["session_id"]).status
        == InteractionStatus.ABANDONED
    )


def test_an_open_question_with_a_readable_source_is_still_resumed(service, pdf):
    _make_path(service)
    _publish(
        service, citation=authoring.build_citation(kb_ref="kb1", document_key="notes.pdf", page=2)
    )
    session = practice.start(service)["session"]
    resumed = practice.start(service)["session"]
    assert resumed["session_id"] == session["session_id"] and resumed["resumed"] is True


def test_a_deleted_source_is_unavailable_not_cited_as_present(service, pdf):
    _make_path(service)
    citation = authoring.build_citation(kb_ref="kb1", document_key="notes.pdf", page=2)
    _publish(service, citation=citation)
    pdf.unlink()
    public = authoring.list_items(service, PATH)[0]["citation"]
    assert public["status"] == "unavailable" and "url" not in public
    assert practice.overview(service)["authorable"][0]["availability"] == "source_changed"


def test_a_source_less_question_is_labelled_learner_authored_without_a_citation(service):
    _make_path(service)
    _publish(service)
    session = practice.start(service)["session"]
    assert session["origin"] == "learner_authored"
    assert session["citation"] is None
    assert session["grounding"]["status"] == "no_source_scope"


# --------------------------------------------------------------------------
# HTTP contract
# --------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "deeptutor.api.routers.mastery_path.LearningStore",
        lambda root=None: LearningStore(root=tmp_path / "store"),
    )
    app = FastAPI()
    app.include_router(router, prefix=BASE)
    return TestClient(app)


def _body(**overrides):
    body = {
        "path_id": PATH,
        "objective_id": "kp1",
        "prompt": "Where does the Krebs cycle take place?",
        "options": [
            {"text": "Mitochondrial matrix", "correct": True},
            {"text": "Chloroplast stroma", "correct": False},
        ],
        "explanation": EXPLANATION,
        "hints": [HINT_ONE, HINT_TWO],
        "difficulty": "easy",
    }
    body.update(overrides)
    return body


def test_api_create_list_practice_hint_answer_and_retire(client, service, pdf):
    _make_path(service)
    created = client.post(
        f"{BASE}/items",
        json=_body(
            source={"kb_ref": "kb1", "document_key": "notes.pdf", "page": 2, "quote": "Krebs cycle"}
        ),
    )
    assert created.status_code == 201, created.text
    item = created.json()["item"]
    assert item["origin"] == "learner_authored" and item["citation"]["page"] == 2
    assert EXPLANATION not in json.dumps(item)

    listed = client.get(f"{BASE}/items", params={"path_id": PATH, "objective_id": "kp1"}).json()
    assert [i["item_id"] for i in listed["items"]] == [item["item_id"]]

    session = client.post(f"{BASE}/start", json={}).json()["session"]
    assert session["hints"]["available"] == 2
    url = f"{BASE}/sessions/{PATH}/{session['session_id']}"
    hint = client.post(f"{url}/hint", json={"level": 1})
    assert hint.status_code == 200 and hint.json()["text"] == HINT_ONE
    assert client.post(f"{url}/hint", json={"level": 2}).status_code == 200
    assert client.post(f"{url}/hint", json={"level": 3}).status_code == 422

    label = _label(session, "Chloroplast stroma")
    answered = client.post(f"{url}/answer", json={"answer": label}).json()
    assert answered["feedback"]["outcome"] == "incorrect"
    assert answered["feedback"]["hints_used"] == 2
    assert answered["citation"]["url"].endswith("#page=2")

    assert client.delete(f"{BASE}/items/{PATH}/{item['item_id']}").json() == {"status": "retired"}
    assert client.delete(f"{BASE}/items/{PATH}/{item['item_id']}").status_code == 404


@pytest.mark.parametrize(
    ("overrides", "status", "code"),
    [
        ({"options": [{"text": "a", "correct": True}]}, 422, "option_count"),
        ({"options": [{"text": "a"}, {"text": "b"}]}, 422, "need_one_correct"),
        (
            {"options": [{"text": "a", "correct": True}, {"text": "b", "correct": True}]},
            422,
            "need_one_correct",
        ),
        ({"options": [{"text": "a", "correct": True}, {"text": "A"}]}, 422, "duplicate_options"),
        ({"hints": ["It is Mitochondrial matrix."]}, 422, "hint_reveals_answer"),
        ({"objective_id": "nope"}, 404, "objective_not_found"),
        ({"path_id": "other"}, 404, "path_not_found"),
        (
            {"source": {"kb_ref": "kb1", "document_key": "notes.pdf", "page": 9}},
            422,
            "page_out_of_range",
        ),
        (
            {"source": {"kb_ref": "kb1", "document_key": "notes.pdf", "page": 1, "quote": "Krebs"}},
            422,
            "quote_not_on_page",
        ),
        (
            {"source": {"kb_ref": "foreign", "document_key": "notes.pdf", "page": 1}},
            404,
            "source_unavailable",
        ),
    ],
)
def test_api_rejects_invalid_authoring_with_codes(client, service, pdf, overrides, status, code):
    _make_path(service)
    response = client.post(f"{BASE}/items", json=_body(**overrides))
    assert response.status_code == status, response.text
    assert response.json()["detail"]["code"] == code


@pytest.mark.parametrize(
    "extra",
    [
        {"mastery": 1.0},
        {"mastery_levels": {"kp1": 1}},
        {"next_review_at": 0},
        {"is_correct": True},
        {"quiz_attempts": []},
        {"question_type": "short"},
        {"account_id": "someone"},
    ],
)
def test_api_refuses_client_supplied_state_and_unsupported_types(client, service, extra):
    _make_path(service)
    before = _state(service)
    response = client.post(f"{BASE}/items", json=_body(**extra))
    assert response.status_code == 422
    assert authoring.list_items(service, PATH) == []
    assert _state(service) == before


def test_api_source_unavailable_is_the_same_for_foreign_and_missing(client, service, pdf):
    _make_path(service)
    seen = {
        client.post(
            f"{BASE}/items",
            json=_body(source={"kb_ref": kb, "document_key": "notes.pdf", "page": 1}),
        ).json()["detail"]["code"]
        for kb in ("foreign", "does-not-exist")
    }
    assert seen == {"source_unavailable"}


# --------------------------------------------------------------------------
# Security-review follow-ups
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "hint"),
    [
        ("x = 4", "So x=4 here."),
        ("Paris!", "It is Paris"),
        ("resume", "The word is résumé."),
        ("Résumé", "It is resume."),
    ],
)
def test_hint_matching_ignores_punctuation_spacing_and_accents(body, hint):
    with pytest.raises(authoring.AuthoringError) as caught:
        _item(options=[(body, True), ("Something else entirely", False)], hints=[hint])
    assert caught.value.code == "hint_reveals_answer"


def test_a_short_hint_that_is_merely_a_fragment_of_the_explanation_is_allowed():
    assert _item(hints=["glucose"]).hints == ["glucose"]


def test_a_hint_is_refused_once_an_answer_is_recorded_but_not_yet_graded(service):
    _make_path(service)
    _publish(service)
    session = practice.start(service)["session"]
    service.record_question_answer(
        PATH,
        _label(session, "Nucleus"),
        interaction_id=session["session_id"],
        session_id=service.store.get_interaction(PATH, session["session_id"]).session_id,
    )
    with pytest.raises(practice.PracticeConflict):
        _hint(service, session, 1)


def test_one_document_is_hashed_once_per_request_not_once_per_cited_page(service, pdf, monkeypatch):
    from deeptutor.services.rag import source_pages

    _make_path(service)
    for page in (1, 2, 3):
        _publish(
            service,
            prompt=f"Question about page {page}?",
            citation=authoring.build_citation(kb_ref="kb1", document_key="notes.pdf", page=page),
        )
    calls = []
    real = source_pages.source_digest
    monkeypatch.setattr(
        source_pages, "source_digest", lambda path: calls.append(path) or real(path)
    )
    items = authoring.list_items(service, PATH)
    assert len(items) == 3 and all(i["citation"]["status"] == "available" for i in items)
    assert len(calls) == 1
    calls.clear()
    practice.overview(service)
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/start", {"mastery": 1}),
        ("/sessions/algebra/practice:x/answer", {"answer": "A", "is_correct": True}),
        ("/sessions/algebra/practice:x/hint", {"level": 1, "next_review_at": 0}),
    ],
)
def test_every_request_body_refuses_unknown_fields(client, service, path, body):
    _make_path(service)
    assert client.post(f"{BASE}{path}", json=body).status_code == 422


# --------------------------------------------------------------------------
# Final verification: persistence compatibility, reload and hint lifecycle
# --------------------------------------------------------------------------

_NEW_PENDING_FIELDS = ("practice_item_id", "origin", "hints", "hints_revealed", "citation")


def _raw_state(store: LearningStore) -> dict:
    import sqlite3

    with sqlite3.connect(store.db_path) as conn:
        (text,) = conn.execute(
            "SELECT state_json FROM mastery_paths WHERE path_id = ?", (PATH,)
        ).fetchone()
    return json.loads(text)


def _strip_to_legacy(store: LearningStore, pending: dict) -> None:
    """Rewrite the stored rows as a pre-4.15.1 build wrote them."""

    import sqlite3

    state = _raw_state(store)
    state.pop("practice_items", None)
    state["pending_question"] = pending
    state["feynman_retries"] = {"kp1": 2}
    with sqlite3.connect(store.db_path) as conn:
        conn.execute(
            "UPDATE mastery_paths SET state_json = ? WHERE path_id = ?",
            (json.dumps(state), PATH),
        )
        for interaction_id, text in conn.execute(
            "SELECT interaction_id, question_json FROM mastery_interactions"
        ).fetchall():
            question = json.loads(text)
            for key in _NEW_PENDING_FIELDS:
                question.pop(key, None)
            conn.execute(
                "UPDATE mastery_interactions SET question_json = ? WHERE interaction_id = ?",
                (json.dumps(question), interaction_id),
            )


def test_a_legacy_aggregate_loads_keeps_its_meaning_and_survives_a_save(service, tmp_path):
    from deeptutor.learning.models import PendingQuestion
    from deeptutor.learning.tests.test_practice import _question

    _make_path(service)
    _seed_bank(service, results=(True, False))
    legacy_pending = _question().model_dump(mode="json")
    for key in _NEW_PENDING_FIELDS:
        legacy_pending.pop(key)
    _strip_to_legacy(service.store, legacy_pending)
    raw_before = _raw_state(service.store)
    assert "practice_items" not in raw_before

    fresh = LearningService(LearningStore(root=tmp_path / "store"))
    progress = fresh.store.load(PATH)
    assert progress.practice_items == []
    assert progress.pending_question is not None
    assert progress.pending_question.hints == [] and progress.pending_question.citation == {}
    assert progress.pending_question.origin == "" and progress.pending_question.hints_revealed == 0
    assert PendingQuestion.model_validate(legacy_pending).practice_item_id == ""
    graded = fresh.store.list_interactions(PATH)
    assert graded and all(not i.question.hints and not i.question.origin for i in graded)
    before = _state(fresh)

    # A write through the ordinary transaction keeps every unrelated field.
    _publish(fresh)
    raw_after = _raw_state(fresh.store)
    for key, value in raw_before.items():
        if key in ("version", "updated_at"):
            continue
        if key == "pending_question":
            # Re-saved with the new optional fields at their inert defaults.
            added = {k: raw_after[key].pop(k) for k in _NEW_PENDING_FIELDS}
            assert added == {
                "practice_item_id": "",
                "origin": "",
                "hints": [],
                "hints_revealed": 0,
                "citation": {},
            }
        assert raw_after[key] == value, key
    assert raw_after["feynman_retries"] == {"kp1": 2}
    assert len(raw_after["practice_items"]) == 1
    assert _state(fresh) == before
    # Legacy graded questions are still read as Mastery Path questions.
    bank, _stale = practice._bank(fresh, fresh.store.load(PATH), PATH)
    assert {q.origin for q, _used in bank["kp1"]} == {"", "learner_authored"}


def test_an_authored_item_round_trips_through_a_fresh_store(service, pdf, tmp_path):
    _make_path(service)
    citation = authoring.build_citation(
        kb_ref="kb1", document_key="notes.pdf", page=2, quote="mitochondrial matrix"
    )
    created = _publish(service, citation=citation)

    reloaded = LearningStore(root=tmp_path / "store").load(PATH)
    assert reloaded.book_id == PATH
    (item,) = reloaded.practice_items
    assert item == created
    assert item.knowledge_point_id == "kp1"
    assert item.expected_label == "A"
    assert item.options[0].body == "Mitochondrial matrix"
    assert item.hints == [HINT_ONE, HINT_TWO] and item.explanation == EXPLANATION
    assert item.citation["ref"]["page_index"] == 1
    assert item.citation["ref"]["source_digest"] == citation["ref"]["source_digest"]
    assert item.citation["quote_matched"] is True
    assert item.origin == "learner_authored" and item.status == "published"


def test_ordinary_serialization_never_carries_authored_keys_or_hints(service):
    _make_path(service)
    _publish(service)
    progress = service.store.load(PATH)
    assert progress.practice_items
    for text in (
        json.dumps(progress.model_dump(mode="json")),
        progress.model_dump_json(),
        json.dumps(progress.model_dump(), default=str),
    ):
        assert "practice_items" not in text
        for secret in (HINT_ONE, HINT_TWO, EXPLANATION):
            assert secret not in text


def test_hints_are_refused_for_abandoned_tutor_owned_and_unknown_sessions(service):
    from deeptutor.learning.tests.test_practice import _question

    _make_path(service)
    _publish(service)
    session = practice.start(service)["session"]
    service.abandon_active_question(PATH)
    with pytest.raises(practice.PracticeExpired):
        _hint(service, session, 1)

    tutor = _question()
    tutor.hints = [HINT_ONE]
    service.register_question(PATH, tutor, session_id="chat-1")
    with pytest.raises(practice.PracticeNotFound):
        practice.reveal_hint(service, path_id=PATH, session_id=tutor.question_id, level=1)
    with pytest.raises(practice.PracticeNotFound):
        practice.reveal_hint(service, path_id="other", session_id=session["session_id"], level=1)
    with pytest.raises(practice.PracticeNotFound):
        practice.reveal_hint(service, path_id=PATH, session_id="practice:nope", level=1)


def test_a_hinted_wrong_answer_then_an_unhinted_retry_is_graded_once_each(service):
    _make_path(service)
    _publish(service)
    session = practice.start(service)["session"]
    _hint(service, session, 1)
    _hint(service, session, 2)
    attempts = len(service.store.load(PATH).quiz_attempts)

    wrong = practice.submit_answer(
        service, path_id=PATH, session_id=session["session_id"], answer=_label(session, "Nucleus")
    )
    assert wrong["feedback"]["outcome"] == "incorrect" and wrong["feedback"]["hints_used"] == 2
    progress = service.store.load(PATH)
    assert len(progress.quiz_attempts) == attempts + 1
    assert progress.quiz_attempts[-1].independent is False
    assert progress.learning_evidence[-1].hints_used == 1  # a flag, not a count

    # Retry, resubmission with another option, and reconnect replay the grade.
    for answer in (_label(session, "Nucleus"), _label(session, "Mitochondrial matrix")):
        again = practice.submit_answer(
            service, path_id=PATH, session_id=session["session_id"], answer=answer
        )
        assert again["feedback"]["replayed"] is True
        assert again["feedback"]["outcome"] == "incorrect"
    reconnected = practice.get_session(service, PATH, session["session_id"])
    assert reconnected["hints"]["revealed"] == [HINT_ONE, HINT_TWO]
    assert reconnected["feedback"]["hints_used"] == 2
    with pytest.raises(practice.PracticeConflict):
        _hint(service, session, 1)
    assert len(service.store.load(PATH).quiz_attempts) == attempts + 1

    retry = practice.start(
        service,
        path_id=PATH,
        objective_id="kp1",
        previous_path_id=PATH,
        previous_session_id=session["session_id"],
    )["session"]
    assert retry["session_id"] != session["session_id"]
    assert retry["hints"] == {"available": 2, "revealed": []}
    right = practice.submit_answer(
        service,
        path_id=PATH,
        session_id=retry["session_id"],
        answer=_label(retry, "Mitochondrial matrix"),
    )
    assert right["feedback"]["outcome"] == "correct" and right["feedback"]["hints_used"] == 0
    progress = service.store.load(PATH)
    assert len(progress.quiz_attempts) == attempts + 2
    assert progress.quiz_attempts[-1].independent is True
    assert right["feedback"]["review"]["next_review_at"] is not None
