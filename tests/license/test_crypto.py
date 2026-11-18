"""Cryptographic license verification: signatures, keys, algorithms, fail closed."""

from __future__ import annotations

import json

import pytest

from deeptutor.license import crypto
from deeptutor.license.crypto import (
    UnsupportedAlgorithm,
    UnknownKeyId,
    generate_test_keypair,
    load_private_key_from_pem,
    public_key_to_pem,
    sign_claims,
    verify_artifact,
)
from deeptutor.license.models import build_claims, utc_now


def test_valid_test_license_verifies(make_artifact, trusted_key):
    artifact = make_artifact()
    claims = verify_artifact(artifact)
    assert claims.license_id == "ST-ORG-0001"
    assert claims.kid == "test-key"


def test_tampered_signature_fails(make_artifact, trusted_key):
    artifact = make_artifact()
    artifact["signature"] = "AAAA"  # not a valid signature
    with pytest.raises(crypto.LicenseCryptoError):
        verify_artifact(artifact)


def test_modified_claims_fail(make_artifact, trusted_key, test_keypair):
    artifact = make_artifact()
    artifact["claims"]["max_users"] = 999  # alter a claim without re-signing
    with pytest.raises(crypto.LicenseCryptoError):
        verify_artifact(artifact)


def test_unknown_kid_fails(test_keypair, license_isolated_root):
    # Signed with test-key but test-key is not trusted in this isolated root.
    private_key, _ = test_keypair
    from deeptutor.license.models import build_claims

    claims = build_claims(
        license_id="ST-1", organization_id="org", organization_name="Org",
        installation_id="inst", plan="org", issued_at=utc_now(), not_before=None,
        expires_at=None, max_users=5, deployment="self_hosted",
        features=("course_factory",), grace_period_days=7, kid="test-key",
    )
    artifact = sign_claims(claims, private_key, "test-key")
    with pytest.raises(UnknownKeyId):
        verify_artifact(artifact)


def test_unsupported_algorithm_fails(make_artifact, trusted_key, test_keypair):
    artifact = make_artifact()
    artifact["alg"] = "none"
    artifact["signature"] = ""
    with pytest.raises(UnsupportedAlgorithm):
        verify_artifact(artifact)


def test_missing_claims_fail(trusted_key):
    artifact = {"claims": {}, "signature": "AAAA", "kid": "test-key", "alg": "EdDSA"}
    with pytest.raises(crypto.LicenseValidationError):
        verify_artifact(artifact)


def test_unsupported_schema_version_fails(make_artifact, trusted_key, test_keypair):
    artifact = make_artifact()
    artifact["claims"]["schema_version"] = 99
    with pytest.raises(crypto.LicenseValidationError):
        verify_artifact(artifact)


def test_round_trip_private_public_pem(test_keypair, trusted_key):
    private_key, public_key = test_keypair
    pem_private = crypto.private_key_to_pem(private_key)
    loaded_private = crypto.load_private_key_from_pem(pem_private)
    claims = build_claims(
        license_id="ST-1", organization_id="org", organization_name="Org",
        installation_id="inst", plan="org", issued_at=utc_now(), not_before=None,
        expires_at=None, max_users=5, deployment="self_hosted",
        features=("course_factory",), grace_period_days=7, kid="test-key",
    )
    artifact = sign_claims(claims, loaded_private, "test-key")
    back = verify_artifact(artifact)
    assert back.license_id == "ST-1"


def test_activation_rejects_wrong_installation(make_artifact, trusted_key, license_service):
    artifact = make_artifact(installation_id="inst-other")
    with pytest.raises(Exception):
        license_service.activate(artifact)


def test_refresh_reloads_keys(trusted_key, test_keypair):
    # A second key added after the first load is visible after refresh.
    _, other_public = generate_test_keypair()
    crypto.add_trusted_key("other-key", public_key_to_pem(other_public))
    crypto.refresh_trusted_keys()
    from deeptutor.license.crypto import _TRUSTED_KEYS
    assert "other-key" in _TRUSTED_KEYS
