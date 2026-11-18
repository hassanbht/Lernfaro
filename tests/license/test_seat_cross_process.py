"""Cross-process seat-ceiling test (Phase 4.55).

A ``threading.RLock`` only protects one interpreter. The launcher can start
uvicorn with ``--workers N`` (``system.json`` -> ``backend_workers``), so account
creation and the license seat check must also be serialized *between processes*.

This test spawns real OS subprocesses against one isolated runtime home and
proves the ceiling holds. Nothing touches the developer's or a customer's data.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from deeptutor.license import crypto
from deeptutor.license.models import build_claims, utc_now

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALLATION_ID = "inst_cross_process"
MAX_USERS = 2
WORKERS = 6

CHILD = """
import sys
from deeptutor.services.auth import add_user

try:
    add_user(sys.argv[1], "Str0ng-Cross-Process-Passw0rd!")
    print("OK")
except Exception as exc:  # noqa: BLE001 - classified by the parent
    print("REFUSED:" + type(exc).__name__)
"""


def _write_json(path: Path, document: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2), encoding="utf-8")


def _prepare_home(home: Path) -> None:
    """Install a real signed license and trust store into an isolated home."""
    license_dir = home / "data" / "system" / "license"
    private_key, public_key = crypto.generate_test_keypair()
    _write_json(
        license_dir / "public_keys.json",
        {"keys": [{"kid": "test-key", "pem": crypto.public_key_to_pem(public_key)}]},
    )
    _write_json(
        license_dir / "installation.json", {"installation_id": INSTALLATION_ID}
    )
    claims = build_claims(
        license_id="ST-CROSS-PROCESS",
        organization_id="org-cross",
        organization_name="Cross Process Org",
        installation_id=INSTALLATION_ID,
        plan="organization",
        issued_at=utc_now(),
        not_before=None,
        expires_at=None,
        max_users=MAX_USERS,
        deployment="self_hosted",
        features=("course_factory",),
        grace_period_days=14,
        kid="test-key",
    )
    artifact = crypto.sign_claims(claims, private_key, "test-key")
    _write_json(license_dir / "license.json", artifact)


def test_seat_ceiling_holds_across_processes(tmp_path):
    home = tmp_path / "home"
    _prepare_home(home)

    env = os.environ.copy()
    env["DEEPTUTOR_HOME"] = str(home)
    env["PYTHONPATH"] = str(REPO_ROOT)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    # Never let a developer shell's single-user fallback answer instead of the
    # isolated store.
    env.pop("DEEPTUTOR_AUTH_USERNAME", None)

    results: list[str] = []
    for index in range(WORKERS):
        completed = subprocess.run(
            [sys.executable, "-c", CHILD, f"cross-{index}"],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=240,
        )
        output = (completed.stdout or "").strip().splitlines()
        assert completed.returncode == 0, (
            f"child {index} failed (rc={completed.returncode})\n"
            f"stdout={completed.stdout}\nstderr={completed.stderr}"
        )
        assert output, f"child {index} produced no verdict\n{completed.stderr}"
        results.append(output[-1])

    successes = [r for r in results if r == "OK"]
    refusals = [r for r in results if r.startswith("REFUSED:")]

    assert len(successes) == MAX_USERS, results
    assert len(refusals) == WORKERS - MAX_USERS, results
    assert all(r == "REFUSED:SeatLimitReached" for r in refusals), results

    users_file = home / "data" / "system" / "auth" / "users.json"
    stored = json.loads(users_file.read_text(encoding="utf-8"))
    assert len(stored) == MAX_USERS, stored
    # The advisory lock file is what makes this safe; it must exist on disk.
    assert (users_file.with_name(f".{users_file.name}.lock")).exists()
