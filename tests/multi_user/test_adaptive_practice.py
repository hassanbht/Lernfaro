"""Adaptive Practice & Review: account isolation over the real learning-surface guard."""

from __future__ import annotations

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from deeptutor.learning import practice
from deeptutor.learning.scheduler import SpacedRepetitionScheduler
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import LearningStore
from deeptutor.learning.tests.test_practice import (
    EXPLANATION,
    PATH,
    _build_progress,
    _question,
)

BASE = "/api/mastery-paths/practice"


def _identity(user_id: str):
    from deeptutor.multi_user.models import CurrentUser
    from deeptutor.multi_user.paths import scope_for_user

    return CurrentUser(
        id=user_id, username=user_id, role="user", scope=scope_for_user(user_id, is_admin=False)
    )


def _seed_learner(user_id: str, *, results=(False,)) -> None:
    """A learner's own path with graded questions, written inside their workspace."""

    from deeptutor.multi_user.paths import user_context

    with user_context(_identity(user_id)):
        service = LearningService(LearningStore())
        service.store.save(_build_progress({"kp1": "m1"}))
        for index, correct in enumerate(results):
            pending = _question(prompt=f"Solve x + 3 = 5 ({index})")
            service.register_question(PATH, pending, session_id="chat-1")
            service.grade_interaction(
                PATH,
                answer="A" if correct else "B",
                question_id=pending.question_id,
                scheduler=SpacedRepetitionScheduler(),
                session_id="chat-1",
            )


def _client(mu_isolated_root, monkeypatch, *, audience_routes=False):
    from deeptutor.api.routers import auth as auth_router
    from deeptutor.api.routers import mastery_path, mastery_practice
    from deeptutor.multi_user.identity import save_user
    from deeptutor.services.auth import TokenPayload, hash_password

    save_user("root", hash_password("root-password"), role="admin")
    first = save_user("learner", hash_password("learner-password"), preset="learner")
    second = save_user("learner2", hash_password("learner2-password"), preset="learner")
    tokens = {
        "first": TokenPayload(username="learner", role="user", user_id=first["id"]),
        "second": TokenPayload(username="learner2", role="user", user_id=second["id"]),
    }
    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth_router, "decode_token", lambda token: tokens.get(token))

    app = FastAPI()
    app.include_router(
        mastery_practice.router,
        prefix=BASE,
        dependencies=[Depends(auth_router.require_learning_surface)],
    )
    assert mastery_path  # the router resolves its store through this module
    if audience_routes:
        from deeptutor.api.routers import audience as audience_router

        app.include_router(audience_router.router, prefix="/api/audience")
    return TestClient(app), first, second


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_practice_requires_a_session(mu_isolated_root, monkeypatch):
    client, _first, _second = _client(mu_isolated_root, monkeypatch)
    assert client.get(f"{BASE}/overview").status_code == 401
    assert client.get(f"{BASE}/overview", headers=_auth("nobody")).status_code == 401
    assert client.post(f"{BASE}/start", json={}, headers=_auth("nobody")).status_code == 401


def test_one_learner_cannot_see_start_read_or_answer_anothers_practice(
    mu_isolated_root, monkeypatch
):
    client, first, second = _client(mu_isolated_root, monkeypatch)
    _seed_learner(first["id"])

    mine = client.post(f"{BASE}/start", json={}, headers=_auth("first"))
    assert mine.status_code == 200, mine.text
    session = mine.json()["session"]
    assert session["path_id"] == PATH

    # The second account has no such path: nothing is listed, startable or readable.
    overview = client.get(f"{BASE}/overview", headers=_auth("second")).json()
    assert overview["due"] == [] and overview["recommended"] is None
    empty = client.post(f"{BASE}/start", json={}, headers=_auth("second")).json()
    assert empty["session"] is None
    assert (
        client.post(
            f"{BASE}/start",
            json={"path_id": PATH, "objective_id": "kp1"},
            headers=_auth("second"),
        ).status_code
        == 404
    )
    session_url = f"{BASE}/sessions/{PATH}/{session['session_id']}"
    assert client.get(session_url, headers=_auth("second")).status_code == 404
    assert (
        client.post(
            f"{session_url}/answer", json={"answer": "A"}, headers=_auth("second")
        ).status_code
        == 404
    )

    # The owner's question is still open and ungraded.
    from deeptutor.multi_user.paths import user_context

    with user_context(_identity(first["id"])):
        service = LearningService(LearningStore())
        interaction = service.store.get_interaction(PATH, session["session_id"])
        assert interaction.status.value != "graded"
        before = len(service.store.load(PATH).quiz_attempts)

    label = next(o["label"] for o in session["question"]["options"] if o["body"] != "x = 2")
    ok = client.post(f"{session_url}/answer", json={"answer": label}, headers=_auth("first"))
    assert ok.status_code == 200 and ok.json()["feedback"]["explanation"] == EXPLANATION
    with user_context(_identity(first["id"])):
        service = LearningService(LearningStore())
        assert len(service.store.load(PATH).quiz_attempts) == before + 1
    with user_context(_identity(second["id"])):
        assert LearningStore().list_all() == []


def test_same_path_id_in_two_accounts_stays_separate(mu_isolated_root, monkeypatch):
    client, first, second = _client(mu_isolated_root, monkeypatch)
    _seed_learner(first["id"], results=(False,))
    _seed_learner(second["id"], results=(True,))

    one = client.post(f"{BASE}/start", json={}, headers=_auth("first")).json()["session"]
    two = client.post(f"{BASE}/start", json={}, headers=_auth("second")).json()["session"]
    assert one["session_id"] != two["session_id"]
    assert (
        client.get(
            f"{BASE}/sessions/{PATH}/{two['session_id']}", headers=_auth("first")
        ).status_code
        == 404
    )
    assert practice.RULES_VERSION == one["rules_version"] == two["rules_version"]


AUTHOR = {
    "prompt": "Which value of x satisfies x + 3 = 5?",
    "options": [{"text": "x = 2", "correct": True}, {"text": "x = 8", "correct": False}],
    "explanation": "Subtracting 3 from both sides leaves x = 2.",
    "hints": ["Undo the addition on both sides."],
}


def _author_body(**extra):
    return {"path_id": PATH, "objective_id": "kp1", **AUTHOR, **extra}


def test_authoring_hints_and_listing_are_isolated_between_accounts(mu_isolated_root, monkeypatch):
    client, first, second = _client(mu_isolated_root, monkeypatch)
    _seed_learner(first["id"], results=())

    created = client.post(f"{BASE}/items", json=_author_body(), headers=_auth("first"))
    assert created.status_code == 201, created.text
    item = created.json()["item"]
    session = client.post(f"{BASE}/start", json={}, headers=_auth("first")).json()["session"]
    assert session["hints"]["available"] == 1
    hint_url = f"{BASE}/sessions/{PATH}/{session['session_id']}/hint"

    # The second account has no such path: it can neither see, edit nor hint.
    other = _auth("second")
    assert client.post(f"{BASE}/items", json=_author_body(), headers=other).status_code == 404
    assert client.get(f"{BASE}/items", params={"path_id": PATH}, headers=other).status_code == 404
    assert client.delete(f"{BASE}/items/{PATH}/{item['item_id']}", headers=other).status_code == 404
    assert client.post(hint_url, json={"level": 1}, headers=other).status_code == 404

    # Same path id in the second account is a different, independent record.
    _seed_learner(second["id"], results=())
    own = client.post(f"{BASE}/items", json=_author_body(), headers=other)
    assert own.status_code == 201
    assert own.json()["item"]["item_id"] != item["item_id"]
    mine = client.get(f"{BASE}/items", params={"path_id": PATH}, headers=_auth("first")).json()
    assert [i["item_id"] for i in mine["items"]] == [item["item_id"]]
    # The first learner's hint still works and was never served to the second.
    assert client.post(hint_url, json={"level": 1}, headers=_auth("first")).status_code == 200
    assert client.post(hint_url, json={"level": 1}, headers=other).status_code == 404


def test_a_source_outside_the_learners_own_knowledge_bases_is_not_citable(
    mu_isolated_root, monkeypatch
):
    client, first, _second = _client(mu_isolated_root, monkeypatch)
    _seed_learner(first["id"], results=())
    for kb, key in (("another-accounts-kb", "notes.pdf"), ("kb", "../../secret.pdf")):
        response = client.post(
            f"{BASE}/items",
            json=_author_body(source={"kb_ref": kb, "document_key": key, "page": 1}),
            headers=_auth("first"),
        )
        assert response.status_code == 404, response.text
        assert response.json()["detail"]["code"] == "source_unavailable"
    listed = client.get(f"{BASE}/items", params={"path_id": PATH}, headers=_auth("first")).json()
    assert listed["items"] == []


def test_adult_only_deployment_fails_closed_until_the_account_accepts(
    mu_isolated_root, monkeypatch
):
    from deeptutor.multi_user import audience

    monkeypatch.setenv(audience.AUDIENCE_ENV, audience.MODE_ADULTS_ONLY)
    client, first, second = _client(mu_isolated_root, monkeypatch, audience_routes=True)
    _seed_learner(first["id"], results=())
    probes = [
        ("get", f"{BASE}/overview", None),
        ("post", f"{BASE}/start", {}),
        ("post", f"{BASE}/items", _author_body()),
        ("get", f"{BASE}/items?path_id={PATH}", None),
        ("post", f"{BASE}/sessions/{PATH}/practice:x/hint", {"level": 1}),
        ("post", f"{BASE}/sessions/{PATH}/practice:x/answer", {"answer": "A"}),
    ]

    def call(token, method, url, body):
        kwargs = {"headers": _auth(token)}
        if body is not None:
            kwargs["json"] = body
        return getattr(client, method)(url, **kwargs)

    # No session: 401. Signed in but not accepted: 403 before any handler runs.
    for method, url, body in probes:
        assert (
            getattr(client, method)(url, **({"json": body} if body is not None else {})).status_code
            == 401
        )
        refused = call("first", method, url, body)
        assert refused.status_code == 403, (url, refused.text)
        assert refused.json()["detail"]["reason_key"] == "audienceAgeDeclarationRequired"
    assert client.get(f"{BASE}/items?path_id={PATH}", headers=_auth("first")).status_code == 403

    accepted = client.post(
        "/api/audience/acknowledge",
        headers=_auth("first"),
        json={"accept": True, "policy_version": audience.POLICY_VERSION},
    )
    assert accepted.status_code == 200
    assert call("first", "get", f"{BASE}/overview", None).status_code == 200
    assert call("first", "post", f"{BASE}/items", _author_body()).status_code == 201
    # Another account has not accepted: still refused, not covered by the first.
    assert call("second", "get", f"{BASE}/overview", None).status_code == 403
    assert call("second", "post", f"{BASE}/items", _author_body()).status_code == 403
