"""Genuine isolated-store seat-count integration test (Phase 4.54).

Unlike the unit tests that inject ``count_seats``, this suite exercises the real
account store end to end:

* a temporary ``data/system`` tree is created for accounts and license state,
* real users are written through the canonical identity store,
* ``LicenseService.count_seats()`` reads them back with no mock,
* the seat ceiling is checked below, at and above the limit,
* concurrent account creation cannot exceed the ceiling.

Nothing here reads or writes the developer's or a customer's real data.
"""

from __future__ import annotations

import threading

import pytest

from deeptutor.license.service import LicenseService, SeatLimitReached


@pytest.fixture
def isolated_home(tmp_path, monkeypatch):
    """Isolate both the account store and the license tree."""
    from deeptutor.multi_user import identity
    from deeptutor.services import auth

    auth_dir = tmp_path / "data" / "system" / "auth"
    auth_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(identity, "AUTH_DIR", auth_dir)
    monkeypatch.setattr(identity, "USERS_FILE", auth_dir / "users.json")
    monkeypatch.setattr(
        identity, "LEGACY_USERS_FILE", tmp_path / "data" / "user" / "auth_users.json"
    )
    # Never attempt the on-disk legacy multi-user migration during a test.
    monkeypatch.setattr(identity, "migrate_legacy_multi_user_tree", lambda: None)

    # No single-user env fallback: the store is the only source of accounts.
    monkeypatch.setattr(auth, "AUTH_USERNAME", "")
    monkeypatch.setattr(auth, "AUTH_PASSWORD_HASH", "")

    return auth_dir


@pytest.fixture
def service(fixed_clock, license_isolated_root):
    """The real service: real count_seats, isolated license storage."""
    return LicenseService(clock=fixed_clock)


def _create_user(username: str) -> None:
    """Create one real, seat-consuming account through the canonical store."""
    from deeptutor.services.auth import add_user

    add_user(username, "Str0ng-Test-Passw0rd!", role="user")


def test_seat_count_reads_real_accounts(
    service, isolated_home, make_artifact, fixed_clock
):
    service.activate(make_artifact(max_users=5), now=fixed_clock.now())
    assert service.count_seats() == 0

    _create_user("learner-a")
    _create_user("learner-b")

    assert service.count_seats() == 2
    assert service.seats_available(service.verify().claims) == 3


def test_seat_count_below_at_and_above_limit(
    service, isolated_home, make_artifact, fixed_clock
):
    service.activate(make_artifact(max_users=3), now=fixed_clock.now())

    # Below the ceiling: two accounts, one seat left.
    _create_user("learner-1")
    _create_user("learner-2")
    assert service.count_seats() == 2
    assert service.can_consume_seat() is True
    record = service.verify(now=fixed_clock.now())
    assert record.status == "valid"
    assert record.seats_available == 1

    # At the ceiling: the third account fits and the license reports the limit.
    _create_user("learner-3")
    assert service.count_seats() == 3
    assert service.can_consume_seat() is False
    record = service.verify(now=fixed_clock.now())
    assert record.status == "seat_limit_reached"
    assert record.seats_available == 0

    # Above the ceiling: creation is refused and the store does not grow.
    with pytest.raises(SeatLimitReached):
        _create_user("learner-4")
    assert service.count_seats() == 3


def test_disabling_an_account_frees_a_seat(
    service, isolated_home, make_artifact, fixed_clock
):
    from deeptutor.multi_user import identity

    service.activate(make_artifact(max_users=2), now=fixed_clock.now())
    _create_user("learner-1")
    _create_user("learner-2")
    assert service.count_seats() == 2
    assert service.can_consume_seat() is False

    assert identity.set_disabled("learner-1", True) is True
    assert service.count_seats() == 1
    assert service.can_consume_seat() is True

    # Re-enabling consumes the seat again.
    assert identity.set_disabled("learner-1", False) is True
    assert service.count_seats() == 2
    assert service.can_consume_seat() is False


def test_concurrent_creation_cannot_exceed_the_ceiling(
    service, isolated_home, make_artifact, fixed_clock
):
    """The seat check runs inside the identity write lock."""
    service.activate(make_artifact(max_users=1), now=fixed_clock.now())

    refusals: list[Exception] = []
    successes: list[str] = []
    barrier = threading.Barrier(6)

    def attempt(index: int) -> None:
        barrier.wait(timeout=30)
        try:
            _create_user(f"concurrent-{index}")
            successes.append(f"concurrent-{index}")
        except SeatLimitReached as exc:
            refusals.append(exc)
        except Exception as exc:  # noqa: BLE001 - surfaced in the assertion
            refusals.append(exc)

    threads = [threading.Thread(target=attempt, args=(i,)) for i in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert len(successes) == 1, successes
    assert len(refusals) == 5, refusals
    assert all(isinstance(exc, SeatLimitReached) for exc in refusals)
    assert service.count_seats() == 1


def test_no_license_means_no_seat_limit(service, isolated_home):
    """An unlicensed installation keeps the pre-4.49 permissive behavior."""
    _create_user("learner-1")
    _create_user("learner-2")
    _create_user("learner-3")
    assert service.count_seats() == 3
    assert service.can_consume_seat() is True
    service.enforce_seat()  # no-op, does not raise
