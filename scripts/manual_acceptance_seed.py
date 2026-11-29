#!/usr/bin/env python
"""Create the synthetic accounts a manual acceptance session needs.

Two roles, both local to the isolated manual home:

* ``manual-admin``   - the first account on a fresh home, therefore an
  administrator, which is what the Setup Wizard and the admin screens need.
* ``manual-learner`` - created by the administrator through the Product's own
  ``POST /api/auth/users``, so the learner never has to self-register.

Passwords are generated here, never stored in the repository: they are written
to ``<home>/credentials.txt`` (inside a runtime directory that is not part of
any Git checkout) and printed once so the operator can save them.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import secrets
import string
import sys

import httpx

ADMIN = "manual-admin"
LEARNER = "manual-learner"


def password() -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(8)) + "!7a"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", required=True)
    parser.add_argument("--api", default="http://127.0.0.1:8410")
    args = parser.parse_args()

    home = pathlib.Path(args.home)
    creds_file = home / "credentials.txt"
    existing: dict[str, str] = {}
    if creds_file.exists():
        for line in creds_file.read_text(encoding="utf-8").splitlines():
            if "=" in line:
                key, _, value = line.partition("=")
                existing[key.strip()] = value.strip()

    client = httpx.Client(base_url=args.api, timeout=60.0)
    first = client.get("/api/auth/is_first_user").json().get("is_first_user")
    admin_password = existing.get(ADMIN) or password()

    if first:
        created = client.post(
            "/api/auth/register",
            json={
                "username": ADMIN,
                "password": admin_password,
                "email": f"{ADMIN}@manual.local",
            },
        )
        if created.status_code >= 400:
            print(f"[seed] admin registration failed: {created.status_code} {created.text[:200]}")
            return 1
        print(f"[seed] created administrator {ADMIN}")
    else:
        print(f"[seed] an account already exists; not creating another administrator")

    login = client.post("/api/auth/login", json={"username": ADMIN, "password": admin_password})
    if login.status_code >= 400:
        print(
            "[seed] the stored administrator password does not match this home. "
            f"Delete {creds_file} and re-seed a fresh home, or reset the account from the UI."
        )
        return 1
    client.post("/api/audience/acknowledge", json={"accept": True})

    users = client.get("/api/auth/users")
    known = users.json() if users.status_code == 200 else []
    known = known if isinstance(known, list) else known.get("users", [])
    if not any(str(item.get("username")) == LEARNER for item in known):
        learner_password = existing.get(LEARNER) or password()
        created = client.post(
            "/api/auth/users",
            json={
                "username": LEARNER,
                "password": learner_password,
                "role": "user",
                "email": f"{LEARNER}@manual.local",
            },
        )
        if created.status_code >= 400:
            print(f"[seed] learner creation failed: {created.status_code} {created.text[:300]}")
            return 1
        existing[LEARNER] = learner_password
        print(f"[seed] created learner {LEARNER}")
    else:
        print(f"[seed] learner {LEARNER} already exists")

    existing[ADMIN] = admin_password
    home.mkdir(parents=True, exist_ok=True)
    creds_file.write_text(
        "# Lernfaro manual acceptance credentials (local only, never commit)\n"
        + "\n".join(f"{key}={value}" for key, value in sorted(existing.items()))
        + "\n",
        encoding="utf-8",
    )

    state = {
        "api": args.api,
        "home": str(home),
        "credentials_file": str(creds_file),
        "accounts": sorted(existing),
        "first_user_was_fresh": bool(first),
    }
    print(json.dumps(state, indent=2))
    print(f"[seed] credentials written to {creds_file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
