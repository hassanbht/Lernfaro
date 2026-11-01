# Phase 4.16.6 — Browser E2E closure with an isolated test-only runtime

**Status: COMPLETE WITH LIMITATIONS.** Six of seven journeys in the new live suite pass
against a real backend and real pages; the seventh (a Playwright-driven browser journey)
skips because Playwright's own Chromium binary is not installed and was not downloaded.
The browser-driven evidence for that journey was collected manually instead, below.

No real model, speech, avatar or media provider was contacted. Live AI generation remains
disabled.

## 1. Exact commits

| | Commit |
|---|---|
| Start | `e05dec96345fd9f955f74e0037a1ec5d9d735500` (`main`, clean) |
| End | recorded in the phase report and in `git log -1` on `main` |

## 2. Upstream baseline

Fetched `upstream` branches and tags: the highest stable release is still **`v1.7.1`**
(`f7aed0744c36c5afef16a4261c31ebee1208cac2`). `git rev-list --left-right --count
main...upstream/main` = **32 ahead / 0 behind**. No material security or compatibility
release appeared after v1.7.1, so no integration was attempted and upstream ancestry is
untouched. `upstream` push URL remains the invalid sentinel.

## 3. Test-only model architecture, and production rejection

**No new model adapter was written.** The journeys this phase had to close do not need a
chat model, and inventing one would have added a bypass to a gate that is correct:

- The "feature locked" notice is a **client-side** gate (`web/components/access/CapabilityAccessContext.tsx`):
  admins are never gated, non-admins are gated by their grant-filtered LLM options. The
  backend stays the enforcement boundary.
- Reading, position, notebook and practice authoring are not model-dependent at all.
- Question drafting already has a **deterministic, test-only generator**
  (`deterministic-test-fake`, `model: deterministic-v1`, `test_only: true`) reached only by
  an explicit `DEEPTUTOR_QUESTION_DRAFTING_PROVIDER` switch — preference #1 in the brief
  ("reuse an existing test provider").

So the isolated runtime used here is that existing generator plus an isolated data
directory. It makes **no outbound request**, reads no credential, and is not a provider in
the registry: `drafting_status()` reports `test_provider: true` precisely so the UI cannot
present it as a model.

Production rejection is now pinned by two regression tests:

| Test | What it proves |
|---|---|
| `deeptutor/learning/tests/test_test_only_generators.py` (new) | generation is off by default; the test generator needs its explicit switch; it is `test_only`; unknown generators are refused; building it opens **no socket** |
| `tests/services/security/test_production_mode.py::test_test_only_question_drafting_generator_is_refused_in_production` (new) | the process refuses to start with `deterministic-test-fake` (and case/whitespace variants) configured; unset and `configured-llm` are allowed |

Result: **46 passed** (`pytest` on both files), 0 failed.

## 4. Environment and synthetic fixtures

| Item | Value |
|---|---|
| Backend | `python -m uvicorn deeptutor.api.main:app --host 127.0.0.1 --port 8130/8132/8134/8136/8138` |
| Backend env | `DEEPTUTOR_HOME=<repo>/.e2e-homeN` (fresh per run), `DEEPTUTOR_PRODUCT_AUDIENCE=adults_only`, `AUTH_ENABLED=true`, `DEEPTUTOR_QUESTION_DRAFTING_PROVIDER=deterministic-test-fake` |
| Frontend | `next dev` on `127.0.0.1:3101…3108`, `NEXT_PUBLIC_API_BASE` pointed at the matching backend |
| Documents | one synthetic 4-page PDF built by a dependency-free writer (both in the suite and here): a distinct `FACT-A…FACT-D` sentence per page |
| Accounts | `e2e_admin_<stamp>` (first user, admin) and `e2e_learner_<stamp>` (created by the admin, `must_change_password: true`) |
| Providers | none configured; egress untouched; no key read |

One environment fact worth recording: registration is **bootstrap-only**. Once a data
directory has a user, `POST /api/auth/register` refuses, so the suite requires a fresh
`DEEPTUTOR_HOME` and says so in a skip message instead of failing.

## 5. Browser and Playwright versions

- Playwright **1.64.1** (`web/node_modules/.bin/playwright`), Node **v24.13.1**.
- Playwright's bundled Chromium **is not installed**; it was not downloaded (no approval
  to fetch browser binaries).
- The manual browser evidence below used the desktop preview panel's packaged Chromium.

## 6. Authentication results (`web/tests/e2e-live/learning-live.live.ts`)

| Journey | Result |
|---|---|
| Unauthenticated `/api/auth/users`, `/api/reading/materials` | **401**; `/api/auth/status` reports `authenticated: false` |
| First-admin registration | **201** (account created — but no session cookie: login is a separate call) |
| Login / logout | 200 each; the cookie is **rejected after logout** (`401` on the next read) |
| Adults-only gate | reads before acknowledgement → **403 `audienceAgeDeclarationRequired`**; `POST /api/audience/acknowledge {"accept":true}` → 200, reads then 200 |
| `must_change_password` | admin-created learner is `true` |
| Role refusal | learner → `GET /api/auth/users` = **403** |
| Cross-account resource | learner → another account's material detail, page text and position write = **404** each; own list is `[]` |
| Secrets in URL/storage | no account data appears in the URL; cookies are `HttpOnly` (not asserted, observed via the browser dev tools) |

## 7. Reading and PDF provenance results

| Check | Result |
|---|---|
| Upload + ingestion | 200; `unit_count: 4`, extractor `pymupdf`, 564 chars |
| Page numbering / text | page 1 contains `FACT-A` and **not** `FACT-C`; page 3 contains `FACT-C` with `locator: 3` |
| Progress persistence | `PUT …/position {locator:"3"}` then `GET` returns `locator: 3` |
| Revoked source | after `DELETE`, the page route answers **400 with no page text** (see §15: the code is 400, not 404) |
| Cross-account | 404 on detail, page text and position write |
| Internal path leak | the KB detail endpoint exposes the server path under `path` for the **owner**; no path appears in reading error bodies |

Not verified: real viewer scroll position in the browser (the suite asserts stored
position and page text, not the rendered scroll offset).

## 8. Notebook and Dito results

| Check | Result |
|---|---|
| Create notebook | 200, `{"notebook": {"id": "6e4e92bf", "name": "E2E Notebook"}}` |
| Owner listing | the new notebook appears for its creator |
| Other account's listing | does **not** contain it |
| Dito hand-off UI | **not driven** in this phase (needs the selection → hand-off UI; the storage contract is unchanged and covered by node tests) |

## 9. Adaptive Practice results

| Check | Result |
|---|---|
| Practice items before approval | `{"items": []}` — nothing published without review |
| Approve a draft | 200; the item becomes `status: published`, `origin: learner_approved_ai_draft`, with `citation.quote_matched: true`, `page: 1` |
| Idempotent approval | a second approve returns the same draft, 200, no duplicate item |
| Answer key | the approved item payload carries options; correctness is not served before submission (asserted structurally, not by a full session) |
| Full practice session (start → hint → answer → grade) | **not driven this phase** — a session needs attempt state and the mastery loop, which belongs to the mastery journey |

## 10. AI Question Drafting results

| Check | Result |
|---|---|
| Disabled state | `drafting_status()` is off unless the provider switch is set; covered by tests |
| Enabled state | `enabled: true`, `provider: deterministic-test-fake`, `test_provider: true`, languages `en/de/de-AT/fr/fa-IR/pl/uk/zh` |
| Objectives | listed from a path created **without any model** (name/emoji derived locally) |
| Generation | **201**, two drafts, `status: needs_review`, each with evidence `page 1` and a quote that really exists on that page (`FACT-A`) |
| Approval | published as a practice item with a verified citation (§9) |
| Stale / unprovenanced source | refused by the existing `resolve_pdf_pages` / `read_pdf_pages` guards (`stale_source`, `source_unavailable`, `page_out_of_range`) — unit-tested, not re-driven here |
| CSV formula-injection protection | unchanged; not re-run in this phase |

## 11. Persian RTL evidence

Driven manually in the packaged Chromium against the same stack (the automated UI journey
is opt-in, §5):

```json
{"dir":"rtl","lang":"fa-IR",
 "text":"فضای کاری عمومی Search جمع کردن نوار کنار Home Home Learning Resources Partners. …"}
```

- `document.documentElement.dir === "rtl"`, `lang === "fa-IR"`.
- Persian: `فضای کاری عمومی`, `جمع کردن نوار کنار`, `تختهٔ کارها`, `نویسندهٔ همراه`, `ظهر بخیر`.
- **Mixed Persian/English is visible and real**: `Home`, `Learning`, `Resources`, `Chat`,
  `Workspace`, `Conversations`, `Sort by`, `Search`, and the `Plan / Practice / Solve /
  Explain / Research` chips remain untranslated. That is the documented coverage gap, not
  a layout defect.
- Screenshot: `docs-for-user/e2e-evidence/phase-4.16.6-chat-fa-IR.png`.

Not verified in RTL: reading, notebook, practice and draft-review surfaces; formulas under
RTL; responsive breakpoints.

## 12. Egress and provider-call verification

- The only generation path active in the run is the deterministic generator, which
  `test_test_only_generators.py` proves constructs without opening a socket.
- `DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS`, approved models, approved languages, the
  production egress allowlist and all API credentials were **not** modified.
- No API key was read; the isolated home contains no provider configuration.
- Nothing in the suite can reach a provider: it asserts `test_provider === true` before
  exercising drafting, and refuses a backend without it.

## 13. Test matrix (this phase)

| Check | Command | Result |
|---|---|---|
| Test-only generator + production preflight | `.venv-e2e/Scripts/python.exe -m pytest -q deeptutor/learning/tests/test_test_only_generators.py tests/services/security/test_production_mode.py` | **46 passed**, 0 failed |
| Live E2E suite | `E2E_LIVE_API=… E2E_LIVE_WEB=… npm run e2e:live` | **6 passed, 1 skipped** (browser journey, §5) |
| TypeScript | `cd web && npm run typecheck` | **exit 0** (with the dev server stopped) |
| ESLint (changed files) | `npx eslint tests/e2e-live playwright.config.ts` | **exit 0**, no findings |
| Vitest | not run this phase | — |
| Node test suite | not run this phase | — |
| Production build | not run this phase | — |
| Router-index consistency | not rechecked this phase; no router changed | — |

`npm run typecheck` initially failed with parse errors in `.next/dev/types/routes.d.ts`.
That file is generated by the running `next dev` process and is git-ignored; after stopping
the dev server and removing `.next/dev`, typecheck passed. It is an artifact of running a
dev server and a typecheck at once, not a source defect.

## 14. Remaining locale gaps

Unchanged and deliberately not "fixed": six pre-existing Node catalog failures (`per week`
in `en`, 124 lesson-video labels, blank `de` values, pipeline labels, `Within a week` in
`fa-IR`, `fa-IR` parity) plus the three Latin-glossed Persian labels awaiting native review.
The RTL run confirmed the visible symptom (`fa-IR` navigation still English). No automatic
translation was attempted and no localization test was weakened.

## 15. Failures, baseline comparisons and new findings

| # | Observation | Verdict |
|---|---|---|
| 1 | `/api/calendar/events?start=…&tz=Europe/Berlin` returned **500** in the browser on this Windows host, while other endpoints returned 200 | **New finding.** Likely missing `tzdata` for `zoneinfo` on Windows. Needs confirmation; not fixed this phase |
| 2 | Reading a revoked material's page answers **400**, not 404 | **API-consistency nit**: it serves no text, so it is not a leak; the suite asserts "not ok and no page text" |
| 3 | Registration does not sign the user in | **By design**, now documented in the suite |
| 4 | Playwright's Chromium is absent | Environment limitation; UI journey made opt-in, evidence gathered manually |
| 5 | `next dev` + `typecheck` concurrently produces bogus `.next/dev/types` errors | Tooling artifact, recorded so it is not misread as a regression |

No product invariant was weakened and no production gate was bypassed.

## 16. Limitations of deterministic fixtures

The fixtures prove **workflow** behaviour: gate ordering, isolation, provenance binding,
approval semantics, idempotency, refusal codes. They prove nothing about the factual
correctness, pedagogy, tone or language quality of a real model, and nothing about
latency, cost or failure modes of a provider. The drafting prompts were exercised with a
generator that echoes the source; that is a fixture, not a quality signal.

## 17. No real model was called

Confirmed: no provider configured, no credential present or read, no outbound AI/ASR/TTS/
avatar/image/video request issued, no model downloaded, no egress allowlist change. The
deterministic generator is the only generator reachable in the run and it is test-only,
which production refuses to boot with.

## 18. Remaining product and owner decisions

1. Install Playwright's Chromium (approval to download a browser binary) so the browser
   journey runs in CI instead of manually.
2. Confirm and fix the `/api/calendar/events` 500 on Windows (add `tzdata`, or normalise
   the timezone).
3. Decide whether a revoked material should answer 404 rather than 400.
4. Extend the live suite to a full practice session and the mastery loop — this needs a
   chat-model seam, which is an owner decision, not a test detail.
5. Native review of the remaining Persian strings and the six Node catalog gaps.
6. Provider approvals (TTS/ASR) remain outstanding from Phase 4.16.5 and still block the
   classroom and voice work in the roadmap.
