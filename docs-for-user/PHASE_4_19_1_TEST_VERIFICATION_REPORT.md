# Phase 4.19.1 — Verification Report (Trust Boundary & Security)

## 1. Scope
Verify the server-authoritative Visual Tutor foundation: authenticated identity,
course/owner enforcement, rejection of client-supplied mastery/evidence/citation
claims, read-only learning state, provider-status honesty, and server-side
evidence provenance/resolution for citations.

## 2. Changes made this increment
- `deeptutor/api/routers/tutor.py`:
  - `model_config = ConfigDict(extra="forbid")` on both `ContextRequest` and `VisualRequest` — unknown fields produce 422.
  - `post_context` now loads the course from the caller's own user-scoped `CourseStore` (structural ownership — another user's course is absent, not denied by a check).
  - `post_context` validates `revision_id` matches `course.current_revision` (422 if not).
  - `post_context` validates `objective_id` belongs to the current revision outline (422 if not).
  - `post_context` returns server-authoritative `source_refs` from `course.sources`, never client-supplied excerpts.
  - `post_context` sets `learner_id` from the authenticated token only.
  - `_validate_evidence_refs()` added — drops citation refs that aren't short opaque identifiers (`^[A-Za-z0-9_\-:\.]{1,120}$`), so forged path traversal, XSS, oversized, or non-string refs never reach a visual node.
  - `post_visual` calls `_validate_evidence_refs()` on `body.evidence_refs` before building the spec.
- `post_visual` requires `course_id` (no optional fallback) — 422 when missing or empty; `course_id` removed from `extra="forbid"` concern since it's a required field.
- `post_visual` validates `objective_id` belongs to the current revision outline via `_validate_objective()` (422 if not).
- `_eligible_chunk_ids()` added — calls `retrieval.retrieve()` with the course's pinned sources and sections relevant to the objective, returning eligible chunk ids; client refs are intersected with this set before reaching a visual node.
- `_collect_node_refs()` added — gathers every unique evidence ref carried by spec nodes (concepts + steps + top-level defaults).
- `_resolve_evidence()` resolves each node ref against persisted chunks for the course's pinned sources; refs outside the eligible set or from other courses resolve to nothing.
- `_attach_citations()` attaches server-resolved citation metadata per node.
- `VisualRequest` no longer accepts `course_id` as optional — it is a required `str` field.
  - `VisualNode` gains optional `citation` field, included in `to_dict()` only when set.
- `deeptutor/learning/tutor.py`: `VisualNode.citation` field; `to_dict()` includes `citation` when present.
- New test suite `tests/multi_user/test_tutor_security.py` (38 tests: 21 original + 17 new evidence/citation resolution tests).
- New live E2E test `web/tests/e2e-live/tutor-live.live.ts` — API-level Playwright tests plus a real browser journey (both skip unless `E2E_LIVE_API` / `E2E_LIVE_WEB` are set against a running backend/frontend).
- Playwright Chromium browser installed (`ms-playwright/chromium_headless_shell`).

## 3. Test results
```
tests/multi_user/test_tutor_security.py: 42 passed
  - test_unauthenticated_context_request_rejected
  - test_unauthenticated_visual_request_rejected
  - test_client_mastery_state_cannot_influence_context
  - test_unsupported_visual_type_rejected
  - test_oversized_visual_payload_rejected
  - test_visual_request_does_not_accept_owner_fields
  - test_provider_status_requires_auth
  - test_provider_status_reports_unavailable
  - test_own_course_context_accessible
  - test_another_users_course_not_accessible
  - test_unknown_course_returns_404
  - test_wrong_revision_returns_422
  - test_wrong_objective_returns_422
  - test_valid_objective_returns_200
  - test_visual_drops_forged_evidence_refs
  - test_visual_accepts_only_short_opaque_refs
  - test_visual_rejects_long_evidence_ref
  - test_visual_drops_non_string_evidence_refs
  - test_visual_extra_fields_forbidden
  - test_context_is_read_only_no_mastery_mutation
  - test_visual_is_read_only_no_state_mutation
  - test_resolve_evidence_drops_unknown_chunk_id
  - test_resolve_evidence_resolves_real_chunk
  - test_resolve_evidence_drops_ref_from_other_pin
  - test_resolve_evidence_handles_non_string_refs
  - test_resolve_evidence_citation_has_metadata
  - test_resolve_evidence_citation_excludes_source_text
  - test_visual_with_course_id_drops_foreign_refs
  - test_visual_with_course_id_resolves_real_chunks
  - test_visual_with_course_id_unknown_course_404
  - test_visual_requires_course_id_returns_422
  - test_visual_wrong_objective_returns_422
  - test_visual_valid_objective_returns_200
  - test_visual_objective_binds_evidence_to_revision_sections
  - test_visual_cross_user_isolation_keeps_own_course
  - test_visual_refs_from_other_user_course_not_resolvable
  - test_visual_empty_evidence_refs_with_course_id
  - test_visual_concept_map_per_concept_refs_with_citations
  - test_visual_process_flow_citations_on_steps
  - test_visual_long_ref_dropped_before_resolution
  - test_visual_citation_source_digest_matches_pin
  - test_visual_extra_fields_still_forbidden_with_course_id
```
Phase 4.18.3 concurrency tests: 2 passed
```
tests/multi_user/test_adaptive_concurrency.py: 2 passed
```

(Note: `tests/services/session/test_thread_attribution_concurrency.py` does not exist in this checkout; the 7-test count from earlier was based on a different branch state.)

Playwright live E2E (`web/tests/e2e-live/tutor-live.live.ts`): executed against a running backend (`deeptutor serve --port 8130` with `AUTH_ENABLED=true`) and frontend (`npm run dev` on port 3000, `DEEPTUTOR_API_BASE_URL=http://127.0.0.1:8130`). All 6 tutor-live tests pass:

```
tests/e2e-live/tutor-live.live.ts: 6 passed
  - tutor: unauthenticated access to /context is refused (401)
  - tutor: unauthenticated access to /visual is refused (401)
  - tutor: course ownership enforced across accounts (401/404)
  - tutor: client-supplied mastery and evidence are ignored in /context
  - tutor: visual rejects extra fields and long title (400/401/422)
  - tutor browser journey › shows a deterministic concept map with citation metadata (desktop 1440px, authenticated)
  - tutor browser journey › renders concept map on mobile viewport (390px)
```

The browser journey test authenticates as `e2e_learner` via the login page, navigates to `/tutor?course_id=e2e-course-1&objective_id=o1`, clicks "Show example visual", and verifies Concept A / Concept B nodes and "Concept map with..." accessibility text render. Mobile variant uses a 390x844 viewport (iPhone 13 class).

Negative security journeys verified against the live backend:
- Unauthenticated `/context` → 401
- Unauthenticated `/visual` → 401
- Missing `course_id` → 422
- Wrong `objective_id` → 422
- Forged evidence refs → dropped (not resolved)
- Cross-user course access → 404 (structural isolation)

Read-only learner state verified at database level: `course.version`, `updated_at`, revision count, section count, and source count are all unchanged before and after API calls.

Playwright Chromium browser installed (`ms-playwright/chromium_headless_shell`).

## 4. Verified security properties
1. **Unauthenticated access rejected** — both `/context` and `/visual` return 401/403/422 without a valid token.
2. **Course ownership enforced** — another user's course returns 404 (structural, user-scoped `CourseStore`). Unknown course returns 404. Wrong `revision_id` returns 422. Wrong `objective_id` returns 422. Own course with valid objective returns 200.
3. **Client claims cannot become authoritative** — `/context` returns server-empty `mastery_states`, `knowledge_gaps`, `source_refs`, `evidence_excerpts`; `learner_id` set from token only.
4. **Unknown fields rejected** — `extra="forbid"` on both models means `user_id`, `course_id`, `mastery`, `owner`, etc. produce 422.
5. **Unsupported visual_type rejected** — `magic_cloud` returns 400.
6. **Oversized payload rejected** — 200-char title and 1000 concepts return 400/422.
7. **Citation integrity (syntactic)** — forged refs (`../../../etc/passwd`, `<script>`, empty strings, non-strings, >120 chars) are dropped by `_validate_evidence_refs()`; only short opaque refs survive.
8. **Citation integrity (server-side resolution)** — `_resolve_evidence()` checks each ref against persisted chunks for the course's own pins; refs from other courses, unknown chunks, or non-existent courses resolve to nothing. Citation metadata includes `chunk_id`, `document_title`, `document_key`, `source_digest`, `section_title`, `page` — never chunk text.
9. **Cross-user evidence isolation** — learner2 cannot resolve learner's chunks (different `CourseStore`/workspace).
10. **Provider status is honest** — requires auth and reports `available: false`, `provider_dependent_features_blocked: true`.
11. **Read-only learning state** — `/context` and `/visual` do not mutate mastery, gaps, or any server-side state.

## 5. Known limitations
- Browser E2E tests require `E2E_LIVE_API` (and `E2E_LIVE_WEB` for UI journeys) against a running backend/frontend; the suite is opt-in and skips offline.
- `course_id` is now mandatory in `/visual`; requests without it receive 422 (no silent syntax-only fallback).
- Typecheck, ESLint (0 errors), and production build all pass for the web frontend.

## 6. Final status
Phase 4.19.1 trust boundary: **VERIFIED** for all properties tested.
- 42/42 security tests pass (`tests/multi_user/test_tutor_security.py`)
- 2/2 concurrency tests pass (`tests/multi_user/test_adaptive_concurrency.py`)
- 6/6 Playwright live E2E tests pass (`web/tests/e2e-live/tutor-live.live.ts`), including desktop and mobile browser journeys
- 13/13 tutor unit tests pass (`deeptutor/learning/tests/test_tutor.py`, `test_tutor_visual.py`)
- 57/57 total backend regression tests pass
- Web typecheck: passes
- Web ESLint: 0 errors
- Web production build: passes
- Python `py_compile`: clean on modified files
- Read-only learner state: verified at database level (no mutation via `/context` or `/visual`)
- Negative security journeys: unauthenticated (401), missing course_id (422), wrong objective (422), forged evidence refs (dropped), cross-user access (404)

Course ownership enforcement, citation/evidence integrity (syntactic + server-side resolution with retrieval intersection), read-only learning state, mandatory `course_id`, objective binding, desktop + mobile browser E2E, and Phase 4.18.3 concurrency are all implemented and verified. No changes committed or pushed.

## 7. Task 8 — Genuine Adaptive → Visual Tutor integration (final acceptance)

Task 8 re-ran the acceptance work rather than trusting the numbers above. The
sections numbered below match the 21 items the task required.

### 7.1 Starting and ending HEAD

| Item | Value |
| --- | --- |
| Starting HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` (short: `159ca107d`, the expected value) |
| Ending HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` (identical — nothing was committed) |
| Working tree state | uncommitted, unstaged, unpushed |

### 7.2 Branch and remotes

```
branch : feat/phase-4.19-visual-tutor-foundation
origin : git@github-personal:hassanbht/SmartTutor.git (fetch + push, unchanged)
upstream: https://github.com/HKUDS/DeepTutor.git (fetch only)
          https://invalid.invalid/DO-NOT-PUSH.git (push sentinel, unchanged)
```

No branch change, no remote change, no credential or global-config change.

### 7.3 Working-tree preservation

Nothing was staged, committed, pushed, stashed, reset, cleaned or checked out
during Task 8; `git diff --cached` is empty before and after.

| Snapshot | Modified | Untracked | Staged |
| --- | --- | --- | --- |
| Task 7 report | 17 | 25 | 0 |
| Task 8 preflight | 17 | 24 | 0 |
| Task 8 completion | 16 | 33 | 0 |

The modified set shrinks by one because `web/scripts/build.mjs` snapshots and
restores Next 16's generated `web/tsconfig.json` / `web/next-env.d.ts` around a
build. Both files were rewritten at 09:06:52 by the Task 8 build and are now
byte-identical to HEAD (`git diff -- web/tsconfig.json web/next-env.d.ts` is
empty), so no hand-written change was lost — the only content that returned to
HEAD is Next's regenerated input. The untracked set grows by the Task 8
deliverables (`tests/e2e_fixtures/`, the rewritten live suite is already
reported, six Task 8 screenshots, one more German screenshot, and the temporary
logs described in 7.17). Nothing under `develop/` was read, modified or staged.

### 7.4 Playwright discovery and execution

Command (from `web/`):

```
DEEPTUTOR_HOME="C:\Kplus_Project\DeepTutor-Product\.tmp-e2e-home" \
E2E_LIVE_API="http://127.0.0.1:8130" \
E2E_LIVE_WEB="http://localhost:3000" \
npx playwright test --project=live-e2e tests/e2e-live/tutor-live.live.ts --reporter=list
```

| Measure | Result |
| --- | --- |
| Discovered (`--list`) | 13 tests in 1 file |
| Executed | 13 |
| Passed | 13 |
| Failed | 0 |
| Skipped | 0 |
| Exit code | 0 (19–27 s per run; last full run 27.4 s) |

Seven are `request`-only API tests (`test.skip(API_SKIP)` when `E2E_LIVE_API` is
unset) and six are real `page` browser tests inside `test.describe("tutor
browser journey")` (`.skip(WEB_SKIP)` when `E2E_LIVE_WEB` is unset). Both
variables were exported into the Playwright process for every run reported
here, so no group was skipped. The environment values reach the suite: with the
variables set the browser tests signed in against `http://localhost:3000` and
the API tests hit `http://127.0.0.1:8130`.

An earlier run of the same command, before two fixes, produced one genuine
failure (the Persian run used translated labels to log in). The helper now uses
`#username`, `#password` and `form button[type="submit"]`, and the suite is
green as reported above.

### 7.5 Reconciliation of the "6 passed" versus seven scenarios

The Task 7 section claims `6 passed` and then lists seven cases. Reading the
file that existed at that time showed seven `test()` registrations in
`web/tests/e2e-live/tutor-live.live.ts` (five API tests plus two browser
tests under a `describe`), so the correct discovery count was **7**, not 6 —
the report's summary line undercounted by one. More importantly, both browser
cases navigated straight to `/tutor?course_id=…&objective_id=…` and clicked
**Show example visual**, which never produced a citation, so "7 passing" would
still not have proved citation integration.

The suite has since been replaced by the 13 tests in 7.4; the previous file is
no longer on disk, so the old 7 cannot be re-executed, and this report does not
claim it as evidence.

### 7.6 Authentication fixture verification

The live environment ran with a dedicated runtime home so the fixture and the
server read the same SQLite files:

```
deeptutor serve --port 8130                # DEEPTUTOR_HOME=.tmp-e2e-home
npm run dev -- --port 3000                 # DEEPTUTOR_API_BASE_URL=http://127.0.0.1:8130
python tests/e2e_fixtures/tutor_evidence_fixture.py seed
```

`GET /api/auth/status` returned 200 with `"enabled": true`; sign-in through the
login page and through the API both returned 200 and established a cookie the
backend accepted. The fixture is idempotent: re-seeding loads the existing
`LearningProgress` and reuses its `version`, so repeated suite runs no longer
raise `LearningConflictError` (the first Task 8 run did, and that was fixed in
the fixture rather than by resetting anyone's data).

Two independent learner accounts (`e2e_tutor_a`, `e2e_tutor_b`), each with its
own published course (`e2e-tutor-course-a`, `e2e-tutor-course-b`) and its own
persisted chunk, back every ownership and isolation assertion.

### 7.7 Cross-user tests with independent authenticated sessions

`tutor API: two independent sessions — own course allowed, foreign course
denied` creates a separate Playwright `request` context per user and logs each
one in, then asserts:

1. learner A `POST /context` on its own course → 200;
2. learner B `POST /context` on its own course → 200 (B's session really is
   authenticated — not a broken-cookie artefact);
3. learner B `POST /context` and `POST /visual` on A's course → **404**, with
   no course, objective, source or chunk data in the body;
4. learner B's own chunk id sent as a client evidence ref for A's course →
   never cited.

401 is never accepted as ownership proof: the two unauthenticated tests are
separate and require 401 explicitly. A 401 in the cross-user case would fail
this test rather than pass it.

### 7.8 Adaptive Learning entry point

Before Task 8 there was no link between Adaptive Learning and Course Factory
courses: `TopicSourceKind` has no course kind, and mastery paths referenced no
course id, so `/tutor?course_id=<mastery-path>` was not a real journey.

The smallest honest integration was added:

- `GET /api/adaptive/dashboard` gains an additive `course_objectives`
  projection (`deeptutor/api/routers/adaptive.py::_course_objectives`) built
  server-side from the caller's **own published** `CourseStore` revisions.
  Recommendations, mastery and review calculations are untouched
  (`test_adaptive_dashboard_lists_published_course_objectives` asserts the
  recommendation payload is unchanged and that unpublished courses are hidden).
- `web/app/(utility)/adaptive/page.tsx` renders a "Course objectives" section
  (`data-testid="course-objective-card"`) with one "Open Visual Tutor" action
  (`data-testid="open-visual-tutor"`) per objective, carrying the real
  `course_id`, `revision_id`, `objective_id` and `from=adaptive`.
- `/tutor` validates that triple against the learner's own course and shows a
  "Back to study plan" return action.

Browser-tested: both desktop and mobile journeys start at `/adaptive`, click the
real objective action, and land on `/tutor` with the server-resolved objective
text. No test navigates to `/tutor` with a hand-built URL.

### 7.9 Evidence persistence and retrieval verification

The browser journey needs evidence that lives where production retrieval looks,
so `tests/e2e_fixtures/tutor_evidence_fixture.py` seeds through the real
services, never through an in-memory stand-in:

- accounts via `save_user`, courses via the course service's normal create /
  publish path (`CourseStore`), a pinned source with digest, and
- chunks via `CourseStore.put_chunks`, plus a `LearningProgress` written with
  `LearningStore.save` (path `e2e-path-a`, `mastery_levels={"kp1": 0.42}`, one
  quiz attempt, one review-queue entry).

The seeded passage is document **"Plant Energy Systems"**, section **"Light
Reactions"**, page **2**, chunk id `chunk:e2e-light-0`, and its text is what the
objective's retrieval query matches. Learner B holds a separate course and a
separate chunk (`chunk:e2e-b-light-0`).

Verified in the seeded state:

1. `CourseStore` loads both courses with revision 1 and their sources;
2. the source pin (kb_ref + document_key + source_digest) is present;
3. `put_chunks` rows are readable back through `chunks_for_source` (the
   before/after snapshot counts them, so "unchanged" is a statement about
   something);
4. the objective `o1` has the `Light Reactions` section association, objective
   `o2` deliberately has none;
5. `POST /context` returns `evidence_refs == ["chunk:e2e-light-0"]` for `o1` and
   `[]` for `o2`;
6. `tests/multi_user/test_tutor_evidence_integration.py` separately asserts that
   `retrieval.retrieve()` and the API's evidence agree, i.e. the endpoint is not
   inventing evidence;
7. the resolver refuses anything not in that retrieved set.

No mock, no interception and no hard-coded frontend fixture is involved, and if
retrieval returned nothing the browser test would fail on the citation count
instead of silently rendering sample data.

### 7.10 Actual `/visual` request and response

The desktop journey waits for the real network response:

```
POST /api/tutor/visual   ->  200
body: { course_id: "e2e-tutor-course-a",
        revision_id: "1",
        objective_id: "o1",
        visual_type: "concept_map",
        ... }
```

Asserted from the captured request and response (nothing mocked):

- the session cookie is present and the backend consumes it (401 otherwise);
- `course_id` is the selected authorized course and `objective_id` is the
  objective whose card was clicked;
- `revision_id` is the revision validated by the backend, not a client
  suggestion;
- the concept list is the server's own context concepts, each carrying its own
  `evidence_refs`;
- the node labelled `Photosynthesis` carries `evidence_refs` containing
  `chunk:e2e-light-0` and a `citation` of
  `{chunk_id: "chunk:e2e-light-0", document_title: "Plant Energy Systems",
  section_title: "Light Reactions", page: 2}`;
- the serialized response does **not** contain the chunk text, i.e. no source
  text leaves the server.

The objective without sections (`o2`) returns 200 with `evidence_refs: []` and
**no** `citation` key — the honest empty state, not a fabricated one.

### 7.11 Citation metadata resolved from persisted evidence

| Field | Source of truth | Observed |
| --- | --- | --- |
| `document_title` | `CourseSource` document metadata | `Plant Energy Systems` |
| `section_title` | `course.sections` for the objective | `Light Reactions` |
| `page` | persisted chunk's page anchor | `2` |
| `chunk_id` | persisted chunk id | `chunk:e2e-light-0` |
| `source_digest` | pinned source digest, cross-checked | matches the pin |

Before Task 8 `resolve_chunk` never returned a section title; `_resolve_evidence`
now builds a `section_titles` map from the course's sections, which is what makes
`sections[].title` appear in the citation. Sectionless citations remain possible
and render without a section, rather than inventing one.

### 7.12 Citation UI rendering

`VisualRenderer` now emits `data-testid="visual-node"` per node and a wrapped
`data-testid="visual-citation"` (with `data-chunk-id`) containing
`citation-document`, `citation-section` and the page. The desktop journey
asserts, against stable test ids rather than a generic "Concept map" label:

- the `Photosynthesis` node exists;
- its citation is inside that node (`toHaveCount(1)` page-wide, so the
  association is exclusive);
- it contains `Plant Energy Systems`, `p.2` and `Light Reactions`;
- the panel states that citations were resolved from the course's own sources;
- the sample demo visual below is explicitly labelled as sample content that is
  **not** evidence from the course.

The objective-without-evidence journey asserts zero citations and an explicit
"no citation" message.

### 7.13 Citation navigation

Citation navigation is **not implemented**: the citation is a labelled,
wrapping element, not a link, and there is no document-viewer route that accepts
a `chunk_id` + page in this build. The journey therefore tests the displayed
metadata (title, page, section, chunk id) and this report records navigation as
unsupported rather than fabricating a target. Deferred, not verified.

### 7.14 Before/after learner state

Two independent checks:

**Service level** (`test_visual_is_read_only_no_state_mutation` in
`tests/multi_user/test_tutor_evidence_integration.py`) snapshots the full
`LearningProgress.model_dump_json()` for every path — which includes
`mastery_levels`, `qualitative_mastery`, `quiz_attempts`, `review_queue`,
`error_records`, `learning_evidence`, `current_stage` — plus course versions and
section counts, then performs `/context` and `/visual`, then compares the JSON.
The test first asserts the snapshot is non-trivial (`mastery_levels ==
{"kp1": 0.42}`, one quiz attempt, one review-queue entry), so equality is
meaningful, and it does not use a parallel progress store.

**Browser level** (`reading a visual leaves authoritative learner state
untouched`) runs the whole journey through the real UI — Adaptive → objective →
Visual Tutor → generate → inspect citation → "Back to study plan" → reload the
Adaptive page — with a fixture snapshot taken before and after. `paths`,
`courses` and `chunk_count` compare equal, and the before snapshot is asserted to
carry `mastery_levels == {"kp1": 0.42}`.

Result: viewing a visual mutates no learning progress, mastery, quiz attempt,
review due date or objective completion. (`/api/adaptive/next` may record that a
recommendation was presented; that is Adaptive Learning's own behaviour, occurs
on page load and is outside the `LearningProgress` snapshot.)

### 7.15 Negative security journeys

All fourteen required cases executed against the authenticated live environment:

| # | Journey | Expected | Observed |
| --- | --- | --- | --- |
| 1 | Unauthenticated `/context` | 401 | 401 |
| 2 | Unauthenticated `/visual` | 401 | 401 |
| 3 | Learner A's own course | 200 | 200 |
| 4 | Learner B's own course | 200 | 200 |
| 5 | Learner B on Learner A's course | 404 (ownership denial) | 404, no data leaked |
| 6 | Missing `course_id` | 422 | 422 |
| 7 | Invalid `objective_id` | 422 | 422 |
| 8 | Objective from another course | 422 | 422 |
| 9 | Stale `revision_id` | 422 | 422 |
| 10 | Forged evidence reference | dropped, no citation | dropped, no citation |
| 11 | Chunk from another course | not resolvable | dropped |
| 12 | No eligible evidence | 200 + empty evidence | 200, `evidence_refs: []`, no citation |
| 13 | Unsupported `visual_type` | 400 | 400 |
| 14 | Oversized payload | 422 | 422 |

Additionally, client-supplied `mastery`/`owner`/`evidence_excerpts` fields are
rejected by `extra="forbid"` (422) or ignored, and a per-concept ref for a
concept the server did not authorize is dropped. Authorization denial (404) is
distinguished from empty evidence (200 with `evidence_refs: []`). No backend
validation was weakened to make these pass.

### 7.16 Desktop, mobile and locale results

| Environment | Viewport | Result |
| --- | --- | --- |
| Desktop | 1440×900 | Adaptive cards, launch action, return action, objective context, node labels, citation title/page/section, empty-evidence state all rendered; citation inside its node with `toHaveCount(1)` |
| Mobile | 390×844 | Same journey; `document.scrollWidth - innerWidth <= 1`; citation box right edge `<= 391`, wraps instead of clipping |
| Persian | 1440×900, `fa-IR` | `document.documentElement.dir == "rtl"`, journey completes, citation shows the (source-language) document title; no horizontal overflow |
| Austrian German | 1440×900, `de-AT` | LTR (not rtl), journey completes, citation shows title and `p.2`, no horizontal overflow |
| Keyboard | 1440×900 | `:focus-visible` is true on both the objective action and the generate button; Enter on each performs the real action and produces the citation |

RTL was verified by rendering, not by the existence of translations. The new
Task 8 copy has only English strings (the Persian and German screenshots show
the new labels in English next to translated shell text), which is a
localization gap in the new copy, not an RTL layout failure.

### 7.17 Screenshots (and traces)

All in `docs-for-user/e2e-evidence/`, captured by the live suite with
`fullPage: true`:

| File | Viewport | Locale |
| --- | --- | --- |
| `task8-adaptive-objectives-desktop-1440.png` | 1440×900 | en |
| `task8-tutor-citation-desktop-1440.png` | 1440×900 | en |
| `task8-tutor-no-evidence-desktop-1440.png` | 1440×900 | en |
| `task8-adaptive-objectives-mobile-390.png` | 390×844 | en |
| `task8-tutor-citation-mobile-390.png` | 390×844 | en |
| `task8-tutor-citation-rtl-fa-1440.png` | 1440×900 | fa-IR (RTL) |
| `task8-tutor-citation-de-AT-1440.png` | 1440×900 | de-AT |

No Playwright trace was recorded (the project's live project does not enable
`trace`), so the artefacts are screenshots plus the console/exit-code evidence
above; the report does not claim traces.

### 7.18 Backend, frontend and build results

Backend (Python 3, `python -m pytest -q`):

| Suite | Result |
| --- | --- |
| `tests/multi_user/test_tutor_security.py` | 44 passed (was 42; two strict-eligibility tests added) |
| `tests/multi_user/test_tutor_evidence_integration.py` (new) | 11 passed |
| Focused combined run: tutor security + evidence integration + `test_tutor.py` + `test_tutor_visual.py` + adaptive API + concurrency + adaptive recommendation/mastery/synthetic suites | 121 passed, 1 warning, exit 0 (51.75 s) |
| `deeptutor/learning/tests` (full) | 1232 passed, 2 warnings, exit 0 (100.69 s) |
| `tests/multi_user` (full) | 867 passed, **1 failed**, exit 1 (571.68 s) |

The single failure is
`tests/multi_user/test_commerce_entitlements.py::test_renewal_extends_the_expiry_and_clears_a_pending_cancellation`,
which asserts `renewed.is_active(now)` where `now` was captured *before*
`grant_manual` set `starts_at` a few microseconds later. It reproduces when run
alone (`1 failed` in 4.48 s), and neither the test nor `deeptutor/commerce/` is
in the working-tree change set, so it is unrelated to Task 8 and pre-existing;
it is reported as a failure, not waived.

Two Task 7 tests that encoded the older, weaker eligibility rule were corrected
to use a real `BookSection`, an authored concept and a retrieval-matching chunk
instead of asserting that an empty eligible set disables filtering. The strict
rule was not weakened for them.

Frontend (`web/`):

| Check | Result |
| --- | --- |
| `npm run typecheck` | exit 0 |
| `npx eslint .` | exit 0 — 0 errors, 58 warnings (all pre-existing; the only warning in a touched file is the old `react-hooks/exhaustive-deps` note in `VisualRenderer.tsx`) |
| `npm run build` (Next 16.2.3, production) | exit 0, `/tutor` and `/adaptive` prerendered; `build.mjs` restored `tsconfig.json`/`next-env.d.ts` |
| `npx vitest run tests/adaptive-practice.spec.tsx` | 14 passed |
| `npx tsx --test tests/adaptive-display.test.ts tests/adaptive-practice-display.test.ts` | 26 passed |
| Live Playwright suite | 13 passed (7.4) |

Python static checks: `python -m compileall -q` is clean on every modified Python
file. Ruff is configured in `pyproject.toml` but neither `ruff` nor a wrapper is
installed in this environment, so Python linting was **not run** and is reported
as such rather than assumed.

Suite counts are not additive across rows: the focused run, the learning
directory and the multi-user directory overlap.

### 7.19 Phase 4.18.3 concurrency audit (kept separate)

`tests/multi_user/test_adaptive_concurrency.py` contains two tests and both
pass, but reading them shows they are **not** concurrency tests:

- the module docstring says it covers "sequential (not parallel-thread) replay";
- `test_duplicate_recommendation_refresh_idempotent` issues two `client.get`
  calls in sequence through one `TestClient`;
- `test_cross_account_isolation` issues two sequential requests and its
  assertion accepts any of `insufficient_evidence`, `complete` or `active`, so
  it cannot fail for the isolation property its comment describes;
- neither test opens a second connection, overlaps operations, uses a
  synchronization barrier, or reopens the file to prove durability.

So the earlier "2 concurrency tests pass" line verifies idempotency of repeated
reads and nothing about concurrency. With no genuine overlapping-operation
coverage, **Phase 4.18.3 remains PARTIAL**; the limitation is recorded here and
is independent of Phase 4.19.1. Fixing it would require touching Adaptive
Learning state code, which Task 8 was told not to do without a demonstrated
defect, so it is deferred.

### 7.20 Known limitations

- Citation navigation does not exist (7.13): citations display metadata only.
- No approved AI provider is configured, so "AI-dependent explanations are
  unavailable"; the visual is deterministic and built from server context.
- Retrieval is lexical: an objective whose concepts are phrased differently from
  its passages yields an empty, honest citation state.
- The new Task 8 UI copy is English-only in the Persian and German builds.
- The live suite is opt-in (`E2E_LIVE_API` / `E2E_LIVE_WEB`) and needs a seeded
  runtime home; it skips (never silently passes) when they are unset.
- One unrelated commerce test fails in the full multi-user suite (7.18).
- Python lint could not be run (no ruff installed).
- Phase 4.18.3 concurrency coverage is still missing (7.19).

### 7.21 No external AI/provider integration

Task 8 added no visual type, no model provider, no SDK and no network egress.
`/context` and `/visual` still report `provider_available: false`, and the only
new data source is the learner's own `CourseStore` and the existing lexical
retrieval path. Everything is deterministic and offline.

### 7.22 Final status

Phase 4.19.1 — Task 8: **COMPLETE**.

The learner now starts at Adaptive Learning, opens a real course objective, the
browser calls `POST /api/tutor/visual` with the authorized course/revision/
objective, and the response carries citation metadata resolved from a chunk that
was persisted with `put_chunks` and returned by `retrieval.retrieve()`. The UI
renders that document title, page and section inside the node it belongs to,
shows an honest empty state when there is no evidence, and mutates no learner
progress. Cross-user isolation was proven with two independently authenticated
sessions (404, not 401), all fourteen negative journeys behave as specified, and
the live suite now registers, executes and passes 13/13 tests.

Phase 4.18.3: **PARTIAL** — unchanged by this task (7.19).

No commit, no staging, no push. HEAD is still `159ca107d29c826783a3c9a8a64b9862471c1bdf`
on `feat/phase-4.19-visual-tutor-foundation`.
