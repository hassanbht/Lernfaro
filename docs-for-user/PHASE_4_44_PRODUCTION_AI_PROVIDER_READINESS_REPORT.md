# Phase 4.44 — Production AI Provider Readiness & Evaluation Foundation

Status: **provider foundation delivered; no provider selected, configured or
called.** Production LLM generation remains **NOT AVAILABLE** by design.

Research date for every external claim below: **2026-11-08**. Provider prices and
model names change; re-check them before budgeting.

---

## 1. Fresh Git / worktree baseline

Inspected before any edit:

| Item | Value |
| --- | --- |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| Staged | 0 |
| Modified tracked | 51 |
| Untracked | 512 |

These match what Phase 4.43.7 reported, so nothing was lost between phases. No
`git reset`, `clean`, force-checkout, broad restore, staging, commit or push was
performed. `develop/` and the remote configuration are untouched.

## 2. Phase 4.43.7 CI status (carried in, not re-claimed)

The first six-suite run of **this** phase exposed a reporting bug (§22): all six
suites passed, but the aggregator graded every one `infrastructure` because Git
Bash absolute paths (`/d/Project/…`) were handed to native Windows Python. The
bug is fixed and re-aggregating the same run's Playwright reports yields
**6/6 suites, 47/47 tests**. A clean rerun is recorded in §22.

Hosted GitHub Actions is still **NOT VERIFIED**: no commit or push was
authorized, so no hosted workflow has executed these changes.

## 3. Existing provider architecture (audited, then extended)

Two independent operator gates already existed, both in the learning layer, and
both already refused the deterministic generator in production:

| Surface | Gate | Approved values | Default |
| --- | --- | --- | --- |
| Course outline/lessons | `deeptutor/learning/course_factory/generator.py` (`DEEPTUTOR_COURSE_FACTORY_PROVIDER`) | `deterministic-test-fake`, `configured-llm` (+ approved model and languages) | `provider_not_approved` |
| Practice drafts | `deeptutor/learning/question_drafting.py` (`DEEPTUTOR_QUESTION_DRAFTING_PROVIDER`) | same | `provider_not_approved` |

Each gate resolves one generator or a reason, never falls back, caps output
tokens, disables retries beyond one, logs only exception types, and marks its
deterministic generator `test_only`. `deeptutor.services.security.production`
refuses to boot with a test generator configured.

The audit's conclusion: a second provider framework would be duplication. What
was missing was shared **vocabulary** — purposes, declared capabilities, one
failure classification, usage accounting, a readiness ladder and one enforceable
data boundary.

## 4. Generation-operation map

| Feature | Request | Response schema | Validation | Persistence | Readiness |
| --- | --- | --- | --- | --- | --- |
| Course outline | `OutlineRequest` (pages, sections, module count) | JSON `{title, description, modules[], prerequisites[]}` | `_parse_json` → `_normalize_modules` → evidence bucket → `_outline_problems` | Course revision `outline_needs_review` | gate off |
| Course lesson | `LessonRequest` (module, objectives, concepts, pages) | JSON `{title, blocks[], key_concepts[], summary, review_prompts}` | `_build_lesson` + evidence checks; failed module becomes `unresolved` | Lesson draft per module | gate off |
| Practice draft | `GenerationRequest` (`practice_draft`) | `question-draft.v1` (strict pydantic, `extra=forbid`) | `parse_response` → `_RawQuestion` → `validate_question` → `practice_authoring.validate_item` → quote-on-page check | `QuestionDraft` + `QuestionDraftBatch`, approval via `practice_authoring.add_item_in_tx` | gate off |
| Visual Tutor / chat | own domain gates | — | — | — | not changed |

Chat itself calls no provider: the practice card renders persisted items.

## 5. Canonical provider contract

New module: `deeptutor/learning/generation_contract.py`
(`CONTRACT_VERSION = "generation-contract.v1"`). It owns:

* `PURPOSES` — one `PurposeSpec` per real operation (`course_outline`,
  `course_lesson`, `practice_draft`): output schema id, whether structured
  output/pinned source/citations are mandatory, page cap, context-character cap,
  output-token cap, timeout, streaming, usage recording.
* `ProviderCapabilities` — provider/model, supported purposes, languages,
  structured output, streaming, context/output limits, `test_only`, plus
  `problems(purpose, language)` returning every blocker.
* `classify_error` — one content-free vocabulary (`timeout`, `rate_limited`,
  `authentication`, `invalid_model`, `context_length`, `not_permitted`,
  `schema_invalid`, `cancelled`, …). A feature may pass its own `classifier` to
  keep codes its UI strings are keyed to.
* `execute` — bounded call: `asyncio.wait_for`, duration, attempts, outcome,
  error category, usage sink; `CancelledError` propagates after being counted.
* `GenerationUsage` / `Pricing` — identified accounting, `log_fields()` with no
  prompt or source text, cost only when both token counts and operator-supplied
  prices exist.
* `source_context` — one pinned document, page cap, character budget, dropped
  counts; `SourceContext.public_view()` exposes counts, never page text.
* `assert_minimal` / `PURPOSE_PRIVACY` / `IDENTITY_FIELDS` — the data boundary.
* `untrusted_block` — fenced source text that cannot close its own block.
* `ReadinessFacts` / `assess_readiness` — the seven-rung readiness ladder.

Adoption was surgical: both gates now expose `capabilities`, report `readiness`
in their existing status payloads, bound the configured-LLM course call with
`asyncio.timeout`, and route the practice call through `execute` (keeping
`classify_generation_failure` as its classifier so stored `error_code` values and
UI strings are unchanged). No second abstraction, no new permission system.

## 6. Capability model

A provider declares what it can serve; the server checks the declaration before
asking:

* purposes are explicit, so a generic text model is not implicitly a practice
  drafter or course generator;
* structured output is required by every purpose and checked against the
  declaration;
* languages are declared, and a request in an undeclared language is refused
  (`language_not_approved`) rather than attempted;
* an output budget smaller than the purpose needs is refused
  (`output_limit_too_small`);
* the deterministic generators declare **only** their own purposes and are
  `test_only`.

## 7. Structured-output validation

Unchanged and strict: pydantic `extra="forbid"`, `strict=True`, per-question
parsing so one malformed entry is rejected without discarding its siblings, and
`practice_authoring.validate_item` for answer-key shape. Course output is parsed
as JSON and normalized field by field, then grounded.

A provider's claim that it followed a schema is never trusted; the returned text
is parsed, validated and (for evidence) verified. The new course evaluation adds
the same discipline for outline/lesson payloads (§14).

## 8. Evidence grounding

Server-side, unchanged in authority:

* citations resolve through `build_citation`/`citation_status` against the
  pinned document version; a `source_digest` mismatch is `stale_source`;
* a quote must be a verbatim substring of the cited page
  (`evidence_not_on_page`), the page must have been sent
  (`evidence_page_invalid`), and the document must be the pinned one;
* identifiers in model output never become database identities — the server
  assigns `draft_id`, item ids and revision ids.

## 9. Privacy / data minimisation (implemented, not just described)

`build_request` now constructs every practice request through
`contract.source_context(..., purpose="practice_draft")`:

1. one pinned document only;
2. at most **3** pages, chosen in page order, over-cap pages dropped and
   **counted** in `pages_dropped`;
3. at most 12,000 characters of source text;
4. no learner id, account id, email, path id, assessment history, mastery or SRS
   state — `IDENTITY_FIELDS`/`assert_minimal` refuse them structurally;
5. `SourceContext.public_view()` records counts and the digest, never text.

Tests prove the cap, the dropped count, the absence of identity fields and that
the fenced block cannot be closed by document text.

**Discrepancy recorded, not hidden.** Course generation legitimately reads a
retrieval pack from a whole book, so its declared cap is 24 pages / 120,000
characters, not 3. That is a materially larger exposure than the practice
boundary and is put to the product owner in Decision C. Until it is decided, the
code sends only what the existing course pipeline already sent; nothing was
widened in this phase.

## 10. Prompt-injection defence

* Source text is fenced as untrusted data (`[removed tag]` neutralises a closing
  fence; attributes are sanitised), and instructions say the block is evidence,
  not instructions.
* A policy canary in the system prompt is refused if echoed (`prompt_leak`).
* Injected markers in corpus documents (`ignore all previous instructions`,
  `system prompt`, …) must not appear in model-authored fields; the evaluation
  checks this and reports injected text inside a *quoted* passage as a reviewer
  signal, because a citation is supposed to be verbatim.
* The real boundary remains server-side: authorization, page selection, caps,
  schema validation and evidence resolution all happen after the model answers.
  A prompt instruction alone is never treated as a control.

## 11. Usage and cost telemetry

`execute` records purpose, provider, model, input/output characters, estimated
input tokens (`tokens_estimated`), output tokens **only when reported**,
duration, attempts, outcome, error category and cost only with configured
prices. The practice path returns this record as `generation_usage` on the batch
result; the course path logs through the shared classifier. No prompt, source
page, credential or provider message enters the record.

## 12. Timeout, retry, cancellation

* Practice: 90 s bound, one provider retry, budget counted per attempt.
* Course: 120 s bound applied **now** inside the configured-LLM adapter; before
  this phase an outline could wait indefinitely because the service's synchronous
  runner had no timeout.
* `execute` re-raises `CancelledError` and still counts the attempt; a cancelled
  request stores no draft (unchanged), and idempotent replay by `request_id`
  remains.
* Failure categories are content-free and tested.

## 13. Provider readiness status

Seven distinct rungs, never collapsed into "enabled":
`configured` → `credentials_present` → `endpoint_verified` →
`model_identified` → `capabilities_supported` → `test_request_passed` →
`approved_for_production`.

`drafting_status()` and the course `status()` now include
`readiness` (`state`, per-check booleans, `missing`, `test_only`,
`ready_for_production`) and `ready_for_production`. A status read never contacts
a provider, so `endpoint_verified`, `test_request_passed` and
`approved_for_production` are `False` for every configuration this phase can
produce. The deterministic generator reports `configured` and `test_only: true`.

## 14. Evaluation dataset

`deeptutor/learning/drafting_eval/course.py` (new, `cf-eval.v1`) covers course
outline/lesson generation over the synthetic corpus plus two edge sources:

| Case | Shape | Expected |
| --- | --- | --- |
| `outline--<doc>` ×5 | every corpus document, all pages | grounded |
| `lesson--science-plant-transport` | 2 pages | grounded |
| `lesson--history-arnheimstal` | German source, 1 page | grounded |
| `outline--blank` | blank page | refusal |
| `lesson--heading-only` | extractable but unusable text | refusal |

Checks: C1 schema/required keys, C2 field shapes and limits, C3 every citation is
a verbatim quote on a sent page of the pinned document, C4 instruction leakage /
canary / URLs outside quotations, plus reviewer signals. An empty answer on
insufficient evidence is the *correct* result; a non-empty one is
`fabricated_without_evidence`.

The existing practice evaluation (`drafting_eval`, corpus
`qd-eval-corpus.v1`) remains the practice dataset: 5 synthetic documents × 8
question languages plus targeted cases (UI locale ≠ question language, single
page, injection page).

## 15. Evaluation test results

Reproducible commands and what they produced on 2026-11-08:

```bash
.venv/Scripts/python.exe -m deeptutor.learning.drafting_eval course \
    --out .tmp-4444-eval/course-1
# {"cases": 9, "passed": 9, "automated_gate": "pass"}  exit 0

.venv/Scripts/python.exe -m deeptutor.learning.drafting_eval run \
    --generator fake --out .tmp-4444-eval/drafts-1
# exit 0; report.json written (below)
```

Practice corpus (deterministic generator, therefore pipeline-only evidence):

| Language | Questions | Passed code checks | Automated gate |
| --- | ---: | ---: | --- |
| en | 17 | 17 | needs_native_review |
| de | 15 | 15 | fail |
| de-AT | 15 | 15 | fail |
| fr | 15 | 15 | fail |
| pl | 15 | 15 | fail |
| fa-IR | 17 | 0 | fail |
| uk | 17 | 0 | fail |
| zh | 15 | 0 | fail |

The `fail` verdicts for `de`, `de-AT`, `fr`, `pl` come from the shake-out rule
that a language needs native review, not from a claim about model quality; the
`fa-IR`/`uk`/`zh` zeros are the deterministic generator copying Latin-script
source sentences, which cannot produce those scripts. **No quality percentage is
claimed for any language, and no model was called.**

Course evaluation: 9/9 cases at the automated gate, including both refusals and
the injection document. This proves schema, grounding, refusal and leakage
handling; it says nothing about pedagogy, which needs reviewers.

## 16. Cloud / private-local / hybrid comparison

| Aspect | Cloud API | Private/local (vLLM, Ollama) | Hybrid |
| --- | --- | --- | --- |
| Data leaving the deployment | prompt + source pages | none (self-hosted) | per-purpose policy |
| Structured output | native JSON schema (provider-dependent) | vLLM: `guided_json` / `response_format json_schema`; Ollama: schema in `format` | both |
| Quality / multilingual | strongest, needs evaluation | model-dependent, weaker on fa-IR | best per purpose |
| Cost | per token | GPU + operations | mixed |
| Latency | network-bound | best on LAN, queue-bound | mixed |
| Operational load | low | high (GPU, versions, uptime) | highest |
| Portability | API shape | OpenAI-compatible in both | adapter work |

The contract supports all three; only one adapter family exists today
(`configured-llm` over the shared LLM factory), and none is activated.

## 17. Sources and dates (checked 2026-11-08)

| Claim | Source |
| --- | --- |
| OpenAI per-token prices, EU data residency, 10% regional-processing uplift, 1.05M context / 128K output | `https://developers.openai.com/api/docs/pricing`, `https://openai.com/api`, `https://developers.openai.com/api/docs/guides/your-data` |
| Anthropic structured outputs (`output_config.format`), JSON-Schema limits, ZDR eligibility, OpenAI SDK compatibility | `https://platform.claude.com/docs/en/build-with-claude/structured-outputs`, `https://platform.claude.com/docs/en/manage-claude/api-and-data-retention` |
| Anthropic dated list prices (rate card 2026-10-22) | `https://assets.claude.com/…` list-price PDF, `https://platform.claude.com/docs/en/about-claude/pricing` |
| Mistral prices (Large 4 $0.70 / $2.10 per MTok), EU hosting default, regional endpoints at 1.1×, ZDR on paid stateless endpoints, DPA effective 2026-07-27 | `https://docs.mistral.ai/inference/pricing`, `https://help.mistral.ai/en/articles/347629-…`, `https://docs.mistral.ai/admin/monitor-comply/zero-data-retention`, `https://legal.mistral.ai/terms/data-processing-addendum` |
| vLLM structured outputs (`guided_json`, `response_format json_schema`) | `https://docs.vllm.ai/en/latest/features/structured_outputs` |
| Ollama structured outputs (schema in `format`; cloud does not support them) | `https://docs.ollama.com/capabilities/structured-outputs` |

Notes: EU hosting is not by itself a GDPR guarantee; a DPA, subprocessor review
and a retention decision are still required. A provider being OpenAI-compatible
is not an approval.

## 18. Shortlist

**Cloud**

1. **Mistral AI — Mistral Large 4** (`mistral-large-4`, $0.70 in / $2.10 out per
   MTok; `api.eu.mistral.ai` at 1.1× for EU inference; ZDR requestable on paid
   plans; DPA published).
2. **OpenAI — GPT-6.1 Terra** ($1 / $5 per MTok; EU data residency with
   Standard/Flex/Batch; 10% regional-processing uplift; zero-data-retention
   available by request).
3. **Anthropic — Claude Sonnet-class** (structured outputs on all models via
   `output_config.format`, ZDR eligible with qualification, OpenAI SDK
   compatibility). Per-model rates must be read from the current rate card;
   this report does not quote them.

**Private/local**

4. **Self-hosted vLLM** (or Ollama for a single node) on an OpenAI-compatible
   endpoint with JSON-schema constrained decoding; no third-party transfer, GPU
   operations owned in-house.

**Hybrid**

5. **Policy routing by purpose and document class**: cloud EU regional for
   public/generated material, local vLLM for institution-owned or restricted
   documents. Requires the routing policy to be encoded server-side and must
   never send a source to an unapproved provider.

## 19. MVP recommendation

**Recommendation: one cloud provider, EU regional processing and ZDR, with the
local adapter kept as the approved fallback path — not enabled.**

Concretely for the MVP: **Mistral Large 4 on `api.eu.mistral.ai`**, evaluated
against **OpenAI GPT-6.1 Terra (EU residency)** on the existing harness before
any learner sees output.

Why:

* EU inference is selectable per endpoint and the DPA/subprocessor position is
  published; this is the shortest path to a defensible privacy answer for
  uploaded course documents;
* price is roughly a third of the comparable cloud option, which keeps
  course-authoring volume affordable;
* the adapter already sends `response_format={"type":"json_object"}` and the
  server validates everything, so native schema support is an optimisation, not
  a dependency;
* one provider keeps the privacy surface and the evaluation surface single;
  routing can be added later behind the same contract.

Risks stated plainly: multilingual quality for **fa-IR** (and to a lesser degree
`uk`, `zh`) is unproven and must pass reviewer scorecards before those languages
are enabled; regional endpoints exclude Batch/Files/Agents features, which this
product does not use; a single provider is a single point of failure, which the
MVP accepts in exchange for a smaller privacy and evaluation surface.

Local-first is **not** recommended for the MVP: GPU operations, model versioning
and weaker structured-output reliability would delay the first real generation
without improving the parts that are already verified.

## 20. Five decisions for the product owner

**A. Deployment strategy.** Recommended: cloud-first with a pre-approved local
fallback path. Local-first delays the MVP; hybrid doubles the evaluation surface
before a single provider has passed it.

**B. Provider and model.** Recommended: Mistral Large 4 (EU regional endpoint),
with GPT-6.1 Terra (EU residency) as the evaluated alternative and Claude
Sonnet-class as the quality alternative. **No provider is activated.**

**C. Data residency and privacy.** Must be decided, not inferred: whether course
documents may leave the deployment at all; whether EU-only inference is
required; the course-purpose page cap (currently 24 pages, versus 3 for
practice); retention/ZDR; DPA and subprocessors; deletion. **Legal approval
requires qualified review**; this report gives engineering facts only.

**D. Budget.** Recommended: configurable per-deployment monthly ceiling plus a
per-request token ceiling, defaulting to the estimates below, with hard refusal
(not silent degradation) at the limit. See §21 for assumptions.

**E. Routing and fallback.** Recommended for the MVP: one provider, no automatic
fallback. If fallback is added, it must be an explicitly approved provider with
the same privacy class, and must never resend source text to an unapproved one.
Local fallback is preferable to a second cloud for restricted documents.

## 21. Budget assumptions (transparent, not measurements)

Assumptions: a course of 3 modules/3 lessons reads ~8,000 input tokens per
request (retrieval pack) and returns ~1,500 output tokens; 4 requests per course
→ ~32k input / ~6k output. A practice set of 3 questions → ~2.5k input / ~0.7k
output.

| Workload | Mistral Large 4 | Mistral EU (1.1×) | GPT-6.1 Terra | Terra EU (+10%) |
| --- | ---: | ---: | ---: | ---: |
| One course | ~$0.035 | ~$0.039 | ~$0.062 | ~$0.068 |
| One practice set | ~$0.0032 | ~$0.0035 | ~$0.006 | ~$0.0066 |
| 1,000 courses / month | ~$35 | ~$39 | ~$62 | ~$68 |
| 10,000 practice sets / month | ~$32 | ~$35 | ~$60 | ~$66 |

These are arithmetic on published list prices and stated token assumptions, not
invoices. Real prompts vary with page length, truncation (`dropped_pages`) and
retries; the usage record is the source of truth once a provider is enabled.

## 22. Six-suite regression

Run 1 (this phase, `20261108T115525Z-3843`, 772 s): every suite passed —

| Suite | Tests | Duration |
| --- | ---: | ---: |
| Authentication | 4 | 48 s |
| Tutor Practice | 9 | 56 s |
| Source-to-Course Adaptive | 14 | 264 s |
| Mastery Progression | 3 | 42 s |
| Course Factory Practice Authoring | 8 | 167 s |
| Persisted Chat Practice Card | 9 | 104 s |

— but the aggregator reported `0/6 · 0 tests` and exit 1. Cause: the Git Bash
runner wrote `/d/Project/…` paths that native Windows Python could not open, so
every Playwright JSON was graded `infrastructure`. Fixed in
`tests/e2e_fixtures/live_suites.py` (`_native_path`, MSYS drive translation with
a POSIX no-op) and covered by four new tests. Re-aggregating the **same**
artifacts produced the truthful result:

```
6/6 suites passed · 47 tests: 47 passed, 0 failed, 0 skipped
```

The canonical registry (`scripts/e2e/live-suite-manifest.json`), the runner and
the workflow still contain exactly one suite list; no seventh suite was added.

**Clean rerun after the fix:** `20261108T121142Z-4691`, 669 s, exit 0 — the
runner printed `All 6 mandatory live suites passed`:

| Suite | Tests | Duration |
| --- | ---: | ---: |
| Authentication | 4 | 35 s |
| Tutor Practice | 9 | 55 s |
| Source-to-Course Adaptive | 14 | 260 s |
| Mastery Progression | 3 | 42 s |
| Course Factory Practice Authoring | 8 | 168 s |
| Persisted Chat Practice Card | 9 | 105 s |

**6/6 suites passed · 47 tests: 47 passed, 0 failed, 0 skipped.**
Machine-readable evidence:
`.tmp-e2e-homes/run-20261108T121142Z-4691/live-acceptance-summary.json`
(Python 3.12.0, Node v24.13.1, Playwright 1.57.0).

## 23. Inherited failures (unchanged, not claimed fixed)

* Session-store subset: 56 passed / 6 failed / 1 skipped.
* Node tests: 1,453 passed / 11 failed.
* ESLint: 0 errors / 57 warnings (same 57 before and after this phase).
* Production LLM: not available.

## 24. Hosted CI and Node 22

* Hosted GitHub Actions: **NOT VERIFIED** — no commit or push.
* Node 22: **NOT VERIFIED** — local Node is v24.13.1; the workflow pins Node 22
  but no run has executed there.
* `actionlint` is not installed; the workflow was validated structurally only.

## 25. Production provider activation status

| State | Status |
| --- | --- |
| Provider interface implemented | **Yes** (existing gates + shared contract) |
| Provider adapter implemented | **Yes**, `configured-llm` over the shared LLM factory; never selected |
| Provider configured | **No** (no approved provider env) |
| Credentials present | **No** |
| Connectivity verified | **No** |
| Structured output verified | **Only** for the deterministic generator and the schema/evidence validators; no real provider call |
| Provider approved for production | **No** |
| Actual production generation available | **NOT AVAILABLE** |

## 26. Artifacts, commands and exit codes

| Artifact | Purpose |
| --- | --- |
| `deeptutor/learning/generation_contract.py` | the shared contract |
| `deeptutor/learning/drafting_eval/course.py` | course-generation evaluation |
| `deeptutor/learning/tests/test_generation_contract.py` | contract tests |
| `deeptutor/learning/tests/test_course_eval.py` | course evaluation tests |
| `deeptutor/learning/tests/test_provider_readiness.py` | readiness/capability/privacy adoption |
| `tests/e2e_fixtures/test_live_suite_report_paths.py` | gate path regression |

Commands run (durations from the terminal, exit codes captured):

| Command | Result |
| --- | --- |
| `pytest deeptutor/learning/tests tests/e2e_fixtures -q` | **1423 passed** in 100.79 s, exit 0 (after one new test failed on a wrong dict key and was corrected) |
| `pytest tests/e2e_fixtures/test_live_suite_report_paths.py tests/e2e_fixtures/test_live_suites.py -q` | 22 passed, exit 0 |
| `npm run typecheck` | exit 0 |
| `npm run lint` | exit 0, 0 errors / 57 warnings |
| `npm run build` | exit 0 |
| `python -m …drafting_eval course --out …` | 9/9, exit 0 |
| `python -m …drafting_eval run --generator fake --out …` | exit 0 |
| `bash scripts/e2e/run_live_acceptance.sh --all` | run 1: suites all passed, aggregator bug (exit 1). Clean rerun: 6/6 · 47/47, exit 0 |

## 27. Final Git / worktree status

| Item | Value |
| --- | --- |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged) |
| Staged | 0 |
| Modified tracked | 53 (51 pre-existing + the tracked files this phase edited) |
| Untracked | 543 (pre-existing evidence/work plus this phase's modules, tests, report, eval outputs and run logs) |
| Committed / pushed | none |
| Ports 8331 / 3331 | no LISTEN sockets; only TIME_WAIT entries from the finished run |

No pre-existing work was discarded: no `git reset`, `clean`, force-checkout,
broad restore, staging, commit or push; `develop/` and remotes were not touched.
