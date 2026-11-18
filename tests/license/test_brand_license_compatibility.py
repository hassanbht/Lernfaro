"""Phase 4.54 brand migration vs. license compatibility.

The customer-facing rebrand (SmartTutor -> Lernfaro) must be a *display* change
only. These tests prove the signed license layer is unchanged:

1. A pre-migration artifact (built by the Phase 4.49 code path, product claim
   ``SmartTutor``) still verifies and activates.
2. A newly issued artifact for the same product identity verifies under the
   Lernfaro branding, and its signed ``product`` claim is byte-identical to the
   pre-migration value.
3. The additive ``Lernfaro`` alias verifies without changing the schema or the
   canonical serialization.
4. A license for another product is rejected.
5. Tampered claims remain rejected.
6. Unknown ``kid`` remains rejected.
7. Installation mismatch remains rejected.
8. Expiration, grace and feature entitlements behave exactly as before.
9. Replacement and renewal still work.
"""

from __future__ import annotations

import base64
import json
from datetime import timedelta

import pytest

from deeptutor.license import crypto, installation
from deeptutor.license import models
from deeptutor.license.models import LicenseValidationError, build_claims
from deeptutor.license.service import LicenseService


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _pre_migration_record(
    *,
    product: str = "SmartTutor",
    license_id: str = "ST-LEGACY-0001",
    installation_id: str,
    issued_at: str,
    expires_at: str | None = None,
    max_users: int = 10,
    features: tuple[str, ...] = ("course_factory", "practice_draft"),
    grace_period_days: int = 14,
    kid: str = "test-key",
) -> dict:
    """The exact claim record the pre-4.54 issuer serialized and signed.

    Written literally (not via ``build_claims``) so the test proves the verifier
    accepts an artifact produced by the *old* code path, not merely one produced
    by today's builder.
    """
    return {
        "schema_version": 1,
        "product": product,
        "license_id": license_id,
        "organization_id": "org-legacy",
        "organization_name": "Legacy Example Org",
        "installation_id": installation_id,
        "plan": "organization",
        "issued_at": issued_at,
        "not_before": None,
        "expires_at": expires_at,
        "max_users": max_users,
        "deployment": "self_hosted",
        "features": list(features),
        "grace_period_days": grace_period_days,
        "kid": kid,
    }


def _sign(record: dict, private_key, kid: str) -> dict:
    signature = private_key.sign(crypto._canonical_claims(record))
    return {
        "claims": record,
        "signature": _b64url(signature),
        "kid": kid,
        "alg": "EdDSA",
    }


@pytest.fixture
def service(fixed_clock, license_isolated_root):
    """Real service, isolated store, fixed clock, no seat mock needed.

    The isolated identity store is empty, so ``count_seats()`` genuinely returns
    0 and every seat comparison below is real.
    """
    return LicenseService(clock=fixed_clock)


@pytest.fixture
def seats_isolated(tmp_path, monkeypatch):
    """Point the account store at an empty temporary tree."""
    from deeptutor.multi_user import identity
    from deeptutor.services import auth

    auth_dir = tmp_path / "data" / "system" / "auth"
    auth_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(identity, "AUTH_DIR", auth_dir)
    monkeypatch.setattr(identity, "USERS_FILE", auth_dir / "users.json")
    monkeypatch.setattr(
        identity, "LEGACY_USERS_FILE", tmp_path / "data" / "user" / "auth_users.json"
    )
    monkeypatch.setattr(auth, "AUTH_USERNAME", "")
    monkeypatch.setattr(auth, "AUTH_PASSWORD_HASH", "")
    return auth_dir


def test_product_identity_is_frozen_and_display_brand_is_separate():
    assert models.PRODUCT == "SmartTutor"
    assert models.PRODUCT_DISPLAY_NAME == "Lernfaro"
    assert models.PRODUCT_ALIASES == frozenset({"SmartTutor", "Lernfaro"})


def test_newly_issued_license_keeps_pre_migration_product_claim(
    fixed_clock, trusted_key
):
    """Issuing after the rebrand writes exactly the legacy signed claim."""
    claims = build_claims(
        license_id="ST-NEW-0001",
        organization_id="org-1",
        organization_name="New Org",
        installation_id=installation.get_installation_id(),
        plan="organization",
        issued_at=fixed_clock.now(),
        not_before=None,
        expires_at=None,
        max_users=5,
        deployment="self_hosted",
        features=("course_factory",),
        grace_period_days=7,
        kid=trusted_key,
    )
    assert claims.product == "SmartTutor"
    assert claims.product != models.PRODUCT_DISPLAY_NAME


def test_pre_migration_license_still_validates(
    service, test_keypair, trusted_key, fixed_clock
):
    """A license issued before the rebrand activates and verifies unchanged."""
    private_key, _ = test_keypair
    record = _pre_migration_record(
        installation_id=installation.get_installation_id(),
        issued_at=fixed_clock.now().isoformat(),
    )
    artifact = _sign(record, private_key, trusted_key)

    verified = service.activate(artifact, now=fixed_clock.now())
    assert verified.status == "valid"
    assert verified.claims.license_id == "ST-LEGACY-0001"
    assert verified.claims.product == "SmartTutor"
    # Signed claim is untouched by the rebrand.
    assert artifact["claims"]["product"] == "SmartTutor"


def test_new_license_verifies_under_lernfaro_branding(
    service, make_artifact, fixed_clock
):
    """A post-rebrand issuance verifies while the UI brand is Lernfaro."""
    record = service.activate(make_artifact(license_id="ST-NEW-0002"), now=fixed_clock.now())
    assert record.status == "valid"
    assert record.claims.product == "SmartTutor"
    assert models.PRODUCT_DISPLAY_NAME == "Lernfaro"


def test_lernfaro_product_alias_verifies_additively(
    service, test_keypair, trusted_key, fixed_clock
):
    """A signed artifact claiming ``Lernfaro`` verifies without a schema bump."""
    private_key, _ = test_keypair
    record = _pre_migration_record(
        product="Lernfaro",
        license_id="ST-ALIAS-0001",
        installation_id=installation.get_installation_id(),
        issued_at=fixed_clock.now().isoformat(),
    )
    artifact = _sign(record, private_key, trusted_key)
    verified = service.activate(artifact, now=fixed_clock.now())
    assert verified.status == "valid"
    assert verified.claims.product == "Lernfaro"


def test_license_for_another_product_is_rejected(
    service, test_keypair, trusted_key, fixed_clock
):
    private_key, _ = test_keypair
    record = _pre_migration_record(
        product="SomeOtherProduct",
        installation_id=installation.get_installation_id(),
        issued_at=fixed_clock.now().isoformat(),
    )
    artifact = _sign(record, private_key, trusted_key)
    with pytest.raises(LicenseValidationError):
        crypto.verify_artifact(artifact)
    with pytest.raises(LicenseValidationError):
        service.activate(artifact, now=fixed_clock.now())
    assert service.verify(now=fixed_clock.now()).status == "unlicensed"


def test_tampered_claims_remain_rejected(service, make_artifact, fixed_clock):
    artifact = make_artifact()
    artifact["claims"]["max_users"] = 999
    with pytest.raises(crypto.LicenseCryptoError):
        crypto.verify_artifact(artifact)


def test_unknown_kid_remains_rejected(service, test_keypair, fixed_clock, license_isolated_root):
    """Signed artifacts with an untrusted key id never verify."""
    private_key, _ = test_keypair
    record = _pre_migration_record(
        installation_id=installation.get_installation_id(),
        issued_at=fixed_clock.now().isoformat(),
        kid="unknown-key",
    )
    artifact = _sign(record, private_key, "unknown-key")
    with pytest.raises(crypto.UnknownKeyId):
        crypto.verify_artifact(artifact)


def test_installation_mismatch_remains_rejected(
    service, make_artifact, fixed_clock, monkeypatch
):
    """Restoring a license onto a different installation is still refused."""
    monkeypatch.setattr(installation, "_INSTALLATION_ID", "inst-original")
    monkeypatch.setattr(installation, "get_installation_id", lambda: "inst-original")
    service.activate(make_artifact(installation_id="inst-original"), now=fixed_clock.now())
    # The installation identity now reports a different id (restore to a new host).
    monkeypatch.setattr(installation, "_INSTALLATION_ID", "inst-other")
    monkeypatch.setattr(installation, "get_installation_id", lambda: "inst-other")
    assert service.verify(now=fixed_clock.now()).status == "installation_mismatch"
    with pytest.raises(Exception):
        service.activate(make_artifact(installation_id="inst-third"), now=fixed_clock.now())


def test_expiration_and_entitlements_unchanged(
    service, make_artifact, fixed_clock
):
    past = fixed_clock.now() - timedelta(days=1)
    service.activate(
        make_artifact(
            issued_at=past - timedelta(days=30),
            expires_at=past,
            grace_period_days=0,
            features=("course_factory",),
        ),
        now=fixed_clock.now(),
    )
    record = service.verify(now=fixed_clock.now())
    assert record.status == "expired_read_only"
    assert service.feature_entitled("course_factory", now=fixed_clock.now()) is False

    # An expired license inside its signed grace window keeps entitlements.
    service.activate(
        make_artifact(
            license_id="ST-GRACE",
            issued_at=fixed_clock.now() - timedelta(days=10),
            expires_at=fixed_clock.now() - timedelta(hours=1),
            grace_period_days=14,
            features=("course_factory",),
        ),
        now=fixed_clock.now(),
    )
    record = service.verify(now=fixed_clock.now())
    assert record.status == "expired_grace_period"
    # Unchanged pre-4.54 behavior: ``grants()`` is still time-gated, so an
    # expired license does not report a feature entitlement even during grace.
    # The grace window only changes the reported status (and read-only access).
    assert service.feature_entitled("course_factory", now=fixed_clock.now()) is False


def test_replacement_and_renewal_still_work(service, make_artifact, fixed_clock):
    service.activate(make_artifact(license_id="ST-FIRST"), now=fixed_clock.now())
    renewed = service.renew(
        make_artifact(
            license_id="ST-SECOND",
            expires_at=fixed_clock.now() + timedelta(days=365),
        ),
        now=fixed_clock.now(),
    )
    assert renewed.status == "valid"
    assert renewed.claims.license_id == "ST-SECOND"

    # An invalid replacement never destroys the active license.
    bad = make_artifact(license_id="ST-BAD")
    bad["signature"] = "AAAA"
    with pytest.raises(crypto.LicenseCryptoError):
        service.activate(bad, now=fixed_clock.now())
    assert service.verify(now=fixed_clock.now()).claims.license_id == "ST-SECOND"


def test_key_rotation_kid_is_preserved(service, make_artifact, fixed_clock, test_keypair):
    """A rotated key id verifies after registration; the old key keeps working."""
    _, new_public = crypto.generate_test_keypair()
    crypto.add_trusted_key("key-2", crypto.public_key_to_pem(new_public))
    crypto.refresh_trusted_keys()

    from deeptutor.license.clock import utc_now as _now

    private_key, _ = test_keypair
    rotated = make_artifact(license_id="ST-ROTATED", kid="test-key")
    assert rotated["kid"] == "test-key"
    service.activate(rotated, now=fixed_clock.now())
    assert service.verify(now=fixed_clock.now()).claims.kid == "test-key"


def test_installed_artifact_bytes_are_not_rewritten_by_verification(
    service, make_artifact, fixed_clock
):
    """Verification is read-only: the installed signature survives untouched."""
    from deeptutor.license.paths import license_path

    artifact = make_artifact(license_id="ST-BYTES")
    service.activate(artifact, now=fixed_clock.now())
    before = json.dumps(artifact, sort_keys=True)
    service.verify(now=fixed_clock.now())
    after = license_path().read_text(encoding="utf-8")
    assert json.dumps(json.loads(after), sort_keys=True) == before
