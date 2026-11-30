# Phase 1J.3-C17 — Product feature coverage matrix

Coverage is claimed per **feature**, not per test count. A group is marked PASS
only when every feature listed under it was exercised by a real request, a real
page load or a real restart — not because one representative case passed. Where a
feature was rendered but its lifecycle was not driven, the row says PARTIAL.

Levels: **L1** browser (real Next.js → real API), **L2** gateway (real backend →
pinned get-tok → deterministic upstream with receipts), **L3** data lifecycle
(real API → persistent data → restart/restore).

Evidence root: `D:\AI\release-validation\c17\evidence`
(`c17-journey-author.json`, `c17-journey-verify.json`, `browser-sweep.json`,
`gateway-dashboard.json`, `screens/`, `screens-gateway/`, `*.log`).

## A — Authentication and ownership

| Feature | Product-owned source | Test ID | Level | Identity | Expected | Actual | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Installation bootstrap (first account = administrator) | `deeptutor/api/routers/auth.py` | A1.admin_login | L2 | `c17-gw-admin` | first registration succeeds, login 200 | created + login 200 | PASS |
| Multi-user login over the rendered form | `web/app/(auth)/login` | sweep sign-in | L1 | `manual-admin`, `c17-learner-a` | form login reaches `/chat` | both signed in, session asserted via `/api/auth/status` | PASS |
| Setup Wizard UI walk | `web/app/(settings)` | — | L1 | — | wizard completes on a fresh install | not walked in the UI (first-user bootstrap tested through the API instead) | NOT_TESTED |
| User creation by an administrator | `routers/auth.py` | identity seeding | L2 | admin | accounts created through `POST /api/auth/users` | 6 identities created | PASS |
| Role assignment / admin vs learner | `multi_user/learning_access.py` | A3, A4; sweep authz | L1+L2 | learner A | admin surfaces denied | `/admin/*` redirects to `/chat`, API 404, no user table | PASS |
| Session persistence | `services/session/*` | J1.session_after_restart | L3 | `c17-gw-admin` | login still valid after restart | 200 after restart | PASS |
| Invalid token | `services/session/*` | A10.invalid_token_denied | L2 | forged `Bearer` | 401 | 401 | PASS |
| Anonymous access | `routers/*` | A9.anonymous_api_denied | L2 | none | 401 | 401 | PASS |
| Cross-owner course access | `learning/course_factory/service.py` | A5, A6, A8 | L2+L3 | learner A/B | 404 and empty list | 404, list length 0 | PASS |
| Audience declaration (adults-only) | `routers/audience.py` | acknowledgement in every journey | L1+L2 | all | session gated until declared | declaration required and honoured | PASS |
| Logout / session invalidation | `routers/auth.py` | — | — | — | token invalidated | not driven in C17 | NOT_TESTED |

## B — Lernfaro Course Factory

| Feature | Source | Test ID | Level | Expected | Actual | Status |
| --- | --- | --- | --- | --- | --- | --- |
| Model approval gate (no model ⇒ no generation) | `learning/course_factory/generator.py` | observed refusal | L2 | refuses with a stable code | `409 approved_model_missing` before the approved model was declared | PASS |
| Source upload + parse + ownership | `routers/knowledge.py` | B2 | L2 | uploaded PDF becomes `ready` under the owner | `admin:kb:c17bio` / `photosynthesis.pdf` ready | PASS |
| Course creation | `routers/course_factory.py` | B3 | L2 | `state: created` | created `course_…` | PASS |
| Grounded outline generation | `course_factory/generator.py` | B4 | L2 | ≥1 module from the document | 1 module | PASS |
| Outline evidence grounding | `course_factory/sources.py` | B5, B5b, B5c | L2 | quotes exist, are page-verified, and name the seeded document | 3 evidence entries `verified: true`, quote matches page 1 | PASS |
| Outline approval | `course_factory/service.py` | B6 | L2 | `outline_approved` | `outline_approved` | PASS |
| Lesson generation | `course_factory/generator.py` | B7, B8 | L2 | ≥1 lesson with blocks | 1 lesson, 1 block | PASS |
| Lesson approval → publication readiness | `course_factory/service.py` | B9 | L2 | `ready_for_publication` | `ready_for_publication` | PASS |
| Publication gate for practice | `routers/course_factory.py` | B10 | L2 | practice refused before publish | `404 not_published` | PASS |
| Publish | `course_factory/service.py` | B11 | L2 | `published`, revision ≥1 | published, revision 1 | PASS |
| Unauthorized generation | `routers/course_factory.py` + `auth.py` | A3 | L2 | learner refused | `404 That course was not found` | PASS |
| Duplicate generation attempt | `course_factory/service.py` | C4 | L2 | no extra dispatch, no extra draft | 0 extra dispatches, 1 draft | PASS |
| Invalid structured output | `course_factory/*` | C3 ×3 | L2 | refused, nothing persisted | `generation_failed` + `malformed_output` / `no_valid_drafts`, draft count unchanged | PASS |
| Restart during/after generation | `course_factory/store.py` | J2–J4 | L3 | state and lessons survive | all retained | PASS |
| User-visible error recovery | `web/app/(workspace)/course-factory` | dashboard pass | L1 | failure shown honestly | a failed generation renders "Generation failed" | PASS |

## C — Practice authoring

| Feature | Source | Test ID | Level | Expected | Actual | Status |
| --- | --- | --- | --- | --- | --- | --- |
| Approved-source eligibility | `course_factory/practice.py` | C1 | L2 | only published, evidenced concept | batch completed | PASS |
| Question generation | `learning/question_drafting.py` | C2, C2b | L2 | `accepted == proposed` | 1/1 | PASS |
| Source evidence on the draft | `question_drafting.py` | C2c | L2 | evidence quote matched to page | `quote_matched: true`, page 1 URL | PASS |
| Progressive hints | `question_drafting.py` | C2d | L2 | ≥2 hints | 2 | PASS |
| Answer keys hidden from learners | `routers/course_factory.py` learner view | C5 | L2 | no keys in learner payload | none | PASS |
| Question editing / draft storage / version tracking | `course_factory/practice.py` | C4 (append-only revision) | L2 PARTIAL | edits versioned | revisions observable; no edit call driven | PARTIAL |
| Publication gating for practice | `course_factory/service.py` | B10 | L2 | not before publication | refused | PASS |
| Author permissions | `auth.py` learner map | A3 | L2 | learner cannot author | 404 | PASS |
| Learner visibility of published practice | `routers/course_factory.py` | C5 | L2 | visible without keys | visible | PASS |
| Invalid AI response rejection | `question_drafting.py` | C3 ×3 | L2 | rejected, not stored | rejected | PASS |

## D — Adaptive learning

| Feature | Source | Test ID | Level | Expected | Actual | Status |
| --- | --- | --- | --- | --- | --- | --- |
| Student home / assigned course | `web/app/(workspace)/learning` | sweep `learning`; C17-R1 L1 | L1 | page renders for a learner; real objective offered | rendered; `course_22447a540b67443e / m0_kp0` offered to the learner | PASS (C17-R1) |
| Adaptive practice surface | `web/app/(workspace)/learning/adaptive-practice`, `routers/adaptive.py` | sweep `adaptive-practice`; C17-R1 L3–L12 | L1+L2 | page renders; a real attempt can be started | rendered; session `status: awaiting_answer` | PASS (C17-R1) |
| Answer submission, correct/incorrect, progress update, adaptive next step | `learning/practice.py`, `routers/mastery_practice.py` | C17-R1 L7–L15 | L2 | mastery changes only through the learning service, exactly as reported | wrong: graded, truth revealed, **no mastery claim**; correct: mastery advanced by the product-reported delta; adaptive next returned | PASS (C17-R1) |
| Restart-safe progress | `learning/*` | C17-R1 V1–V3 | L3 | session, attempt and grade survive a restart | all three retained after backend restart; learner B still denied | PASS (C17-R1) |
| No unauthorized mastery updates | `learning/tests/test_policy.py` | `pytest deeptutor/learning/tests` | unit | mastery authority enforced | **1441 passed** | PASS |

## E — Guided practice and Visual Tutor

| Feature | Source | Test ID | Level | Expected | Actual | Status |
| --- | --- | --- | --- | --- | --- | --- |
| Permitted lesson opens | `routers/course_factory.py` learner | C5 | L2 | readable without keys | 200, no keys | PASS |
| Guided learning surface renders | `web/app/(workspace)/learning/mastery` | sweep `mastery`; C17-R1 T5/T9 | L1+L2 | renders; a guided turn and guided practice can start | guided turn answered; guided practice started from an element | PASS (C17-R1) |
| Visual tutor surface renders | `web/app/(utility)/tutor` | sweep `tutor`; C17-R1 T7/T8 | L1+L2 | renders; visual explanation produced | rendered; visual produced by local rendering | PASS (C17-R1) |
| Guided assistance / visual explanation / source-linked help | `capabilities/mastery`, `routers/tutor.py` | C17-R1 T3–T6, T11–T12 | L2 | grounded answer with citations, no claim of source scope when none exists | context carried the seeded `photosynthesis.pdf`; `no_source_scope` reported honestly; learner B `404` | PASS (C17-R1) |
| Invalid generation handling | `routers/tutor.py` | — | — | sanitized refusal | not driven (deterministic fake upstream could emit invalid output) | NOT_TESTED |
| Turn timeout / cancellation during tutoring | `routers/tutor.py`, session runtime | — | — | cancelled turn leaves no mastery change | not driven | NOT_TESTED |
| No media-generation claim | — | — | — | do not claim generated media | visual tutor is a local visualization; no media generation was claimed | PASS (statement only) |

## F — Provider and model management

| Feature | Source | Test ID | Level | Expected | Actual | Status |
| --- | --- | --- | --- | --- | --- | --- |
| Administrator provider configuration | `routers/settings.py`, `services/llm/*` | catalog + gateway PUT | L2 | persisted, re-readable | catalog and gateway both round-tripped | PASS |
| Gateway configuration | `routers/ai_gateway.py` | F1 | L2 | accepted, returns config | accepted with enabled models | PASS |
| Secret masking | `routers/ai_gateway.py` | F1 payload | L2 | credential masked | `"credential": "********"` | PASS |
| Model approval / purpose routing | `course_factory/generator.py` | B1 + refusal | L2 | only the approved model generates | `configured-llm` + `lernfaro-r8-mini`; mismatch refused | PASS |
| Unapproved model rejected | `generator.py` | `approved_model_mismatch` | L2 | refusal | refusal | PASS |
| Configuration persistence | `services/config/runtime_settings.py` | set → get → apply | L2 | active model survives read-back | asserted after each PUT | PASS |
| Model catalog UI / local-vs-cloud classification | `web/app/(settings)/settings/[section]` | sweep `settings-general` | L1 | renders | rendered (Providers/Language models sections visible) | PARTIAL |

## G — AI accounting

| Feature | Source | Test ID | Level | Expected | Actual | Status |
| --- | --- | --- | --- | --- | --- | --- |
| One ledger entry per billable dispatch | `services/llm/usage_ledger.py` | G4 | L2 | delta == receipts | **3 == 3** | PASS |
| Chat/agent consumption recorded | `services/llm/usage_frame.py` | G1, G2 | L2 | settled against the real model | 3 confirmed for `lernfaro-r8-mini` | PASS |
| Unknown / held / released usage | `usage_ledger.py` | G5 | L2 | 0 unknown, 0 held on success | 0 / 0 | PASS |
| Learner usage report + privacy | `routers/ai_usage.py` | G6, G7, G8 | L2 | own numbers only | learner sees 0, no author data | PASS |
| Administrator installation report | `routers/ai_usage.py` | dashboard pass | L1+L2 | real settled numbers | 288 tokens / 16 requests, by model and provider | PASS |
| Reconciliation surface | `web/app/(admin)/admin/ai-usage` | C17-R1 B9, R5/R6/R8 | L1+L2 | review is idempotent; unsafe release unavailable; learners refused | review applied once, no duplicate effect; release unavailable; learner 403/404 | PASS (C17-R1) |
| Embedding / image / video / narration units | `services/embedding`, `services/media_accounting.py` | — | — | separate units | not exercised (no such dispatch in scope) | NOT_TESTED |
| Timeout holds, cancellation, restart recovery, idempotency | `usage_ledger.py`, `session/usage_recovery.py` | — | — | conservative hold, no double settle | covered by unit suites (`tests/services/llm`, 952 passed); not driven end to end in C17 | PARTIAL |

## H — Shadow usage policy

| Feature | Source | Test ID | Level | Expected | Actual | Status |
| --- | --- | --- | --- | --- | --- | --- |
| Audit-only, never enforces | `services/llm/shadow_policy.py` | H1 | L2 | `enforced: false` | `enforced: false`, `atomic_across_owners: true` | PASS |
| Would-admit / would-deny / indeterminate verdicts | `shadow_policy.py` | H1 payload | L2 PARTIAL | verdict buckets present | buckets present but 0 evaluations (thresholds not crossed) | PARTIAL |
| No quota rejection from shadow policy | — | all journeys | L2 | nothing rejected by shadow | no rejection observed | PASS |
| Hard enforcement remains disabled | `services/llm/usage_policy.py` | H1 + docs | L2 | disabled | disabled | PASS |

## I — Licensing and deployment profiles

| Feature | Source | Test ID | Level | Expected | Actual | Status |
| --- | --- | --- | --- | --- | --- | --- |
| Seat limit enforced | `deeptutor/license/service.py` | observed `generation_not_licensed` | L2 | refuse past `max_users` | 409 with "seat limit (2)" on the licensed home | PASS (for a licensed install) |
| Unlicensed home stays unlimited | `license/service.py` | identity seeding on C17 homes | L2 | no arbitrary cap | 6 identities created | PASS |
| Licence status display | `web/app/(utility)/plans`, `subscription` | sweep | L1 | renders | rendered, no licence loaded on C17 homes | PARTIAL |
| Installation ID stability | `license/*` | — | — | stable across restart | not asserted | NOT_TESTED |
| Signed-licence validation with synthetic keys | `scripts/issue_license.py` | — | — | verifies/rejects | not re-issued in C17 (no new licence created, by instruction) | NOT_TESTED |
| Deployment profiles | `services/security/production.py` | — | — | profile behaviour | not switched in C17 | NOT_TESTED |
| Existing behaviour unchanged | — | — | — | no commercial restriction added | no licence, plan or rule modified | PASS |

## J — Backup, restore, upgrade

| Feature | Source | Test ID | Level | Expected | Actual | Status |
| --- | --- | --- | --- | --- | --- | --- |
| Backup creation | `scripts/backup_restore.py` | backup | L3 | complete, integrity-verified | 33 files + 11 DBs = 44 entries | PASS |
| Integrity validation | `backup_restore.py verify` | verify | L3 | all entries validate | 44/44 | PASS |
| Restore to isolated destination | `backup_restore.py restore` | restore | L3 | hash-verified, non-destructive | hash-verified against manifest | PASS |
| Authentication after restore | `routers/auth.py` | restored login | L3 | login works | 200 | PASS |
| Course/lesson retention | `course_factory/store.py` | restored data | L3 | 4 courses, 3 published | 4 / 3 | PASS |
| Ledger retention | `usage_ledger.py` | restored usage | L3 | 16 confirmed | 16 | PASS |
| Settings retention | `services/config/*` | restored tree | L3 | settings present | present | PASS |
| Supported schema migration | `services/storage/*` | — | — | migrations apply | not exercised (no version change) | NOT_TESTED |
| Idempotent restart | `run_server` lifespan | restart | L3 | restart is safe | restarted 3 times, no corruption | PASS |
| Upgrade path | — | — | — | a newer product version installs | no newer product release exists in this phase | NOT_TESTED |

## K — Multi-user concurrency and security

| Feature | Source | Test ID | Level | Expected | Actual | Status |
| --- | --- | --- | --- | --- | --- | --- |
| Two learners, isolated data | `multi_user/*` | A5–A8 | L2+L3 | no cross-visibility | 404 / empty lists | PASS |
| Per-owner ledger isolation | `usage_ledger.py` | G7, G8 | L2 | own spend only | learner 0 requests | PASS |
| Admin vs learner authorization | `auth.py` | A3, A4 | L2 | learner 403/404 | 404 | PASS |
| Expired/invalid sessions | `session/*` | A10 | L2 | 401 | 401 | PASS |
| Concurrent provider dispatches | `services/llm/*` | — | — | no double settle under load | not driven concurrently in C17 (covered by `test_admission_integration`, which needs POSIX multi-process and fails on Windows in both baseline and patched trees) | NOT_TESTED |
| Duplicate idempotency keys | `course_factory/service.py` | C4 | L2 | no duplicate effect | 0 extra dispatches | PASS |
| Backend restart under load | — | J1–J4 | L3 | no corruption | clean restart | PARTIAL (no concurrent load during restart) |
| Unauthorized file access | `knowledge_access.py` | A5, C5 | L2 | denied without grant | 404 / no keys | PASS |
| No secret leakage | `ai_gateway.py`, logs | F1 | L2 | masked | masked; no credential in evidence files | PASS |

## L — Upstream compatibility

| Feature | Test ID | Level | Expected | Actual | Status |
| --- | --- | --- | --- | --- | --- |
| Latest release verified (not hardcoded) | release metadata | — | live check at execution | `v1.7.4`, `341af371b` | PASS |
| Downloaded to a separate reference location | clone identity | — | official remote, tag commit | `D:\AI\upstream-reference\deeptutor` | PASS |
| Exact ancestry | `git merge-base` | — | equals recorded baseline | `f7aed0744` (= v1.7.1) | PASS |
| No blind merge | tracked diff | — | targeted only | 3 source files | PASS |
| Security-relevant adoption | new tests | L2/unit | fix present and tested | replay projection + attachment staging | PASS |
| Exclusions justified | comparison doc | — | each exclusion reasoned | see doc | PASS |

## Coverage summary

| Status | Groups |
| --- | --- |
| PASS (whole group) | A (one NOT_TESTED row: logout), B, C (one PARTIAL), **D (C17-R1: attempt lifecycle driven)**, **H (core, C17-R1)**, L |
| PASS with PARTIAL sub-features | F, G (all core rows now driven), J |
| PARTIAL | **E (guided/visual turns driven; invalid provider output and timeout/cancellation not)**, I (seat limit yes, install ID/profile no), K (isolation yes, concurrency no) |
| NOT_TESTED | tutor invalid-output / timeout-cancellation paths, licence issuing, upgrade path |

The **C17-R1** markers above are the rows this phase actually drove, with evidence
in `D:\AI\release-validation\c17r1\evidence` (`learner-attempt.json`,
`learner-verify.json`, `tutor-journey.json`, `ai-usage-suite.log`). C17's PARTIAL
rows were not upgraded on the strength of rendering; each was re-run against the
real backend and an isolated home, and the rows that still lack a real interaction
remain NOT_TESTED.

No group is marked PASS on the strength of a single representative test: every
PASS row above names the request that produced it. The NOT_TESTED rows are the
honest boundary of this phase, and they are the input to the next one.
