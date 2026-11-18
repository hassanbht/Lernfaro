# Phase 4.29 — Learner-Facing Course Enrollment & Learning Path Lifecycle

## Decision

**COMPLETE** — Learner-facing enrollment and lifecycle state are implemented and verified.
The backend endpoint from Phase 4.28 was hardened for same-user concurrency and
ownership; the Course Factory review UI now offers "Start Learning This Course" /
"Continue Learning" with honest revision-update status. No new learning engine,
mastery model, progress store, scheduler, or assessment pipeline was added.

## Git Baseline

- Repository root: `C:\Kplus_Project\DeepTutor-Product`
- Branch: `feat/phase-4.19-visual-tutor-foundation`
- HEAD: `159ca107d`
- Remotes: origin (push allowed), upstream (fetch-only; push sentinel)
- Staged: 0; commits made: none; `develop/` untouched.

## Phase 4.28 Endpoint Audit

- Route registered at `POST /api/course-factory/courses/{course_id}/learning-path`. Verified reachable.
- Auth: `require_auth` + `require_learning_surface`; learner identity via `user_from_token_payload`.
- Ownership: course loading moved inside `user_context(identity)`, so a course not in
  the learner's workspace yields 404.
- Only the current published revision is accepted (409 otherwise).
- Path persisted in the authenticated learner's `LearningStore`.
- `source_course_id` / `source_course_revision` persisted and restored.
- Every KnowledgePoint receives correct `CourseConceptRef` (verified live).
- Course Factory module IDs (`m1`) and Adaptive module IDs (`{course}_m0`) distinct.
- No PracticeItems or answer keys fabricated.
- Repeated calls return same path (`created: false`).
- Concurrency: `BEGIN IMMEDIATE` serializes writers; tested with 5 simultaneous
  requests -> exactly one `created: true`, rest `created: false`, identical `path_id`.
- Legacy paths unaffected (source fields default empty).

## Implementation Details

### Backend
- `deeptutor/learning/models.py`: added `source_course_id`, `source_course_revision` to `LearningProgress`.
- `deeptutor/api/routers/course_factory.py`: hardened `start_course_learning`
  (ownership inside user context, atomic mutate, concurrency-safe).
- `deeptutor/learning/service.py`: `list_progress` now includes source binding fields.

### Frontend
- `web/lib/course-factory-api.ts`: `startCourseLearning`, `StartLearningResult`.
- `web/lib/learning-api.ts`: `source_course_id` / `source_course_revision` on `ProgressSummary`.
- `web/components/course-factory/CourseReview.tsx`: learner entry point + lifecycle state.
- Locales: `en`, `de-AT`, `fa-IR`, `zh` keys added.

## UI Behavior

- Published course with no path: "Start Learning This Course" button.
- Click: disables button, calls endpoint, navigates to `/learning/mastery/{path_id}`.
- Revisit: "Continue Learning" link to existing path.
- Older revision: shows "Course updated — your learning path keeps the earlier
  revision." plus Continue Learning (no silent mutation).
- No path created on page open (read-only `fetchAllProgress`).

## Verification

- Backend targeted: 91 passed (course_factory + tutor_visual + multi_user adaptive).
- Frontend typecheck: exit 0.
- ESLint: 0 new errors on changed files.
- Production build: success.
- i18n:check: exits 1 due to pre-existing inherited locale debt; new keys present in all 4 locales.
- Live smoke (isolated `DEEPTUTOR_HOME`): path created + idempotent + stable refs + concurrency verified.

## Known Limitations

1. Revision reconciliation (full path sync on new course revision) is not implemented;
   only honest status is shown. Follow-up may use existing `ContinuityMapping`.
2. Process Flow steps remain on controlled legacy exact-name path (explicit non-goal).
3. No PracticeItems generated; question authoring remains separate.

## Final Git State

Unchanged HEAD `159ca107d`; no commits, pushes, or staging; `develop/` untouched.
All changes remain unstaged.