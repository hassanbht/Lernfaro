"""License service: status, activation, renewal, seats, entitlements, generation rule."""

from __future__ import annotations

from datetime import timedelta

import pytest

from deeptutor.license import config as license_config
from deeptutor.license.models import (
    LicenseStatus,
    build_claims,
    utc_now,
)
from deeptutor.license.service import LicenseService, SeatLimitReached, license_service


def test_no_license_is_unlicensed(license_service, fixed_clock):
    record = license_service.verify(now=fixed_clock.now())
    assert record.status == "unlicensed"
    assert record.claims is None


def test_activate_valid_license(license_service, make_artifact, fixed_clock, monkeypatch):
    monkeypatch.setattr(license_service, "count_seats", lambda: 0)
    artifact = make_artifact()
    record = license_service.activate(artifact, now=fixed_clock.now())
    assert record.status == "valid"
    assert record.claims.license_id == "ST-ORG-0001"
    assert record.seats_available == 10


def test_invalid_activation_leaves_no_license(license_service, make_artifact, fixed_clock):
    artifact = make_artifact()
    artifact["signature"] = "tampered"
    with pytest.raises(Exception):
        license_service.activate(artifact, now=fixed_clock.now())
    record = license_service.verify(now=fixed_clock.now())
    assert record.status == "unlicensed"


def test_renew_replaces_license(license_service, make_artifact, fixed_clock):
    first = make_artifact(license_id="ST-ONE")
    license_service.activate(first, now=fixed_clock.now())
    second = make_artifact(license_id="ST-TWO", expires_at=fixed_clock.now() + timedelta(days=365))
    record = license_service.renew(second, now=fixed_clock.now())
    assert record.status == "valid"
    assert record.claims.license_id == "ST-TWO"


def test_expired_without_grace_is_read_only(license_service, make_artifact, fixed_clock):
    past = fixed_clock.now() - timedelta(days=1)
    artifact = make_artifact(
        issued_at=past - timedelta(days=30),
        expires_at=past,
        grace_period_days=0,
    )
    license_service.activate(artifact, now=fixed_clock.now())
    record = license_service.verify(now=fixed_clock.now())
    assert record.status == "expired_read_only"


def test_expired_within_grace(license_service, make_artifact, fixed_clock):
    past = fixed_clock.now() - timedelta(days=1)
    artifact = make_artifact(
        issued_at=past - timedelta(days=30),
        expires_at=past,
        grace_period_days=14,
    )
    license_service.activate(artifact, now=fixed_clock.now())
    record = license_service.verify(now=fixed_clock.now())
    assert record.status == "expired_grace_period"


def test_not_yet_valid(license_service, make_artifact, fixed_clock):
    future = fixed_clock.now() + timedelta(days=1)
    artifact = make_artifact(not_before=future)
    license_service.activate(artifact, now=fixed_clock.now())
    record = license_service.verify(now=fixed_clock.now())
    assert record.status == "not_yet_valid"


def test_installation_mismatch(
    license_service, make_artifact, fixed_clock, monkeypatch
):
    import deeptutor.license.installation as installation

    # Install a license bound to installation "inst-A".
    monkeypatch.setattr(installation, "_INSTALLATION_ID", "inst-A")
    monkeypatch.setattr(installation, "get_installation_id", lambda: "inst-A")
    license_service.activate(
        make_artifact(installation_id="inst-A"), now=fixed_clock.now()
    )
    # The installation identity now reports "inst-B": the license no longer matches.
    monkeypatch.setattr(installation, "_INSTALLATION_ID", "inst-B")
    monkeypatch.setattr(installation, "get_installation_id", lambda: "inst-B")
    record = license_service.verify(now=fixed_clock.now())
    assert record.status == "installation_mismatch"


def test_feature_entitled(license_service, make_artifact, fixed_clock):
    artifact = make_artifact(features=("course_factory", "visual_tutor"))
    license_service.activate(artifact, now=fixed_clock.now())
    assert license_service.feature_entitled("course_factory", now=fixed_clock.now()) is True
    assert license_service.feature_entitled("visual_tutor", now=fixed_clock.now()) is True
    assert license_service.feature_entitled("practice_draft", now=fixed_clock.now()) is False


def test_can_generate_permissive_without_license(license_service, fixed_clock):
    # Permissive mode (default): license not required.
    assert license_service.can_generate(
        "course_factory", provider_capable=True, now=fixed_clock.now()
    ) is True


def test_can_generate_enforced_requires_license(
    license_service, make_artifact, fixed_clock
):
    license_config.save_license_config(
        license_config.LicenseConfig(enforcement_mode="enforced")
    )
    # No license → blocked.
    assert license_service.can_generate(
        "course_factory", provider_capable=True, now=fixed_clock.now()
    ) is False
    # Valid licensed → allowed.
    license_service.activate(make_artifact(), now=fixed_clock.now())
    assert license_service.can_generate(
        "course_factory", provider_capable=True, now=fixed_clock.now()
    ) is True


def test_can_generate_enforced_blocks_unentitled_feature(
    license_service, make_artifact, fixed_clock
):
    license_config.save_license_config(
        license_config.LicenseConfig(enforcement_mode="enforced")
    )
    license_service.activate(
        make_artifact(features=("visual_tutor",)), now=fixed_clock.now()
    )
    assert license_service.can_generate(
        "course_factory", provider_capable=True, now=fixed_clock.now()
    ) is False
    assert license_service.can_generate(
        "visual_tutor", provider_capable=True, now=fixed_clock.now()
    ) is True


def test_can_generate_enforced_blocks_kill_switch(
    license_service, make_artifact, fixed_clock
):
    license_config.save_license_config(
        license_config.LicenseConfig(
            enforcement_mode="enforced", emergency_kill_switch=True
        )
    )
    license_service.activate(make_artifact(), now=fixed_clock.now())
    assert license_service.can_generate(
        "course_factory", provider_capable=True, now=fixed_clock.now()
    ) is False


def test_can_generate_enforced_requires_provider_capable(
    license_service, make_artifact, fixed_clock
):
    license_config.save_license_config(
        license_config.LicenseConfig(enforcement_mode="enforced")
    )
    license_service.activate(make_artifact(), now=fixed_clock.now())
    assert license_service.can_generate(
        "course_factory", provider_capable=False, now=fixed_clock.now()
    ) is False


def test_seat_counting(license_service, make_artifact, fixed_clock, monkeypatch):
    monkeypatch.setattr(license_service, "count_seats", lambda: 0)
    license_service.activate(make_artifact(max_users=2), now=fixed_clock.now())
    # No users → seats available.
    assert license_service.can_consume_seat() is True
    # Two enabled users at the ceiling → no seat available.
    monkeypatch.setattr(license_service, "count_seats", lambda: 2)
    assert license_service.can_consume_seat() is False


def test_enforce_seat_raises_at_ceiling(license_service, make_artifact, fixed_clock, monkeypatch):
    monkeypatch.setattr(license_service, "count_seats", lambda: 0)
    license_service.activate(make_artifact(max_users=1), now=fixed_clock.now())
    monkeypatch.setattr(license_service, "count_seats", lambda: 1)
    with pytest.raises(SeatLimitReached):
        license_service.enforce_seat()


def test_verify_returns_public_fields(license_service, make_artifact, fixed_clock):
    record = license_service.activate(make_artifact(), now=fixed_clock.now())
    view = record.public_dict(now=fixed_clock.now())
    assert view["license_id"] == "ST-ORG-0001"
    assert view["organization_name"] == "Example Org"
    assert view["plan"] == "organization"
    assert view["status"] == "valid"
    assert "course_factory" in view["features"]
    assert "max_users" in view


def test_unlicensed_public_dict_has_no_claims(license_service, fixed_clock):
    record = license_service.verify(now=fixed_clock.now())
    view = record.public_dict(now=fixed_clock.now())
    assert view["status"] == "unlicensed"
    assert view["license_id"] == ""
    assert view["features"] == []


def test_concurrent_enforce_seat_no_spurious_rejection(
    license_service, make_artifact, fixed_clock, monkeypatch
):
    """With seats available, concurrent seat checks must not falsely refuse.

    The seat check runs inside the identity write lock; this confirms the lock
    does not serialize-read a stale "full" state when seats remain.
    """
    import threading

    monkeypatch.setattr(license_service, "count_seats", lambda: 0)
    license_service.activate(make_artifact(max_users=10), now=fixed_clock.now())

    errors: list[Exception] = []

    def check() -> None:
        try:
            license_service.enforce_seat()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=check) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == [], errors


def test_an_unreadable_stored_license_is_a_status_not_a_crash(
    license_service, make_artifact, fixed_clock
):
    """A corrupt license.json must read as unlicensed, never raise a 500.

    The admin status route turns ``verify()`` straight into JSON; an uncaught
    parse error there is an HTTP 500 while a broken file sits on disk, which is
    the worst of both worlds: the operator sees an error and learns nothing.
    """

    from deeptutor.license.paths import license_path

    license_service.activate(make_artifact(), now=fixed_clock.now())
    assert license_service.verify().status == "valid"

    license_path().write_text("{not json", encoding="utf-8")
    record = license_service.verify()
    assert record.status == "unlicensed"
    assert record.claims is None
    assert "cannot be read" in record.reason

    # A valid artifact can still replace the broken file.
    restored = license_service.activate(make_artifact(), now=fixed_clock.now())
    assert restored.status == "valid"
