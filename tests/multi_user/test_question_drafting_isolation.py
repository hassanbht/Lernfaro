"""AI question drafts: account isolation and the adults-only gate over the real guard.

Each account's drafts live on that account's own learning paths. Knowledge-base
visibility is the only thing faked: ``kb1`` resolves to a synthetic PDF for the
first account only, which is how another account's KB looks to the second.
The deterministic test generator is used; no model provider is ever called.
"""

from __future__ import annotations

import pymupdf
import pytest

from deeptutor.learning import question_drafting as drafting
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import LearningStore
from deeptutor.learning.tests.test_practice import PATH, _build_progress
from tests.multi_user.test_adaptive_practice import BASE, _auth, _client, _identity

PAGE = (
    "Photosynthesis happens in the chloroplast of a plant cell. "
    "Light energy is captured by chlorophyll pigments. "
    "Oxygen is released as a by-product of splitting water."
)


@pytest.fixture(autouse=True)
def _test_generator(monkeypatch):
    monkeypatch.setenv(drafting.PROVIDER_ENV, drafting.TEST_PROVIDER_ID)
    drafting.set_generator_override(None)

    async def _forbidden(*_args, **_kwargs):
        raise AssertionError("a real model provider was called")

    monkeypatch.setattr("deeptutor.services.llm.complete", _forbidden)


def _kb_for(owner_id: str, tmp_path, monkeypatch) -> None:
    from deeptutor.multi_user.paths import current_owner_id

    path = tmp_path / "owned.pdf"
    document = pymupdf.open()
    document.new_page().insert_textbox(pymupdf.Rect(72, 72, 540, 760), PAGE, fontsize=11)
    document.save(path)
    document.close()

    def resolve(kb_ref, document_key):
        if kb_ref == "kb1" and document_key == "owned.pdf" and current_owner_id() == owner_id:
            return path
        return None

    monkeypatch.setattr("deeptutor.multi_user.knowledge_access.resolve_kb_document_path", resolve)


def _seed(user_id: str) -> None:
    from deeptutor.multi_user.paths import user_context

    with user_context(_identity(user_id)):
        LearningService(LearningStore()).store.save(_build_progress({"kp1": "m1"}))


def _body(request_id="iso-request-01"):
    return {
        "path_id": PATH,
        "objective_id": "kp1",
        "language": "en",
        "count": 2,
        "request_id": request_id,
        "source": {"kind": "pdf_pages", "kb_ref": "kb1", "document_key": "owned.pdf", "pages": [1]},
    }


def test_drafts_are_private_to_the_account_that_generated_them(
    mu_isolated_root, monkeypatch, tmp_path
):
    client, first, second = _client(mu_isolated_root, monkeypatch)
    _kb_for(first["id"], tmp_path, monkeypatch)
    _seed(first["id"])

    created = client.post(f"{BASE}/drafts/generate", json=_body(), headers=_auth("first"))
    assert created.status_code == 201, created.text
    draft = created.json()["drafts"][0]
    other = _auth("second")

    # No such path in the second account: nothing is listable, editable or approvable.
    assert client.get(f"{BASE}/drafts", params={"path_id": PATH}, headers=other).status_code == 404
    url = f"{BASE}/drafts/{PATH}/{draft['draft_id']}"
    assert client.post(f"{url}/approve", json={}, headers=other).status_code == 404
    assert client.post(f"{url}/reject", headers=other).status_code == 404
    assert client.delete(url, headers=other).status_code == 404

    # Same path id in the second account is a different record, and the first
    # account's PDF is not readable from it.
    _seed(second["id"])
    assert client.get(f"{BASE}/drafts", params={"path_id": PATH}, headers=other).json() == {
        "drafts": []
    }
    assert client.post(f"{url}/approve", json={}, headers=other).status_code == 404
    foreign = client.post(f"{BASE}/drafts/generate", json=_body("iso-request-02"), headers=other)
    assert foreign.status_code == 404
    assert foreign.json()["detail"]["code"] == "source_unavailable"

    # A replayed request id from the other account does not return the first's drafts.
    replay = client.post(f"{BASE}/drafts/generate", json=_body(), headers=other)
    assert replay.status_code == 404

    mine = client.get(f"{BASE}/drafts", params={"path_id": PATH}, headers=_auth("first")).json()
    assert draft["draft_id"] in {d["draft_id"] for d in mine["drafts"]}
    approved = client.post(f"{url}/approve", json={}, headers=_auth("first"))
    assert approved.status_code == 200, approved.text
    theirs = client.get(f"{BASE}/items", params={"path_id": PATH}, headers=other).json()
    assert theirs["items"] == []


def test_drafting_sits_behind_the_adults_only_gate(mu_isolated_root, monkeypatch, tmp_path):
    from deeptutor.multi_user import audience

    monkeypatch.setenv(audience.AUDIENCE_ENV, audience.MODE_ADULTS_ONLY)
    client, first, _second = _client(mu_isolated_root, monkeypatch, audience_routes=True)
    _kb_for(first["id"], tmp_path, monkeypatch)
    _seed(first["id"])
    for method, url, body in (
        ("get", f"{BASE}/drafting/status", None),
        ("post", f"{BASE}/drafts/generate", _body()),
        ("get", f"{BASE}/drafts?path_id={PATH}", None),
    ):
        payload = {"json": body} if body is not None else {}
        assert getattr(client, method)(url, **payload).status_code == 401
        kwargs = {"headers": _auth("first"), **payload}
        refused = getattr(client, method)(url, **kwargs)
        assert refused.status_code == 403, (url, refused.text)
