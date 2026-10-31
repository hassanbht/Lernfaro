"""``GET /api/settings/ui``: reachable before a session, and never a 500.

The route is mounted outside ``require_auth`` on purpose — the sign-in and
registration pages read it before anyone has signed in (regression #760) — but
it resolved per-account storage unconditionally. In a deployment with accounts
enabled there is no identity on that request, so the handler raised
``MissingIdentityError`` and answered **500** to every caller, which is the one
answer a bootstrap endpoint must never give.

``optional_auth`` installs the caller's identity *when* the request carries a
usable session and reports "no identity" otherwise, so the same route answers
with the account's own preferences for a signed-in shell and with the documented
defaults for a stranger. These cases pin both directions, plus the failure modes
that must degrade to defaults rather than to an error or to somebody else's
choices.
"""

from __future__ import annotations

from typing import Any

import pytest

from deeptutor.multi_user import audience as audience_policy


def _public_client():
    """A client for the public settings router alone, as ``main.py`` mounts it."""

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from deeptutor.api.routers import settings as settings_router

    app = FastAPI()
    app.include_router(settings_router.public_router, prefix="/api/settings")
    return TestClient(app)


def _defaults() -> dict[str, Any]:
    from deeptutor.api.routers import settings as settings_router

    return {
        field: settings_router.DEFAULT_UI_SETTINGS[field]
        for field in settings_router.PRESESSION_UI_FIELDS
    }


def _store_preferences(as_user, user_id: str, *, theme: str, language: str) -> None:
    """Write one account's ``interface.json`` through the real writer."""

    from deeptutor.api.routers import settings as settings_router

    with as_user(user_id):
        settings_router.patch_ui_settings(theme=theme, language=language)


def test_a_signed_out_read_answers_with_defaults_instead_of_500(auth_world):
    """The defect: identity-less bootstrap raised, so every caller got an error."""

    response = _public_client().get("/api/settings/ui")

    assert response.status_code == 200
    assert response.json() == _defaults()


def test_strict_serving_paths_still_answer_a_signed_out_caller(auth_world, monkeypatch):
    """The live server's path resolution is strict — the bootstrap survives it.

    ``mark_serving(True)`` is what makes an identity-less path resolution raise,
    and that is the state the reported 500 was produced in. The handler's own
    read still refuses; the endpoint answers the defaults instead of propagating
    that refusal to a caller whose only mistake was not being signed in yet.
    """

    from deeptutor.api.routers import settings as settings_router
    from deeptutor.multi_user import context

    monkeypatch.setattr(context, "_serving", True)

    with pytest.raises(context.MissingIdentityError):
        settings_router.load_ui_settings()

    response = _public_client().get("/api/settings/ui")

    assert response.status_code == 200
    assert response.json() == _defaults()


def test_a_signed_in_call_reads_that_accounts_own_preferences(auth_world, as_user):
    alice = auth_world.create("alice")
    _store_preferences(as_user, str(alice["id"]), theme="dark", language="zh")

    response = _public_client().get(
        "/api/settings/ui", headers=auth_world.headers("alice")
    )

    assert response.status_code == 200
    body = response.json()
    # Not the defaults: the identity was installed and its own file was read.
    assert body["language"] == "zh"
    assert body["theme"] == "dark"


def test_one_accounts_preferences_are_not_served_to_another(auth_world, as_user):
    alice = auth_world.create("alice")
    bob = auth_world.create("bob")
    _store_preferences(as_user, str(alice["id"]), theme="dark", language="zh")
    _store_preferences(as_user, str(bob["id"]), theme="snow", language="fa-IR")

    client = _public_client()

    assert client.get(
        "/api/settings/ui", headers=auth_world.headers("alice")
    ).json()["language"] == "zh"
    assert client.get(
        "/api/settings/ui", headers=auth_world.headers("bob")
    ).json()["language"] == "fa-IR"


def test_the_session_cookie_is_enough(auth_world, as_user):
    """The browser sends ``dt_token``; a header is not required."""

    alice = auth_world.create("alice")
    _store_preferences(as_user, str(alice["id"]), theme="dark", language="de-AT")

    client = _public_client()
    client.cookies.set("dt_token", auth_world.token("alice"))

    assert client.get("/api/settings/ui").json()["language"] == "de-AT"


def test_an_unreadable_session_falls_back_to_defaults_not_an_error(auth_world):
    response = _public_client().get(
        "/api/settings/ui", headers={"Authorization": "Bearer not.a.token"}
    )

    assert response.status_code == 200
    assert response.json() == _defaults()


def test_a_disabled_account_reads_defaults(auth_world, as_user):
    """A record that no longer authenticates is a stranger, not its old choices."""

    alice = auth_world.create("alice")
    _store_preferences(as_user, str(alice["id"]), theme="dark", language="zh")
    headers = auth_world.headers("alice")
    auth_world.set_disabled("alice", True)

    response = _public_client().get("/api/settings/ui", headers=headers)

    assert response.status_code == 200
    assert response.json() == _defaults()


def test_an_unacknowledged_account_reads_defaults(auth_world, as_user, monkeypatch):
    """Not one of the four paths the declaration leaves open, so no identity here.

    The account is still mid-onboarding; answering with its stored preferences
    would quietly widen the gate's exemption list.
    """

    monkeypatch.setenv(audience_policy.AUDIENCE_ENV, audience_policy.MODE_ADULTS_ONLY)
    alice = auth_world.create("alice")
    _store_preferences(as_user, str(alice["id"]), theme="dark", language="zh")

    response = _public_client().get(
        "/api/settings/ui", headers=auth_world.headers("alice")
    )

    assert response.status_code == 200
    assert response.json() == _defaults()


def test_a_single_user_install_still_reads_its_own_preferences(
    mu_isolated_root, as_user, monkeypatch
):
    """Where there is exactly one operator, the install's own file *is* the answer."""

    from deeptutor.api.routers import auth as auth_router
    from deeptutor.api.routers import settings as settings_router
    from deeptutor.services import auth as auth_service

    monkeypatch.setattr(auth_router, "AUTH_ENABLED", False)
    monkeypatch.setattr(auth_service, "AUTH_ENABLED", False)
    with as_user("u_admin", role="admin"):
        settings_router.patch_ui_settings(theme="dark", language="fa-IR")

    response = _public_client().get("/api/settings/ui")

    assert response.status_code == 200
    assert response.json()["language"] == "fa-IR"
    assert response.json()["theme"] == "dark"


def test_the_public_read_exposes_only_presentation_fields(auth_world, as_user):
    """Narrow projection: no deployment configuration rides along."""

    from deeptutor.api.routers import settings as settings_router

    alice = auth_world.create("alice")
    with as_user(str(alice["id"])):
        settings_router.patch_ui_settings(
            enabled_optional_tools=["rag", "web_search"],
            chat_response_timeout=900,
        )

    body = _public_client().get(
        "/api/settings/ui", headers=auth_world.headers("alice")
    ).json()

    assert set(body) == set(settings_router.PRESESSION_UI_FIELDS)
    assert "enabled_optional_tools" not in body
    assert "chat_response_timeout" not in body
