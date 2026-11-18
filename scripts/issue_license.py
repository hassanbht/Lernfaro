#!/usr/bin/env python3
"""Lernfaro license issuer — owner-controlled tooling (test-only keys).

Issues a signed Ed25519 license artifact for a customer organization. The
private signing key is read from an external protected file or secure
environment variable; it is never embedded here and never shipped to a
customer installation.

Usage:

    # Generate a fresh test key pair and write the public key to the trust store
    python scripts/issue_license.py --gen-key --kid test-key --out priv.pem

    # Issue a license (reads the private key from PRIV_KEY_FILE or --private-key)
    python scripts/issue_license.py \\
        --license-id ST-ORG-0001 \\
        --organization-id org-0001 --organization-name "Example Org" \\
        --installation-id <installation-id> \\
        --plan organization --max-users 100 \\
        --features course_factory,practice_draft,adaptive_learning,visual_tutor \\
        --expires-at 2027-11-08T00:00:00Z --grace-period-days 14 \\
        --kid test-key --private-key priv.pem \\
        --out license.json

The produced ``license.json`` is handed to the organization administrator,
who imports it through the Lernfaro License settings page. The application
verifies it using the trusted public key for ``test-key``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from deeptutor.license import crypto
from deeptutor.license.clock import utc_now
from deeptutor.license.models import (
    PRODUCT,
    SCHEMA_VERSION,
    Deployment,
    FEATURE_ENTITLEMENTS,
    build_claims,
    new_license_id,
)
from deeptutor.license.paths import installation_path

#: Private-key sources. The ``LERNFARO_*`` names are preferred; the
#: ``SMARTTUTOR_*`` names shipped with the pre-4.54 brand and remain supported so
#: existing owner tooling and credential files keep working unchanged. Renaming
#: an environment variable is a technical migration, not a rebrand.
PRIV_KEY_ENV = "LERNFARO_LICENSE_PRIVATE_KEY"
PRIV_KEY_FILE_ENV = "LERNFARO_LICENSE_PRIVATE_KEY_FILE"
PRIV_KEY_ENV_LEGACY = "SMARTTUTOR_LICENSE_PRIVATE_KEY"
PRIV_KEY_FILE_ENV_LEGACY = "SMARTTUTOR_LICENSE_PRIVATE_KEY_FILE"


def _parse_moment(value: str) -> datetime:
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = f"{text[:-1]}+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _load_private_key(private_key: str | None, private_key_file: str | None):
    pem: str | None = None
    if private_key:
        pem = private_key
    elif private_key_file:
        pem = Path(private_key_file).read_text(encoding="utf-8")
    else:
        pem = os.environ.get(PRIV_KEY_ENV) or os.environ.get(PRIV_KEY_ENV_LEGACY) or ""
        for env_name in (PRIV_KEY_FILE_ENV, PRIV_KEY_FILE_ENV_LEGACY):
            if not pem and env_name in os.environ:
                pem = Path(os.environ[env_name]).read_text(encoding="utf-8")
    if not pem:
        print(
            "No private key supplied. Use --private-key, --private-key-file, "
            f"${PRIV_KEY_ENV}, ${PRIV_KEY_FILE_ENV} (or the legacy "
            f"${PRIV_KEY_ENV_LEGACY}/${PRIV_KEY_FILE_ENV_LEGACY}).",
            file=sys.stderr,
        )
        sys.exit(2)
    return crypto.load_private_key_from_pem(pem)


def cmd_gen_key(args: argparse.Namespace) -> int:
    private_key, public_key = crypto.generate_test_keypair()
    priv_path = Path(args.out)
    priv_path.write_text(crypto.private_key_to_pem(private_key), encoding="utf-8")
    print(f"Wrote private key to {priv_path}")
    print(f"Key id: {args.kid}")
    print(
        "Register the matching public key in Lernfaro Settings > License > "
        "Trusted keys, or via add_trusted_key(), before verifying licenses."
    )
    print("Public key (PEM):")
    print(crypto.public_key_to_pem(public_key))
    return 0


def cmd_issue(args: argparse.Namespace) -> int:
    features = tuple(
        f.strip() for f in args.features.split(",") if f.strip()
    ) or tuple(FEATURE_ENTITLEMENTS)
    unknown = set(features) - set(FEATURE_ENTITLEMENTS)
    if unknown:
        print(f"Unknown feature entitlements: {sorted(unknown)}", file=sys.stderr)
        print(f"Allowed: {sorted(FEATURE_ENTITLEMENTS)}", file=sys.stderr)
        return 2

    issued_at = _parse_moment(args.issued_at) if args.issued_at else utc_now()
    not_before = _parse_moment(args.not_before) if args.not_before else None
    expires_at = _parse_moment(args.expires_at) if args.expires_at else None

    if expires_at is not None and expires_at <= issued_at:
        print("expires-at must be after issued-at", file=sys.stderr)
        return 2

    private_key = _load_private_key(args.private_key, args.private_key_file)

    claims = build_claims(
        license_id=args.license_id or new_license_id(),
        organization_id=args.organization_id,
        organization_name=args.organization_name,
        installation_id=args.installation_id,
        plan=args.plan,
        issued_at=issued_at,
        not_before=not_before,
        expires_at=expires_at,
        max_users=args.max_users,
        deployment=args.deployment,
        features=features,
        grace_period_days=args.grace_period_days,
        kid=args.kid,
    )
    artifact = crypto.sign_claims(claims, private_key, args.kid)

    out_path = Path(args.out)
    out_path.write_text(
        json.dumps(artifact, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"Wrote signed license to {out_path}")
    print(f"License id: {claims.license_id}")
    print(f"Organization: {claims.organization_name} ({claims.organization_id})")
    print(f"Plan: {claims.plan}  Deployment: {claims.deployment}")
    print(f"Features: {', '.join(claims.features)}")
    print(f"Seats: {claims.max_users}  Grace: {claims.grace_period_days} days")
    if claims.expires_at:
        print(f"Expires: {claims.expires_at.isoformat()}")
    print(f"Key id: {claims.kid}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    artifact = json.loads(Path(args.infile).read_text(encoding="utf-8"))
    try:
        claims = crypto.verify_artifact(artifact)
    except crypto.LicenseCryptoError as exc:
        print(f"INVALID: {exc}", file=sys.stderr)
        return 1
    print("VALID")
    print(f"License id: {claims.license_id}")
    print(f"Organization: {claims.organization_name} ({claims.organization_id})")
    print(f"Installation: {claims.installation_id}")
    print(f"Plan: {claims.plan}  Deployment: {claims.deployment}")
    print(f"Features: {', '.join(claims.features)}")
    print(f"Seats: {claims.max_users}  Grace: {claims.grace_period_days} days")
    print(f"Issued: {claims.issued_at.isoformat()}")
    if claims.not_before:
        print(f"Not before: {claims.not_before.isoformat()}")
    if claims.expires_at:
        print(f"Expires: {claims.expires_at.isoformat()}")
    print(f"Key id: {claims.kid}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="issue_license",
        description="Issue and verify Lernfaro license artifacts (owner tooling).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_key = sub.add_parser("gen-key", help="Generate a test Ed25519 key pair.")
    p_key.add_argument("--kid", required=True, help="Key identifier for the trust store.")
    p_key.add_argument("--out", required=True, help="Path to write the private key PEM.")
    p_key.set_defaults(func=cmd_gen_key)

    p_issue = sub.add_parser("issue", help="Issue a signed license artifact.")
    p_issue.add_argument("--license-id", default=None, help="License id (generated if omitted).")
    p_issue.add_argument("--organization-id", required=True)
    p_issue.add_argument("--organization-name", required=True)
    p_issue.add_argument("--installation-id", required=True)
    p_issue.add_argument("--plan", default="organization")
    p_issue.add_argument(
        "--deployment", choices=["self_hosted", "dedicated"], default="self_hosted"
    )
    p_issue.add_argument("--max-users", type=int, default=100)
    p_issue.add_argument(
        "--features",
        default=",".join(sorted(FEATURE_ENTITLEMENTS)),
        help="Comma-separated feature entitlements.",
    )
    p_issue.add_argument("--issued-at", default=None, help="ISO timestamp (default: now).")
    p_issue.add_argument("--not-before", default=None, help="ISO timestamp.")
    p_issue.add_argument("--expires-at", default=None, help="ISO timestamp.")
    p_issue.add_argument("--grace-period-days", type=int, default=14)
    p_issue.add_argument("--kid", required=True)
    p_issue.add_argument("--private-key", default=None, help="Private key PEM (or env).")
    p_issue.add_argument(
        "--private-key-file", default=None, help="Path to a private key PEM file."
    )
    p_issue.add_argument("--out", required=True, help="Path to write the license artifact JSON.")
    p_issue.set_defaults(func=cmd_issue)

    p_verify = sub.add_parser("verify", help="Verify a signed license artifact.")
    p_verify.add_argument("infile", help="Path to a license artifact JSON.")
    p_verify.set_defaults(func=cmd_verify)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
