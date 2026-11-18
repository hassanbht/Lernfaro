# Phase 4.45 — Configured LLM Adapter Conformance & Safe Generation Vertical Proof

**Status:** implemented and locally verified against a loopback OpenAI-compatible
endpoint. No external provider was contacted, no credential was created and no
production generation path was enabled.

**What this proves:** the existing `configured-llm` adapter — gate, configuration
snapshot, provider factory, SDK client, HTTP request, response parser, usage
mapping, feature schema validation and evidence verification — works end to end
for `course_outline`, `course_lesson` and `practice_draft`, and refuses invalid,
malicious or unavailable responses safely.

**What this does not prove:** model quality, multilingual quality, pedagogy, real
endpoint connectivity, model identity, cost, or production readiness. A mock
server answering correctly is protocol conformance, nothing more.

---

## 1. Git baseline and final worktree

Baseline captured before any edit, in the existing SmartTutor checkout:

| Fact | Value |
| --- | --- |
| Absolute path | `D:\Project\DeepTutor-Product` |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| `origin` | `git@github-personal:hassanbht/SmartTutor.git` |
| `upstream` | fetch `https://github.com/HKUDS/DeepTutor.git`; push sentinel `https://invalid.invalid/DO-NOT-PUSH.git` |
| Staged | 0 |
| Modified tracked | 53 (pre-existing) |
| Untracked | 543 (pre-existing work and evidence) |

No staging, commit, amend, rebase, merge, cherry-pick, push, reset, clean, force
checkout or broad restore was run. No remote, sentinel, credential or global Git
configuration was modified. `develop/` was not touched.

Final status and the exact list of files this phase changed are in §11.

## 2. The existing configured-LLM call path

Both features use the same gate shape, and no second provider framework was
introduced:

```
feature service
  → resolve_generator()             # env-selected, model must equal the approved model
  → ConfiguredLLMGenerator           # one configuration snapshot per request
  → get_llm_config()                 # model, api_key, base_url, binding
  → complete_with_config(config, …)  # shared factory; config overrides are refused
  → build_isolated_provider(config)  # OpenAICompatProvider
  → provider.chat_with_retry(…)      # policy retries only
  → AsyncOpenAI(base_url=…).chat.completions.create
  → _parse() → content, finish_reason, usage
  → contract.execute()               # timeout, cancellation, usage, classification
  → feature JSON/schema validation + server-side evidence verification
  → store draft / review state       # never auto-approved, never auto-published
```

Facts established by reading and by the mock's recorded requests:

* **Base URL** comes from the resolved `LLMConfig` (`effective_url` or
  `base_url`), passed to the SDK client — not from an environment variable read
  at request time.
* **Model and key** come from the same snapshot; the gate refuses a model that
  differs from the operator-approved one before any call.
* **Protocol**: OpenAI chat completions, `response_format={"type":"json_object"}`
  where supported, bounded `max_tokens`, no tools, no images.
* **Retries**: `PROVIDER_MAX_RETRIES = 1`. Observed: a 429 is retried once (two
  requests); 401, 403 and 500 are not retried.
* **Timeouts**: practice `GENERATION_TIMEOUT_SECONDS = 90`; the course adapter
  wraps the call in `asyncio.timeout(120)` and the contract allows 120 for both
  course purposes.
* **Usage**: the provider parser already produced token counts, but the factory
  returned only text, so the contract always estimated. Fixed below.
* **Validation**: practice uses a strict pydantic schema (`extra="forbid"`);
  course generation normalises modules/objectives/concepts/blocks and verifies
  every citation against the pinned document and page.

### Testability changes (small, backward compatible)

1. `deeptutor/services/llm/types.py` — new `CompletionOutcome`
   (`finish_reason`, `usage`), mirroring the existing `StreamOutcome`.
2. `deeptutor/services/llm/factory.py` — optional `outcome=` on
   `complete_with_config`, filled from the parsed response. No default changed.
3. `deeptutor/learning/generation_contract.py` — optional `provider_usage`
   callback on `execute`; provider counts are used when well-formed, otherwise
   the record stays character-estimated. No signature was made mandatory.
4. `deeptutor/learning/question_drafting.py` and
   `deeptutor/learning/course_factory/generator.py` — adapters keep
   `last_usage` and the practice gate passes it to the contract.

### Defect found and fixed while exercising the adapter

Every HTTP failure was flattened by the provider into
`LLMResponse(content="Error: …", finish_reason="error")`, discarding the status.
The factory then raised a `RuntimeError` from the content, so **401, 403, 429 and
500 all reached the learning features as `generation_error`**.

Fix, at the seam that lost the information:

* `LLMResponse` gained `error_status` (default `None`).
* `_handle_error` carries the exception's HTTP status onto the response.
* `_complete_with_resolved_config` maps 401/403 to `LLMAuthenticationError` and
  429 to `LLMRateLimitError` with a content-free message.

Observed after the fix: 401/403 → `provider_unavailable`; 429 →
`provider_rate_limited`; 5xx → `generation_error`. The 5xx code remains generic:
the feature vocabulary has no transient-server code, and inventing one would
change UI-facing strings, so that gap is recorded rather than papered over.

## 3. Local mock endpoint architecture and isolation

`deeptutor/learning/tests/mock_provider.py` — test-only, not a product endpoint.

* Binds `127.0.0.1` on an ephemeral port in a daemon thread.
* Requires the exact `Authorization: Bearer` value installed by the test; any
  other value gets 401.
* Serves `POST /v1/chat/completions` with the OpenAI response envelope.
* Builds grounded payloads from the `<source … page="N">` blocks the adapter
  actually sent, so a quote it returns is a real substring of a page that was
  in the request. Purpose is detected from the requested schema.
* Modes: `grounded`, `no_usage`, `missing_fields`, `extra_fields`,
  `bad_citation`, `unsent_page`, `invalid_json`, `http_401/403/429/500`, plus a
  configurable delay for timeout/cancellation.
* Records **metadata only**: path, model, whether the bearer matched, prompt
  character count, page-block count, `response_format` presence, `max_tokens`,
  stream flag, and the *names* of any identity fields it saw. It never stores
  prompt text, source text, the key or a learner identifier.

Isolation is structural: nothing in production configuration can select it. The
gate still requires the operator's env switch, and the mock exists only as an
import from a test module. No development endpoint or production fallback was
added.

## 4. Evidence that the configured adapter was actually invoked

Every vertical test asserts the recorded request, not just the result:

* path ends with `/chat/completions`;
* `model == "mock-verified-model"` (the approved model);
* `authorization_ok is True` (the exact bearer was accepted);
* `has_response_format is True`, `stream is False`, `max_tokens` non-zero;
* `page_blocks` equals the pages the feature chose to send (2 for practice, 3
  for the outline).

A validator-only test could not produce those records. The mock refuses a
missing or wrong bearer, so a bypassed adapter would fail immediately.

## 5. Successful vertical tests

Command:
`.venv/Scripts/python.exe -m pytest deeptutor/learning/tests/test_configured_provider_conformance.py -q -p no:cacheprovider`

Result: **21 passed, exit 0** (29.11 s).

| Purpose | What ran | Observed result |
| --- | --- | --- |
| `practice_draft` | Real service → adapter → mock → strict schema → evidence check → draft store → `approve_draft` → `practice.start` | 2 drafts in `needs_review`, evidence present; approval re-verified the quote server-side (`quote_matched: True`) and published one item with `origin="learner_approved_ai_draft"`. The draft records **are** persisted immediately in the review state; the learner-available `PracticeItem` is what does not exist until approval. |
| `course_outline` | Real `create_course` → `generate_outline` → adapter → mock → module/evidence normalisation | 3 modules, every stored citation `verified`, state `outline_needs_review`; `approve_outline` still required. |
| `course_lesson` | Approve structure/outline → `generate_lessons` (one call per module) → adapter → mock | One outline call plus three lesson calls; lessons `needs_review`, every block cited, no publication; `learner_view` raises `CourseFactoryNotFound`. |

Draft→review→approval and the course review gate were preserved; no grading or
publication shortcut was added.

## 6. Failure, timeout, cancellation, retry and idempotency

| Scenario | Observed behavior |
| --- | --- |
| Valid JSON | Parsed, validated, persisted/review state as above. |
| Missing required fields | `generation_failed`, content-free code, no drafts stored. |
| Unexpected fields | Rejected by the strict practice schema; nothing stored. |
| Invalid JSON | `generation_failed`, nothing stored. |
| Invalid citation (quote not on the page) | All items rejected → `no_valid_drafts`; no draft. |
| Citation from an unsent page (99) | `no_valid_drafts`; server-side check, not model trust. |
| HTTP 401 / 403 | `provider_unavailable`; one request; no key or provider body in the payload. |
| HTTP 429 | `provider_rate_limited`; two requests (one policy retry). |
| HTTP 5xx | `generation_error`; one request; not blindly retried. |
| Connection refused | `generation_failed`, safe code; no partial draft. |
| Timeout (0.2 s cap, 5 s delay) | `generation_timeout`; usage record `outcome="failed"`, category `generation_timeout`; bounded, no hanging request. |
| Cancellation | `CancelledError` propagates; no draft and no batch stored. |
| Missing usage metadata | `output_tokens=None`, `total_tokens=None`, `tokens_estimated=True` — no invented counts. |
| Valid usage metadata | 111 / 22 / 133 mapped, `tokens_estimated=False`. |
| Provider error body | Body contains a canary and a fake live key; neither appears in the returned result. |
| Idempotency | Same `request_id` twice → second call `replayed=True`, same draft ids, **one** provider request, two drafts stored. |

Retry policy was observed, not changed: the only duplicate request in the matrix
is the single 429 retry the existing policy already performs.

## 7. Privacy and source boundary

* Practice request: 2 page blocks, 1,578 prompt characters — inside the existing
  **1 document / 3 pages / 12,000 characters** limit. The cap is applied in
  `build_request` through `contract.source_context`, before the request leaves.
* Recorder identity check: no `learner_id`, `account_id`, `user_id`, `email`,
  `path_id`, `next_review_at`, `mastery_levels`, `repetition_states` or
  `assessment_history` field name appeared in the practice prompt.
* Course generation was inspected separately: it composes a retrieval pack, not
  the practice request, and its **24 pages / 120,000 characters** declaration is
  unchanged. This phase did **not** decide that unresolved policy question.
* Source text is fenced as untrusted data (`untrusted_block` neutralises a
  closing tag); a page cannot add attributes or close its own block.
* Prompt injection cannot override server-side verification: citations are
  re-checked against the pinned page during approval, and mastery/attempt state
  is untouched by generation.
* The recorder stores counts and matched field *names* only, never page text, so
  it cannot become a logging channel for source content.

## 8. Usage and cost telemetry

Before this phase, provider usage was parsed and then discarded for non-streamed
calls. The `CompletionOutcome` seam now carries `finish_reason` and `usage` from
the parser to the shared contract.

* Reported usage is used only when both prompt and completion counts are
  well-formed non-negative integers; a single missing side falls back to the
  estimate and keeps `tokens_estimated=True`.
* `estimated_cost` stays `None` with no operator-supplied prices. No price was
  guessed or added.
* The mock's 111/22/133 counts are **test data**; they are not a cost model.
* Provider, model, purpose (`practice_draft`), attempts (1), duration and
  outcome (`succeeded`) are all present in `generation_usage`.

## 9. Readiness before and after

Both feature status endpoints are configuration-only and contact no provider.
After a fully successful mock run:

* `drafting_status()["ready_for_production"] is False`;
* `endpoint_verified`, `test_request_passed`, `approved_for_production`,
  `ready_for_production` all remain `false`;
* `gen.status()["ready_for_production"] is False`, with
  `approved_for_production` false.

There is therefore no path by which a loopback success promotes a readiness rung.
The deterministic generator stays test-only; the mock server is test-only; no
production boot path accepts either.

## 10. Automated evaluation

Existing harnesses were run unchanged; their semantics (`cf-eval.v1`,
`qd-eval-corpus.v1`) were not altered.

```
.venv/Scripts/python.exe -m deeptutor.learning.drafting_eval course --out .tmp-445-eval/course
→ 9 cases, 9 passed, automated_gate "pass", exit 0

.venv/Scripts/python.exe -m deeptutor.learning.drafting_eval run --generator fake --out .tmp-445-eval/drafts
→ exit 0
```

Practice evaluation (fake generator, deterministic and offline):

| Language | Questions | Code-passed | Gate |
| --- | --- | --- | --- |
| en | 17 | 17 | needs_native_review |
| de | 15 | 15 | fail |
| de-AT | 15 | 15 | fail |
| fr | 15 | 15 | fail |
| pl | 15 | 15 | fail |
| fa-IR | 17 | 0 | fail |
| uk | 17 | 0 | fail |
| zh | 15 | 0 | fail |

These statuses describe the deterministic fixture generator against the rubric
(script checks and native-review requirements); they are **not** a quality score
for any model.

The adapter-level scenarios the harness does not model (missing usage, simulated
provider failure, malformed response) are covered deterministically by the 21
conformance tests instead. The harness was not extended because duplicating the
mock inside it would add a second fixture surface without new coverage.

## 11. Regression results

**Backend:** `pytest deeptutor/learning/tests tests/e2e_fixtures -q` —
first run: 1,443 passed, 1 failed. The failure was phase-introduced: an existing
assertion compared the exact `complete_with_config` kwargs and did not expect the
new `outcome` sink. The assertion was updated to consume `outcome` explicitly;
the focused rerun passed 22/22. Final full-run result: **1,444 passed, 1 warning,
exit 0 (143.49 s)**.

**Frontend:** no frontend file and no shared API contract was changed, so
`npm run typecheck`, `npm run lint` and `npm run build` were not run in this
phase. They remain at the Phase 4.44 verified state (typecheck/lint/build 0).
This is a scope statement, not a new verification.

**Six-suite live acceptance:** `bash scripts/e2e/run_live_acceptance.sh --all`
— **6/6 mandatory suites passed, 47/47 tests, exit 0**
(run root `.tmp-e2e-homes/run-20261108T125040Z-5684`; per-suite:
authentication 35 s, tutor-practice 54 s, source-to-course-adaptive 260 s,
mastery-progression 42 s, course-factory-practice-authoring 167 s,
chat-practice). Hosted GitHub Actions remains NOT VERIFIED.

**Inherited failures (not hidden, not relabelled):** session-store 56 passed /
6 failed / 1 skipped; Node 1,453 passed / 11 failed; ESLint 0 errors / 57
warnings. These are the Phase 4.44 baseline; this phase did not fix them and does
not claim they are fixed.

**NOT VERIFIED:** hosted GitHub Actions; Node 22; any real provider endpoint;
credential presence; model identity; production approval.

**Final worktree:** 0 staged, 57 modified tracked, 559 untracked (`-uall`),
616 entries total. Against the baseline that is a net +4 modified tracked files
(53 → 57) and +16 untracked entries (543 → 559): the two new test modules, this
report, and the raw run artifacts (`.phase445_learning*.log`,
`.phase445_acceptance.log`, `.tmp-445-eval/`,
`.tmp-e2e-homes/run-20261108T125040Z-5684/`). Every one of the 53 pre-existing
modified files and every pre-existing untracked file is still present; nothing
was reverted, staged or committed.

Files changed by this phase (7 tracked edits, 2 new test modules, 1 report):

| File | Change |
| --- | --- |
| `deeptutor/services/llm/types.py` | `CompletionOutcome` |
| `deeptutor/services/llm/factory.py` | optional `outcome`, status-aware failure mapping |
| `deeptutor/services/llm/provider_core/base.py` | `LLMResponse.error_status` |
| `deeptutor/services/llm/provider_core/openai_compat_provider.py` | carry HTTP status on error responses |
| `deeptutor/learning/generation_contract.py` | `provider_usage` mapping in `execute` |
| `deeptutor/learning/question_drafting.py` | adapter usage capture, contract wiring |
| `deeptutor/learning/course_factory/generator.py` | adapter usage capture |
| `deeptutor/learning/tests/test_question_drafting.py` | assertion accounts for the outcome sink |
| `deeptutor/learning/tests/mock_provider.py` | **new** loopback test provider |
| `deeptutor/learning/tests/test_configured_provider_conformance.py` | **new** 21-test conformance suite |

## 12. Remaining known failures and NOT VERIFIED items

* 5xx failures classify as the generic `generation_error`; no transient-server
  code exists in the feature vocabulary. Changing it is a product/UI decision.
* The provider still embeds the raw error body in `LLMResponse.content` for
  generic failures. Learning features never persist or return that string (the
  conformance test asserts the canary and fake key are absent from results), but
  a future consumer that logs exception messages must not trust it.
* Mock usage is synthetic; real token accounting, pricing and budget enforcement
  are unverified.
* Real provider compatibility (Mistral/OpenAI/Anthropic wire details, streaming,
  refusal shapes, JSON-mode guarantees) is unverified.
* Hosted CI and Node 22 were not exercised in this environment.

## 13. Product-owner decision register

All five remain **unresolved**. The Phase 4.44 recommendations are repeated only
as recommendations.

### A. Deployment strategy — UNRESOLVED
Cloud-first, local-first or hybrid. Recommendation (4.44): cloud-first for the
MVP, with local inference as a later option.

### B. Provider/model — UNRESOLVED
Mistral Large 4, OpenAI GPT-6.1 Terra, Anthropic Claude Sonnet-class, or another
evaluated option. Recommendation (4.44): Mistral Large 4 for the MVP, with
GPT-6.1 Terra (EU residency) as the evaluated alternative.

For Mistral Large 4 the following must stay distinct until verified:

* **Published standard list pricing** — read from the provider's price page at
  purchase time; no figure is asserted here.
* **10 % regional inference uplift** — applies to regional inference; it is not
  part of the standard list price.
* **Exact model on the EU regional endpoint** — NOT VERIFIED. The existence of
  `api.eu.mistral.ai` does not establish that this model is served there.
* **ZDR eligibility and approval** — eligibility must be confirmed and approved;
  NOT VERIFIED.
* **Control-plane metadata** — regional inference does not by itself make all
  control-plane metadata regional.

### C. Data residency and privacy — UNRESOLVED
Whether uploaded documents may leave the deployment, required processing region,
retention/ZDR, DPA and subprocessors, deletion policy, and the Course Generation
page/character cap. The practice limit (1 document / 3 pages / 12,000 chars) and
the course declaration (24 pages / 120,000 chars) are preserved as-is; the
24-page question is **not** decided here.

### D. Budget — UNRESOLVED
Monthly ceiling, per-request ceiling, and the hard refusal behavior at the limit.
No price, budget or usage limit was added.

### E. Routing and fallback — UNRESOLVED
Single provider or approved multi-provider routing, and the exact
privacy-equivalent fallback rules. No routing or fallback was implemented.

## 14. Confirmation

* **No provider was selected.** The only endpoint contacted was
  `127.0.0.1`, in-process, test-only.
* **No credentials were added.** The mock's bearer is a literal fixture value,
  not a credential and not a secret.
* **No external provider was called.** No Mistral, OpenAI, Anthropic or other
  outbound request was made; no DNS or network egress occurred.
* **Production generation remains unavailable.** `configured-llm` still requires
  the operator env switch, an approved model and approved languages; readiness
  rungs stay false; deterministic and mock generators remain test-only.

Stop point reached: local adapter conformance is proven. Real-provider activation
must wait for decisions A, B, C, D and E.

---

## Errata (added by Phase 4.46, historical text preserved)

Two reporting inconsistencies in the original Phase 4.45 text are corrected here
rather than by rewriting the record above.

1. **Practice approval wording.** §5 said both that two drafts existed in
   `needs_review` and that "nothing was stored before approval". The accurate
   statement: the `QuestionDraftBatch` and its `QuestionDraft` records are
   persisted immediately with status `needs_review`; no learner-available
   `PracticeItem` is created until `approve_draft` succeeds. The implementation
   was already correct; only the sentence was wrong.
2. **Tracked file count.** The phase changed **7 tracked files**, which the
   summary line states correctly. The table below it lists eight tracked-looking
   paths because `deeptutor/learning/generation_contract.py` was already an
   untracked file created in Phase 4.44, not a file this phase modified. Final
   Phase 4.45 state was therefore 7 modified tracked files plus 3 untracked
   additions (`generation_contract.py`, `mock_provider.py`,
   `test_configured_provider_conformance.py`) and this report.

No historical test outcome, count or command was altered.
