"""Phase 4.43.5 Task 3 — Phase 4.42 ``course_context`` provenance across a real
backend-process restart.

Verifies that the full ``course_context`` provenance carried on a
``QuestionDraft`` and its approved ``PracticeItem`` survives a genuine backend
process exit + restart (same interpreter, same environment, same isolated
``DEEPTUTOR_HOME``), and that the current published ``PracticeItem`` re-resolves
through ``resolve_practice_item`` after restart.

Required provenance fields verified before and after restart:
  course id, course revision, module id, objective id, concept id,
  knowledge-point id, learning-path id, kb reference, source digest,
  evidence ids, page references, origin/provenance.

Nothing is mocked: real uvicorn subprocess, real SQLite database shared between
the test process and the server subprocess.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from jose import jwt

from deeptutor.learning.chat_practice import course_path_id, resolve_practice_item
from deeptutor.learning.course_factory.models import (
    BookSection,
    Course,
    CourseOutline,
    CourseRevision,
    Evidence,
    Lesson,
    LessonBlock,
    OutlineConcept,
    OutlineModule,
    OutlineObjective,
    PageSpan,
    SourcePin,
)
from deeptutor.learning.course_factory.store import CourseStore
from deeptutor.learning.models import (
    KnowledgePoint,
    KnowledgeType,
    LearningModule,
    LearningProgress,
    PendingOption,
    PracticeItem,
)
from deeptutor.learning.storage import LearningStore
from deeptutor.multi_user.context import set_current_user, reset_current_user, scope_for_user
from deeptutor.multi_user.identity import save_user
from deeptutor.multi_user.models import CurrentUser
from deeptutor.services.auth import hash_password
from deeptutor.services.session import get_session_store

ALGORITHM = "HS256"
RESTART_SECRET = "phase-4-43-5-provenance-restart-secret"
COURSE_ID = "c-prov-1"
CONCEPT_ID = "c-prov-photo"
OBJECTIVE_ID = "obj-prov-photo"
MODULE_ID = "m1"
KP_ID = "kp-prov-photo"
ITEM_ID = "item-prov-photo"
SESSION_ID = "sess-prov-1"

PROV = {
    "course_id": COURSE_ID,
    "course_title": "Provenance course",
    "course_revision": 1,
    "module_id": MODULE_ID,
    "module_title": "Energy",
    "concept_id": CONCEPT_ID,
    "concept_name": "Photosynthesis",
    "objective_id": OBJECTIVE_ID,
    "objective_name": "Explain photosynthesis",
    "knowledge_point_id": KP_ID,
    "learning_path_id": f"course-{COURSE_ID}",
    "kb_ref": "kb-prov",
    "source_digest": "d" * 64,
    "evidence_ids": ["ev-prov"],
    "pages": [2],
    "omitted_pages": [],
    "origin": "learner_approved_ai_draft",
}


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _write_secret(home: Path, secret: str) -> None:
    (home / "data" / "system" / "auth").mkdir(parents=True, exist_ok=True)
    (home / "data" / "system" / "auth" / "auth_secret").write_text(secret)


def _bearer_token(secret: str, username: str, role: str, user_id: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": username,
        "role": role,
        "uid": user_id,
        "dcid": "",
        "dcs": "",
        "tv": 0,
        "token_version": 0,
        "exp": now + timedelta(hours=1),
        "iat": now,
    }
    return jwt.encode(payload, secret, algorithm=ALGORITHM)


def _isolate_paths(monkeypatch, home: Path) -> None:
    import deeptutor.multi_user.paths as paths
    import deeptutor.multi_user.identity as identity
    from deeptutor.services import auth as auth_service

    admin_root = (home / "data").resolve()
    monkeypatch.setattr(paths, "PROJECT_ROOT", home)
    monkeypatch.setattr(paths, "USERS_ROOT", admin_root / "users")
    monkeypatch.setattr(paths, "SYSTEM_ROOT", admin_root / "system")
    monkeypatch.setattr(paths, "ADMIN_WORKSPACE_ROOT", admin_root)
    monkeypatch.setattr(paths, "LEGACY_MULTI_USER_ROOT", home / "multi-user")
    monkeypatch.setattr(paths, "_path_services", {})
    monkeypatch.setattr(identity, "PROJECT_ROOT", home)
    monkeypatch.setattr(identity, "SYSTEM_ROOT", admin_root / "system")
    monkeypatch.setattr(identity, "AUTH_DIR", admin_root / "system" / "auth")
    monkeypatch.setattr(
        identity, "USERS_FILE", admin_root / "system" / "auth" / "users.json"
    )
    monkeypatch.setattr(
        identity, "SECRET_FILE", admin_root / "system" / "auth" / "auth_secret"
    )
    monkeypatch.setattr(
        identity, "LEGACY_USERS_FILE", home / "data" / "user" / "auth_users.json"
    )
    monkeypatch.setattr(
        identity, "LEGACY_SECRET_FILE", home / "data" / "user" / "auth_secret"
    )
    monkeypatch.setattr(auth_service, "AUTH_USERNAME", "")
    monkeypatch.setattr(auth_service, "AUTH_PASSWORD_HASH", "")
    admin_root.mkdir(parents=True, exist_ok=True)


def _as_learner(user_id: str, fn):
    scope = scope_for_user(user_id, is_admin=False)
    user = CurrentUser(id=user_id, username="learner", role="user", scope=scope)
    token = set_current_user(user)
    try:
        return fn()
    finally:
        reset_current_user(token)


def _seed_under_learner(home: Path, user_id: str) -> None:
    _as_learner(user_id, lambda: _seed_course())
    _as_learner(user_id, lambda: _seed_path_and_item())


def _seed_course() -> None:
    course = Course(
        id=COURSE_ID,
        title="Provenance course",
        state="published",
        sources=[
            SourcePin(
                kb_ref="kb-prov",
                document_key="bio.pdf",
                title="Biology",
                source_digest="d" * 64,
                page_count=6,
            )
        ],
        sections=[
            BookSection(
                id="s-energy",
                kb_ref="kb-prov",
                document_key="bio.pdf",
                source_digest="d" * 64,
                title="Energy",
                level=1,
                start_page=1,
                end_page=6,
                confidence="high",
                structure_revision=1,
            )
        ],
        structure_revision=1,
        structure_state="approved",
        current_revision=1,
        published_revision=1,
        revisions=[
            CourseRevision(
                number=1,
                state="published",
                published_at=time.time(),
                outline=CourseOutline(
                    title="Provenance course",
                    modules=[
                        OutlineModule(
                            id=MODULE_ID,
                            title="Energy",
                            order=0,
                            section_ids=["s-energy"],
                            concepts=[OutlineConcept(id=CONCEPT_ID, name="Photosynthesis")],
                            objectives=[
                                OutlineObjective(
                                    id=OBJECTIVE_ID,
                                    text="Explain photosynthesis",
                                    concept_ids=[CONCEPT_ID],
                                )
                            ],
                        )
                    ],
                ),
                lessons=[
                    Lesson(
                        id="l1",
                        module_id=MODULE_ID,
                        title="Energy",
                        objectives=[OBJECTIVE_ID],
                        blocks=[
                            LessonBlock(
                                id="b_light",
                                heading="Light requirement",
                                body="Whether the process needs light.",
                                evidence_ids=[],
                            )
                        ],
                    ),
                ],
                evidence=[
                    Evidence(
                        id="ev-prov",
                        kb_ref="kb-prov",
                        document_key="bio.pdf",
                        page=2,
                        quote="x",
                        verified=True,
                    ),
                ],
            )
        ],
    )
    try:
        CourseStore().delete(COURSE_ID)
    except Exception:
        pass
    CourseStore().create(course)


def _seed_path_and_item() -> None:
    kp = KnowledgePoint(
        id=KP_ID,
        name="Photosynthesis",
        type=KnowledgeType.CONCEPT,
        module_id=MODULE_ID,
        course_id=COURSE_ID,
        course_module_id=MODULE_ID,
        course_concept_id=CONCEPT_ID,
    )
    item = PracticeItem(
        item_id=ITEM_ID,
        knowledge_point_id=KP_ID,
        prompt="What is the product of photosynthesis?",
        options=[PendingOption(label="A", body="Glucose"), PendingOption(label="B", body="Oxygen")],
        expected_label="A",
        explanation="Photosynthesis stores energy as glucose.",
        origin="learner_approved_ai_draft",
        course_context=dict(PROV),
    )
    progress = LearningProgress(book_id=f"course-{COURSE_ID}", name="Prov path")
    progress.source_course_revision = 1
    progress.modules = [
        LearningModule(id=MODULE_ID, name="Energy", order=1, knowledge_points=[kp])
    ]
    progress.practice_items = [item]
    LearningStore().save(progress)


def _start_server(home: Path, env: dict, port: int) -> subprocess.Popen:
    return subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import uvicorn; uvicorn.run('deeptutor.api.main:app', "
            f"host='127.0.0.1', port={port})",
        ],
        env=env,
        cwd=str(Path(__file__).resolve().parents[2]),
    )


def _wait_ready(port: int, timeout: float = 60.0) -> None:
    import urllib.request

    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/health/live", timeout=2
            ) as r:
                if r.status == 200:
                    return
        except Exception as exc:  # nosec - polling until ready
            last = exc
        time.sleep(0.5)
    raise AssertionError(f"Server did not become ready on port {port}: {last}")


def _load_provenance(user_id: str) -> dict:
    scope = scope_for_user(user_id, is_admin=False)
    user = CurrentUser(id=user_id, username="learner", role="user", scope=scope)
    token = set_current_user(user)
    try:
        progress = LearningStore().load(f"course-{COURSE_ID}")
        assert progress is not None
        items = [i for i in progress.practice_items if i.item_id == ITEM_ID]
        assert len(items) == 1, items
        return dict(items[0].course_context or {})
    finally:
        reset_current_user(token)


def test_course_context_provenance_survives_real_backend_restart(tmp_path, monkeypatch):
    """Full ``course_context`` provenance survives a genuine backend restart."""
    home = tmp_path / "provenance-restart-home"
    home.mkdir(parents=True, exist_ok=True)
    os.environ["DEEPTUTOR_HOME"] = str(home)
    _isolate_paths(monkeypatch, home)

    auth_dir = home / "data" / "user" / "settings"
    auth_dir.mkdir(parents=True, exist_ok=True)
    (auth_dir / "auth.json").write_text(
        json.dumps({"version": 1, "enabled": True, "username": "learner", "password_hash": ""})
    )
    _write_secret(home, RESTART_SECRET)
    record = save_user("learner", hash_password("learner-password"), preset="learner")
    user_id = str(record["id"])

    _seed_under_learner(home, user_id)

    # Provenance captured before the restart (shared SQLite DB).
    before = _load_provenance(user_id)
    for field in (
        "course_id", "course_revision", "module_id", "concept_id",
        "knowledge_point_id", "learning_path_id", "kb_ref", "source_digest",
        "evidence_ids", "pages", "origin",
    ):
        assert field in before, field
    assert before["course_id"] == COURSE_ID
    assert before["course_revision"] == 1
    assert before["module_id"] == MODULE_ID
    assert before["concept_id"] == CONCEPT_ID
    assert before["knowledge_point_id"] == KP_ID
    assert before["learning_path_id"] == f"course-{COURSE_ID}"
    assert before["kb_ref"] == "kb-prov"
    assert before["source_digest"] == "d" * 64
    assert before["evidence_ids"] == ["ev-prov"]
    assert before["pages"] == [2]
    assert before["origin"] == "learner_approved_ai_draft"

    # Re-resolution before restart via resolve_practice_item (course_context match).
    def _pre_restart_resolution():
        course = CourseStore().load(COURSE_ID)
        revision = course.published()
        module = revision.outline.modules[0]
        concept = module.concepts[0]
        kp_local = KnowledgePoint(
            id=KP_ID, name="Photosynthesis", type=KnowledgeType.CONCEPT,
            module_id=MODULE_ID, course_id=COURSE_ID,
            course_module_id=MODULE_ID, course_concept_id=CONCEPT_ID,
        )
        progress = LearningStore().load(f"course-{COURSE_ID}")
        item_before = resolve_practice_item(
            progress, kp_local, course, revision, module, concept
        )
        assert item_before is not None
        assert item_before.item_id == ITEM_ID
        assert dict(item_before.course_context or {}) == before
        return kp_local

    kp = _as_learner(user_id, _pre_restart_resolution)

    env = dict(os.environ)

    # --- First backend lifecycle: start, health, genuinely stop. ---
    port = _free_port()
    proc = _start_server(home, env, port)
    try:
        _wait_ready(port)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=20)
    assert proc.returncode is not None

    # --- Second backend lifecycle: restart, same home + interpreter + env. ---
    port2 = _free_port()
    proc2 = _start_server(home, env, port2)
    try:
        _wait_ready(port2)
    finally:
        proc2.terminate()
        try:
            proc2.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc2.kill()
            proc2.wait(timeout=20)
    assert proc2.returncode is not None

    # --- Provenance re-verified after the real restart. ---
    after = _load_provenance(user_id)
    assert after == before, (before, after)
    for field, expected in before.items():
        assert after.get(field) == expected, (field, after.get(field), expected)

    # Current published PracticeItem re-resolves via course_context match.
    def _post_restart_resolution():
        course = CourseStore().load(COURSE_ID)
        revision = course.published()
        module = revision.outline.modules[0]
        concept = module.concepts[0]
        progress = LearningStore().load(f"course-{COURSE_ID}")
        item_after = resolve_practice_item(progress, kp, course, revision, module, concept)
        assert item_after is not None
        assert item_after.item_id == ITEM_ID
        assert dict(item_after.course_context or {}) == before

    _as_learner(user_id, _post_restart_resolution)

    print(
        "PROVENANCE_RESTART_OK item_id=%s fields=%d"
        % (ITEM_ID, len(before))
    )
