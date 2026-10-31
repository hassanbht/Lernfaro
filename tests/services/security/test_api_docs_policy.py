"""Phase 4.4.1: interactive API docs and the public OpenAPI schema are development aids.

Under the production policy ``/docs``, ``/redoc`` and ``/openapi.json`` are not
mounted (they would enumerate every route to an unauthenticated caller). The
Phase 4.3 startup gate and WebSocket Origin check are untouched; those suites
keep running alongside this one. The schema can still be produced offline from
the app object, which is how operators obtain it in production.

The real application module is imported in a child process so that the policy is
evaluated exactly as it is at deployment time (``FastAPI(...)`` is built on import).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

REPO = Path(__file__).resolve().parents[3]

_PROBE = r"""
import json, os, sys
sys.path.insert(0, os.environ["DT_REPO"])
os.chdir(os.environ["DEEPTUTOR_HOME"])
from fastapi.testclient import TestClient
import deeptutor.api.main as main

client = TestClient(main.app, raise_server_exceptions=False)
out = {
    "paths": {p: client.get(p).status_code for p in ("/docs", "/redoc", "/openapi.json")},
    "docs_routes": sorted(
        {getattr(r, "path", "") for r in main.app.routes}
        & {"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"}
    ),
    "openapi_url": main.app.openapi_url,
    "schema_paths": len(main.app.openapi().get("paths", {})),
    "version_header_probe": client.get("/openapi.json").headers.get("content-type", ""),
}
print("PROBE:" + json.dumps(out))
"""


def _run(tmp_path: Path, environment: str | None) -> dict:
    home = tmp_path / "home"
    (home / "data" / "user" / "settings").mkdir(parents=True)
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"ENVIRONMENT", "BACKEND_HOST", "CORS_ORIGIN", "DEEPTUTOR_HOME"}
    }
    env.update(
        {
            "DEEPTUTOR_HOME": str(home),
            "DT_REPO": str(REPO),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    if environment is not None:
        env["ENVIRONMENT"] = environment
        env["BACKEND_HOST"] = "127.0.0.1"
        env["CORS_ORIGIN"] = "https://app.example.test"
    completed = subprocess.run(  # noqa: S603  # nosec B603 - fixed argv, test-only child
        [sys.executable, "-c", _PROBE],
        capture_output=True,
        text=True,
        timeout=240,
        env=env,
        cwd=str(tmp_path),
    )
    marker = [line for line in completed.stdout.splitlines() if line.startswith("PROBE:")]
    assert marker, "probe did not report; rc=%s" % completed.returncode
    return json.loads(marker[-1][len("PROBE:") :])


def test_production_does_not_mount_docs_or_the_public_schema(tmp_path: Path) -> None:
    result = _run(tmp_path, "production")
    assert result["openapi_url"] is None
    assert result["docs_routes"] == []
    for path, status in result["paths"].items():
        assert status in (401, 404), (path, status)


def test_development_keeps_docs_and_the_schema(tmp_path: Path) -> None:
    result = _run(tmp_path, None)
    assert result["openapi_url"] == "/openapi.json"
    assert set(result["docs_routes"]) >= {"/docs", "/redoc", "/openapi.json"}
    assert result["paths"] == {"/docs": 200, "/redoc": 200, "/openapi.json": 200}


def test_schema_remains_available_offline_in_production(tmp_path: Path) -> None:
    """Operators export the schema from the app object, not over HTTP."""
    result = _run(tmp_path, "production")
    assert result["schema_paths"] > 100


def test_policy_helper_follows_the_production_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    import deeptutor.api.main as main

    monkeypatch.setenv("ENVIRONMENT", "production")
    assert main._api_docs_settings() == {
        "docs_url": None,
        "redoc_url": None,
        "openapi_url": None,
    }
    for value in ("prod", " PRODUCTION "):
        monkeypatch.setenv("ENVIRONMENT", value)
        assert main._api_docs_settings()["openapi_url"] is None
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    assert main._api_docs_settings()["openapi_url"] == "/openapi.json"
    monkeypatch.setenv("ENVIRONMENT", "development")
    assert main._api_docs_settings()["docs_url"] == "/docs"


def _path_fragments(*roots: Path) -> set[str]:
    """Each root as it would appear raw, with forward slashes and JSON-escaped."""
    fragments: set[str] = set()
    for root in roots:
        for text in (str(root), str(root).replace("\\", "/")):
            fragments.add(text)
            fragments.add(json.dumps(text)[1:-1])
    return {fragment for fragment in fragments if fragment.strip("/\\")}


def _discloses_path(document: str, fragment: str) -> bool:
    """True when ``fragment`` appears as a whole path, not inside another word.

    A checkout mounted at ``/app`` must still be caught in ``"/app/deeptutor/x.py"``
    while the route ``/api/approve`` (or ``/api/app/x``) is not a disclosure.
    """
    boundary = r"A-Za-z0-9_.\-"
    pattern = rf"(?<![{boundary}/]){re.escape(fragment)}(?![{boundary}])"
    return re.search(pattern, document) is not None


def test_path_disclosure_matcher_is_path_aware() -> None:
    assert _discloses_path('{"detail": "File \\"/app/deeptutor/main.py\\""}', "/app")
    assert _discloses_path('{"x": "/app"}', "/app")
    assert _discloses_path('{"x": "/root/.deeptutor"}', "/root")
    windows_root = r"D:\Repo"
    assert _discloses_path(
        json.dumps({"x": windows_root + r"\deeptutor"}), json.dumps(windows_root)[1:-1]
    )
    assert not _discloses_path('{"/api/approve": {}}', "/app")
    assert not _discloses_path('{"/api/v1/app/items": {}}', "/app")
    assert not _discloses_path('{"x": "/apple"}', "/app")
    assert not _discloses_path('{"x": "/appliance/root"}', "/root")


def test_exposed_development_schema_discloses_no_secret_or_deployment_detail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import deeptutor.api.main as main
    from deeptutor.services import auth as auth_service

    document = json.dumps(main.app.openapi(), ensure_ascii=False)
    secret = str(getattr(auth_service, "AUTH_SECRET", "") or "")
    if len(secret) >= 8:
        assert secret not in document
    for fragment in _path_fragments(REPO, Path.home()):
        assert not _discloses_path(document, fragment), fragment
    lowered = document.lower()
    for marker in ("password_hash", "begin private key", "sk-ant-", "bearer eyj"):
        assert marker not in lowered
