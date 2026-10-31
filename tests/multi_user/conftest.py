"""Shared fixtures for the multi_user test suite.

These fixtures isolate each test under ``tmp_path`` so we never read or write
the developer's real ``data/`` or ``multi-user/`` directories. They also
provide a context manager that pushes a ``CurrentUser`` onto the contextvar
for tests that need to call user-scoped code without going through HTTP.
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import pytest

from deeptutor.multi_user.context import reset_current_user, set_current_user
from deeptutor.multi_user.models import CurrentUser, UserScope


@pytest.fixture
def mu_isolated_root(tmp_path, monkeypatch) -> Path:
    """Redirect every ``multi_user`` global path under ``tmp_path``.

    Also clears the ``_path_services`` cache so ``get_path_service()`` can be
    re-resolved per test without leaking instances created in earlier tests.
    """
    from deeptutor.multi_user import (
        audit,
        device_credentials,
        grants,
        guardians,
        identity,
        paths,
    )

    project_root = tmp_path
    admin_root = (project_root / "data").resolve()
    users_root = admin_root / "users"
    system_root = admin_root / "system"

    monkeypatch.setattr(paths, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(paths, "USERS_ROOT", users_root)
    monkeypatch.setattr(paths, "SYSTEM_ROOT", system_root)
    monkeypatch.setattr(paths, "ADMIN_WORKSPACE_ROOT", admin_root)
    monkeypatch.setattr(paths, "LEGACY_MULTI_USER_ROOT", project_root / "multi-user")
    monkeypatch.setattr(paths, "_path_services", {})

    monkeypatch.setattr(identity, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(identity, "SYSTEM_ROOT", system_root)
    monkeypatch.setattr(identity, "AUTH_DIR", system_root / "auth")
    monkeypatch.setattr(identity, "USERS_FILE", system_root / "auth" / "users.json")
    monkeypatch.setattr(identity, "SECRET_FILE", system_root / "auth" / "auth_secret")
    monkeypatch.setattr(
        identity,
        "LEGACY_USERS_FILE",
        project_root / "data" / "user" / "auth_users.json",
    )
    monkeypatch.setattr(
        identity,
        "LEGACY_SECRET_FILE",
        project_root / "data" / "user" / "auth_secret",
    )

    monkeypatch.setattr(grants, "GRANTS_DIR", system_root / "grants")
    monkeypatch.setattr(guardians, "GUARDIANS_FILE", system_root / "guardians.json")
    monkeypatch.setattr(audit, "SYSTEM_ROOT", system_root)

    # Commerce records live under the same deployment tree, so a test that
    # grants an entitlement must never write into the developer's data/system.
    from deeptutor.commerce import paths as commerce_paths

    monkeypatch.setattr(commerce_paths, "SYSTEM_ROOT", system_root)
    monkeypatch.setattr(
        device_credentials,
        "DEVICE_CREDENTIALS_FILE",
        system_root / "auth" / "device_credentials.json",
    )

    # The ``auth.json`` bootstrap admin is process-global state rather than a
    # path, and it now takes part in the first-user promotion decision (#849).
    # Clear it so a developer with real credentials configured sees the same
    # results as CI; tests that need one patch these back explicitly.
    from deeptutor.services import auth as auth_service

    monkeypatch.setattr(auth_service, "AUTH_USERNAME", "")
    monkeypatch.setattr(auth_service, "AUTH_PASSWORD_HASH", "")

    admin_root.mkdir(parents=True, exist_ok=True)
    return tmp_path


@pytest.fixture
def make_user(mu_isolated_root):
    """Build a ``CurrentUser`` rooted under the isolated tmp_path."""

    def _make(uid: str, *, role: str = "user", username: str | None = None) -> CurrentUser:
        from deeptutor.multi_user.paths import admin_scope

        if role == "admin":
            scope = admin_scope()
        else:
            scope = UserScope(
                kind="user",
                user_id=uid,
                root=(mu_isolated_root / "data" / "users" / uid).resolve(),
            )
        return CurrentUser(
            id=uid,
            username=username or uid,
            role=role,
            scope=scope,
        )

    return _make


@pytest.fixture
def as_user(make_user):
    """Context manager that pushes a CurrentUser onto the contextvar.

    Usage:
        with as_user("u_alice", role="user"):
            ...
    """

    @contextmanager
    def _scope(uid: str, *, role: str = "user", username: str | None = None):
        token = set_current_user(make_user(uid, role=role, username=username))
        try:
            yield
        finally:
            reset_current_user(token)

    return _scope


@pytest.fixture
def seed_user(mu_isolated_root):
    """Create a user record on disk and return the resulting record dict."""

    def _seed(username: str, password: str = "password1234", role: str = "user") -> dict:
        from deeptutor.multi_user.identity import save_user
        from deeptutor.services.auth import hash_password

        return save_user(username, hash_password(password), role=role)  # type: ignore[arg-type]

    return _seed


class AuthWorld:
    """Real token authentication over the isolated account store (Phase 4.4).

    Accounts are real records in the tmp store and tokens are real signed JWTs,
    so every protected entry point exercises the production resolution path
    (signature -> expiry -> *current* account state) rather than a stub.
    """

    SECRET = "test-secret-phase-44"

    def __init__(self) -> None:
        from deeptutor.services import auth as auth_service
        from deeptutor.services.auth import hash_password

        self._auth = auth_service
        self._hash = hash_password
        # The first account of an empty store is promoted to admin.
        self.root = self.create("root", role="admin")

    def create(self, username: str, *, role: str = "user", preset: str = "standard") -> dict:
        from deeptutor.multi_user.identity import save_user

        return save_user(username, self._hash(f"{username}-password"), role=role, preset=preset)  # type: ignore[arg-type]

    def token(self, username: str, *, role: str | None = None, user_id: str | None = None) -> str:
        """A signed token; claims default to the account's current record."""
        from deeptutor.multi_user.identity import get_user

        record = get_user(username) or {}
        return self._auth.create_token(
            username,
            role if role is not None else str(record.get("role") or "user"),
            user_id if user_id is not None else str(record.get("id") or ""),
        )

    def headers(self, username: str, **claims) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token(username, **claims)}"}

    def raw_token(self, claims: dict, *, secret: str | None = None) -> str:
        from jose import jwt

        return jwt.encode(claims, secret or self.SECRET, algorithm="HS256")

    def set_disabled(self, username: str, disabled: bool = True) -> None:
        from deeptutor.multi_user import identity

        assert identity.set_disabled(username, disabled)

    def set_role(self, username: str, role: str) -> None:
        from deeptutor.multi_user import identity

        assert identity.set_role(username, role)  # type: ignore[arg-type]

    def delete(self, username: str) -> None:
        from deeptutor.multi_user import identity

        assert identity.delete_user(username)


@pytest.fixture
def auth_world(mu_isolated_root, monkeypatch) -> AuthWorld:
    from deeptutor.api.routers import auth as auth_router
    from deeptutor.services import auth as auth_service

    monkeypatch.setattr(auth_service, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth_service, "AUTH_SECRET", AuthWorld.SECRET)
    monkeypatch.setattr(auth_service, "POCKETBASE_ENABLED", False)
    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth_router, "POCKETBASE_ENABLED", False)
    return AuthWorld()
