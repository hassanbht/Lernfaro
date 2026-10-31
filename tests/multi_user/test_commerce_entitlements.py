"""Entitlement domain, persistence, lifecycle and the feature gate.

These tests work on the real store under an isolated runtime home
(``mu_isolated_root``): nothing here reads or writes the developer's
``data/system`` tree, and no database is involved, so the unresolved local
PostgreSQL authentication follow-up does not affect them.
"""

from __future__ import annotations

from datetime import timedelta
import json

import pytest

from deeptutor.commerce import catalog as catalog_module
from deeptutor.commerce import service
from deeptutor.commerce.catalog import CatalogError, parse_catalog
from deeptutor.commerce.models import (
    EntitlementConflict,
    EntitlementStorageError,
    EntitlementValidationError,
    utc_now,
)
from deeptutor.commerce.paths import catalog_path, entitlement_path
from deeptutor.commerce.service import (
    CatalogNotConfigured,
    DuplicateEntitlement,
    PlanUnknown,
    account_features,
    customer_snapshot,
    evaluate_feature,
    grant_manual,
    record_provider_activation,
    renew,
    revoke,
)

FAMILY_FEATURES = ["family-sharing", "offline-books"]


def _plan_payload(**overrides):
    plan = {
        "id": "family",
        "name": "Family",
        "description": "Up to five learners",
        "features": list(FAMILY_FEATURES),
        "price": {"amount": "9.90", "interval": "month", "currency": "EUR"},
        "i18n": {
            "fa-IR": {
                "name": "خانواده",
                "description": "تا پنج زبان‌آموز",
                "features": ["اشتراک خانوادگی", "کتاب‌های آفلاین"],
            }
        },
    }
    plan.update(overrides)
    return plan


def write_catalog(**overrides) -> None:
    payload = {
        "version": 1,
        "currency": "EUR",
        "checkout": {"provider": None},
        "enforcement": {"enabled": True, "features": ["family-sharing"]},
        "plans": [_plan_payload()],
    }
    payload.update(overrides)
    path = catalog_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_absent_catalog_leaves_everything_unconfigured_and_ungated(mu_isolated_root):
    assert catalog_module.load_catalog().configured is False

    with pytest.raises(CatalogNotConfigured):
        grant_manual(user_id="u_alice", plan_id="family", reason="manual test grant")

    # No approved plans means nothing may be gated: attaching the seam must not
    # quietly turn every existing feature into a paid one.
    decision = evaluate_feature("u_alice", "family-sharing")
    assert decision.allowed is True
    assert decision.reason == "not-enforced"

    snapshot = customer_snapshot("u_alice")
    assert snapshot["catalog_configured"] is False
    assert snapshot["entitlements"] == []
    assert snapshot["features"] == []


def test_catalog_rejects_unsafe_or_placeholder_offers(mu_isolated_root):
    bad_prices = [
        {"amount": 9.9, "interval": "month", "currency": "EUR"},  # a float rounds
        {"amount": "9.9.9", "interval": "month", "currency": "EUR"},
        {"amount": "9.90", "interval": "fortnight", "currency": "EUR"},
        {"amount": "9.90", "interval": "month", "currency": "eu"},
    ]
    for price in bad_prices:
        with pytest.raises(CatalogError):
            parse_catalog({"plans": [_plan_payload(price=price)]})

    # A lowercase code is normalised, not rejected: the stored value is always
    # the ISO-4217 spelling the client formats with.
    normalized = parse_catalog(
        {"plans": [_plan_payload(price={"amount": "9.90", "interval": "Month", "currency": "eur"})]}
    )
    assert normalized.plans[0].price.currency == "EUR"
    assert normalized.plans[0].price.interval == "month"

    with pytest.raises(CatalogError):
        parse_catalog({"plans": [_plan_payload(features=["Not A Slug"])]})
    with pytest.raises(CatalogError):
        parse_catalog({"plans": [_plan_payload(id="Family Plan")]})
    with pytest.raises(CatalogError):
        parse_catalog({"plans": [_plan_payload(name="")]})
    with pytest.raises(CatalogError):
        parse_catalog({"plans": [_plan_payload(), _plan_payload()]})
    # A catalog is customer-readable: it may not carry provider credentials.
    with pytest.raises(CatalogError):
        parse_catalog({"plans": [_plan_payload(api_key="sk_live_123")]})


def test_catalog_localizes_display_without_inventing_content(mu_isolated_root):
    write_catalog()
    catalog = catalog_module.load_catalog()

    fa = catalog.find("family").public_dict("fa-IR")
    assert fa["name"] == "خانواده"
    assert fa["features"] == ["اشتراک خانوادگی", "کتاب‌های آفلاین"]

    # An unknown locale falls back to the operator's base copy, never to a key.
    de = catalog.find("family").public_dict("de-AT")
    assert de["name"] == "Family"

    payload = {
        "plans": [
            _plan_payload(
                i18n={"fa-IR": {"name": "خانواده", "features": ["فقط یک ویژگی"]}}
            )
        ]
    }
    partial = parse_catalog(payload).find("family").public_dict("fa-IR")
    # A translation that drops a feature is ignored rather than silently
    # under-selling the plan.
    assert partial["features"] == FAMILY_FEATURES


def test_grant_is_stored_by_account_id_and_activates_the_plan_features(mu_isolated_root):
    write_catalog()
    record = grant_manual(
        user_id="u_alice", plan_id="family", period_days=30, reason="paid offline"
    )

    stored = json.loads(entitlement_path("u_alice").read_text(encoding="utf-8"))
    assert stored["user_id"] == "u_alice"
    assert [item["id"] for item in stored["entitlements"]] == [record.id]
    assert stored["entitlements"][0]["source"] == "admin-grant"

    assert account_features("u_alice") == set(FAMILY_FEATURES)
    # Another account is unaffected: records are addressed per stable id.
    assert account_features("u_bob") == set()

    snapshot = customer_snapshot("u_alice", locale="fa-IR")
    assert snapshot["catalog_configured"] is True
    assert snapshot["entitlements"][0]["status"] == "active"
    assert snapshot["entitlements"][0]["plan"]["name"] == "خانواده"
    assert snapshot["active_plan_ids"] == ["family"]
    assert "reason" not in snapshot["entitlements"][0]


def test_a_second_active_grant_for_the_same_plan_is_refused(mu_isolated_root):
    write_catalog()
    grant_manual(user_id="u_alice", plan_id="family", reason="first grant")
    with pytest.raises(DuplicateEntitlement):
        grant_manual(user_id="u_alice", plan_id="family", reason="second grant")


def test_a_pending_grant_grants_nothing_until_it_starts(mu_isolated_root):
    write_catalog()
    now = utc_now()
    record = grant_manual(
        user_id="u_alice",
        plan_id="family",
        starts_at=(now + timedelta(days=5)).isoformat(),
        period_days=30,
        reason="starts next week",
    )
    assert record.effective_status(now) == "pending"
    assert account_features("u_alice") == set()
    assert evaluate_feature("u_alice", "family-sharing").allowed is False
    assert record.effective_status(now + timedelta(days=6)) == "active"


def test_expiry_needs_no_scheduler(mu_isolated_root):
    write_catalog()
    now = utc_now()
    grant_manual(
        user_id="u_alice",
        plan_id="family",
        period_days=1,
        reason="short trial",
    )
    later = now + timedelta(days=2)
    assert account_features("u_alice", now=later) == set()
    snapshot = customer_snapshot("u_alice", now=later)
    assert snapshot["entitlements"][0]["status"] == "expired"
    assert evaluate_feature("u_alice", "family-sharing", now=later).allowed is False


def test_revocation_is_terminal_and_audited(mu_isolated_root, as_user):
    write_catalog()
    # An explicit administrator context keeps the audit actor well defined
    # whatever the developer's local auth settings are.
    with as_user("u_admin", role="admin", username="root"):
        record = grant_manual(
            user_id="u_alice", plan_id="family", reason="initial grant"
        )
        revoked = revoke(
            user_id="u_alice", entitlement_id=record.id, reason="chargeback confirmed"
        )
    assert revoked.effective_status() == "revoked"
    assert account_features("u_alice") == set()

    # Terminal: no path revives a revoked record, so the audit trail stays true.
    with pytest.raises(EntitlementConflict):
        revoked.with_transition("active")

    from deeptutor.multi_user.audit import read_admin_actions

    entries = read_admin_actions(prefix="commerce.", target_user_id="u_alice")
    actions = [entry["action"] for entry in entries]
    assert "commerce.entitlement.revoke" in actions
    revoke_entry = next(
        entry for entry in entries if entry["action"] == "commerce.entitlement.revoke"
    )
    assert revoke_entry["summary"]["reason"] == "chargeback confirmed"
    assert revoke_entry["summary"]["entitlement_id"] == record.id
    assert revoke_entry.get("actor_id")


def test_cancellation_honours_the_period_or_ends_access_immediately(mu_isolated_root):
    write_catalog()
    at_end = grant_manual(user_id="u_alice", plan_id="family", reason="grant one")
    cancelled = service.cancel(
        user_id="u_alice",
        entitlement_id=at_end.id,
        at_period_end=True,
        reason="customer cancelled",
    )
    assert cancelled.cancel_at_period_end is True
    assert cancelled.renewal == "none"
    # Access survives until the paid period ends, then lapses on its own.
    assert cancelled.is_active()
    assert account_features("u_alice") == set(FAMILY_FEATURES)
    assert account_features("u_alice", now=utc_now() + timedelta(days=45)) == set()

    immediate = grant_manual(
        user_id="u_bob", plan_id="family", period_days=10, reason="grant two"
    )
    service.cancel(
        user_id="u_bob",
        entitlement_id=immediate.id,
        at_period_end=False,
        reason="fraud review",
    )
    assert account_features("u_bob") == set()


def test_renewal_extends_the_expiry_and_clears_a_pending_cancellation(mu_isolated_root):
    write_catalog()
    now = utc_now()
    record = grant_manual(
        user_id="u_alice", plan_id="family", period_days=30, reason="initial"
    )
    service.cancel(
        user_id="u_alice",
        entitlement_id=record.id,
        at_period_end=True,
        reason="customer cancelled",
    )
    new_expiry = now + timedelta(days=60)
    renewed = renew(
        user_id="u_alice",
        entitlement_id=record.id,
        expires_at=new_expiry.isoformat(),
        reason="customer re-subscribed",
    )
    assert renewed.expires_at == new_expiry
    assert renewed.cancel_at_period_end is False
    assert renewed.renewal == "manual"
    assert renewed.is_active(now)

    with pytest.raises(EntitlementConflict):
        renew(
            user_id="u_alice",
            entitlement_id=record.id,
            expires_at=(now + timedelta(days=10)).isoformat(),
            reason="shorter than before",
        )

    revoked = revoke(
        user_id="u_alice", entitlement_id=record.id, reason="administrative error"
    )
    with pytest.raises(EntitlementConflict):
        renew(
            user_id="u_alice",
            entitlement_id=revoked.id,
            expires_at=(now + timedelta(days=90)).isoformat(),
            reason="should fail",
        )


def test_unreadable_records_fail_closed_instead_of_looking_unpaid(mu_isolated_root):
    write_catalog()
    path = entitlement_path("u_alice")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")

    decision = evaluate_feature("u_alice", "family-sharing")
    assert decision.allowed is False
    assert decision.reason == "entitlements-unavailable"
    # Reading the customer's own state surfaces the outage rather than empty.
    with pytest.raises(EntitlementStorageError):
        customer_snapshot("u_alice")


def test_a_record_stored_under_another_account_is_refused(mu_isolated_root):
    write_catalog()
    record = grant_manual(user_id="u_alice", plan_id="family", reason="grant")
    path = entitlement_path("u_alice")
    document = json.loads(path.read_text(encoding="utf-8"))
    document["user_id"] = "u_bob"
    path.write_text(json.dumps(document), encoding="utf-8")

    assert record.user_id == "u_alice"
    with pytest.raises(EntitlementStorageError):
        account_features("u_alice")
    # The other account never inherits records from a mislaid document.
    assert account_features("u_bob") == set()


def test_enforcement_requires_the_catalog_to_opt_in(mu_isolated_root):
    write_catalog(enforcement={"enabled": False, "features": ["family-sharing"]})
    assert evaluate_feature("u_alice", "family-sharing").reason == "not-enforced"

    write_catalog(enforcement={"enabled": True, "features": ["family-sharing"]})
    denied = evaluate_feature("u_alice", "family-sharing")
    assert denied.allowed is False
    assert denied.reason == "entitlement-required"
    # A feature the operator did not list stays available.
    assert evaluate_feature("u_alice", "offline-books").reason == "not-enforced"

    grant_manual(user_id="u_alice", plan_id="family", reason="grant")
    assert evaluate_feature("u_alice", "family-sharing").allowed is True


def test_provider_activation_is_idempotent(mu_isolated_root):
    write_catalog()
    first = record_provider_activation(
        user_id="u_alice",
        plan_id="family",
        provider_event_id="evt_001",
        reason="verified provider event",
    )
    replay = record_provider_activation(
        user_id="u_alice",
        plan_id="family",
        provider_event_id="evt_001",
        reason="verified provider event",
    )
    assert replay.id == first.id
    assert len(service.account_entitlements("u_alice")) == 1

    with pytest.raises(DuplicateEntitlement):
        record_provider_activation(
            user_id="u_alice",
            plan_id="family",
            provider_event_id="evt_002",
            reason="a second purchase while active",
        )


def test_grant_validates_reason_plan_and_period(mu_isolated_root):
    write_catalog()
    with pytest.raises(EntitlementValidationError):
        grant_manual(user_id="u_alice", plan_id="family", reason="   ")
    with pytest.raises(EntitlementValidationError):
        grant_manual(user_id="u_alice", plan_id="family", reason="x" * 501)
    with pytest.raises(PlanUnknown):
        grant_manual(user_id="u_alice", plan_id="platinum", reason="not in catalog")
    with pytest.raises(EntitlementValidationError):
        grant_manual(
            user_id="u_alice", plan_id="family", period_days=5000, reason="too long"
        )
    with pytest.raises(EntitlementValidationError):
        grant_manual(
            user_id="u_alice",
            plan_id="family",
            starts_at=utc_now().isoformat(),
            expires_at=(utc_now() - timedelta(days=1)).isoformat(),
            reason="ends before it starts",
        )
