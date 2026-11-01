# Carry-forward findings

Findings raised in earlier phases that are **not** fixed and must not be
silently dropped. Each entry says what is unverified or broken, what it costs,
and whether a later phase depends on it. An entry is removed only when a phase
closes it with evidence and says so here.

## From Phase 4.16.7 (learning journey completion & Windows reliability)

| # | Finding | Impact | Status in 4.17 |
|---|---|---|---|
| 1 | The approved-AI-draft → practice-session chain has never been driven as one journey. Draft approval and the Practice lifecycle each have separate evidence. | An integration defect between them would go unnoticed. | **Still open.** Course Factory does not use question drafts, so it neither depends on nor closes this. |
| 2 | Dito selected-text hand-off is unverified in the packaged browser. | A notebook-to-practice path may be broken in the UI. | **Still open.** Not touched. |
| 3 | Draft Review RTL is unverified (Persian). | Persian learners may see a broken layout on that surface. | **Still open.** Course Factory also has no browser verification (§14 of the 4.17 record). |
| 4 | The Playwright browser journey skips when Chromium is absent; no browser binary is downloaded by policy. | Automated browser evidence is opt-in and currently absent. | **Still open.** 4.17 added no browser test. |
| 5 | The reported Windows Calendar 500 was not reproduced with the backend available; a 500 was reproduced only when the Next proxy's backend was deliberately stopped (`ECONNREFUSED`). No timezone fix was justified. | The proxy reports an upstream outage as a bare 500 instead of 502/503. | **Still open.** Deliberately unchanged: it affects every proxied route and is its own decision. |
| 6 | Full Vitest, Node, pytest and Production Build results were not established by 4.16.7. | Unknown regressions outside the suites that were run. | **Still open.** 4.17 ran only the suites listed in its §13; `vitest` and `npm run build` were not run. |

## From Phase 4.17 (AI Course Factory)

| # | Finding | Impact | Notes |
|---|---|---|---|
| 7 | Course Factory UI (list, review, approval, Persian RTL) has no browser evidence. | A rendering or interaction defect on the new surfaces would be invisible to the test suite. | Typecheck and ESLint pass; that is not visual verification. |
| 8 | A knowledge-base upload indexes without an embedding model only as a *failure* (`No active embedding model is configured`). Course Factory reads native page text, so it works, but `/api/course-factory/sources` can be transiently empty right after an upload while the KB entry is still registering. | A learner who selects a course source immediately after uploading may not see the document yet. | Pre-existing ingestion behaviour, not introduced here. Retry resolves it. |
| 9 | `npm run i18n:check` exits 1 on `main` before this phase (parity and audit both). | The locale gate is red independently of any change. | Verified against a clean worktree at `d44ecf74b`. Not this phase's to fix. |
| 10 | Course generation is PDF-only, one source per course, and limited to the first N pages. | Long or multi-format sources produce a partial course. | Documented as limitations in the 4.17 record; no re-pin or sectioning flow exists. |
| 11 | No live generation provider is approved for Course Factory; only `deterministic-test-fake` exists. | There is no real model to evaluate for quality. | Requires the owner decisions listed in the 4.17 record §10. |
