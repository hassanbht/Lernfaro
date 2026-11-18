"""Regression tests for the explicit sources-only KB capability contract."""

from __future__ import annotations

import asyncio
from fastapi import BackgroundTasks
from pathlib import Path

import pytest

from deeptutor.api.routers import knowledge as knowledge_router
from deeptutor.knowledge import manifest as manifest_module
from deeptutor.knowledge.manifest import build_manifest, render_manifest_note
from deeptutor.learning.course_factory import sources
from deeptutor.services.rag import service as rag_service

from tests.api.test_knowledge_router import _FakeKBManager


@pytest.fixture()
def source_only_setup(monkeypatch, tmp_path):
    base_dir = tmp_path / "knowledge_bases"
    manager = _FakeKBManager(base_dir)
    monkeypatch.setattr(knowledge_router, "get_kb_manager", lambda: manager)
    monkeypatch.setattr(knowledge_router, "_current_kb_base_dir", lambda: base_dir)
    monkeypatch.setattr(knowledge_router, "get_current_user", lambda: __import__("types").SimpleNamespace(id="u_test", user_id="u_test"))

    async def _fake_save(files, target_dir, allowed_extensions=None, kb_name=None, rel_paths=None, dest_subdir=""):
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / "original.pdf"
        path.write_bytes(b"%PDF-1.4\n% test\n")
        return ["original.pdf"], [str(path)]

    monkeypatch.setattr(knowledge_router, "_save_uploaded_files_off_loop", _fake_save)
    monkeypatch.setattr(knowledge_router, "_validate_upload_batch", lambda files, **kw: [])
    monkeypatch.setattr(knowledge_router, "_enforce_provider_formats", lambda *a, **k: None)
    monkeypatch.setattr(knowledge_router, "_build_unique_task_id", lambda *a, **k: "task-1")
    monkeypatch.setattr(knowledge_router, "get_task_stream_manager", lambda: type("T", (), {"ensure_task": lambda self, x: None})())

    class _FakeTracker:
        def __init__(self, *a, **k):
            self.task_id = None
            self.updates = []

        def update(self, *a, **k):
            self.updates.append(k)

    monkeypatch.setattr(knowledge_router, "ProgressTracker", _FakeTracker)

    class _FakeInitializer:
        def __init__(self, **kwargs):
            self.kb_name = kwargs.get("kb_name")
            self.base_dir = Path(kwargs.get("base_dir"))
            self.raw_dir = self.base_dir / self.kb_name / "raw"
            self.owner = kwargs.get("owner")

        def create_directory_structure(self):
            self.raw_dir.mkdir(parents=True, exist_ok=True)

        def _register_to_config(self):
            pass

    monkeypatch.setattr(knowledge_router, "KnowledgeBaseInitializer", _FakeInitializer)

    # Patch _resolve_embedding_form to a no-op for indexed tests; source-only tests
    # exercise the real rejection path.
    return manager, base_dir


def _run(coro):
    return asyncio.run(coro)


def test_source_only_creation_empty_persists_flag(source_only_setup):
    manager, base_dir = source_only_setup

    async def main():
        return await knowledge_router._create_knowledge_base_owned(
            BackgroundTasks(), name="src-empty", rag_provider="llamaindex", source_only=True
        )

    result = _run(main())
    assert result["source_only"] is True
    assert result["task_id"] is None
    entry = manager.config["knowledge_bases"]["src-empty"]
    assert entry["source_only"] is True
    assert entry["status"] == "ready"
    assert "embedding_selection" not in entry


def test_source_only_creation_with_files_saves_raw_and_no_task(source_only_setup):
    manager, base_dir = source_only_setup

    async def main():
        return await knowledge_router._create_knowledge_base_owned(
            BackgroundTasks(), name="src-files", files=[object()], rag_provider="llamaindex", source_only=True
        )

    result = _run(main())
    assert result["source_only"] is True
    assert result["files"] == ["original.pdf"]
    assert result["task_id"] is None
    assert (base_dir / "src-files" / "raw" / "original.pdf").exists()


def test_source_only_rejects_embedding_model(source_only_setup):
    from fastapi import HTTPException

    async def main():
        return await knowledge_router._create_knowledge_base_owned(
            BackgroundTasks(),
            name="src-bad",
            rag_provider="llamaindex", source_only=True,
            embedding_model='{"profile_id":"p","model_id":"m"}',
        )

    with pytest.raises(HTTPException) as exc:
        _run(main())
    assert exc.value.status_code == 400
    assert "embedding" in exc.value.detail.lower()


def test_source_only_rejects_search_mode(source_only_setup):
    from fastapi import HTTPException

    async def main():
        return await knowledge_router._create_knowledge_base_owned(
            BackgroundTasks(),
            name="src-search",
            rag_provider="llamaindex", source_only=True,
            search_mode="hybrid",
        )

    with pytest.raises(HTTPException) as exc:
        _run(main())
    assert exc.value.status_code == 400
    assert "search" in exc.value.detail.lower()


def test_source_only_rejects_non_local_provider(source_only_setup):
    from fastapi import HTTPException

    async def main():
        return await knowledge_router._create_knowledge_base_owned(
            BackgroundTasks(),
            name="src-pageindex",
            rag_provider="pageindex",
            source_only=True,
        )

    with pytest.raises(HTTPException) as exc:
        _run(main())
    assert exc.value.status_code == 400


def test_indexed_creation_with_valid_model_schedules_indexing(source_only_setup, monkeypatch):
    manager, base_dir = source_only_setup
    class _FakeConfig:
        model = "test-model"
        dim = 8

    monkeypatch.setattr(
        knowledge_router, "_resolve_embedding_form", lambda value, provider: ({"profile_id": "p", "model_id": "m"}, _FakeConfig())
    )
    monkeypatch.setattr(knowledge_router, "_assert_provider_ready", lambda provider: None)

    tasks = []

    class _BG:
        def add_task(self, *a, **k):
            tasks.append((a, k))

    async def main():
        return await knowledge_router._create_knowledge_base_owned(
            _BG(), name="idx-files", rag_provider="llamaindex", files=[object()]
        )

    result = _run(main())
    assert result.get("source_only") is not True
    assert result["task_id"] == "task-1"
    assert len(tasks) == 1
    entry = manager.config["knowledge_bases"]["idx-files"]
    assert entry.get("source_only") is not True


def test_indexed_creation_without_valid_model_rejected_by_resolver(source_only_setup):
    # _resolve_embedding_form is left unpatched; a malformed selection must be
    # rejected rather than silently producing an indexed KB with no model.
    from fastapi import HTTPException

    async def main():
        return await knowledge_router._create_knowledge_base_owned(
            BackgroundTasks(),
            name="idx-bad",
            rag_provider="llamaindex",
            embedding_model='{"profile_id":"p"}',
        )

    with pytest.raises(HTTPException) as exc:
        _run(main())
    assert exc.value.status_code == 400


def test_manifest_source_only_reports_not_configured(tmp_path):
    kb_dir = tmp_path / "src"
    (kb_dir / "raw").mkdir(parents=True)
    (kb_dir / "raw" / "test.pdf").write_bytes(b"%PDF-1.4\n")

    manifest = build_manifest(
        name="src",
        kb_dir=kb_dir,
        entry={"status": "ready", "rag_provider": "llamaindex", "source_only": True},
    )
    assert manifest.indexing_state == "not_configured"
    assert manifest.status == "ready"
    note = render_manifest_note([manifest], language="en")
    assert "source files only, no search index" in note
    assert "index ready" not in note

    legacy = build_manifest(
        name="legacy",
        kb_dir=kb_dir,
        entry={"status": "ready", "rag_provider": "llamaindex"},
    )
    assert legacy.indexing_state == ""
    assert "index ready" in render_manifest_note([legacy], language="en")


def test_course_factory_source_options_prefer_manifest_indexing_state(monkeypatch):
    from deeptutor.knowledge.manifest import KbManifest, KbDocument

    m = KbManifest(
        name="src",
        status="ready",
        total=1,
        documents=(KbDocument(name="t.pdf", size=1),),
        indexing_state="not_configured",
    )

    def fake_visible():
        return [("user:kb:src", "src", m)]

    def fake_probe(kb_ref, document_key, *, indexing=""):
        return sources.SourceReadiness(
            kb_ref=kb_ref,
            document_key=document_key,
            title="t.pdf",
            status=sources.READY,
            indexing=indexing,
        )

    import deeptutor.api.routers.course_factory as cf
    monkeypatch.setattr(cf, "_visible_kb_manifests", fake_visible)
    monkeypatch.setattr(sources, "probe_source", fake_probe)

    result = cf._source_options()
    assert result["sources"][0]["indexing"] == "not_configured"


def test_rag_search_source_only_returns_honest_state(tmp_path):
    import json

    base = tmp_path / "knowledge_bases"
    base.mkdir()
    kb_dir = base / "kb"
    kb_dir.mkdir()
    (kb_dir / "raw").mkdir()
    (base / "kb_config.json").write_text(
        json.dumps({"knowledge_bases": {"kb": {"source_only": True, "rag_provider": "llamaindex"}}}),
        encoding="utf-8",
    )

    service = rag_service.RAGService(kb_base_dir=str(base))
    result = __import__("asyncio").run(service.search("hello", "kb"))
    assert result.get("error_type") == "source_only_no_index"
    assert result.get("sources") == []


def test_source_only_upload_route_saves_without_indexing(monkeypatch, tmp_path):
    base_dir = tmp_path / "knowledge_bases"
    manager = _FakeKBManager(base_dir)
    manager.config["knowledge_bases"]["src-kb"] = {
        "path": "src-kb",
        "rag_provider": "llamaindex",
        "needs_reindex": False,
        "status": "ready",
        "source_only": True,
    }
    monkeypatch.setattr(knowledge_router, "get_kb_manager", lambda: manager)
    (base_dir / "src-kb").mkdir(parents=True, exist_ok=True)
    (base_dir / "src-kb" / "raw").mkdir(parents=True, exist_ok=True)

    async def _noop_upload_task(*_args, **_kwargs):
        return None

    monkeypatch.setattr(knowledge_router, "run_upload_processing_task", _noop_upload_task)

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(knowledge_router.router, prefix="/api")
    with TestClient(app) as client:
        response = client.post(
            "/api/knowledge-bases/src-kb/upload",
            files=[("files", ("source.pdf", b"%PDF-1.4\n% test\n", "application/pdf"))],
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body.get("source_only") is True
    assert body.get("task_id") is None
    entry = manager.config["knowledge_bases"]["src-kb"]
    assert entry["status"] == "ready"
    assert (base_dir / "src-kb" / "raw" / "source.pdf").exists()
