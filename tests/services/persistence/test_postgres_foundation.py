"""Phase 4.6 PostgreSQL account/security foundation — integration tests.

Runs against a real PostgreSQL server only when ``DEEPTUTOR_TEST_POSTGRES_URL``
is explicitly provided (a disposable test database, e.g. ``postgres://.../db``).
Without it the suite is skipped: a shared mock does not prove PostgreSQL
behavior.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import text
import sqlalchemy.exc

from deeptutor.services.persistence import postgres as pg

pytestmark = pytest.mark.skipif(
    not os.getenv("DEEPTUTOR_TEST_POSTGRES_URL", "").strip(),
    reason="integration test requires DEEPTUTOR_TEST_POSTGRES_URL (disposable test database)",
)


@pytest.fixture()
def engine():
    settings = {
        "url": os.environ["DEEPTUTOR_TEST_POSTGRES_URL"].strip(),
        "required": False,
        "driver": "psycopg",
    }
    eng = pg.create_engine_from_settings(settings)
    yield eng
    with eng.begin() as connection:
        connection.execute(text(f"DROP TABLE IF EXISTS {pg.ACCOUNTS_TABLE}"))
        connection.execute(text(f"DROP TABLE IF EXISTS {pg.MIGRATIONS_TABLE}"))
    eng.dispose()


def test_redact_url_removes_credentials() -> None:
    assert (
        pg.redact_url("postgresql://alice:s3cret@db.local:5432/app")
        == "postgresql://alice:***@db.local:5432/app"
    )
    assert pg.redact_url("postgresql://db.local:5432/app") == "postgresql://db.local:5432/app"


def test_create_engine_requires_url() -> None:
    with pytest.raises(ValueError):
        pg.create_engine_from_settings({"url": ""})


def test_migrations_are_idempotent(engine) -> None:
    first = pg.apply_migrations(engine)
    second = pg.apply_migrations(engine)
    assert first == ["0001_accounts"]
    assert second == []
    assert pg.schema_version(engine) == ["0001_accounts"]


def test_probe_readiness_reports_schema_ready(engine) -> None:
    pg.apply_migrations(engine)
    probe = pg.probe_readiness({"url": str(engine.url), "required": False})
    assert probe["configured"] is True
    assert probe["available"] is True
    assert probe["schema_ready"] is True
    assert probe["error"] is None
    # No credential-bearing URL in the probe payload.
    assert "url" not in probe
    assert not any("s3cret" in str(value) for value in probe.values())


def test_probe_reports_schema_missing_when_migrations_not_applied(engine) -> None:
    probe = pg.probe_readiness({"url": str(engine.url), "required": False})
    assert probe["available"] is True
    assert probe["schema_ready"] is False
    assert probe["error"] == "schema_missing"


def test_account_repository_crud_and_token_versions(engine) -> None:
    pg.apply_migrations(engine)
    store = pg.PostgresAccountStore(engine)
    created = store.create_account(
        "alice",
        "hash-alice",
        role="user",
        user_id="u_test_alice",
        token_version=2,
    )
    assert created["username"] == "alice"

    record = store.get_account(username="alice")
    assert record is not None
    assert record["id"] == "u_test_alice"
    assert record["token_version"] == 2
    assert record["disabled"] is False

    assert store.bump_token_version(username="alice") is True
    assert store.get_account(username="alice")["token_version"] == 3

    assert store.set_password("alice", "hash-new") is not None
    after_password = store.get_account(username="alice")
    assert after_password["token_version"] == 4
    assert after_password["hash"] == "hash-new"

    assert store.set_disabled("alice", True) is True
    after_disable = store.get_account(username="alice")
    assert after_disable["disabled"] is True
    assert after_disable["token_version"] == 5

    # Disabling with the same value is not a state change: no version bump.
    assert store.set_disabled("alice", True) is True
    assert store.get_account(username="alice")["token_version"] == 5

    username, record_by_id = store.get_user_by_id("u_test_alice")
    assert username == "alice"
    assert record_by_id["token_version"] == 5

    assert store.delete_account("alice") is True
    assert store.get_account(username="alice") is None
    assert store.delete_account("alice") is False


def test_unique_username_conflict_fails(engine) -> None:
    pg.apply_migrations(engine)
    store = pg.PostgresAccountStore(engine)
    store.create_account("bob", "hash-bob")
    with pytest.raises(sqlalchemy.exc.DBAPIError):
        store.create_account("bob", "hash-bob-2")


def test_import_reports_conflicts_and_preserves_ids(engine) -> None:
    pg.apply_migrations(engine)
    store = pg.PostgresAccountStore(engine)
    store.create_account("carol", "hash-carol", user_id="u_carol", token_version=7)

    conflicts = store.import_accounts(
        [
            {"username": "carol", "id": "u_other", "hash": "x"},
        ],
        dry_run=True,
    )
    assert conflicts["conflicts"] and conflicts["conflicts"][0]["reason"] == "id_mismatch"
    # Dry-run modified nothing.
    assert store.get_account(username="carol")["id"] == "u_carol"
    assert store.get_account(username="carol")["token_version"] == 7

    imported = store.import_accounts(
        [
            {
                "username": "dave",
                "id": "u_dave_restored",
                "hash": "hash-dave",
                "disabled": True,
                "role": "admin",
                "token_version": 9,
            },
        ],
        dry_run=False,
    )
    assert imported["created"] == 1 and not imported["conflicts"]
    record = store.get_account(user_id="u_dave_restored")
    assert record["disabled"] is True
    assert record["role"] == "admin"
    assert record["token_version"] == 9


def test_external_url_not_required_for_explicit_engine_passing(engine) -> None:
    pg.apply_migrations(engine)
    store = pg.PostgresAccountStore(engine)
    store.create_account("erin", "hash-erin")
    got = store.get_account(username="erin")
    assert got["hash"] == "hash-erin"
