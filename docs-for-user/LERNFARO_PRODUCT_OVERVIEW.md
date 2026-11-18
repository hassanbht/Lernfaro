# Lernfaro — Product Overview

**Product:** Lernfaro
**Description:** AI-Powered Personalized Learning Platform
**Tagline (provisional marketing copy, not an identifier):** Lernen. Verstehen. Weiterkommen.
**Phase:** 4.54 — Brand migration and owner acceptance preparation
**Date:** 2026-11-11

> **Brand transition note.** This product was previously branded SmartTutor.
> It is now branded **Lernfaro**. The internal `deeptutor` namespace, the
> Python package, storage paths, environment variables and the signed license
> product identifier are unchanged; see
> `docs-for-user/PHASE_4_54_LERNFARO_BRAND_MIGRATION_REPORT.md`.

---

## What Lernfaro is

Lernfaro is an independently branded educational software product derived from
HKUDS/DeepTutor. It is an agent-native learning companion: an administrator
loads source material, the platform builds courses and practice from those
sources, and learners work through guided practice, adaptive review and a
visual tutor.

Lernfaro is **not affiliated with or endorsed by HKUDS or The University of Hong
Kong**. Portions of the underlying software are licensed under the Apache
License 2.0; the required notices ship in `LICENSE` and
`THIRD_PARTY_NOTICES.md`.

## Capabilities available in this release

| Area | What it does |
|------|--------------|
| Chat and tutoring | Unknown-source answers, plus source-grounded answers with citations |
| Course Factory | Outline generation, lesson generation, review and publication from source documents |
| Practice authoring | Practice item drafting, review and approval |
| Practice and grading | Learner practice attempts with server-side grading |
| Adaptive Learning | Recommendations and spaced review from recorded mastery |
| Visual Tutor | Concept maps, process flows and comparison matrices rendered from the learner's objective |
| Knowledge bases | Document ingestion and retrieval used as course/practice evidence |
| Memory, notebooks, search | Workspace tools available inside a turn |
| Multi-user accounts | Administrator, learner and partner accounts with per-user workspaces |
| Licensing | Signed, installation-bound licenses with seat and feature entitlements |

Capabilities that are **not** part of this product: avatars, talking heads,
voice or speech tutoring, video tutoring, interactive classrooms and shared
multi-tenant SaaS.

## Deployment modes

| Mode | Description |
|------|-------------|
| `production_self_hosted` | The customer organization runs Lernfaro on its own infrastructure |
| `production_dedicated` | Lernfaro-managed dedicated installation for one customer organization |

One installation serves one customer organization. Shared multi-tenant SaaS is
out of scope.

## Commercial model

- Lernfaro licenses the software: a signed license grants seats and feature
  entitlements for a fixed installation.
- The customer organization **owns its AI provider credentials and pays its own
  inference costs**. Lernfaro never supplies AI inference and never sees or
  stores a customer's provider API key in a license.
- Provider and model selection is Lernfaro's native configuration from upstream
  DeepTutor (`data/user/settings/model_catalog.json`), managed by the customer
  administrator.

## Identity and configuration

| Surface | Value |
|---------|-------|
| Customer-facing product name | Lernfaro |
| Centralized identity source | `web/lib/productIdentity.ts` |
| Internal Python package | `deeptutor` (unchanged) |
| Runtime home | `DEEPTUTOR_HOME` (unchanged) |
| Signed license product identifier | `SmartTutor` (frozen for compatibility) |

The product identity is set by the deployment. Organization administrators
cannot change the global brand.

## Legal status

Trademark and domain clearance for the name Lernfaro is **NOT VERIFIED**.
See `docs-for-user/LERNFARO_RELEASE_READINESS_CHECKLIST.md` and the Phase 4.54
report. Public commercial launch is blocked until professional Austrian/EU
trademark similarity clearance is complete.

## Related documents

- `LERNFARO_INSTALLATION_GUIDE.md`
- `LERNFARO_FIRST_RUN_SETUP_GUIDE.md`
- `LERNFARO_LICENSE_ACTIVATION_GUIDE.md`
- `LERNFARO_PROVIDER_MODEL_CONFIGURATION_GUIDE.md`
- `LERNFARO_OWNER_ACCEPTANCE_PACK.md`
