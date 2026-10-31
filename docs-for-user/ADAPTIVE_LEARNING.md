# Adaptive Learning — deterministic study recommendations

**Phase 4.11 status: partially complete.** The decision engine, its persistence,
the HTTP API and the learner page exist, and the engine/API are verified by
tests. The page has **not** been typechecked, built or rendered in a browser:
this checkout has no `frontend` dependencies installed and nothing was
installed for this phase.

This document describes what the product actually does today. It is not a
description of machine learning: there is no model, no training, no external
service and no opaque score. The engine is a documented, versioned, deterministic
ruleset (`adaptive.v1`) over the Mastery Path records the product already keeps.

## 1. What "adaptive" means here

The engine answers one question — **what should this learner work on next, and
why?** — and it answers from evidence that already exists:

- the per-objective mastery gate (`deeptutor/learning/policy.py`), which is the
  same gate the mastery tutor uses every turn;
- the spaced-repetition queue (due items, forgetting risk);
- graded attempts and their outcomes;
- teaching records (what was explained, what was practiced);
- whether a question is already awaiting an answer;
- an *active* guardian's structured request for extra practice on one path
  (tiebreaker only — see §6);
- the learner's own dismissal of previous advice.

Nothing else. In particular, the engine does not write to any learning record,
does not change a grade, does not create mastery and does not alter the
curriculum. It proposes; the learner acts on the existing surfaces.

## 2. Evidence inventory

| Signal | Source | Ownership | Used? | Why |
| --- | --- | --- | --- | --- |
| Objective mastery | `LearningProgress.mastery_levels` / `qualitative_mastery` via `policy.display_mastery` | The learner's workspace (`data/users/<id>/learning/mastery.sqlite3`) | **Yes** | It is the authoritative gate; reusing its semantics avoids a second definition of "learned" |
| Objective status (new/learning/mastered) | `policy.objective_status` | same | **Yes** | Distinguishes untouched work from work in progress |
| Next step (`review`, `practice`, `assess`, `probe`, `teach`, `answer_pending`, `complete`) | `policy.next_objective` | same | **Yes** | The tutor's own decision, not reinterpreted |
| Due reviews + forgetting risk | `progress.review_queue` | same | **Yes** | The scheduler already decided these are due |
| Graded attempts (counts, correctness) | `progress.quiz_attempts` (non-voided) | same | **Yes** | Gives evidence *strength*: one attempt is "limited", repeated attempts are "supported" |
| Open error records | `progress.error_records` | same | **Yes** | Confirms repeated difficulty rather than a single slip |
| Teaching records | `progress.explained_objectives` via `policy.learning_stage` | same | **Yes** | Separates "seen but not practised" from "never seen" |
| Pending question | `progress.pending_question` | same | **Yes** | Answering it is genuinely the next step |
| Guardian practice request | `guardian_feedback` record with `kind="practice_focus"`, re-checked against an active relationship | `data/system/guardian_feedback` | **Tiebreaker only** | Reorders paths; never changes mastery, threshold or difficulty |
| Learner dismissal | recommendation store | `data/system/adaptive` | **Yes** | Suppresses the same objective + kind for a cooldown |
| Reading progress | `LearningStore.list_reading_records` | learner workspace | **No** | The record carries a material id and a percentage but no learner-facing title or route; naming one would mean inventing it |
| Session activity / time on task | `services/session` | learner workspace | **No** | A page view is not understanding and time spent is not mastery (§5 of the phase brief) |
| Practice difficulty (`PendingQuestion.difficulty`) | model-authored metadata on a posed question | learner workspace | **No** | There is no learner-facing difficulty control, so no rule may claim the exercises became easier or harder |
| Free-form guardian note text | `guardian_feedback.message` | learner inbox | **No** | Natural-language prose is data, never an instruction or a verified assessment |

A source that cannot be read is reported (`unavailable`) and its metric is
omitted. It is never turned into a zero, a low mastery value or a failure.

## 3. The rules (`adaptive.v1`)

Implemented in `deeptutor/learning/adaptive.py`. Each rule is a pure function of
one path's evidence, so the same input always yields the same candidate.

| Reason key | Evidence required | Recommendation | Explanation shown | Does not apply when |
| --- | --- | --- | --- | --- |
| `reviewDue` | `next_objective` returns `review` (a queue item is due) | Review that objective | "…is due for review. Reviewing it now keeps what you already learned from fading." | Nothing is due, or the item's objective is deferred |
| `answerPending` | A posed question is awaiting an answer | Answer it, then continue | "A question on … is waiting for your answer." | No pending question |
| `practiceBelowGate` | Gate says `practice`; **one** recorded attempt | Practise the objective | Names the current mastery and the threshold, and says one attempt is a starting point, not a judgement | Fewer than one attempt, or the objective already clears the gate |
| `practiceAfterMistakes` | Gate says `practice`; **two or more** attempts, or an open error record | Practise again | Same numbers, evidence labelled "repeated" | As above, with less than two attempts and no open error |
| `explanationNeeded` | Gate says `assess` (qualitative objective) | Explain the idea in your own words | "This objective is cleared by explaining it, not by a quiz score." | The objective is quantitative or already cleared |
| `revisitLesson` | Untouched objective whose teaching record exists (`partially_explained`, `teaching_record_unverified`) | Revisit the lesson before practising | "You have looked at … but have not practised it yet." | No teaching record |
| `nextObjective` | First not-mastered, untouched objective | Continue to it | Names how many objectives are mastered out of the total | Every objective mastered |
| `outlineMissing` | Path exists but has no modules | Design the outline | "…has no objectives yet, so there is nothing to practise." | The path has an outline |
| `noActivePaths` | No active path at all | None — state only | "Create a learning goal and the tutor can suggest what to study next." | Any path exists |
| `allPathsComplete` | Every path complete, nothing due | None — state only | "All … learning goals are complete…" | Any path still has open work |
| `evidenceUnavailable` | No usable evidence, or the store could not be read | None — state only | "Your learning progress could not be read, so nothing is recommended. Your usual study path is unchanged." | Evidence exists |
| `dismissedRecently` | Every supported candidate is inside its dismissal cooldown | None — state only | "You set the last suggestion aside…" | A candidate is not suppressed |

**Difficulty adjustment is disabled, deliberately.** A rule that said "try an
easier level" would be a claim the product cannot honour: practice questions are
authored by the tutor, there is no per-learner difficulty setting, and nothing in
the learning store records a difficulty a learner chose. Instead the advice stays
on the objective, and the page never claims the exercises themselves changed.

### Ranking (deterministic)

Candidates are ordered by tier, then by a stable key:

1. a due spaced-repetition review (highest forgetting risk first, then the most
   due items, then path id);
2. a path an *active* guardian asked for extra practice on;
3. practice on an objective already in progress;
4. revisiting a lesson that was taught but not practised;
5. continuing to the next untouched objective.

Inside tiers 2–5 the most recently touched path wins, then the path id. Two
identical requests therefore return the same advice, in the same order; a test
pins this.

## 4. Lifecycle and reassessment

Records live in `deeptutor/multi_user/adaptive_store.py`.

| Status | Meaning | Entered by |
| --- | --- | --- |
| `proposed` | Created, not yet delivered | the store, transiently |
| `presented` | The client received it | `GET /api/adaptive/next` |
| `accepted` | Learner chose to act on it | learner action |
| `dismissed` | Learner set it aside | learner action; adds a cooldown key |
| `completed` | The gate now shows the objective achieved (or the review is no longer due) | evidence, never a page view |
| `superseded` | Different advice replaced it | a later decision |
| `expired` | No response for 7 days | time |

Documented constants:

- **One active recommendation per learner** (`proposed`/`presented`/`accepted`).
  A refresh with unchanged evidence refreshes the numbers and keeps the record,
  so a page reload does not re-prompt and cannot produce two competing "next
  steps".
- **Dismissal cooldown: 48 hours**, keyed by `path|objective|type`. Dismissing
  "more practice" does not silence a spaced-repetition review of the same
  objective.
- **Unanswered TTL: 7 days.** Older advice expires rather than lingering.
- **History cap: 50 records**, dismissals 100. The active record is never pruned.

### Outcome ("did the last recommendation help?")

When a record closes, the store compares the mastery captured with the advice to
the mastery the gate reports now, and stores:

```json
{"change": "improved|unchanged|declined", "mastery_before": 0.4, "mastery_after": 0.9, "attempts_added": 2}
```

`improved` requires a **+0.05** movement, `declined` a **−0.05** movement;
anything smaller is `unchanged`. If the objective is no longer in the evidence
(path rebuilt or deleted) the outcome is `null` — "cannot compare", which is a
different fact from "nothing changed". The learner sees this in the history
section, worded as a measurement, not a verdict.

## 5. Persistence, authorization and privacy

- **Store:** one JSON document per learner at
  `data/system/adaptive/<account-id>.json`, written with the project's
  lock-and-atomic-replace helper. Unreadable JSON raises
  `AdaptiveStorageError` → **HTTP 503**; it never reads as "nothing recommended
  yet". A record filed under another learner's id is discarded as corruption.
- **Scope:** the router derives the learner from the authenticated session and
  reads the learning store inside that learner's `user_context`, so path data can
  only come from their own workspace.
- **No id parameters:** there is no account id anywhere in the API. A
  recommendation id belonging to another account answers **404**, identical to a
  missing id.
- **No admin bypass:** an administrator gets no access to a learner's
  recommendations. The administrator console keeps its own, separate account
  report.
- **Stored fields:** identifiers, names the learner already sees, numeric
  evidence (mastery, threshold, counts), the reason key and its parameters, the
  rule version, timestamps and the outcome. Answers, feedback prose, journal
  notes, document text and model output are never copied.
- **Deletion:** deleting an account removes its recommendation document
  (`identity.delete_user`).
- **Failed evidence:** if the mastery store cannot be opened, the response says
  `evidenceUnavailable` and recommends nothing; it does not fail open with a
  fabricated suggestion.

## 6. Guardian input boundary

Phase 4.10's feedback channel gained one optional, validated field:
`focus_path_id` (128 chars, `[A-Za-z0-9_-]`). A guardian with an **active**
relationship may attach it to a note to ask for extra practice on one path.
When a note has no such field the record keeps exactly its previous shape.

The adaptive engine re-verifies the relationship **at read time**
(`guardian_focus_path_ids` → `guardian_can_access(...)`) and only counts paths
that are still among the learner's own active paths. Consequences, all tested:

- a revoked relationship contributes nothing, although the note stays in the
  learner's inbox;
- a request naming another learner's path or a deleted path is ignored;
- the request changes **which** path comes first, never the mastery value, the
  threshold, the gate or the difficulty;
- the note's prose is never parsed, so it cannot act as an instruction;
- the learner's page shows one line: "A guardian asked for extra practice on
  this topic", and the sources list says `guardian_focus` — the influence is
  visible, not hidden.

## 7. Learner experience

Route `/adaptive` (`web/app/(utility)/adaptive/page.tsx`), linked from
`/profile`:

- the recommended activity, its path/objective, and a plain-language reason;
- the measured evidence (current mastery, required mastery, recorded attempts,
  incorrect attempts, reviews due, objectives mastered) — only values the server
  sent;
- a "limited evidence" marker when the rule ran on a single observation;
- **Start** (records `accepted`, then opens the existing mastery surface in the
  right mode: study, review or outline) and **Set this aside** (confirmation
  dialog, then a refresh);
- recent suggestions with status and the measured outcome;
- honest empty states for "no goal yet", "not enough evidence",
  "everything complete" and "you set the last one aside".

The page never shows a percentile, an ability score, another learner's data or an
internal threshold beyond the objective's own published gate (which the mastery
map already shows). Logic lives on the server: the client only chooses copy,
formats numbers and builds the route.

## 8. Localization, direction and accessibility

74 new keys across `en`, `de`, `de-AT`, `fa-IR`, `pl`, `uk`, `zh`; `fr` remains
the knowingly partial catalog and falls back to English. Catalog totals after
this phase: **5,742** keys in `en`/`de`/`de-AT`/`fa-IR`/`zh`; Persian **1,668**
translated values (**29.0%**, floor 26%); `de-AT` 5,497 (95.7%, floor 95%);
`zh` 5,674; `uk` 5,658; `pl` 5,620. `i18n_parity` exits 0.

Type labels are namespaced ("Review step") on purpose: the product already uses
"Review" for proofreading, and reusing it would render the mastery review as
審阅 instead of revision.

The page uses logical utilities only (`ms-*`, `me-*`, `rtl:rotate-180` for the
arrow), labelled controls, `aria-labelledby` sections, `role="alert"` errors, a
`role="img"` bar with a text label, and state words that carry meaning without
colour. **No browser, dev server or Playwright run happened**, so Persian RTL
and Austrian German layout of `/adaptive` are unrendered, exactly as reported for
`/guardian` in Phase 4.10.

## 9. Validation (commands and real results)

Run from `D:\Project\DeepTutor-Product` unless noted. `pytest` is not installed
in this checkout; the Python suites below ran under a small pytest-compatible
harness that supplies the repository's own fixtures — it is not the project's
normal test command, and this is stated wherever results are reported.

| Command | Result |
| --- | --- |
| `python -m compileall -q deeptutor/learning/adaptive.py deeptutor/multi_user/adaptive_store.py deeptutor/api/routers/adaptive.py …` | exit 0 |
| `python -c "from deeptutor.api.main import app; …"` | exit 0; 5 `/api/adaptive` routes registered |
| `python <harness> tests/multi_user/test_adaptive.py` | **19 passed, 0 failed** |
| `python <harness> tests/multi_user/test_guardians.py tests/multi_user/test_guardian_dashboard.py` | **21 passed, 0 failed** (previous phase's assertions unweakened) |
| `python <harness> tests/multi_user/test_identity_and_paths.py test_account_presets.py test_learning_policy.py` | part of a **45 passed, 0 failed** batch |
| `python <harness> <9 auth/identity/commerce modules>` | **143 passed, 0 failed** |
| `python <harness> tests/i18n/test_persian_and_austrian_locales.py tests/i18n/test_german_locale.py` | **50 passed, 0 failed** |
| `node scripts/i18n_parity.mjs` | exit 0 (`OK`) |
| `node --test tests/adaptive-display.test.ts tests/guardian-display.test.ts tests/locale-direction.test.ts tests/commerce-display.test.ts` | **31 passed, 0 failed** (10 of them new) |
| static key check over the new page and helpers | 74 keys referenced, all present in `en`; placeholders match in all six translated catalogs |

What the new tests cover: gate-grounded practice advice; single-attempt
"limited" wording; a finished path yielding no candidate and an explicit
complete state; due review outranking practice; guardian focus changing rank but
not evidence; byte-identical decisions for identical input; dismissal silencing
one objective and one kind only; missing evidence reported rather than scored as
zero; an outline-less goal; measured outcome transitions; no private content in a
record; one stable recommendation per learner; cross-account 404s; accept,
dismiss and invalid transitions (`409`); completion only from evidence (a page
view leaves it open) with `improved` outcome; guardian focus requiring an active
relationship and ignoring a foreign path; a corrupt store failing closed with
`503` while another learner is unaffected; accept/dismiss leaving the learning
store's revision, mastery, attempts and update stamp unchanged; deletion cleanup.

**Not run:** `pytest` itself, ESLint, production build, vitest, Playwright, and
any browser rendering — `pytest` is absent, and no dependency was installed. The
PostgreSQL `trust`/restart safety follow-up from Phase 4.9 is still unconfirmed;
this phase used no database.

**Update (Phase 4.12):** `web/node_modules` turned out to be present, and
`tsc --noEmit` reported two errors against this page — `Property 'confidence'
does not exist on type 'AdaptiveRecommendation'` — plus an undefined `isAdmin`
in `/guardian`. Everything below was fixed and then verified; the headings say
what was actually wrong, because each one was a real failure a reader would hit.

1. **`confidence` was dropped between the engine and the page.** The engine
   computed `supported`/`limited` per candidate and the store never persisted
   it, so the badge could never have rendered. The record now carries it,
   through a closed vocabulary (`supported`, `limited`) where an unrecognised
   value reads as the weaker claim, and a record written before this change
   reads as `limited` rather than as measured evidence.
2. **Pressing Start broke the page.** `refresh()` re-presented the active record
   on every visit, and `accepted → presented` is not a legal transition, so the
   first `GET /api/adaptive/next` after the learner's own primary action raised
   `TransitionError` and answered **500** — permanently, until the record
   expired. Only a `proposed` record is now marked `presented`; an accepted one
   keeps its status. Regression test:
   `test_accepting_advice_still_loads_the_next_visit`.
3. **Reason titles rendered raw placeholders.** The page interpolated the body
   with `reason_params` but not the title, so the card read
   `Continue with {{objective}}`. Both now share the same parameters.
4. **RTL and Persian copy.** The Back arrow is mirrored in RTL, and six keys on
   this surface that still carried English values in `fa-IR` (`Refresh`,
   `Start review`, `Accepted`, `Completed`, `Expired`, `Unknown`) are translated.
   The confirmation button no longer reuses the past-tense status label
   ("was set aside"), which made the dialog read as a completed action.
5. **`isAdmin` was undefined** in `/guardian` (Phase 4.10's page): it was used
   for the administrator note and read from `useAuthStatus()` now, so the page
   no longer throws a `ReferenceError` for a signed-in non-learner.

The frontend also could not build tests at all: `rehype-katex` ships no type
declarations, so `npm run typecheck` and `npm run test:node` failed before
running anything. `web/types/rehype-katex.d.ts` declares it as the rehype plugin
it is used as. Three stale assertions in the existing suite were corrected to
match the product as it now is: the response-language option count (16, with
`fa` among them), `LanguageScript` as a pre-hydration script (the same exception
`ThemeScript` already has), and German copy that had drifted into the formal
address and an em dash.

**Verified after these changes:** `npm run typecheck` exit 0; `npm run test:node`
**1358 passed, 0 failed**; `npm run i18n:check` exit 0; `npm run lint` exit 0 on
every touched file; `DEEPTUTOR_NEXT_DIST_DIR=.next-verify npm run build` exit 0;
the adaptive suite **20 passed, 0 failed** under the pytest-compatible harness.
The page was then rendered in a real browser against a running backend, in
English and in `fa-IR`: the suggestion and its reason display, **Start** opens
`/learning/mastery/<path>/sessions` on the recommended objective, **Set this
aside** persists through a confirmation and a reload, `dir="rtl"` with Persian
copy throughout, and no JavaScript console error and no 500 in the network log
(including immediately after Start, which is the path that used to 500).

**Final Phase 4.12 verification** re-ran the whole web baseline after the video
work: `tsc --noEmit -p tsconfig.json` reports **0 errors**, `scripts/build.mjs`
passes, and the 16 Phase 4.12 node tests pass (11 display + 5 German locale
quality). The earlier six-error baseline is closed.

## 10. What does *not* change automatically

- No grade, attempt history, mastery value, completed lesson or review schedule
  is written by the engine. It is read-only over the learning store.
- Accepting or dismissing a recommendation changes only the recommendation
  record. The tests assert the learning store is untouched by lifecycle calls.
- No curriculum progression is automated: "Start" opens the surface where the
  learner does the work. Nothing is marked complete because a page was opened.
- No account is restricted, locked or downgraded, and no punitive rule exists.

## 11. Remaining decisions and limits of this engine

| Item | Status |
| --- | --- |
| Recommendation engine | **Implemented**, deterministic `adaptive.v1` |
| Recommendation API and learner page | **Implemented**; typechecked, built and rendered (en, `fa-IR`) |
| Rule lifecycle, cooldown, outcome measurement | **Implemented and tested** |
| Guardian structured practice request | **Implemented and tested** (tiebreaker only) |
| Practice difficulty adaptation | **Disabled** — no supported learner-facing control |
| Reading / session-time signals | **Excluded by design** |
| Machine learning or external model | **Not used** — deliberately, and not claimed |
| Pedagogical or clinical validation | **Not claimed**; no efficacy study exists |
| Re-tuning thresholds | Owner/product decision, requires evidence this phase cannot produce |
| Legal/guardian verification | Unchanged owner decision (Phase 4.10) |
| Adaptive use of guardian prose | **Not implemented** — prose is data, not instruction |
| Commerce, checkout, entitlements | Unchanged; still closed pending owner decisions |
| Educational video (Phase 4.12) | Script/storyboard, review, source revalidation and job machinery shipped; no approved provider or media runner, so no video (see `docs-for-user/PERSONALIZED_VIDEO_GENERATION.md`) |

## 12. Verdict

| Capability | Status |
| --- | --- |
| Evidence audit and signal inventory | **Complete** |
| Deterministic rule engine over real signals | **Complete and tested** |
| Per-recommendation explanation grounded in evidence | **Complete** |
| Insufficient-evidence fallback without fabricated scores | **Complete and tested** |
| Ownership and authorization (server-side) | **Complete and tested** |
| Lifecycle, deduplication, cooldown, outcomes | **Complete and tested** |
| Read-only guarantee over learning records | **Complete and tested** |
| Guardian signal revocation semantics | **Complete and tested** |
| Learner page | **Implemented, typechecked, built and rendered** |
| Documentation | **Complete** |

**Phase verdict: partially complete for the phase, complete for the learner
page.** The adaptive behaviour was verified end to end at the engine and HTTP
layers, and the page is now inside the typecheck and the production build (see
§12.1). The remaining partial item is not the page: it is the product decisions
still open at the end of §12 (difficulty control, threshold tuning).

## 12.1 Phase 4.12.8 — audit of the page against the engine, and a rendered check

The page already existed. Rather than rewrite it, it was checked against what the
engine actually emits, and left unchanged because no gap was found:

- **Every reason key has copy.** The engine's closed enum (`deeptutor/learning/adaptive.py`)
  lists twelve reasons — `reviewDue`, `answerPending`, `practiceBelowGate`,
  `practiceAfterMistakes`, `explanationNeeded`, `revisitLesson`, `nextObjective`,
  `outlineMissing`, `noActivePaths`, `allPathsComplete`, `evidenceUnavailable`,
  `dismissedRecently` — and all twelve have a title and body in
  `web/lib/adaptive-display.ts`. A new server reason would fall back to
  "Recommended next step" rather than printing a raw identifier, and the test
  suite pins the known set.
- **Every sentence's placeholders are supplied.** `reviewDue` interpolates
  `{{objective}}` and `{{path}}`; `nextObjective` adds `{{mastered}}` and
  `{{total}}`; `outlineMissing` needs only `{{path}}`; `allPathsComplete` needs
  `{{paths}}`. Each is set at the point the candidate is built, so no learner reads
  a literal `{{...}}`.
- **The evidence rows are fields the store persists.** `_canonical_evidence`
  filters candidates down to the known numeric evidence keys, and the rows shown are
  a subset of those, so the panel cannot display a number the record never carried.
- **Navigation is a real conversation.** `recommendationRoute` resolves through
  `masterySessionRoute` to `/learning/mastery/<path>/sessions?mode=review|outline`,
  the same route the mastery surface uses; a general recommendation falls back to the
  mastery home rather than a fabricated deep link.
- **Honest states remain honest.** A missing mastery value renders no bar and no
  0%; `limited` confidence says so; unreadable sources are listed instead of counted
  as zero; dismissal keeps its cooldown copy.

**What was verified.** `npm run typecheck` 0 errors; `npm run build` includes
`/adaptive` as a prerendered route; `npm run test:node` 1,402 passed (the
existing adaptive display tests unweakened); `npm run test:unit` 790 passed across
170 files; `npm run i18n:check` clean with `en`/`zh`/`de` covering all 4,237 used
keys. The production build was also served locally and `/adaptive` was loaded in a
real browser: the page rendered with no client exception and showed
"The recommendation could not be loaded" because no backend was running — the
error path, not the happy path. The recommendation, accept and dismiss flows were
not re-driven in a signed-in browser in this phase; they were covered by the HTTP
suite (41 guardian+adaptive Python tests) and the display tests.
