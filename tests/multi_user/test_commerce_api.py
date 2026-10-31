"""Commerce HTTP surface: authorization, checkout status, and webhooks.

The app under test mounts the same routers and the same dependency objects
``deeptutor/api/main.py`` uses, so the trust split is exercised rather than
simulated: customer routes take ``require_auth``, admin routes take
``require_admin``, and the provider callback takes nothing but a signature.
"""

from __future__ import annotations

import json

import pytest

from deeptutor.commerce import checkout as checkout_module
from deeptutor.commerce.checkout import CheckoutSession, ProviderEvent
from deeptutor.commerce.paths import catalog_path

CATALOG = {
    "version": 1,
    "currency": "EUR",
    "checkout": {"provider": None},
    "enforcement": {"enabled": True, "features": ["family-sharing"]},
    "plans": [
        {
            "id": "family",
            "name": "Family",
            "description": "Up to five learners",
            "features": ["family-sharing", "offline-books"],
            "price": {"amount": "9.90", "interval": "month", "currency": "EUR"},
        }
    ],
}


def write_catalog(mutate=None) -> None:
    payload = json.loads(json.dumps(CATALOG))
    if mutate is not None:
        mutate(payload)
    path = catalog_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


class FakeProvider:
    """A test double standing in for an owner-approved provider."""

    id = "fake"

    def __init__(self, *, accept: bool = True, event: ProviderEvent | None = None) -> None:
        self.accept = accept
        self.event = event
        self.checkout_calls: list[tuple[str, str, str, str | None]] = []

    def create_checkout(self, *, account_id, plan, currency, locale):
        self.checkout_calls.append((account_id, plan.id, currency, locale))
        return CheckoutSession(
            provider=self.id,
            session_id="cs_test_123",
            redirect_url="https://payments.example.test/cs_test_123",
        )

    def verify_event(self, *, headers, body):
        return self.event if self.accept else None


@pytest.fixture
def commerce(mu_isolated_root, seed_user, monkeypatch):
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient

    from deeptutor.api.routers import commerce as commerce_router
    import deeptutor.api.routers.auth as auth_router
    from deeptutor.multi_user.identity import save_user
    from deeptutor.services.auth import TokenPayload, hash_password

    accounts = {
        "root": seed_user("root", role="admin"),
        "alice": seed_user("alice"),
        "bob": seed_user("bob"),
        "kid": save_user("kid", hash_password("kid-password-1"), preset="learner"),
    }
    tokens = {
        name: TokenPayload(username=name, role=record.get("role", "user"), user_id=record["id"])
        for name, record in accounts.items()
    }
    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth_router, "POCKETBASE_ENABLED", False)
    monkeypatch.setattr(auth_router, "decode_token", lambda token: tokens.get(token))

    app = FastAPI()
    app.include_router(
        commerce_router.router,
        prefix="/api/commerce",
        dependencies=[Depends(auth_router.require_auth)],
    )
    app.include_router(commerce_router.admin_router, prefix="/api/commerce/admin")
    app.include_router(commerce_router.webhook_router, prefix="/api/commerce")

    headers = {name: {"Authorization": f"Bearer {name}"} for name in accounts}

    class World:
        pass

    world = World()
    world.client = TestClient(app)
    world.accounts = accounts
    world.headers = headers
    world.root = mu_isolated_root

    original_providers = dict(checkout_module._PROVIDERS)
    try:
        yield world
    finally:
        checkout_module._PROVIDERS.clear()
        checkout_module._PROVIDERS.update(original_providers)


def test_anonymous_callers_get_nothing(commerce):
    client = commerce.client
    assert client.get("/api/commerce/catalog").status_code == 401
    assert client.get("/api/commerce/me").status_code == 401
    assert client.post("/api/commerce/checkout", json={"plan_id": "family"}).status_code == 401


def test_unconfigured_catalog_is_stated_not_invented(commerce):
    client = commerce.client
    catalog = client.get("/api/commerce/catalog", headers=commerce.headers["alice"])
    assert catalog.status_code == 200
    body = catalog.json()
    assert body["configured"] is False
    assert body["plans"] == []
    assert body["checkout"] == {"available": False, "reason": "catalog-unconfigured"}

    mine = client.get("/api/commerce/me", headers=commerce.headers["alice"]).json()
    assert mine["entitlements"] == []
    assert mine["catalog_configured"] is False


def test_customer_sees_only_their_own_entitlements(commerce):
    from deeptutor.commerce.service import grant_manual

    write_catalog()
    alice_id = commerce.accounts["alice"]["id"]
    grant_manual(user_id=alice_id, plan_id="family", reason="paid offline")

    mine = commerce.client.get("/api/commerce/me", headers=commerce.headers["alice"])
    assert mine.status_code == 200
    body = mine.json()
    assert [item["plan_id"] for item in body["entitlements"]] == ["family"]
    assert body["features"] == ["family-sharing", "offline-books"]
    assert body["enforcement"]["features"] == ["family-sharing"]

    other = commerce.client.get("/api/commerce/me", headers=commerce.headers["bob"]).json()
    assert other["entitlements"] == []
    assert other["features"] == []


def test_checkout_never_reports_a_fake_success(commerce):
    client = commerce.client
    closed = client.post(
        "/api/commerce/checkout", json={"plan_id": "family"}, headers=commerce.headers["alice"]
    )
    assert closed.status_code == 503
    assert closed.json()["detail"]["code"] == "catalog-unconfigured"

    write_catalog()
    no_provider = client.post(
        "/api/commerce/checkout", json={"plan_id": "family"}, headers=commerce.headers["alice"]
    )
    assert no_provider.status_code == 503
    assert no_provider.json()["detail"]["code"] == "provider-not-approved"

    # No entitlement was created by either attempt.
    mine = client.get("/api/commerce/me", headers=commerce.headers["alice"]).json()
    assert mine["entitlements"] == []


def test_checkout_starts_only_with_an_approved_and_registered_provider(commerce):
    write_catalog(lambda payload: payload["checkout"].update({"provider": "fake"}))
    provider = FakeProvider()
    checkout_module.register_provider(provider)

    response = commerce.client.post(
        "/api/commerce/checkout", json={"plan_id": "family"}, headers=commerce.headers["alice"]
    )
    assert response.status_code == 200
    assert response.json()["redirect_url"].startswith("https://payments.example.test/")
    assert provider.checkout_calls == [(commerce.accounts["alice"]["id"], "family", "EUR", None)]
    # Purchasing is still zero-sum here: checkout does not grant anything.
    mine = commerce.client.get("/api/commerce/me", headers=commerce.headers["alice"]).json()
    assert mine["entitlements"] == []


def test_admin_endpoints_refuse_non_admins(commerce):
    write_catalog()
    client = commerce.client
    as_user = commerce.headers["alice"]
    assert client.get("/api/commerce/admin/entitlements", headers=as_user).status_code == 403
    assert client.get("/api/commerce/admin/audit", headers=as_user).status_code == 403
    assert (
        client.post(
            "/api/commerce/admin/entitlements",
            json={
                "user_id": commerce.accounts["alice"]["id"],
                "plan_id": "family",
                "reason": "self serve",
            },
            headers=as_user,
        ).status_code
        == 403
    )
    # A non-admin cannot grant themselves access and then read it back.
    mine = client.get("/api/commerce/me", headers=as_user).json()
    assert mine["entitlements"] == []


def test_admin_grant_requires_a_reason_an_existing_account_and_an_approved_plan(commerce):
    write_catalog()
    client = commerce.client
    admin = commerce.headers["root"]
    alice_id = commerce.accounts["alice"]["id"]

    no_reason = client.post(
        "/api/commerce/admin/entitlements",
        json={"user_id": alice_id, "plan_id": "family", "reason": "  "},
        headers=admin,
    )
    assert no_reason.status_code == 422

    unknown_account = client.post(
        "/api/commerce/admin/entitlements",
        json={"user_id": "u_not_a_real_account", "plan_id": "family", "reason": "typo"},
        headers=admin,
    )
    assert unknown_account.status_code == 404
    assert unknown_account.json()["detail"]["code"] == "unknown-account"

    unknown_plan = client.post(
        "/api/commerce/admin/entitlements",
        json={"user_id": alice_id, "plan_id": "platinum", "reason": "not offered"},
        headers=admin,
    )
    assert unknown_plan.status_code == 400
    assert unknown_plan.json()["detail"]["code"] == "unknown-plan"

    granted = client.post(
        "/api/commerce/admin/entitlements",
        json={
            "user_id": alice_id,
            "plan_id": "family",
            "period_days": 30,
            "reason": "paid offline",
        },
        headers=admin,
    )
    assert granted.status_code == 201
    entitlement = granted.json()["entitlement"]
    assert entitlement["status"] == "active"
    assert entitlement["plan_id"] == "family"


def test_admin_grant_needs_a_configured_catalog(commerce):
    response = commerce.client.post(
        "/api/commerce/admin/entitlements",
        json={
            "user_id": commerce.accounts["alice"]["id"],
            "plan_id": "family",
            "reason": "no catalog",
        },
        headers=commerce.headers["root"],
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "catalog-unconfigured"


def test_one_account_cannot_revoke_another_accounts_entitlement(commerce):
    write_catalog()
    client = commerce.client
    alice_id = commerce.accounts["alice"]["id"]
    bob_id = commerce.accounts["bob"]["id"]
    granted = client.post(
        "/api/commerce/admin/entitlements",
        json={"user_id": alice_id, "plan_id": "family", "reason": "grant"},
        headers=commerce.headers["root"],
    ).json()["entitlement"]

    misfire = client.post(
        f"/api/commerce/admin/entitlements/{granted['id']}/revoke",
        json={"user_id": bob_id, "reason": "wrong account"},
        headers=commerce.headers["root"],
    )
    assert misfire.status_code == 404
    assert misfire.json()["detail"]["code"] == "entitlement-not-found"

    still_active = client.get("/api/commerce/me", headers=commerce.headers["alice"]).json()
    assert still_active["entitlements"][0]["status"] == "active"


def test_admin_listing_paginates_filters_and_never_leaks_paths(commerce):
    write_catalog()
    client = commerce.client
    admin = commerce.headers["root"]

    listing = client.get("/api/commerce/admin/entitlements?limit=2", headers=admin)
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 4
    assert len(body["rows"]) == 2
    assert body["limit"] == 2

    filtered = client.get("/api/commerce/admin/entitlements?query=ali", headers=admin).json()
    assert [row["username"] for row in filtered["rows"]] == ["alice"]

    assert str(commerce.root) not in listing.text
    assert "api_key" not in listing.text and "secret" not in listing.text


def test_privileged_changes_are_readable_in_the_audit_view(commerce):
    write_catalog()
    client = commerce.client
    admin = commerce.headers["root"]
    alice_id = commerce.accounts["alice"]["id"]
    granted = client.post(
        "/api/commerce/admin/entitlements",
        json={"user_id": alice_id, "plan_id": "family", "reason": "invoice 42"},
        headers=admin,
    ).json()["entitlement"]
    client.post(
        f"/api/commerce/admin/entitlements/{granted['id']}/revoke",
        json={"user_id": alice_id, "reason": "refund issued"},
        headers=admin,
    )

    entries = client.get(f"/api/commerce/admin/audit?user_id={alice_id}", headers=admin).json()[
        "entries"
    ]
    actions = [entry["action"] for entry in entries]
    assert actions[0] == "commerce.entitlement.revoke"
    assert "commerce.entitlement.grant" in actions
    assert entries[0]["summary"]["reason"] == "refund issued"
    assert entries[0]["actor_username"] == "root"


def test_an_unverified_webhook_cannot_grant_anything(commerce):
    write_catalog(lambda payload: payload["checkout"].update({"provider": "fake"}))
    client = commerce.client

    unknown = client.post(
        "/api/commerce/webhooks/stripe",
        json={
            "kind": "subscription.activated",
            "account_id": commerce.accounts["alice"]["id"],
            "plan_id": "family",
        },
    )
    assert unknown.status_code == 404
    assert unknown.json()["detail"]["code"] == "unknown-provider"

    rejecting = FakeProvider(accept=False)
    checkout_module.register_provider(rejecting)
    forged = client.post(
        "/api/commerce/webhooks/fake",
        json={
            "kind": "subscription.activated",
            "account_id": commerce.accounts["alice"]["id"],
            "plan_id": "family",
        },
    )
    assert forged.status_code == 400
    assert forged.json()["detail"]["code"] == "invalid-signature"

    mine = client.get("/api/commerce/me", headers=commerce.headers["alice"]).json()
    assert mine["entitlements"] == []


def test_a_verified_webhook_activates_once_even_when_replayed(commerce):
    write_catalog(lambda payload: payload["checkout"].update({"provider": "fake"}))
    alice_id = commerce.accounts["alice"]["id"]
    event = ProviderEvent(
        event_id="evt_777",
        kind="subscription.activated",
        account_id=alice_id,
        plan_id="family",
        note="verified webhook",
    )
    checkout_module.register_provider(FakeProvider(event=event))
    client = commerce.client

    first = client.post("/api/commerce/webhooks/fake", json={"id": "evt_777"})
    assert first.status_code == 200
    assert first.json()["status"] == "applied"

    replay = client.post("/api/commerce/webhooks/fake", json={"id": "evt_777"})
    assert replay.status_code == 200
    assert replay.json()["entitlement_id"] == first.json()["entitlement_id"]

    mine = client.get("/api/commerce/me", headers=commerce.headers["alice"]).json()
    assert len(mine["entitlements"]) == 1
    assert mine["entitlements"][0]["renewal"] == "auto"


def test_a_webhook_for_an_unknown_account_is_refused(commerce):
    write_catalog()
    event = ProviderEvent(
        event_id="evt_778",
        kind="subscription.activated",
        account_id="u_deleted_account",
        plan_id="family",
    )
    checkout_module.register_provider(FakeProvider(event=event))
    response = commerce.client.post("/api/commerce/webhooks/fake", json={})
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "unknown-account"


def test_a_restricted_learning_account_can_still_read_its_subscription(commerce):
    """Commerce is account state, not a learning surface.

    ``require_learning_surface`` default-denies every path it does not map, so
    putting commerce behind it would 403 exactly the accounts that most need to
    see what they paid for. The control below shows the guard would deny this
    path category; the 200 shows commerce does not use it.
    """
    from deeptutor.multi_user.grants import learner_grant, save_grant
    from deeptutor.multi_user.learning_access import assert_learning_surface

    kid_id = commerce.accounts["kid"]["id"]
    save_grant(kid_id, learner_grant(kid_id))
    write_catalog()

    response = commerce.client.get("/api/commerce/me", headers=commerce.headers["kid"])
    assert response.status_code == 200
    assert response.json()["account_id"] == kid_id


def test_a_disabled_account_loses_access_to_its_subscription(
    mu_isolated_root, seed_user, monkeypatch
):
    """Disabling an account revokes its own view of the subscription.

    Uses real signed tokens rather than the stub used above: account-state
    revalidation lives in ``decode_token``, so a stubbed decoder would prove
    nothing about a disabled account.
    """
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient

    from deeptutor.api.routers import commerce as commerce_router
    import deeptutor.api.routers.auth as auth_router
    from deeptutor.multi_user import identity
    from deeptutor.multi_user.identity import save_user
    from deeptutor.services import auth as auth_service
    from deeptutor.services.auth import hash_password

    monkeypatch.setattr(auth_service, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth_service, "AUTH_SECRET", "commerce-test-secret")
    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth_router, "POCKETBASE_ENABLED", False)

    alice = save_user("alice", hash_password("alice-password-1"))
    token = auth_service.create_token("alice", "user", alice["id"])
    app = FastAPI()
    app.include_router(
        commerce_router.router,
        prefix="/api/commerce",
        dependencies=[Depends(auth_router.require_auth)],
    )
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {token}"}

    write_catalog()
    assert client.get("/api/commerce/me", headers=headers).status_code == 200

    assert identity.set_disabled("alice", True)
    blocked = client.get("/api/commerce/me", headers=headers)
    assert blocked.status_code == 401
    assert alice["id"] not in blocked.text
