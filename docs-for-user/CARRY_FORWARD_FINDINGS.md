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

## From Phase 4.17.1 (Course Factory UX, source readiness, revision reliability)

| # | Finding | Impact | Notes |
|---|---|---|---|
| 12 | No automated browser test covers the Course Factory surfaces. The journey was driven manually; Playwright's synthetic click reached the button but produced no request on several actions, so those used DOM clicks. | A future regression in the UI would not be caught automatically, and the manual evidence cannot be replayed in CI. | Needs either an installed browser binary or a decision to allow one download; the click interception itself needs a separate look at the dev overlay. |
| 13 | The `preparing` source state was never observed live — the test upload became `ready` immediately — so the polling path is covered only by unit tests. | A timing bug in bounded polling could hide behind passing tests. | Reproduce with a large or slow upload once such a fixture exists. |
| 14 | German (`de`, `de-AT`) Course Factory copy is added but the layout was never rendered in a browser; only Persian RTL was checked. | Long German labels may overflow where Persian did not. | Visual check of `de-AT` on the review and lesson screens is still owed. |
| 15 | `npm run test:node` was not run in 4.17.1, and the vitest run reported 36 `Worker forks emitted error` entries with no failing test. | Node-side suites and the worker-fork errors are unverified. | Compare against a baseline run before treating the fork errors as environmental. |
| 16 | Superseded lesson drafts accumulate in a revision until explicitly discarded or the revision closes; there is no automatic cap. | A heavily revised course can grow without bound. | Deliberate (nothing is deleted implicitly); a future cap must be an explicit owner action. |

## From Phase 4.17 (AI Course Factory)

| # | Finding | Impact | Notes |
|---|---|---|---|
| 7 | Course Factory UI (list, review, approval, Persian RTL) has no browser evidence. | A rendering or interaction defect on the new surfaces would be invisible to the test suite. | **Partly closed in 4.17.1.** The full journey and Persian RTL were driven in the packaged browser (§4–5 of that record). No automated browser test exists, and Playwright's synthetic clicks were swallowed on some buttons, so part of it used DOM clicks. |
| 8 | A knowledge-base upload indexes without an embedding model only as a *failure* (`No active embedding model is configured`). Course Factory reads native page text, so it works, but `/api/course-factory/sources` can be transiently empty right after an upload while the KB entry is still registering. | A learner who selects a course source immediately after uploading may not see the document yet. | **Closed in 4.17.1.** `/sources` now reports `ready`/`preparing`/`unreadable` with reason codes plus a separate index state, and `/sources/pending` drives bounded polling, so a document that is not usable yet is listed rather than dropped. The indexing failure itself is unchanged and still reported truthfully. |
| 9 | `npm run i18n:check` exits 1 on `main` (parity and audit both). | The locale gate is red independently of any change. | **Still open, re-measured in 4.17.1** against a clean worktree at `821a782b`: de-AT 924 keys missing (82.3%), fa-IR 922 missing (50.3%). After 4.17.1 the same keys are missing but coverage rose to 82.6% / 51.0%, and the audit reports no course-factory finding. |
| 10 | Course generation is PDF-only, one source per course, and limited to the first N pages. | Long or multi-format sources produce a partial course. | Documented as limitations in the 4.17 record; no re-pin or sectioning flow exists. |
| 11 | No live generation provider is approved for Course Factory; only `deterministic-test-fake` exists. | There is no real model to evaluate for quality. | Requires the owner decisions listed in the 4.17 record §10. Unchanged by 4.17.1. |
