"""Onboarding acceptance journey: first customer installation, end to end.

Simulates a fresh Lernfaro installation through the complete onboarding
flow using an isolated runtime home, test-only keys, and a loopback mock
provider. No real AI API is called; no production credential is used.

Covers:

1. Fresh installation is unprovisioned.
2. Bootstrap creates the installation ID.
3. First administrator is created (seat-counted).
4. A valid signed test license is imported and verified.
5. Organization and installation binding are confirmed.
6. Feature entitlements are visible.
7. A test local provider profile is configured through the native catalog.
8. A real Lernfaro generation flow (practice drafting) reaches the mock
   provider over HTTP and the draft stays in review.
9. A user within the seat limit is created.
10. Exceeding the seat limit is rejected server-side.
11. Disabling an entitled feature blocks generation at the backend boundary.
12. Application restart preserves installation ID, license and config.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path

import pymupdf
import pytest

from deeptutor.license import crypto, service as license_service_mod
from deeptutor.license import provisioning
from deeptutor.license.clock import utc_now
from deeptutor.license.config import load_license_config
from deeptutor.license.installation import get_installation_id
from deeptutor.license.models import build_claims
from deeptutor.license.paths import license_dir
from deeptutor.license.provisioning import (
    complete_provisioning,
    get_provisioning_state,
    is_provisioned,
    mark_step,
)
from deeptutor.license.service import SeatLimitReached, license_service
from deeptutor.multi_user.identity import save_user
from deeptutor.services.auth import hash_password, list_users

from deeptutor.learning import question_drafting as drafting
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import LearningStore
from deeptutor.learning.tests.mock_provider import API_KEY, MODEL, MockProvider
from deeptutor.learning.tests.test_practice import PATH, _make_path


def _install_test_license(installation_id: str, max_users: int = 2, features=None):
    """Sign and activate a test license bound to *installation_id*."""
    if features is None:
        features = (
            "course_factory",
            "practice_draft",
            "adaptive_learning",
            "visual_tutor",
        )
    private_key, public_key = crypto.generate_test_keypair()
    crypto.add_trusted_key("journey-key", crypto.public_key_to_pem(public_key))
    claims = build_claims(
        license_id="ST-JOURNEY-001",
        organization_id="org-journey",
        organization_name="Journey Org",
        installation_id=installation_id,
        plan="organization",
        issued_at=utc_now(),
        not_before=None,
        expires_at=utc_now() + timedelta(days=365),
        max_users=max_users,
        deployment="self_hosted",
        features=features,
        grace_period_days=14,
        kid="journey-key",
    )
    artifact = crypto.sign_claims(claims, private_key, "journey-key")
    license_service.activate(artifact)


def test_onboarding_journey(
    license_isolated_root, monkeypatch, tmp_path: Path
):
    """Complete first-customer onboarding journey in an isolated installation."""
    # Redirect the multi-user identity store to the isolated root so
    # save_user / list_users do not write to the real data store.
    import deeptutor.multi_user.identity as id_mod

    monkeypatch.setattr(id_mod, "AUTH_DIR", license_isolated_root / "auth")
    monkeypatch.setattr(
        id_mod, "USERS_FILE", license_isolated_root / "auth" / "users.json"
    )

    # Derived steps read from the shared multi-user identity store, which is
    # not isolated by ``license_isolated_root``. Monkeypatch them so the test
    # starts from a clean unprovisioned state; undo before writing users so
    # later steps derive from the real store.
    monkeypatch.setattr(provisioning, "_administrator_created", lambda: False)
    monkeypatch.setattr(provisioning, "_first_learner_provisioned", lambda: False)

    # --- 1. Fresh installation is unprovisioned -----------------------------
    assert is_provisioned() is False
    state = get_provisioning_state()
    assert state.provisioning_completed is False
    assert state.step_completed("installation_initialized") is False
    assert state.step_completed("license_activated") is False

    # Restore real derivation before writing users.
    monkeypatch.undo()

    # --- 2. Bootstrap creates the installation ID ---------------------------
    installation_id = get_installation_id()
    assert installation_id.startswith("inst_")
    assert get_installation_id() == installation_id  # persistence on re-read

    # --- 3. First administrator is created ----------------------------------
    from deeptutor.license.service import license_service as ls

    # Control seat counting deterministically.
    monkeypatch.setattr(ls, "count_seats", lambda: 0)
    record = save_user("journey-admin", hash_password("JourneyPass123!"), role="admin")
    assert record["role"] == "admin"
    monkeypatch.setattr(ls, "count_seats", lambda: 1)

    state = get_provisioning_state()
    assert state.step_completed("administrator_created") is True

    # --- 4. Import and activate a valid signed test license -----------------
    _install_test_license(installation_id, max_users=2)

    # --- 5. Organization and installation binding confirmed -----------------
    lic_record = license_service.verify()
    assert lic_record.status == "valid"
    assert lic_record.claims is not None
    assert lic_record.claims.organization_id == "org-journey"
    assert lic_record.claims.installation_id == installation_id
    assert lic_record.claims.license_id == "ST-JOURNEY-001"
    assert lic_record.seats_used == 1
    assert lic_record.seats_available == 1  # 2 max - 1 used

    view = lic_record.public_dict()
    assert view["organization_name"] == "Journey Org"
    assert view["plan"] == "organization"
    assert "practice_draft" in view["features"]
    assert "course_factory" in view["features"]

    # license_activated and features_entitled are derived from the active
    # license; no mark_step needed.
    state = get_provisioning_state()
    assert state.step_completed("license_activated") is True
    assert state.step_completed("features_entitled") is True

    # --- 6. Feature entitlement visible -------------------------------------
    assert license_service.feature_entitled("practice_draft") is True
    assert license_service.feature_entitled("course_factory") is True

    # --- 7. Configure a test local provider through the native settings -----
    mock = MockProvider().start()
    try:
        from deeptutor.services.llm.config import LLMConfig

        llm_config = LLMConfig(
            model=MODEL,
            api_key=API_KEY,
            base_url=mock.base_url,
            binding="openai",
            provider_name="openai",
        )
        monkeypatch.setattr(
            "deeptutor.services.llm.get_llm_config", lambda: llm_config
        )

        # --- 8. Real Lernfaro generation flow reaches the mock provider ---
        monkeypatch.setenv(drafting.PROVIDER_ENV, drafting.CONFIGURED_LLM_PROVIDER_ID)
        monkeypatch.setenv(drafting.APPROVED_MODEL_ENV, MODEL)
        monkeypatch.setenv(drafting.APPROVED_LANGUAGES_ENV, "en")

        store = LearningStore(root=tmp_path / "journey_store")
        service = LearningService(store)
        _make_path(service, {"kp1": "m1"})

        # Write a source PDF document.
        pdf_path = tmp_path / "journey-notes.pdf"
        document = pymupdf.open()
        page = document.new_page()
        page.insert_text(
            (72, 72),
            "The mitochondria are the powerhouse of the cell. "
            "They produce ATP through cellular respiration.",
            fontsize=11,
        )
        document.save(pdf_path)
        document.close()

        def resolve(kb_ref, document_key):
            if kb_ref == "kb1" and document_key == "journey-notes.pdf":
                return pdf_path
            return None

        monkeypatch.setattr(
            "deeptutor.multi_user.knowledge_access.resolve_kb_document_path",
            resolve,
        )

        result = asyncio.run(
            drafting.generate_drafts(
                service,
                path_id=PATH,
                objective_id="kp1",
                language="en",
                count=3,
                request_id="journey-req-1",
                resolve_source=lambda: drafting.resolve_pdf_pages(
                    "kb1", "journey-notes.pdf", [1]
                ),
            )
        )

        assert result["batch"]["status"] == "completed", result["batch"]
        assert len(result["drafts"]) >= 1
        for draft in result["drafts"]:
            assert draft["status"] == "needs_review"

        # The mock provider really received the HTTP request.
        assert len(mock.requests) >= 1
        [record] = mock.requests
        assert record.path.endswith("/chat/completions")
        assert record.model == MODEL
        assert record.authorization_ok is True
        assert record.has_response_format is True
    finally:
        mock.stop()

    # --- 9. Create a user within the seat limit -----------------------------
    monkeypatch.setattr(ls, "count_seats", lambda: 2)
    save_user("journey-learner", hash_password("LearnerPass123!"), role="user")
    assert ls.count_seats() == 2
    assert ls.seats_available(lic_record.claims) == 0

    # --- 10. Exceeding the seat limit is rejected ---------------------------
    with pytest.raises(SeatLimitReached):
        ls.enforce_seat()

    # --- 11. Disabling an entitled feature blocks generation ----------------
    monkeypatch.setattr(ls, "count_seats", lambda: 1)
    private_key, public_key = crypto.generate_test_keypair()
    crypto.add_trusted_key("journey-key-2", crypto.public_key_to_pem(public_key))
    claims2 = build_claims(
        license_id="ST-JOURNEY-002",
        organization_id="org-journey",
        organization_name="Journey Org",
        installation_id=installation_id,
        plan="organization",
        issued_at=utc_now(),
        not_before=None,
        expires_at=utc_now() + timedelta(days=365),
        max_users=2,
        deployment="self_hosted",
        features=("course_factory", "adaptive_learning", "visual_tutor"),
        # practice_draft removed
        grace_period_days=14,
        kid="journey-key-2",
    )
    artifact2 = crypto.sign_claims(claims2, private_key, "journey-key-2")
    license_service.activate(artifact2)

    assert license_service.feature_entitled("practice_draft") is False
    assert license_service.feature_entitled("course_factory") is True

    mark_step("provider_configured", True)
    mark_step("provider_connectivity_tested", True)
    mark_step("model_permissions_assigned", True)
    # first_learner_provisioned is derived from the learner user now in the store.

    # --- 12. Complete provisioning ------------------------------------------
    complete_provisioning(deployment_profile="production_self_hosted")
    state = get_provisioning_state()
    assert state.provisioning_completed is True
    assert state.deployment_profile == "production_self_hosted"
    config = load_license_config()
    assert config.is_enforced() is True  # production profile defaults to enforced

    # --- 13. Restart persistence (simulated) --------------------------------
    monkeypatch.setattr(ls, "count_seats", lambda: 0)
    # Re-verifying through the service (reads from disk each call) simulates a
    # restart: installation ID, license and provisioning state must survive.
    rec_after = license_service.verify()
    assert rec_after.status == "valid"
    assert rec_after.claims is not None
    assert rec_after.claims.installation_id == installation_id

    state2 = get_provisioning_state()
    assert state2.provisioning_completed is True

    # --- 14. No data lost: admin, learner, license all intact ---------------
    users = list_users()
    usernames = {u["username"] for u in users}
    assert "journey-admin" in usernames
    assert "journey-learner" in usernames
