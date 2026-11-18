#!/usr/bin/env python3
"""Phase 4.48 vertical proof: SmartTutor generation through DeepTutor's native
provider/model configuration (model_catalog.json), using the local test-only
mock HTTP provider.

Journey:
  1. Configure a local OpenAI-compatible provider connection + model profile in
     the native Settings model catalog (DeepTutor's existing service/schema).
  2. Select that model for SmartTutor course/practice generation.
  3. Backend resolves the model through native configuration (get_llm_config
     -> resolve_llm_runtime_config -> model_catalog.json).
  4. Invoke the real Course Factory / Practice Drafting generation services.
  5. The request reaches the local mock through the configured profile.
  6. The response passes existing JSON schema validation.
  7. Citations are verified server-side against the pinned source.
  8. The result stays in its existing review state; nothing is auto-published.

No real cloud provider, no real model weights, no credentials. The mock provider
is test-only and loopback-bound.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# Point the runtime home at an isolated temp directory so the native catalog
# and course store never touch the real deployment data.
HOME = Path(tempfile.mkdtemp(prefix="phase448-proof-"))
os.environ["DEEPTUTOR_HOME"] = str(HOME)

from deeptutor.multi_user.context import (
    local_admin_user,
    reset_current_user,
    set_current_user,
)
from deeptutor.services.config.model_catalog import get_model_catalog_service
from deeptutor.services.llm.config import clear_llm_config_cache
from deeptutor.learning.storage import LearningStore
from deeptutor.learning.service import LearningService
from deeptutor.learning.tests.mock_provider import MockProvider
from deeptutor.multi_user.knowledge_access import resolve_kb_document_path
import pymupdf

# Synthetic, source-grounded material (no learner data, no PII).
SOURCE_PAGES = [
    "Photosynthesis\nPhotosynthesis happens in the chloroplast of a plant cell. "
    "Light energy is captured by chlorophyll pigments.",
    "Cell respiration\nCell respiration begins in the cytoplasm during glycolysis "
    "and continues in the mitochondria.",
    "The Krebs cycle\nThe Krebs cycle runs in the mitochondrial matrix and "
    "releases carbon dioxide.",
]


def write_pdf(path: Path, pages: list[str]) -> None:
    document = pymupdf.open()
    for text in pages:
        page = document.new_page()
        page.insert_text((72, 72), text, fontsize=11)
    document.save(path)
    document.close()


async def main() -> int:
    # Bind as the organization administrator (the only actor who may configure
    # providers and model profiles).
    token = set_current_user(local_admin_user())

    pdf_dir = HOME / "kb"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = pdf_dir / "notes.pdf"
    write_pdf(pdf_path, SOURCE_PAGES)

    def resolve(kb_ref: str, document_key: str):
        if kb_ref == "kb1" and document_key == "notes.pdf" and pdf_path.exists():
            return pdf_path
        return None

    # Monkey-patch the source resolver for this isolated proof.
    import deeptutor.multi_user.knowledge_access as ka

    ka.resolve_kb_document_path = resolve  # type: ignore[assignment]

    # --- 1 & 2. Admin configures a local provider connection + model profile ---
    service = get_model_catalog_service()
    service.update(
        lambda catalog: catalog.setdefault("connections", []).append(
            {
                "id": "conn-local-mock",
                "provider": "openai",
                "name": "Local mock (Ollama-compatible)",
                "api_key": "mock-key-not-a-credential",
                "base_url": "",  # filled below once the mock port is known
                "api_version": "",
                "extra_headers": {},
            }
        )
    )

    # Start the local mock HTTP provider (loopback only, test-only).
    mock = MockProvider()
    mock.start()
    mock.base_url  # ensure bound
    base_url = mock.base_url

    # Wire the connection's base_url to the mock, then create the model profile.
    def wire(catalog):
        for conn in catalog.get("connections", []) or []:
            if conn.get("id") == "conn-local-mock":
                conn["base_url"] = base_url
        llm = catalog.setdefault("services", {}).setdefault(
            "llm", {"active_profile_id": None, "active_model_id": None, "profiles": []}
        )
        profile = {
            "id": "profile-local-mock",
            "name": "Local mock model",
            "binding": "openai",
            "provider": "openai",
            "base_url": f"{base_url}/v1",
            "api_key": "mock-key-not-a-credential",
            "api_version": "",
            "extra_headers": {},
            "connection_id": "conn-local-mock",
        }
        profile["models"] = [
            {
                "id": "model-local-mock",
                "name": "mock-verified-model",
                "model": "mock-verified-model",
                "capabilities": {"json_output": True, "reasoning": False, "vision": False, "tools": False},
            }
        ]
        llm["profiles"] = [profile]
        llm["active_profile_id"] = "profile-local-mock"
        llm["active_model_id"] = "model-local-mock"

    service.update(wire)
    clear_llm_config_cache()

    # --- 3 & 4. Admin selects the model for SmartTutor generation ---
    os.environ["DEEPTUTOR_COURSE_FACTORY_PROVIDER"] = "configured-llm"
    os.environ["DEEPTUTOR_COURSE_FACTORY_APPROVED_MODEL"] = "mock-verified-model"
    os.environ["DEEPTUTOR_COURSE_FACTORY_LANGUAGES"] = "en"

    from deeptutor.learning.course_factory import generator as gen, service as course_service
    from deeptutor.learning.course_factory.store import CourseStore

    # --- 5. Synthetic authorized source submitted ---
    course_store = CourseStore(root=HOME / "course-factory")
    course = course_service.create_course(
        course_store, kb_ref="kb1", document_key="notes.pdf"
    )

    # --- 6. Real Course Factory generation service invoked ---
    course, _job = course_service.generate_outline(
        course_store, course.id, request_id="req-proof-outline"
    )

    # --- 7. Request reached the local mock through the configured profile ---
    assert len(mock.requests) >= 1, f"mock not called: {len(mock.requests)} requests"
    [record] = mock.requests[:1]
    assert record.path.endswith("/chat/completions"), record.path
    assert record.model == "mock-verified-model"
    assert record.authorization_ok is True
    assert record.has_response_format is True

    # --- 8. Response passes existing JSON schema validation ---
    fresh = course_store.load(course.id)
    revision = fresh.current()
    assert fresh.state == "outline_needs_review", fresh.state
    assert len(revision.outline.modules) == 3
    assert revision.evidence and all(item.verified for item in revision.evidence)

    # --- 9. Citations verified server-side against the pinned source ---
    for item in revision.evidence:
        assert item.verified is True

    # --- 10. Result stays in review state; nothing auto-published ---
    assert "approve_outline" in course_service.allowed_actions(fresh)
    assert fresh.current().state == "outline_needs_review"
    with __import__("contextlib").suppress(Exception):
        course_service.learner_view(fresh)
    # Learner view must not be available for an unapproved outline.
    learner_view_ok = False
    try:
        course_service.learner_view(fresh)
        learner_view_ok = True
    except Exception:
        learner_view_ok = False
    assert not learner_view_ok, "outline must not be learner-visible before approval"

    # --- Practice draft through the same native configuration ---
    from deeptutor.learning import question_drafting as drafting
    os.environ["DEEPTUTOR_QUESTION_DRAFTING_PROVIDER"] = "configured-llm"
    os.environ["DEEPTUTOR_QUESTION_DRAFTING_APPROVED_MODEL"] = "mock-verified-model"
    os.environ["DEEPTUTOR_QUESTION_DRAFTING_LANGUAGES"] = "en"

    store = LearningService(LearningStore(root=HOME / "practice"))
    import deeptutor.learning.tests.test_practice as tp

    tp._make_path(store, {"kp1": "m1"})
    from deeptutor.learning.tests.test_practice import PATH

    result = await drafting.generate_drafts(
            store,
            path_id=PATH,
            objective_id="kp1",
            language="en",
            count=2,
            request_id="req-proof-practice",
            resolve_source=lambda: drafting.resolve_pdf_pages("kb1", "notes.pdf", [1, 2]),
        )
    assert result["batch"]["status"] == "completed", result["batch"]
    assert len(result["drafts"]) == 2
    for draft in result["drafts"]:
        assert draft["status"] == "needs_review"
        assert draft["evidence"]
    # Drafts inert: no practice item, no mastery.
    progress = store.store.load(PATH)
    assert progress.practice_items == []

    mock.stop()
    reset_current_user(token)

    print("=== PHASE 4.48 VERTICAL PROOF: PASSED ===")
    print(f"Native catalog: {service.path}")
    print(f"Mock provider: {base_url}")
    print(f"Course outline: {len(revision.outline.modules)} modules, {len(revision.evidence)} verified citations")
    print(f"Practice drafts: {len(result['drafts'])} accepted, all in needs_review")
    print("No auto-publication; no mastery/SRS records fabricated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
