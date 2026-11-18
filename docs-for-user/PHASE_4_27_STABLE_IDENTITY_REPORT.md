# Phase 4.27 — Stable Course Concept Identity & Knowledge Point Linking

## Scope

Replace fragile display-name-based Course Concept → Adaptive Knowledge Point resolution with a
stable, backward-compatible identity relationship.

No new learning engine, mastery system, review scheduler, or duplicate progress store was created.
No external AI provider, avatar tutor, or real-time classroom was added.

## Git Baseline

| Item | Value |
|------|-------|
| Repository root | `C:\\Kplus_Project\\DeepTutor-Product` |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d docs(phase-4.19.1): record production build success and final partial status` |
| Remotes | `origin` (fetch/push), `upstream` (fetch-only; push sentinel `https://invalid.invalid/DO-NOT-PUSH.git`) |
| Staged files | 0 |
| Modified tracked files | 27 (pre-existing) + 4 changed by this phase |
| Untracked files | 95+ (includes new docs, fixtures, screenshots) |
| Commits made | None |
| `develop/` touched | No |

## Actual Identity Model Before Changes

- `KnowledgePoint` had `id`, `name`, `type`, `module_id`, and legacy provenance fields.
- No course-scoping or course-concept fields existed.
- Tutor resolver (`start_tutor_practice`) matched `KnowledgePoint.name == concept_name`
  (the Course Factory concept's display name).
- Fail-closed on ambiguity (409) and no match (404).

## Chosen Canonical Identity Reference

A backward-compatible optional identity on `KnowledgePoint`:

- Flat fields: `course_id`, `course_module_id`, `course_concept_id` (all default `""`).
- Structured ref: `course_concept_ref: CourseConceptRef | None`, where `CourseConceptRef`
  has `course_id`, `course_module_id`, `course_concept_id`.
- A `model_validator(mode="after")` keeps the flat fields and the structured ref in sync,
  so either construction style works and old JSON without the fields still loads
  (`extra="ignore"`).

Namespace components (why all three):
- `course_id` — isolates concepts across courses owned by one learner.
- `course_module_id` — Course Factory module id (distinct from Adaptive Learning module id).
- `course_concept_id` — the Course Factory concept id.

Adaptive Learning `module_id` semantics are untouched.

## Course-to-KP Creation Flow Changes

- `tests/e2e_fixtures/tutor_practice_fixture.py`: the three concept Knowledge Points
  (Photosynthesis, Chlorophyll, Glucose) now carry `course_id=COURSE_C`,
  `course_module_id="m1"`, `course_concept_id` (c_photo/c_chloro/c_sugar). The two
  process-flow step Knowledge Points (Absorb light, Convert energy) stay unbound and
  resolve through the controlled legacy name path.
- `tests/e2e_fixtures/tutor_comparison_fixture.py`: the "Photosynthesis" Knowledge Point
  now carries the stable reference (course=COURSE_COMP, module=m1, concept=c_photo).

## Resolver Priority and Legacy Fallback

`start_tutor_practice` in `deeptutor/api/routers/tutor.py`:

1. `_resolve_element_concept_name` now returns `(concept_name, concept_id_or_None)`.
   - concept/entity elements: `concept_id = element_id` (stable ref available).
   - step elements: `concept_id = None` (legacy only).
2. Candidate collection:
   - `_kp_ref(kp)` returns the stored tuple if any of the three components is present,
     else `None` (legacy/unbound).
   - If `stable_ref` is present, collect KPs whose `_kp_ref == stable_ref` into
     `stable_candidates`.
   - Collect KPs with `_kp_ref is None` and `name == concept_name` into
     `legacy_candidates`.
   - If stable candidates exist, use them; otherwise use legacy candidates.
3. Existing ambiguity rules unchanged: >1 candidate → 409; 0 → 404 (or needs_question).
4. Bound KPs from a different course/module/concept are excluded from legacy fallback.

No automatic backfill during read/practice-start. Starting practice remains read-only
until explicit answer submission.

## Concept Map / Process Flow / Comparison Matrix

- Concept Map and Comparison Matrix elements (concept/entity) now resolve by stable
  identity when a bound Knowledge Point exists, falling back to exact-name only for
  unbound legacy KPs.
- Process Flow steps remain label-based (no authoritative concept id) and use the
  controlled legacy name path; ambiguous step labels still return 409.
- All three entry points share the same candidate-resolution contract.

## Serialization and Restart Compatibility

- `LearningProgress` is JSON-serialized via `LearningStore`. The new fields default to
  `""`/`None`, so legacy JSON loads without migration (`extra="ignore"`).
- `model_validator` syncs flat ↔ structured on both construction and deserialization.
- Store close/reopen retains the reference (covered by existing storage tests, 94 passed).

## Revision Continuity

Unchanged: existing `ContinuityMapping` / `ObjectiveContinuity` mechanisms govern
compatible identity changes. Stable identity does not override continuity rules;
materially changed concepts still do not inherit mastery.

## Backend Test Results

| Suite | Result |
|-------|--------|
| `deeptutor/learning/tests/` (full) | **1255 passed**, 2 warnings |
| `tests/multi_user/test_tutor_practice.py` | passed (part of 23) |
| `tests/multi_user/test_tutor_practice_conflict.py` | passed |
| `tests/multi_user/test_tutor_comparison.py` | passed |
| Targeted tutor practice + conflict + comparison | **23 passed**, 1 warning |
| Frontend `npx tsc --noEmit` (typecheck) | exit 0 |
| Frontend ESLint | 0 errors (57 pre-existing warnings) |

## Security and Concurrency

- Cross-user paths structurally absent (user_context scoping unchanged).
- Forged element IDs, wrong module/course references, and stale revisions still fail
  closed via existing `_require_objective` / `_revision_for_request` / element
  validation.
- No new locking or transaction subsystem; existing `BEGIN IMMEDIATE` / CAS unchanged.
- Read-only boundary preserved: no learner-state writes during practice start/view.

## Known Limitations

1. Process Flow steps have no authoritative concept id; they rely on the legacy
   exact-name path. A future phase could link lesson blocks to concepts.
2. No automatic backfill utility was added; legacy paths keep working via the
   controlled fallback. A dry-run backfill utility remains an optional follow-up.
3. The `course_concept_ref` field is optional; paths created outside the course
   flow (manual, notebook, reading) remain unbound by design.
4. Name-based fallback for unbound paths still breaks under renaming/translation,
   as documented in Phase 4.26.

## Final Decision

**COMPLETE** — Course Concept → Knowledge Point resolution now prefers a stable
explicit identity (course_id + course_module_id + course_concept_id) for bound paths,
with a controlled, fail-closed exact-name fallback for legacy unbound paths. All
existing learning, assessment, mastery, review, and recommendation systems remain
unchanged. Serialization, restart, and cross-user guarantees are preserved.


## Phase 4.28 Update

Phase 4.28 implemented the missing course-to-learning-path application integration:

- Added `POST /api/course-factory/courses/{course_id}/learning-path` (learner-initiated).
- Reuses canonical `LearningService.replace_modules_for_path` and `LearningStore`.
- Added optional `source_course_id` / `source_course_revision` to `LearningProgress`.
- Course concepts automatically receive correct stable `CourseConceptRef`.
- Idempotent per (learner, course); verified end-to-end with stable refs.
- Full details: `docs-for-user/PHASE_4_28_COURSE_TO_LEARNING_PATH_REPORT.md`.