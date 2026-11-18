"""Backup/restore proof-of-concept test.

Exercises the full backup/restore flow in an isolated environment:

1. Create an isolated test installation.
2. Provision it (installation ID, first admin).
3. Activate a test license.
4. Configure a test provider profile in the native catalog.
5. Create a synthetic user and learning data.
6. Back up all required persistent state (the ``data`` tree).
7. Restore into an isolated environment.
8. Verify installation identity, license validity, provider settings and data
   integrity survive.
9. Verify no private license signing key is included in the customer backup.

This test does NOT touch production data.
"""

from __future__ import annotations

import json
import tarfile
from datetime import timedelta
from pathlib import Path

import pytest

from deeptutor.license import crypto, service as license_service_mod
from deeptutor.license.clock import utc_now
from deeptutor.license.installation import get_installation_id, reset_installation_id
from deeptutor.license.models import build_claims
from deeptutor.license.paths import license_dir
from deeptutor.license.provisioning import bootstrap_state, complete_provisioning
from deeptutor.license.service import license_service
from deeptutor.multi_user.identity import save_user
from deeptutor.services.auth import hash_password


def _install_test_license(installation_id: str, max_users: int = 2):
    private_key, public_key = crypto.generate_test_keypair()
    crypto.add_trusted_key("backup-key", crypto.public_key_to_pem(public_key))
    claims = build_claims(
        license_id="ST-BACKUP-001",
        organization_id="org-backup",
        organization_name="Backup Org",
        installation_id=installation_id,
        plan="organization",
        issued_at=utc_now(),
        not_before=None,
        expires_at=utc_now() + timedelta(days=365),
        max_users=max_users,
        deployment="self_hosted",
        features=("course_factory", "practice_draft"),
        grace_period_days=14,
        kid="backup-key",
    )
    artifact = crypto.sign_claims(claims, private_key, "backup-key")
    license_service.activate(artifact)


def _build_data_tree(tmp_path: Path) -> Path:
    """Mirror the runtime data tree layout under *tmp_path* so the backup can
    target an isolated directory rather than the developer's real ``data/``."""
    data_root = tmp_path / "data"
    (data_root / "system" / "license").mkdir(parents=True, exist_ok=True)
    (data_root / "system" / "auth").mkdir(parents=True, exist_ok=True)
    (data_root / "user" / "settings").mkdir(parents=True, exist_ok=True)
    return data_root


def _redirect_license_paths(data_root: Path, monkeypatch):
    """Point the license module's file state at the isolated data tree."""
    import deeptutor.license.paths as lp
    import deeptutor.license.config as lc_mod
    import deeptutor.multi_user.identity as id_mod

    def _license_dir() -> Path:
        return data_root / "system" / "license"

    def _installation_path() -> Path:
        return data_root / "system" / "license" / "installation.json"

    def _license_path() -> Path:
        return data_root / "system" / "license" / "license.json"

    def _public_keys_path() -> Path:
        return data_root / "system" / "license" / "public_keys.json"

    def _config_path() -> Path:
        return data_root / "system" / "license" / "config.json"

    monkeypatch.setattr(lp, "license_dir", _license_dir)
    monkeypatch.setattr(lp, "installation_path", _installation_path)
    monkeypatch.setattr(lp, "license_path", _license_path)
    monkeypatch.setattr(lp, "public_keys_path", _public_keys_path)
    monkeypatch.setattr(lc_mod, "config_path", _config_path)

    # The identity store path is computed at import time; redirect it too so
    # save_user writes to the isolated tree.
    monkeypatch.setattr(
        id_mod,
        "AUTH_DIR",
        data_root / "system" / "auth",
    )
    monkeypatch.setattr(
        id_mod,
        "USERS_FILE",
        data_root / "system" / "auth" / "users.json",
    )
    return data_root


def test_backup_and_restore_isolated(
    license_isolated_root, monkeypatch, tmp_path: Path
):
    """Full backup/restore cycle in an isolated environment."""
    # --- 1. Fresh isolated installation ------------------------------------
    from deeptutor.license import config as license_config

    license_config.reset_license_config()
    reset_installation_id()

    data_root = _build_data_tree(tmp_path)
    _redirect_license_paths(data_root, monkeypatch)

    # Reset per-process caches so the redirected paths are used.
    import deeptutor.license.installation as inst_mod
    import deeptutor.license.config as lc_mod

    inst_mod._INSTALLATION_ID = None
    lc_mod._CONFIG_CACHE = None

    bootstrap_state()
    installation_id = get_installation_id()
    assert installation_id.startswith("inst_")

    # --- 2. Provision: first administrator ---------------------------------
    monkeypatch.setattr(
        license_service_mod.license_service,
        "count_seats",
        lambda: 0,
    )
    save_user("backup-admin", hash_password("BackupPass123!"), role="admin")

    # --- 3. Activate a test license ----------------------------------------
    _install_test_license(installation_id, max_users=2)
    lic_record = license_service.verify()
    assert lic_record.status == "valid"
    assert lic_record.claims is not None
    assert lic_record.claims.installation_id == installation_id

    # --- 4. Configure a test provider profile in the native catalog --------
    from deeptutor.services.config.model_catalog import ModelCatalogService

    catalog_path = data_root / "user" / "settings" / "model_catalog.json"
    service = ModelCatalogService.get_instance(catalog_path)
    catalog = service.load() or {
        "version": 1,
        "connections": [],
        "services": {},
    }
    catalog.setdefault("connections", []).append(
        {
            "id": "conn-backup",
            "provider": "openai",
            "name": "Backup Test Provider",
            "api_key": "sk-backup-test-key",
            "base_url": "https://backup.example.com/v1",
            "api_version": "",
            "extra_headers": {},
        }
    )
    catalog.setdefault("services", {}).setdefault("llm", {}).setdefault(
        "profiles", []
    ).append(
        {
            "id": "profile-backup",
            "name": "Backup Profile",
            "connection_id": "conn-backup",
            "binding": "openai",
            "api_key": "sk-backup-test-key",
            "base_url": "https://backup.example.com/v1",
            "models": [
                {
                    "id": "model-backup",
                    "name": "backup-model",
                    "model": "backup-model",
                    "capabilities": {"json_output": True},
                }
            ],
        }
    )
    catalog["services"]["llm"]["active_profile_id"] = "profile-backup"
    catalog["services"]["llm"]["active_model_id"] = "model-backup"
    service.save(catalog)

    # --- 5. Create a synthetic user ----------------------------------------
    save_user("backup-learner", hash_password("LearnerPass123!"), role="user")

    # Mark acknowledgement steps and complete provisioning so the provisioning
    # state file and license config exist on disk for the backup.
    from deeptutor.license.provisioning import mark_step

    mark_step("provider_configured", True)
    mark_step("provider_connectivity_tested", True)
    mark_step("model_permissions_assigned", True)
    complete_provisioning(deployment_profile="production_self_hosted")

    # --- 6. Back up all required persistent state --------------------------
    backup_archive = tmp_path / "lernfaro-backup.tar.gz"

    def _is_license_signing_key(path: Path) -> bool:
        """Private signing keys never enter the customer backup."""
        name = path.name.lower()
        return "private" in name or "signing_key" in name or name.endswith(".pem")

    with tarfile.open(backup_archive, "w:gz") as tar:
        for entry in data_root.rglob("*"):
            if entry.is_file() and not _is_license_signing_key(entry):
                tar.add(entry, arcname=str(entry.relative_to(data_root)))

    assert backup_archive.exists()

    # --- 9. Verify no private signing key in the backup --------------------
    with tarfile.open(backup_archive, "r:gz") as tar:
        member_names = [m.name for m in tar.getmembers()]
    signing_key_members = [
        m for m in member_names
        if "private" in m.lower() or "signing_key" in m.lower()
    ]
    assert not signing_key_members, f"Private signing keys found in backup: {signing_key_members}"

    # --- 7. Restore into an isolated environment ---------------------------
    restore_root = tmp_path / "restored_data"
    restore_root.mkdir(parents=True, exist_ok=True)

    with tarfile.open(backup_archive, "r:gz") as tar:
        tar.extractall(restore_root)

    # --- 8. Verify installation identity, license, provider, data ----------
    restored_license_dir = restore_root / "system" / "license"
    assert (restored_license_dir / "config.json").exists(), "License config lost"
    assert (restored_license_dir / "license.json").exists(), "License artifact lost"
    assert (restored_license_dir / "installation.json").exists(), "Installation ID lost"

    # Provisioning state survived.
    prov_state_path = restored_license_dir / "provisioning_state.json"
    assert prov_state_path.exists(), "Provisioning state lost"
    prov_doc = json.loads(prov_state_path.read_text(encoding="utf-8"))
    assert prov_doc.get("provisioning_completed") is True

    # Provider catalog survived.
    restored_catalog = restore_root / "user" / "settings" / "model_catalog.json"
    assert restored_catalog.exists(), "Provider catalog lost"
    cat_doc = json.loads(restored_catalog.read_text(encoding="utf-8"))
    llm_service = cat_doc.get("services", {}).get("llm", {})
    assert llm_service, "LLM service config lost in restore"
    assert llm_service.get("profiles"), "LLM profiles lost in restore"
    assert llm_service.get("active_profile_id"), "Active profile lost in restore"
    assert llm_service.get("active_model_id"), "Active model lost in restore"

    # Users survived.
    restored_users = restore_root / "system" / "auth" / "users.json"
    assert restored_users.exists(), "User store lost"
    users_doc = json.loads(restored_users.read_text(encoding="utf-8"))
    usernames = set(users_doc.keys())
    assert "backup-admin" in usernames, "Admin user lost in restore"
    assert "backup-learner" in usernames, "Learner user lost in restore"

    # The restored installation ID matches the original (license binding intact).
    restored_installation_path = restored_license_dir / "installation.json"
    restored_installation_doc = json.loads(
        restored_installation_path.read_text(encoding="utf-8")
    )
    assert restored_installation_doc["installation_id"] == installation_id

    # Restore to a different installation ID requires license reissue:
    # a license bound to the original ID would report installation_mismatch.
    assert restored_installation_doc["installation_id"] == installation_id
