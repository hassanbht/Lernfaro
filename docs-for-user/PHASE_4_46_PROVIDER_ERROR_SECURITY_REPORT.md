# Phase 4.46 — Provider Error Isolation, Reliability & Security Hardening

**Status:** implemented and locally verified. No real provider was selected, no
credential was added, no external request was made, and production generation
remains unavailable.

**What changed:** a provider error body can no longer become application
content. Failures now carry only an HTTP status and a provider-neutral internal
category; the raw body, exception text and exception chain stop at the provider
boundary. The existing public feature codes are unchanged.

---

## 1. Repository verification and Git baseline

The request named `C:\Kplus_Project\DeepTutor-Product`, while Phase 4.45 recorded
`D:\Project\DeepTutor-Product`. Verified before editing:

| Check | Result |
| --- | --- |
| `C:\Kplus_Project\DeepTutor-Product` | **does not exist** (`ls: cannot access '/c/Kplus_Project'`) |
| Open workspace | `D:\Project\DeepTutor-Product` |
| `git rev-parse --show-toplevel` | `D:/Project/DeepTutor-Product` |
| `git rev-parse --git-dir` | `.git` |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| `origin` | `git@github-personal:hassanbht/SmartTutor.git` |
| `upstream` | fetch `https://github.com/HKUDS/DeepTutor.git`; push sentinel `https://invalid.invalid/DO-NOT-PUSH.git` |
| Staged | 0 |
| Modified tracked | 57 |
| Untracked (`-uall`) | 559 |
| Total entries | 616 |

The designated `C:` path is absent on this machine; the open checkout matches the
Phase 4.45 branch, HEAD, remotes and worktree exactly. No workspace was
switched, no files were copied between checkouts, and no alternative repository
was selected. All pre-existing modifications and untracked artifacts remain.

No reset, clean, force checkout, broad restore, staging, commit, amend, rebase,
merge, cherry-pick or push was performed. `develop/`, remotes, sentinels,
credentials and global Git configuration were not touched.

## 2. The provider error path audited

`HTTP response → SDK exception → provider error handler → LLMResponse → shared
factory → generation contract → feature service → API response and logs`

Files read and traced:

* `deeptutor/services/llm/types.py`
* `deeptutor/services/llm/factory.py` (non-stream and stream paths)
* `deeptutor/services/llm/provider_core/base.py` (retry loop, error flattening)
* `deeptutor/services/llm/provider_core/openai_compat_provider.py`
* `deeptutor/services/llm/provider_core/anthropic_provider.py`
* `deeptutor/services/llm/provider_core/azure_openai_provider.py`
* `deeptutor/services/llm/provider_core/sdk_bridge.py`
* `deeptutor/services/llm/provider_core/openai_codex_provider.py`
* `deeptutor/services/llm/provider_core/claude_code_provider.py`
* `deeptutor/services/llm/provider_core/codebuddy_provider.py`
* `deeptutor/services/llm/provider_core/github_copilot_provider.py`
* `deeptutor/services/llm/error_mapping.py`, `exceptions.py`, `metrics.py`
* `deeptutor/runtime/agentic/client.py` (the consumer that rebuilt an exception
  from error text)
* `deeptutor/api/routers/mastery_practice.py`, `.../course_factory.py`
* `deeptutor/learning/generation_contract.py`, `question_drafting.py`,
  `course_factory/generator.py`

## 3. Where raw provider content leaked

| Location | Leak |
| --- | --- |
| `openai_compat_provider._handle_error` | up to 500 chars of the response body (or `str(exc)`) into `LLMResponse.content` |
| `base._call_with_retry` | `content=f"Error calling LLM: {exc}"` on any escaping exception |
| `anthropic_provider._handle_error` | response body / exception text into `content` |
| `azure_openai_provider._handle_error` | response body / exception text into `content` |
| `sdk_bridge._consume_messages` | SDK result text into `content` |
| `openai_codex_provider` | `CodexHTTPError` / `CodexAuthError` / generic exception text into `content` |
| `claude_code_provider._friendly_error` fallback | `f"Error calling Claude Code: {message}"` (raw exception) |
| `codebuddy_provider._friendly_error` fallback | `f"Error calling CodeBuddy: {message}"` (raw exception) |
| `factory._complete_with_resolved_config` | exception message built from `response.content` |
| `factory` exception branch | `raise map_error(exc) from exc` exposed the provider exception chain |
| `base._call_with_retry` retry log | `(response.content or "")[:120]` in the warning |
| `runtime/agentic/client.py` | rebuilt an operator exception from `response.content` |
| `github_copilot_provider` validation | surfaced `response.content` in a `RuntimeError` |

Provider error bodies are attacker-influenced input: they can echo the prompt,
the source document, the key or the learner's request. Anything that turns them
into `content`, a message, a log line or a chained exception is a content
channel.

## 4. Sanitization changes

1. **`LLMResponse`** (`provider_core/base.py`) — `content` is now `None` for
   every failure. Two metadata fields added: `error_category` (internal,
   provider-neutral) and `error_hint` (a short, locally-authored sentence only).
2. **`base._call_with_retry`** — produces a failure response with `content=None`,
   status and category; the retry warning logs `status=` and `category=` only.
3. **OpenAI-compatible / Anthropic / Azure** — `_handle_error` no longer reads
   `body`, `doc` or `response.text`; it records status and category. Empty-choice
   responses become `provider_invalid_response`; stream stalls become
   `provider_timeout` with a fixed hint.
4. **SDK bridge** — error results keep only `provider_invalid_response` and a
   fixed hint.
5. **Codex** — HTTP errors carry status + category; a locally-authored
   dead-refresh message is surfaced as a safe hint; generic failures carry only
   `provider_unknown`.
6. **Claude Code / CodeBuddy** — friendly text no longer interpolates the raw
   exception; the message is a fixed sentence, and the category comes from
   `classify_provider_failure`.
7. **Factory** — `_provider_failure` builds the exception from category + status
   with `raise … from None`; `_escaped_failure` wraps an escaping exception with
   a generic message and `from None`. An egress refusal (`ExternalProviderDenied`)
   is re-raised unchanged with its chain suppressed. The stream path uses the
   same helpers.
8. **Agentic client** — reads `error_hint` and `error_status` instead of error
   text, so transport retry classification no longer depends on provider content.
9. **Telemetry** — `GenerationUsage` gained `provider_category` and
   `http_status`; `execute` reads them from the exception (`http_status` first,
   because typed exceptions hardcode 401/408).

## 5. Internal taxonomy and public mapping

Defined once in `deeptutor/services/llm/error_mapping.py` and used by every
provider handler. Classification reads only the exception type, the HTTP status
and the class name — never the message or body.

| Internal category | Condition | Public feature code (unchanged) |
| --- | --- | --- |
| `provider_authentication` | 401 | `provider_unavailable` |
| `provider_permission` | 403 | `provider_unavailable` |
| `provider_rate_limit` | 429 | `provider_rate_limited` |
| `provider_server_error` | 5xx | `generation_error` |
| `provider_timeout` | 408, 504, timeout type | `generation_timeout` |
| `provider_connection` | connection type/name | `generation_error` |
| `provider_invalid_response` | unusable successful response | feature code (`generation_error`/`no_valid_drafts`) |
| `provider_rejected_request` | other 4xx | `generation_error` |
| `provider_unknown` | unclassifiable | `generation_error` |

5xx deliberately keeps the existing public `generation_error`: no UI string or
frontend contract changed. The internal `provider_server_error` is recorded in
telemetry, which is what the Phase 4.45 report said was missing.

## 6. HTTP status matrix — measured

Command: focused isolation suite (below), calling the real factory with
`max_retries=1, retry_delay=0` against the loopback mock.

| Status | Internal category | Exception | Public code | Attempts |
| --- | --- | --- | --- | --- |
| 400 | `provider_rejected_request` | `LLMAPIError` | `generation_error` | 1 |
| 401 | `provider_authentication` | `LLMAuthenticationError` | `provider_unavailable` | 1 |
| 403 | `provider_permission` | `LLMAuthenticationError` | `provider_unavailable` | 1 |
| 408 | `provider_timeout` | `LLMTimeoutError` | `generation_timeout` | 1 |
| 429 | `provider_rate_limit` | `LLMRateLimitError` | `provider_rate_limited` | 2 |
| 500 | `provider_server_error` | `LLMAPIError` | `generation_error` | 1 |
| 502 | `provider_server_error` | `LLMAPIError` | `generation_error` | 1 |
| 503 | `provider_server_error` | `LLMAPIError` | `generation_error` | 1 |
| 504 | `provider_timeout` | `LLMTimeoutError` | `generation_error`* | 1 |

\* 504 reaches the feature as `generation_timeout`; the contract records the
observed `http_status=504` even though the typed timeout class hardcodes none.

`error.__cause__ is None` and `error.__suppress_context__ is True` for every row;
no provider exception chain survives.

## 7. Canary proof

The mock's error bodies now contain a fake key, fake bearer, fake email, fake
learner id, a source-document fragment and a prompt fragment. Isolation tests
assert their absence from:

1. `LLMResponse.content` (asserted `None`) and `error_hint`/`error_category`.
2. Exception `str`, `repr` and `args`.
3. Exception causes (`__cause__ is None`, `__suppress_context__ is True`).
4. The feature result payload (`generation_usage`, batch error code).
5. Feature logs (`caplog`) and all loguru records captured during the call —
   including the retry warning that used to print response text.
6. The usage record.
7. Persisted practice-store files walked from disk, byte-decoded.
8. Course/practice artifacts: no draft, batch or item is created on failure.

## 8. Retry and idempotency

* 429 is the only status retried: two HTTP attempts, bounded by
  `PROVIDER_MAX_RETRIES = 1`.
* 400, 401, 403, 408, 500, 502, 503, 504 each make exactly one attempt.
* Authentication failures are never retried; malformed JSON is never retried.
* A failed request stores no draft, batch item, practice item or attempt.
* Repeating the same `request_id` after a failure calls the provider again (the
  request never completed) and still stores no learning artifact; no duplicate
  draft or practice item can be created.
* Timeout remains bounded by the contract (0.2 s cap exercised against a 5 s
  delay), producing `generation_timeout` with no invented provider category.

No retry was added, widened or removed in this phase.

## 9. Usage and observability

`generation_usage` now records, for a failure:

* `provider_category` — internal taxonomy above;
* `http_status` — the observed HTTP status, or `null` when there was none
  (contract timeout, local cancellation);
* `error_category` — the existing public feature code;
* `purpose`, `provider_id`, `model_id`, `attempts`, `duration_ms`, `outcome`.

It never records prompt text, source text, provider bodies, authorization
headers, learner identifiers, emails or raw exception strings. Missing metadata
stays `null`/empty; token counts and prices are unchanged from Phase 4.45 (no
price was invented).

## 10. Readiness

Unchanged before and after: `endpoint_verified`, `test_request_passed`,
`approved_for_production` and `ready_for_production` remain false. Only the
loopback mock was contacted. Deterministic and mock generators remain test-only;
no production boot path accepts them.

## 11. Phase 4.45 report errata

Added to the end of the Phase 4.45 report without rewriting its history:

1. **Practice approval wording.** Draft records (`QuestionDraftBatch` and
   `QuestionDraft`) are persisted immediately with status `needs_review`; no
   learner-available `PracticeItem` exists until `approve_draft`. The original
   sentence "nothing was stored before approval" was wrong only in that wording.
2. **Tracked file count.** Seven tracked files were changed, as stated. The file
   table lists eight tracked-looking paths because
   `deeptutor/learning/generation_contract.py` was already untracked (created in
   Phase 4.44). No count or test outcome was altered.

## 12. Regression and acceptance results

| Gate | Command | Result |
| --- | --- | --- |
| Focused isolation + conformance | `pytest deeptutor/learning/tests/test_provider_error_isolation.py deeptutor/learning/tests/test_configured_provider_conformance.py -q` | **53 passed**, exit 0 (47.88 s) |
| Provider boundary + agentic consumer | `pytest tests/services/llm/test_factory_provider_exec.py tests/services/llm/test_openai_codex_oauth_provider.py tests/services/llm/test_provider_retry_classification.py tests/core/test_agentic_client_provider_kwargs.py -q` | **102 passed**, exit 0 (4.37 s) |
| Backend learning + fixtures | `pytest deeptutor/learning/tests tests/e2e_fixtures -q` | **1,476 passed**, exit 0 (143.84 s) |
| Course evaluation | `python -m deeptutor.learning.drafting_eval course --out .tmp-446-eval/course` | **9/9 cases**, gate `pass`, exit 0 |
| Practice evaluation | `python -m deeptutor.learning.drafting_eval run --generator fake --out .tmp-446-eval/drafts` | exit 0 (unchanged per-language table) |
| Six-suite live acceptance | `bash scripts/e2e/run_live_acceptance.sh --all` | **6/6 suites, 47/47 passed**, exit 0 (681 s, run `20261108T132727Z-6451`) |

The first backend run produced one failure:
`test_v2_migration.py::test_process_concurrent_initialization_creates_one_archive`
with `PermissionError: [Errno 13] Permission denied` on a concurrent archive
`flush()` — Windows file-lock contention in a module untouched by this phase.
Re-run alone: **1 passed in 2.72 s, exit 0**. A clean full re-run of the same
command then produced **1,476 passed, 0 failed, exit 0**. Both runs are recorded;
the flake is not relabelled as a pass of the first run.

Frontend gates were not run: no frontend file or HTTP API contract changed. The
last frontend verification remains Phase 4.44.

## 13. Inherited failures and NOT VERIFIED

* Inherited and unchanged: session-store 56 passed / 6 failed / 1 skipped;
  Node 1,453 passed / 11 failed; ESLint 0 errors / 57 warnings.
* The concurrent-archive `PermissionError` occurred once in the first full
  backend run; the isolated rerun passed (2.72 s) and the clean full rerun was
  1,476 passed / 0 failed.
* **NOT VERIFIED:** hosted GitHub Actions, Node 22, any real provider endpoint,
  credential presence, model identity, real token/cost accounting, production
  approval.
* The real providers' wire details (Anthropic/Azure/Codex/CLI) were changed at
  the shared error boundary but exercised only through their existing unit tests,
  not against live endpoints.

## 14. Final worktree

```
branch  feat/phase-4.19-visual-tutor-foundation
HEAD    159ca107d29c826783a3c9a8a64b9862471c1bdf
staged  0
modified tracked  69
untracked (-uall) 576
total entries     645
```

Baseline before this phase was 57 modified / 559 untracked / 616 entries, 0
staged. The growth is this phase's ~20 tracked edits plus its new test module,
report and run logs; every pre-existing modification and untracked artifact is
still present. Nothing is staged, committed or pushed. The full per-file list is
in `.tmp-446-eval/status2.txt`; the tracked files this phase touched are in the
table below.

Changed by this phase:

| File | Change |
| --- | --- |
| `deeptutor/services/llm/error_mapping.py` | internal taxonomy + `classify_provider_failure` |
| `deeptutor/services/llm/provider_core/base.py` | `content=None`, `error_category`, `error_hint`; sanitized retry log |
| `deeptutor/services/llm/provider_core/openai_compat_provider.py` | body-free handler; stall/empty-choice categories |
| `deeptutor/services/llm/provider_core/anthropic_provider.py` | body-free handler; stall category |
| `deeptutor/services/llm/provider_core/azure_openai_provider.py` | body-free handler; stall category |
| `deeptutor/services/llm/provider_core/sdk_bridge.py` | body-free error result |
| `deeptutor/services/llm/provider_core/openai_codex_provider.py` | status/category, safe hint, no raw text |
| `deeptutor/services/llm/provider_core/claude_code_provider.py` | fixed hint, no raw interpolation |
| `deeptutor/services/llm/provider_core/codebuddy_provider.py` | fixed hint, no raw interpolation |
| `deeptutor/services/llm/provider_core/github_copilot_provider.py` | uses hint/category, not content |
| `deeptutor/services/llm/factory.py` | content-free exceptions, `from None`, stream parity |
| `deeptutor/runtime/agentic/client.py` | hint/status instead of error text |
| `deeptutor/learning/generation_contract.py` | `provider_category`, `http_status` telemetry |
| `deeptutor/learning/tests/mock_provider.py` | canaries + full status set (untracked since 4.45) |
| `deeptutor/learning/tests/test_provider_error_isolation.py` | **new** 32-test isolation suite |
| `tests/services/llm/test_factory_provider_exec.py` | expects content-free exception |
| `tests/services/llm/test_openai_codex_oauth_provider.py` | expects `error_hint` |
| `tests/services/llm/test_provider_retry_classification.py` | exception-derived failures have no content |
| `docs-for-user/PHASE_4_45_CONFIGURED_PROVIDER_CONFORMANCE_REPORT.md` | errata appended |
| `docs-for-user/PHASE_4_46_PROVIDER_ERROR_SECURITY_REPORT.md` | **new** this report |

## 15. Confirmation

* **No provider was selected.** The only endpoint contacted was `127.0.0.1`.
* **No credentials were added.** The mock bearer is a literal fixture value; the
  new canaries are obviously fake strings.
* **No external provider was called.** No outbound DNS or network request was
  made by this phase.
* **Production generation remains unavailable.** The `configured-llm` gate still
  requires the operator env switch, an approved model and approved languages;
  readiness rungs stay false.

**Implemented:** body isolation, taxonomy, telemetry fields, provider handlers,
retry-log sanitization, agentic consumer, tests, errata.
**Locally verified:** 53 focused tests, 102 provider/agentic tests, full backend
run, both evaluations, six-suite live gate (see §12).
**Externally verified:** none.
**NOT VERIFIED:** hosted CI, Node 22, real providers, credentials, production.
