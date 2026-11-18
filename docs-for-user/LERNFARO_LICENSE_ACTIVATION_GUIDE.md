# Lernfaro — License Activation Guide

**Product:** Lernfaro
**Where:** Settings > License
**Phase:** 4.54
**Date:** 2026-11-11

> **Brand transition note.** Previously branded SmartTutor. Licenses issued
> before the rebrand remain valid: the signed `product` claim is frozen at
> `SmartTutor` and is independent of the display brand. Do not reissue a working
> license just because the product is now called Lernfaro.

---

## 1. How licensing works

- A license is an Ed25519-signed JSON artifact.
- It binds one customer organization to one installation identifier.
- It grants a plan, an expiry, a seat ceiling, feature entitlements and a grace
  period.
- Lernfaro verifies licenses with trusted **public** keys only. Private signing
  keys never enter a customer installation.
- Licenses never contain provider credentials or AI billing data.

## 2. Find this installation's identifier

Settings > License shows the installation identifier. It is persisted in
`data/system/license/installation.json` and survives restores of the same
`data/` tree.

Send this identifier to your license issuer. A license bound to a different
identifier cannot be activated.

## 3. Import a license

1. Open Settings > License.
2. Paste the signed artifact JSON into the import field.
3. Submit.

The artifact is verified **before** anything is stored:

- signature and algorithm (`EdDSA`) must verify against a trusted `kid`,
- the schema version and claim set must be valid,
- the installation identifier must match.

An invalid artifact never replaces a valid active license.

## 4. License statuses

| Status | Meaning | Licensed generation |
|--------|---------|---------------------|
| `unlicensed` | No license installed | Blocked when enforcement is on |
| `valid` | Inside the signed validity window | Allowed for entitled features |
| `not_yet_valid` | Before `not_before` | Blocked |
| `expired_grace_period` | Expired, inside the signed grace window | Allowed |
| `expired_read_only` | Expired beyond grace | Blocked; data preserved and readable |
| `invalid_signature` | Signature/key/algorithm failure | Blocked |
| `installation_mismatch` | Bound to another installation | Blocked |
| `seat_limit_reached` | Enabled accounts at the ceiling | Blocked until a seat frees |
| `unsupported_license_version` | Unknown schema or algorithm | Blocked |

## 5. Seats

Every enabled human account (administrators included) consumes a seat. Account
creation is refused when the ceiling is reached; disabling an account frees a
seat, and re-enabling it consumes one again. If no license ceiling is active,
account creation is unlimited, preserving pre-licensing behavior.

## 6. Feature entitlements

Entitlement identifiers in this release:

- `course_factory`
- `practice_draft`
- `adaptive_learning`
- `visual_tutor`

With enforcement `enforced`, generation additionally requires the organization
administrator to have generation enabled, a capable provider, and no emergency
kill switch.

## 7. Renewal and replacement

- Paste the new artifact into Settings > License (renewal uses the same
  verification path as activation).
- A valid replacement is persisted atomically; an invalid one leaves the current
  license untouched.
- Key rotation is supported through trusted-key registration by the operator;
  old licenses keep verifying as long as their `kid` remains trusted.

## 8. Enforcement modes

| Mode | Behavior |
|------|----------|
| `permissive` | License not required for generation; existing provider rules apply |
| `enforced` | Valid license + feature entitlement required for generation |

Production profiles default to `enforced`. An organization administrator cannot
downgrade a production installation to `permissive`.

## 9. Issuing licenses (owner only)

The issuer tooling is `scripts/issue_license.py`:

```bash
# Generate a test-only key pair and print the public key
python scripts/issue_license.py gen-key --kid test-key --out priv.pem

# Issue a license bound to an installation
python scripts/issue_license.py issue \
  --organization-id org-0001 --organization-name "Example Org" \
  --installation-id <installation-id> \
  --plan organization --max-users 50 \
  --features course_factory,practice_draft,adaptive_learning,visual_tutor \
  --expires-at 2027-11-08T00:00:00Z --grace-period-days 14 \
  --kid test-key --private-key priv.pem \
  --out license.json

# Verify without installing
python scripts/issue_license.py verify license.json
```

The private key comes from `--private-key`, `--private-key-file`,
`LERNFARO_LICENSE_PRIVATE_KEY`, or `LERNFARO_LICENSE_PRIVATE_KEY_FILE`. The
pre-4.54 `SMARTTUTOR_*` variable names are still read as a fallback.

**Never** use test key pairs for customer production licenses. No production
signing keys were created in this phase.

## 10. Troubleshooting

| Symptom | Cause |
|---------|-------|
| "The license was issued for a different installation" | Request a license for the identifier shown in Settings > License |
| Status `invalid_signature` | Artifact altered, or its `kid` is not in the trusted key store |
| Status `seat_limit_reached` | Disable an account or renew with more seats |
| Generation still refused with a valid license | Check provider capability, admin generation switch and the emergency kill switch |
