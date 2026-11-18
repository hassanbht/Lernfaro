# Lernfaro — Dedicated Deployment Guide

**Product:** Lernfaro
**Deployment profile:** `production_dedicated`
**Phase:** 4.54
**Date:** 2026-11-11

> **Brand transition note.** Previously branded SmartTutor. This guide replaces
> the previous "SmartTutor-managed dedicated" label; the profile identifier
> `production_dedicated` is unchanged.

A dedicated installation is a separate Lernfaro instance operated for exactly
one customer organization. It is not shared multi-tenant SaaS: no organization
entity, routing or data sharing exists between customers.

---

## 1. Profile behavior

| Property | Value |
|----------|-------|
| Profile id | `production_dedicated` |
| Display label | Lernfaro-managed dedicated |
| Default license enforcement | `enforced` |
| Commercial | Yes |

Enforcement, seat ceilings and feature entitlements behave exactly as in the
self-hosted profile. The difference is operational ownership, not software
behavior.

## 2. Provisioning sequence

1. Provision one host (or one container) per customer organization.
2. Set a dedicated `DEEPTUTOR_HOME` for that organization. Never share a
   runtime home between organizations.
3. Install the release and start the application.
4. Create the first administrator with the one-time bootstrap token shown at
   first startup.
5. Select `production_dedicated` during first-run provisioning.
6. Issue a license bound to that installation's identifier and activate it.
7. Configure the organization's AI provider; the organization supplies its own
   credentials.
8. Provision learners within the licensed seat ceiling.
9. Hand over credentials and the operational runbook to the organization.

## 3. Isolation rules

| Rule | Reason |
|------|--------|
| One `data/` tree per organization | Accounts, license, settings and learning records are installation-scoped |
| One license per installation | Licenses bind to the installation identifier |
| No shared provider credentials between organizations | Each organization owns and pays for its own inference |
| No shared administrator accounts | Seat accounting counts every enabled account |

## 4. License binding and moves

A license is bound to the installation identifier stored in
`data/system/license/installation.json`.

- Restoring the same `data/` tree on a new host preserves the identifier and the
  license keeps validating.
- Creating a fresh installation produces a new identifier; the existing license
  then reports `installation_mismatch` and must be reissued for the new
  identifier.

Never edit `installation.json` by hand to force a match.

## 5. Per-customer operations

- Back up that organization's `data/` tree on the agreed schedule.
- Apply release upgrades per organization; upgrades never migrate data between
  organizations.
- Rotate trusted license public keys only through the documented operator flow.

## 6. Verification checklist for handover

- [ ] Browser title and header show **Lernfaro**.
- [ ] Settings > Setup: all provisioning steps complete.
- [ ] Settings > License: status `valid`, expected seats and entitlements.
- [ ] Provider configured and connectivity test passes.
- [ ] A learner account exists inside the seat ceiling.
- [ ] Backup archive created and restored into an isolated target.
- [ ] Organization informed that it owns provider credentials and inference
      costs.

## 7. Out of scope

- Shared multi-tenant SaaS.
- Server procurement (no server has been purchased for this phase).
- Ubuntu 24.04 / hosted CI validation (NOT VERIFIED for this phase).
