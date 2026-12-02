# C19-R1 — Product E2E acceptance for Sub2API-Standalone

**Status:** protocol matrix and regressions pass; browser acceptance and the
20-step Course Factory workflow are **NOT_TESTED**, with the reason recorded.
**Date:** 2026-12-02
**Baseline:** `ed87c2bf82bc934fd31232cb0d10158fdf0d88f2` (`product/phase-0.5-preserve-product-layer`)
**Related:** `LERNFARO_C19R1_TEAM_SUB2API_IDENTITY.md`,
`LERNFARO_C19R1_LOCAL_SECURITY.md`, `LERNFARO_C19_SUB2API_ARCHITECTURE.md`.

## 1. What was exercised, and against what

| Layer | Real or double |
| --- | --- |
| Provider registry / `sub2api_standalone` spec | real Product code |
| OpenAI-compatible transport | real Product code (`openai_compat`) |
| Reservation pipeline (`reserve → mark_dispatch_intent → settle`) | real Product code, real SQLite ledger |
| Course Factory approval gate (`resolve_generator`) | real Product code |
| Course Factory generator + prompts | real Product code |
| Gateway HTTP endpoint | deterministic Sub2API-shaped double on loopback |
| Live Sub2API installation | **not used for any dispatch**; read-only probes only |
| Team build instance | started isolated, used for route/auth/health checks only |

No request reached a real provider account. `REAL_UPSTREAM_DISPATCH_ALLOWED`
remains `false`.

## 2. Protocol and failure matrix (P1–P22)

Suite: `tests/services/test_sub2api_protocol_matrix.py` (18 tests, all passing)
plus `tests/services/test_sub2api_provider.py` (22 tests, all passing).
Every row below ran against the loopback double; "reservation" describes the
real ledger state the same outcome produces.

| # | Case | Endpoint / transport | Expected | Actual | Reservation | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| P1 | Models discovery | `GET /v1/models`, Bearer | valid list | 200, `object=list`, ids captured | none (read-only) | **PASS** (double) / **BLOCKED** (live: 403 balance) |
| P2 | Non-streaming chat | `POST /v1/chat/completions` | content + usage | content + `prompt_tokens=11 completion_tokens=7` | `completed`, reported usage | **PASS** |
| P3 | Streaming chat | same, `stream=true` | deltas + usage | `"Deterministic streamed answer."`, usage 5/4 | `completed`, reported usage | **PASS** |
| P4 | Structured JSON | `response_format={"type":"json_object"}` | parseable JSON | JSON returned and parsed | `completed` | **PASS** |
| P5 | JSON Schema | `response_format={"type":"json_schema",…}` | schema forwarded verbatim | schema byte-identical on the wire | `completed` | **PASS** |
| P6 | Tool forwarding | `tools=[…]` | tools shipped, calls parsed | `tools` + `tool_choice=auto` sent; `finish_reason=tool_calls`, arguments parsed | `completed` | **PASS** |
| P7 | Invalid credential | Bearer wrong key | 401, no content | 401, `content=None`, `finish_reason=error` | not dispatched | **PASS** |
| P8 | Unsupported model | advertised-but-unserved model | 404 surfaced | 404, no content | not dispatched | **PASS** |
| P9 | HTTP 429 | gateway rate limit | 429 surfaced, no content | 429, `error_category=provider_rate_limit` | not settled as success | **PASS**, with finding below |
| P10 | HTTP 5xx | gateway fault | 5xx surfaced | 500, no content, single attempt | not settled as success | **PASS** |
| P11 | Timeout before dispatch | reservation only | released, zero charge | `failed_before_dispatch` → `released`, `settled_tokens=0` | released | **PASS** |
| P11b | Gateway deadline | `chat_stream`, 0.25 s bound | typed failure, no content | `finish_reason=error`, `error_category=provider_timeout`, `usage={}` | `timed_out` | **PASS** |
| P12 | Timeout after intent | reservation + `mark_dispatch_intent` | full reservation held | `held_conservative`, `settled_tokens=150/150`, `reserved_conservative` | held | **PASS** |
| P13 | Stream interruption | connection closed before `[DONE]` | never reports usage | no `prompt_tokens`/`completion_tokens` observed | conservative | **PASS** |
| P14 | Missing usage fields | 200 without `usage` | charged, flagged estimated | `settled`, `estimated=1`, charged at reserved amount | settled/estimated | **PASS** |
| P15 | Duplicate request | same idempotency key twice | one reservation | `deduplicated=true`, same id, one row | single row | **PASS (Product)** / see finding |
| P16 | Application restart | reopen the ledger | state persists | settled row intact with provider numbers | settled | **PASS** |
| P17 | Concurrent dispatches | 8 threads, distinct keys | 8 distinct rows | 8 reservations, no lost update | 8 × reserved | **PASS** |
| P18 | Provider configuration change | rebuild with new base URL | new URL used verbatim | `_effective_base` changes, never rewritten | n/a | **PASS** |
| P19 | Denied unapproved model | `resolve_generator` | refused before any dispatch | `approved_model_missing`, **0 gateway requests** | none | **PASS** |
| P20 | Secret masking | catalog API boundary | key masked | `***`, raw key absent from payload | n/a | **PASS** |
| P21 | Usage attribution | bound owner context | row on that owner | `user_id` = bound owner, provider/model/parent recorded | settled | **PASS** |
| P22 | No duplicate settlement | settle twice | second is a no-op | second returns `False`, tokens unchanged (10) | settled once | **PASS** |

### Finding — a 429 reaches the wire twice

`_create_with_key_rotation()` retries once on 429 even with a single configured
key (`attempts = max(2, len(self._key_pool))`). A deterministic probe recorded
**two identical `POST /v1/chat/completions`** in the same millisecond for one
call (`D:\AI\release-validation\c19r1\probe_429.py`). The duplicate is issued by
the shared OpenAI-compatible transport, so it affects every provider using it;
it is **not** introduced by C19.

Consequence for this phase: "retry suppression" cannot be claimed to hold at the
transport layer. Product accounting still records one reservation for the call,
so a 429 that reaches the upstream twice is not separately metered. This is
recorded as a gap to fix deliberately (per-provider), not silently in C19-R1.

## 3. Course Factory

### Verified (generator path through the real Sub2API transport)

Script `D:\AI\release-validation\c19r1\e2e_course_factory.py`, isolated home:

| Step | Result |
| --- | --- |
| Administrator approves provider (`configured-llm`) | approved |
| Administrator approves model | `gpt-4o-mini`, languages `('en',)` |
| Outline generated via `sub2api_standalone` | `Photosynthesis`, 2 modules |
| Evidence pages passed as fenced source data | yes (page 12, `bio-ch4`, section `s1`) |
| Lesson generated via the same provider | `Light reactions`, 2 objectives |
| Provider usage captured | `prompt_tokens=321 completion_tokens=123 total_tokens=444` |
| Routes used | `POST /v1/chat/completions` only, model `gpt-4o-mini` |
| Overall | **PASS** |

### Not tested (exact limitation)

Steps 3–5 (course author login, course creation through the API, source upload)
and 8, 11–20 (outline approval, lesson approval/publish, pre-publication
practice refusal, practice draft, learner access, ledger review in the admin UI,
restart persistence of the course) are **NOT_TESTED**. They require the Product
HTTP/web stack with an authenticated browser session; no such stack was started
in this phase, and the running `deeptutor` container belongs to a different
installation (`D:\AI\integration\lernfaro`) and was not disturbed.

Lesson schema validation was not run through the Product's validator; the run
asserted JSON parses and carries the expected keys only.

## 4. Regression results (this phase)

| Suite | Scope | Result |
| --- | --- | --- |
| `tests/services/test_sub2api_protocol_matrix.py` | P1–P22 matrix | **18 passed** |
| `tests/services/test_sub2api_provider.py` | C19 provider surface | **22 passed** |
| Provider regression bundle (11 files: registry, probe, edit, retry classification, runtime config, C19 + matrix) | transport + registry | **227 passed** |
| `tests/license/` (12 files) | licence, seats, crypto, backup, onboarding | **96 passed** |
| `tests/services/test_setup_init_interface.py`, `tests/capabilities/test_setup_capability.py`, `tests/license/test_onboarding_journey.py` | Setup Wizard | **55 passed** |

All runs used the mandatory isolated home
(`scripts/run_isolated_tests.py`, `DEEPTUTOR_HOME=.pytest-homes/<suite>-…`).

**Not run:** frontend typecheck, ESLint, i18n parity, production web build,
Playwright browser E2E. No `web/` file changed in C19 or C19-R1, and no isolated
web stack was started.

## 5. Accounting evidence

* The canonical pipeline is unchanged: one ledger per owner, `reserve →
  mark_dispatch_intent → settle`, no second billed store.
* Every ambiguous outcome is charged conservatively (P12, P13, P14); only a
  proven pre-dispatch failure is released (P11).
* Settlement is idempotent (P22) and survives a reopened store (P16).
* Attribution uses the authenticated owner, never a client-supplied id (P21).
* No hard quota was enabled; admission stays `audit_only`. Shadow policy output
  is unaffected by this phase.
* No claim is made that Sub2API's internal failover or upstream routing is
  accounted for: the gateway reports one usage receipt per HTTP response, and a
  gateway that silently maps a request to a larger model can exceed the bound.
* No commercial billing accuracy is claimed from synthetic receipts.

## 6. Product data preservation

* `data/user/settings/model_catalog.json` — untouched (mtime 2026-10-25,
  `sha256 c78b3aba0a8ff03e9832171b7996f0b28d052b3aa68bf2d69a13e5292629ac24`).
* `data/user/settings/auth.json` — untouched (mtime 2026-11-09).
* Every test and script ran against an isolated `DEEPTUTOR_HOME`.
* The live Sub2API database is byte-for-byte untouched in content: row counts
  before and after are identical (users 1, accounts 2, api_keys 2, groups 4),
  and the live container was never restarted.

## 7. Bounded next actions

1. Start an isolated Product backend + web frontend, then execute §7 (admin
   provider configuration through the browser) and the 20-step Course Factory
   workflow; both currently NOT_TESTED.
2. Obtain authenticated model discovery on the live service — blocked by
   `INSUFFICIENT_BALANCE` on both stored keys; requires an owner decision on
   that account's balance, which this phase must not change.
3. Decide whether to fix the 429 double-dispatch at the transport layer for
   gateway providers (separate, explicit change).
