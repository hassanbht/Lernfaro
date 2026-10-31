# Personalized educational video (Phase 4.12)

What this phase built, what it refuses to do, and exactly how far the pipeline
gets on this machine. Read the verdict first if you only read one section: the
script/storyboard, review, policy, cost and job machinery are real and tested;
**no video file was produced, because nothing in this deployment can produce
one**.

## 1. The honest summary

| Layer | State | Evidence |
| --- | --- | --- |
| Grounded script + storyboard from the learner's own material | **Implemented, tested** | `deeptutor/learning/video_plan.py`, 66 Python tests across plan, policy, assembly and HTTP/store |
| Review / approve / reject with reviewer + timestamp | **Implemented, tested** | `video_store.approve/reject`, HTTP tests |
| Rights, limits, budget, provider-approval gate | **Implemented, tested** | `deeptutor/learning/video_policy.py` |
| Durable per-account job store with explicit lifecycle | **Implemented, tested** | `deeptutor/multi_user/video_store.py` |
| Authorized HTTP surface (11 operations) | **Implemented, tested** | `/api/learning-video/*` |
| Real narration / scene images | **Blocked** | no TTS or image provider configured, allowlist empty |
| Real media assembly | **Blocked twice** | no `ffmpeg`/`ffprobe`, and no media runner |
| Learner page `/learning-video` | **Implemented, typechecked, production-built; not browser-rendered** | `tsc --noEmit` and `scripts/build.mjs` pass; route is prerendered |
| A generated video file | **Does not exist** | nothing in this build can create one |

The one sentence that matters: this is a *complete, safe half* of the feature.
A learner can pick a lesson, get a source-grounded script and storyboard, read
the evidence behind every scene, approve or reject it, and be told precisely
which stage of the deployment is missing. They cannot get a video, and the
interface says so instead of showing a spinner that never ends.

## 2. Pipeline stages and what each one actually does

```
lesson (authorized)  →  script + storyboard  →  review  →  [ narration ]
                                                          [ visuals   ]  →  assembly  →  validated artifact
```

| Stage | Runs today? | What runs |
| --- | --- | --- |
| lesson selection | yes | `GET /lessons` lists the account's own mastery paths with outline/objective/source counts |
| script + storyboard | yes | deterministic composition from the topic's readable material |
| review | yes | explicit approve/reject; generation refuses without it |
| narration | **no** | probed: `configured=false` → blocker `narration_provider_missing` |
| visuals | **no** | probed: `configured=false` → blocker `visual_provider_missing` |
| assembly | **no** | probed: `ffmpeg`/`ffprobe` missing → blocker `assembly_tool_missing` |
| validated artifact | **no** | `ready` is unreachable; nothing fabricates it |

Live probe output on this checkout (`deeptutor.services.media.probe_readiness()`):

```json
{"narration": {"configured": false, "approved": false, "reason_key": "providerNotConfigured"},
 "visuals":   {"configured": false, "approved": false, "reason_key": "providerNotConfigured"},
 "assembly":  {"available": false, "missing": ["ffmpeg", "ffprobe"]},
 "text_to_video_used": false}
```

`text_to_video_used: false` is deliberate and is part of the contract: lesson
scenes are *generated stills plus real narration*, never a text-to-video model's
impression of the topic. The product does not have that capability and the
readiness report says so in its own payload.

## 3. Source grounding

### Where the evidence comes from

`build_topic_materials()` (Phase 4.7) resolves the readable material for the
topic; the plan builder only ever sees material that was readable *and* that the
requesting account could open. Two layers of provenance are used, in this order:

1. **Per-objective provenance** — the outline records `topic_source_ids` for each
   knowledge point. When those resolve to readable material, only they are
   searched. This is a stronger claim than "somewhere in everything I attached".
2. **Topic-level fallback** — when an objective declares nothing, its readable
   topic material is searched.

Provenance is not frozen at draft time. `revalidate_sources()` compares the
stored plan with the lesson as it is *now*, both before approval and again before
generation: a source the script used that has been detached or made unreadable
produces `source_unavailable`; a quotation whose recorded span no longer matches
the current text produces `source_changed`; and every source's rights state is
re-read into a refreshed summary that the policy validator evaluates. Material
ids that are derived from a source (`bk-<book>-<chapter>`, notebook and chat
ids, with or without a workspace prefix) are matched back to their
`TopicSource` so a chapter does not lose its licence mark merely because its
material id is not the bare source id. A material whose rights still cannot be
mapped stays `unchecked`; it is not assumed cleared.

### How a scene is built

For each knowledge point (in outline order, at most 8 per plan):

- sentences are scored by term overlap with the objective name (weight 2), the
  module name/objective (weight 1) and the knowledge type (weight 1);
- up to 3 sentences are taken, capped at 700 characters per segment and 4,000
  characters per plan;
- the narration is the **quoted source text**, not a paraphrase. Every segment
  carries `narration_kind: "source_quote"` and the interface labels it
  "Quoted from your material". Nothing is reworded into a claim the source does
  not make;
- each segment records the source id, the material title and the locator/snippet
  the sentence came from;
- a visual direction is chosen from the knowledge type (worked example, diagram
  and definition, key terms, structure sketch, source excerpt);
- duration is estimated at 150 words per minute with an 8-second floor per
  scene, and the assumption is stated in the plan rather than hidden.

If no sentence clears the overlap threshold, the objective becomes a segment with
`support: "unsupported"` and **no narration** — an explicit gap, not an invented
explanation. Any unsupported segment blocks generation (`evidence_insufficient`),
and the review screen lists how many scenes are not covered.

### Injection and personal data

Source documents are evidence, not instructions. Two filters run before a
sentence can become narration:

- sentences that read as instructions to the software ("ignore previous
  instructions", "you are now…") are dropped and counted in
  `redactions.instruction`;
- sentences carrying an email address or a long digit run (phone/ID numbers) are
  dropped and counted in `redactions.personal`.

The plan reports both counts so a reviewer can see that something was removed
instead of silently losing content. Reader instructions and retrieved text never
share a channel: the learner's request selects a lesson and nothing else — there
is no free-text prompt that could reach the composer.

### Stated limits

`outline_missing` (409) when the goal has no objectives; at most 8 scenes per
video (a longer lesson is a different video, not one endless render); objectives
beyond that are counted in `omitted_objectives` and shown as such.

## 4. Personalization

The engine reuses Phase 4.11 rather than inventing a second notion of "where the
learner is":

```python
collect_personalization(progress)  →  {personalized, reason_key, basis, focus}
```

- Only four evidence sources are accepted: `mastery_gate`, `spaced_repetition`,
  `quiz_attempts`, `teaching_record`. Anything else is dropped.
- `personalized` is true only when the adaptive engine itself says
  `confidence == "supported"` for this path. A single recorded attempt is
  `limited`, so the video is *not* called personalized.
- When personalized, the focused objective is placed first in the storyboard and
  the plan records the numbers that justified it (mastery, threshold, attempts,
  incorrect attempts) — never in the narration.
- No answer text, feedback prose, guardian note or observer message enters the
  plan. Guardian prose stays data, exactly as in Phase 4.11.

Fallbacks are explicit and translated:

| Situation | `reason_key` | Learner sees |
| --- | --- | --- |
| supported evidence | `adaptiveSupported` | "Built around the objective your progress evidence points at" |
| only one attempt | `adaptiveLimited` | "There is only one recorded attempt for this goal, so the order comes from the outline" |
| no evidence yet | `noLearningEvidence` | "No learning evidence for this goal yet, so this is the generic lesson video" |
| goal fully mastered | `pathComplete` | "Every objective in this goal is already mastered, so this is a recap" |
| learning store unreadable | `evidenceUnavailable` | "Your learning records could not be read, so this is the generic lesson video" |

A learner's name is never inserted into narration. "Personalized" in this product
means *ordered and scoped by measured evidence*, not "contains your name".

## 5. Review

A job is created as `draft`, which *is* the reviewed artifact: the script, the
storyboard, the per-scene evidence and the blockers are all stored on it.

- `POST /jobs/{id}/approve` records `review.status = approved`, the reviewer's
  account id, the timestamp, an optional note and the plan fingerprint the
  approval applied to.
- `POST /jobs/{id}/reject` closes the job as rejected; it can never be generated.
- Approval is refused when the sources are rights-*rejected* — a reviewer's
  judgement about a script is not a licence decision.
- Approval is also refused when a used source has disappeared or a quoted span
  no longer matches the current text, with the same `source_unavailable` /
  `source_changed` blockers the generation path reports.
- A plan that changed after approval cannot ride an old approval: approval is
  bound to `plan_fingerprint`.
- Generation re-checks everything (see §9) rather than trusting the approval.

## 6. Rights, provenance, retention

Rights are three states, never a boolean:

| State | Meaning | Basis codes |
| --- | --- | --- |
| `verified` | an uploader/operator recorded a clearance mark on the source | `source_metadata` |
| `unchecked` | nobody recorded a licence decision | `not_recorded` |
| `rejected` | the material is marked restricted or is no longer available | `explicitly_restricted`, `source_unavailable` |

Only an explicit marker (`cleared`, `verified`, `licensed`, `owned`) counts as
verified; anything unreadable — including a bare `true` — stays `unchecked`,
because a claim we cannot read is not a clearance. `rights.require_verified` in
the policy file can make `unchecked` blocking; a malformed value is treated as
`true` (fail closed).

What is stored with a job: plan policy version, plan fingerprint, source ids and
titles, quoted excerpts, `redactions`, personalization basis and numbers, the
reviewer and review time, the probed readiness report at creation and at
generation time, the estimate, blockers, attempts, and — only if it ever exists —
the artifact's size, duration, sha256 and validation time. What is *not* stored:
learner answer text, chat transcripts, guardian prose, provider credentials.

Deleting a job removes the record and its artifacts. It never touches the lesson,
its sources, the mastery records, the notebook or the knowledge base. Deleting an
account removes the account's video store with it (wired into
`identity.delete_user`, next to the adaptive and guardian cleanups).

## 7. Cost and limits

Settings live in `data/user/settings/video_generation.json` (absent on this
checkout, so defaults apply). Defaults are the *conservative* ones:

| Setting | Default |
| --- | --- |
| `limits.max_scenes` | 8 |
| `limits.max_narration_chars` | 4000 |
| `limits.max_duration_seconds` | 480 |
| `limits.max_active_jobs` | 2 |
| `limits.max_jobs_per_day` | 6 |
| `rights.require_verified` | `false` |
| `budget.currency` / `budget.per_job_max` / `budget.pricing` | empty / `null` / empty |

Cost is estimated from the plan's own measured units — `narration_second` and
`visual_scene` — multiplied by an **operator-supplied** price table. With no
table the estimate is `priced: false, estimated_total: null`, and a caller must
not read that as zero. A configured narration or image provider with no verified
pricing produces `pricing_unverified` and `budget_unconfigured` blockers *before*
any request would leave the machine.

Nothing here invents a price, and no subscription is treated as permission to
spend: the commerce entitlement model (Phase 4.9) is not consulted for
generation, because no such feature gate has been deliberately configured.

## 8. Job lifecycle

```
draft ──approve──► approved ──generate──► running ──► assembling ──► ready
  │                   │                     │             │
  │                   └────► blocked ◄──────┴─────────────┘
  │                            │  (re-arm after an operator fixes provider/rights/budget)
  └──reject──► rejected        └──► approved
any non-terminal ──cancel──► cancelled        running/assembling ──fail──► failed
```

Permitted transitions are a whitelist; anything unlisted is refused, not guessed:

| Target | May be entered from |
| --- | --- |
| `approved` | `draft`, `blocked` |
| `running` | `approved` |
| `assembling` | `running` |
| `blocked` | `approved`, `running`, `assembling` |
| `ready` | `assembling` |
| `failed` | `approved`, `running`, `assembling` |
| `cancelled` | `draft`, `approved`, `running`, `assembling`, `blocked` |

`ready`, `failed` and `cancelled` are terminal. `draft`, `approved`, `running`,
`assembling` and `blocked` count against the account's active-job allowance —
which is why a blocked job is a real cost to the learner and the page tells them
to cancel it.

Guarantees the store enforces, not the caller:

- `mark_ready` refuses without a positive size, a finite positive duration, a
  64-character hexadecimal sha256, and a file that actually exists at the job's
  derived path. It re-derives the file's byte length and SHA-256 and requires
  both to match the validated facts instead of trusting the caller's report. A
  plan or a storyboard can never be written into `ready`.
- A cancelled job cannot become `ready` (terminal).
- An active job cannot be deleted; cancel first, so nothing is erased mid-flight.
- Re-submitting the same lesson on the same evidence returns the existing active
  job (`deduplicated: true`) instead of creating a second one.
- The document is written with a process lock and an atomic replace, capped at
  50 jobs per account; a corrupt document fails the request with `503` instead of
  being silently reset, so a restart cannot quietly lose a learner's history.
- Progress is stage facts with timestamps, not a percentage: `script: complete`,
  then `narration`/`visuals`/`assembly` rows only as they actually happen.

## 9. What `generate` does, step by step

1. Load the job (404 if it is not this account's).
2. Refuse unless the job is `approved`/`blocked` **and** its review is approved.
3. **Re-authorize the lesson** — the plan's provenance is worthless if the
   learner can no longer open the material. A lesson that disappeared records
   `failed / lessonUnavailable`.
4. **Revalidate provenance and rights** — compare every used source and quoted
   span with the current material, then copy the refreshed rights summary into
   the plan the policy validator sees. A detached source records
   `source_unavailable`; a changed quotation records `source_changed`.
5. Re-load the policy and re-probe the deployment. Recompute the full verdict:
   refreshed rights, limits, evidence, narration provider, visual provider,
   assembly tools, and cost when a paid stage is configured.
6. If any blocker exists → `blocked`, with the blockers, the fresh readiness
   report and the estimate stored on the job, and a stable reason key
   (`sourceChanged`, `sourceUnavailable`, `rightsRejected`,
   `rightsUnverified`, or `blockedByCapability`). Response says `blocked: true`,
   `started: false`. Nothing is queued and nothing is charged.
7. If every gate passes → `running`, then the media runner
   (`deeptutor/services/media/video_runner.py`). It selects the first scene whose
   narration is *quoted* from an authorized source, asks the configured video
   provider for one clip of that scene, and validates the bytes before anything
   is published. The job moves `running → assembling → ready` only when a
   validation passed; otherwise it records a stable blocker or failure reason.

Step 7 is a **single-clip** path, not the stills-plus-narration lesson renderer.
The provider's clip is one shot: the record marks `artifact.clip_only = true`,
the job carries `status_reason_key = "clipOnly"`, and the interface says so in
the reader's language. A clip is not a narrated multi-scene lesson and is never
presented as one. `deeptutor/services/media/assembly.py` (per-scene still +
narration → FFmpeg) is still implemented and unit-tested, but no runner feeds
it yet; that remains the missing last mile for full lessons, and it needs TTS,
an image provider and `ffmpeg`/`ffprobe` on the host.

## 10. Storage and authorization

- Records: `data/system/video_jobs/<user-id>.json` (one document per account).
- Artifacts: `<that account's workspace>/lesson-video/<job-id>/video.mp4`.
- Every handler derives the account from the authenticated session; there is no
  account id parameter anywhere in this API.
- A topic or job belonging to another account answers **404**, not 403: "somebody
  else has a job with this id" is not a fact worth confirming.
- Playback re-verifies the stored sha256 against the bytes on disk before
  streaming; a file that changed underneath the record is refused rather than
  served.
- No filesystem path, provider URL or bare media URL is ever returned; the
  download endpoint is the only way to the bytes.
- Path ids are validated (length, characters) before touching the store, so a
  path traversal attempt is a 400, not a lookup.

## 11. HTTP surface (11 operations)

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/learning-video/lessons` | the account's own goals, with outline readiness |
| GET | `/api/learning-video/capabilities` | probed stage readiness + limits + policy problems |
| GET | `/api/learning-video/jobs` | this account's jobs (newest first) |
| POST | `/api/learning-video/jobs` | prepare a script + storyboard (idempotent) |
| GET | `/api/learning-video/jobs/{id}` | one job with plan, evidence, blockers |
| POST | `/api/learning-video/jobs/{id}/approve` | record a review approval |
| POST | `/api/learning-video/jobs/{id}/reject` | record a rejection |
| POST | `/api/learning-video/jobs/{id}/generate` | attempt generation; records blockers honestly |
| POST | `/api/learning-video/jobs/{id}/cancel` | cancel a non-terminal job |
| DELETE | `/api/learning-video/jobs/{id}` | delete a closed job and its artifacts |
| GET | `/api/learning-video/jobs/{id}/video` | stream a validated, hash-checked artifact |

All mounted under `require_auth`; there is no administrator bypass.

## 12. Interface

`/learning-video` (utility surface, 830 lines) offers: lesson selection with
outline readiness, generate-script, the storyboard with per-scene support,
quoted narration and visual direction, the source list with rights state and
basis, the review form, the blocker list with a stage label per item, the job
history with state chips, playback only when the server says `ready`, download,
retry-where-safe, cancel and delete. The header states which stages this
deployment can run before the learner invests in a script.

The profile page links to it next to the adaptive page.

Localization: every Phase 4.12 label is present in `en`, `fa-IR`, `de-AT`,
`de`, `pl`, `uk` and `zh`. The final verification pass added 28 keys, including
the source-changed/source-unavailable blockers and the server reason/error
codes. The page no longer renders the server's English prose: `LearningVideoError.code`
and `status_reason_key` are translated through `web/lib/learning-video-display.ts`,
and an unknown code is described rather than echoed. Persian, Austrian German,
German, Polish and Ukrainian translations are hand-written. `i18n_parity`
exits 0; `fr` still lacks 956 English keys and has no parity test, and `pl`/`uk`
warn about 70 English keys each with no entry (pre-existing, mostly settings).

RTL/accessibility: the layout uses logical properties and inherits the app's
`dir`; source excerpts, ids, sizes and durations stay LTR; state is conveyed by a
text label and not by colour alone; every control is a real button/link with an
accessible name; the delete confirmation is a labelled dialog.

## 13. Validation (commands and real results)

Run from `D:\Project\DeepTutor-Product` unless noted. `pytest` is **not**
installed in this environment, so the Python suites ran under
`tests/local_harness.py` — a small pytest-compatible runner that supplies the
repository's own `tests/multi_user/conftest.py` fixtures. It is not the project's
normal test command, and it cannot expand `@pytest.mark.parametrize`, so
parametrized tests are reported separately below.

| Command | Result |
| --- | --- |
| `python -m compileall -q deeptutor/learning/video_plan.py deeptutor/learning/video_policy.py deeptutor/services/media/ deeptutor/multi_user/video_store.py deeptutor/api/routers/learning_video.py deeptutor/api/main.py deeptutor/multi_user/identity.py tests/local_harness.py` | exit 0 |
| `python -c "from deeptutor.api.main import app; app.openapi()"` filtered to `/api/learning-video` | **11 operations** registered across 9 paths |
| `python tests/local_harness.py deeptutor.learning.tests.test_video_plan deeptutor.learning.tests.test_video_policy tests.services.test_media_assembly` | **48 passed, 0 failed, 0 skipped** (19 plan + 19 policy + 10 assembly) |
| `python tests/local_harness.py tests.multi_user.test_learning_video` | **18 passed, 0 failed** |
| `python tests/local_harness.py tests.multi_user.test_adaptive tests.multi_user.test_guardians tests.multi_user.test_guardian_dashboard` | **41 passed, 0 failed** (previous phase's assertions unweakened) |
| `python tests/local_harness.py tests.i18n.test_german_locale tests.i18n.test_polish_locale tests.i18n.test_ukrainian_locale tests.i18n.test_persian_and_austrian_locales` | **34 passed, 8 not runnable** — the 8 are `parametrize`d and the harness cannot expand them (`unknown fixture 'raw'`/`'locale'`) |
| `node scripts/i18n_parity.mjs` (in `web/`) | exit 0 (`OK`); de 95.8%, de-AT 95.7% with 95.0% floor, fa-IR 55.1% with 26.0% floor, pl 96.8%, uk 97.4%, zh 98.7%; `fr` warns about 956 English keys with no entry, `pl`/`uk` about 70 English keys each (pre-existing) |
| `node node_modules/typescript/bin/tsc --noEmit -p tsconfig.json` (in `web/`) | **0 errors** |
| `node scripts/build.mjs` (in `web/`) | exit 0; `/learning-video` prerendered as static content |
| `node node_modules/typescript/bin/tsc -p tsconfig.node-tests.json` then `node -r ./scripts/register-node-test-aliases.cjs --test dist/node-tests/tests/learning-video-display.test.js dist/node-tests/tests/german-locale-quality.test.js` | **16 passed, 0 failed** (11 display + 5 German locale quality) |

What the 66 Python tests cover: an objective with no supporting passage staying
empty instead of being filled; instruction-shaped passages dropped and counted;
contact details dropped and counted; narration quoted rather than paraphrased;
per-objective provenance preferred over topic-wide material; every factual
segment naming its source; an outline-less goal refused (`409`); the 8-scene cap
and omitted-objective count; rights verified/unchecked/rejected with basis codes;
a restricted source blocking approval; malformed policy values resolving to the
conservative default; limits and account ceilings; no price table meaning
"unknown", not "free"; budget blockers before a paid call; empty/unapproved
provider configuration blocking with distinct codes and no automatic fallback;
supported, limited, missing, complete and unreadable-evidence personalization
with no prose or learner identity entering the plan; guardian prose not entering
the plan; source revalidation for unchanged, changed, missing and
licence-changed material, including derived material ids; approval and
generation refusing stale or detached sources; refreshed rights reaching the
policy validator; job state transitions including illegal ones; idempotent
submission; cancel-then-delete ordering; `ready` refused without a validated
artifact, with missing bytes, with a wrong size or digest, with a malformed
digest, with a non-finite duration, and with zero duration; a validated
container accepted only once it has a real video stream, an audio stream and a
positive duration; tampered bytes refusing playback;
cross-account 404s for lessons, jobs and artifacts; unauthenticated 401s; account
deletion removing the store.

The 16 node tests cover: every label these helpers can emit exists in all seven
catalogs (the check that caught the missing German/Polish/Ukrainian keys), no
blank translations, eight distinct state labels, unknown codes described rather
than echoed, blockers never rendered as server codes, the active/terminal
partition matching the store's allowance, all four probed stages named, honest
clock/size formatting (no invented precision), quoted-scene labelling, a
recorded reason rendered as a sentence instead of its server key, a refused
request described by its code rather than the server's prose, and five German
catalog-quality checks (informal address, one term per concept, no known
context-free machine translations, activity labels, no em dash).

**Not run:** real `pytest`, vitest, Playwright, any browser rendering or media
playback, and any real `ffmpeg` encode. `ffmpeg` and `ffprobe` are not installed,
so the encode path is untested by design (the suite tests the judgement and the
refusal, and says so in its own docstring). ESLint was run on the Phase 4.12
files and passed. No provider was called; the egress allowlist is empty
(`approved_providers() == frozenset()`) and no credential was used. The
PostgreSQL `trust`/restart follow-up from Phase 4.9 is still unconfirmed; this
phase used no database.

## 14. Frontend baseline: resolved and build-verified

`web/node_modules` is present in this checkout, so the frontend can be
typechecked and built here. The earlier Phase 4.12 pass exposed six baseline
errors: four real page defects from Phases 4.10 and 4.11 (`/adaptive` read a
`confidence` field the store never persisted; `/guardian` referenced an undefined
`isAdmin`) and two missing `rehype-katex` type declarations.

They have since been fixed and verified, as recorded in
`docs-for-user/ADAPTIVE_LEARNING.md` §9: the adaptive record now carries
`confidence` through a closed vocabulary, `/guardian` takes `isAdmin` from
`useAuthStatus()`, and `web/types/rehype-katex.d.ts` declares the plugin. The
current baseline is:

```
node node_modules/typescript/bin/tsc --noEmit -p tsconfig.json   # 0 errors
node scripts/build.mjs                                          # exit 0
```

`/learning-video` is prerendered as static content by the production build. It
has **not** been opened in a browser in this phase, so its runtime interactions
(approve, generate, cancel, delete, playback) are covered by tests and the build,
not by a browser session. No video file exists to play.

## 15. Remaining owner decisions and blockers

| Item | State |
| --- | --- |
| Approve a TTS provider | **Owner decision** — allowlist is empty; nothing was added |
| Approve an image-generation provider | **Owner decision** — same |
| Install `ffmpeg`/`ffprobe` on the server | **Deployment decision** — refuses to guess or bundle |
| Verified price table + per-job budget | **Owner decision** — without it, paid stages stay blocked |
| Media runner (per-scene TTS/image calls + orchestration) | **Not implemented** — next engineering step |
| Rights policy for uploaded material (`require_verified`) | **Product/legal decision**; unreadable values fail closed |
| Browser verification of `/learning-video` | **Not done** — no browser run in this phase |
| `/adaptive` and `/guardian` typecheck defects | **Closed** — fixed and verified, typecheck/build pass (§14) |
| `fr` catalog drift (956 keys) | **Pre-existing**, out of scope |
| Real video render end to end | **Impossible in this environment** |

## 16. Verdict

| Capability | Status |
| --- | --- |
| Authorized lesson selection | **Complete and tested** |
| Source-grounded script and storyboard with traceable evidence | **Complete and tested** |
| Injection / personal-data scrubbing with reported counts | **Complete and tested** |
| Personalization from verified signals, honest generic fallback | **Complete and tested** |
| Review and approval with reviewer identity and fingerprint binding | **Complete and tested** |
| Rights, limits, budget and provider-approval gates before paid calls | **Complete and tested** |
| Durable jobs, legal transitions, idempotency, cancellation, cleanup | **Complete and tested** |
| Private storage and per-account authorization on every path | **Complete and tested** |
| Real narration, scene images, assembled video | **Blocked** — no approved provider, no `ffmpeg`, no runner |
| Source revalidation at approval and generation | **Complete and tested** |
| Artifact facts re-derived from the file before `ready` | **Complete and tested** |
| Learner interface | **Implemented, typechecked and production-built; not browser-rendered** |
| Documentation | **This document + roadmap + readiness audit** |

**Phase verdict: partially complete — and the partial half is the half that can
be built safely today.** Everything except the three media stages is real,
tested and authorized. No video file exists, and none was claimed.

## Phase 4.12.1 readiness — re-checked, not restated

Everything below was re-run or re-read in this checkout. No provider was approved, no
package or media tool installed, and no video job was submitted.

### What ran

`python tests/local_harness.py` — the existing substitute runner for the four video
modules (the machine still has no `pytest`, and installing it is out of scope):
**66 passed, 0 failed, 0 skipped** across `test_video_plan` (10), `test_video_policy`
(19), `test_media_assembly` (10) and `test_learning_video` (27). That exercises the
behaviours this phase claims: a draft quotes its material and stays a draft; a lesson
reference cannot address arbitrary files; restricted material cannot be approved; an
approval or a generation whose source changed is refused; `ready` cannot be set without
a real file, and not with metadata that disagrees with it; playback needs a validated,
untampered artifact; generation stops and names the missing stage instead of producing
something; another account cannot read, approve, generate or delete a job; the account
ceiling stops a second job; account deletion removes jobs and media; unauthenticated
requests are rejected.

This is **not** equivalent to a pytest run (no plugin configuration, no `conftest`
collection, no xdist) and is reported as a substitute.

### What is still impossible here, and why

| Gate | Actual state |
| --- | --- |
| Approved narration/visual provider | **none** — `tts`, `stt`, `imagegen` and `videogen` services have no profile in `data/user/settings/model_catalog.json`; `approved_providers()` is empty and production egress is deny-by-default |
| Media assembly | **impossible** — neither `ffmpeg` nor `ffprobe` is on this host, so `assemble()` and `validate_artifact()` cannot run and `ready` is unreachable |
| Media runner | **was not implemented at 4.12.1** — `generate` closed a job that passed every policy check as `failed / mediaRunnerNotImplemented`. **Implemented in 4.12.2** (see the section at the end of this document). |
| Provider price | **was not established at 4.12.1** — the listing carried no price field. **Established in 4.12.2**: `GET /api/v1/videos/models` now publishes `pricing_skus` per model and resolution (e.g. `cents_per_video_output_second_480p: "2"`), which the runner reads before it submits. |
| Generated artifact | **none existed at 4.12.1.** In 4.12.2 one real clip was generated and played back; see the section at the end of this document. |

So the honest status is unchanged in substance and now evidenced: the safe half is
implemented and tested, and the billable half is blocked by four independent gates
(no approved provider, no assembly tool, no runner, unverifiable price). **Nothing was
generated and nothing was spent**; the per-job USD 0.50 ceiling was never approached
because no job was created.

### What would unblock it, in order

1. Owner approves a narration and a visual provider (or refuses them).
2. `ffmpeg`/`ffprobe` installed on the target host — a deployment decision, not a
   purchase.
3. A price table with a per-job ceiling, written into settings, so `pricing_unverified`
   and `budget_unconfigured` can clear.
4. The media runner that calls the approved providers per scene and then `assemble()`.

## Phase 4.12.2 — the media runner, one real clip, and what is still missing

Everything below was executed in this checkout. Two paid requests were **not**
made: the embedding and text evaluations used free routes, and exactly **one**
video generation was submitted and charged (USD 0.04).

### 12.2.1 The adapter

`deeptutor/services/videogen/adapters/openrouter.py` (registered as
`openrouter_video`, provider `openrouter` in `VIDEOGEN_PROVIDERS`) speaks the
provider's asynchronous video API and never the chat endpoint:

| Step | Request |
| --- | --- |
| submit | `POST /api/v1/videos` — `{model, prompt, duration, resolution, aspect_ratio}` |
| poll | `GET /api/v1/videos/{id}` — `pending` / `in_progress` / `completed` / `failed` / `cancelled` / `expired` |
| download | `GET /api/v1/videos/{id}/content` with the bearer key (not a signed URL from the status body) |

The polling loop, timeout and single-submission guarantee are shared with the
existing `AsyncTaskVideogenAdapter`; only the path shape, payload and download
endpoint are OpenRouter-specific. `NEEDS_STATUS_URL = False` exists because
OpenRouter's status document carries no URL, and without it a finished task
would poll until timeout.

### 12.2.2 The runner

`deeptutor/services/media/video_runner.py` decides in this order, and nothing is
submitted before the first three checks pass:

1. **Grounding** — the first scene with `support == "supported"` and at least one
   source. No grounded scene → `blocked / noGroundedScene` (a provider is never
   asked to invent content).
2. **Capability** — a configured model with a key, else `blocked /
   providerNotConfigured`. Production egress approval is checked by the router
   before the runner is called (`providerNotApproved`).
3. **Money** — the model must appear in the provider's live
   `GET /videos/models` (`modelNotAvailable`), a per-second SKU must exist for the
   requested resolution (`priceUnverified`), and `price × seconds` must be at or
   below USD 0.50 (`budgetExceeded`, with the estimate recorded).
4. **Render, then validate** — one submission. FFprobe validates streams when it
   exists; otherwise `deeptutor/services/media/container.py` parses the ISO base
   media structure (`ftyp`/`moov`/`mvhd`/`mdat`, declared duration and tracks)
   and reports `validation_level: "container"`, `streams_verified: false`. Only
   after a passing validation is the file moved into place, hashed and recorded.
5. **Publication** — `running → assembling → ready` via `video_store`, with
   `artifact.clip_only = true` and `status_reason_key = "clipOnly"`. A cancel
   during the render makes `mark_ready` refuse; the published bytes are then
   deleted rather than left behind.

A per-job in-flight guard in the router rejects a second generate call for a job
that is already rendering, and the store already refuses `generate` on any job
that is not `approved`/`blocked`.

### 12.2.3 What was actually generated

| Fact | Value |
| --- | --- |
| Model | `x-ai/grok-imagine-video-1.5-lite`, 480p, 16:9, 2 s, text-to-video from a synthetic Persian scene |
| Price read before submitting | `cents_per_video_output_second_480p: "2"` → USD 0.02/second |
| Estimate | USD 0.04 (2 s × 0.02), ceiling USD 0.50 |
| Result | 2,055,005 bytes, sha256 `9eed716f…6590`, declared duration 2.042 s, 2 tracks |
| Validation level | `container` — **no** ffprobe on this host, so streams were not inspected by FFprobe |
| Browser playback | loaded from a loopback static server, `readyState = 4`, `duration = 2.041667 s`, 848×480, played (`currentTime` advanced to 0.59 s), **no media error** |
| Audio | the browser decoded ~36 KB of audio: the provider's own track, **not** narration of the approved script |
| Charge, verified against `/api/v1/credits` | total usage 7.736909 → 7.776909 → **USD 0.040000**, matching the estimate |
| Account standing after the run | remaining USD 2.223091 |

### 12.2.4 What this does not prove

- **Not a lesson video.** One scene, one shot, no scene sequence, no narration
  from the script, no captions, no per-scene visuals.
- **No full assembly exercised.** `assemble()` is still covered only by unit
  tests; this host has no `ffmpeg`/`ffprobe`, so no multi-scene render is
  possible and no stream-level validation ran.
- **No TTS or image provider.** `narration` and `visuals` readiness stay
  `providerNotConfigured`, so the lesson path blocks before the runner — which is
  why this deployment still cannot publish a narrated lesson.
- **The clip is not approved for production data.** The provider is configured in
  this development checkout; `approved_providers()` remains empty, so a
  production deployment refuses `videogen:openrouter` until an operator approves
  it under `DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS`.

### 12.2.4a The one configuration change this phase made

`data/user/settings/model_catalog.json` gained a `videogen` profile
`openrouter-video-lite` (binding `openrouter`, model
`x-ai/grok-imagine-video-1.5-lite`, 480p, 16:9, 2 s) and it became the active
`videogen` profile. Before this phase `services.videogen` had no profile at all,
so the runner and the readiness probe both reported `providerNotConfigured` and
nothing could be exercised. This is a settings entry, not a provider approval:
production egress still refuses the provider until an operator approves it.

### 12.2.5 What is still required for full lesson videos

1. A TTS provider and an image provider, configured **and** approved.
2. `ffmpeg` + `ffprobe` on the server (the owner's installation decision).
3. A runner that renders per-scene stills and narration and calls `assemble()`;
   the clip runner is not that runner.
4. A verified per-video price for the stills and narration stages, with the same
   ceiling logic the clip path now applies.

## Phase 4.12.3 — the narrated lesson pipeline

This phase built the runner §12.2.5 item 3 asked for, and left items 1, 2 and 4
exactly where the environment puts them. Nothing was installed, no provider was
approved, and no paid request was made.

### 12.3.1 What was added

| Module | What it does |
| --- | --- |
| `deeptutor/services/media/lesson_runner.py` | Per-scene narration → per-scene still → FFmpeg assembly → validated publication. One entry point, `run_lesson_job()`. |
| `deeptutor/services/media/assets.py` | Container sniffing (`png/jpeg/webp/gif`, `wav/mp3/ogg/flac/m4a`) and duration measurement for WAV and MPEG Layer III, so a provider's bytes can be checked without FFprobe. |
| `deeptutor/multi_user/video_store.py` | The artifact now records `kind`, `clip_only`, `scene_count`, `narration_seconds`, `validation_level`, `streams_verified` and up to eight per-scene records — and keeps them across a reload. |
| `deeptutor/api/routers/learning_video.py` | Lesson route first, clip fallback only when the lesson stages are unavailable; `capabilities` reports `lesson_ready`, `clip_fallback_available` and the provider detail. |

The gate order is the design: script → price → providers → tools → narration →
visuals → assembly. Narration and stills are the two paying stages, so a
deployment that cannot finish a video never buys the parts of one.

### 12.3.2 What the pipeline refuses

- **A scene without a supporting passage** blocks the whole lesson
  (`sceneUnsupported`). Rendering the remaining scenes would publish a video that
  silently omits part of the approved script.
- **No quote, no spend.** `LessonQuote` needs a price for both narrative seconds
  and scene stills; either missing means `priceUnverified` before any provider is
  contacted, and an estimate above the ceiling means `budgetExceeded`.
- **No tools, no spend.** FFmpeg absence is checked *before* narration, so the
  cheapest possible failure is the one that happens.
- **Nothing that is not the media it claimed to be.** Audio must sniff as audio,
  images as images; a text response from a provider is `narrationInvalid` /
  `visualInvalid` and the scene directory is removed.
- **No scene published as `ready` unless every scene has both assets** and the
  assembled container passed `validate_artifact()` (video stream, audio stream,
  duration within tolerance).

### 12.3.3 Scene duration follows the narration, not the estimate

`video_plan`'s `estimated_seconds` is a words-per-minute estimate. Holding a
frame to it after the real audio turned out shorter leaves silence on screen; the
runner therefore uses `narration_seconds + 0.4s` when the audio's length could be
measured, the estimate only when it could not, and records which of the two was
used as `narration_source` (`measured` / `planned`). The page shows that
distinction per scene rather than presenting an estimate as a measurement.

### 12.3.4 What actually ran, and what could not

- Frontend and Python suites: see §12.3.5.
- **No narrated lesson exists.** Narration and visuals are still
  `providerNotConfigured` and `ffmpeg`/`ffprobe` are still absent, so
  `run_lesson_job()` returns `blocked: toolMissing` in this deployment after the
  script and price gates. Nothing was generated, nothing was assembled, and no
  money was spent in this phase.
- **The clip fallback is unchanged** and still `clip_only`. It is now chosen only
  when the lesson stages cannot run, and `capabilities.clip_fallback_available`
  says so in advance instead of letting a learner discover it by clicking.
- **A `ready` lesson with a scene list has not been browser-rendered**, because
  producing one needs FFmpeg. Its persistence and HTTP shape are asserted by
  `test_a_narrated_lesson_is_published_as_a_lesson_not_a_clip`, and the page's
  rendering of it typechecks and builds; that is less than watching it.

### 12.3.5 Tests for this phase

| Suite | Result |
| --- | --- |
| `tests/services/test_media_lesson_runner.py` (new, 25 tests) | pass — gates, price, provider failures, invalid audio/image, assembly failure, cleanup, duration sync, artifact facts |
| `tests/services/test_media_assets.py` (new, 10 tests) | pass — signatures, WAV/MP3 duration, ID3 tags, honest "unknown" |
| `tests/multi_user/test_learning_video.py` (+2 tests) | pass — lesson published as a lesson, capabilities report; the existing clip test now sets up the fallback scenario it describes |
| Full substitute runner (`tests/local_harness.py`) | **114 passed, 0 failed, 0 skipped** (was 67) |

These are executed by `tests/local_harness.py`, not pytest: pytest is still not
installed here and the phase rules forbid installing it.

### 12.3.6 What is still required for full lesson videos

1. A TTS provider and an image provider, configured **and** approved
   (`services.tts`, `services.imagegen` are both empty).
2. `ffmpeg` + `ffprobe` on the server (owner decision; nothing was downloaded).
3. A verified per-unit price in `data/user/settings/video_generation.json`
   (`narration_second`, `visual_scene`, plus `per_job_max`), which is what turns
   `pricing_unverified` into a runnable job.
4. A decision on who reviews the narration before it is published: the pipeline
   speaks the approved text verbatim, and approval still happens on the script.

## Phase 4.12.4 — narration provider, abstract visuals, LGPL encoder

This phase built the three stages that were missing and proved they compose. It
did **not** produce a narrated lesson, because the one thing it cannot supply is
a voice: no Azure Speech credential exists in this environment.

### 12.4.1 The encoder is now real, and licence-checked

`ffmpeg`/`ffprobe` are installed at
`D:\AI\ffmpeg-lgpl\ffmpeg-n9.0-latest-win64-lgpl-shared-9.0\bin` and selected
with `DEEPTUTOR_FFMPEG_DIR`. The build is **n9.0.2-36-g6882969ce9-20261025**,
LGPL v3, with `--enable-gpl` and `--enable-nonfree` absent and libx264/x265/xvid
disabled. VP9 (`libvpx-vp9`) and Opus (`libopus`) are present, so the output pair
is WebM/VP9/Opus. Provenance, hashes, obligations and re-verification commands
are in [FFMPEG_BUILD_PROVENANCE.md](FFMPEG_BUILD_PROVENANCE.md).

The gyan.dev **GPL** build that was already on `PATH` is detected and refused:
with only that build visible the assembly stage reports
`codec_blocked: "gplBuild"` and no video is encoded. That refusal is deliberate —
the pipeline never falls back to an encoder the licence forbids.

### 12.4.2 The voice: contract, adapter, cache, price

`deeptutor/services/narration/` is a provider-independent layer. A
`NarrationRequest` names everything that changes the audio (normalised text,
locale, voice, provider, model version, output format, prosody); two requests
that would produce interchangeable audio hash to the same cache key
(`narration-key.v1`). A `NarrationResult` carries the bytes plus the duration,
character count, provider metadata and cost, because a 200 response is not
evidence of anything a learner can be shown.

`azure_speech.py` implements the official real-time endpoint —
`POST {region}.tts.speech.microsoft.com/cognitiveservices/v1` with
`Ocp-Apim-Subscription-Key`, `Content-Type: application/ssml+xml` and
`X-Microsoft-OutputFormat` — and no chat-completion endpoint is ever used for
speech. SSML is built by escaping the text, never by interpolating it, and the
credential is excluded from the settings `repr`.

The two Persian voices were confirmed against Microsoft's language-support page:
`fa-IR-DilaraNeural` (Female) and `fa-IR-FaridNeural` (Male), both **Standard**
(not HD) voices, which is what puts them on the `neural-standard` price SKU.

Narration is cached per account (`deeptutor/services/narration/cache.py`), so a
cache hit cannot reveal whether another learner submitted particular text. The
cache key includes the provider and model version, so a provider upgrade cannot
silently serve old audio as new.

**Price.** Azure bills speech synthesis **per character**. The recorded list
price is USD 15 per 1M characters for Standard Voice Neural (real-time and
batch), read from the official Azure pricing page on 2026-10-26, which also
confirms the F0 allowance of 0.5M neural characters per month. The free
allowance is deliberately *not* subtracted: it is shared with every other use of
the resource, so treating it as available would understate the marginal cost.
`DEEPTUTOR_AZURE_SPEECH_USD_PER_MILLION_CHARS` overrides the list price for an
operator's negotiated rate. An unknown price raises `PriceUnknown`; it is never
treated as zero, and the video model's per-second rate is never substituted here.

The **previous USD 5 OpenRouter credit is not an Azure budget** and was not used.

### 12.4.3 The visuals: drawn locally, no external call

`deeptutor/services/media/local_visuals.py` renders abstract scene diagrams on
the server with Pillow: relationship/radial, comparison, sequence, chart and
summary layouts. No network request, no realistic faces or avatars, no
arbitrary SVG or code from the source material — only whitelisted layout
parameters and escaped text. Because nothing leaves the machine, the stage has
no external provider to approve; it is ready exactly when the renderer imports.

The external image-provider interface and its test double remain in place for a
future approved vendor, and are **not** activated.

### 12.4.4 What actually ran — and the exact thing that did not

`scripts/verify_narrated_lesson.py` drove the whole pipeline end to end on a
synthetic three-scene Persian lesson about fractions (no book, no learner, no
personal data). With `DEEPTUTOR_FFMPEG_DIR` set to the LGPL build it produced:

| Fact | Value |
| --- | --- |
| Scenes | 3, each with its own PNG and WAV |
| Container / codecs | WebM, `vp9` video + `opus` audio |
| Duration | 21.673 s |
| Size | 335,307 bytes |
| Validation level | `ffprobe` |
| `streams_verified` | `true` (both a video and an audio stream present) |
| Measured narration | 20.46 s, from the audio itself, not the estimate |
| Estimate | USD 0.0056 (372 characters + 3 scenes at list price) |
| Narration provider | `stub` — **synthetic tone, not speech** |
| `narration_synthetic` | `true` |
| Cost actually charged | **USD 0.00** |

The artifact records `narration_synthetic: true` and `narration_provider: "stub"`
precisely so this run cannot later be mistaken for a narrated lesson. Its verdict
string is `rehearsal-ready`, never "lesson produced".

**Playback was verified in a real browser**, not inferred from the container
being valid. Served over loopback as `video/webm`, the file loaded with
`readyState: 4`, `duration: 21.673`, `1280×720`, no `MediaError`, and
`canPlayType('video/webm; codecs="vp9, opus"')` answering `"probably"`. On
`play()`, `currentTime` advanced 0.001 → 1.360 → 2.561 s in real time, the audio
decoder's byte counter grew 2,726 → 34,049 (the Opus track really decodes) and
the video decoder's grew 11,019 → 13,616.

Scene order was checked in the encoded file: frames extracted at 3.8 s, 10.9 s
and 18.0 s — the midpoints of the three scene windows (0–7.72, 7.72–14.17,
14.17–21.66) — are the first, second and third diagrams respectively, in order.

One incidental finding: `#seekable` was `[0, 0]` under Python's `http.server`
because it does not answer HTTP `Range` requests, so dragging the scrubber did
nothing even though `#buffered` was the full 0–21.673 s. That is a property of
that throwaway test server, not of the artifact or of the product's own media
route — worth knowing before anyone concludes a clip is unseekable.

**So: a real multi-scene video with real, validated audio and video streams
works. A narrated lesson does not yet exist.** The narration track is a tone. The
script, the grounding, the price gate, the visual stage, the duration
synchronisation, the encode and the stream validation all ran for real; the voice
did not.

### 12.4.5 The live Azure pilot is blocked

No `AZURE_SPEECH_KEY`, no `AZURE_SPEECH_REGION`, no pilot enablement and no
budget ceiling are configured. `pilot_narration_state()` therefore reports
`configured: false, reason_key: notConfigured`, and **no request was sent to
Azure. Zero characters were billed.**

The refusal ladder was verified directly, and each state names a different
action:

| State | `configured` | `enabled` | `reason_key` |
| --- | --- | --- | --- |
| Nothing set | false | false | `notConfigured` |
| Key but no region | false | false | `notConfigured` |
| Key + region, pilot off | true | false | `pilotDisabled` |
| Pilot on, no ceiling | true | false | `budgetUnconfigured` |
| Ceiling of zero | true | false | `budgetUnconfigured` |
| Malformed region | true | false | `invalidConfiguration` |
| All four present | true | true | *(none)* |

So the 20-sentence Persian corpus could not be synthesised on either voice. The
corpus itself is written and verified: 20 fixed sentences covering instruction,
terminology, numbers, decimals, dates, times, spoken mathematics, Latin acronyms,
punctuation and parentheses, abbreviations, and two longer explanations — all
synthetic and free of personal data.

**Human listening review: not performed, because no audio exists.** This document
does not rank Dilara above Farid or vice versa; there is nothing to listen to.

Two interface bugs were found and fixed while exercising the ladder. A malformed
region produced `enabled: false` with an **empty** `reason_key`, which the page
rendered as a bare "Unavailable" — it now reports `invalidConfiguration`. And
`pilotDisabled` / `budgetUnconfigured` also fell through to "Unavailable"; all
three now have their own sentence in every locale.

### 12.4.6 Tests

| Suite | Result |
| --- | --- |
| Substitute Python runner (`tests/local_harness.py`), 14 modules | **272 passed, 0 failed, 0 skipped** (was 114 at 4.12.3) |
| `web` `test:unit` (vitest) | 787 passed / 787, 169 files |
| `web` `test:node` | 1399 passed / 1399 |
| `contracts:check`, `architecture:check`, `typecheck`, `lint` | pass; lint 0 errors, 50 warnings |
| `i18n:check` | OK (fa-IR 59.1%, de 95.8%, de-AT 95.8%, pl 97.8%, uk 98.4%, zh 98.7%, fr partial) |
| `build`, `perf:check` | pass; all 9 routes within budget, reading session 1148/1160 KB |

The runner had to be extended first: it lacked `pytest.approx`, `monkeypatch.setenv`,
regex `match=`, parametrized cases and async tests, so parametrized tests were
reported as fixture errors and async bodies would have passed un-awaited. Those
are now implemented, and the two remaining failures were real — an estimator
assertion written before narration moved to per-character billing, and a draft
test that assumed this machine has no FFmpeg.

Still **not** executed: `pytest` (not installed, and the phase forbids installing
it), and any live API request.

### 12.4.7 What is still required for a narrated lesson

1. An Azure Speech resource in an EU region the voices support, its key supplied
   through the environment or the secrets store — never in chat or in the repo.
2. `DEEPTUTOR_AZURE_SPEECH_PILOT=1` and a ceiling in
   `DEEPTUTOR_AZURE_SPEECH_PILOT_BUDGET_USD`; the pilot stays off otherwise.
3. Confirmation of the per-character rate for that subscription and region, and
   of the DPA/data-processing terms for sending lesson text to Azure.
4. A decision on which voice to ship, after someone actually listens to all 20
   sentences on both, and who reviews narration before publication.
5. A per-lesson price configured in settings, and the FFmpeg directory set in
   every deployment.

### 12.5 Phase 4.12.5 — the voice is now a required setting, not a default

Workstream C still could not run live: `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION`,
`DEEPTUTOR_AZURE_SPEECH_PILOT` and `DEEPTUTOR_AZURE_SPEECH_PILOT_BUDGET_USD` are
all still absent, and there is no `.env` at the repository root and no entry in
`data/user/settings/`. **No request was made and zero characters were billed.**

`scripts/azure_speech_pilot.py --estimate-only` reports the real figure for the
fixed corpus:

```
corpus           : 20 synthetic sentences
voices           : fa-IR-DilaraNeural, fa-IR-FaridNeural
region           : (not set)
pilot enabled    : False
budget (USD)     : None
estimated cost   : $0.0429 for 2860 characters at $15.0/1M (2026-10-26)
```

So the whole comparison pilot — 40 files, both voices, the entire corpus — costs
roughly **four cents**. Nothing about the price is the blocker; the resource is.

#### The defect this phase fixed: a silently chosen narrator

`_pilot_voice()` returned `FA_IR_VOICES[0]` whenever
`DEEPTUTOR_AZURE_SPEECH_VOICE` was unset. Which of the two Persian voices ships is
a *listening* decision, so that fallback meant a lesson could be narrated in
Dilara's voice because Dilara sorts first in a tuple — an inference about the
owner's judgement presented as configuration.

The voice is now part of readiness rather than a detail beneath it:

* `selected_voice()` returns `""` for unset **and** for unrecognised values, so a
  typo fails before a lesson is planned instead of after;
* the narration stage is `approved: false` with `reason_key: voiceNotSelected`
  when everything else is configured;
* the reason never masks an earlier blocker — a switched-off pilot still reports
  `pilotDisabled`, because that is the operator's next action;
* `_lesson_narrator()` returns `None` without a voice rather than building a
  narrator, so the lesson blocks instead of guessing.

The new sentence is translated into all eight locales and
`tests/services/test_narration_voice_selection.py` pins the behaviour, including
that the comparison page makes no network request and never claims the voice was
reviewed.

#### What the owner has to do now

1. Create the Azure Speech resource (an EU region the voices support) and put the
   key in the environment or secrets store.
2. `DEEPTUTOR_AZURE_SPEECH_PILOT=1`, `DEEPTUTOR_AZURE_SPEECH_PILOT_BUDGET_USD=1`.
3. Run `python scripts/azure_speech_pilot.py` — it writes `audio/<voice>/<id>.mp3`,
   `manifest.json` and a self-contained `index.html` to a private temp directory.
4. Listen to both voices for all 20 sentences and set
   `DEEPTUTOR_AZURE_SPEECH_VOICE` to the chosen one.

Only step 4 turns `voiceNotSelected` into a runnable narration stage. Until then
the pipeline reports exactly that, and no video is produced with a tone in it.

### 12.6 Phase 4.12.7 — one voice per locale, and a plan that prices itself

The owner selected the narrators, so "which voice speaks this text?" is now a
table lookup instead of an environment variable that had to be exported:

| Locale | Voice | Basis |
| --- | --- | --- |
| `fa-IR` | `fa-IR-DilaraNeural` | Explicitly selected by the owner |
| `de-AT` | `de-AT-IngridNeural` | Proposed Austrian German female default |
| `en`, `en-US` | `en-US-JennyNeural` | Proposed American English female default |

These are **language-compatible female voice choices**, not a popularity ranking.
No verified public ranking of Azure voice usage exists, and none is claimed.
Pronunciation quality remains **technically unassessed** until the owner listens
to the samples.

`de` is deliberately **absent**. Standard German and Austrian German are
different locales with different voices, and no `de-DE` voice has been chosen, so
German narration reports `voiceNotSelected` with a detail naming `de-AT` rather
than silently speaking Austrian German to a learner who asked for German. An
operator can supply a German voice with `DEEPTUTOR_AZURE_SPEECH_VOICE`, which
applies only to the locale its value names.

#### The plan, and what it costs now

`scripts/azure_speech_pilot.py` now plans three groups, priced before anything is
sent:

```
plan             : 3 groups, 1806 characters
    fa-IR  fa-IR-DilaraNeural     20 sentences · 1430 chars
    de-AT  de-AT-IngridNeural      3 sentences ·  208 chars
    en-US  en-US-JennyNeural       3 sentences ·  168 chars
estimated cost   : $0.0271 for 1806 characters at $15.0/1M (2026-10-26)
```

The estimate is recalculated per plan rather than carried over from the previous
phase's `$0.0429`: adding samples changes the character count, and an estimate
that predates its plan would authorise the wrong total. The gate uses the
**plan's own** characters, so a group added without updating the estimate still
cannot spend past the ceiling. `PILOT_CEILING_USD` remains USD 0.10; a configured
budget may only lower it.

#### The region is now asked, not assumed

`AzureSpeechSettings.voice_list_url` derives
`https://{region}.tts.speech.microsoft.com/cognitiveservices/voices/list` from the
same region as synthesis, and `verify_voices()` reports three distinct outcomes
per voice: `ok`, `missing`, and `locale_mismatch` (present, but served under a
different locale — a `de-AT` voice reported as `de-DE` is not accepted).
`--check-voices` performs this read-only check before any billable request, and
refuses to synthesise when a voice is absent. The catalog read is one `GET` with
no body: no corpus text leaves the machine, and a rejected read reports only the
status code, never the response body.

#### Two defects this phase fixed

1. **Readiness and the job disagreed about the voice.** `readiness` resolved the
   recorded default while `learning_video._pilot_voice()` read the raw setting.
   Without an export, the stage said *approved* with `fa-IR-DilaraNeural` while
   the job resolved nothing and fell back to a provider that cannot narrate. Both
   now call `selected_voice_for()`, and a test asserts they agree.
2. **An English override would have withdrawn the Persian narrator.** Voice
   resolution treated an override for another language as a misconfiguration of
   the locale being asked for. The override is now filtered to the locale it
   names, so one shared environment variable can configure one language without
   breaking the other two.

#### Live pilot: still blocked, still zero spend

The credential is **not present in the environment this run executed in**:
`AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION`, `DEEPTUTOR_AZURE_SPEECH_PILOT` and
`DEEPTUTOR_AZURE_SPEECH_PILOT_BUDGET_USD` are all absent from the process, absent
from both `HKCU` and `Machine` persisted scopes, and there is no `.env` at the
repository root. **No request was made and zero characters were billed.** No
sample exists for any of the three voices, so nothing was evaluated, and no voice
was re-opened for selection.

To run it, the four settings must be live in the process that executes the script:

```bash
read -rs AZURE_SPEECH_KEY && export AZURE_SPEECH_KEY
read -r AZURE_SPEECH_REGION && export AZURE_SPEECH_REGION   # swedencentral
export DEEPTUTOR_AZURE_SPEECH_PILOT=1
export DEEPTUTOR_AZURE_SPEECH_PILOT_BUDGET_USD=0.10
python scripts/azure_speech_pilot.py --estimate-only
python scripts/azure_speech_pilot.py --check-voices
python scripts/azure_speech_pilot.py --output-dir "$TEMP/tts-pilot"
```

`--no-locale-samples` synthesises Persian only if the two sample sets are not
wanted; the default plan includes them because three locales are now narrated.

### 12.6 Phase 4.12.6 — the credential is still not on this machine; the harness is now rehearsed

The owner reports creating an Azure Speech resource in `swedencentral` and holding
KEY 1. That report could not be turned into a pilot, because the credential is not
reachable from this environment. Verified three ways, printing no value:

| Where | Result |
| --- | --- |
| This process's environment | all five settings absent |
| Persisted `User` scope (registry) | all five absent |
| Persisted `Machine` scope | all five absent |
| Repository `.env` / `data/user/settings/` | no file exists |

So the variable was never persisted on this machine — this is not the
"`setx` in one shell, invisible to an already-running process" case, which was
the likeliest explanation and was checked first. The configuration path is
environment-only: `azure_speech.py` reads `os.environ` and nothing else, so no
settings file could have carried it either.

**No request was made and zero characters were billed.** The refusal is the one
built for it, exit status 2, with the four missing pieces named individually:

```
Cannot run the pilot:
  - AZURE_SPEECH_KEY is not set.
  - AZURE_SPEECH_REGION is not set.
  - DEEPTUTOR_AZURE_SPEECH_PILOT is not enabled, so the pilot may not spend money.
  - DEEPTUTOR_AZURE_SPEECH_PILOT_BUDGET_USD is not set, so the pilot has no ceiling.

No request was made and nothing was charged.
```

#### The 40-request path was rehearsed offline, and it works

Because the real run is a one-shot spend, the whole pilot was executed against a
local stand-in endpoint (`AZURE_SPEECH_ENDPOINT` → `127.0.0.1`) before anyone
spends money on it. The stand-in speaks no Persian; it returns a decodable WAV
whose length follows the sentence so every downstream step — sniffing, duration
parsing, manifest totals, the comparison page — runs on real bytes.

```
40/40 files · 188.4s of audio · $0.0429 spent      (stand-in audio, 1,430 chars × 2 voices)
manifest rows: 40 ok, 0 failed · human_review: pending · published: False
requests: 40, all to /cognitiveservices/v1
content-type: application/ssml+xml · format header: audio-24khz-48kbitrate-mono-mp3
auth header present on 40/40 · SSML parsed as XML on 40/40
voices: fa-IR-DilaraNeural, fa-IR-FaridNeural · xml:lang: fa-IR
page: 40 <audio> players, no http:// reference, no <script>
```

This proves the orchestration, the request shape, the file layout, the manifest
arithmetic and the page. It proves **nothing about Azure**: no speech was
synthesised, no pronunciation exists to judge, no latency figure here predicts the
resource's, and no region availability was tested. The rehearsal artefacts live in
a temp directory and are **not** a listening comparison — there is nothing in them
to listen to.

#### Two hardening changes the rehearsal motivated

**1. The pilot budget is now capped, not merely configured.** The phase ceiling is
USD 0.10 total across both voices, and an owner may configure something lower —
but the runner previously trusted whatever was configured, while the script's own
example said `1.00`. That example would have authorised 23× the approved ceiling
for a run that costs four cents. `PILOT_CEILING_USD = 0.10` is now a hard clamp:
`effective = min(configured, cap)`, and the manifest records
`budget_usd` / `requested_budget_usd` / `pilot_ceiling_usd` separately so a clamp
is visible rather than silent. The script prints it:

```
budget (USD)     : 1.0
effective ceiling: $0.10 of a $0.10 pilot cap  (clamped)
estimated cost   : $0.0429 for 2860 characters at $15.0/1M (2026-10-26)
```

An unset budget still blocks (`budgetUnconfigured`); the clamp only limits spend,
it never authorises it.

**2. A manifest now says which host produced the audio.** The rehearsal exposed a
real provenance hole: a run against a stand-in produced a manifest with
`synthetic: false`, plausible durations and the real `$0.0429` cost —
indistinguishable from a genuine Azure pilot, and therefore usable as false
evidence for a voice decision. The manifest now carries
`endpoint: {endpoint_host, provenance}`, with `provenance` one of
`azure_speech` / `non_azure_endpoint` / `unknown` decided from the host. A
non-Azure endpoint is labelled **in the page itself**: "not produced by Azure
Speech — this page is not evidence of a provider pilot". The host is not a secret;
the key is never recorded, which a test asserts.

#### The exact procedure, when the key exists

The credential must be in the environment of the process that runs the script — a
variable exported in one shell is not visible to a server or agent process that was
already running.

```bash
# in the same shell that will run the pilot
read -rs AZURE_SPEECH_KEY && export AZURE_SPEECH_KEY   # pastes silently, no history
read -r  AZURE_SPEECH_REGION && export AZURE_SPEECH_REGION   # swedencentral
export DEEPTUTOR_AZURE_SPEECH_PILOT=1
export DEEPTUTOR_AZURE_SPEECH_PILOT_BUDGET_USD=0.10

python scripts/azure_speech_pilot.py --estimate-only   # no request
export AZURE_SPEECH_ENDPOINT=https://swedencentral.tts.speech.microsoft.com   # optional; the region already builds this
python scripts/azure_speech_pilot.py --output-dir "$TEMP/tts-pilot"
```

`--estimate-only` is deliberately useful without a credential: it prints the real
corpus size and price, which is how the four-cent figure above was obtained.

#### Tests

13 new cases in `tests/services/test_narration_pilot.py` cover `run_pilot` itself,
which had no end-to-end test before: 40 files across both voices reading the
identical corpus, refusal before the first request when unconfigured / disabled /
without a budget / over budget, the cap clamping a `5.00` configuration to `0.10`
while honouring a lower `0.05`, a failed sentence recorded with no file left behind
and a real failure cell in the page, the provenance field for both an Azure and a
localhost host, and the absence of any credential string in the manifest or page.
Total substitute-runner suite: **295 passed, 0 failed, 0 skipped** — still not
`pytest`, which remains uninstalled. No frontend file changed in this phase, so
the npm gates were not re-run.

### 12.7 Phase 4.12.10 — the pilot was re-run up to the credential, and the media
### toolchain turned out to be ready

**The pilot itself did not run, for one reason: the credential is not in this
process.** All five settings were checked presence-only, and none was set:

| Variable | In the agent's process |
| --- | --- |
| `AZURE_SPEECH_KEY` | absent |
| `AZURE_SPEECH_REGION` | absent |
| `DEEPTUTOR_AZURE_SPEECH_PILOT` | absent |
| `DEEPTUTOR_AZURE_SPEECH_PILOT_BUDGET_USD` | absent |
| `DEEPTUTOR_AZURE_SPEECH_VOICE` | absent |

No value was read, printed, hashed or truncated. A key exported in a separate
PowerShell window is a different process environment; that is not evidence that the
owner's setup failed, and it is not a reason to make a request from here. So no
regional catalog check against the real resource was performed, no synthesis request
was made, and **nothing was charged**. The USD 0.10 ceiling is untouched.

**What the gates said, rather than being assumed.** The estimate was recomputed from
the current corpus and the current price table — not reused from the previous report:

```
plan           : 3 groups, 1806 characters
    fa-IR  fa-IR-DilaraNeural   20 sentences · 1430 chars
    de-AT  de-AT-IngridNeural    3 sentences ·  208 chars
    en-US  en-US-JennyNeural     3 sentences ·  168 chars
estimated cost : $0.0271 for 1806 characters at $15.0/1M (2026-10-26)
```

That is 27% of the hard USD 0.10 ceiling. `--check-voices` then refused cleanly —
`checked: False`, `reason: not_configured`, exit `2`, no HTTP request — and the
synthesis path listed all four missing settings before printing "No request was made
and nothing was charged." Both are the intended behaviour, and both were observed
rather than reasoned about.

**The media toolchain is further along than the previous record says.** `probe()`
from `deeptutor/services/media/readiness.py` was executed twice in this environment:

| Stage | As found | With `DEEPTUTOR_FFMPEG_DIR` set |
| --- | --- | --- |
| script | ready | ready |
| narration | **blocked** — `providerNotConfigured` | **blocked** — `providerNotConfigured` |
| visuals | ready (local abstract renderer, nothing leaves the machine) | ready |
| assembly | **blocked** — `gplBuild` | **ready** |

The blocker was not a missing binary. `ffmpeg`/`ffprobe` are on `PATH`, but that build
is gyan.dev's *essentials* release under **GPL v3**, which the codec gate refuses. The
LGPL v3 build that `FFMPEG_BUILD_PROVENANCE.md` documents was then selected by setting
`DEEPTUTOR_FFMPEG_DIR`, and the stage became ready: LGPL v3, `redistributable: true`,
`codec = {container: webm, video_encoder: libvpx-vp9, audio_encoder: libopus}`,
`codec_blocked: ""`. With that, `lesson_ready` is still `false` and the **only
remaining blocker reported anywhere in the pipeline is the narration provider**. The
previous phases' note that "`ffmpeg` is not installed" is out of date and is corrected
here.

**How genuine audio reaches a finished video.** The path exists and is wired, not
planned:

1. `scripts/azure_speech_pilot.py` → `AzureSpeechProvider.synthesize()` speaks one
   scene (SSML, one request per scene, no retry, sanitized errors).
2. `deeptutor/services/media/lesson_runner.py` → `run_lesson_job()` takes a per-scene
   `speak` callable and a `still` callable, quotes the cost of both halves before
   spending, and refuses if narration or imagery is unpriced or unapproved.
3. `deeptutor/services/media/assembly.py` → `assemble()` muxes the stills and the
   synthesised audio, then `validate_artifact()` requires a video stream, an audio
   stream, and a duration within tolerance before the job may be published as `ready`.
4. `deeptutor/api/routers/learning_video.py` imports the runner and resolves the voice
   the same way readiness does, so the surface cannot offer a narrator the pipeline
   would refuse.

Nothing was faked to demonstrate this: no tone, no silence file, no storyboard labelled
as a video, and no paid video job was submitted.

**Human evaluation is PENDING, and cannot be otherwise.** No sample exists, so no
voice was listened to, none was chosen, and `DEEPTUTOR_AZURE_SPEECH_VOICE` stays unset.
The pilot's default (`fa-IR-DilaraNeural`) is the owner's earlier decision for the
Persian corpus; it is not a quality finding.

**To finish the live pilot, in the PowerShell session that already holds the key** —
nothing needs to be re-entered into source or pasted into chat:

```powershell
python scripts/azure_speech_pilot.py --estimate-only
python scripts/azure_speech_pilot.py --check-voices
python scripts/azure_speech_pilot.py --output-dir "$env:TEMP\tts-pilot"
```

Then listen to `$env:TEMP\tts-pilot\index.html`, and only then set the voice.

**Tests.** `pytest` is still absent; the Python figures come from
`tests/local_harness.py`, which is a substitute and does not apply `conftest`
collection rules, plugins or xdist. Full substitute suite: **326 passed, 0 failed**,
including 25 in the Azure adapter — among them one new case that pins the
configuration boundary: the adapter's source is asserted to reference no settings
loader, `model_catalog`, `sqlite3` or `psycopg`, and a key supplied under any other
variable name is ignored. Guardian and adaptive regression: **41 passed, 0 failed**.
Frontend gates, all re-run: `contracts:check` and `architecture:check` exit 0 (934
modules), `typecheck` 0 errors, `test:node` 1,403 passed, `test:unit` 793 passed
across 170 files, `lint` 0 errors (50 pre-existing warnings), `i18n:check` parity OK,
`build` passes, `perf:check` 9/9 budgets OK.

**Credential boundary, decided and recorded.** `AZURE_SPEECH_KEY` is a secret held in
the process environment for this pilot and nowhere else: it is not in
`model_catalog.json`, not in any `data/user/settings/*.json`, not in the database, and
there is no administrative form field for it — an admin UI that stores a resource key
in plaintext is a backup-and-log leak waiting to happen. For a deployment the intended
route is **Azure Key Vault with Microsoft Entra ID and a Managed Identity**, so the
process holds no standing secret at all; that is the documented target, not something
implemented in this phase. Operational, non-secret settings stay in the environment
(`AZURE_SPEECH_REGION`, the pilot switch, the budget, the optional per-locale voice
override), and the per-language voice defaults remain in the central mapping in
`deeptutor/services/narration/voices.py`.

**Still blocking a narrated lesson, in order:** the credential in the executing
process; the owner's listening decision and the recorded voice; `DEEPTUTOR_FFMPEG_DIR`
pointing at an LGPL build in the deployment (the packaged image must obtain one); the
privacy/DPA position for sending narration text to Azure; and the LGPL distribution
question from `FFMPEG_BUILD_PROVENANCE.md`.

### 12.8 Phase 4.12.11 — the gates were re-derived, and the pilot is still at the credential

No synthesis was run. The five settings were checked for presence in the process that
executed this phase and all five are absent, so no request was made and no audio exists.
Nothing was read, printed or truncated, and no credential was searched for. A key set in
the owner's PowerShell window belongs to that window; it is not evidence of a failure and
it does not authorise a request from here.

The gates were recomputed instead of copied from §12.7:

| Gate | Result |
| --- | --- |
| `--estimate-only` | 3 groups, 1,806 characters (fa-IR 1,430 · de-AT 208 · en-US 168), **USD 0.0271** at $15 per 1M (price verified 2026-10-26), 26 requests, 27% of the $0.10 cap |
| `--estimate-only --no-locale-samples` | 1,430 characters, $0.0215 — plan and price agree |
| `--estimate-only --voices fa-IR-DilaraNeural fa-IR-FaridNeural` | 3,236 characters, $0.0485 — plan and price agree |
| `--check-voices` | refused: `checked: false`, `not_configured`, exit 2, **no HTTP request** |
| Narration and media tests | **106 passed, 0 failed** across seven modules (substitute harness, not `pytest`) |

The plan and the estimate are produced by different code paths, which is why the three
configurations were compared: the budget gate must price what the runner would actually
send, and it does, including when `--no-locale-samples` removes the German and English
samples. The runner's comparison page, manifest arithmetic, budget clamping, provenance
labelling and Persian RTL rendering are already covered by those tests, so the owner's one
approved run is not the first execution of that code.

**To finish the pilot, from the PowerShell session that already holds the key** (nothing
below needs the key pasted anywhere, and none of it prints it):

```powershell
python scripts/azure_speech_pilot.py --estimate-only
python scripts/azure_speech_pilot.py --check-voices
python scripts/azure_speech_pilot.py --output-dir "$env:TEMP\tts-pilot-phase-4-12-11"
```

The second command exits 2 without a request if any voice is missing or reports a
different locale, and the third refuses before the first billable call unless the pilot
switch, a budget and the $0.10 clamp all pass. Listen to
`$env:TEMP\tts-pilot-phase-4-12-11\index.html`, then record the voice in
`DEEPTUTOR_AZURE_SPEECH_VOICE` for the locale being narrated. Until that decision is
recorded, readiness keeps reporting `voiceNotSelected` rather than choosing the first
voice in a list, and the narrated-lesson stage stays `providerNotConfigured`.

**Unchanged blockers, in order:** the credential in the executing process; the owner's
listening decision and recorded voice; `DEEPTUTOR_FFMPEG_DIR` pointing at an LGPL build
in the deployment; the Azure privacy/DPA position for sending narration text; the LGPL
distribution question in `FFMPEG_BUILD_PROVENANCE.md`.

## Phase 4.12.12 — the mixed-language benchmark: Persian sentences with English terms

Phase 4.12.11 left the narration at a listening decision. That listening produced two
further findings, and this phase is built around them:

1. the Persian voice reads acceptably, but some pronunciation sounds closer to
   Afghan/Dari Persian than the contemporary Iranian Persian the owner wants;
2. Latin-script English terms inside Persian sentences — “Binary Search” — are pronounced
   incorrectly.

Those are two different problems. The first is a matter of which voice and which
instruction, and can only be settled by ear. The second is structural: one Persian voice
asked to read a whole mixed-script sentence has no reason to switch language mid-sentence.
So the benchmark has two axes — *which provider* and *whole sentence versus split by
language* — and five synthetic cases that separate them.

### 12.9.1 What is being compared

| Variant | Provider and model | Voice(s) | Kind | Est. cost | Ceiling |
| --- | --- | --- | --- | --- | --- |
| `azure-raw` | Azure Speech, `azure-neural-standard` | `fa-IR-DilaraNeural` | whole sentence | $0.005580 | $0.10 (existing pilot) |
| `azure-segmented` | Azure Speech, `azure-neural-standard` | `fa-IR-DilaraNeural` + `en-US-JennyNeural` | one utterance per language span, joined | $0.005340 | $0.10 (existing pilot) |
| `gemini-3.8-flash-tts` | Google Gemini TTS `gemini-3.8-flash-tts` | `Charon` (prebuilt) | whole sentence | $0.042515 | $0.25 (this phase) |
| `gemini-3.8-flash-lite-tts` | Google Gemini TTS `gemini-3.8-flash-lite-tts` | `Charon` (prebuilt) | whole sentence | $0.028565 | $0.25 (this phase) |

The **Azure mapping is unchanged.** `fa-IR-DilaraNeural` is still the recorded voice for
`fa-IR`, `de-AT-IngridNeural` for `de-AT` and `en-US-JennyNeural` for `en`. This phase is
an experiment and not an approval: **Gemini is not in the product**. No capability, no
provider registry, no readiness surface and no HTTP route imports the adapter; it is
reachable only from the benchmark runner, and a test asserts exactly that by reading those
three surfaces.

### 12.9.2 The Google API surface, verified rather than assumed

Read from Google's own TTS guide on **2026-10-27**:

* **Models.** `gemini-3.8-flash-tts` and `gemini-3.8-flash-lite-tts` are both current, and
  both support single-speaker, multi-speaker, voice design and voice replication. The two
  share one schema, so the variants differ by a single parameter.
* **Endpoint.** `POST https://generativelanguage.googleapis.com/v1beta/interactions`, with
  the key in the **`x-goog-api-key`** header. This adapter reads `GEMINI_API_KEY` and sends
  no credential in a URL, where it could be logged.
* **Request.** The transcript goes in `input[].content[].text` **verbatim** and the
  delivery/accent instruction goes in `annotations[].speech_metadata.style`. That split is
  documented and it is why no instruction is ever prepended to the text: 3.8 TTS reads the
  `text` field as speech, so a prepended instruction would be read aloud.
* **Response.** A unary request returns a complete **WAV** (`audio/wav`, 24 kHz, mono,
  16-bit signed little-endian PCM, RIFF header) with the audio base64-encoded in
  `steps[].content[].data`; the documented convenience accessor returns the *last* audio
  block, so that is what this adapter takes. A streaming request would instead return
  headerless `audio/l16` — not used here.
* **Voices.** 30 prebuilt studio voices are published by name (all recorded in the
  adapter). `Charon` (“Informative”) is the recorded default **as a starting point for a
  listening test, not as a claim that it speaks Iranian Persian**: the guide says the model
  detects the input language, and no published table maps a prebuilt voice to an accent.
  The Extended Voice Library — `GET /v1beta/voices`, the catalogue with per-language and
  per-accent entries and therefore the likeliest home of a genuine Iranian Persian voice —
  **could not be enumerated without a key**, so no voice from it is named here. Whether a
  Persian-accented Gemini voice exists is an open question this phase does not answer.
* **Drift.** Both models' published rates **double on 2027-01-01**, and the free tier's
  terms differ from the paid tier's; both facts are recorded in the price table rather than
  folded into one number.

### 12.9.3 Gemini TTS is not Google Cloud Text-to-Speech

The two are frequently conflated, so they are separated here:

* **Google Cloud Text-to-Speech** (`texttospeech.googleapis.com`) is a separate product with
  its own endpoint, its own Cloud authentication and its own voice catalogue. Its Cloud API
  is not where the `gemini-3.8-*-tts` model IDs live — Google's Cloud TTS documentation
  states those models are served through the Gemini API / Gemini Enterprise rather than the
  Cloud Text-to-Speech API.
* **Gemini TTS**, the surface used here, selects a voice by *name* inside a request
  (`generation_config.speech_config[{"voice": ...}]`) rather than by looking up a Cloud TTS
  `voice name` in a language list. A model ID is not a voice, and a voice name is not a
  model.

No earlier phase recorded a Gemini result, and none is implied here: **zero Gemini requests
have been made from this checkout.**

### 12.9.4 The corpus, copied verbatim and guarded twice

Five synthetic sentences, 372 characters. Case **B** is the control: Persian digits, no
Latin script, and it must not split.

| Id | Text | Spans |
| --- | --- | --- |
| A | `الگوریتم جستجوی دودویی یا Binary Search، هر بار فضای جستجو را نصف می‌کند.` | 3 |
| B | `اگر ۱۲۵ گرم شکر را بین ۵ نفر تقسیم کنیم، به هر نفر ۲۵ گرم می‌رسد.` | 1 |
| C | `در Flutter، مقدار را از API دریافت می‌کنیم و نتیجه را در قالب JSON نمایش می‌دهیم.` | 7 |
| D | `برای پیدا کردن مقدار، ابتدا Binary Search را اجرا کن؛ سپس نتیجه را از API دریافت کن.` | 5 |
| E | `در این مثال، Big O یا O of n، پیچیدگی زمانی الگوریتم را توصیف می‌کند.` | 5 |

The text is stored exactly as written, zero-width non-joiner included, and asserted again
independently in the test module, so an accidental edit fails a test instead of quietly
changing what the owner listens to. Nothing private is sent: there is no person, book,
learner or customer in the corpus, and no key, personal data or environment dump appears in
any artifact this phase writes.

### 12.9.5 How a sentence is split, and why the rule is this one

Script decides, position does not: a run is Persian because its characters are
Arabic-script and English because they are Latin. Three consequences the tests pin down:

* **The split is reversible.** Concatenating the spans returns the input
  character-for-character, so every variant speaks the same words.
* **A term stays whole.** “Binary Search” is **one** English span, not two. An earlier
  version of this rule folded the neutral space between words incorrectly and produced one
  span per word — 14 spans for the Persian-only control, and two separate English requests
  for one term. The fix (coalesce adjacent same-script runs after absorbing whitespace and
  punctuation) is what makes case B a single span and case C seven spans.
* **An unknown script fails closed.** A letter in neither Persian nor English raises rather
  than being absorbed into the nearest span and sent to a voice that cannot read it.

Neutral material — spaces, punctuation, digits, zero-width joiners — attaches to the
preceding run, or to the following one when it opens the sentence. This is deliberate: it
puts the switch pause *after* the term, and it keeps an Arabic comma attached to “Flutter”
rather than starting a Persian span with punctuation.

### 12.9.6 The Azure segmented join, and the licence gate it inherits

Persian spans are synthesised by the existing adapter and the existing narration service
(price, budget and audio validation unchanged); English spans use `en-US-JennyNeural`, and
the set of voices the split needs is verified against the *documented* voice table **before
any request**, so a missing English voice cannot be discovered after the Persian half has
already been billed. The join resamples every span to one rate/format/layout, rewinds it to
PTS 0, inserts a 0.25 s pause at each switch, concatenates with `loudnorm` for consistent
levels, and validates the result with `ffprobe` before publishing it atomically.

It also inherits the product's licence rule: a non-redistributable FFmpeg build is refused,
the same way video encoding refuses one.

**On this machine that is the actual situation.** The installed `ffmpeg` is a **GPL v3
build** (`gyan.dev full_build`, 8.1.1, `--enable-gpl --enable-version3`), so it is not the
LGPL build the deployment would need to ship. The write-up has to be precise about what
follows: the join was **executed and validated locally against FFmpeg-generated test clips**
(three spans → a real Ogg/Opus file that `ffprobe` accepted, with the partial file removed
on failure), which is what proves the command is correct; and for a genuine run the
segmented variant needs either the LGPL build in `DEEPTUTOR_FFMPEG_DIR` or the explicit
`--local-rehearsal` flag, which permits the join for a private artifact and records
`ffmpeg_redistributable: false` in the manifest. **This is the one part of the segmented
variant that is not verified end-to-end against real provider audio**, because there is no
credential to obtain real provider audio with.

Voice transitions are a real cost of this approach. Segmented audio is one utterance per
span joined by an edit; it can sound like an edit. It is **not** claimed to be better than
the raw variant merely because the English word is right.

### 12.9.7 Two budgets, and where each is enforced

| | Azure | Google |
| --- | --- | --- |
| Absolute ceiling | **USD 0.10** (the existing pilot's, preserved) | **USD 0.25** (this phase's, new) |
| Enforced by | existing `NarrationBudget` through the existing service | `GeminiBudget`, clamped in code |
| Estimated for the full plan | $0.010920 | $0.071080 |
| Requests in the plan | 5 whole + 21 spans | 5 per model |

The two are separate and neither borrows the other's headroom; neither is an OpenRouter
credit balance or an Azure Cost Management alert. The configured value can only *lower* the
absolute maximum: `GeminiBudget` takes `min(configured, 0.25)`, so a copied example, a stale
export or a decimal-point typo cannot authorise more. Every request is priced before it is
sent and charged after; a request that does not fit is refused **before the point where the
HTTP client is even constructed**, which the tests prove with a client that fails if it is
instantiated.

The Google estimate is a token estimate, not a duration anyone measured. Input tokens are
estimated at a deliberately pessimistic 3 characters per token and audio at 25 tokens per
second from a deliberately slow 10 characters per second, so both sides over-estimate the
bill. After a real response the audio side is recomputed from the **measured** duration;
only the input side stays an estimate, because the response does not report it. Those
declarations are in the manifest rather than buried here.

### 12.9.8 What happened in this process: nothing was sent

**Real requests: 0. Audio files generated: 0. Spend: $0.00.** Neither credential is present
in the process that ran this phase, per the same presence-only check as 4.12.10 and 4.12.11,
and no request is made from an unconfigured process. Nothing was read, printed, hashed,
truncated or hunted for in files, logs or history.

The runner still ran, and that is the point: it wrote an index and a manifest in which every
one of the 20 case-variant rows is labelled `not_generated` with its reason, in which
`human_review.status` is `pending` with an **empty** scorecard, and in which the Persian text
is still rendered right-to-left. **No page was produced that implies a sample exists**, and
no tone, silence or diagnostic stand-in was written in place of speech. The command-line
handoff exits **2** and lists the absent settings by name and nothing else.

`--plan-only` contacts nothing, needs no key, and now reports:

```
corpus: 5 synthetic cases, 372 characters whole-sentence
requests: azure-raw 5 · azure-segmented 21 · each Gemini model 5
Azure   (ceiling $0.10)   total $0.010920 (within its ceiling)
Google  (ceiling $0.25)   total $0.071080 (within its ceiling)
```

### 12.9.9 To run it, from the PowerShell session that holds the keys

Nothing below needs a key pasted anywhere, and none of it prints one.

```powershell
# SAT is synthetic-only. Never point this at lessons, books or learner data.
$env:AZURE_SPEECH_KEY="..."
$env:AZURE_SPEECH_REGION="swedencentral"
$env:DEEPTUTOR_AZURE_SPEECH_PILOT="1"
$env:DEEPTUTOR_AZURE_SPEECH_PILOT_BUDGET_USD="0.10"
$env:GEMINI_API_KEY="..."
$env:DEEPTUTOR_GEMINI_TTS_PILOT="1"
$env:DEEPTUTOR_GEMINI_TTS_PILOT_BUDGET_USD="0.25"

# 1. See the plan and its cost. Contacts nothing.
python scripts/mixed_language_tts_benchmark.py --plan-only

# 2. Run it. Drop a provider's variables to run only the other half.
python scripts/mixed_language_tts_benchmark.py `
  --output-dir "$env:TEMP\mixed-tts-4-12-12" --local-rehearsal

# 3. Listen, case by case, to all four variants:
start "$env:TEMP\mixed-tts-4-12-12\index.html"
```

`--local-rehearsal` is needed **only** because this machine's FFmpeg is GPL; a deployment
with the LGPL build in `DEEPTUTOR_FFMPEG_DIR` does not need it. Then record the scores in
`human_review` in `manifest.json` by hand.

### 12.9.10 The scorecard, and why it is empty

Automated checks can prove a clip is decodable audio of a plausible length, that its speech
is non-empty, and that it corresponds to the case it was requested for. They cannot prove an
accent sounds Iranian, that “Binary Search” is correct, or that a learner could follow the
lesson. So the manifest carries a **1–5 rubric for five axes** — natural Iranian Persian
pronunciation; English technical-term pronunciation; naturalness of the mixed-language
transitions; intelligibility; and educational narration suitability — with a written scale
so two sessions mean the same thing, and **`scores: {}`**. Every row on the page reads
`— / 5`. (Phase 4.12.13 split the earlier combined *overall* axis into intelligibility and
suitability, so a clip that is clear but tiring, or pleasant but hard to follow, cannot be
given one score that hides which it is.)

**Status: `pending_owner_listening`.** No score has been filled in on the owner's behalf
and none may be. Technical validation and the human verdict are reported separately, on
purpose.

### 12.9.11 Validation performed, and its limits

| Check | Result |
| --- | --- |
| Full substitute suite (`tests/local_harness.py`, not `pytest`) | **439 passed, 0 failed, 0 skipped** — 113 of them new |
| New modules | corpus and segmentation 28 · Gemini adapter 37 · audio join 21 · benchmark runner 27 |
| `contracts:check` | exit 0 |
| `architecture:check` | exit 0 (934 modules, 2,955 dependencies — unchanged; no frontend surface was added) |
| Real audio produced | **none** — no credential, so no per-clip artifact validation against provider output is possible |
| Assembly path | executed against FFmpeg-generated clips: a real Ogg/Opus file validated by `ffprobe`, partial file removed on failure |
| `pytest` | **not run** — not installed, and no dependency was installed to change that |

Two defects were found by running the gates rather than trusting them: the style instruction
was inflating the estimated *spoken* duration (and therefore the projected Gemini bill) by
more than double, and an explicit `--output-dir` that did not exist crashed the run. Both are
fixed and covered.

### 12.9.12 Recommendation, and what it does not claim

**No winner is recommended, because there is no evidence yet.** Zero requests were made, so
there is nothing to compare. Specifically:

* **Retain Azure, unchanged.** `fa-IR-DilaraNeural` remains the recorded Persian narrator and
the `fa-IR` / `de-AT` / `en` mapping is untouched. Nothing here is an approval to replace it.
* **Do not claim Google is better.** Both models exist and are priced, and both list Iranian
  Persian as supported; that is a statement about language coverage, not about accent
  quality or about how an embedded English term sounds. Only the owner's listening can
  decide, and until it does, “Gemini is better” is unsupported.
* **Do not claim segmented is better either.** It addresses the English-term problem
  structurally, at the cost of an audible edit at every language switch.
* **If Gemini wins the listening test**, the follow-up is a separate phase to implement and
  security-review an *optional* Persian TTS provider — one that requires an explicit
  provider approval and a privacy decision, since the free tier's published terms permit
  using content to improve Google's products and the paid tier's do not.
* **If segmented Azure wins**, the follow-up is a tested code-switching narration pipeline
  with the existing default voice unchanged, plus an LGPL FFmpeg build in the deployment.

**A video-generation request was not made and must not be made from this phase.** This is a
speech-quality benchmark only.

### 12.9.13 Outstanding after this phase

1. The two credentials in the executing process — the only thing between this and a result.
2. The owner's listening verdict and the five rubric scores.
3. Whether a genuinely Persian-accented Gemini voice exists at all: `GET /v1beta/voices`
   needs a key, so the Extended Voice Library is unexamined.
4. An LGPL FFmpeg build in any deployment that will produce segmented narration.
5. Privacy and provider approval before Gemini touches anything but synthetic text — and
   before it is added to a production allowlist or any egress path. It is not there today.

## Phase 4.12.13 — the benchmark was run: Azure produced ten clips, Gemini produced none

**The result is a real Azure A/B and no Gemini comparison at all.** The owner ran the
benchmark in their own PowerShell session on 2026-10-27 and left a complete, privately held
artifact set in `%TEMP%\mixed-tts-4-12-12`. What is in it is real provider audio; what is
not in it is any Gemini audio, and the reason is precise rather than vague.

**First, a correction.** §12.9.8 and the 4.12.12 reports said no credential was present.
That was true of the *coding-agent* process and remains true; it was never a statement about
the owner's shell. Their session held `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION`,
`DEEPTUTOR_AZURE_SPEECH_PILOT` **and** `GEMINI_API_KEY`. So the Gemini half did not fail for
want of a key:

> `DEEPTUTOR_GEMINI_TTS_PILOT` was **unset**, so both Gemini variants were blocked as
> `pilotDisabled` before any request. The key was there; the switch was not.

That is the whole blocker for the missing half of this comparison, and it is a configuration
line — not a subscription, access request, or model-availability question.

### 12.10.1 What the run produced

| Variant | Clips | Provider calls | Audio files | Cost (computed) | Status |
| --- | --- | --- | --- | --- | --- |
| `azure-raw` (`fa-IR-DilaraNeural`) | 5 / 5 | 5 | 5 `.mp3` | $0.005580 | **generated** |
| `azure-segmented` (Persian + `en-US-JennyNeural`) | 5 / 5 | 21 | 21 spans + 5 joined `.ogg` | $0.005340 | **generated, non-redistributable** |
| `gemini-3.8-flash-tts` | 0 / 5 | 0 | 0 | $0.000000 | `pilotDisabled` |
| `gemini-3.8-flash-lite-tts` | 0 / 5 | 0 | 0 | $0.000000 | `pilotDisabled` |

**26 provider calls, 31 audio files, 0 failures.** The whole run took 17.0 seconds, with the
whole-sentence requests measured at **537–1,148 ms** each — the shape of a real network round
trip rather than a cache. (Per-span latencies are not recorded on the joined rows: the join
itself is local, and the runner logs one row per clip rather than one per call, which is why
the call count was worth correcting — see §12.10.7.)

### 12.10.2 Technical validation, measured independently of the runner

Every file was re-probed and re-measured outside the runner that wrote it:

| Check | Result |
| --- | --- |
| Files present | 10 clips + 21 span files, all non-zero, all decodable by `ffprobe` |
| `azure-raw` format | MP3, 24 kHz mono, 5.400–6.888 s |
| `azure-segmented` format | Ogg/Opus, 48 kHz mono, 6.907–15.907 s |
| Signal content | mean volume **−17.4 to −24.9 dB**, peak **−1.3 to −8.5 dB** — speech-level audio, no `-inf` (silence), no 0 dB (clipping), no constant tone |
| Corpus fidelity | each case's text is **byte-identical** to the shipped corpus module |
| Span completeness | each case's spans concatenate **exactly** back to the original sentence, all 10 rows |
| Segmentation shape | A 3 · B 1 · C 7 · D 5 · E 5 — the Persian-only control **B did not split** |
| Join arithmetic | measured duration exceeds span-sum-plus-gaps by only 0.019–0.047 s, consistent with Opus pre-skip |
| Credentials in artifacts | none — the manifest holds **presence booleans only**; a scan of every non-audio artifact found no key material |

The listening page is equally literal: **10 `<audio>` players, all pointing at files that
exist**, two Azure sections with audio and two Gemini sections marked *not generated* with no
player at all. Persian text is rendered `dir='rtl'` `lang='fa'` with each embedded Latin term
wrapped in `<bdi dir='ltr'>`, so the switch is visible on the page as well as audible.

### 12.10.3 The control case, and what it proves

Case B is Persian-only, so the segmented variant sends it as **one** span — the same text to
the same voice as the raw baseline. The two files are not byte-identical (same 41,328 bytes,
different content), so the difference was measured rather than assumed: **cosine similarity
0.9987**, identical sample count, and only 3.65% of samples differing by more than 200/32768.

They are the same *performance*, rendered twice. Two consequences:

* The join introduces **no measurable degradation** on a case it should not touch, which is
  what a control is for.
* Azure synthesis is **not byte-reproducible**. Reproducing an existing artifact by re-running
  it is therefore neither free nor guaranteed to be identical — a further reason not to
  repeat the owner's paid run.

### 12.10.4 A comparison caveat worth hearing for yourself

The raw clips are the untouched provider output; the joined clips have **loudness
normalisation** applied by the assembly step (`normalized_loudness: true`). Measured, the
segmented variant sits **5.6 dB louder on average** (mean volume **−18.1 dB** against
**−23.7 dB** for the raw baseline, per-clip spread −17.1…−19.3 dB versus −22.4…−24.9 dB).
When comparing, match the volume first — otherwise "segmented" can sound better for a reason
that is not the pronunciation the owner asked about.

### 12.10.5 Cost: an estimate over real usage, not an invoice

**USD 0.010920 was spent against the USD 0.10 Azure ceiling (10.9%); the USD 0.25 Gemini
ceiling is untouched.** That figure is computed from Azure's documented **$15 per 1M
characters** over the **728 characters** the runner sent (372 whole-sentence + 356 segmented),
which reconciles exactly: 372 × $15/1M = $0.005580 and 356 × $15/1M = $0.005340. The
pre-run estimate was **$0.010920**, so the gate predicted the bill **to the cent — exactly**.

It is still an estimate over confirmed usage, not a reading from an Azure invoice: the
adapter computes cost from the text it submitted, because Azure's short-audio endpoint returns
no character-usage field. **No billing-record evidence exists for this run**, and no free-tier
or paid-tier Gemini terms were engaged, because no Gemini request was made.

### 12.10.6 Scorecard: still pending, and still not ours to fill in

`human_review.status` is **`pending`** with `scores: {}` and the reviewer blank. This phase
adds no scores. The owner's verdict is the only thing that can answer the two questions that
started this work — whether the Persian sounds contemporary Iranian rather than Dari, and
whether "Binary Search" is now correct — and neither is answerable from a waveform.

The scorecard every clip in this run should be rated on, 1–5 (1 = wrong or unusable,
5 = correct and natural):

| # | Axis | What to listen for |
| --- | --- | --- |
| 1 | Natural Iranian Persian pronunciation | Contemporary Iranian rather than Afghan/Dari; natural stress and rhythm |
| 2 | English technical-term pronunciation | `Binary Search`, `Flutter`, `API`, `JSON`, `Big O`, `O of n` as standard English |
| 3 | Naturalness of the language transitions | The audible edit at each switch; clipped or swallowed syllables |
| 4 | Intelligibility | Could a learner follow it without replaying? Clarity on its own |
| 5 | Educational narration suitability | Steady and calm enough to teach with across a whole lesson, not just one sentence |

Rate `azure-raw` and `azure-segmented` separately — the point of the A/B is that they can
score differently on different axes — and rate **case B (the Persian-only control) first**,
since the two variants should sound near-identical there (**cosine 0.9987**) and any real
difference is a useful sanity check on the scoring itself.

### 12.10.7 One real defect found, then a second one found in the fix

The manifest from the owner's run reported `requests_made: 10` and `files_written: 10` — both
simply the count of completed clips. The run actually made **26 billable provider calls** and
wrote **31 audio files**, and the file contradicted itself: its own budget event recorded
`"requests": 26`. For a cost-audit artifact that is the wrong number in the one place it
matters.

Both counters were rewritten to count calls and files rather than clips — including a case that
fails *after* some spans were already billed. **The rewrite then failed its own check:** run
with no credentials, it reported **21 calls for a variant that made none**, because every row
is built with its *planned* spans already attached and those planned spans are not
synthesized ones. Calls are now counted only from spans that reached the point of writing
audio. Two regression tests cover the pair: one cross-checks the counters against what a
provider double received and the files on disk, the other asserts a blocked run reports zero
calls and zero files.

This is worth recording for the method rather than the bug: the first defect was found by
recomputing a delivered artifact, and the second only by running the fixed code down a path
that spends nothing. Neither would have surfaced from reading the diff.

**Verified in this phase:** full substitute suite **441 passed, 0 failed, 0 skipped**
(`pytest` is still not installed and no dependency was installed to change that; the local
harness is a substitute, not `pytest`), 2 of them new; `check_architecture.py` OK;
`check_repo_hygiene.py` passed. No frontend or route surface changed.

### 12.10.8 Recommendation on this evidence

**Retain Azure unchanged, and treat the comparison as half-finished.** The evidence supports
neither replacing Azure nor preferring Gemini:

* **There is no Gemini audio to judge.** Nothing about the accent question was tested on
  Google's side, so "Gemini is better" is not merely unproven here — it was never put to the
  test, and the fix is one environment variable, not a new evaluation.
* **Segmented Azure is technically sound but not yet a winner.** It was validated, it left its
  spans on disk for per-span review, and it passed its control case. Whether its English
  pronunciation actually improves is a listening question, and whether the audible
  voice-change at each switch is acceptable is a *second* listening question that could
  outweigh the first. It is also **not shippable as produced**: these clips were joined by a
  **GPL v3** FFmpeg and are marked `ffmpeg_redistributable: false`.
* **`fa-IR-DilaraNeural` is still the production voice** for `fa-IR`, with `de-AT` and `en`
  untouched, Gemini still outside the provider allowlist, no egress path to it, and no
  automatic fallback. A test asserts all of that.

### 12.10.9 To finish it

From the PowerShell session that held the keys (nothing below prints one):

```powershell
$env:DEEPTUTOR_GEMINI_TTS_PILOT = "1"
python scripts/mixed_language_tts_benchmark.py --plan-only
python scripts/mixed_language_tts_benchmark.py --only gemini `
    --output-dir "$env:TEMP\mixed-tts-4-12-12"
```

That re-sends only the Gemini half — **5 requests per model, estimated $0.071080 across both,
under the $0.25 ceiling** — not the Azure half the owner has already paid for.

> **Corrected in 4.12.14.** This section previously said the runner "never re-issues a
> completed case", and its command pointed at a *new* directory. Neither was true of the code
> as it then stood: the runner took no provider selector, so it always ran Azure first, and the
> suggested command would have spent the **26 Azure calls and $0.010920 a second time** —
> harmlessly into a fresh directory, but billed all the same. `--only` was implemented in
> 4.12.14 to make the sentence true; see §12.11.

Then listen to `index.html` and record the five rubric scores in the manifest by hand.

**Outstanding, unchanged and in order:** the Gemini pilot switch and the owner's verdict; an
**LGPL** FFmpeg build before any segmented narration is distributed (this machine's is GPL v3);
Google's DPA, retention and residency position; the free-versus-paid tier decision; and the
2027-01-01 rate doubling.

## Phase 4.12.14 — the Gemini half is genuinely isolated, and segmented Azure is rejected

Phase 4.12.13 established *what* the owner's run produced. This phase was asked to safely
finish the missing half, and it found that the tool could not: there was no way to run Gemini
without running Azure. That is now fixed, tested, and verified against the owner's real
artifacts. **No Gemini audio exists yet — no request was possible from this process, which
holds no credentials at all** — so the listening comparison is still open. What changed is that
it can now be finished without paying for anything twice, and that the segmented approach has
been formally set aside.

### 12.11.1 The provider surface, verified rather than assumed

Three facts the previous phase could only infer were settled from Google's own documentation
(read 2026-10-27):

* **Both model names are real.** `gemini-3.8-flash-tts` and `gemini-3.8-flash-lite-tts` are the
  current documented TTS models, so the adapter is not naming a phantom SKU. (The same page
  lists `gemini-3.1-flash-tts-preview` as legacy preview, which is why a silent typo would have
  mattered: the adapter refuses an undocumented name instead of sending it.)
* **`POST /v1beta/interactions` is a documented endpoint**, and the adapter's request body
  matches Google's own example field for field — `input[].content[].text` for the transcript,
  `annotations[].speech_metadata.style` for the delivery instruction,
  `generation_config.speech_config[].voice`, `response_format.type = "audio"`.
* **There is a documented voice catalogue: `GET /v1beta/voices`**, with `language_code`,
  `accent` and `search` filters. This is the endpoint that can answer "does an Iranian Persian
  voice exist?", and the fixed 30-voice prebuilt list cannot: **none of those 30 carries a
  Persian, `fa-IR` or Iranian accent label.** Iranian Persian is a *supported input language*
  for these models, which is language support and not an accent claim.

One further finding constrains the experiment honestly: Google's guide says **not** to use
`speech_metadata.style` to change a permanent accent trait, and points instead to a matching
catalogue voice or a custom Voice design. The style instruction this benchmark sends is
consequently recorded as **experimental accent guidance, not a documented guarantee** — and a
catalogue match, if one exists, is the documented route the owner should prefer.

### 12.11.2 What was added: `--only`, preservation, and a refusal

`run_benchmark` gained a `only` selector (`all` — the default, unchanged — plus `azure` and
`gemini`), surfaced as `--only`. In a Gemini-only run the Azure provider class is **never
instantiated**: not its settings, not its budget, not an HTTP client. The unselected half is
neither requested nor overwritten.

Three rules make finishing the comparison safe:

* **An unselected half is carried forward untouched** — its rows and its audio files survive a
  run it never took part in.
* **A clip that already exists is not requested again.** The skip happens *before* the request,
  not in the merge, because a merge runs after the money is spent. A case whose recorded audio
  has gone missing is requested again rather than advertised as playable.
* **A full run into a directory that already holds a manifest is refused**
  (`artifactsAlreadyPresent`) rather than performed. Audio already generated and billed is
  never silently replaced; `--only` merges, an empty `--output-dir` starts a fresh set.

A free, non-synthesis catalogue query was added with it: `--list-voices` performs the one
`GET` and prints what the provider actually reports. It needs the key but **not** the pilot
switch, because reading a public catalogue cannot spend money, and it is counted separately
from synthesis everywhere it appears.

### 12.11.3 Estimated cost, and what the selector is scoped to

| Selection | Synthesis requests | Estimated cost | Ceiling |
| --- | --- | --- | --- |
| `all` | 36 | $0.010920 Azure + $0.071080 Google | $0.10 / $0.25 |
| `gemini` | 10 | **$0.071080** | $0.25 Google |
| `azure` | 26 | $0.010920 | $0.10 Azure |

Recalculated from the corpus as it stands, not carried over: **372 whole-sentence characters**
plus **356** across spans, priced per model from the recorded rates ($0.50/1M text input;
$9.00 and $6.00/1M audio output) with **25 audio tokens per second**. **No Gemini request was
made in this phase, so observed Google spend is $0.000000 and the free-versus-paid tier
question is still unanswered.** The Azure figure remains the previous run's computed
$0.010920, over confirmed usage but not an invoice reading.

Only the ceiling of a half that is actually being called can refuse a run, so a Gemini-only
run is not blocked by an Azure plan. The clamps themselves are unchanged: the configured value
may lower `DEEPTUTOR_GEMINI_TTS_PILOT_BUDGET_USD`'s ceiling (hard **$0.25**) and the Azure
pilot's (**$0.10**), never raise either.

### 12.11.4 Verified against the owner's real artifact

Run on a **throwaway copy** of `%TEMP%\mixed-tts-4-12-12` — the original was never opened for
writing — with provider doubles standing in for Gemini, so this proves the merge and the
bookkeeping, **not** Google's speech:

* **All 31 Azure files byte-identical after the run** — 10 clips and 21 span files, compared by
  SHA-256 before and after. Nothing about the paid half moved.
* **10 Azure rows carried forward** (`azure-raw`, `azure-segmented`), still `ok`, with their
  original costs; `spent_usd.azure_speech == 0.0` for the invocation.
* **Blocked run with no key:** 0 provider calls, 0 files, exit status **2**.
* **`--only all` into that directory:** refused before any request, exit status **2**, prior
  manifest and audio unchanged.
* **`--only azure` into that directory:** 0 calls — every Azure clip already exists, so nothing
  is re-billed.
* The page still renders Persian `dir='rtl'` `lang='fa'` with each Latin term in
  `<bdi dir='ltr'>`, supplies a player only for files that exist, and marks every carried
  clip as *"carried forward from the earlier run — not re-generated and not re-billed"*.
* `distributable.azure_segmented` is recorded **false** in the manifest itself, so the GPL
  restriction travels with the audio instead of living only in a report.

### 12.11.5 Two more defects, both found by running rather than reading

The pattern from §12.10.7 repeated, and the second is the more instructive.

* **A resumed run would have paid twice.** The merge preferred a freshly synthesised clip over
  the preserved one, which is correct only if the request was never sent — and it *was* sent:
  the per-case loop ran for every selected variant before the merge was consulted. A Gemini-only
  re-run would therefore have re-requested clips it already had, at full price, and silently
  overwritten them. The skip now happens before the request. A regression test asserts a model
  with a complete valid set receives **zero** calls while the other still runs.
* **A run that sent nothing reported success.** The runner's "was anything sent?" decision read
  the *artifact-wide* call count, which after a merge includes the preserved half — so
  `--only gemini` with no key exited **0** while printing that nothing was sent and that the
  model was unconfigured. It now keys off this run's own count, and exits **2**. Caught only by
  checking the process exit status, not the text it printed.

Both are covered by tests, and the manifest now separates the two counts explicitly:
`requests_made` is what the artifact holds, `this_run.requests_made` is what this invocation
spent.

### 12.11.6 Segmented Azure: rejected for production pending redesign

**The owner has listened and judged the current segmented method unacceptable**: unnatural
pauses and voice transitions. That is a human verdict this document records rather than
derives, and it stands against the technical checks in §12.10.2 rather than overturning them —
the clips really are valid audio; they are not good narration. Measured corroboration already
existed: the joined clips run **6.907–15.907 s** against **5.400–6.888 s** for the raw
baseline, and they sit **5.6 dB louder** for a reason that is not pronunciation.

So the segmented implementation is **rejected for production pending a redesign**, and
`azure-raw` remains the baseline. It is deliberately *not* being patched by stripping silence
or cutting a fixed amount from each clip, which would truncate speech to hit a duration. A
future redesign would need speech-boundary-aware trimming, duration- and alignment-aware
joining, loudness without clipping, per-boundary pause measurements, listener tests *after*
joining, and an **LGPL** assembly environment for anything distributable. **None of that is in
this phase**, because the prior question is whether a single Gemini request handles mixed
Persian and English more naturally than any join can — and that is still unanswered for want
of one environment variable.

No production default changed. `fa-IR-DilaraNeural` is still the `fa-IR` voice, `de-AT` and
`en` are untouched, Gemini is not in the provider allowlist, no egress path exists to it, there
is no automatic fallback, and no video job was submitted. Tests assert each of those.

### 12.11.7 Verified in this phase

Full substitute suite **457 passed, 0 failed, 0 skipped**, of which **16 are new** — the
provider-isolation set, the preservation set and the catalogue set. `pytest` is still absent
and **no dependency was installed to change that**; `tests/local_harness.py` is a substitute
runner, not `pytest`. `check_architecture.py` OK; `check_repo_hygiene.py` passed. No frontend,
route or provider-registry surface was touched. Nothing was staged, committed, fetched, pushed,
published or deployed, and `develop/` was not read or modified.

## Phase 4.12.15 — the voice decision became a configuration, and it is Persian-only

The owner listened to both vendors and chose Gemini for Iranian Persian. That is a product
decision, and this phase turned it into **configuration** rather than a side effect of whichever
environment variable a deployment happened to export. The provider a language speaks through is
now a stored, validated, per-locale route; Azure keeps Austrian German and English exactly as it
had them.

**No synthesis was performed, in any phase of this work.** The tests in this phase use mocks and
are labelled as such; the one test that inspects a request body says so in its own docstring and
takes no audio from the response. Nothing here is evidence about how Gemini sounds — the owner's
listening verdict is the evidence, and it is theirs to hold.

### 12.12.1 What a route is, and what it deliberately is not

A route names four things per locale — provider, model, voice, and an optional speaking style —
plus an enabled flag. The provider, model and voice are **closed lists derived from the adapters
themselves**, so the settings form offers exactly what the adapter will accept:

| Route | Provider | Model | Voice |
| --- | --- | --- | --- |
| `fa-IR` | `google_gemini_tts` | `gemini-3.8-flash-tts` | `Charon` |
| `de-AT` | `azure_speech` | `neural` | `de-AT-IngridNeural` |
| `en-US` | `azure_speech` | `neural` | `en-US-JennyNeural` |
| `en` | `azure_speech` | `neural` | `en-US-JennyNeural` |

`gemini-3.8-flash-lite-tts` stays selectable for Persian; choosing it is a dropdown change, not a
code change. The tested Persian style instruction (contemporary Iranian Persian, English technical
terms read as English, transcript read verbatim) is stored *in the route*, so the accent guidance
that was actually benchmarked is the one production would send — and it is editable, because it is
guidance and not a guarantee.

A route is **not** a credential, an endpoint or a URL. There is no field that could hold one: an
unknown provider id is refused rather than turned into a request, so a stored route can never
become an arbitrary HTTP target.

### 12.12.2 Validation is per provider, not per name shape

This is the part that a naive check gets wrong. Gemini's voices are bare names (`Charon`); Azure's
are `xx-XX-NameNeural`. A shape-based check would have refused `Charon` for looking wrong rather
than for being the wrong *vendor*, and would have accepted an Azure identifier for Gemini. Each
value is therefore validated against the provider's own contract:

* an unknown provider, model or voice is refused — no substitution, no nearest match;
* an Azure voice may not read another language (`en-US-JennyNeural` cannot narrate `de-AT`);
* a speaking style is refused on Azure, whose standard neural voices ignore it — storing one would
  let the interface claim an accent the provider silently drops;
* `de` is refused rather than aliased to `de-AT`, because an Austrian voice reading standard
  German is the wrong accent.

A whole table is validated before anything is written, so a bad row cannot half-apply and leave one
locale narrating with a vendor nobody chose.

### 12.12.3 Where it lives, and what is stored beside it

`data/user/settings/narration_routes.json`, version 1. It is a **separate file from
`model_catalog.json` on purpose**: the catalog holds provider credentials and endpoints, this holds
the product decision about which vendor speaks which language. An operator saving a route cannot
disturb a credential, and there is no field here that could ever hold a key.

Credentials stay in the environment (`GEMINI_API_KEY`, `AZURE_SPEECH_KEY`); routing never supplies
authentication and authentication never selects a route. A hand-edited file with one invalid row
starts normally: that row is dropped, the surviving locales keep working, and the dropped locale
reports `providerNotConfigured` rather than being quietly repaired into something nobody chose.

### 12.12.4 Two switches and three ceilings, kept apart

Gemini now has a **production** gate, and it is not the benchmark's switch:

| Concern | Variable / constant | Meaning |
| --- | --- | --- |
| Experiment | `DEEPTUTOR_GEMINI_TTS_PILOT` | run a listening benchmark on this machine |
| Production | `DEEPTUTOR_GEMINI_TTS_PRODUCTION` | this deployment narrates lessons with Gemini |
| Experiment cap | `EXPERIMENT_CEILING_USD = 0.25` | unchanged from Phase 4.12.12 |
| Production cap | `PRODUCTION_CEILING_USD = 5.00` per job | new; raised to cover a lesson, not a smoke test |
| Azure pilot cap | USD 0.10 | unchanged |

Neither switch enables the other: an experiment run cannot make a deployment narrate lessons, and a
deployment that narrates lessons cannot make its benchmark spending look approved. The production
ceiling is supplied by the learning policy's existing per-job maximum and is clamped to the
absolute figure, so a generous policy still cannot exceed it. A job with no ceiling evaluated
sends nothing.

### 12.12.5 One resolver, so readiness and the runner cannot disagree

This was the phase's persistent failure mode: readiness reported one voice while the runner built
another. Now `narration/routing.py` is the only module that answers "which provider speaks this
locale?", and the readiness stage composes — and the runner rebuilds its route from that same
readiness payload. A job narrates the route the gate approved, not a second reading of the
settings.

Readiness reports **five separate facts**, because they need five different fixes: route saved,
credential present, provider switched on, approved for egress, and ready. Collapsing them into
"narration unavailable" sends an operator to the wrong page. Presence is reported as a boolean and
nothing else; no key is read into the report, echoed, hashed or truncated.

### 12.12.6 The settings interface

`Settings → Models & services → Narration providers` (`/settings/narration-providers`),
administrator only: the navigation hides it from learners and the API returns 403 to a non-admin.
Per locale it offers a provider, the provider's models, its voices, an enable flag, and — only
where the provider supports it — a speaking-style field marked `dir="auto"` so Persian with
embedded Latin terms renders in the direction the content actually is.

"Check routes" is a **non-billable** validation call: it validates and returns, contacting no
provider and synthesising nothing. Nothing on the page requests, displays or stores a key; a
success message says the routes were saved and that finished audio is unchanged, and does not
claim the provider is production-ready when its credential or approval is missing.

### 12.12.7 What is verified, and what is not

**Verified:** 497 unit tests pass (`pytest` is still absent; `tests/local_harness.py` is a
substitute runner, not `pytest`), including **39 new** in `test_narration_routing`. They cover
routing per locale, per-provider validation (including the Charon asymmetry), fail-closed
resolution, persistence and round-trip, rejection without a partial write, admin authorization on
read and write, credential hygiene in the API payload, both Gemini gates, the clamped production
ceiling, the absence of silent fallback, and localization/RTL of the new copy. Two guards in the
benchmark suite were rewritten because the owner's decision genuinely invalidates their premise —
"Gemini is experiment-only" — and their replacements pin the narrower invariant that still holds:
the adapter is reachable only through the validated route table, never imported by a router or the
readiness module. The benchmark manifest no longer claims `gemini_in_production_path: false`, which
had become untrue. `check_architecture.py` OK; `check_repo_hygiene.py` passed;
`npm run typecheck`, `npm run i18n:check` and eslint on the changed frontend files all pass. The
32 new UI strings are translated into all eight locale bundles.

**Not verified:** any real Gemini or Azure speech. No request was sent, no audio was produced, and
no cost was incurred in this phase. A mocked transport test asserts the voice, model and style that
*would* go on the wire — not that they produce good narration.

### 12.12.8 Remaining before Gemini narrates real learner material

1. `GEMINI_API_KEY` present, and `DEEPTUTOR_GEMINI_TTS_PRODUCTION=1` on the API host.
2. `tts:google_gemini_tts` added to `DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS` when the deployment
   runs in production mode — the egress gate is deny-by-default and was not widened here.
3. A per-job ceiling below USD 5.00 recorded in the learning policy.
4. Google's DPA, retention and residency review; the free-tier content-use terms are *not* the
   paid tier's, and **no private book, learner record or children's data may be sent on either
   tier** until that review is done.
5. A distributive LGPL FFmpeg build before any joined audio ships (this machine's is GPL v3).
6. The 2027-01-01 rate doubling, which doubles both Gemini TTS rates.

Nothing above changes the audio of an already-finished lesson: settings affect the next job.

## Phase 4.12.16 — the route was verified end to end, and a provider-eligibility gate was added

Phase 4.12.15 made the provider a stored, validated configuration but did not prove the
whole chain: a saved route being *read* by the report is not the same as that route being
*narrated*. This phase walked the path with the settings store, the resolver, the narrator
and the adapter, and it found one real defect and one missing gate.

### The defect: a selected model was stored and never sent

`GoogleGeminiTtsProvider.model_version` is a class attribute set to
`gemini-3.8-flash-tts`, and `LessonNarrator` built each request from
`provider.model_version` rather than from the route. So an administrator could select
**Flash-Lite**, save it, see it echoed by `GET /api/settings/narration-routes`, and still
have every request name Flash. The preference was real in the store and absent on the
wire — the worst shape for a configuration bug, because the interface confirmed it.

Fixed by carrying the recorded model on `NarratorBinding`, which is built from the route;
`provider_for_route` additionally applies the route's model to the adapter's settings so
capabilities and pricing describe the same model. The regression test asserts the
`model` field of a mocked request body, and it failed before the fix.

### The missing gate: eligibility for this product's audience

Every gate the routing module knew about — credential present, provider switched on,
budget approved, egress approved — can be satisfied while the provider is still
contractually unusable for the people this product serves.

Google's Gemini API Additional Terms (effective **2026-03-23**) state that the services may
not be used as part of an application directed towards, or likely to be accessed by,
individuals under 18; Google Cloud's Generative AI terms carry a comparable restriction.
SmartBookTutor has a Guardian role beside the learner, so its audience includes under-18
users. No exemption is assumed. Server-side synthesis, pre-generated audio, a paid billing
account, a consent screen and a different Google API surface are all things that *sound*
like they change the answer and none of which is a determination.

`deeptutor/services/narration/eligibility.py` therefore records the policy facts with their
source and effective date, and requires a recorded determination before the route counts as
usable:

| Environment value | Meaning |
| --- | --- |
| *(unset)* | `unresolved` → **blocks**; `reason_key = providerEligibilityUnresolved` |
| `approved:<reference>` | resolved in favour; the reference names the determination |
| `prohibited:<reference>` | resolved against; `providerEligibilityProhibited` |
| `approved`, `1`, `true`, `approved:1` | **unresolved** — a bare flag is not a determination |

The variable is `DEEPTUTOR_GEMINI_TTS_ELIGIBILITY`. It is deliberately **not** a checkbox,
not a field in `NarrationRoutePayload`, and not writable through the settings API: a saved
route never approves a provider, and a test asserts that an `eligibility` key smuggled into
a save request is dropped and the stored file contains no such field. What the code cannot
do is verify a determination; what it can do is refuse to guess, and require the assertion
to name its own evidence so it can be audited.

The gate is enforced in two places: `route_readiness` reports it as its own fact
(`eligible`), and `GoogleGeminiTtsProvider.synthesize` refuses with
`provider_not_eligible` before a socket is opened, so no future caller can reach the
network by skipping the report. It is **not** applied to the pilot switch: a benchmark run
is the owner sending synthetic text from a workstation, not this product serving its
audience, and conflating the two would make an unresolved decision look settled.

### Readiness now answers six questions, in this order

`configured` → `credential_present` → `available` → `eligible` → `approved` → `ready`.
Eligibility is reported **before** the egress approval on purpose: approving egress for a
provider whose terms do not cover this audience would be the wrong first move. The blocked
report also carries `eligibility_requirements` — the ordered list of what an owner must
obtain — because the settings page shows that list instead of a dead toggle.

### One environment map, not two

`narrator_for_route` and `learning_video._lesson_narrator` now accept an `environ` and
forward it to the adapter, so the gates that decide whether a request may be sent are
evaluated against the same map the readiness report was built from. A test sets the
determination in `os.environ` while passing a map without it and asserts the provider is
still refused — which is only true if the gate reads the map its settings came from.

### What was verified, and how

| Check | Result |
| --- | --- |
| Substitute runner (`tests/local_harness.py`, **not** pytest) | **529 passed, 0 failed, 0 skipped**; 24 new test functions, 32 new executed cases |
| `scripts/check_architecture.py` | Architecture boundaries: OK |
| `scripts/check_repo_hygiene.py` | Repository hygiene check passed |
| `npm run typecheck` | exit 0 |
| `npm run i18n:check` | exit 0; no untranslated literal in the narration section |
| `npx eslint` on the two changed frontend files | exit 0 |

Covered by tests: the shipped per-locale mapping; model and voice validation per provider;
a saved route reaching the resolver *and* the narrator; the persisted voice, model and
style appearing in a mocked request body; a job narrating the route its gate approved even
after the store changes; German and English staying on Azure; fail-closed resolution; the
admin API returning 403 to a non-admin on read and write; no credential value in any
payload; the budget clamped at USD 5.00 per job; and the policy-fact block in all eight
locale bundles.

**Not verified:** an authenticated browser walk-through. No backend was running on this
machine and starting one would need a database, credentials and a real admin session, so
the admin journey is covered by deterministic tests against the same endpoints the page
calls — not by a rendered signed-out page, which would prove nothing about authorisation.

### Zero requests, again

No Azure request, no Gemini request, **USD 0.00000 spent**; the destination of every
synthesis assertion is an `httpx.MockTransport` whose canned response deliberately carries
no audio. Nothing in this phase is evidence about how either vendor sounds.

### What an owner must still do before Gemini narrates real lessons

1. Obtain a **written determination** from Google or qualified counsel on whether the
   intended SmartBookTutor audience may be served through the Gemini API.
2. Record it as `DEEPTUTOR_GEMINI_TTS_ELIGIBILITY='approved:<reference>'`.
3. Confirm the **paid-service** terms for EEA, Swiss and UK users, and review the Google
   data-processing addendum, prompt/output retention and residency for educational content.
4. Only then set `DEEPTUTOR_GEMINI_TTS_PRODUCTION=1`, add `tts:google_gemini_tts` to
   `DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS`, and record a per-job ceiling below USD 5.00.

Until step 1 has an answer, the honest status of the Persian route is: **selected,
configured, credentialed, and not eligible** — and the settings page says exactly that.

## Phase 4.12.17 — the eligibility question, verified against the primary sources, and four alternatives assessed

This phase adds no narration capability. It establishes *what the documents actually say*,
so the Persian route's blocked status rests on quotation rather than on recollection, and it
narrows the field of providers worth engineering against.

**Retrieval date for every source below: 2026-10-27.** Documents were read directly, not
summarised from search snippets. Where a page could not be extracted in full, that is said
explicitly rather than papered over.

### The block is confirmed, and it is a prohibition, not a missing form

The [Gemini API Additional Terms of Service](https://ai.google.dev/gemini-api/terms), whose
page states **"Effective March 23, 2026"**, says under *Age Requirements*:

> "You must be 18 years of age or older to use the APIs. You also will not use the Services
> as part of a website, application, or other service (collectively, 'API Clients') that is
> directed towards or is likely to be accessed by individuals under the age of 18."

and under *Use Restrictions*:

> "You may use only Paid Services when making API Clients available to users in the European
> Economic Area, Switzerland, or the United Kingdom."

Three points matter more than the quotations:

1. **No exception or approval route is documented.** The only review-and-approval language on
   that page concerns applications with less restrictive *safety settings*, which is a
   different subject. There is no form, no address, and no described process for "we serve
   under-18 learners".
2. **The rule is about the application, not the request.** It governs an API Client being
   "directed towards or likely to be accessed by" under-18s. Server-side synthesis, storing
   the audio, and delivering it later are all part of that application, so none of them is an
   exemption. A paid account satisfies the EEA clause and does nothing for this one.
3. **Retention differs by tier, and the free tier is not usable for learner content at all.**
   The terms describe Unpaid Services using submitted content to improve Google products with
   possible human review, and say plainly: "Do not submit sensitive, confidential, or personal
   information to the Unpaid Services." Paid Services are not used for product improvement and
   are logged only for a limited period for safety and legal compliance.

The [Google Cloud Service Specific Terms](https://cloud.google.com/terms/service-terms) carry
a comparable *Age Restrictions* clause under **Generative AI Services** — "Customer will not,
and will not allow End Users to, use a Generative AI Service as part of a website, Customer
Application, or other online service that is directed towards or is likely to be accessed by
individuals under the age of 18."

**Verification limit, stated plainly:** the current Cloud page's Generative AI section did not
render in extraction, so that wording is quoted from an [archived copy of the
terms](https://cloud.google.com/terms/service-terms/index-20240715), not from the live
document. The Gemini API wording above *is* from the live page. Any eventual determination
should be sought against the current documents, which is one reason it must come from Google
rather than from this repository.

### Switching Google API surface is not a way around it

Google Cloud Text-to-Speech is a separate product under separate terms, and the Gemini API
terms say explicitly: "these Terms do not govern your direct use of any Google Cloud Platform
service." That is a real difference and it was checked rather than assumed.

It does not help, for two reasons. First, Cloud TTS's [supported-voices
table](https://docs.cloud.google.com/text-to-speech/docs/list-voices-and-types) has **no fa-IR
row at all** — no Standard, WaveNet, Neural2, Chirp 3: HD or Studio Persian voice. Persian
appears only in [Gemini-TTS for Cloud
Text-to-Speech](https://docs.cloud.google.com/text-to-speech/docs/gemini-tts), listed as
**Preview**, which is the same generative technology reached through a different endpoint.
Second, the Cloud Generative AI Services age restriction above would follow that path, and
Preview features carry their own pre-GA terms. Moving the endpoint would change the contract
without changing the answer — exactly the assumption this project refuses to make.

### The four candidates, on two axes

Language support and audience eligibility are separate questions; conflating them is how a
provider gets adopted for the wrong reason. Statuses: `documented_support`,
`requires_written_approval`, `prohibited_under_current_terms`, `unverified`.

| Provider | Persian / fa-IR | Audience eligibility | EEA / data | Lifecycle |
| --- | --- | --- | --- | --- |
| **Azure Speech** (incumbent) | `documented_support` — exactly two voices, `fa-IR-DilaraNeural` (female) and `fa-IR-FaridNeural` (male); no HD, multilingual or generative fa-IR voice | `unverified` — no under-18 restriction was found in the terms reviewed, but no positive determination either | EU region already configured; DPA in place | stable; the two voices are long-standing and unretired |
| **Gemini API TTS** | `documented_support`; the owner listened and preferred it | `prohibited_under_current_terms` for this audience | paid services required for EEA/CH/UK clients | model churn; rates double 2027-01-01 |
| **Google Cloud TTS** (Gemini-TTS path) | `documented_support` only as fa-IR **Preview**; no catalog Persian voice | `unverified`, and the Cloud Generative AI clause points the same way | Cloud terms | Preview; not an escape hatch |
| **OpenAI Speech API** | `documented_support` — Persian is on the supported-languages list, which also says voices are "optimized for English" | `unverified` — no blanket approval for minor-facing apps, but safeguards are required, and processing under-13 personal data requires Zero Data Retention **first**, which itself needs OpenAI approval | DPA with OpenAI Ireland; SCCs/adequacy | **blocking**: `tts-1`, `tts-1-hd` and `gpt-4o-mini-tts` shut down **2027-01-06**, and the recommended replacement `gpt-realtime-2.1-mini` is not supported on `/v1/audio/speech` |
| **ElevenLabs** | `documented_support` — Persian on v4, v4 Turbo and v3; `language_code` is language selection, not an accent control | `requires_written_approval` — apps "directed at individuals under 18 are prohibited unless we have assessed and approved them in writing" | Enterprise: DPA available; EU residency is storage-only, processing may occur elsewhere | v4 under continuous development |

Sources for the above, all official: [Azure language
support](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support)
(the voice table is the authority for the two fa-IR names), [OpenAI TTS
guide](https://developers.openai.com/api/docs/guides/text-to-speech), [OpenAI
deprecations](https://developers.openai.com/api/docs/deprecations), [OpenAI under-18 API
guidance](https://developers.openai.com/api/docs/guides/safety-checks/under-18-api-guidance),
[OpenAI DPA](https://openai.com/policies/data-processing-addendum/), [ElevenLabs
models](https://elevenlabs.io/docs/overview/models), [ElevenLabs Prohibited Use
Policy](https://elevenlabs.io/use-policy), [ElevenLabs
DPA](https://elevenlabs.io/dpa).

Two of these deserve a warning label. **OpenAI is not a candidate for a new build**: the
speech endpoint that supports the natural-language `instructions` parameter is scheduled for
shutdown ten weeks from this report, and its replacement is a different API with different
pricing and a different integration. **ElevenLabs is quality-credible but policy-gated in the
same shape as Gemini** — a written assessment is required, and no public process for
requesting one is described. Neither is a shortcut past the decision this project is waiting
on.

### Recommendation for the next controlled pilot

**Azure, with a custom lexicon for the embedded English technical terms.** It is the only
candidate that is both documented for Persian and usable today without a written approval,
and — more importantly — it targets the defect the owner actually reported. The complaint was
not that Azure cannot pronounce Persian; it was that switching between Persian and English
mid-sentence sounded wrong, and that the segmentation workaround introduced pauses. Azure
supports SSML custom lexicons for pronunciation, which addresses mixed-language terms inside
one synthesis request instead of across several.

That is a hypothesis from documentation, not a result. It needs the same treatment the Gemini
question got: the existing synthetic corpus, one voice, a hard ceiling, and the owner's ears.
It requires no new provider, no new credential, no eligibility determination, and no change to
the saved routing.

**Not recommended:** rebuilding on the OpenAI speech endpoint before its January shutdown, or
adopting ElevenLabs before its written approval exists.

### What the owner must obtain from Google

The determination cannot be produced here. A concise request, ready to send through the Google
Cloud/AI commercial or support channel, is:

> **Subject: Clarification for a K-12 education product using Gemini TTS**
>
> We operate a learning application with two roles: a learner and a guardian. Learners include
> minors under 18. We want to use Gemini TTS to generate narrated lesson audio on our servers,
> which is then delivered to the learner inside our application.
>
> We have read the Age Requirements in the Gemini API Additional Terms (effective 23 March
> 2026), which prohibit use of the Services as part of an API Client directed towards, or
> likely to be accessed by, individuals under 18. We are not seeking an interpretation that
> would let us disregard that clause.
>
> Please tell us: (1) whether this use is permitted at all; (2) if it is, what contractual
> instrument or written approval is required, and from which team; (3) whether generating the
> audio server-side in advance, rather than at the learner's request, changes the analysis;
> and (4) which data-processing terms, retention period and processing locations would apply
> to the lesson text and generated audio for EEA and UK users.
>
> We are happy to complete any review or assessment process you require.

Until an answer exists in writing, the honest state of the Persian route is unchanged:
selected, configured, credentialed, and ineligible.

### Verification in this phase

No routing, readiness or adapter behaviour was changed; the gate was re-read and re-tested
rather than rewritten. Three tests were added, and they assert the transport is *counted*
rather than merely expecting an exception:

| Test | What it pins |
| --- | --- |
| `test_an_unresolved_determination_sends_nothing_at_all` | no determination means zero requests reach the transport |
| `test_a_prohibited_determination_sends_nothing_at_all` | a negative determination is as hard a stop as an absent one |
| `test_a_prohibited_determination_is_not_reported_as_unresolved` | "nobody decided" and "somebody decided no" get different reason codes |

Substitute runner (`tests/local_harness.py`, **not** pytest): **532 passed, 0 failed, 0
skipped**. Architecture and hygiene checks clean; `npm run typecheck` and
`npm run i18n:check` exit 0. No Azure request, no Gemini request, no OpenAI or ElevenLabs
request, **USD 0.00000 spent**. `DEEPTUTOR_GEMINI_TTS_ELIGIBILITY` was not set, and
`tts:google_gemini_tts` was not added to the egress allowlist.


## Phase 4.12.18 — the audience became a server rule, and the voice decision stayed a voice decision



This phase implements the adult-only product scope. It deliberately changes **no narration

configuration**: `fa-IR` → `google_gemini_tts` / `gemini-3.8-flash-tts` / `Charon` with the

tested Persian style guidance, `de-AT` → `azure_speech` / `de-AT-IngridNeural`, `en-US` and

its supported aliases → `azure_speech` / `en-US-JennyNeural`. The saved routing document is

untouched and Azure's adapter, pricing, pilot gate and tests are untouched.



### The declaration



`DEEPTUTOR_PRODUCT_AUDIENCE=adults_only` is the whole configuration. It is read from the

process environment by `deeptutor/multi_user/audience.py`, which is a pure module — no

filesystem, no FastAPI — so both the account layer and the narration layer can consult it

without importing each other's machinery.



| Value | Resolved mode | Effect |

| --- | --- | --- |

| `adults_only`, `adults-only`, `adults only`, `adult_only`, `18+` | `adults_only` | age declaration required; child-oriented features unavailable |

| anything else, including `true`, `1`, `yes`, `18`, a typo, or unset | `unresolved` | nothing is claimed and nothing is granted; the audience is treated as possibly including minors |



Unresolved is not a soft adult-only mode. It is "nobody said", which is why it *cannot* clear

the provider restriction, and why it does not switch the guardian features off either — a

deployment that declares nothing keeps behaving as it did before this phase.



### The acceptance record



`data/system/audience_acceptance.json`, behind the same atomic write and lock as the guardian

and grant files:



```json

{"accounts": {"u_…": {"user_id": "u_…", "username": "…",

  "policy_version": "2026-10-adults-only", "min_age": 18,

  "method": "self_attestation", "accepted_at": "…"}}}

```



No date of birth, no document, no biometric, nothing that would outlive the purpose. The

declaration text lives in `audience.AGE_DECLARATION` — on the server, not in a component — so

the words accepted and the words recorded cannot diverge, and the interface renders the

served text verbatim. A record whose version no longer matches is stale and does not count.



### The gate



`require_auth` refuses before installing a user context or a workspace, so a refused request

never runs part of the application on the way to its 403. The exempt set is four paths:

status, logout, read the audience, accept it. `ws_require_auth` closes with code `4007` for the

same reason, and `ws_session_valid` re-checks on every inbound message — a socket that

outlives an acceptance that is later withdrawn stops working without a reconnect.



The client adds an interstitial (`web/components/auth/AudienceGate.tsx`) mounted above every

route group. It is presentation: delete it and the server still refuses.



*Single-user local mode:* with accounts disabled there is no account to ask, and

`POST /api/audience/acknowledge` answers `400 audienceRequiresAccounts`. That is not a bypass

in production, where identity is required outright and an identity-less request is rejected

whether or not accounts are configured.



### Child-oriented surface



Provisioning `preset: "learner"` is refused at the endpoint (`409 childAccountUnavailable`)

and again at the store, because an adult-only release that still mints child accounts has the

boundary in its policy and not in its behaviour. Guardian flows refuse with

`403 guardianUnavailableAdultsOnly`; `guardians.GuardianUnavailable` is raised by

`authorize_guardian`, `request_guardian_link` and `accept_guardian_link`, and

`guardian_can_access` returns `False` for every pair while the mode is active. Revocation and

withdrawal stay permitted so an adult can always end a link. Records are preserved: the state

is dormant, not deleted, and revives without a migration if a wider scope is approved later.



### What this does *not* do to narration



`deeptutor/services/narration/eligibility.py` previously asserted `PRODUCT_AUDIENCE_INCLUDES_MINORS

= True` as a fact about the product. It now reads `audience_facts()`, which reports the

deployment's mode:



* unresolved → `audience_includes_minors: true`, restriction assumed to apply;

* adult-only → `audience_includes_minors: false`, restriction possibly displaced — and still

  **not eligible**, because displacing it is Google's answer to give.



`outstanding_requirements()` rewording follows the mode: in an adult-only deployment the

request to Google asks whether that boundary falls outside the clause and what evidence it

requires, instead of describing an audience that includes minors. The readiness `media` stage

now also carries an `audience` block, kept outside `approved`/`ready` so a route can never

look approved because of it.



Unchanged and verified: `DEEPTUTOR_GEMINI_TTS_ELIGIBILITY` unset,

`DEEPTUTOR_GEMINI_TTS_PRODUCTION` unset, `tts:google_gemini_tts` absent from

`DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS`, and the production job ceiling at USD 5.00 with the

0.10 / 0.25 benchmark ceilings untouched.



### Verification, exactly



`python tests/local_harness.py` — **substitute runner, not pytest** (no pytest is installed

here, and this phase did not install one): **567 passed, 0 failed, 0 skipped**, up from 532.

The 35 new assertions are `tests/multi_user/test_audience.py` (33 cases, including

parametrized parsing and WS checks) and two in `test_narration_eligibility.py` (an adult-only

declaration clears nothing; an adult-only deployment still sends zero requests, counted at a

`MockTransport`).



Also run: `scripts/check_architecture.py` (OK), `scripts/check_repo_hygiene.py` (OK),

`npm run typecheck` (exit 0), `npm run i18n:check` (parity OK, audit clean). Eight locale

bundles carry the new copy, and two sentences that claimed this product's users include people

under 18 were replaced.



*Not run, and why:* the harness is not pytest, so pytest-only features (fixtures resolved from

a module other than conftest — which this harness now also collects — plugin behaviour, xdist

ordering) are not exercised. No authenticated browser session was created; the admin journey

was verified through the same endpoints the pages call, not through a signed-in browser.

### 4.12.19 — the audience block reaches the interface, and nothing about narration moved

The narration routing table is unchanged and was re-read from a live isolated deployment
rather than from configuration files: `fa-IR` → `google_gemini_tts` / `gemini-3.8-flash-tts` /
`Charon` (with the tested Persian style guidance), `de-AT` → `azure_speech` /
`de-AT-IngridNeural`, `en` and `en-US` → `azure_speech` / `en-US-JennyNeural`. Azure's adapter,
pricing, tests and readiness logic are untouched.

The one addition is presentational: the media readiness block already carried the deployment's
audience, and it now also carries `declaration_key` so the interface can render the
declaration in the reader's language. The `audience` block still sits outside
`approved`/`ready`, so a route cannot look approved because of it.

Read back from that deployment while signed in:

| Field | Value |
| --- | --- |
| `provider` / `model` / `selected_voice` | `google_gemini_tts` / `gemini-3.8-flash-tts` / `Charon` |
| `credential_present` | `false` (no key was placed in the isolated environment) |
| `provider_eligible` | `false` |
| `eligibility.status` / `determined` | `unresolved` / `false` |
| `reason_key` | `credentialMissing` — the first missing link, not a substitute for the others |
| `eligibility_requirements` | a written determination on whether an adult-only deployment falls outside the under-18 clause |

Declaring the audience moved the eligibility decision by zero steps, which is the property
this phase had to preserve while making the deployment genuinely adult-only.

Gates confirmed unset in this phase: `DEEPTUTOR_GEMINI_TTS_ELIGIBILITY`,
`DEEPTUTOR_GEMINI_TTS_PRODUCTION`, `DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS`. No paid request
was made, no provider was contacted, and the production job ceiling remains USD 5.00 with the
0.10 / 0.25 benchmark ceilings untouched.


### 4.12.20 — the gates were re-checked after an authentication change, and nothing about narration moved

This phase changed the authentication surface: `GET /api/settings/ui` now installs the caller's
identity when a request carries a usable session (`optional_auth` in `routers/auth.py`). Auth
code sits directly beside the narration gate, so the provider controls were re-read rather than
assumed.

**Routing, read back from the isolated deployments:** `fa-IR` → `google_gemini_tts` /
`gemini-3.8-flash-tts` / `Charon`, `de-AT` → `azure_speech` / `neural` / `de-AT-IngridNeural`,
`en` and `en-US` → `azure_speech` / `neural` / `en-US-JennyNeural`. Azure's adapter, pricing,
tests and readiness logic are untouched, and the rejected segmented Azure narration path is
still not the default for anything.

**Eligibility, resolved through the runtime rather than through a document, with
`DEEPTUTOR_PRODUCT_AUDIENCE=adults_only` set:**

| Provider | `status` | `eligible` | `reason_key` |
| --- | --- | --- | --- |
| `google_gemini_tts` | `unresolved` | `false` | `providerEligibilityUnresolved` |
| `azure_speech` | `notRequired` | `true` | — (no audience restriction recorded) |

`audience_facts()` reports `audience_mode: adults_only`, `audience_includes_minors: false`, and
the standing caveat that "whether that removes the provider's under-18 restriction is a question
for the provider, not for this code". Making the product adult-only therefore moved the Gemini
decision by zero steps, which is exactly what this phase had to preserve.

**Gates confirmed closed:** `DEEPTUTOR_GEMINI_TTS_ELIGIBILITY` unset,
`DEEPTUTOR_GEMINI_TTS_PRODUCTION` unset, `DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS` unset and
`approved_providers()` resolving to an empty set, so `tts:google_gemini_tts` is not on the
production egress allowlist. No provider was contacted, no speech was generated, and the
USD 5.00 production ceiling with the 0.10 / 0.25 benchmark ceilings is untouched.

The outstanding requirement is unchanged and is still a business document, not a code change: a
written determination of whether an adult-only deployment falls outside the under-18 clause,
plus the EEA/Swiss/UK paid-service and data-processing review.
