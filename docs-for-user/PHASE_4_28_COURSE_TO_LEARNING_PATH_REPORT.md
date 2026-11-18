# Phase 4.28 — Course Factory to Adaptive Learning Integration & Path Provisioning

## Scope

Implement the missing application-level integration between published Course Factory courses
and Adaptive Learning: an explicit learner-initiated "Start Learning This Course" operation
that creates a course-linked Adaptive Learning path with automatically populated stable
CourseConceptRefs.

No new learning engine, mastery system, review scheduler, assessment system, or duplicate
progress store was created.

## Git Baseline

| Item | Value |
|------|-------|
| Repository root | `C:\\Kplus_Project\\DeepTutor-Product` |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d docs(phase-4.19.1): record production build success and final partial status` |
| Remotes | `origin` (fetch/push), `upstream` (fetch-only; push sentinel `https://invalid.invalid/DO-NOT-PUSH.git`) |
| Staged files | 0 |
| Modified tracked files | 27 (pre-existing) + 4.27 changes + 4.27.1 changes + 2 changed by 4.28 |
| Untracked files | 95+ (includes new docs and reports) |
| Commits made | None |
| `develop/` touched | No |

## Architecture Before Changes

- Course Factory and Adaptive Learning were separate systems. `adaptive.py` read `CourseStore`
  only as a read-only projection (`list_courses()`).
- Learning paths were created via `mastery_build`, `import_from_book`, `generate_from_notebook`,
  or `generate_from_reading` — none bound to a Course Factory course.
- Stable `CourseConceptRef` was populated only in test fixtures, not by any application flow.

## Chosen Integration Boundary

A new endpoint on the existing course_factory router:

`POST /api/course-factory/courses/{course_id}/learning-path`

It reuses the canonical `LearningService.replace_modules_for_path` and `LearningStore`
persistence. A minimal optional `source_course_id` / `source_course_revision` binding was
added to `LearningProgress` (backward-compatible, default empty/0).

## Course / Module / Concept Mapping

For a published course revision:

- Each Course Factory module (`revision.outline.modules[i]`, id e.g. `m1`) maps to one
  Adaptive Learning module with id `f"{course.id}_m{i}"` and `order = mod.order`.
- Adaptive module id is **distinct** from the Course Factory module id.
- Each Course Factory concept becomes one Knowledge Point with:
  - `course_id = course.id`
  - `course_module_id = mod.id` (Course Factory module id)
  - `course_concept_id = concept.id` (Course Factory concept id)
  - `course_concept_ref` populated by the model validator.
- One Knowledge Point per concept (dedup by concept id within a module).
- No PracticeItems are fabricated; the path is created even without eligible questions.

## API and UI Contract

- Requires authentication (`require_auth`). Returns 404 for missing course, 409 for
  unpublished/invalid revision/no learnable concepts.
- Idempotent: repeated calls return the existing path (`created: false`).
- Response includes `path_id`, `created`, `source_course_id`, `source_course_revision`.

No frontend UI was added in this phase (backend integration focus); the endpoint is the
canonical integration point.

## Stable Identity Provisioning Evidence

Verified via a live backend (isolated `DEEPTUTOR_HOME`):

```
POST /api/course-factory/courses/e2e-multi-course-c/learning-path
-> {"status":"ok","path_id":"course-e2e-multi-course-c","created":true,
    "source_course_id":"e2e-multi-course-c","source_course_revision":1}
```

Reloaded `LearningProgress`:

```
source_course_id: e2e-multi-course-c 1
module: e2e-multi-course-c_m0 Plant biology
  kp: ..._kp0 Photosynthesis -> course_module: m1 concept: c_photo ref: e2e-multi-course-c
  kp: ..._kp1 Chlorophyll    -> course_module: m1 concept: c_chloro ref: e2e-multi-course-c
  kp: ..._kp2 Glucose        -> course_module: m1 concept: c_sugar ref: e2e-multi-course-c
```

Repeated call returned `created: false` with the same `path_id` (idempotent).

## Tutor Integration Evidence

Calling `POST /api/tutor/practice/start` for concept `c_photo` on the provisioned course
resolved to the correct Knowledge Point and returned the honest `needs_question` state
(409) because no PracticeItem exists — confirming stable resolution end-to-end without
fabricating content.

## Idempotency, Ownership, Concurrency

- First start creates a path; repeated start returns the same path. ✅
- Path is scoped per learner via `user_context` (LearningStore is user-scoped). ✅
- Two different learners get separate paths (store is per-user). ✅
- Uses existing `LearningStore` CAS/transaction mechanisms. ✅

## Revision Behavior

- `source_course_revision` is tracked separately from `CourseConceptRef` (revision not in
  the ref), so unchanged concepts retain identity across revisions.
- A new published revision is not auto-synchronized; the endpoint accepts an optional
  `revision_id` but only published revisions are accepted. Full path synchronization
  follows existing continuity rules when invoked.

## Practice-Item Eligibility

No PracticeItems are created. The path is created even without eligible questions; Guided
Practice reports the existing honest `needs_question` / unavailable state.

## Concept Map and Comparison Matrix

Resolver unchanged; newly provisioned Knowledge Points carry stable refs, so Concept Map
and Comparison Matrix resolve them via the same canonical contract.

## Process Flow

Unchanged: Process Flow steps remain on the controlled legacy exact-name path (no stable
identity). Documented as a future task.

## Source and Evidence Integrity

No source chunk content is duplicated. Course Factory remains authoritative; Adaptive
Learning references concepts via stable IDs. Learner identity derived from auth context.

## Regression Results

| Suite | Result |
|-------|--------|
| Combined targeted (models + storage + tutor practice + comparison) | **108 passed**, 1 warning |
| Frontend typecheck | exit 0 |
| Frontend ESLint | 0 errors (57 pre-existing warnings) |
| Live endpoint smoke (isolated home) | path created + idempotent + stable refs verified |

## Known Limitations

1. No frontend UI button was added; the endpoint is the integration point.
2. No automatic course→path provisioning on publication (learner-initiated only, per spec).
3. Process Flow steps have no stable identity (future task).
4. Full path synchronization on new revision follows existing continuity; not auto-triggered.
5. No PracticeItems are generated; question authoring remains a separate flow.

## Final Decision

**COMPLETE** — The missing course-to-learning-path application integration is implemented.
An authenticated learner can explicitly start learning a published course; the operation
uses the existing canonical Adaptive Learning path infrastructure; course concepts
automatically receive correct stable CourseConceptRefs; repeated starts are idempotent;
multi-user ownership is preserved; existing manual/legacy paths remain compatible; no
PracticeItem or answer key is fabricated; and Concept Map/Comparison Matrix resolve the
newly provisioned KnowledgePoints. Process Flow stable identity remains an explicit
non-goal, documented as a future task.