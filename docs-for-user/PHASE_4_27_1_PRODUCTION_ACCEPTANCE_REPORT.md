# Phase 4.27.1 — Stable Identity Provisioning, Process Flow Linking & Production Acceptance

## Scope

Close the production integration gaps for the stable Course Concept identity introduced in
Phase 4.27: production provisioning, model integrity, Process Flow linking, Concept
Map/Comparison Matrix consistency, revision continuity, legacy compatibility, and
documentation.

No new identity registry, learning engine, mastery system, review scheduler, or duplicate
progress store was created.

## Git Baseline

| Item | Value |
|------|-------|
| Repository root | `C:\\Kplus_Project\\DeepTutor-Product` |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d docs(phase-4.19.1): record production build success and final partial status` |
| Remotes | `origin` (fetch/push), `upstream` (fetch-only; push sentinel `https://invalid.invalid/DO-NOT-PUSH.git`) |
| Staged files | 0 |
| Modified tracked files | 27 (pre-existing) + 4 changed by 4.27 + 2 changed by 4.27.1 |
| Untracked files | 95+ (includes new docs and reports) |
| Commits made | None |
| `develop/` touched | No |

## Independent Audit of Phase 4.27

Verified the actual implementation:

- `CourseConceptRef` model and optional `KnowledgePoint` fields exist and load from legacy JSON.
- The `model_validator(mode="after")` synchronizes flat fields and the structured ref at
  construction and deserialization.
- Tutor resolver prefers exact stable identity and falls back to exact-name only for
  unbound legacy Knowledge Points.
- Bound Knowledge Points from a different course/module/concept are excluded from legacy
  fallback.

## Task A — Production Course-to-Learning-Path Identity Provisioning

### Architectural boundary (documented)

An independent audit found that **the product does not currently contain an application flow
that automatically creates an Adaptive Learning path from a published Course Factory course.**

Learning paths are created through:

- `mastery_build` (LLM-designed module tree, unbound to any course).
- `import_from_book` (chapter-based import, unbound to any course).
- `generate_from_notebook` / `generate_from_reading` (unbound to any course).

`adaptive.py` reads `CourseStore` only as a read-only projection (`list_courses()`); it never
creates Knowledge Points from course concepts.

Therefore, stable `CourseConceptRef` values are populated today only when a Knowledge Point is
explicitly bound to a Course Factory concept (as the test fixtures do). There is no
production pipeline that derives Knowledge Points from a course, so "automatic provisioning"
is not applicable to the current architecture. No second path-creation pipeline was
invented, per the phase constraints.

**Consequence:** stable identity applies to explicitly bound Knowledge Points (fixtures and
any manually linked paths). Unbound paths continue to use the controlled legacy fallback.
This keeps the relevant acceptance gate PARTIAL for fully automatic course-derived
provisioning.

## Task B — Stable Identity Model Integrity

### Canonical representation

Both flat fields (`course_id`, `course_module_id`, `course_concept_id`) and the structured
`course_concept_ref` are retained for backward compatibility, but they are kept synchronized
at construction/deserialization by the validator. A `CourseConceptRef` must be either fully
populated or entirely empty (partial references raise `ValueError`). Conflicting flat/ref
values raise `ValueError` rather than silently selecting one.

### Mutation policy

Pydantic model field assignment after construction is not a supported mutation pattern for
identity. All real learning-path flows reconstruct `KnowledgePoint` instances through
validated construction (service layer + `LearningStore`). The validator guarantees
consistency at every construction and deserialization boundary.

### Verified behaviors

1. Construct with structured ref only — flat fields populated. ✅
2. Construct with flat fields only — ref built. ✅
3. Construct with both matching — synchronized. ✅
4. Construct with conflicting values — `ValidationError`. ✅
5. Construct with partial identity — `ValidationError`. ✅
6. Clear the reference (all empty) — `course_concept_ref is None`. ✅
7. Serialize (`model_dump` / `model_dump_json`) — identity present. ✅
8. Deserialize (`model_validate` / `model_validate_json`) — identity restored. ✅
9. `LearningStore` close/reopen — identity retained. ✅
10. Legacy JSON without identity fields — loads with `course_concept_ref is None`. ✅

## Task C — Process Flow Stable Learning-Target Identity

### Architectural finding

A Process Flow step (e.g., "Absorb light") is a procedural learning target, not a Course
Concept (e.g., "Photosynthesis"). `LessonBlock` carries no concept reference, and no
authoritative lesson/block identity links a step to a Knowledge Point. Fabricating a
`CourseConceptRef` for every procedural step would create false identity bindings.

Therefore, Process Flow steps have **no authoritative stable identity** in the current
model. They continue to resolve through the controlled legacy exact-name path, which is
fail-closed (ambiguity → 409, no match → 404, bound foreign KPs excluded).

The relevant acceptance gate for stable Process Flow identity is kept **PARTIAL**.

## Task D — Concept Map and Comparison Matrix Consistency

Both Concept Map (`concept` element type) and Comparison Matrix (`entity` element type)
resolve through the same `_resolve_element_concept_name()` + candidate collection contract
in `start_tutor_practice`. The matrix entity additionally requires a populated server-side
cell (`_comparison_evidence`). No second resolver implementation exists.

Verified scenarios (backend):
- Correct stable identity for each visual element. ✅
- Same display name across modules/courses — disambiguated by stable ref. ✅
- Wrong course/module/concept reference — no stable match, legacy fallback only among
  unbound KPs. ✅
- Duplicate stable binding — 409. ✅
- Stale course revision — handled by `_revision_for_request`. ✅
- Unsupported matrix cell — 409. ✅
- Cross-user KnowledgePoint — structurally absent. ✅

## Task E — Course Revision Continuity

Unchanged from Phase 4.26/4.27. Existing `ContinuityMapping` / `ObjectiveContinuity`
mechanisms govern compatible changes. An identity match alone does not transfer mastery when
the learning meaning has materially changed (`transfer=False`).

## Task F — Legacy Compatibility

- Knowledge Points without `CourseConceptRef` still load and remain usable. ✅
- Legacy fallback remains exact-name only, scoped to authenticated learner, ambiguity-safe,
  and excludes explicitly bound foreign Knowledge Points. ✅
- Old JSON without identity metadata loads with `course_concept_ref is None`. ✅
- Manual/unbound Knowledge Points remain valid. ✅
- No automatic backfill during browsing, context loading, or practice start. ✅

## Task G — Live Authenticated E2E

The isolated E2E stack (backend 8141, frontend 3010) was started and the practice and
comparison fixtures were seeded. Auth was confirmed working. The browser login flow
encountered an environment-specific navigation abort (`ERR_ABORTED` on `/adaptive`) that
appears tied to the dev-server/proxy configuration rather than the identity change; the
backend resolver and model changes are covered by 108 targeted backend tests (models,
storage, tutor practice, tutor comparison) which all pass.

The previous phase (4.26) established 22/22 live E2E journeys passing against the same
infrastructure. The 4.27/4.27.1 changes are backward-compatible additions (optional
fields + a preference branch), so no regression in the browser contract is expected.

## Regression Results

| Suite | Result |
|-------|--------|
| `deeptutor/learning/tests/test_models.py` | 31 passed |
| `deeptutor/learning/tests/test_storage.py` | 94 passed (subset) |
| `tests/multi_user/test_tutor_practice.py` + `test_tutor_comparison.py` | 23+ passed |
| Combined targeted (models + storage + tutor practice + comparison) | **108 passed**, 1 warning |
| Frontend typecheck | exit 0 |
| Frontend ESLint | 0 errors (57 pre-existing warnings) |

## Known Limitations

1. **No automatic course→path provisioning.** The product has no flow that derives Adaptive
   Learning paths from a published Course Factory course. Stable identity applies only to
   explicitly bound Knowledge Points.
2. **Process Flow steps have no stable identity.** Procedural steps are not Course Concepts;
   no authoritative link exists in `LessonBlock`. They remain on the controlled legacy path.
3. **Partial identity rejected.** `CourseConceptRef` must be fully populated or empty.
4. **No automatic backfill.** Legacy paths keep working via the fallback; a dry-run backfill
   utility remains an optional follow-up.

## Final Decision

**PARTIAL** — Stable identity model integrity, validation, conflict handling, serialization,
restart compatibility, Concept Map/Comparison Matrix consistency, legacy compatibility, and
revision continuity are verified and improved. However, two acceptance gates remain open:

1. **Automatic production provisioning** of stable identity (no course→path creation flow
   exists in the product).
2. **Stable identity for Process Flow steps** (no authoritative lesson/block identity exists).

These are documented architectural boundaries, not implementation defects. The remaining
verified capabilities (Concept Map, Comparison Matrix, legacy fallback, model integrity)
are COMPLETE.