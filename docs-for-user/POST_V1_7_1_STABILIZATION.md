# Post-v1.7.1 stabilization (2026-11-01)

## 1. Starting commit, baseline and upstream status

| Item | Value |
|---|---|
| SmartTutor starting commit | `79b5ce3a7` (worktree clean, equal to `origin/main`) |
| Recorded upstream baseline | `f7aed0744c36c5afef16a4261c31ebee1208cac2` — release `v1.7.1` |
| Upstream `main` tip after `git fetch upstream --tags --prune` | `f7aed0744` (identical to the tag) |
| Newer upstream release | None. `v1.7.1` is still the highest `v*` tag; `main` is 30 ahead / 0 behind |
| Integration branches | `integration/upstream-v1.7.1` (merged into `main`) |

No further upstream integration was started in this phase, as required. When a new
stable release appears it should get its own integration phase.

## 2. GitHub account-selection root cause

The chooser was **not** in this repository's configuration:

- `gh` (v2.101.0) reports `You are not logged into any GitHub hosts`, so GitHub CLI
  is not the credential source and cannot be switching accounts.
- The only credential helper is Git Credential Manager (`manager`), configured in
  the bundled Git installation (`…/freebuff-desktop/resources/git/etc/gitconfig`),
  not per-repository.
- `origin` had no username, so GCM presented every stored GitHub identity for
  `github.com` and asked which one to use for each push.

Root cause: an unqualified HTTPS remote plus multiple stored GitHub accounts. Git
had no way to know that this checkout belongs to `hassanbht`.

## 3. Credential helper and remote findings

- `credential.helper` = `manager` (system/bundled Git config only).
- `user.name`/`user.email` are set both globally (`hassanbehtooei` /
  `h.behtooei@koram.at`) and repository-locally (`hassanbht` / `hassan_bht@yahoo.com`).
  These are **commit authorship**, not authentication, and were left untouched.
- `remote.origin.url` was `https://github.com/hassanbht/SmartTutor.git` (no username).
- `remote.upstream.url` = `https://github.com/HKUDS/DeepTutor.git`, push URL
  `https://invalid.invalid/DO-NOT-PUSH.git`.

## 4. Local configuration changes

One repository-local change:

```
git remote set-url origin https://hassanbht@github.com/hassanbht/SmartTutor.git
```

No token, password or secret was added to any URL. No global Git setting, no
credential-helper configuration, and no stored Windows credential was changed or
deleted. `.git/config` is machine-local and is not committed.

## 5. Upstream push protection

Unchanged and verified after the edit:

```
upstream  https://github.com/HKUDS/DeepTutor.git (fetch)
upstream  https://invalid.invalid/DO-NOT-PUSH.git (push)
```

`git config --local --get remote.upstream.pushurl` still returns the protection URL,
so a push to upstream fails locally rather than reaching HKUDS.

## 6. Persian language-label gap and the exact fix

`web/tests/i18n-locale-semantics.test.ts` (upstream, new in v1.7.1) requires both
`language.persian` and `language.germanAustrian` in **every** shipped catalog, with
the Persian label distinguishable from the Austrian German one and matching
`/فارسی|pers|перс|波斯/i`. Only `de-AT` and `fa-IR` had them.

Added (values are the label in each catalog's own language, matching the existing
endonym convention):

| Catalog | `language.persian` | `language.germanAustrian` |
|---|---|---|
| `de` | Persisch | Deutsch (Österreich) |
| `en` | Persian | Austrian German |
| `fr` | Persan | Allemand autrichien |
| `ja` | ペルシア語 (Persian) | オーストリア・ドイツ語 |
| `pl` | Perski | Niemiecki austriacki |
| `pt` | Persa | Alemão austríaco |
| `tr` | Farsça (Persian) | Avusturya Almancası |
| `uk` | Перська | Австрійська німецька |
| `vi` | Tiếng Ba Tư (Persian) | Tiếng Đức (Áo) |
| `zh` | 波斯语 | 奥地利德语 |
| `de-AT` | Persisch (already present) | Deutsch (Österreich) (already present) |
| `fa-IR` | فارسی (already present) | آلمانی (اتریش) (already present) |

Three catalogs (`ja`, `tr`, `vi`) carry a Latin `(Persian)` gloss because their own
word for the language (`ペルシア語`, `Farsça`, `Tiếng Ba Tư`) does not contain any of
the tokens the test accepts. That is a translation-quality compromise, not a native
review; the owner may prefer to relax the test instead.

Also fixed while there, both unambiguous: `fa-IR` gained `language.japanese`,
`language.portuguese`, `language.turkish`, `language.vietnamese`; `de-AT` gained
`language.portuguese` and `language.turkish` (`Türkçe`, the endonym the other
catalogs use).

Nothing was removed; `fa` (response language) and `fa-IR` (interface locale) keep
their distinct meanings, and RTL behaviour is untouched.

An RTL defect found by the same run was fixed: `text-left` → `text-start` in
`components/chat/home/CreationDraftCard.tsx` and
`features/chat/messages/MessageThreadMarker.tsx`, which the direction test guards.

## 7. Python failure comparison (independent verification)

The same three test IDs were run twice: on current `main` and on the
pre-integration commit `fcc8e3731` checked out in a throwaway worktree
(`.tmp-baseline`, removed afterwards), same interpreter, same command.

| Test | On `79b5ce3a7` (current) | On `fcc8e3731` (pre-integration) | Classification |
|---|---|---|---|
| `deeptutor/learning/tests/test_assessment.py::test_old_submission_retry_cannot_overwrite_newer_answer` | failed | failed | Pre-existing |
| `tests/multi_user/test_kb_move.py::test_moved_llamaindex_retrieval_keeps_citations_and_images` | failed | failed | Pre-existing |
| `tests/multi_user/test_kb_move.py::test_moved_lightrag_search_opens_published_native_workspace` | failed | failed | Pre-existing |

Both runs reported `3 failed, 12 passed` (207.59 s on current, 208.69 s on the
baseline). Because the failures are identical before and after the v1.7.1 merge,
the integration did not cause them; they are recorded, not "fixed" by weakening
anything.

## 8. Browser end-to-end testing

**Not performed.** No application server was started in this phase, so no claim is
made about login/logout, session invalidation, workspace, reading, Notebook/Dito,
practice, drafting review or live RTL rendering in a browser. The scope of §6 of the
phase brief (auth, reading provenance, Dito hand-off, practice, drafting approval,
Persian RTL) therefore remains **unverified at the browser level** and is the single
largest open item of this phase.

What does exist as evidence instead: the production build compiles and prerenders
all 53 pages, 1298 of 1299 Vitest tests pass, 233 component/integration suites load
and render, and the locale/RTL guards that the browser pass would have checked are
covered by the direction and locale tests.

## 9. Test matrix (exact outcomes)

| Command | Result |
|---|---|
| `pytest` (3 comparison tests, current `main`) | 3 failed, 12 passed |
| `pytest` (same 3, at `fcc8e3731`) | 3 failed, 12 passed |
| `npm run typecheck` | exit 0 |
| `npm run lint` | exit 0 (0 errors) |
| `npm run build` | exit 0 — compiled, 53/53 static pages |
| `npx vitest run` (full) | **1 failed / 232 passed files, 1 failed / 1298 passed tests**, exit 1 |
| `npx vitest run tests/settings-unified-draft.spec.tsx` (re-run, isolated) | 24/24 passed, exit 0 |
| `npm run test:node` | exit 1 — 6 distinct failing tests (see §10) |

The single Vitest failure,
`tests/settings-unified-draft.spec.tsx > stages language and appearance without
changing browser preferences until Apply`, passes in isolation (28.6 s of a 94.9 s
single-file run) but exceeds the default timeout under full-suite load. It touches
settings staging, not locale data, and the change set contains no settings code, so
it is classified as a **load-sensitive flake**, not a regression. It should be given
an explicit timeout rather than being deleted.

Not run: the whole Python `tests/` tree (needs hours on this machine; the recorded
baseline covers it), Python 3.11 in Docker (no local image; pulling one was out of
scope), `packages/chat-engine` tests (not installed in this checkout).

## 10. Regressions found and fixes

- **Fixed:** missing Persian/Austrian labels (10 catalogs) — the phase's target gap.
- **Fixed:** `language.turkish`/`language.portuguese` gaps in `fa-IR`/`de-AT`.
- **Fixed:** two physical `text-left` utilities in RTL-guarded surfaces.
- **Found, not fixed (pre-existing content gaps, all six in `npm run test:node`):**
  1. `en` has no commerce entry for `per week` (and the related interval labels).
  2. `en` is missing 124 lesson-video labels.
  3. `de` has blank values in the lesson-video/pipeline sets.
  4. `en` is missing pipeline labels.
  5. `fa-IR` has no entry for `Within a week`.
  6. `fa-IR` is missing keys that `en` carries (the parity test walks every English
     key).

  These need translated copy authored in each catalog, which is a content task, not
  a merge decision. Key-set comparison confirms the v1.7.1 merge dropped nothing:
  every current catalog is a superset of both `f7aed0744` and `fcc8e3731`.

No test was deleted, skipped or weakened, and no lint/type suppression was added.

## 11. Remaining risks

1. Browser-level behaviour after v1.7.1 is unverified (§8).
2. Six catalog-content gaps keep `npm run test:node` red; they are pre-existing but
   they mask any *new* Node failure until they are filled.
3. The GCM chooser is solved for `origin` only through the explicit username. Any
   new repository cloned without a username will prompt again; a token or a
   repository-scoped credential would be needed to remove the prompt entirely.
4. `text-left` remains in surfaces outside the guarded list (settings, memory,
   co-writer); the direction test only covers the localized workspaces.
5. AI drafting per-account limits are still enforced **per process**. With more than
   one worker the effective limit multiplies; they are not globally enforced.

## 12. Deferred AI reliability work

Unchanged and still required before a multi-worker AI pilot: persistent request
reservations, distributed one-active-request locks, a global per-account
hourly/daily quota, retry-cost accounting, durable cancellation accounting, the
background draft-cleanup scheduler, and Reading Library drafting provenance.

Live AI generation remains disabled: no `configured-llm`, no approved provider,
model or language, no egress addition, no key read, no model call.

## 13. Owner actions

1. Decide on the three Latin-glossed Persian labels (or relax the regex).
2. Approve translation work for the six catalog gaps in §10 if `test:node` is to go
   green.
3. Schedule the browser end-to-end pass described in §8 — it is the remaining
   mandatory validation of this phase.
4. If the GCM prompt should never appear, use a repository-scoped credential; this
   phase deliberately did not touch the shared credential store.
