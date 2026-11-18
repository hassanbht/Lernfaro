"""Security boundary tests for the Visual Tutor API.

Verifies that authenticated identity, course ownership, objective validity,
source authorization, and read-only learning state are enforced server-side,
and that client-supplied mastery, evidence, and citation claims cannot become
authoritative.
"""

from __future__ import annotations

from datetime import datetime, timezone
import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient

from deeptutor.api.routers import tutor as tutor_router


def _identity(user_id: str, username: str):
    from deeptutor.multi_user.models import CurrentUser
    from deeptutor.multi_user.paths import scope_for_user

    return CurrentUser(
        id=user_id,
        username=username,
        role="user",
        scope=scope_for_user(user_id, is_admin=False),
    )


def _client(mu_isolated_root, monkeypatch):
    from deeptutor.api.routers import auth as auth_router
    from deeptutor.multi_user.identity import save_user
    from deeptutor.services.auth import TokenPayload, hash_password

    save_user("root", hash_password("root-password"), role="admin")
    learner = save_user("learner", hash_password("learner-password"), preset="learner")
    second = save_user("learner2", hash_password("learner2-password"), preset="learner")
    tokens = {
        "learner-token": TokenPayload(username="learner", role="user", user_id=learner["id"]),
        "second-token": TokenPayload(username="learner2", role="user", user_id=second["id"]),
    }
    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth_router, "decode_token", lambda token: tokens.get(token))

    app = FastAPI()
    app.include_router(tutor_router.router, prefix="/api/tutor")
    return TestClient(app), {"learner": learner, "second": second}


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _make_course(course_id: str = "c1", revision_id: int = 1):
    """Build a minimal persisted Course owned by the current user."""
    from deeptutor.learning.course_factory.models import (
        Course,
        CourseRevision,
        CourseOutline,
        OutlineModule,
        OutlineObjective,
        SourcePin,
    )
    from deeptutor.learning.course_factory.store import CourseStore

    now = datetime.now(timezone.utc).timestamp()
    course = Course(
        id=course_id,
        title="Test Course",
        sources=[
            SourcePin(
                kb_ref="kb1",
                document_key="doc1.pdf",
                title="Doc One",
                source_digest="0" * 64,
                page_count=10,
            )
        ],
        current_revision=revision_id,
        revisions=[
            CourseRevision(
                number=revision_id,
                state="approved",
                outline=CourseOutline(
                    title="Test Outline",
                    modules=[
                        OutlineModule(
                            id="m1",
                            title="Module 1",
                            order=0,
                            objectives=[
                                OutlineObjective(id="o1", text="Objective 1"),
                                OutlineObjective(id="o2", text="Objective 2"),
                            ],
                        )
                    ],
                ),
            )
        ],
    )
    CourseStore().create(course)
    return course


def test_unauthenticated_context_request_rejected(mu_isolated_root, monkeypatch):
    client, _ = _client(mu_isolated_root, monkeypatch)
    response = client.post("/api/tutor/context", json={"course_id": "c1", "revision_id": "1"})
    assert response.status_code in (401, 403, 422)


def test_unauthenticated_visual_request_rejected(mu_isolated_root, monkeypatch):
    client, _ = _client(mu_isolated_root, monkeypatch)
    response = client.post(
        "/api/tutor/visual",
        json={"visual_type": "concept_map", "title": "Test"},
    )
    assert response.status_code in (401, 403, 422)


def test_client_mastery_state_cannot_influence_context(mu_isolated_root, monkeypatch):
    client, users = _client(mu_isolated_root, monkeypatch)
    body = {
        "course_id": "c1",
        "revision_id": "1",
        "objective_id": "o1",
        "mastery_states": {"o1": "mastered"},
        "knowledge_gaps": ["o1"],
        "source_refs": [{"kb_ref": "kb1", "document_key": "x.pdf", "page": 1}],
        "evidence_excerpts": ["forged evidence"],
    }
    response = client.post(
        "/api/tutor/context", json=body, headers=_auth("learner-token")
    )
    assert response.status_code in (200, 422)
    if response.status_code == 200:
        ctx = response.json().get("context") or {}
        assert ctx.get("mastery_states") == {}
        assert ctx.get("knowledge_gaps") == []
        assert ctx.get("source_refs") == []
        assert ctx.get("evidence_excerpts") == []
        assert ctx.get("learner_id") == users["learner"]["id"]


def test_unsupported_visual_type_rejected(mu_isolated_root, monkeypatch):
    client, _ = _client(mu_isolated_root, monkeypatch)
    response = client.post(
        "/api/tutor/visual",
        json={"visual_type": "magic_cloud", "title": "Test"},
        headers=_auth("learner-token"),
    )
    assert response.status_code in (400, 422)


def test_oversized_visual_payload_rejected(mu_isolated_root, monkeypatch):
    client, _ = _client(mu_isolated_root, monkeypatch)
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "x" * 200,
            "concepts": [{"id": "c" + str(i)} for i in range(1000)],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code in (400, 422)


def test_visual_request_does_not_accept_owner_fields(mu_isolated_root, monkeypatch):
    client, _ = _client(mu_isolated_root, monkeypatch)
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "user_id": "other-user",
            "course_id": "stolen",
            "mastery": 1.0,
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code in (400, 422)


def test_provider_status_requires_auth(mu_isolated_root, monkeypatch):
    client, _ = _client(mu_isolated_root, monkeypatch)
    response = client.get("/api/tutor/provider-status")
    assert response.status_code in (401, 403, 422)


def test_provider_status_reports_unavailable(mu_isolated_root, monkeypatch):
    client, _ = _client(mu_isolated_root, monkeypatch)
    response = client.get(
        "/api/tutor/provider-status", headers=_auth("learner-token")
    )
    assert response.status_code == 200
    data = response.json()
    assert data.get("available") is False
    assert data.get("provider_dependent_features_blocked") is True


# ---- Course ownership enforcement ----------------------------------------


def test_own_course_context_accessible(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course("c1", revision_id=1)
    response = client.post(
        "/api/tutor/context",
        json={"course_id": "c1", "revision_id": "1"},
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    data = response.json()
    assert data["context"]["course_id"] == "c1"
    assert data["context"]["revision_id"] == "1"
    assert data["learner"]["id"] == users["learner"]["id"]
    # Source refs are server-authoritative, not client-supplied.
    srcs = data["context"].get("source_refs") or []
    assert len(srcs) == 1
    assert srcs[0]["kb_ref"] == "kb1"
    assert srcs[0]["document_key"] == "doc1.pdf"
    assert "source_digest" in srcs[0]
    assert srcs[0]["title"] == "Doc One"


def test_another_users_course_not_accessible(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course("c1", revision_id=1)
    # learner2's store is a different SQLite file — c1 is absent there.
    response = client.post(
        "/api/tutor/context",
        json={"course_id": "c1", "revision_id": "1"},
        headers=_auth("second-token"),
    )
    assert response.status_code == 404


def test_unknown_course_returns_404(mu_isolated_root, monkeypatch):
    client, _ = _client(mu_isolated_root, monkeypatch)
    response = client.post(
        "/api/tutor/context",
        json={"course_id": "does-not-exist", "revision_id": "1"},
        headers=_auth("learner-token"),
    )
    assert response.status_code == 404


def test_wrong_revision_returns_422(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course("c1", revision_id=1)
    response = client.post(
        "/api/tutor/context",
        json={"course_id": "c1", "revision_id": "99"},
        headers=_auth("learner-token"),
    )
    assert response.status_code == 422


def test_wrong_objective_returns_422(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course("c1", revision_id=1)
    response = client.post(
        "/api/tutor/context",
        json={"course_id": "c1", "revision_id": "1", "objective_id": "not-an-objective"},
        headers=_auth("learner-token"),
    )
    assert response.status_code == 422


def test_valid_objective_returns_200(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course("c1", revision_id=1)
    response = client.post(
        "/api/tutor/context",
        json={"course_id": "c1", "revision_id": "1", "objective_id": "o1"},
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200


# ---- Evidence / citation integrity --------------------------------------


def test_visual_drops_forged_evidence_refs(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "concepts": [{"id": "c1", "name": "Concept 1"}],
            "evidence_refs": [
                "chunk:real-id-123",
                "../../../etc/passwd",
                "<script>alert('xss')</script>",
                "ref with spaces and emoji 💩",
                "",
                "valid-ref-456",
            ],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    data = response.json()
    # Only the safe, opaque refs survive; forged ones are dropped.
    node_refs = []
    for node in data["visual"].get("nodes") or []:
        node_refs.extend(node.get("evidence_refs") or [])
    assert "chunk:real-id-123" in node_refs
    assert "valid-ref-456" in node_refs
    assert "../../../etc/passwd" not in node_refs
    assert "<script>alert('xss')</script>" not in node_refs
    assert "" not in node_refs


def test_visual_accepts_only_short_opaque_refs(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "concepts": [{"id": "c1", "name": "Concept 1"}],
            "evidence_refs": ["doc:abc.def-123", "chunk:xyz"],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    data = response.json()
    node_refs = []
    for node in data["visual"].get("nodes") or []:
        node_refs.extend(node.get("evidence_refs") or [])
    assert set(node_refs) == {"doc:abc.def-123", "chunk:xyz"}


def test_visual_rejects_long_evidence_ref(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "concepts": [{"id": "c1", "name": "Concept 1"}],
            "evidence_refs": ["x" * 121],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    data = response.json()
    node_refs = []
    for node in data["visual"].get("nodes") or []:
        node_refs.extend(node.get("evidence_refs") or [])
    assert node_refs == []


def test_visual_drops_non_string_evidence_refs(mu_isolated_root, monkeypatch):
    """Non-string refs are dropped by _validate_evidence_refs before reaching the spec."""
    from deeptutor.api.routers.tutor import _validate_evidence_refs

    assert _validate_evidence_refs([123, None, True, ["nested"], "valid-one"]) == [
        "valid-one"
    ]


def test_visual_extra_fields_forbidden(mu_isolated_root, monkeypatch):
    client, _ = _client(mu_isolated_root, monkeypatch)
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "source_refs": [{"kb_ref": "kb1", "document_key": "x.pdf"}],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 422


# ---- Read-only Adaptive Learning regression ------------------------------


def test_context_is_read_only_no_mastery_mutation(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course("c1", revision_id=1)
    response = client.post(
        "/api/tutor/context",
        json={"course_id": "c1", "revision_id": "1", "objective_id": "o1"},
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    ctx = response.json()["context"]
    assert ctx["mastery_states"] == {}
    assert ctx["knowledge_gaps"] == []
    assert ctx["evidence_excerpts"] == []


def test_visual_is_read_only_no_state_mutation(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "concepts": [{"id": "c1", "name": "Concept 1"}],
            "relations": [{"source": "c1", "target": "c2", "label": "leads-to"}],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is True
    assert data["visual"]["title"] == "Test"
    # evidence_refs live on nodes, never top-level
    all_refs = []
    for node in data["visual"].get("nodes") or []:
        all_refs.extend(node.get("evidence_refs") or [])
    assert all_refs == []


# ---- Server-side evidence resolution --------------------------------------


def _make_course_with_chunks(course_id: str | None = None, revision_id: int = 1):
    """Build a persisted course with pinned sections and stored chunks.

    The fixture is deliberately retrieval-shaped: objective ``o1`` names a
    concept whose section carries a chunk that shares its words, so real
    retrieval can return it. A second section holds a chunk that is real but is
    not evidence for ``o1`` — that is what makes the strict eligibility rule
    testable instead of assumed.
    """
    from deeptutor.learning.course_factory.chunks import CHUNKER_VERSION
    from deeptutor.learning.course_factory.models import (
        BookSection,
        Course,
        CourseRevision,
        CourseOutline,
        OutlineConcept,
        OutlineModule,
        OutlineObjective,
        PageSpan,
        SourcePin,
        SourceChunk,
    )
    from deeptutor.learning.course_factory.store import CourseStore

    if course_id is None:
        course_id = f"c-{uuid.uuid4().hex[:12]}"

    digest = "0" * 64
    now = datetime.now(timezone.utc).timestamp()
    course = Course(
        id=course_id,
        title="Test Course",
        sources=[
            SourcePin(
                kb_ref="kb1",
                document_key="doc1.pdf",
                title="Doc One",
                source_digest=digest,
                page_count=10,
            )
        ],
        sections=[
            BookSection(
                id="s1",
                kb_ref="kb1",
                document_key="doc1.pdf",
                source_digest=digest,
                title="Energy in Plants",
                level=1,
                start_page=1,
                end_page=5,
                confidence="high",
                structure_revision=1,
            ),
            BookSection(
                id="s2",
                kb_ref="kb1",
                document_key="doc1.pdf",
                source_digest=digest,
                title="Appendix",
                level=1,
                start_page=6,
                end_page=10,
                confidence="low",
                structure_revision=1,
            ),
        ],
        structure_revision=1,
        structure_state="approved",
        current_revision=revision_id,
        published_revision=revision_id,
        revisions=[
            CourseRevision(
                number=revision_id,
                state="published",
                outline=CourseOutline(
                    title="Test Outline",
                    modules=[
                        OutlineModule(
                            id="m1",
                            title="Module 1",
                            order=0,
                            section_ids=["s1"],
                            concepts=[OutlineConcept(id="k1", name="Photosynthesis")],
                            objectives=[
                                OutlineObjective(
                                    id="o1",
                                    text="How photosynthesis stores light energy",
                                    concept_ids=["k1"],
                                ),
                                OutlineObjective(id="o2", text="Objective 2"),
                            ],
                        )
                    ],
                ),
            )
        ],
    )
    CourseStore().create(course)

    store = CourseStore()
    body = "Photosynthesis converts light energy into chemical energy that the plant stores."
    chunk = SourceChunk(
        id="chunk:real-id-123",
        kb_ref="kb1",
        document_key="doc1.pdf",
        source_digest=digest,
        section_id="s1",
        ordinal=0,
        pages=[1, 2],
        spans=[
            PageSpan(page=1, start=0, end=40),
            PageSpan(page=2, start=40, end=len(body)),
        ],
        chars=len(body),
        text=body,
    )
    other_body = "Appendix notes about the printing history and the cover design."
    other = SourceChunk(
        id="chunk:other-section",
        kb_ref="kb1",
        document_key="doc1.pdf",
        source_digest=digest,
        section_id="s2",
        ordinal=0,
        pages=[6],
        spans=[PageSpan(page=6, start=0, end=len(other_body))],
        chars=len(other_body),
        text=other_body,
    )
    store.put_chunks(
        [chunk, other],
        chunker_version=CHUNKER_VERSION,
        extraction_fingerprint="fp1",
        structure_revision=1,
    )
    return course


def test_resolve_evidence_drops_unknown_chunk_id(mu_isolated_root, monkeypatch):
    from deeptutor.api.routers.tutor import _resolve_evidence
    from deeptutor.learning.course_factory.models import SourcePin
    from deeptutor.learning.course_factory.store import CourseStore

    store = CourseStore()
    pins = [SourcePin(kb_ref="kb1", document_key="doc1.pdf", source_digest="0" * 64, title="Doc One", page_count=10)]
    result = _resolve_evidence(store, pins, ["chunk:nonexistent", "chunk:also-missing"])
    assert result == {}


def test_resolve_evidence_resolves_real_chunk(mu_isolated_root, monkeypatch):
    from deeptutor.api.routers.tutor import _resolve_evidence
    from deeptutor.learning.course_factory.models import SourcePin
    from deeptutor.learning.course_factory.store import CourseStore

    store = CourseStore()
    pins = [SourcePin(kb_ref="kb1", document_key="doc1.pdf", source_digest="0" * 64, title="Doc One", page_count=10)]
    result = _resolve_evidence(store, pins, ["chunk:nonexistent"])
    assert result == {}

    _make_course_with_chunks()
    result = _resolve_evidence(store, pins, ["chunk:real-id-123"])
    assert "chunk:real-id-123" in result
    citation = result["chunk:real-id-123"]
    assert citation["chunk_id"] == "chunk:real-id-123"
    assert citation["document_key"] == "doc1.pdf"
    assert citation["source_digest"] == "0" * 64


def test_resolve_evidence_drops_ref_from_other_pin(mu_isolated_root, monkeypatch):
    from deeptutor.api.routers.tutor import _resolve_evidence
    from deeptutor.learning.course_factory.models import SourcePin
    from deeptutor.learning.course_factory.store import CourseStore

    store = CourseStore()
    pins = [SourcePin(kb_ref="kb1", document_key="doc1.pdf", source_digest="0" * 64, title="Doc One", page_count=10)]
    other_pin = SourcePin(kb_ref="kb2", document_key="doc2.pdf", source_digest="f" * 64, title="Doc Two", page_count=10)

    _make_course_with_chunks()
    # Chunk belongs to kb1/doc1.pdf, but we only query against kb2's pin.
    result = _resolve_evidence(store, [other_pin], ["chunk:real-id-123"])
    assert result == {}

    # Against the correct pin it resolves.
    result = _resolve_evidence(store, pins, ["chunk:real-id-123"])
    assert "chunk:real-id-123" in result


def test_resolve_evidence_handles_non_string_refs(mu_isolated_root, monkeypatch):
    from deeptutor.api.routers.tutor import _resolve_evidence
    from deeptutor.learning.course_factory.models import SourcePin
    from deeptutor.learning.course_factory.store import CourseStore

    store = CourseStore()
    pins = [SourcePin(kb_ref="kb1", document_key="doc1.pdf", source_digest="0" * 64, title="Doc One", page_count=10)]
    # No chunks are stored at all, so every ref resolves to nothing.
    result = _resolve_evidence(store, pins, [123, None, True, ["nested"], "chunk:never-stored"])
    assert result == {}


def test_resolve_evidence_citation_has_metadata(mu_isolated_root, monkeypatch):
    from deeptutor.api.routers.tutor import _resolve_evidence
    from deeptutor.learning.course_factory.models import SourcePin
    from deeptutor.learning.course_factory.store import CourseStore

    store = CourseStore()
    pins = [SourcePin(kb_ref="kb1", document_key="doc1.pdf", source_digest="0" * 64, title="Doc One", page_count=10)]
    _make_course_with_chunks()
    result = _resolve_evidence(store, pins, ["chunk:real-id-123"])
    citation = result["chunk:real-id-123"]
    assert "document_title" in citation
    assert "document_key" in citation
    assert "source_digest" in citation
    assert "section_title" in citation
    assert "page" in citation
    assert "chunk_id" in citation
    assert citation["page"] == 1  # first page slice


def test_resolve_evidence_citation_excludes_source_text(mu_isolated_root, monkeypatch):
    from deeptutor.api.routers.tutor import _resolve_evidence
    from deeptutor.learning.course_factory.models import SourcePin
    from deeptutor.learning.course_factory.store import CourseStore

    store = CourseStore()
    pins = [SourcePin(kb_ref="kb1", document_key="doc1.pdf", source_digest="0" * 64, title="Doc One", page_count=10)]
    _make_course_with_chunks()
    result = _resolve_evidence(store, pins, ["chunk:real-id-123"])
    citation = result["chunk:real-id-123"]
    assert "text" not in citation
    assert "quote" not in citation
    assert citation["source_digest"] == "0" * 64


# ---- /visual with server-side evidence resolution -------------------------


def test_visual_with_course_id_drops_foreign_refs(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "concepts": [{"id": "c1", "name": "Concept 1"}],
            "evidence_refs": [
                "chunk:real-id-123",
                "chunk:nonexistent",
                "../../../etc/passwd",
            ],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    data = response.json()
    node_refs = []
    citations = []
    for node in data["visual"].get("nodes") or []:
        node_refs.extend(node.get("evidence_refs") or [])
        if node.get("citation"):
            citations.append(node["citation"])
    # Syntactically invalid refs are dropped; unknown chunks get no citation.
    assert "../../../etc/passwd" not in node_refs
    # chunk:nonexistent passes syntactic validation but resolves to no real chunk:
    # it stays as an opaque ref with no citation metadata attached.
    assert "chunk:nonexistent" in node_refs
    # Only the real chunk resolves to a citation.
    assert "chunk:real-id-123" in node_refs
    assert len(citations) == 1
    assert citations[0]["chunk_id"] == "chunk:real-id-123"


def test_visual_with_course_id_resolves_real_chunks(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "concepts": [{"id": "c1", "name": "Concept 1"}],
            "evidence_refs": ["chunk:real-id-123"],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    data = response.json()
    nodes = data["visual"].get("nodes") or []
    assert len(nodes) == 1
    assert nodes[0].get("citation") is not None
    assert nodes[0]["citation"]["chunk_id"] == "chunk:real-id-123"
    assert nodes[0]["citation"]["document_key"] == "doc1.pdf"
    assert nodes[0]["citation"]["page"] == 1


def test_visual_with_course_id_unknown_course_404(mu_isolated_root, monkeypatch):
    client, _ = _client(mu_isolated_root, monkeypatch)
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "does-not-exist",
            "concepts": [{"id": "c1", "name": "Concept 1"}],
            "evidence_refs": ["chunk:real-id-123"],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 404


def test_visual_requires_course_id_returns_422(mu_isolated_root, monkeypatch):
    client, _ = _client(mu_isolated_root, monkeypatch)
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "concepts": [{"id": "c1", "name": "Concept 1"}],
            "evidence_refs": ["chunk:real-id-123"],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 422


def test_visual_wrong_objective_returns_422(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "objective_id": "not-an-objective",
            "concepts": [{"id": "c1", "name": "Concept 1"}],
            "evidence_refs": ["chunk:real-id-123"],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 422


def test_visual_valid_objective_returns_200(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "objective_id": "o1",
            "concepts": [{"id": "c1", "name": "Concept 1"}],
            "evidence_refs": ["chunk:real-id-123"],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    data = response.json()
    nodes = data["visual"].get("nodes") or []
    assert len(nodes) == 1
    assert nodes[0].get("citation") is not None
    assert nodes[0]["citation"]["chunk_id"] == "chunk:real-id-123"
    # The citation names the section the chunk was persisted in, not an empty box.
    assert nodes[0]["citation"]["section_title"] == "Energy in Plants"
    assert nodes[0]["citation"]["document_title"] == "Doc One"


def test_visual_objective_binds_evidence_to_revision_sections(mu_isolated_root, monkeypatch, as_user):
    """Client refs outside the eligible set for the objective's sections are dropped."""
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    # objective_id "o1" maps to sections through its concept; a ref that doesn't
    # appear in retrieval results for those sections is dropped.
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "objective_id": "o1",
            "concepts": [{"id": "c1", "name": "Concept 1"}],
            "evidence_refs": ["chunk:real-id-123", "chunk:nonexistent"],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    data = response.json()
    nodes = data["visual"].get("nodes") or []
    node_refs = []
    for node in nodes:
        node_refs.extend(node.get("evidence_refs") or [])
    # An objective-scoped request is strict: retrieval decides what counts as
    # evidence for THIS objective. The retrievable chunk survives; a ref that
    # retrieval never returned is dropped rather than carried as a citation.
    assert "chunk:real-id-123" in node_refs
    assert "chunk:nonexistent" not in node_refs
    citations = [n.get("citation") for n in nodes if n.get("citation")]
    assert any(c["chunk_id"] == "chunk:real-id-123" for c in citations)


def test_visual_drops_real_chunk_from_another_section(mu_isolated_root, monkeypatch, as_user):
    """A real chunk that is not evidence for this objective cannot be cited,
    and client-supplied concepts are not authoritative.

    Concepts are built server-side from the course outline through retrieval,
    so a client-supplied concept carrying a foreign-section chunk is ignored,
    and the server-built concept cites only retrieval-eligible evidence.
    """
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "objective_id": "o1",
            # Client-supplied concept is not authoritative: the server builds
            # concepts from the course outline through retrieval.
            "concepts": [
                {
                    "id": "k-forged",
                    "name": "Forged concept",
                    "evidence_refs": ["chunk:other-section"],
                }
            ],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    nodes = response.json()["visual"].get("nodes") or []
    # The forged client concept never appears.
    assert all(node["id"] != "k-forged" for node in nodes), nodes
    # The server-built concept k1 appears and cites only eligible evidence
    # from its own section (s1), never the foreign section (s2).
    k1 = next((node for node in nodes if node["id"] == "k1"), None)
    assert k1 is not None, nodes
    assert "chunk:other-section" not in k1["evidence_refs"], k1
    assert k1["citation"] is not None
    assert k1["citation"]["chunk_id"] == "chunk:real-id-123", k1
    assert k1["citation"]["chunk_id"] != "chunk:other-section"
    # No node cites the foreign-section chunk.
    assert all(
        node.get("citation", {}).get("chunk_id") != "chunk:other-section"
        for node in nodes
    ), nodes


def test_visual_per_concept_refs_are_intersected_with_retrieval(
    mu_isolated_root, monkeypatch, as_user
):
    """Per-concept refs are sanitized on the same terms as top-level refs."""
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "objective_id": "o1",
            "concepts": [
                {
                    "id": "k1",
                    "name": "Photosynthesis",
                    "evidence_refs": [
                        "chunk:real-id-123",
                        "chunk:other-section",
                        "../../../etc/passwd",
                    ],
                }
            ],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    nodes = response.json()["visual"].get("nodes") or []
    assert nodes[0]["evidence_refs"] == ["chunk:real-id-123"]
    assert nodes[0]["citation"]["chunk_id"] == "chunk:real-id-123"


def test_visual_cross_user_isolation_keeps_own_course(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    # learner2 cannot see learner's course at all — 404, not 200 with citations.
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "concepts": [{"id": "c1", "name": "Concept 1"}],
            "evidence_refs": ["chunk:real-id-123"],
        },
        headers=_auth("second-token"),
    )
    assert response.status_code == 404


def test_visual_refs_from_other_user_course_not_resolvable(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    # learner2's store is separate — c1's chunks are absent there.
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "concepts": [{"id": "c1", "name": "Concept 1"}],
            "evidence_refs": ["chunk:real-id-123"],
        },
        headers=_auth("second-token"),
    )
    assert response.status_code == 404


def test_visual_empty_evidence_refs_with_course_id(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "concepts": [{"id": "c1", "name": "Concept 1"}],
            "evidence_refs": [],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    data = response.json()
    nodes = data["visual"].get("nodes") or []
    assert len(nodes) == 1
    assert nodes[0].get("evidence_refs") == []
    assert nodes[0].get("citation") is None


def test_visual_concept_map_per_concept_refs_with_citations(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "concepts": [
                {"id": "c1", "name": "Concept 1", "evidence_refs": ["chunk:real-id-123"]},
                {"id": "c2", "name": "Concept 2", "evidence_refs": ["chunk:nonexistent"]},
            ],
            "relations": [{"source": "c1", "target": "c2", "label": "relates"}],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    data = response.json()
    nodes = {n["id"]: n for n in data["visual"].get("nodes") or []}
    assert nodes["c1"].get("citation") is not None
    assert nodes["c1"]["citation"]["chunk_id"] == "chunk:real-id-123"
    assert nodes["c2"].get("citation") is None  # nonexistent ref resolves to nothing


def test_visual_process_flow_citations_on_steps(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "process_flow",
            "title": "Steps",
            "course_id": "c1",
            "steps": ["Step A", "Step B"],
            "evidence_refs": ["chunk:real-id-123"],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    data = response.json()
    nodes = data["visual"].get("nodes") or []
    assert len(nodes) == 2
    # All steps share the same refs, so all get the same citation.
    for node in nodes:
        assert node.get("citation") is not None
        assert node["citation"]["chunk_id"] == "chunk:real-id-123"


def test_visual_long_ref_dropped_before_resolution(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "concepts": [{"id": "c1", "name": "Concept 1"}],
            "evidence_refs": ["x" * 121],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    data = response.json()
    nodes = data["visual"].get("nodes") or []
    assert nodes[0].get("evidence_refs") == []
    assert nodes[0].get("citation") is None


def test_visual_citation_source_digest_matches_pin(mu_isolated_root, monkeypatch, as_user):
    client, users = _client(mu_isolated_root, monkeypatch)
    with as_user(users["learner"]["id"]):
        _make_course_with_chunks("c1")
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "concepts": [{"id": "c1", "name": "Concept 1"}],
            "evidence_refs": ["chunk:real-id-123"],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 200
    data = response.json()
    nodes = data["visual"].get("nodes") or []
    assert nodes[0]["citation"]["source_digest"] == "0" * 64


def test_visual_extra_fields_still_forbidden_with_course_id(mu_isolated_root, monkeypatch):
    client, _ = _client(mu_isolated_root, monkeypatch)
    response = client.post(
        "/api/tutor/visual",
        json={
            "visual_type": "concept_map",
            "title": "Test",
            "course_id": "c1",
            "source_refs": [{"kb_ref": "kb1", "document_key": "x.pdf"}],
        },
        headers=_auth("learner-token"),
    )
    assert response.status_code == 422