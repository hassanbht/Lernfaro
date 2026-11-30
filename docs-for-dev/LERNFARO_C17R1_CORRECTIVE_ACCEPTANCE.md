# Phase 1J.3-C17-R1 — Corrective acceptance

C17 closed with seven open items. This phase re-opened the Product's development
data home, audited what the unsafe test run changed, put a fail-closed isolation
guard in front of every suite, and then exercised the journeys C17 only rendered.
Nothing was pushed; nothing was deployed; no paid provider, licence, quota or
Sub2API setting was touched.

Repository: `D:\Project\DeepTutor-Product`, branch
`product/phase-0.5-preserve-product-layer`.

| | SHA |
| --- | --- |
| Starting commit (C17 final) | `0f2887741b2953a2010475bed0acae5db7e650cd` |
| C17 source commit (security patches) | `aeae180214595aa09d2afc5b70ce4c59f551500d` — reachable, ancestor of HEAD |
| C17-R1 corrective commit | `de3d3638cd6b51946a50033646d7399cbb27a97f` (local only, not pushed) |
| C17-R1 documentation commit | the commit that records this line, one ahead of the corrective commit; it changes no source, only this SHA |

Evidence root: `D:\AI\release-validation\c17r1\evidence`, isolated homes under
`D:\AI\release-validation\c17r1\home`.

---

## §1 Gate summary

| Gate | Result | Basis |
| --- | --- | --- |
| A — Product repository preserved | **PASS** | branch and ancestry verified; tracked tree clean before edits; no reset, no new worktree, no push |
| B — no further writes into the Product data home | **PASS** | guard refuses before pytest starts (exit 4, 4 refusal cases + 10 guard tests); all four Product DB hashes identical before and after the whole isolated rerun |
| C — C17 data changes inventoried and reconciled | **PARTIAL** | courses fully reconciled (125→121, exact ids); chat history and the usage ledger were **replaced**, not merely touched, and are **not restored** — see `LERNFARO_C17R1_DATA_ISOLATION_AUDIT.md` |
| D — admin users page responsive | **PASS** | fix in `web/app/(admin)/admin/users/page.tsx`; 15/15 browser checks at 375/402/768/1280; 2/2 live Playwright regression; screenshots inspected |
| E — Persian AI Usage strings localized | **PASS** | fa-IR bundle corrected + 6 status keys added; i18n parity exit 0; live RTL check sees Persian values, not English tokens |
| F — blocked 21-test AI Usage suite runs | **PASS** | **21 passed** (1.3 m), exit 0, real backend 8420 + real `next start` 3420, isolated home, no mocked Product API |
| G — Adaptive Learning real attempt lifecycle | **PASS** | attempt script **21/21**, post-restart verify **6/6**; mastery assertions follow the product's own reported deltas |
| H — Guided Practice / Visual Tutor real interactions | **PARTIAL** | 13/13 journey checks (grounded guided turn, local visual rendering, cross-user denial); invalid provider output and timeout/cancellation were **not** driven |
| I — eleven multi-user failures classified | **PASS** | 9 = fixture/home configuration (pass in an isolated unlicensed home), 2 = Windows long-path environmental; no authorization regression, no product defect, no licence limit raised |
| J — both security patches retain coverage | **PASS** | isolated run of `tests/core/test_agentic_chat_wire_messages.py` + `tests/services/storage/test_attachment_store_atomic_writes.py` → **6 passed** |
| K — no paid calls / quota / licence / Sub2API / public GitHub | **PASS** | deterministic fake upstream only; no credential, licence or quota change; no push |

---

## §2 The seven C17 items, closed one by one

### 2.1 Data isolation incident (C17 item 1) — audited, not papered over

The audit (`LERNFARO_C17R1_DATA_ISOLATION_AUDIT.md`) reproduces the C15 backup as
the pre-incident state (byte-identical to the C17-R1 snapshot) and finds the
disclosure **understated** the damage:

- four test courses: confirmed and fully reconciled (125 → 121, exactly the four
  recorded ids, every remaining course pre-existed);
- `chat_history.db`: 110 sessions, 215 messages, 110 turns, 110 submissions and
  1,576 turn events are gone; the live file is a freshly initialised 52-page
  database (0 rows, `freelist_count` 0), i.e. replaced, not emptied by `DELETE`;
- `usage.sqlite3`: the 174 November `llm_calls` and 3 reservations are gone, and
  the file now holds 50 calls dated **2026-10-25…29** with **zero id overlap** —
  a different, older ledger;
- `mastery.sqlite3`: the five old paths are absent; the 17 live paths belong to
  post-replacement sessions.

Attribution: the two destructive writes are timestamped 17:42:06Z and 17:44:11Z,
inside the C17 learning-suite run that finished at 17:44Z, and *before* the
disclosed 17:56Z multi-user run. The exact writer is **not** proven and is
reported as unresolved; no test module that deletes a resolved home database was
found. Nothing was restored.

Proposed correction (not applied, needs authorization): an insert-only restore of
the 110 sessions / 215 messages / turn rows from the verified snapshot — safe
because every target table is empty, so it cannot overwrite — plus a decision for
the ledger (restore the November rows and quarantine the October rows, rather than
concatenating two installations). The audit verifies that precondition now; it
must be re-verified immediately before any execution.

### 2.2 Admin users overflow (C17 item 2) — fixed

`web/app/(admin)/admin/users/page.tsx`:

- the page root is `h-screen overflow-y-auto overflow-x-hidden`, so the document
  cannot be panned sideways;
- the table sits in an `overflow-x-auto` region with `min-w-[42rem]`, so it is the
  table that scrolls on a phone, not the page;
- the header row is `flex flex-col gap-3 sm:flex-row sm:items-start
  sm:justify-between sm:gap-4`, and the action group is
  `flex flex-wrap items-center gap-2 sm:shrink-0` — title, actions and role
  controls stack instead of pushing the layout.

No column, role, status, seat information or action was removed; nothing was
hidden behind a `hidden sm:table-cell`.

Measured (`c17r1\evidence\ui-checks.json`, 15/15):

| Width | Document horizontal scroll | Table region | Columns |
| --- | --- | --- | --- |
| 375 px | 0 px | scrolls inside (672 vs 375) | Username, Role, Joined, Actions |
| 402 px | 0 px (C17: 169 px of overflow) | scrolls inside | 4 |
| 768 px | 0 px | fits | 4 |
| 1280 px | 0 px | fits | 4 |

Screenshots `admin-users-375.png` and `admin-users-402.png` were inspected: the
header stacks, the action buttons wrap, and the page itself is contained.
Regression: `web/tests/e2e-live/admin-ui.live.ts` (in-repo, opt-in) asserts the
same by actually calling `window.scrollTo(600, 0)` — `scrollWidth` alone would
have passed on a clipped descendant — plus column count, the *Add user* control
and internal table scrolling. **2 passed**.

### 2.3 Persian AI Usage strings (C17 item 3) — fixed at the source

The English text was a missing key, not a layout defect. Corrected in the
authoritative bundles, never in a component:

- `web/locales/fa-IR/app.json`: `Overview` → `نمای کلی`, `completed` →
  `تکمیل‌شده`, `Capability` → `قابلیت`;
- the same file gained the status values the ledger can print: `failed`,
  `ambiguous`, `cancelled`, `timed out`, `released undispatched`,
  `not attempted`;
- `web/locales/{de,de-AT,en,zh}/app.json` received the same keys through
  `web/scripts/add-ai-usage-strings.mjs` (now maps en/de/fa-IR/zh/de-AT and
  repairs English placeholders instead of leaving them); German, Austrian German,
  English and Chinese strings are preserved, not machine-replaced.

Checks: `npm run i18n:parity` **exit 0** (`OK`; zh 94.0 %, vi 82.9 % informational);
`npm run build` exit 0; the live Persian test asserts `dir="rtl"`, a Persian tab
label, Persian status values in the *status distribution* card, **no** English
status token, and Latin model identifiers retained (provider contracts are not
copy). The dashboard's long explanatory footnotes are still English — a separate,
pre-existing translation backlog item, not a status label, and not claimed fixed.

### 2.4 Adaptive Learning real lifecycle (C17 item 4) — driven

`c17r1\learner\journey_learner.py` against backend 8421 with
`DEEPTUTOR_HOME=c17r1\home\learner`, learner A authenticated through the API:
**21/21 checks** (`learner-attempt.json`).

| Step | Check | Observed |
| --- | --- | --- |
| Auth + assignment | L0–L2 | admin authors the question; learner is offered `course_22447a540b67443e / m0_kp0 "Light reaction"` |
| Attempt start | L3–L4 | session `95db91d8…`, `status: awaiting_answer` |
| Contract | L5 | answer key absent from the learner payload |
| Hint | L6 | 1 of 2 hints revealed |
| Wrong answer | L7–L9 | graded incorrect, truth revealed, **no mastery claimed** |
| Scheduling / idempotency | L10–L11 | review scheduled; re-posting the same grade changes nothing |
| Adaptive next | L12 | a next objective is returned by the product, not invented by the test |
| Correct answer | L13–L15 | second session, graded correct, mastery advanced **exactly as the response reported** (no formula asserted) |
| Persistence | L16 | session readable after the turn |
| Cross-user denial | L17–L20 | learner B login OK, `404` on A's session, cannot answer it |

Restart: backend stopped and started again; `journey_learner.py verify` **6/6**
(`learner-verify.json`): session, attempt and grade retained, learner B still
denied.

Limitation recorded instead of fabricated: this build does not expose course
sharing to a second adult, so the denial checks use learner B against a course
owned by the admin session, not a second owner of the same course.

### 2.5 Guided Practice and Visual Tutor (C17 item 5) — driven, with two gaps named

`c17r1\learner\journey_tutor.py` → **13/13** (`tutor-journey.json`):

- published course/revision/lesson `l_m1`, context resolved with the seeded
  `photosynthesis.pdf` source (`T3`, `T4`);
- a guided turn is answered (`T5`) and grounded — no source scope is claimed when
  none exists (`T6`);
- the visual explanation is produced by **local rendering** (`T7`, `T8`), so this
  is not a billable media-generation claim;
- guided practice starts from a rendered element (`T9`);
- learner B cannot build the context (`T11`, `404`) while the overview stays
  readable (`T12`); no mastery change is triggered by either path.

Not exercised, and therefore not claimed: an invalid provider output and a
timeout/cancellation during a tutor turn. The gateway path supports a
deterministic fake upstream, so these are implementable; they are listed as the
smallest remaining E2E gap rather than marked PASS.

### 2.6 The 21-test AI Usage suite (C17 item 6) — unblocked

Root cause of the block was two fixture assumptions, not the product: the harness
expected `D:\AI\gateway-r8\state.json`, and the Next frontend proxies same-origin
through a runtime-resolved backend, so `next start` needs
`NEXT_PUBLIC_API_BASE=http://127.0.0.1:8420` in its own environment (without it
`/api/auth/login` returned 500 and the page said "Request failed").

`tests/e2e_fixtures/ai_usage_fixture.py` now reads the gateway from
`E2E_GATEWAY_BASE_URL` + `E2E_GATEWAY_KEY` or `E2E_GATEWAY_STATE_FILE`, and the
run is configured entirely by environment (`E2E_LIVE_API`, `E2E_LIVE_WEB`,
`E2E_TEST_ROOT`, `DEEPTUTOR_HOME`, `E2E_GATEWAY_STATE_FILE`). No secret is
committed and none was printed.

Result: **21 passed, 0 failed, 0 skipped** in 1.3 min, exit 0
(`evidence/ai-usage-suite.log`), against the real backend and the real frontend
with an isolated home. The 21 behavioural assertions are unchanged: learner vs
administrator usage, confirmed vs estimated, reserved/held never shown as
consumption, period filters, pagination, reconciliation idempotency, embedding and
media units kept out of token totals, shadow policy audit-only, sanitized backend
failure, and fa-IR/zh localisation.

### 2.7 Eleven multi-user failures (C17 item 7) — classified

Isolated rerun: **181 passed, 2 failed** in 93.7 s
(`evidence/multi-user-classify.log`).

| Test | Expected | Observed (isolated) | Cause | Disposition |
| --- | --- | --- | --- | --- |
| `test_account_presets.py::test_auth_status_derives_learner_from_an_active_policy[standard]` | learner derived from active policy | passes | fixture/home configuration (earlier run inherited the licensed product home) | PASS |
| `…[custom]` | same for a custom preset | passes | same | PASS |
| `test_account_presets.py::test_assigning_a_material_copies_the_admin_material_once` | one copy, owned by the learner | passes | same | PASS |
| `test_audience.py::test_a_single_user_install_is_gated_by_its_own_acceptance` | single-user install gated | passes | same | PASS |
| `test_audience.py::test_an_undeclared_audience_asks_nothing_of_a_single_user_install` | nothing asked before declaration | passes | same | PASS |
| `test_learning_surface_map.py::test_put_restrictions_flips_standard_preset_to_learner` | restriction flips the preset | passes | same | PASS |
| `test_owner_path_service.py::test_no_active_scope_falls_back_to_the_current_path_service` | falls back to the current path service | passes | same | PASS |
| `test_owner_path_service.py::test_copilot_partner_uses_owner_secret_not_workspace` | owner secret, never the workspace | passes | same | PASS |
| `test_partner_access.py::test_admin_partner_summary_is_identity_only` | summary carries no content | passes | same | PASS |
| `test_kb_move.py::test_moved_llamaindex_retrieval_keeps_citations_and_images` | move keeps citations and images | `FileNotFoundError [WinError 3]` in `shutil.copy2` | environment: path exceeds `MAX_PATH`, `LongPathsEnabled=0` | BLOCKED (environmental) |
| `test_kb_move.py::test_moved_lightrag_search_opens_published_native_workspace` | moved KB opens published workspace | `FileNotFoundError [WinError 3]` on `mkdir` | same | BLOCKED (environmental) |

No licence seat limit was raised, no authorization rule was weakened, and no test
was skipped. The two remaining failures also fail on the untouched baseline, so
they are not C17 or C17-R1 regressions; enabling Windows long paths (or moving
`TEMP` to a short root) is the corrective, and it is an environment change, not a
product change.

### 2.8 The two security patches (C17 item 8) — re-verified

Isolated run of the two patch-specific files → **6 passed**:

- replay-state sanitization (`tests/core/test_agentic_chat_wire_messages.py`):
  private intermediate state is projected out of the provider payload while
  trusted internal state is preserved, for streaming and non-streaming paths, and
  the SDK wrapper/test doubles stay compatible;
- atomic attachment staging
  (`tests/services/storage/test_attachment_store_atomic_writes.py`): unique
  staging files, no partial attachment visible as complete, Windows-safe rename
  retry, cleanup touching only its own staging file, and the existing read APIs
  still work.

No shared SDK behaviour was altered beyond the adopted correction.

---

## §3 Backend and browser results

All backend runs used `scripts/run_isolated_tests.py` with
`DEEPTUTOR_TEST_ROOT=D:/AI/release-validation/c17r1/home`; every run reported its
own home in the log header.

| Suite | Command target | Result |
| --- | --- | --- |
| Home-isolation guard | `tests/test_home_isolation_guard.py` | **10 passed** |
| Multi-user | `tests/multi_user` | **181 passed, 2 failed** (both environmental) |
| Learning domain + provider SDK/ledger + usage/practice API (one run) | `deeptutor/learning/tests`, `tests/services/llm`, `tests/api/test_ai_usage_api.py`, `tests/api/test_practice.py` | **2428 passed, 13 failed, 21 errors** — every non-passing test is environmental, classified below |
| Security patches | `tests/core/test_agentic_chat_wire_messages.py`, `tests/services/storage/test_attachment_store_atomic_writes.py` | **6 passed** |

### 3.1 The 34 non-passing regression cases, classified

None of them touches a file this phase changed, and each reproduces the class C17
already recorded:

| Count | Symptom | Cause |
| --- | --- | --- |
| 22 | `ValueError: the admission authority must not live inside an owner ledger tree` | `admission_authority._validated_path` refuses any path containing a `users` component; pytest's `tmp_path` is under `C:\Users\Adak\…` on Windows. Environmental (passes on POSIX); a product nit, not a C17-R1 regression |
| 8 | worker subprocess exits `1` instead of `9`; `assert 1 == 9` | `test_admission_integration` spawns workers that hit the same `Users` guard; the remaining race cases need POSIX multi-process |
| 3 | `test_github_copilot_provider` (`response.content is None`), `test_claude_code_provider` (no `/login`) | provider CLI login/model-list state on this machine; no credential was supplied and none was created |
| 1 | `test_r07_multi_process_race_admits_one_claim` | POSIX multi-process race; unsupported on Windows |

No assertion was weakened, no test was skipped, and no failure was hidden by a
`-k` filter. Every non-passing case is under `tests/services/llm`; the learning
domain and both API files produced no failures.

Frontend:

| Check | Result |
| --- | --- |
| `npm run i18n:parity` | exit 0 (`OK`) |
| `npx tsc --noEmit` | exit 0 |
| `npx eslint "app/(admin)/admin/users/page.tsx"` | exit 0 |
| `npm run build` | exit 0 (Next 16.2.3; the `output: standalone` warning is expected and pre-existing) |
| Browser harness (`c17r1\browser\ui-checks.mjs`) | **15/15** |
| Live admin regression (`admin-ui.live.ts`) | **2 passed** |
| Live AI Usage suite (`ai-usage.live.ts`) | **21 passed** |

C17's numbers (39/39 gateway, 10/10 restart, 25/26 pages, 12/12 locales, 1441
learning) are comparison baselines only and are not reused as C17-R1 results.

---

## §4 Services and shutdown

C17-R1 started three services, all with isolated homes:

| Port | Process | Home | Stopped |
| --- | --- | --- | --- |
| 8420 | Product backend | `c17r1\home\ai-usage` | yes |
| 8421 | Product backend | `c17r1\home\learner` | yes |
| 3420 | `next start` (built frontend) | n/a | yes |

Pre-existing services were left alone and are reported, not stopped: C17 backend
8417/8418/8419, C17 frontends 3417/3418, get-tok gateway 18080/19099, and the
Docker containers `lernfaro-gettok-c17` and the `deeptutor*` set. No volume or
image was pruned.

---

## §5 Remaining issues (honest boundary)

1. **Data replication decision pending.** Chat history and the usage ledger are
   not restored; the audit has the exact counts, ids and a proposed insert-only
   correction. Until you decide, the Product's dev home holds none of its
   November session history and a foreign October ledger.
2. **Tutor error paths.** Invalid provider output and timeout/cancellation during
   a tutor turn are untested (gate H is PARTIAL for that reason).
3. **Persian footnotes.** Long explanatory paragraphs on the AI Usage dashboard
   remain English; status labels and headings are translated.
4. **Windows long path.** Two `test_kb_move` cases stay blocked on
   `LongPathsEnabled=0`.
5. **Course sharing to a second adult** is not exposed by this build, so the
   adaptive cross-user check uses course-owner vs non-owner instead of two
   co-owners.
6. **Admission-authority path guard is over-broad on Windows.** It rejects any
   path containing a `users` component, so every `tmp_path` under `C:\Users\…`
   is refused. It fails closed (safe), and it is pre-existing, but it is why 30
   `tests/services/llm` cases cannot run here. A one-line narrowing to the
   `users/<owner>/user` shape would let them run; not changed in this phase
   because it alters a shared security guard outside the C17-R1 scope.

### Smallest justified next step

Decide the ledger question and authorize the insert-only restore (one script, one
verification run), then add the two tutor error-path checks to
`journey_tutor.py`. Nothing else in this phase needs new framework work.

---

## §6 Release position

**Product code: GO.** The repository's behaviour is unchanged where it should be
and corrected where it was wrong: the responsive admin page and the Persian
status strings are fixed with measured browser evidence, both adopted security
patches remain covered, the previously blocked 21-test suite runs green against
the real stack, and a real learner attempt lifecycle plus a real guided/visual
tutor turn were driven end to end with cross-user denial.

**Data: NO-GO for claiming "restored".** The dev home lost its chat history and
its November ledger; the audit proves it, preserves the pre-incident copy, and
proposes the correction. That is a replication decision for the owner, not a code
defect, and it must not be described as recovered until the post-restore
comparison passes.
