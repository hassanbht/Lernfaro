# Phase 4.18 — Adaptive Learning 2.0

**Status: COMPLETE for scoped adaptive-learning implementation; findings 38–40 dispositioned.**

## 1. Git commits

Start `4eb724ef`; branch `feat/phase-4.18-adaptive-learning-2`. origin = `git@github-personal:hassanbht/SmartTutor.git`; upstream fetch = HKUDS/DeepTutor.git, push sentinel unchanged.

## 2. Prerequisite assessment (4.17.5)

- Assessment projection uses `ORDER BY occurred_at DESC, rowid DESC` (11 tests passed).
- Multi-source cards summarize via `sourceSummary` (Finding 39 fixed).
- `lesson_empty` no longer aborts whole job (Finding 38 fixed).
- KB `kb_config.json` is single-current-KB by design (Finding 40 = harness artifact).

## 3. Existing progress / mastery / review

Authoritative stores reused, not duplicated: `LearningProgress` (`models.py`), `policy.py` gate, `adaptive.py` pure projections (`collect_paths`, `decide`, `learning_dashboard`, `path_evidence`, `knowledge_gaps`). Mastery per objective. Spaced-repetition queue authoritative; adaptive reads due reviews.

## 4. Assessment ordering

`occurred_at DESC, rowid DESC` preserved; old retry cannot rewind newer answer.

## 5. Findings 38–40

- 38 FIXED: unresolved lesson placeholder, job succeeds, blocks publication.
- 39 FIXED: `first + N more`.
- 40 CLASSIFIED: harness artifact; no architecture change.

## 6. Architecture

Published Course → Objectives → Activity → Accepted Results → Mastery → Gaps → Recommendation → Activity → Evidence → Updated Mastery. No new persistence; `LessonState` gained `unresolved`.

## 7. Mastery states

`adaptive_state`: not_started/introduced/learning/developing/proficient/mastered/needs_review. `evidence_summary`: amount, accuracy, recency, consistency, difficulty, confidence, insufficient evidence. Single correct ≠ mastery; single wrong ≠ erase mastery.

## 8. Recommendation policy

Deterministic hierarchy: due review → unmet prerequisite → guardian focus → practice below gate → revisit → continue. Carries reason_key, reason_params, sources, confidence, policy_version. No model calls.

## 9. Prerequisite graph

Reuses Course Factory edges; cycle detection via `_prerequisite_cycle`; unmet → `TYPE_PREREQUISITE`; safe fallback to course order.

## 10. Frontend

`web/lib/adaptive-display.ts` helpers; `CourseFactoryPage.tsx` source summary.

## 11. Test commands

- `pytest ...test_adaptive_mastery_states.py ...test_adaptive_recommendations.py ...test_lesson_empty_resilience.py -q` → 30 passed.
- `pytest ...test_assessment_submission_ordering.py -q` → 11 passed.

## 12. Provider restrictions

No external AI/embedding/model/browser/OCR/ASR/TTS/avatar. Deterministic rules, not a trained model. adults_only enforced. Owner-scoping preserved.

## 13. Known gaps

Lexical BM25 remains; no screen-reader transcript.

## 14. Delivery

Committed on feature branch, merged to main, pushed to origin only. Upstream untouched.
