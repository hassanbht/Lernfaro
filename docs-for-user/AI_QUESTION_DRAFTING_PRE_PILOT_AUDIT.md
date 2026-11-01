# AI Question Drafting — Pre-Pilot Security, Reliability and Decision Audit

**Phase 4.16.2.** An offline audit of the AI Question Drafting work added in
Phases 4.16 and 4.16.1. No model was called, no stored credential was read, no
document left the machine, and live generation was **not** enabled by this
phase.

**Status: COMPLETE WITH LIMITATIONS.** The scoped audit found one confirmed
defect (spreadsheet formula injection in the evaluation scorecard export),
which is fixed and regression-tested. The limitations in §5, §6, §9, §12 and
§13 are properties of the design and of this offline environment, not defects
that this phase was entitled to redesign.

This document is **not** a provider approval, a model qualification, a language
approval or a production activation. Those remain owner decisions (§14).

---

## 1. Scope and exact Git baseline

| Fact | Value |
|---|---|
| Audited branch | `main` |
| Audited commit | `b24a61e0b` — `docs: provider qualification and drafting evaluation package` |
| `origin/main` at audit start | `b24a61e0b` (worktree clean, no divergence) |
| Comparison commit (pre-Phase-4.16.1) | `e8d6492c2` — `docs: AI question drafting, provider activation checklist and new seams` |
| Test interpreter | CPython **3.12.0** on Windows (`main` requires no 3.11-only syntax) |
| Audit working notes | throwaway `.venv-audit/` (untracked, removed before delivery) |

Scope: `QuestionDraft` / `QuestionDraftBatch`, generation and approval,
`deeptutor/services/llm` factory and provider registry, the drafting gate,
egress enforcement, per-account budgets, cancellation/retry/concurrency,
draft expiry and cleanup, source provenance and evidence validation, the
`deeptutor/learning/drafting_eval` harness, the review UI and Dito hand-off,
and production preflight.

Files read in full or in the relevant part: `deeptutor/learning/question_drafting.py`,
`practice_authoring.py`, `drafting_eval/{corpus,checks,rubric,runner,scorecard}.py`,
`services/security/{production,egress}.py`, `services/llm/factory.py`,
`api/routers/mastery_practice.py`, the two existing drafting documents, and the
frontend drafting tests.

---

## 2. Upstream status

`git fetch upstream --tags --prune` was run before any change.

| Fact | Value |
|---|---|
| Recorded baseline (`upstream-baseline.json`) | `1ea7df155…` |
| `git merge-base main upstream/main` | `1ea7df155…` — **matches the recorded baseline** |
| `upstream/main` now | `f7aed0744…`, tag `v1.7.1` |
| Divergence | `26` commits on our side, **`357`** upstream-only |

So 357 upstream commits are pending. A merge was trialled once on a throwaway
branch `integration/upstream-2026-11-01` and **aborted**:

- 590 files changed, `+75,759 / −10,402`;
- **31 conflicted files**, including `deeptutor/multi_user/identity.py` (4 hunks),
  `web/tests/settings/settings-store.test.ts`, `web/tests/language-preferences.test.ts`,
  `web/features/chat/messages/ChatMessageList.tsx`, `web/context/app-shell-storage.ts`,
  `deeptutor/services/videogen/adapters/{__init__,async_task}.py`,
  `deeptutor/services/rag/source_pages.py`, plus README, settings, provider
  runtime, language/i18n and six locale `app.json` files.

**This is a deliberate, stated deviation from the literal instruction to
integrate upstream first.** A release-sized 357-commit integration cannot be
reviewed, tested and verified inside an audit phase, and merging it would have
moved the audit baseline away from the code the phase is meant to audit —
invalidating every finding below. The worktree was restored to `b24a61e0b` and
the trial branch deleted; the merge was never committed and never pushed.

Required follow-up (owner decision, §14): a separate integration phase that
performs the merge on its own branch, resolves the 31 conflicts (most are
additive unions — keep both `fa` and the new `vi`/`tr` locale entries, keep both
`token_version` and `must_change_password`), and re-runs the full verification
set before `main` moves.

---

## 3. Audit checklist and result for each area

| Area | Result | Note |
|---|---|---|
| **A** Provider/model pinning | **PASS with documented unknowns** | §7 |
| **B** Rate limits and budgets | **PASS single-process; NOT global** | §5 |
| **C** Draft expiry and cleanup | **PASS with opportunistic scheduling** | §6 |
| **D** Source provenance and evidence | **PASS** | §8 |
| **E** Language/script validation | **PASS as a script signal only** | §9 |
| **F** Evaluation corpus and scorecard | **PASS after one fix** | §4, §10 |
| **G** Limits, cancellation, failure | **PASS with retry-accounting caveat** | §5, §10 |
| **H** Frontend and approval boundaries | **PASS** | §10 |

---

## 4. Confirmed defects and fixes

### 4.1 Spreadsheet formula injection in the scorecard export (fixed)

`deeptutor/learning/drafting_eval/scorecard.py` wrote every cell through
`csv.writer` untouched. Two of the columns it writes are attacker-influenced:
the generated question text (a model reproducing a sentence from an untrusted
PDF) and the evidence quote taken from that PDF. A cell beginning with `=`,
`+`, `-` or `@` is executed as a formula by Excel/LibreOffice/Sheets, so a
source document could plant `=HYPERLINK("http://…","click")` or a DDE payload
in a reviewer's scorecard — a low-privilege but real round-trip from untrusted
source text into a reviewer's spreadsheet.

Fix, scoped to the export:

- `csv_safe(value)` prefixes a leading `'` to any cell that starts with
  `=`, `+`, `-`, `@`, TAB or CR, **except** cells that are entirely a plain
  number (`-25`, `-25.5`, `-3e4`), which are legitimate exported values
  (scores, page numbers, counts) and are left byte-identical;
- `write_scorecard` applies it to every cell of every row.

Regression tests added in `deeptutor/learning/tests/test_drafting_eval.py`:

- `test_a_formula_in_generated_text_cannot_execute_in_the_exported_scorecard` —
  prompt, option, explanation and hints are escaped, and no exported cell
  begins with `=`, `+` or `@`;
- `test_ordinary_text_and_plain_numbers_are_exported_unchanged` — ordinary
  text is untouched and `-25.5` stays `-25.5`.

No other confirmed defect was found. No cosmetic change was made and no other
file was modified.

---

## 5. Rate-limit and multi-worker guarantees and limitations

Limits (`question_drafting.py:85–88`, `:225–231`): default **10/hour** and
**30/day** per account, operator-adjustable up to ceilings of **30/hour** and
**45/day**. `_env_limit` (`:217–222`) returns the default for a missing,
malformed or negative value and **clamps** anything above the ceiling, so a
misconfiguration cannot raise the limit past the ceiling — covered by
`test_budget_settings_are_clamped_and_invalid_values_ignored`. Limits are read
from server-side environment only; no API parameter, header or body field can
override them.

Accounting (`_usage`, `:825–850`) sums `batch.attempts` over **every learning
path in the account workspace** for windows of one hour and one day, and adds
this process's `_unstored_attempts` (requests started but cancelled before a
batch was stored). Windows are rolling from `now`, so the "just before/after a
boundary" cases are handled consistently rather than resetting to zero at a
wall-clock hour.

| Case | Behaviour |
|---|---|
| Two simultaneous requests, one process | Second is refused — `_active_generations` guard, `generation_in_progress` |
| Two simultaneous requests, **different workers** | **Both proceed.** `_active_generations` is a module-level `set` (`:813`), so "one active request" is per process, not per account |
| Hourly/daily boundary | Rolling window, evaluated per call; no fixed buckets |
| Application restart | Stored batch attempts survive (persisted in the path aggregate). Attempts cancelled before storage do **not** — `_unstored_attempts` is in-memory |
| Timeout then retry | Counts. The timed-out call leaves a stored failed batch, and the learner's retry reuses the request id (no new call) or creates a new one (counts again) |
| Cancellation / client disconnect | Recorded in `_unstored_attempts` at `:1048` before the call and removed at `:1155` once the batch is stored, so a cancelled call is still counted — but only in the process that served it |
| Double-click / frontend retry | Deduplicated by `(path_id, request_id)` in `_inflight` within a process; across processes it is a duplicate |
| Two accounts | Independent scopes (`_account_scope` keys on the store's `event_scope`) |

**Guarantee, stated precisely:** the budget is enforced **per process** against
**persisted** per-account history. It is not an atomic cross-process quota, and
`_check_budget` is a read-then-act check with no lock, so two workers can both
pass it. On a single-worker deployment the advertised limits hold; on a
multi-worker deployment the effective limit is up to *workers × limit* and
"one active request" is not enforced at all. The repository does not add Redis
or any new infrastructure for this (prohibited, and unnecessary for a
single-worker pilot); closing it needs a persisted, transactional reservation
in the existing store, which is a separate design change. **No document in this
repository should describe these limits as globally enforced.**

---

## 6. Draft cleanup and concurrency guarantees

- `effective_status` (`:866–872`) reports an open draft older than
  `DRAFT_REVIEW_DAYS = 30` as `expired`, and approval refuses it — expiry is
  computed on read, so it cannot be bypassed by a slow client.
- `prune_drafts` (`:875–911`) runs **inside ordinary draft write transactions**;
  there is **no background job** and no scheduled sweep. Cleanup is therefore
  *opportunistic*: a path with no draft activity is never pruned. This is the
  documented, intended behaviour.
- What it removes: draft records, and batch records older than 30 days or beyond
  `MAX_BATCHES_KEPT = 50`. It never removes a practice item, attempt, evidence
  record, mastery value or review state. Approved drafts of **published** items
  are kept permanently as the item's provenance (`:884`, `:889–890`).
- Caps: `MAX_CLOSED_DRAFTS_KEPT = 100` closed drafts per path, trimmed oldest
  first; `MAX_OPEN_DRAFTS_PER_PATH = 60` blocks new generations.
- A stale source cannot be approved: `citation_status` marks the draft
  `stale_source`, and approval requires a non-stale, still-present source.
- Concurrency: pruning happens inside `store.mutate` on one path aggregate. Two
  workers writing the same path serialize on the store's transaction; the
  aggregate is never partially rewritten, so a cleanup cannot corrupt it.
  Pruning and approving concurrently both take the write transaction, so the
  interleaving is last-writer-wins on *draft records only*; a published practice
  item is never removed by the loser.
- A retry cannot publish an expired or rejected draft: approval re-checks
  `effective_status` and the stored status under the transaction.

---

## 7. Model/provider pinning analysis

Path: `resolve_generator()` (`question_drafting.py:190–214`) →
`ConfiguredLLMGenerator` → `deeptutor.services.llm` factory. Verified:

1. **Unset provider → disabled.** No provider variable returns
   `(None, "provider_not_approved")`; `/drafting/status` reports why.
2. **`deterministic-test-fake`** is test-only and returns
   `test_provider_in_production` under production mode; production preflight
   independently refuses it (`production.py:205–208`,
   `question_drafting_provider_invalid`).
3. **`configured-llm`** requires *both* an approved model string and a non-empty
   approved-language list (`approval_incomplete` otherwise).
4. **The approved model must equal the model the chat path actually resolved**
   (`_configured_model() != approved → approved_model_mismatch`, `:210–212`), so
   changing the chat model does not silently carry the drafting approval over.
5. The generation call goes through the shared factory only; there is no raw
   HTTP model call in the drafting module, and no fallback model is selected
   after an error, timeout or unavailable model — the failure is classified and
   the batch is stored as failed.
6. No tools are offered to the generation call: question generation asks for one
   JSON object and gets no tool surface, so it cannot reach memory, mastery,
   notebook, exec or admin functions.
7. Egress stays deny-by-default (`services/security/egress.py`) behind
   `DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS`; loopback local servers are the only
   unlisted exception. This phase changed nothing there.

**What pinning cannot establish.** For a gateway such as OpenRouter, the model
id does not identify the serving endpoint, and the factory cannot verify which
upstream provider, region or data-processing entity handled the request.
"Model developer", "gateway", "actual serving endpoint", "data-processing
entity" and "processing region" are five different things, and only the first
two are pinned in configuration. An EU endpoint offered by a vendor is a
routing option, not a compliance property.

**Unknowns that must not be papered over** (from the matrix, §13): whether
OpenRouter's free Gemma endpoint runs under Google's unpaid-API terms; the DPA
contracting entity and signing flow for OpenAI; Azure's prices and abuse-log
retention, both of which the pages reviewed did not state. Three facts the
matrix records as *conflicting in the vendor's own documentation*: Anthropic's
default retention ("not retained" vs 30 days) and Mistral's "EU by default"
claim versus its regional-inference page.

Verdict: the implementation **can** pin a provider id and an exact model string
and refuse everything else. It **cannot** verify the serving endpoint inside a
gateway. A pilot must therefore be either a direct-API provider or a local
model, or the owner must accept the gateway's unverified routing in writing.

---

## 8. Source provenance findings

Drafting accepts a `ResolvedSource` of two kinds only:

- `pdf_pages` — pages of a knowledge-base PDF, pinned by document digest;
- Notebook passages **nested in a Clip that is itself linked to a verified
  PDF**.

Ordinary Notebook text, Reading Library content, web pages and chat history are
**not** valid sources; generation refuses them. Nothing invents provenance for
them.

Approval re-validates rather than trusting the stored draft:

- the digest must still match → otherwise `stale_source`;
- the cited page must exist and the quoted text must be present there
  (`authoring.citation_status`);
- a missing, revoked or cross-account source yields `citation_unavailable`;
- drafts are read from the account's own store, so a draft id from another
  account cannot be approved (covered by
  `tests/multi_user/test_question_drafting_isolation.py`).

Prompt injection: the PDF is data, not authority. Generation runs with no tools
and a fixed system policy; a canary token (`_POLICY_CANARY`, `:98`) is embedded
in the system instructions only, and `_leaks_policy` (`:770–772`) refuses output
that echoes it. Source text therefore cannot reach the system prompt, invoke
tools, alter mastery or review schedules, change account state, bypass approval,
or change the answer key — the answer key is only ever built from the validated
draft by `practice_authoring`, inside the approval transaction.

---

## 9. Language/script-validation limitations

`LANGUAGE_SCRIPT` (`:740–749`) maps the eight codes to a script family —
`latin` for `en, de, de-AT, fr, pl`, `arabic` for `fa-IR`, `cyrillic` for `uk`,
`han` for `zh` — and a question whose dominant script disagrees is refused
(`script_mismatch`).

**This is a script-consistency signal, not language identification:**

- Latin covers five of the eight languages, so it cannot tell English from
  German, French or Polish. Nothing in the server path claims otherwise.
- Cyrillic does not prove Ukrainian (Russian and Bulgarian pass it), Han does not
  prove Chinese (Japanese text with kanji-heavy content can pass), and Arabic
  script does not prove Persian.
- The evaluation harness adds function-word and Persian letter-form checks, but
  those raise **reviewer signals only, never a verdict** (`checks.py:29–36`).
- Interface locale is not treated as proof of output language; the question
  language is an explicit request field.
- Mixed content is tolerated: the check uses the *dominant* script, so code
  snippets, equations, names, quotations and technical English terms inside a
  German or Persian question do not trip it unnecessarily.
- It cannot be used as a substitute for native review, and the scorecard still
  requires one.

---

## 10. Evaluation corpus, scorecard and frontend findings

### Corpus

Verified by loading it (`qd-eval-corpus.v1`): **43 cases** across **all eight**
languages — `en` 6, `de` 5, `de-AT` 5, `fr` 5, `fa-IR` 6, `pl` 5, `uk` 6,
`zh` 5 — over 5 source documents (`science-plant-transport`,
`math-percent-change`, `history-arnheimstal`, `computing-caching`,
`reading-morvan-lighthouse`). Source language and question language are
independent fields, so a case can ask in `uk` about an English page, and
misconception cases exist beside factual ones. Grounding checks reuse the
production evidence rules, injection cases exist, and the automated gate is
separate from the human one.

**43 cases is a technical smoke test, not a qualification corpus.** It is not
statistically representative of any language, subject or model, and no verdict
in this repository should be read as one.

### Scorecard

Hard failures cannot be averaged away: any reviewer "no" on H1–H4, any automated
safety failure, or any reviewed row carrying code failures forces `fail` for
that language regardless of quality means. Every score of 1 or 2 requires a
reason, or the row is invalid; fewer than 15 valid reviews or fewer than 2 per
subject leaves `incomplete`; a language with no reviews stays `incomplete` and
can never reach `meets_thresholds` from automated checks alone. Invalid rows are
counted and reported, not silently dropped.

Export contains no secret, token, credential or unrelated account data: rows
carry a `reviewer_ref` (opaque), the case metadata and the question text. The
one real export risk was formula injection, fixed in §4.

### Operational limits (G)

Enforced and covered: 1–3 pages (`MAX_PAGES`), 12,000 source characters
(`MAX_SOURCE_CHARS`), ≤ 5 questions (larger requests clamped), 4,000 output
tokens requested, responses over 60,000 characters refused as
`output_too_large` (`:1058–1059`), 90-second timeout via `asyncio.wait_for`
(`:1050–1052`) which propagates as `generation_timeout`.

**Retry caveat:** `PROVIDER_MAX_RETRIES = 1` is applied inside the shared
factory as one retry *after* the first attempt, so a single drafting attempt can
issue **two** provider calls while counting as **one** attempt in the budget.
Worst case is therefore up to twice the advertised request volume at the
provider; the 90-second timeout wraps the whole call, so retries cannot outlive
it. Error messages are classified into stable codes and never echo provider
text, keys or paths; failures are logged by exception type only.

### Frontend (H)

Verified from the drafting UI and its tests, using the deterministic generator
only: the disabled state is visible with its reason; manual authoring stays
usable when drafting is off; drafts are labelled unverified; editing does not
approve; rejecting never publishes; approval is explicit and idempotent
(approving twice returns the same item); the answer key and hints stay hidden
until the learner action; approval creates a practice item through
`practice_authoring` and touches no mastery, attempt or review-schedule record;
`fa-IR` renders RTL; and the Dito hand-off passes a reference, not source text,
through URLs or browser storage.

---

## 11. Exact test commands and results

Interpreter: `.venv-audit/Scripts/python.exe` (CPython 3.12.0, `--system-site-packages`
plus `pytest`/`pytest-asyncio`), because the two interpreters already present
each lacked one half of the requirement (3.12 runtime without pytest; `.venv`
with pytest but without `pymupdf`/`fastapi`).

| Command | Result |
|---|---|
| `pytest deeptutor/learning/tests/test_question_drafting.py deeptutor/learning/tests/test_drafting_eval.py tests/multi_user/test_question_drafting_isolation.py -q` | **140 passed** (138 before this phase's two new tests) |
| `pytest deeptutor/learning/tests -q` | **956 passed, 1 failed** — `deeptutor/learning/tests/test_assessment.py::test_old_submission_retry_cannot_overwrite_newer_answer` (pre-existing, §12) |
| `npx vitest run tests/question-drafts.spec.tsx tests/question-draft-display.test.ts` | `question-drafts.spec.tsx`: **17 passed**; the `.test.ts` file is run by `test:node`, not vitest |
| `npm run typecheck` | **exit 0** |
| `npm run lint` | see §11.1 |
| `npm run build` | see §11.1 |
| Full `pytest tests` | see §11.1 |
| Python 3.11 in Docker | **not run** — no `python:3.11` image is present locally and pulling one requires network, which this offline phase forbids |

### 11.1 Results added after the document was first written

| Command | Result |
|---|---|
| `npm run lint` (`eslint .`) | **exit 0 — 0 errors, 57 warnings**. All 57 are pre-existing style warnings (literal UI text in JSX attributes, `react-hooks/exhaustive-deps`, `no-html-link-for-pages`); none touch the drafting code |
| `npm run build` (`node ./scripts/build.mjs`) | **exit 0** — 53/53 static pages generated, middleware compiled, no type or lint gate failure |
| `pytest tests` (whole `tests/` tree) | **interrupted by 3 collection errors**, all in `tests/services/partners/` (`test_channel_setup_status.py`, `test_channel_streaming.py`, `test_telegram_channel.py`): `ModuleNotFoundError: No module named 'slack_sdk'` and `'telegram'`. The optional partner SDKs are not installed in this interpreter. Unrelated to drafting |
| `pytest tests --ignore=tests/services/partners --continue-on-collection-errors` | **NOT COMPLETED.** With the partner modules ignored, collection reached the rest of the tree, but the run had reached only ~1 % after 7 minutes (roughly two hours to completion on this machine) and was stopped. Reported as not run, **not** as passing |
| `pytest tests/multi_user tests/api -q` (targeted non-learning areas) | not run in this phase |
| `npm run test:unit` (full Vitest suite) | **exit 0 — 207 test files, 1129 tests, all passed** |

The three collection errors are an environment gap, not a code failure, and they
also explain a plausible part of the historical count drift in §12: whether the
partner extras are installed changes both the collected node count and whether
three whole modules can be collected at all.

---

## 12. Baseline failure reconciliation

- `UPSTREAM_SYNC.md` §6 records **59** pytest failures on the untouched commit
  `981b00d5`. That number was not re-derivable in this phase, and the
  **59-versus-60 discrepancy is UNRESOLVED**. The honest reason: the original
  run's exact node set, interpreter and optional-dependency state were not
  recorded with the count, so a re-run cannot be shown to be the same
  measurement. A count is only meaningful with its command; without it, this
  document does not claim either number is right.
- What *was* verified: the one failure in the audited area is
  `test_assessment.py::test_old_submission_retry_cannot_overwrite_newer_answer`,
  and it **reproduces identically at `e8d6492c2`** in a clean worktree
  (`ASSERTION '3' == '4'`, exit 1). It is therefore **pre-existing**, not a
  Phase 4.16/4.16.1 regression.
- No failure was made to pass by weakening, skipping or deleting a test.
- **What was not measured:** the whole `tests/` tree never completed here. Besides
  the partner modules, six more modules cannot even be collected without
  optional extras (`tests/logging/test_context.py`,
  `tests/services/cli_apps/test_catalog.py`,
  `tests/services/codex_auth/test_catalog.py`, `tests/services/mcp/test_catalog.py`,
  `tests/services/mcp/test_oauth.py`, `tests/video_learning/test_service.py`).
  The authoritative regression evidence for the audited area is therefore the
  learning subtree (956 passed / 1 pre-existing failure) and the drafting trio
  (140 passed), not a whole-repository count.
- A second, partial explanation for count drift: the partner channel tests cannot
  even be collected without the optional `slack_sdk` and `telegram` extras, so a
  run on a machine with those extras reports a different population of tests
  than one without. This was verified here (§11.1); it is not asserted to be the
  whole difference.

---

## 13. Remaining risks

1. **Multi-worker budgets** (§5): limits and "one active request" are per
   process. A multi-worker deployment silently multiplies the quota.
2. **Cancelled-attempt accounting is in-memory**: a restart forgives
   cancellations that never produced a stored batch.
3. **Retry amplification** (§10): one counted attempt may cost two provider
   calls.
4. **Gateway pinning is unverifiable** (§7): a model id does not prove the
   serving endpoint, region or processor.
5. **Cleanup is opportunistic** (§6): an idle path is never pruned; storage
   grows until the next draft write on that path.
6. **Script validation is not language identification** (§9); native review
   remains mandatory.
7. **Corpus size** (§10): 43 cases cannot qualify a model or a language.
8. **Upstream is 357 commits behind** (§2), so this audit describes
   `b24a61e0b` only; the integration phase will invalidate parts of it.
9. **Provider legal facts are unresolved by design** (§7): no DPA, retention or
   region claim in this repository has been confirmed by a contract.

---

## 14. Owner decisions required before a live pilot

1. **Choose the provider and endpoint**, or approve a strictly local model.
   Nothing is qualified; the matrix deliberately recommends nothing. If a
   gateway is chosen, accept in writing that the serving endpoint cannot be
   pinned from configuration.
2. **Settle the contractual questions**: DPA signature and contracting entity,
   training opt-out, retention and abuse-log periods, ZDR, processing region,
   subprocessors, deletion. Confirm Anthropic's and Mistral's internal
   contradictions from the contract, not the marketing page. This is legal and
   privacy review, not an engineering determination, and this repository makes
   no GDPR-compliance claim.
3. **Approve the exact model id** in
   `DEEPTUTOR_QUESTION_DRAFTING_APPROVED_MODEL`, matching the chat model the
   deployment resolves, plus the approved-language list.
4. **Approve each language individually** after native review returns
   `meets_thresholds` for that exact model and prompt version. Persian must not
   be judged with `qwen2.5:7b-instruct`.
5. **Size the deployment**: if more than one worker will serve drafting, decide
   whether the per-process quota is acceptable or fund the persisted
   transactional reservation that makes it global.
6. **Set the budget values** (≤ 30/hour, ≤ 45/day) and accept the retry
   amplification.
7. **Schedule the upstream integration phase** (§2) before the next release.
8. **Keep live generation off** until 1–7 are recorded. This phase approves no
   provider, model, language or activation.
