# Phase 4.26 — Learning Identity Decisions

## Overview

This document records the authoritative identity model for the end-to-end learning loop in
SmartTutor, distinguishing the different identifier domains and their relationships.

## Identity Domains

### 1. Course Objective (Course Factory)

| Field | Type | Description |
|-------|------|-------------|
| `course_id` | str | Published course identifier (e.g., `e2e-comp-course`) |
| `revision_id` | int | Course revision number (e.g., `1`) |
| `objective.id` | str | Objective identifier within a course revision (e.g., `o_comp_matrix`, `o_multi_map`) |
| `objective.text` | str | Objective description text |
| `objective.concept_ids` | list[str] | Concept IDs declared by the objective (e.g., `["c_photo", "c_respiration"]`) |

**Authority:** Course Factory (`deeptutor/learning/course_factory/`). Objectives are defined in
`CourseRevision.outline.modules[].objectives[]`.

### 2. Objective Concept / Entity (Course Factory)

| Field | Type | Description |
|-------|------|-------------|
| `concept.id` | str | Concept identifier within a module (e.g., `c_photo`, `c_chloro`) |
| `concept.name` | str | Concept display name (e.g., "Photosynthesis", "Chlorophyll") |

**Authority:** Course Factory (`CourseRevision.outline.modules[].concepts[]`).

**Relationship:** An objective declares which concepts it covers via `objective.concept_ids`.

### 3. Learner Knowledge Point (Adaptive Learning)

| Field | Type | Description |
|-------|------|-------------|
| `KnowledgePoint.id` | str | Knowledge Point ID within a learning path (e.g., `kp1`, `kp-photo`) |
| `KnowledgePoint.name` | str | Knowledge Point display name (e.g., "Photosynthesis") |
| `KnowledgePoint.type` | KnowledgeType | Knowledge type (memory, concept, procedure, design) |
| `KnowledgePoint.module_id` | str | Parent module ID |

**Authority:** Adaptive Learning (`deeptutor/learning/models.py`, `LearningProgress`).

**Relationship to Course Objective:** Currently resolved by **exact name matching**:
`KP.name == concept.name`. There is no explicit `course_objective_id` or `course_concept_id`
field on `KnowledgePoint`. This is a documented limitation (see below).

### 4. Learning Path

| Field | Type | Description |
|-------|------|-------------|
| `LearningProgress.book_id` | str | Path identifier (e.g., `e2e-multi-path-a`, `e2e-comp-path-a`) |
| `LearningProgress.name` | str | Path display name |

**Authority:** Adaptive Learning (`deeptutor/learning/storage.py`).

**Relationship:** One path contains multiple modules, each with multiple Knowledge Points.
Paths are per-learner and user-scoped.

### 5. Practice Item (Adaptive Learning)

| Field | Type | Description |
|-------|------|-------------|
| `PracticeItem.item_id` | str | Practice item ID (e.g., `item-kp1`) |
| `PracticeItem.knowledge_point_id` | str | The Knowledge Point this question targets |
| `PracticeItem.prompt` | str | Question prompt |
| `PracticeItem.options` | list[PendingOption] | Answer choices |
| `PracticeItem.expected_label` | str | Correct answer label |
| `PracticeItem.explanation` | str | Explanation shown after grading |

**Authority:** Adaptive Learning (`deeptutor/learning/practice.py`).

**Relationship:** `PracticeItem.knowledge_point_id` → `KnowledgePoint.id`.

### 6. Practice Session (Adaptive Learning)

| Field | Type | Description |
|-------|------|-------------|
| `session_id` | str | Session identifier (e.g., `practice:<uuid>`) |
| `path_id` | str | The learning path this session belongs to |
| `objective` (in session) | `{id, name}` | The Knowledge Point being practiced (`id` = KP ID, `name` = KP name) |
| `question` | PracticeQuestionCard | The question being answered |
| `resumed` | bool | Whether this is a resumed session |

**Authority:** Adaptive Learning (`deeptutor/learning/practice.py`).

**Relationship:** `session.objective.id` → `KnowledgePoint.id` → `PracticeItem.knowledge_point_id`.

### 7. Assessment Attempt (Adaptive Learning)

| Field | Type | Description |
|-------|------|-------------|
| `QuizAttempt.question_id` | str | The practice session ID |
| `QuizAttempt.knowledge_point_id` | str | The Knowledge Point ID |
| `QuizAttempt.module_id` | str | The module ID |
| `QuizAttempt.is_correct` | bool | Whether the answer was correct |
| `QuizAttempt.result` | str | Result type (correct, partial, incorrect) |
| `QuizAttempt.mastery_estimate` | float | Mastery after this attempt |

**Authority:** Adaptive Learning (`deeptutor/learning/storage.py`).

**Relationship:** `QuizAttempt.knowledge_point_id` → `KnowledgePoint.id`.

### 8. Source Evidence (Course Factory)

| Field | Type | Description |
|-------|------|-------------|
| `chunk_id` | str | Persisted chunk identifier (e.g., `chunk:comp-photo-light-0`) |
| `document_key` | str | Source document (e.g., `biology.pdf`) |
| `source_digest` | str | Content digest (e.g., 64 hex chars) |
| `section_title` | str | Section within the document |
| `page` | int | Page number |
| `citation.url` | str | (Released only after grading) |

**Authority:** Course Factory (`deeptutor/learning/course_factory/`).

**Relationship:** `citation.chunk_id` → persisted chunk → source document.

### 9. Mastery State (Adaptive Learning)

| Field | Type | Description |
|-------|------|-------------|
| `mastery_levels` | dict[kp_id, float] | Mastery per Knowledge Point (0.0–1.0) |
| `is_mastered()` | bool | Whether mastery exceeds the gate threshold |
| `display_mastery()` | float | Displayable mastery percentage |
| `objective_status()` | str | Status: new, learning, mastered |

**Authority:** `deeptutor/learning/policy.py` (`compute_mastery`, `is_mastered`).

**Relationship:** `mastery_levels[kp_id]` → `KnowledgePoint.id`.

### 10. Review State (Adaptive Learning)

| Field | Type | Description |
|-------|------|-------------|
| `repetition_states` | dict[kp_id, RepetitionState] | SR state per Knowledge Point |
| `review_queue` | list[ReviewTask] | Scheduled reviews |
| `RepetitionState.next_review_at` | float | Next review timestamp |
| `RepetitionState.interval_index` | int | Current review interval |

**Authority:** `deeptutor/learning/practice.py` (uses `SpacedRepetitionScheduler`).

**Relationship:** `repetition_states[kp_id]` → `KnowledgePoint.id`.

## Identity Resolution Flow (Current Implementation)

### Visual Tutor → Guided Practice (Tutor Router)

```
1. Client sends: {course_id, revision_id, objective_id, visual_element_id, visual_element_type}
2. Server resolves course → revision → objective (server-authoritative)
3. _resolve_element_concept_name():
   - concept/entity: verify element_id in _objective_concept_ids(module, objective)
   - entity: verify _comparison_evidence has a cell for this entity
   - step: verify step label in _objective_step_labels
4. concept_name = named.get(element_id)  (the concept's display name)
5. Candidate search: for each path, for each KP, if kp.name == concept_name → candidate
6. If >1 candidate → 409 (ambiguous)
7. If 0 candidates → 404 (no practice available)
8. practice_start(service, path_id, objective_id=resolved_kp_id)
9. Post-start verification: returned objective.id == resolved_kp_id
```

### Key Observation: Name-Based Matching

The connection between Course Objective concept and Adaptive Knowledge Point relies on
**exact display-name matching** (`kp.name == concept.name`). There is no explicit
`course_objective_id`, `course_concept_id`, or `course_id` field on `KnowledgePoint`.

This works in practice when:
- Concept names are unique within a learner's paths
- Concept names don't change between course revisions
- The learner's path was seeded with matching names

### Limitations of Name-Based Matching

1. **Duplicate names:** If two Knowledge Points have the same display name (e.g., "Photosynthesis"
   appears in two different courses/paths), the resolver returns 409 (ambiguous) rather than
   guessing. This is fail-closed but requires the learner to resolve the ambiguity manually.

2. **Renamed concepts:** If a course revision renames a concept (e.g., "Photosynthesis" →
   "Photosynthesis Process"), the existing Knowledge Point name won't match, and practice
   will not be available for that element until a new KP is created.

3. **Translated courses:** If a course is translated, concept names change, breaking the match.
   There is no language-independent identity bridge.

4. **Multiple modules:** If the same concept appears in multiple modules with the same name,
   the name match succeeds but may not be the intended one.

5. **No course scoping:** Knowledge Points don't store which course they belong to, so the
   resolver cannot filter by course. It searches all of the learner's paths.

### Recommended Minimal Improvement (Future Phase)

Add an optional `course_concept_id` field to `KnowledgePoint` that stores the course concept ID
(e.g., `c_photo`) when the path is created from a course. The tutor router would then prefer
`kp.course_concept_id == element_id` over name matching, falling back to name matching for
legacy paths without the field.

This is a small, backward-compatible change (field defaults to empty string, existing paths
continue to work via name matching). It does not require a database migration (the field is
part of the JSON-serialized `LearningProgress`).

### Current Fail-Closed Guarantees

1. If name matching returns >1 candidate → 409 (ambiguous), never guesses.
2. If name matching returns 0 candidates → 404 (no practice available).
3. If post-start verification fails (returned objective.id != expected) → 409 (pending_elsewhere
   or pending_ambiguous).
4. If an active session for a different KP exists → 409 (pending_elsewhere).
5. If an active session cannot be matched to a KP → 409 (pending_ambiguous).
6. Comparison matrix entities without a supported cell → 409 (no practice resolved).

## Identity-Mapping Table

| Transition | Source ID | Target ID | Resolution Mechanism | Fail-Closed? |
|-----------|-----------|-----------|---------------------|--------------|
| Course → Revision | `course_id` + `revision_id` | `CourseRevision.number` | Server-side `_revision_for_request` | ✅ (422 if invalid) |
| Revision → Objective | `objective_id` | `OutlineObjective.id` | Server-side `_find_objective` | ✅ (422 if not found) |
| Objective → Concept | `visual_element_id` | `OutlineConcept.id` | `_resolve_element_concept_name` | ✅ (404/409) |
| Concept → KP | `concept.name` | `KnowledgePoint.name` | Exact name match across paths | ✅ (404 if 0, 409 if >1) |
| KP → Practice Item | `KnowledgePoint.id` | `PracticeItem.knowledge_point_id` | Exact ID match | ✅ (PracticeNoQuestion if none) |
| KP → Practice Session | `KnowledgePoint.id` | `session.objective.id` | `practice_start` creates session | ✅ (post-start verification) |
| Session → Question | `session_id` | `question.objective.id` | Server-side validation | ✅ (404 if not found) |
| Question → Answer | `session_id` | `QuizAttempt.knowledge_point_id` | `submit_answer` grades via `grade_interaction` | ✅ (transactional) |
| Answer → Mastery | `QuizAttempt.knowledge_point_id` | `mastery_levels[kp_id]` | `compute_mastery` policy | ✅ (canonical policy) |
| Mastery → Review | `kp_id` | `repetition_states[kp_id]` | `SpacedRepetitionScheduler` | ✅ (canonical scheduler) |
| Review → Next Objective | `progress` | `NextStep.knowledge_point_id` | `next_objective()` policy | ✅ (pure function) |

## Architectural Invariants

1. **One `LearningProgress` per path** — stored in SQLite via `LearningStore`.
2. **One `LearningService.grade_interaction()` write path** — all assessment writes go through this.
3. **One `compute_mastery()` policy** — mastery is never independently calculated.
4. **One `SpacedRepetitionScheduler`** — review intervals are never independently calculated.
5. **One `next_objective()` policy** — adaptive recommendations come from the canonical policy.
6. **No parallel mastery model** — display mastery is derived from the canonical policy.
7. **No parallel review scheduler** — review dates come from the canonical scheduler.
8. **No parallel progress store** — all state is in `LearningProgress` via `LearningStore`.

## Test Coverage

The following tests verify the identity model and learning loop:

- `tests/multi_user/test_tutor_practice.py` — Tutor practice start/grace (12 tests)
- `tests/multi_user/test_tutor_practice_conflict.py` — Conflict/resume/ambiguous (9 tests)
- `tests/multi_user/test_tutor_practice_resolution.py` — Element resolution security (various)
- `tests/multi_user/test_tutor_practice_concurrency.py` — Route-level answer concurrency (2 tests)
- `tests/multi_user/test_tutor_comparison.py` — Comparison matrix API + browser (51 tests)
- `tests/multi_user/test_adaptive_concurrency.py` — Adaptive concurrency (9 tests)
- `deeptutor/learning/tests/test_policy.py` — Mastery policy (various)
- `deeptutor/learning/tests/test_guided_mastery_updates.py` — Mastery transitions (various)
- `deeptutor/learning/tests/test_adaptive_recommendations.py` — Adaptive recommendations (various)
- `deeptutor/learning/tests/test_course_revision_continuity.py` — Revision continuity (various)
- `deeptutor/learning/tests/test_grading.py` — Grading (various)
- `deeptutor/learning/tests/test_practice.py` — Practice (various)
- `deeptutor/learning/tests/test_scheduler.py` — Scheduler (various)
- `web/tests/e2e-live/tutor-practice.live.ts` — Live E2E (9 journeys)
- `web/tests/e2e-live/tutor-practice-conflict.live.ts` — Conflict E2E (3 journeys)
- `web/tests/e2e-live/tutor-comparison.live.ts` — Comparison E2E (10 journeys)

## Known Limitations (Phase 4.26 — partially superseded by Phase 4.27)

1. **Name-based matching:** The Course Objective → Knowledge Point resolution relies on exact
   display-name matching, which breaks under renaming, translation, or duplicate names.
   Recommended fix: add optional `course_concept_id` field to `KnowledgePoint`.

2. **No course scoping on Knowledge Points:** Knowledge Points don't store which course they
   belong to. The resolver searches all of the learner's paths.

3. **No explicit `course_objective_id` on Knowledge Point:** There is no direct link from a
   Knowledge Point back to the Course Objective it was derived from.

4. **Multiple Knowledge Points with same name:** The resolver returns 409 (ambiguous) rather
   than guessing. This is fail-closed but requires manual resolution.

5. **No stable concept identity across revisions:** If a course revision renames a concept,
   the existing Knowledge Point name won't match.



## Phase 4.27 Update

Phase 4.27 implemented the recommended identity bridge:

- Added `CourseConceptRef` model and optional `course_id`, `course_module_id`,
  `course_concept_id`, `course_concept_ref` fields to `KnowledgePoint`.
- Tutor resolver now prefers stable identity `(course_id, course_module_id,
  course_concept_id)` and falls back to exact-name matching only for unbound
  legacy Knowledge Points.
- Bound Knowledge Points from a different course/module/concept are excluded from
  legacy fallback.
- Full details: `docs-for-user/PHASE_4_27_STABLE_IDENTITY_REPORT.md`.


## Phase 4.28 Update

Phase 4.28 implemented automatic stable identity provisioning via the new course-to-learning-path
endpoint. Bound Knowledge Points are now created by the application (not just fixtures) with
correct CourseConceptRefs. See `docs-for-user/PHASE_4_28_COURSE_TO_LEARNING_PATH_REPORT.md`.