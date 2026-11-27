# Phase 1J.3-C2 — Controlled product consolidation

This phase opened the consolidation workspace and settled feature ownership. It did
**not** port the gateway/accounting chain, and it does not claim to have done so.

## 1. C1 cleanup state, reconciled

The background removal loop from C1 was **dead**, not running: no `git.exe` remained
and its log stopped mid-directory (`removing …-Phase1E1`). Actual state on entry:

* 35 worktree registrations (not 37): `Phase1C` and `Phase1E` had been removed and
  the registration list no longer contained them.
* `Phase1E1` was interrupted during deletion and is still registered.
* Branches untouched (39), the J3C worktree clean at `6b0058c33`.
* 30 eligible historical worktrees remain, all previously verified clean and
  ancestor-of-J3C.

No competing deletion loop was started. Removals continue only one at a time, after
re-checking each directory's status, with `git worktree remove` and no `--force`.

## 2. Repository and backup verification

| | Value |
| --- | --- |
| Product HEAD (before, after) | `0f4e2629ef6a5600548ffdd2001b68661b965ee2` (unchanged) |
| Product branch / common dir | `product/phase-0.5-preserve-product-layer` / `.git` |
| Product working tree | 152 entries, all untracked, preserved |
| Upstream (J3C) HEAD | `e416c974b4bea2a0da451be46e33b79dbbcb6e73` (C1 audit commit on top of J3C `6b0058c33e5e…`) |
| Upstream bundle | `lernfaro-j3c-2026-11-25.bundle`, 274,330,106 B, 186 refs, `--all` |
| Product bundle (new) | `lernfaro-product-2026-11-27.bundle`, 320,168,227 B, 168 refs, `git bundle verify` = "records a complete history" |

Bundles exclude untracked/ignored data. The Product checkout's 152 untracked entries
(`.tmp-*`, `.cloud-attachments/`, local settings) are the Product-local data that no
bundle covers; they were inventoried and left in place, and the integration worktree
does not touch that folder.

## 3. Integration workspace

`D:\AI\integration\lernfaro` — one temporary worktree owned by the Product repository,
branch `product/lernfaro-consolidated-j3c`, based on the verified Product HEAD, clean.
No permanent phase directory was created under `D:\Project`.

## 4. Feature ownership

`docs-for-dev/LERNFARO_FEATURE_RECONCILIATION_MATRIX.md` records all 17 features with
implementation, evidence, preferred base, adaptation, risk and open decisions. The
short form:

* **Product wins** branding, auth, localization, course factory, practice authoring,
  adaptive learning, guided practice/visual tutor, mastery, license/setup wizard, and
  the provider resolver.
* **Upstream wins** gateway configuration/get-tok, runtime deadline and Agent Loop
  safety, reservations, reporting, reconciliation, and the usage dashboards (rebuilt
  in the Product UI shell).
* Upstream security fixes (request policy, provider-error classification) are carried
  even where the Product implementation stays.

## 5. Slices A–G

| Slice | Status |
| --- | --- |
| A — gateway foundation + get-tok | **NOT STARTED** |
| B — runtime safety / Agent Loop | **NOT STARTED** |
| C — reservation ledger | **NOT STARTED** |
| D — usage reporting | **NOT STARTED** |
| E — reconciliation | **NOT STARTED** |
| F — native dashboards | **NOT STARTED** |
| G — learning compatibility regression | **NOT STARTED** |

Source-verified dependency finding that shapes the order: `reconciliation.py` imports
only `usage_reporting`, which imports `reservations`; the accounting chain is additive
and depends only on authenticated identity plus the settings store. Slices A–B are the
blocking pair because the Product repository has **no** organization gateway and no
gateway-aware provider resolution, so they must be adapted to Product's resolver and
agent loop before C–E can be mounted meaningfully.

## 6. J3C acceptance gaps (inherited, still open)

E5 denial receipts — not done. Playwright dashboards — not tested. OpenAPI drift —
pre-existing on the untouched J3B parent, unfixed. `test_a13` — `recover_stale` clamps a
negative `older_than_seconds` to zero, so the test's future-cutoff intent is not
implemented; `test_a4` is a cross-process load flake. None was masked by editing an
assertion.

## 7. Verdict

| Gate | Verdict |
| --- | --- |
| A — histories and local data preserved | PASS |
| B — ownership decisions supported by source and tests | PASS |
| C — gateway/accounting/reporting/dashboard in consolidated branch | **BLOCKED** |
| D — Product features preserved | PASS (Product tree untouched) |
| E — get-tok from consolidated Product | **NOT_TESTED** |
| F — E5 | **NOT DONE** |
| G — Playwright | **NOT_TESTED** |
| H — OpenAPI and regressions | **PARTIAL** (baseline drift scoped) |
| I — original checkout updated or blocker documented | **BLOCKED**, blocker documented |
| J — worktrees removed only where verified | **PARTIAL** (2 removed this phase, 30 pending) |

**NO-GO for Phase 1J.3-D.** The consolidated branch contains no gateway code yet.
