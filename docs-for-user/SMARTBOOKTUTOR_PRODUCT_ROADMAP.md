# SmartBookTutor Product Roadmap (Planned)

All phases below are planned, not implemented, unless noted.

## Phase 4.7 — Production deployment and operations — **partially implemented in Phase 4.7 groundwork**
Implemented so far (verified): production security startup validation exists (Phase 4.3);
`/health/ready` dependency semantics (required-database and schema-migration status,
secret-free codes); non-destructive backup/verify/restore tooling for the data tree;
engine-pool disposal at shutdown; `docs-for-user/PRODUCTION_OPERATIONS_AND_RECOVERY.md`
runbook. Still planned: reproducible locked builds (no lockfile yet), secret-management
infrastructure, tested RPO/RTO, reverse-proxy TLS boundary documentation sign-off,
a full staging-deployment rehearsal, and a monitoring/metrics extension (no external
SaaS without owner approval).

## Phase 4.8 — Product identity and multilingual UX — **partially implemented (4.8 + 4.8.1)**
Implemented so far (verified): centralized customer-visible identity in
`web/lib/productIdentity.ts` (used by the tab title, meta description and the
login/register wordmark, with attribution kept); locales `fa-IR`, `de-AT`, `en`
(with the previously shipped `zh`/`fr`/`de`/`uk`/`pl` retained) and backend
acceptance of `fa-IR`/`de-AT` so the preference persists; a persistent, labelled
interface-language selector in Settings; interface language kept independent from
model output language, including a new Persian answer language (`fa`); Persian
RTL (`lang`/`dir` before first paint, local-only Persian font fallback, LTR
isolation for technical values, opt-in icon mirroring); region-qualified `Intl`
formatting (Solar Hijri dates for `fa-IR`, `Jänner` for `de-AT`); per-locale
translation validation with coverage floors.

Phase 4.8.1 completed the four highest-traffic workspaces: chat (483/490 keys,
98.6%), immersive reading (276/277, 99.6%), learning (396/396) and courses/quiz
(165/165), plus 128 physical-utility → logical-utility conversions in 55 files.
Persian now carries 1,449 of the 3,932 UI-referenced keys (36.9%).

Still planned: Persian for settings details, knowledge bases, space, partners,
memory, notebooks, co-writer, research and admin (63% of referenced keys); the
leftover physical-direction utilities outside the four finished workspaces; a
Persian quiz-judge prompt; browser/Playwright RTL verification (blocked here: no
`node_modules`); and trademark clearance. `de-AT` is Austrian-behaviour, not a
separate dialect translation (one genuine term plus Austrian date formats).
Status, measured coverage and known gaps:
`docs-for-user/PRODUCT_IDENTITY_AND_LOCALIZATION.md`.

## Phase 4.9 — Commercial account, license and subscription management — **partially implemented in Phase 4.9**
Implemented so far (verified): a customer plan catalog (`/plans`), a customer
subscription page (`/subscription`), and an administrator entitlement console
(`/admin/subscriptions`) that grant, extend, cancel and revoke plans with a
required written reason; a per-account entitlement model with an explicit
lifecycle (pending, active, expired, cancelled, revoked, renewed) stored beside
the account record and keyed by the immutable account id; a server-side feature
gate that fails closed; and an audit trail (`commerce.entitlement.*`) readable
from the admin console. Purchasing is **closed and honest**: checkout answers
`503` with the missing decision, no payment provider or SDK was added, and an
unverified webhook cannot grant access. Status and remaining decisions:
`docs-for-user/SUBSCRIPTIONS_AND_ENTITLEMENTS.md`.
Still planned: an owner-approved payment provider with hosted checkout, approved
plans/prices/currencies/billing intervals, cancellation/refund/tax and
customer-facing legal terms, billing history and invoices, and enabling the
entitlement gate on real features once a plan exists. No subscription was sold,
no invoice exists, and no capability is gated behind a payment today.

## Phase 4.10 — Parent and guardian learning dashboard — **partially implemented in Phase 4.10**
Implemented so far (verified): a consent-based guardian relationship (the learner
accepts a one-time code before any access exists, and can revoke at any time),
learners see who has access, a dashboard reporting real progress counts without
chat transcripts, journal notes or uploaded documents, a feedback channel that
cannot alter scores, and an audit trail for guardian actions. Still planned:
guardian identity verification, consent rules for young learners, guardian-set
goals and restrictive controls (all owner decisions). **Updated in 4.12.8:** the
page is typechecked, production-built and rendered in a real browser; a guardian
can now see and withdraw an outstanding invitation, and an unreadable note inbox
no longer hides a progress report that loaded. Details:
`docs-for-user/PARENT_GUARDIAN_DASHBOARD.md`.

## Phase 4.11 — Adaptive learning and feedback — **partially implemented in Phase 4.11**
Implemented so far (verified): a deterministic, versioned rules engine
(`adaptive.v1`) that recommends review, practice, lesson revisit, the next
objective or an outline, from the existing mastery gate, spaced-repetition queue,
graded attempts and teaching records; a documented reason on every
recommendation; an explicit insufficient-evidence state instead of invented
scores; one active recommendation per learner with a 48h dismissal cooldown, a
7-day expiry and measured outcomes; a learner page (`/adaptive`) and API scoped to
the authenticated account with no administrator bypass; and an optional,
validated guardian practice request that only reorders paths while an active
relationship exists. Verified in a running app: typecheck, production build, the
full node-test suite, and `/adaptive` rendered in English and `fa-IR` with its
Start and Set-aside flows exercised (see the fixes recorded in
`docs-for-user/ADAPTIVE_LEARNING.md` §9). Still planned: any difficulty
adaptation (no supported control exists), reading and session-time signals
(deliberately excluded), and threshold tuning, which is a product decision. Details: `docs-for-user/ADAPTIVE_LEARNING.md`.

## Phase 4.12 — Personalized educational video — **partially implemented in Phase 4.12**
Implemented so far (verified): a source-grounded script and storyboard composed
deterministically from the learner's own readable material, with each scene
quoting the passage that supports it, instruction-shaped passages and personal
contact details removed and counted, and an explicit "no supporting passage"
state instead of invented narration; personalization reusing the Phase 4.11
engine and its four evidence sources, with a labelled generic fallback and no
learner names in narration; an explicit review step (approve/reject with
reviewer identity, timestamp and plan fingerprint) that cannot bypass a rights
decision; provenance revalidation before approval and generation, so a detached
source or changed quotation blocks with `source_unavailable`/`source_changed`
instead of generating from stale text; rights as three states with basis codes;
per-job scene, narration, duration and account ceilings; a budget and pricing
gate that blocks a paid request before it is sent; a durable per-account job
store with a documented transition whitelist, idempotent submission,
cancellation and cleanup, and artifact size/SHA-256 re-derived from the actual
file before `ready`; eleven authorized HTTP operations behind the session with
cross-account 404s; and a learner page at `/learning-video` with the script,
evidence, review form, localized blockers/reasons, history and hash-checked
playback. **Updated in 4.12.2:** a media runner now exists and publishes a real
validated artifact for one grounded scene through an asynchronous text-to-video
provider (job state `running → assembling → ready`, artifact marked
`clip_only`), with the price read from the provider's live per-second SKU before
anything is submitted. A 2-second clip was generated, charged at USD 0.04 and
played back in a real browser. **Still blocked:** no approved TTS or image
provider exists, `ffmpeg`/`ffprobe` are not installed, and no runner yet feeds
per-scene stills and narration into `assemble()` — so a narrated multi-scene
lesson still cannot be produced, and the interface names the missing stage
instead of pretending. The page is build-verified and now browser-verified in
`fa-IR`. Details: `docs-for-user/PERSONALIZED_VIDEO_GENERATION.md`.

## Phase 4.12.8 — Guardian and adaptive closure — **implemented and verified in Phase 4.12.8**
Closed the user-facing gaps in the two routes that carried the longest-standing
"written but unverified" note. Both already had complete HTTP layers; the work was
in the pages and in proving them.

**Guardian, three real gaps closed.**

1. **An outstanding invitation could not be withdrawn.** The guardian list
   endpoint already returned open requests and `DELETE /guardian-links/{id}`
   already supported withdrawing one, but the page discarded the `pending` array —
   so a guardian who mistyped an account id, or who reached the server's limit of
   five open requests, had no recovery path in the UI at all. Open requests are now
   listed with their expiry and the permissions asked for, and can be withdrawn
   after a confirmation; only an unanswered record offers the action, because the
   server refuses the rest.
2. **One failing source erased the other.** Progress and the note outbox were read
   with `Promise.all`, so an unreadable inbox blanked a progress report that had
   loaded and the page then said "nothing recorded" about a learner whose state was
   merely unknown. They are settled separately; a failed inbox says so instead of
   rendering an empty list.
3. **The viewer half was inferred rather than asked for.** A learner was recognised
   by "a learning policy loaded", which sent a learner whose policy was unavailable
   to the guardian view — past the consent screen they came to use. The server's
   `preset` now decides, with the policy only as a fallback for an older payload.

All three decisions are pure functions in `web/lib/guardian-display.ts`, covered by
node tests and by a rendered component test that drives the real page against a
mocked API.

**Adaptive, audited rather than rebuilt.** Every one of the engine's twelve reason
keys has copy in `web/lib/adaptive-display.ts`, every reason ships the parameters
its sentence interpolates, the evidence rows match the fields the store persists,
and recommendation navigation resolves to a real mastery conversation in the named
mode. No defect was found, so nothing was changed.

**Verified in this phase** (`pytest` is still absent; the Python suites ran under
`tests/local_harness.py`, which is a substitute, not pytest):

| Check | Result |
| --- | --- |
| `npm run contracts:check` / `architecture:check` | exit 0 / no violations (934 modules) |
| `npm run typecheck` | 0 errors |
| `npm run test:node` | 1,402 passed, 0 failed (was 1,399; +3 new) |
| `npm run test:unit` | 790 passed across 170 files (was 787/169; +3 new) |
| `npm run lint` | 0 errors, 50 pre-existing warnings |
| `npm run i18n:check` | parity OK; en/zh/de cover all 4,237 used keys |
| `npm run build` / `perf:check` | passes; every route budget OK |
| Python: guardian, guardians, adaptive, locale suites | 91 passed, 0 failed |
| Browser render of `/guardian` and `/adaptive` | production build, no client exception; API error states rendered as intended (no backend was running) |

**Still open.** Guardian identity verification, consent for young learners, and
guardian-set goals or restrictions remain owner decisions; the authenticated
learner and guardian flows with real data were exercised in a rendered component
test and by the HTTP suite, not in a live signed-in browser; and `fr` carries no
guardian translations at all, so that page falls back to English there.

**Azure Speech is still blocked, at zero cost:** none of the five settings was
present in this environment, so no pilot request was made and no narrated video
exists. The Phase 4.12.7 verdict is unchanged.

## Phase 4.12.9 — Guardian–learner linking, end to end — **implemented and verified in Phase 4.12.9**
The contract was already complete on the server: a guardian calls
`POST /guardian-links` with the learner's account id, receives a one-time code
shown exactly once, and only the learner's own authenticated
`POST /guardian-links/{id}/accept` with that code creates an active relationship.
Phase 4.12.8 closed with one question left open — whether a learner can find the
thing they are asked for. They could not. The account id was already in
`GET /api/auth/status`, but the only place the UI used it was as an avatar seed:
the guardian form said "ask the learner for their account id" and no page in the
product displayed it. The flow was therefore uncompletable for a real pair of
accounts.

**Fixed.** The learner half of `/guardian` now shows that account id with a copy
button and copy that states what sharing it does and does not do: it lets someone
send a request, nothing becomes visible until the learner enters their code, and
access can be ended at any time. The value comes from the authenticated session's
`user_id` (`u_` plus 32 hex characters, opaque and not personal data), so no new
endpoint, lookup or enumeration surface was added.

**Second gap, found while driving it.** Every 4xx rendered the same "The request
could not be completed." — including a mistyped invitation code, which is the most
likely failure in the flow, the server's five-attempt limit, an id that is not a
learner account, and the already-authorized case. The server's reason is
English-only, so it is mapped, not passed through:
`guardianErrorMessageKey({status, action})` in `web/lib/guardian-display.ts` names
each case in the interface language. A 400 on `accept` is a wrong code and says so;
a 400 on `link` is an account that cannot be a learner.

**Verified end to end in a browser, against a real backend.** The backend ran on an
isolated `DEEPTUTOR_HOME` (its own `data/` tree, auth enabled, no model client), so
no synthetic account ever touched the deployment's own user store, and no
`pg_hba.conf` or database authentication was involved. Two synthetic accounts and
one admin were created through the real API, and the journey was driven in Chromium:

| Step | Observed |
| --- | --- |
| Learner signs in, opens `/guardian` | consent half; account id and `Copy` shown; copying flipped the label to `Copied` |
| Guardian (separate session) requests that id | `201`, code displayed once, request listed as waiting for the learner with its expiry |
| Guardian before consent | no learner card, no progress — the panel stayed empty |
| Learner enters a wrong code | specific "code is not correct" message, request still open |
| Learner enters the code | `Access confirmed.`; guardian under "People with access" with its scope and an `End access` control |
| Guardian reloads | learner listed, "Linked since", scope, and an honest "No learning activity has been recorded" for a fresh account |
| Guardian sends a note | `201`; learner inbox showed the note with `1 new`; `Mark as read` became `Acknowledged` |
| Guardian requests a non-learner id | "That account cannot be linked as a learner." |
| Learner ends access | guardian reload showed no learner and no note; the learner kept the note |

**Localization.** Six new keys in all seven maintained catalogs. Rendered and
inspected in English, `fa-IR` (RTL, every new string translated, no English left in
the panel) and `de-AT`. Two of my own defects were caught by the suite rather than
shipped: the localized heading had been written as the catalog *key* in the six
non-English files, so it could never resolve, and the German copy addressed the
reader formally when the catalog is informal throughout —
`german-locale-quality.test.ts` failed on `Prüfen Sie` and now passes with `Prüfe`.

**Verified in this phase** (`pytest` is still absent; the Python suites ran under
`tests/local_harness.py`, a substitute rather than pytest):

| Check | Result |
| --- | --- |
| `npm run contracts:check` / `architecture:check` | exit 0 / no violations (934 modules) |
| `npm run typecheck` | 0 errors |
| `npm run test:node` | 1,403 passed, 0 failed |
| `npm run test:unit` | 793 passed across 170 files |
| `npm run lint` | 0 errors, 50 pre-existing warnings |
| `npm run i18n:check` | parity OK (de 95.9%, de-AT 95.8% vs a 95.0% floor, fa-IR 59.2%, pl 97.8%, uk 98.4%, zh 98.7%) |
| `npm run build` / `perf:check` | passes; every route budget OK |
| Python: guardian, guardians, adaptive | 41 passed, 0 failed |
| Python: Persian/Austrian and German locale suites | 50 passed, 0 failed |

**Still open.** Guardian identity verification, consent rules for young learners, and
guardian-set goals or restrictions remain the same owner decisions as Phase 4.10 —
possession of a code proves contact, not guardianship, and the product does not claim
otherwise. `fr` still carries no guardian translations, so that page falls back to
English there. The browser journey used an isolated data tree on this machine, not a
deployment; no screenshot was captured, so the visual record is the DOM inspection
above rather than an image. The copy was verified with the tested but not
re-rendered informal German wording.

**Azure Speech is still blocked, at zero cost:** none of the five settings is present
in this environment, so no pilot request was made and no narrated video exists. The
Phase 4.12.7 verdict is unchanged.

## Phase 4.12.10 — Azure Speech pilot re-run to the credential — **blocked at configuration, verified up to it**
The pilot was not executed, and the reason is a single fact: none of the five required
settings exists in the process that ran this phase. Presence was checked and nothing
else — no value was read, printed or truncated. A key exported in the owner's separate
PowerShell window is a different process environment, so this is not evidence that
their setup failed, and no request was made from an unconfigured process. **Spend:
zero; the USD 0.10 ceiling is untouched; no voice was evaluated.**

Everything that could be established without a credential was established, and two of
the results were not what earlier phases recorded:

| Check | Observed |
| --- | --- |
| `--estimate-only`, recomputed | 3 groups / 1,806 characters / **USD 0.0271** at $15 per 1M (2026-10-26) — 27% of the ceiling |
| `--check-voices` | refused: `checked: false`, `reason: not_configured`, exit 2, **no HTTP request** |
| Synthesis path | listed all four missing settings, then "No request was made and nothing was charged." |
| Media readiness, as found | script ready, visuals ready, **assembly blocked `gplBuild`**, narration blocked `providerNotConfigured` |
| Media readiness with `DEEPTUTOR_FFMPEG_DIR` set to the documented LGPL build | assembly **ready** (LGPL v3, VP9 + Opus in WebM, `codec_blocked` empty); narration is then the **only** blocker |

So the media toolchain is not the obstacle it was recorded as: `ffmpeg`/`ffprobe` are
installed, but the build on `PATH` is GPL v3 and correctly refused, and the LGPL v3
build already on the machine satisfies the codec gate once it is selected. The pipeline
that turns genuine Azure audio into a validated video — per-scene synthesis → local
stills → `assemble()` → artifact validation, driven by `learning_video.py` — is wired,
not aspirational. Nothing was faked to show it: no tone, no silence, no storyboard
labelled as a video, and no paid video job.

**Configuration boundary, recorded as a rule.** The resource key is an environment
secret only: absent from `model_catalog.json`, from every settings JSON, from the
database, and from any administrative form. A new test in
`tests/services/test_narration_azure.py` pins that by asserting the adapter references
no settings loader, `model_catalog`, `sqlite3` or `psycopg`, and ignores a key supplied
under any other variable name. For a deployment the documented target is Azure Key
Vault with Entra ID and a Managed Identity, so the process holds no standing secret;
that is a decision, not an implementation, and the non-secret operational settings stay
in the environment.

**Human review stays pending by construction.** No sample exists, so no voice was heard
and `DEEPTUTOR_AZURE_SPEECH_VOICE` remains unset. The exact three commands to finish
the pilot from the owner's configured PowerShell session are in
`docs-for-user/PERSONALIZED_VIDEO_GENERATION.md` §12.7.

**Verified in this phase** (`pytest` absent; `tests/local_harness.py` is a substitute):
full substitute suite **326 passed, 0 failed** (25 in the Azure adapter, one of them
new); guardian and adaptive regression **41 passed, 0 failed**; and every frontend gate
re-run — `contracts:check` and `architecture:check` exit 0 (934 modules),
`typecheck` 0 errors, `test:node` 1,403 passed, `test:unit` 793 passed across 170 files,
`lint` 0 errors (50 pre-existing warnings), `i18n:check` parity OK, `build` passes,
`perf:check` 9/9 route budgets OK.

**Verdict: blocked for the live pilot, complete for everything it gates on.** Next
owner action is the three commands in their configured session; after listening, the
recorded voice unlocks the narrated-lesson stage.

## Phase 4.12.11 — pilot re-gated, still stopped at the credential — **no synthesis, no spend**
The pilot was not run, for the same single reason as 4.12.10 and with the same result:
all five settings were checked for presence and all five are absent from the process
that ran this phase. Nothing was read, printed, hashed or truncated; no request was
made from an unconfigured environment; no value was searched for in files or logs.
**Spend: zero. The USD 0.10 ceiling is unspent.**

What this phase added is a re-derivation of every gate rather than a repetition of the
last report, and one result that had not been checked before — that the *printed plan*
and the *priced estimate* are computed by different code paths and might disagree:

| Invocation | Plan | Priced as | Consistent |
| --- | --- | --- | --- |
| default | 3 groups / 1,806 chars (fa-IR 1,430 + de-AT 208 + en-US 168) | 1,806 chars → **$0.0271** | yes |
| `--no-locale-samples` | 1 group / 1,430 chars | 1,430 chars → $0.0215 | yes |
| two Persian voices | 4 groups / 3,236 chars | 3,236 chars → $0.0485 | yes |

So the budget gate prices exactly what the runner would send, in every configuration —
including the one that drops the German and English samples. `--check-voices` again
refused before touching the network: `checked: false`, `reason: not_configured`, exit 2,
**no HTTP request**. At $15 per 1M characters (price verified 2026-10-26) the planned
run is 26 requests against a 27%-of-ceiling estimate.

**The owner's single paid run is not the first execution of that code.** The runner's
comparison page, manifest arithmetic, budget clamping, provenance labelling and Persian
RTL rendering are already covered by the existing tests — 106 cases pass across the
seven narration and media modules in this phase. That is the point of doing them now:
the failure mode worth avoiding is spending the only approved run and discovering the
index page or the manifest is wrong.

**Not done, deliberately.** No audio was synthesised, so no comparison artifact was
written and none was faked; no tone or silence file stands in for speech; no voice was
recorded and `DEEPTUTOR_AZURE_SPEECH_VOICE` remains unset; no video job was submitted;
no dependency or binary was installed. Voice quality remains `pending_owner_listening`.

**Verdict: blocked for the live pilot at the credential, complete for everything that
credential gates on.** The three commands to finish it from the owner's configured
PowerShell session are in `docs-for-user/PERSONALIZED_VIDEO_GENERATION.md` §12.7.

## Phase 4.12.12 — mixed-language Persian TTS benchmark — **implemented and tested; zero requests, because no credential is in this process**
Azure and Google were both checked for presence and neither is present in the process
that ran this phase, so **no request was made, no audio exists and nothing was spent.**
That is the same boundary as 4.12.10 and 4.12.11 and it is reported the same way, but it
is not the notable result of this phase. The notable result is that the *comparison*
the owner asked for now exists as code, with its corpus, its segmentation rule, its
two hard budgets and its listening index all tested — and that two of its gates turned
out to disagree with their own documentation until they were run.

The owner's two reported weaknesses were addressed as two separate questions: the
Persian accent (asked for in the prompt, verifiable only by ear) and Latin-script
English terms inside Persian grammar (solvable structurally, by splitting the sentence
and speaking each span in its own language).

| Variant | What it is | Ceiling | Estimated |
| --- | --- | --- | --- |
| `azure-raw` | `fa-IR-DilaraNeural`, text unchanged — today's production voice | $0.10 (shared) | $0.005580 |
| `azure-segmented` | Persian spans in the Persian voice, English spans in `en-US-JennyNeural`, joined with a 0.25 s pause | $0.10 (shared) | $0.005340 |
| `gemini-3.8-flash-tts` | Gemini 3.8 Flash TTS, sentence whole | $0.25 (own) | $0.042515 |
| `gemini-3.8-flash-lite-tts` | Gemini 3.8 Flash-Lite TTS, sentence whole | $0.25 (own) | $0.028565 |

Five synthetic cases, 372 characters whole-sentence and 21 spans (A 3 · B 1 · C 7 ·
D 5 · E 5); case B is a Persian-only control that must **not** split, so a difference in
its audio can only be the provider or the model. Full plan: $0.010920 under the Azure
ceiling and $0.071080 under the Google ceiling — two separate budgets that cannot borrow
from each other.

**The API surface was verified rather than assumed.** Both `gemini-3.8-flash-tts` and
`gemini-3.8-flash-lite-tts` are current on the Gemini API, served by
`POST /v1beta/interactions` with `x-goog-api-key`; a unary request returns a complete WAV
(`audio/wav`, 24 kHz mono 16-bit PCM) with the audio base64-encoded in `steps[].content[].data`.
This is a **different product and different API surface from Google Cloud Text-to-Speech**
(`texttospeech.googleapis.com`), which is not where these model IDs live. Prices were read
from Google's own pricing page on 2026-10-27: $0.50 per 1M input tokens and $9.00 (Flash)
or $6.00 (Flash-Lite) per 1M audio tokens at 25 audio tokens per second, both doubling on
2027-01-01, and the **free tier's published terms say content is used to improve Google's
products while the paid tier's say it is not.** Synthetic text is therefore the only kind
this experiment may send, on either tier.

**Two defects were found by running the gates rather than trusting them.** The Gemini
pre-request cost estimate was counting the style instruction towards the *spoken* duration,
inflating the projected bill by more than double; the instruction is consumed but not
spoken, and only the transcript may drive the audio-token estimate. And an explicit
`--output-dir` that did not exist yet crashed the run after the fact. Both are fixed, and
both are covered by tests.

**The segmented join is real and its licence gate is not a formality.** This machine's
`ffmpeg` is a **GPL v3 build** (`gyan.dev full_build`, `--enable-gpl`), so the join refuses
it by default, exactly as video encoding does; `--local-rehearsal` allows it for a private,
never-distributed listening artifact and records `ffmpeg_redistributable: false` in the
manifest. The join itself was executed against FFmpeg-generated clips and the result was
accepted by `ffprobe`, so the command is real rather than plausible.

**Verified in this phase** (`pytest` absent; `tests/local_harness.py` is a substitute):
full substitute suite **439 passed, 0 failed, 0 skipped**, of which **113 are new** —
28 mixed-language corpus and segmentation, 37 Gemini adapter, 21 media audio join,
27 benchmark runner. Frontend structural gates re-run: `contracts:check` exit 0 and
`architecture:check` exit 0 (934 modules, 2,955 dependencies — unchanged, because this
phase adds no frontend surface). `pytest` could not be run and no dependency was installed
to change that.

**Not done, deliberately.** No audio was synthesised, so the per-clip artifact index has
no generated rows and no scorecard was filled in; no tone, silence or stand-in was written
in place of speech; nothing was published, committed or deployed; `develop/` untouched; no
dependency or binary installed.

**Verdict: implemented and tested, blocked for the live comparison at the credential.**
On the evidence available there is **no basis to prefer Google over Azure or the segmented
variant over the raw one**, and this phase recommends neither: the Azure mapping stays the
default, and the choice waits on the owner listening. See
`docs-for-user/PERSONALIZED_VIDEO_GENERATION.md` §12.9 for the surface, the corpus, the
prices, the limits and the exact commands.

## Phase 4.12.13 — the benchmark ran: Azure A/B real, Gemini never started — **half-finished by configuration, not by capability**
The owner ran the benchmark on 2026-10-27 and the artifacts are real. **Azure produced all
ten clips** (5 raw + 5 segmented) in 17 seconds across **26 provider calls** with **0
failures**; **Gemini produced nothing**, and the reason is one unset variable rather than a
missing key: `GEMINI_API_KEY` **was** present, but `DEEPTUTOR_GEMINI_TTS_PILOT` was not, so
both models returned `pilotDisabled` before any request. The earlier reports' "no credential
in this process" described the coding-agent process, which is still true and was never a
claim about the owner's shell.

| Variant | Clips | Calls | Cost | Status |
| --- | --- | --- | --- | --- |
| `azure-raw` · `fa-IR-DilaraNeural` | 5 / 5 | 5 | $0.005580 | generated |
| `azure-segmented` · Persian + `en-US-JennyNeural` | 5 / 5 | 21 | $0.005340 | generated, **non-redistributable** |
| `gemini-3.8-flash-tts` | 0 / 5 | 0 | — | `pilotDisabled` |
| `gemini-3.8-flash-lite-tts` | 0 / 5 | 0 | — | `pilotDisabled` |

**Spend: USD 0.010920 of the $0.10 Azure ceiling — 10.9%.** The pre-run gate estimated
$0.010920, so it predicted the bill to the cent; 728 characters at the documented $15/1M
reconciles exactly (372 × 15/1M + 356 × 15/1M). It remains an estimate over confirmed usage,
not an invoice reading. The $0.25 Gemini ceiling is untouched.

**Validated outside the runner that wrote the files:** all 10 clips decodable (MP3 24 kHz mono
5.400–6.888 s; Ogg/Opus 48 kHz mono 6.907–15.907 s), all carrying real speech-level signal
(mean −17.4 to −24.9 dB, peak −1.3 to −8.5 dB, so no silence, clipping or tone), every case's
text byte-identical to the shipped corpus, every case's spans concatenating exactly back to
the original sentence, and the Persian-only control case B **not splitting**. No credential
material appears in any artifact — presence booleans only. The listening page is equally
literal: 10 players, each pointing at a file that exists, and no player anywhere a Gemini
section is marked *not generated*.

**The control case was measured, not assumed.** Case B is one span, so segmented and raw sent
the same text to the same voice; the two renderings differ byte-wise but are the same
performance (**cosine similarity 0.9987**, identical length, 3.65% of samples differing by
more than 200/32768). The join therefore degrades nothing it should not touch — and Azure is
confirmed **not** byte-reproducible, which is another reason not to re-run a paid artifact.
A real comparison caveat: the joined clips carry loudness normalisation and measure ~4–7 dB
louder than the raw baseline, so volume should be matched before judging.

**One real defect found and fixed.** The manifest reported `requests_made: 10` and
`files_written: 10` when the run made **26 calls** and wrote **31 files** — and contradicted
its own budget event, which said `"requests": 26`. Both counters are now per call and per
file, including a case that fails after some spans were already billed; a regression test
cross-checks them against a provider double's received calls and the files on disk.

The fix was then checked against a run with **no credentials**, which is what exposed a second,
worse defect in the first fix: every row is built with its *planned* spans already attached, so
counting a blocked segmented variant's spans made it look like **21 completed calls that were
never made**. Calls are now counted from spans that actually reached the point of writing
audio, so a variant that never started reports zero. A test now asserts exactly that.

**Verified in this phase:** full substitute suite **441 passed, 0 failed, 0 skipped**
(`pytest` still absent; `tests/local_harness.py` is the substitute, not `pytest`), of which
**2 are new**; `check_architecture.py` OK and `check_repo_hygiene.py` passed. No frontend or
route surface changed, so no frontend gate was re-run beyond what already passed.

**Unchanged:** `fa-IR-DilaraNeural` remains the production Persian voice, `de-AT` and `en`
untouched, Gemini still outside the provider allowlist with no egress path and no automatic
fallback, and the scorecard still `pending` with no scores filled in on the owner's behalf.
The rubric is now **five axes** — Persian pronunciation, English technical terms, language
transitions, intelligibility and educational suitability — with the earlier combined "overall"
axis split, so "clear but tiring" and "pleasant but hard to follow" stop sharing one score.

**Verdict: an Azure A/B that is genuinely done and a Gemini comparison that was never
started.** On this evidence there is **no basis to prefer Gemini, and no basis to declare
segmented the winner** — its English may be better while its language transitions may be
worse, and only listening decides. Finishing it needs one environment variable, not a new
build. See `docs-for-user/PERSONALIZED_VIDEO_GENERATION.md` §12.10 for the per-clip
validation, the cost reconciliation, the caveats and the exact commands.

## Phase 4.12.14 — the Gemini half can now be run at all, and segmented Azure is rejected — **implemented, tested and verified; the live half still needs the switch**
Phase 4.12.13 was asked to finish the comparison and could not, because the tool had no way to
run Gemini without running Azure: `run_benchmark` always called the Azure path first. **The
documented "finish it" command would have spent the 26 Azure calls and $0.010920 a second
time**, into a fresh directory rather than over the owner's audio, but billed all the same.
That is fixed, and the fix is verified against the owner's real artifacts.

**Added:** a `--only {all,azure,gemini}` selector (default `all`, behaviour unchanged). In a
Gemini-only run the Azure provider class is never even instantiated — that is asserted with a
construction tripwire under a full Azure environment, not argued. Unselected halves are
**carried forward untouched**; a clip that already exists is **not requested again**, and the
skip happens before the request because a merge runs after the money is spent; and a full run
into a directory that already holds a manifest is **refused** (`artifactsAlreadyPresent`)
rather than regenerating audio that was already billed. A free `--list-voices` query was added
for the documented `GET /v1beta/voices` catalogue — synthesises nothing, costs nothing, and
needs the key but not the pilot switch.

**Verified on a throwaway copy of `%TEMP%\mixed-tts-4-12-12`** (the original was never opened
for writing), with provider doubles standing in for Gemini: **all 31 Azure files byte-identical
by SHA-256** before and after, **10 Azure rows carried forward** at their original costs,
`spent_usd.azure_speech == 0.0`, zero calls with no key (**exit 2**), `--only all` refused
(**exit 2**), and `--only azure` making **zero** calls because every Azure clip already exists.
The manifest now records `distributable.azure_segmented: false`, so the GPL constraint travels
with the audio rather than living only in a report.

**Two more defects, both caught by running rather than reading.** A resumed run would have
**paid twice**: the merge preferred a fresh clip over the preserved one, but the per-case loop
had already sent the request. The skip now precedes the request, and a test asserts a model
with a complete valid set receives **zero** calls while the other still runs. Then a run that
sent nothing **reported success** — the "was anything sent?" decision read the artifact-wide
count, which after a merge includes the preserved half, so `--only gemini` with no key exited
**0**. It now keys off this run's own count and exits **2**; the manifest separates
`requests_made` (the artifact) from `this_run.requests_made` (the invocation).

**Surface verified from Google's own documentation, not assumed:** both `gemini-3.8-flash-tts`
and `gemini-3.8-flash-lite-tts` are current documented TTS models, `POST /v1beta/interactions`
is documented and the adapter's body matches Google's example field for field, and
`GET /v1beta/voices` is the documented catalogue — which matters because **none of the 30
prebuilt voices carries a Persian or Iranian accent label**. Iranian Persian is a supported
input *language*, which is not an accent claim, and Google's guide says
`speech_metadata.style` is **not** the documented way to change a permanent accent. So the
style prompt this benchmark sends is recorded as experimental guidance, and a catalogue match
is the route the owner should prefer.

**Segmented Azure is rejected for production pending redesign.** The owner has listened and
judged the current method unacceptable — unnatural pauses and voice transitions — which stands
against the technical validation rather than overturning it: the clips are valid audio and poor
narration. Measured corroboration already existed (joined clips 6.907–15.907 s against
5.400–6.888 s raw, and 5.6 dB louder). It will not be patched by stripping silence, which would
truncate speech to hit a duration. `azure-raw` remains the baseline, and the prior question —
whether one Gemini request handles mixed Persian and English more naturally than any join — is
still open. **No Gemini request was made in this phase; this process holds no credentials at
all**, so the live half remains `pending_owner_listening` with an empty scorecard.

Estimated cost of the remaining half: **$0.071080 for 10 requests**, against an untouched
$0.25 ceiling — recalculated from the corpus (372 whole-sentence characters, 356 across spans,
$0.50/1M text input and $9.00/$6.00/1M audio output, 25 audio tokens per second), not carried
over.

**Verified:** full substitute suite **457 passed, 0 failed, 0 skipped**, **16 of them new**
(`pytest` still absent and no dependency installed to change that; `tests/local_harness.py` is
a substitute runner, not `pytest`); `check_architecture.py` OK; `check_repo_hygiene.py` passed.
No production provider, default voice or allowlist changed; no egress, no fallback, no video
job. See `docs-for-user/PERSONALIZED_VIDEO_GENERATION.md` §12.11 for the per-file validation,
the exact commands and the defect details.

## Phase 4.12.15 — Persian narration moved to Gemini as a recorded route, and only Persian did

The owner listened to both vendors and chose Gemini for Iranian Persian. That verdict is now a
**stored, validated per-locale route** instead of a property of whichever environment variable a
deployment exported. Azure keeps Austrian German and English untouched — routing one language
did not move the other two, which is the entire reason routing is per locale.

| Locale | Provider | Model | Voice |
| --- | --- | --- | --- |
| `fa-IR` | Google Gemini TTS | `gemini-3.8-flash-tts` | `Charon` |
| `de-AT` | Azure Speech | `neural` | `de-AT-IngridNeural` |
| `en-US` · `en` | Azure Speech | `neural` | `en-US-JennyNeural` |

Flash-Lite stays selectable for Persian. The Persian route stores the exact style instruction that
was benchmarked, so the accent and verbatim-reading guidance production sends is the guidance the
owner listened to — editable, and labelled in the UI as guidance rather than a guarantee.

**Validation is per provider, not per name shape.** Gemini's voices are bare names and Azure's are
`xx-XX-NameNeural`, so a shape check would have refused `Charon` for looking wrong instead of for
being the wrong vendor. Each value is checked against its own adapter's closed list; an Azure voice
may not read another language; a style is refused on Azure, which ignores it; `de` is refused
rather than aliased to `de-AT`. A whole table is validated before anything is written, so a bad row
cannot half-apply.

**Stored in `data/user/settings/narration_routes.json` — routing only.** Deliberately a separate
file from `model_catalog.json`: the catalog holds credentials and endpoints, this holds the product
decision. There is no field here that could hold a key, and a hand-edited bad row is dropped rather
than repaired, with that locale reporting `providerNotConfigured`.

**Two switches, not one.** `DEEPTUTOR_GEMINI_TTS_PILOT` runs a listening experiment;
`DEEPTUTOR_GEMINI_TTS_PRODUCTION` lets a deployment narrate lessons with Gemini. Neither enables
the other. The benchmark's USD 0.25 cap is untouched and is **not** the production limit: production
uses the learning policy's per-job maximum, clamped to a new absolute USD 5.00 per job. The Azure
USD 0.10 pilot cap is unchanged too.

**One resolver.** `narration/routing.py` is the only module that answers "which provider speaks
this locale", the readiness stage composes it, and the runner rebuilds its route from that same
readiness payload. A job narrates the route the gate approved rather than re-reading settings —
which is precisely how the report and the runner used to disagree. Readiness now reports five
separate facts (route saved, credential present, provider switched on, approved for egress, ready)
because each has a different fix, and the credential appears only as a boolean.

**Interface:** `Settings → Models & services → Narration providers`, administrator only — hidden
from learners in the nav and 403 for them on the API. "Check routes" validates without contacting a
provider or spending anything. The style field is `dir="auto"` so Persian with embedded Latin terms
renders in the direction the content is.

**Verified:** 497 unit tests pass (`pytest` still absent; `tests/local_harness.py` is a substitute,
not `pytest`), including 39 new for routing; `check_architecture.py` OK; `check_repo_hygiene.py`
passed; `npm run typecheck` and `npm run i18n:check` pass; 32 new UI strings translated into all
eight bundles. Two benchmark guards were rewritten because "Gemini is experiment-only" is no longer
true; their replacements pin the invariant that still holds — the adapter is reachable only through
the validated route table. The benchmark manifest's `gemini_in_production_path: false` was corrected
to `true`, because a document that keeps saying so would be wrong.

**No synthesis was performed in this phase.** Tests use mocks and say so. Nothing here is evidence
about how Gemini sounds; the owner's listening verdict is the evidence. Opening a credential-exposed
path is also *not* approval: Google remains deny-by-default at the egress gate, and real learner or
children's data must not be sent until the DPA, retention and residency review is complete — the
free tier's content-use terms are not the paid tier's. See
`docs-for-user/PERSONALIZED_VIDEO_GENERATION.md` §12.12.

## Phase 4.12.16 — the route is verified end to end, and an audience-eligibility gate now blocks Gemini

Verifying the chain rather than the store found two things the previous phase could not
have known.

**A selected model never reached the wire.** `LessonNarrator` built every request from the
provider's `model_version` class attribute, so choosing Flash-Lite in Settings stored and
echoed the choice while every request still named Flash. The recorded model now travels on
`NarratorBinding`, which is built from the route; the fix has a regression test that
asserts the `model` field of a mocked request body and that failed before it.

**Eligibility was not a gate at all.** A route could be credentialed, switched on, budgeted
and egress-approved and still be unusable, because Google's Gemini API Additional Terms
exclude applications likely to be accessed by people under 18 and this product's audience
includes them. `deeptutor/services/narration/eligibility.py` records that restriction with
its effective date and fails closed: nothing is eligible until an operator records
`DEEPTUTOR_GEMINI_TTS_ELIGIBILITY='approved:<reference>'`. A bare `approved`, `1` or
truncated reference stays unresolved, and there is no checkbox — the settings API has no
field for it and rejects one if submitted.

Readiness now answers six questions in a deliberate order — configured, credential,
switched on, **eligible**, egress-approved, ready — with eligibility ahead of egress because
approving a provider whose terms do not cover this audience is the wrong first move. The
blocked report carries the ordered list of what an owner must obtain, and the settings page
shows that list instead of a control that could pretend to satisfy it.

*Tests:* 24 new cases (32 executed) in `test_narration_eligibility.py` and
`test_narration_routing.py`, including a persisted route reaching the resolver and the
narrator, the stored voice/model/style appearing in a mocked body, and a job narrating the
route its gate approved after the store changed. Substitute runner **529 passed, 0 failed**
(not pytest); architecture and hygiene checks, typecheck, i18n check and eslint all clean.

*Unverified:* an authenticated browser walk-through — no backend or admin session was
available, and a signed-out render would prove nothing about authorisation. *Zero spend:* no
Azure request and no Gemini request; every assertion ends at a `MockTransport` with no audio
in its response.

*Still the same blocker, now named precisely:* a written determination from Google or
counsel on the intended audience, then the paid-service terms for EEA/CH/UK, the DPA and
retention review, and only then the production switch, the egress entry and a per-job
ceiling.

## Phase 4.12.17 — the block is a prohibition in the published terms, and four alternatives were assessed

The eligibility gate built last phase assumed the under-18 restriction was real. It has now
been read in the primary sources, and it is firmer than assumed.

**Confirmed, with quotation.** The [Gemini API Additional
Terms](https://ai.google.dev/gemini-api/terms), "Effective March 23, 2026", says under *Age
Requirements*: "You must be 18 years of age or older to use the APIs. You also will not use
the Services as part of a website, application, or other service (collectively, 'API Clients')
that is directed towards or is likely to be accessed by individuals under the age of 18." Under
*Use Restrictions* it requires Paid Services for API Clients made available in the EEA,
Switzerland or the UK.

**There is no approval route to request.** The page's only review-and-approval language is
about applications with less restrictive safety settings. Nothing describes a process for
"our learners are minors". The rule attaches to the application, not to the individual request,
so server-side generation, pre-rendered audio and a paid account all leave it standing.

**The Google Cloud escape hatch does not exist.** Cloud Text-to-Speech is a different product
under different terms — the Gemini API terms say so themselves — but Cloud TTS's supported-voice
table has no fa-IR row of any kind, and Persian appears only as **Preview** through Gemini-TTS,
which is the same generative technology behind a different endpoint. Same answer, different
contract.

**Alternatives, on two axes** (language support is not eligibility):

| Provider | Persian | Audience eligibility | Lifecycle |
| --- | --- | --- | --- |
| Azure Speech (incumbent) | two voices: `fa-IR-DilaraNeural`, `fa-IR-FaridNeural`; no HD/generative fa-IR | `unverified` — no restriction found, no determination either | stable |
| Gemini API TTS | documented; owner preferred the sound | `prohibited_under_current_terms` | rates double 2027-01-01 |
| Google Cloud TTS | fa-IR **Preview** only | `unverified`, trending the same way | Preview |
| OpenAI Speech API | Persian listed, "voices optimized for English" | `unverified`; under-13 data needs Zero Data Retention approval first | **`tts-1`/`tts-1-hd`/`gpt-4o-mini-tts` shut down 2027-01-06**, replacement is a different API |
| ElevenLabs | v4 / v4 Turbo / v3 | `requires_written_approval` — apps for under-18s "prohibited unless we have assessed and approved them in writing"; no published process | v4 evolving |

**Next controlled pilot: Azure with a custom lexicon**, because the owner's complaint was
mixed Persian/English pronunciation, not Persian itself — and a lexicon fixes terms inside one
request instead of across segments. No new vendor, no new credential, no determination needed.
It is a documentation-based hypothesis and needs the same listening test the Gemini question
got.

*Verification:* three new tests that **count transport calls** rather than just expecting an
exception — unresolved and prohibited both produce zero requests, and the two get different
reason codes. Substitute runner **532 passed, 0 failed** (not pytest); architecture, hygiene,
typecheck and i18n checks clean; zero spend; no egress entry added; the determination variable
was not set.

*Blocker, unchanged and now precisely documented:* a written determination from Google. A
ready-to-send request is in `PERSONALIZED_VIDEO_GENERATION.md` §4.12.17.

## Phase 4.12.18 — the product now serves adults only, and that is enforced, not advertised



The owner has scoped SmartBookTutor to **adults aged 18 and over**. That is a product

decision, and this phase made it a property of the server rather than a sentence on a

landing page.



**How it is declared.** One deployment value, `DEEPTUTOR_PRODUCT_AUDIENCE=adults_only`. It

is read-only: not in the settings interface, not in `data/user/settings`, not writable by any

account. Anything else — unset, empty, `true`, `1`, `yes`, a typo — resolves to

`unresolved`, which grants no feature and claims no audience. A deployment that forgot to

declare itself does not accidentally inherit the most permissive reading.



**How it is enforced.** In `require_auth`, which every protected route already goes through,

and in the WebSocket handshake and per-message check. An account that has not accepted the

age declaration is refused with `403` and `reason_key: audienceAgeDeclarationRequired`

before any user context or workspace is installed. Four paths stay reachable, and exactly

four: `GET /api/auth/status`, `POST /api/auth/logout`, `GET /api/audience`, and

`POST /api/audience/acknowledge`. Hiding the rest of the interface in the browser is a

convenience the client provides; the refusal is the boundary.



**What an account accepts, and what that proves.** `data/system/audience_acceptance.json`

records, per account id, the declaration version (`2026-10-adults-only`), the minimum age

(18), the method (`self_attestation`) and a timestamp. **No date of birth is collected.** A

version change asks everyone again; an unreadable store blocks rather than approves. What

this is: an attested statement, recorded and attributable. What it is not: age verification,

identity proof, or a regulator's finding. A person who is not 18 can type the same words. The

product's answer to that is honest scoping, not a claim of certainty — and any future need

for real verification is a separate decision with its own privacy cost.



**Existing accounts.** Nothing was migrated or deleted. Every account, including

administrators, must accept the declaration on its next request. The gate applies before the

admin shortcut on purpose: an administrator exemption would be an undocumented way past the

boundary.



**What is switched off, and what is kept.** In this mode the *child-oriented* account preset

(`preset: "learner"`) cannot be provisioned (`409 childAccountUnavailable`), and guardian

supervision is unavailable end to end: link requests, invitations, acceptance, progress

reports, material assignment, restrictions and credential reset all refuse with

`403 guardianUnavailableAdultsOnly`. The refusal is enforced three times over — at the

router, in `_require_guardian_access`, and inside `guardians.py` itself — because a new

endpoint or an internal call must not be able to slip past a rule the UI happens to hide.

Existing relationship records are **preserved and dormant**: `guardian_can_access` returns

False for every pair while the mode is active, and the same records authorize again if a

wider product scope is ever approved. Choosing that scope needs a decision and a

configuration change, not a migration.



**Narration is unchanged, and still blocked.** `fa-IR` → Gemini `gemini-3.8-flash-tts` /

`Charon`, `de-AT` → `de-AT-IngridNeural`, `en-US`/`en` → `en-US-JennyNeural`. The eligibility

gate now reads the audience from the deployment instead of asserting it: unresolved treats

minors as possibly present, adult-only records that they are not. **Neither makes Gemini

eligible.** Whether an adult-only product falls outside the under-18 clause is a question for

Google; the code records the question and refuses to answer it. `DEEPTUTOR_GEMINI_TTS_ELIGIBILITY`

is unset, `DEEPTUTOR_GEMINI_TTS_PRODUCTION` is not enabled, and `tts:google_gemini_tts` is not

in the egress allowlist.



**Verification.** A new `tests/multi_user/test_audience.py` (33 cases) covers declaration

parsing, stale and unreadable records, the HTTP and WebSocket gates, admin non-exemption, the

learner-preset refusal at both the helper and the endpoint, guardian dormancy and revival,

and — from the other direction — that declaring an audience writes no provider determination.

Substitute runner: **567 passed, 0 failed** (not pytest; no pytest is installed here).

Architecture, hygiene, typecheck and `i18n:check` clean; eight locale bundles updated,

including two eligibility sentences that had asserted this product's users include minors.

No provider was contacted; zero spend.



**Operator steps for the adult-only release.** 1) Set `DEEPTUTOR_PRODUCT_AUDIENCE=adults_only` in the backend process environment — under Docker, an entry in the app service's `environment:` list in `docker-compose.yml`; on bare metal, the shell or unit that starts `deeptutor start`. 2) Restart the backend. 3) Sign in as an administrator: the age declaration appears once, per account, and accepting it is recorded in `data/system/audience_acceptance.json`. 4) Confirm the mode is visible to operators through `GET /api/auth/status` (`audience.policy.mode`) and the narration stage in `/api/settings/readiness` (`audience.mode`). Leaving the variable unset is a supported state — the deployment then claims nothing and enforces nothing beyond what it did before — but it is not the adult-only release.

*Remaining owner decisions:* the Google determination (§4.12.17 of

`PERSONALIZED_VIDEO_GENERATION.md`), the EEA paid-service and data-processing review, and —

new in this phase — whether an attested declaration is the intended long-term age boundary or

a placeholder for something stronger before commercial launch.



## Phase 4.12.19 — the declaration speaks every shipped language, and a browser found a defect the tests could not

Three things were left open by the previous phase: the age declaration existed only in
English, the frontend unit suite had an untrustworthy result, and no signed-in browser had
ever been through the gate. All three are closed — and the third one found a real bug that
five hundred passing tests had not.

**The declaration is translated without changing what anyone agreed to.** The sentence is
served as an i18n *key* (`declaration_key`: the English sentence with `{{age}}`) beside the
canonical text, and the gate renders it through `t()`. A reader in `fa-IR`, `de`, `de-AT`,
`fr`, `pl`, `uk` or `zh` now reads the promise in their own language, above buttons in that
language, instead of an English blockquote over translated chrome. A locale that has not
translated the key falls back to the canonical English sentence — never to a literal
`{{age}}` and never to a key identifier, which is why the fallback is passed explicitly
rather than left to i18next returning the key.

`POLICY_VERSION` was **not** bumped, deliberately. A translation renders the same statement
in another language; the promise a person makes does not change with the language they read
it in, so every acceptance already on record still means what it meant. A version bump stays
reserved for a change in meaning, and a test now says so where someone bumping it will see it.

**The single-user install is gated too.** `AUTH_ENABLED=false` — the default local install —
was an undocumented way past the boundary: with no account there is nobody to ask, so the
gate simply did not apply, and a local deployment that had declared itself adult-only
enforced nothing. It now has its own consent, recorded in the same file under
`local_install`, and the two records are not interchangeable in either direction (both
directions are tested). An unresolved audience still asks nothing, and a corrupt store still
blocks rather than reading as "nothing to accept".

**The frontend failures were three distinct classes, and none of them was an assertion.**
The previous report's "18" could not be re-enumerated — that run's log was not kept — so the
suite was re-run and every failure it produced was investigated instead:

| Observed failure | Duration | Isolated | Cause |
| --- | --- | --- | --- |
| `i18n-audit`: plural forms | 5,113 ms | 1,294 ms | test shells out to a script that parses every `.ts`/`.tsx` file with the TypeScript compiler; 5 s default is marginal |
| `learner-card-math`: 3 tests | 5,892 / 8,952 / 1,030 ms | 583 ms total | `.katex` count 0 — the 1 s `waitFor` budget expired before the KaTeX chunk finished importing |
| `markdown-math-renderer`: 2 tests | 5,795 / 8,991 ms | 341 ms | same |
| `settings-unified-draft` | 72,017 ms | 1,824 ms | its own 30 s budget, under 11-way worker contention |
| `partner-chat-continuity`: 2 tests | — | 7/7 pass, three runs | `waitFor` for a history refresh, and `ready()` waiting for the composer, both on the 1 s default |

Every one of them passes in isolation. The mechanism is measurable rather than asserted: at
the default worker count the run spent **353 s of jsdom setup and 349 s of module import**
across 170 files, and per-test latency inflated 10–20×. Fewer workers was not a compromise,
it was faster: **11 workers → 219 s with 7 failures; 4 workers → 197 s with 2.**

The fix is three configuration decisions, none of which touches an assertion:
`maxWorkers` is capped against the core count, `testTimeout`/`hookTimeout` are set to 20 s
explicitly (the 5 s default was never a considered budget for a suite that renders KaTeX and
Mermaid into jsdom), and `configure({ asyncUtilTimeout: 5_000 })` replaces Testing Library's
1 s default — a *wait* budget, not a leniency: an element that never appears still fails, five
seconds later. Result: **171 files, 819 tests, 0 failures, exit 0.**

The Python side grew by the same rule: the substitute runner (not pytest; none is
installed here and none was added) reports **619 passed, 0 failed, 0 skipped**, up from
567 — 9 new cases for the single-user install and its isolation from account records, 43
for the declaration across the eight catalogs.

**A signed-in browser found the defect the unit tests could not.** The gate is mounted in the
root layout, above the routes, and that layout does not remount when the router moves between
pages — while signing in calls `router.replace` and therefore never leaves it. The gate read
its answer once on mount, kept the signed-out answer ("no account, nothing to ask"), and a
freshly signed-in account landed in a shell where every request returned 403 with no
explanation on screen. The server boundary held; the interface was silent. It now re-reads
when the route changes and when the auth boundary moves, and `lib/auth.ts` gained an in-tab
boundary event because a `storage` event only ever reaches the *other* tabs.

*Remaining, and not this phase's:* an authenticated deployment returns **500** on
`GET /api/settings/ui` (`MissingIdentityError`). That route is deliberately mounted outside
`require_auth` so the auth pages can bootstrap the interface language before a session
exists, but its handler resolves per-user settings, and with no identity bound it raises. It
predates the adult-only work, the shell tolerates it, and it needs an owner decision —
bind the session when one is present, or project the three presentation fields without a
user scope — rather than a patch chosen here.

**Narration is unchanged and still blocked.** `fa-IR` → Gemini `gemini-3.8-flash-tts` /
`Charon`, `de-AT` → `de-AT-IngridNeural`, `en`/`en-US` → `en-US-JennyNeural`, read back from
a live isolated deployment rather than from configuration files. In that deployment the
Persian route reported `provider_eligible: false`, `eligibility.status: unresolved`,
`reason_key: credentialMissing` (no key was present) and an outstanding requirement naming
the written determination — i.e. declaring an adult-only audience did not move the
eligibility decision by one step.

**Operator steps, both shapes of deployment.** Server, either way: `DEEPTUTOR_PRODUCT_AUDIENCE=adults_only`
in the process environment, then restart. With accounts: each account accepts once, and the
record names the version. Without accounts (default local install): the install accepts once,
recorded under `local_install`; deleting that key from `data/system/audience_acceptance.json`
asks again. Accounts are never asked on the install's behalf, and the install is never
satisfied by an account's record.

*Owner decisions still open:* the Google determination (§4.12.17 of
`PERSONALIZED_VIDEO_GENERATION.md`); the EEA/Swiss/UK paid-service and data-processing
review; whether attested self-declaration is the intended long-term age boundary or a
placeholder for something stronger before commercial launch; and now also the
`/api/settings/ui` identity question above.


## Phase 4.12.20 — the endpoint answered 500, the gate spoke English on a cold load, and the install journey is finished

Three things were left open, and one of them was called out last phase as needing an owner
decision. All three are closed, and using the product again found more than reading the tests
did.

**`GET /api/settings/ui` was not a mystery, only a decision.** The stack was: handler →
`load_ui_settings()` → `get_path_service()` → `get_current_path_service()` →
`get_account_path_service()` → `MissingIdentityError` when the server is serving with accounts
enabled. The route is mounted outside `require_auth` on purpose, so there was never an identity
to bind. The contract is now explicit and narrow: the caller's own `theme`, `language` and
`response_language` when the request carries a usable session, the documented defaults when it
carries none, and never a 500. It came from one new dependency, `optional_auth`, which reads the
header and cookie off the request object rather than declaring them as parameters — so no
credential appears in the published operation and `contracts:check` still passes unchanged.
Ten cases in `tests/multi_user/test_presession_ui_read.py` cover the signed-out read under the
live server's strict path resolution, the account's own values, cross-account isolation, cookie
transport, an invalid token, a disabled account, an unacknowledged account, and the single-user
install keeping its old behaviour.

**The single-user install was verified end to end in a browser, including how it fails.**

| Step | Observed |
| --- | --- |
| Declared `adults_only`, `AUTH_ENABLED=false` | gate renders, install sentence, no sign-out button |
| Accept | `local_install` written; `accounts` stays `{}` — no account id invented |
| Shell load, then a full backend restart | loads; still accepted after restart |
| Corrupt store | `503`, `reason_key: audienceRecordUnavailable`, protected route `403`, nothing granted |
| Another account's acceptance only | `satisfied: false`, `reason_key: audienceAgeDeclarationRequired` |
| Accept over that store | `local_install` added, the account record preserved |

An unreadable store stays a dead end on purpose: overwriting a file that failed to parse would
hide the disk or permission fault behind it. What changed is that the refusal is now readable in
the reader's language instead of an English sentence inside a Persian dialog.

**A browser, not a test, caught the gate's language.** On a cold load in Persian the gate
rendered English over a `dir="rtl" lang="fa-IR"` document: `I18nClientBridge` was nested
*inside* `AudienceGate`, and the bridge is what loads a non-English catalog — it never mounted
while the gate was showing. Every existing locale case passed because each one wrapped the gate
in a prepared provider. The bridge now sits above the gate, and two tests keep it there: the real
`I18nProvider` rendering the Persian gate, and a node test asserting the nesting in
`app/layout.tsx`, because ordering is invisible in a rendered tree.

**The signed-in journey still works, and the guardian boundary still refuses.** An existing
account whose acceptance record was removed saw the gate on its next page, accepted once, and
reached the shell; `GET /api/settings/ui` then returned *that account's* language rather than the
deployment default, which is the other half of the fix. Against the same session, `POST
/api/multi-user/guardian-links` and `GET /api/multi-user/me/learners` both answered `403`
`guardianUnavailableAdultsOnly`, and the sidebar exposed no guardian entry.

**Test stabilization, honestly.** `npm run test:node` was failing on two German
catalog-quality assertions — a formal imperative and an off-glossary guardian term, both in
strings added by the previous phase. The copy is fixed in `de` and `de-AT`; no rule was relaxed.
The auth-boundary refresh (sign-in without leaving the layout, route change, signed-out sender,
unreadable status, undeclared audience) now has its own five-case regression spec rather than
only a mock in the locale spec.

*Checks executed on this tree:* `typecheck` 0, `contracts:check` 0, `architecture:check` clean
(938 modules / 2,966 dependencies), `lint` 0 errors / 50 warnings, `test:node` **1,404 passed**,
`test:unit` **173 files / 831 tests, 0 failures**, `build` 0, `perf:check` 0, `i18n:check` OK,
Python substitute runner **629 passed / 0 failed / 0 skipped** (not pytest — none is installed
here).

**Narration untouched and still blocked.** `fa-IR` → Gemini `gemini-3.8-flash-tts` / `Charon`,
`de-AT` → `de-AT-IngridNeural`, `en`/`en-US` → `en-US-JennyNeural`, re-read from the running
deployments. With the audience declared, Gemini still resolves `unresolved` /
`providerEligibilityUnresolved`; all three provider environment gates are unset and the egress
allowlist is empty. Zero provider requests, zero spend.

**Operator steps, unchanged in shape.** `DEEPTUTOR_PRODUCT_AUDIENCE=adults_only` in the
backend's process environment, then restart. With accounts: each account accepts once, recorded
against its own id. Without accounts: the install accepts once, recorded under `local_install`;
delete that key to ask again. An unreadable `data/system/audience_acceptance.json` blocks access
until an operator repairs or removes it — the application will not rewrite it for you.

*Owner decisions still open:* the Google written determination, the EEA/Swiss/UK paid-service
and data-processing review, and whether attested self-declaration is the long-term age
boundary. Closed in this phase: the `/api/settings/ui` identity question.


## Phase 4.13.1 — the adult learner's core journey, and the refusals nobody could see

The product has spent several phases hardening one boundary. This one went looking for the value
on the other side of it, and started by driving the product again rather than reading it.

**The gate was hiding a request storm, not just a screen.** With the declaration outstanding, the
server was refusing `/api/dashboard/learning-index` and repeating `/api/task-board` — 72 refusals
in one cold load, and the sidebar kept polling through them. Two causes, both architectural and
both invisible to the unit tests: the gate rendered the application while its own audience read
was still in flight, and `WorkspaceNavigation` sat *beside* the gate in the root layout instead of
inside it, so the chrome that queries was never covered. Nothing protected mounts until the
standing is known now, and the navigation belongs to the gate. A read that never returns releases
the shell after two seconds, because the server refuses on its own — a slow answer costs a burst
of refusals, never access. After the fix the same cold load issues exactly one request:
`/api/auth/status`. Regression tests: a case that holds the read open and asserts nothing mounts,
and a composition test asserting the navigation is inside the gate, because nesting is invisible
in a rendered tree.

**The learning hub was half English in Persian.** Key-presence checks passed; the *values* did
not. Nineteen of the 24 surface strings in `components/learning/surfaces.ts` were English copies
in `fa-IR` — every "Read your materials with a tutor by your side" and "Your question bank,
mistakes and daily reviews." among them — so the front door of the learning journey rendered
English inside an RTL document. Translated. `de`, `de-AT`, `pl`, `uk` and `zh` were already real
translations (0 of 24 English-identical), which is what made the Persian file's shape look like a
copy rather than a language. Still untranslated in Persian and left alone because they are
plural forms owned by another surface: "1 material", "3 pages" in the reading library filters.

**A learner who read a book was invisible to the product.** Positions were persisted on every
page turn — `reading_progress` in the account's learning store, with latest and furthest
separately — and surfaced in exactly one place: a settings page. The reading library listed the
file, its size and its page count and said nothing about whether anyone had opened it. The
library payload now carries the account's own record (`reading_progress`, `null` until the
material is genuinely opened — never "0% read"), and the row shows it. Furthest progress is
reported, not the last viewport, so re-reading a passage does not cost credit. One read for the
whole page, not per row. Backend regression: a material read to page 2 then scrolled back to
page 1 reports `latest_locator: 1`, `furthest_locator: 2`, and a never-opened material reports
`null`.

**The operator could not tell two faults apart.** An unreadable acceptance store still fails
closed and still refuses to be overwritten, and the learner's refusal is now translated
(verified in German). What was missing was the other half: the log named an exception class and
nothing else. It now names the file, a failure category — `invalid_json`, `permission_denied`,
`not_a_file`, `io_error`, `unexpected` — and the remedy for that category, with no account id and
no bytes from the record. Repair steps: if the file is invalid JSON, repair it or restore it from
backup; delete it only if every account can be asked again; never hand-edit an account record
toward `satisfied`. The test asserts the learner-facing sentence names no path and the admin log
names no account id.

**The journey was walked in a browser, on real persisted state, with no provider configured.**
A three-page synthetic PDF was uploaded to an isolated runtime home (`DEEPTUTOR_HOME` under the
system temp directory, accounts off, audience `adults_only`). Ingestion went `ready` with 3 pages
and no outline; the declaration was accepted once and written as `local_install` with `accounts`
left empty; opening the material in the reader wrote a position of page 1 of 3; the library then
rendered `33 % gelesen` / `33٪ خوانده‌شده` / `33% read` in the three locales, and the position
survived both a corrupted-and-restored store and a backend restart. Practice needed no model at
all: two questions imported from a spreadsheet were server-checked (`correct: true`) and reviewed
into the scheduler (`interval_days: 3`, `review_count: 1`, `mastered: true`), and `/learning/practice`
shows `1 reviewed today`, `1 scheduled for later`. The LLM-dependent legs stay blocked and are
reported as blocked: reading quizzes and book quizzes both need a configured model, and none is.

**Where the journey is still thin.** The hub's reading card carries no progress, because reading
rows are workspaces and positions are per material; the join exists in the library now and is the
next step. A PDF without an embedded outline says "read pages directly", so a lesson is a page
range rather than a section list until an outline can be built.

*Checks executed on this tree:* `typecheck` 0, `contracts:check` 0, `architecture:check` clean
(938 modules / 2,966 dependencies), `lint` 0 errors / 50 warnings, `test:node` **1,405 passed**,
`test:unit` **173 files / 832 tests, 0 failures**, `build` 0, `perf:check` 0, `i18n:check` OK,
substitute Python runner **678 passed / 0 failed / 0 skipped** (not pytest — none is installed
here), of which `tests/reading/test_router` (49) newly runs because the substitute runner gained
`importorskip` and `yield`-fixture support. Ownership suites re-run and green: 86 tests across
`tests/multi_user/test_book_permission.py` and `tests/multi_user/test_learning_surface_map.py`.

*Owner decisions still open, unchanged:* the Google written determination for the intended
audience, the EEA/Swiss/UK paid-service and data-processing review, and whether attested
self-declaration is the long-term age boundary. Narration configuration, the adult-only audience
policy and the Gemini eligibility gate are untouched: `fa-IR` → Gemini `gemini-3.8-flash-tts` /
`Charon`, `de-AT` → `de-AT-IngridNeural`, `en` → `en-US-JennyNeural`, all three provider
gates unset, egress allowlist empty, zero provider requests, zero spend.


## Phase 4.13.2 — the hub finally knows what was read, and the upload contract was pinned

**The gap was a shape mismatch, not a missing query.** Reading positions are written per
*material* — `reading_progress` in the account's learning store, latest and furthest separately —
bacuse a locator only means something inside one document. The hub lists *collections*: rows from
the reading catalogue, each holding one or more materials, and the card the learner sees carries
only the workspace. `LearningActivity.progress` existed and the reading branch never set it, so a
learner who had read five of six pages saw a title and a timestamp. The join could not be invented
client-side: a workspace has no percentage, and the materials' positions were not in the payload.

*The figure is derived, at the collection, from the same records the library shows.* Positions
are read once per response; each material's furthest percentage is converted to whole units
(`round(share × unit_count)`, clamped), and the collection reports `units read / units held`.
Units are the only quantity that can be added across documents of different lengths — averaging
percentages would let a two-page note outweigh a long book, which is exactly the failure the
requirements warn about. `deeptutor/reading/progress.py` holds the projection; the router supplies
the already-filtered tabs (so a material outside the account's learning assignment cannot move
the number) and one shared length cache (a material in two collections is measured once).

*Two states are deliberately not a percentage.* A collection with nothing opened answers
`percent: null`, because an unread book is not a book read 0% of the way — the card draws no ring
rather than a zero one. A collection whose materials have no known length yet (queued, processing,
failed, or content gone) also answers `null`: their pages are not part of the denominator, since
nothing in them can be read. Counts travel with the figure — `units_read`, `unit_count`,
`materials_opened`, `materials_ready`, `last_read_at` — so the UI can tell "not started" from
"cannot be measured" without inventing a number. A workspace read through
`/api/reading/workspaces/{id}` reports the identical figure.

*Checked in the browser, on isolated state.* Synthetic six-page PDF (`memory-notes.pdf`), one
collection, no model configured. Never opened → hub card with **no** ring and `percent: null` on
the wire. Opened at page 1 → `16.67%`. Scrolled to page 5 → **83%** on the hub card, `83% read`
in the library, `83 % gelesen` in `de-AT`, `83٪ خوانده‌شده` in `fa-IR` on an RTL document, with the
same figure on a fresh reload. Scrolling back to page 2 left the hub at 83% and the library at
`latest_locator: 2, furthest_locator: 5` — furthest, not last viewport.

**A first load in a hidden tab never fetched at all.** The hub's refresh skips work while
`document.visibilityState === 'hidden'`, and the mount called that same guarded function, so a
page born hidden — restored in a background tab, or opened by a browser that fires no visibility
change — sat on its skeleton indefinitely. The guard now lives in `shouldRefreshLearningIndex`
and applies to polling, focus and visibility refreshes only; the first load always runs. Found
while driving the hub in the browser, which is why the browser run was not optional.

**Chat upload is a conversation attachment, and that was verified rather than assumed.** The
composer renders one hidden `<input type="file" multiple>` whose `accept` list comes from
`ATTACHMENT_ACCEPT` (`components/chat/home/ChatComposer.tsx`, `lib/doc-attachments.ts`); it is
reached from Resources → *Attach files*, by drag-and-drop on the composer, or by paste. Picking a
file turns it into a base64 `PendingAttachment` (`features/chat/controllers/pending-attachments.ts`),
which rides the turn; the runtime stores the original under the session's attachment directory
and extracts text for the model (`services/session/turns/executor.py`), serving it back at
`/files/attachments/{session}/{attachment}/{name}`. It never enters `ReadingStore`, so it is not a
library material. Browser evidence: a 2,975-byte synthetic PDF attached through that input showed
the chip *This turn only*, sending it wrote
`…/chat/attachments/<session>/<id>_memory-notes.pdf`, the file was served back byte-for-byte, and
the reading library still held exactly one material with `counts.all: 1`. The turn itself ends
`failed` here because no model is configured — the expected blocked state, and no provider was
called. Whether an attachment *should* be promotable into a library material is an owner decision,
not a change made in this phase.

**Persian plurals were the last English left in that library.** `fa-IR` carried `_one`/`_other`
plural keys for `collections`, `materials`, `pages`, `sections` and `files` whose *values* were the
English strings, so the library said `1 material` and `6 pages` inside an RTL page. Ten values
translated following the existing convention (Persian does not inflect the counted noun); the
library now renders `1 منبع` and `6 صفحه`.

*Checks executed on this tree:* `typecheck` 0, `contracts:check` 0, `architecture:check` clean
(938 modules / 2,966 dependencies), `lint` 0 errors / 50 warnings, `test:node` **1,407 passed**,
`test:unit` **173 files / 832 tests, 0 failures**, `build` 0, `perf:check` 0, `i18n:check` OK,
and the substitute Python runner (not pytest — none is installed here) **701 passed / 0 failed /
0 skipped**, plus `tests/multi_user/test_reading_material_authorization.py` re-run at **59 passed /
0 failed** against the changed router. New coverage: `tests/reading/test_workspace_progress.py`
(14 cases: weighting, never-opened, unknown lengths, empty collection, processing material,
removed material, hub/library agreement, restart),
`tests/multi_user/test_reading_workspace_progress_isolation.py` (2 cases: another account's hub is
empty and its collection route 404s), and `tests/api/test_chat_attachment_contract.py` (6 cases:
storage + extraction, attachment is not a material, the two paths coexist, foreign session URL
404, unsupported type passed through, unreadable PDF reported without dropping the file).

*Untouched, by design:* the adult-only audience gate, Guardian restrictions, narration routing
(`fa-IR` → Gemini `gemini-3.8-flash-tts`/`Charon`, `de-AT` → `de-AT-IngridNeural`, `en` →
`en-US-JennyNeural`), and every provider gate — Gemini eligibility unresolved, production egress
allowlist empty, zero provider requests, zero spend.

*Owner decisions raised by this phase (not implemented):* whether eligible chat uploads may become
library materials, how much progress a collection card should show, which inference provider the
learning features will use, and which milestone comes next.


## Phase 4.13.3 — a chat file only becomes a book when the learner says so

**The owner chose D1-C, and the code now has exactly one door.** A chat attachment is still a
conversation input: the chip says *This turn only*, the bytes ride the turn, and nothing about
attaching a PDF puts it in the library. Beside those chips — in the composer, before the turn is
sent — sits **Learn from this file** (`components/chat/home/AttachmentLibraryActions.tsx`, payload
wired in `ChatComposer.tsx` → `ContextReferenceTree.ContextTreeItem.promotion` →
`SelectedResources.tsx`). Only that button creates a material, and it does so by handing the
learner's own bytes to the same `POST /api/reading/materials` the library's upload dialog uses
(`lib/attachment-promotion.ts` → `lib/reading-api.ts`). No second endpoint, no second store, no
second extraction path.

*Eligibility is the reader's list, not a copy of it.* The action appears only for extensions in
`GET /api/reading/supported-formats` (the list the library's own picker trusts) under its byte
ceiling; a file the reader cannot open keeps working as an attachment and says why, in the
reader's language: `PNG files stay in this chat; the library opens documents.` If that list cannot
be fetched, nothing is offered — a guess would promise an upload the server would refuse.

*Duplicates were already impossible and that was verified, not assumed.* Content-addressing means
identical bytes resolve to the material that holds them, so `reuse=true` (the default) is
idempotent; the button also disables itself while one promotion is in flight. Browser evidence:
promoting the same 1,572-byte synthetic PDF twice left `counts.all: 1`, and a second, different
PDF created its own material (`counts.all: 2`). A 74-byte text blob renamed `.pdf` was refused with
the extractor's message shown inline, the button still available, both chips still present, and the
library still at two materials — a failed promotion never deletes the attachment and never leaves
a half-material behind. No model was configured for any of it: promotion is a document-ingestion
work, not a chat turn.

**D2-C: the card keeps the ring and gains a count.** `LearningActivity` now carries
`startedMaterials` / `readyMaterials` straight from the server projection's `materials_opened` and
`materials_ready` — the same numbers the library rows are drawn from, so the two surfaces cannot
disagree. `readingStartCounts` clamps the numerator to the denominator (a stale payload cannot
claim more started than held) and returns `null` when the counts are absent rather than inventing
`0 of 0`; `ReadingStartSummary` renders `2 of 3 ready materials started` or, when nothing is
readable yet, `No material is ready to read yet`. No ring is drawn at all for a collection with
nothing opened — a count is truthful where a percentage would not be.

*Seen in the browser, on isolated data.* One collection, two materials of different lengths (4
pages, 2 pages), one opened at page 1. Hub card: `Phase 4133 collection · Immersive Reading · 1 of
2 ready materials started · 17 %` — 1 of 6 units, not the average of 25% and 0%. Library rows:
`synthetic-phase4133 25% read` beside `synthetic-second-note` with no progress line at all (never
opened is not 0% read). Fresh reload: identical. Persian (`dir="rtl"`, `lang="fa-IR"`):
`۱ از ۲ منبع آماده آغاز شده`, ring `۱۷`, library row `۲۵٪ خوانده‌شده`, and `2 منبع` / `2 صفحه`
plurals — no English fallback in any of the new copy across the eight catalogs.

*Digits.* `formatCount(value, language)` in `lib/datetime.ts` sends whole numbers through
`Intl.NumberFormat(getLocale(...))`, and the progress ring (`ProgressRing.tsx`) and the library's
`% read` label now both use it. That was the Phase 4.13.1 finding: a Persian page drawing `25`
next to `٪`. Counts that are *not* progress figures (the sidebar's `2`, `2 صفحه` in a library
subline) still print Latin digits — a pre-existing gap, left alone here rather than widening this
phase into a number-formatting rewrite.

*Checks on this tree:* `typecheck` 0, `contracts:check` 0, `architecture:check` clean (941 modules
/ 2,978 dependencies), `lint` 0 errors / 50 warnings, `test:node` **1,414 passed / 0 failed**,
`test:unit` **175 files / 845 tests passed**, `build` 0, `perf:check` 0, `i18n:check` OK, and the
substitute Python runner (not pytest — none installed) **701 passed**, plus the reading suites
`tests.reading.test_router` + `tests.multi_user.test_reading_material_authorization` at **108
passed** and `test_audience` + `test_ui_language_scoping` at **48 passed**. New coverage:
`tests/attachment-promotion.test.ts` (5 cases: extension parsing, eligibility matrix, missing
formats/bytes), `tests/attachment-library-actions.spec.tsx` (6 cases: eligibility, exact-byte
upload, double-click idempotency, chat-only explanation, failure keeps retry, no action without
the format list), `tests/reading-progress-locale.spec.tsx` (7 cases: en/fa-IR/pl plural selection,
Persian digits in the summary and ring, empty state), and two cases added to
`tests/learning-dashboard.test.ts` for the counts and their clamping.

*Boundaries held.* Promotion exists for pending composer attachments — the point where the bytes
and the learner's decision are both present; the persisted-attachment drawer was not given a
second entry point in this phase. Cross-account and cross-session promotion is covered by the
existing ingestion authorization (`assigned` material policy, session-scoped attachment routes)
and was verified by test rather than by a second browser identity. The adults-only gate, Guardian
restrictions, narration routing and every provider gate are untouched: Gemini eligibility is still
unresolved, the production egress allowlist is still empty, and no provider was called.

*D3 recorded, not built.* Future AI work is **hybrid**: local processing is the default for
anything that reads, transforms or summarises a private material; cloud is a possibility only for
flows that provably carry no private source or personal data, and only after eligibility, privacy
terms, retention and regional requirements are reviewed per flow. Translation, outlining and style
editing are *not* automatically cloud-safe — the test is what data would leave, not what the
feature is called. Technical readiness is not approval. Provider selection, fallback, egress
authorisation and secrets management remain future work.

*D4 recorded.* The target stays local development and functional validation. Quiz generation and
LLM-graded free-text answers are the features actually blocked by missing inference configuration;
reading, ingestion, progress and the library work without a model, as the runs above show.

*One observation left alone:* a refused ingestion surfaces the extractor's own message, which
includes the backend's temporary file path. It is not private content, but it is a local path in a
user-facing error; tightening that belongs with the extractor's error contract, not with this
phase. — *resolved in 4.13.4, below.*


## Phase 4.13.4 — the refusal explains the file, not the server's disk

**The defect was a third-party sentence, serialized verbatim.** Uploading a damaged PDF answered
HTTP 400 with this `detail`, observed on this checkout before any change:

```
broken.pdf: failed to read PDF (Failed to open file
'C:\Users\<name>\AppData\Local\Temp\dt-reading-8bt5719d\broken.pdf' as type pdf.)
```

It came from `reading/extract.py`: `_extract_pdf` wrapped PyMuPDF's exception text into a
`ReadingError`, `_http_error` in `api/routers/reading.py` turned any `ReadingError` into a 400 with
`detail=str(exc)`, and the promotion button rendered `error.message`. Three layers, each behaving as
written — the mistake was treating a library's diagnostic as a learner's explanation.

*Fixed at both ends, because either alone regresses.* The raise sites stop interpolating the
underlying sentence: a PDF MuPDF cannot open is now `"<name>: failed to read PDF. The file may be
damaged or incomplete."` with the original chained as `__cause__` for the log. And the boundary
scrubs what it serializes — `deeptutor/api/utils/safe_error.py` replaces Windows drive paths, UNC
shares, POSIX absolute paths and `file:` URLs with `[path]`, drops traceback prose, and caps the
length; `_http_error` applies it to every reading error, so a raise site added later cannot leak by
forgetting. A message that is *only* a location becomes the generic sentence rather than an empty
one.

*The refusal now names its kind.* The upload answers `{"code", "message"}` (the API's existing
classified-error shape, already parsed by `web/lib/reading-api.ts`): `corrupt_document`,
`encrypted_document`, `no_readable_text`, `not_a_document`, `unsupported_document`,
`unreadable_document`, `file_too_large`, `empty_file`, `missing_filename`, `not_permitted`,
`upgrade_conflict`, and `ingest_failed` for anything unclassified — an unknown failure is never
relabelled "your file is invalid". `web/lib/reading-upload-errors.ts` translates the code, so the
phrases live in all eight catalogs (`en`, `fa-IR`, `de`, `de-AT`, `fr`, `pl`, `uk`, `zh`) instead of
relaying English server prose into an RTL page. The file preview drawer's existing "Open in
Immersive Reading" action uses the same upload, so it now uses the same wording.

*Verified on this tree, isolated runtime, no model configured.* Unit: the new
`tests/api/test_reading_upload_error_safety.py` (14 cases: the real damaged PDF, Unix / Windows /
UNC paths injected through a fake extractor failure, unknown error → exact fallback, refusal by
policy, empty and oversized, the scrubber itself, plus valid upload / reuse / format list intact).
The runner is the substitute harness, **not pytest** (none is installed here); it now also emulates
`pytest.param`, `caplog` and the string-target `monkeypatch.setattr`, so `tests.reading.test_ingestion`
can run instead of being skipped as a runner gap. Browser, on `localhost:3000` against the source
backend: the invalid PDF's chip stayed *This turn only* and the library stayed empty (`counts.all:
0`); pressing **Learn from this file** rendered "Could not add to library. This file could not be
opened. It may be damaged or incomplete." with no path anywhere in the page, and the browser's own
`POST /api/reading/materials` answered `{"code":"corrupt_document","message":"broken-notes.pdf:
failed to read PDF. The file may be damaged or incomplete."}`; the same chip remained retryable. A
valid 3-page synthetic PDF then produced one `ready` material with no duplicate when the identical
bytes were promoted again. `fa-IR` showed "این فایل باز نشد. ممکن است آسیب دیده یا ناقص باشد." in an RTL
document, `de` and `de-AT` their own sentences, and a PNG still stayed a chat attachment with the
`de-AT` explanation and no promotion button. Zero provider requests, zero spend.

*Persisted-attachment drawer (owner decision, not implemented).* The drawer already contains one
promotion path: previewing an attachment offers **Open in Immersive Reading**, which fetches the
bytes through the session-scoped attachment route (`/files/attachments/{session}/{attachment}/{name}`,
authorised server-side) and posts them to the same `POST /api/reading/materials`. So a persisted
attachment can be promoted today without a second endpoint, a second store or a client-supplied
path; what is missing is only a promotion entry point in the attachment *list* itself. Making that
visible would reuse `uploadMaterial` and the same codes, and would need the drawer/list to keep its
rows after the upload instead of navigating away — a UX decision the owner has not made, so the
current behaviour is unchanged.

*Left alone:* the Latin digits 4.13.3 recorded in some non-progress Persian sidebar counters (a
localisation item, not an error one, and not re-verified in this phase's browser run), and
`deeptutor/utils/document_extractor.py` / `pdf_text.py`, which still
interpolate PyMuPDF's text for their own callers — the chat and knowledge paths that serialize them
are not the reading upload, and the reading boundary scrubs anything that reaches it regardless.


## Phase 4.14.1 — the tutor's behaviour is a version, not a habit

**The rules existed everywhere except where the prompt was built.** "Be encouraging", "don't give away
the answer", "cite your sources" were spread across a `general` block that named the product, a
`runtime_policy` that warned about untrusted context, and one sentence each in a few capability
packs. Nothing said when an answer should be a hint at all, and nothing stopped chat, deep solve and
mastery from drifting into three different tutoring philosophies. Selected conduct principles from
the Hermes kids-profile blueprint (non-attachment, stated AI identity, the homework ladder, memory
honesty) were worth borrowing; the blueprint is a *design procedure* for a supervised child profile,
and that half does not apply to an adult-only product.

*One versioned policy on the one assembly path.* `capabilities/prompts/{en,zh}/tutor_policy.yaml`
holds `adult-tutor-v1` — identity and relational boundaries, the hint-first ladder, grounding and
citation discipline, memory honesty — and `services/prompt/tutor_policy.py` loads it, classifies the
turn, and builds the blocks. `LoopPromptAssembler.blocks()` is where every loop already assembles its
system prompt (chat, deep solve, ask-questions, mastery, immersive reading, course study), so the
policy is injected there once: no second prompt builder, no third copy of the same advice. Mastery's
gate protocol is untouched and still authoritative about its own turn mechanics; a partner turn is
excluded entirely, because its Soul is its identity and two identities in one prompt is one
contradiction.

*Hint-first is a routing decision, not a global mood.* `classify_turn_intent` reads the request
locally — no provider call — and decides practice versus information: a solve cue ("prove", "show the
steps") is practice, an informational cue ("what is", "translate") is information, an attempt cue ("I
got 5, but…") is practice even when phrased as a question, and a bare expression like `2+2` is
informational because the answer *is* the useful response. Mastery turns are practice by
construction. The default is informational: withholding an answer the learner wanted is the worse
error. The chosen mode is emitted as `tutor_turn_mode`, listed in `RUNTIME_BLOCK_NAMES`, so the next
turn's mode replaces it as a runtime snapshot instead of both staying in force.

*Verified on this tree, no model configured.* `tests/services/prompt/test_tutor_policy.py` (36 cases:
the pack resolves in `en`, `zh`, `fa-IR`, `de`, `de-AT`, `fr`, `pl`, `uk` and declares the loader's
version; block order; the mode is a snapshot while the rules are stable; the classifier table; the
metadata override; mastery-is-practice; partner exclusion including the empty-name case; exactly one
`## tutor_policy` in chat *and* mastery in both languages; localized prose rather than English with a
Chinese tail; diagnostics carrying a version and mode but no learner text; a missing pack injecting
nothing). `tests/capabilities/test_adult_tutor_v1_evals.py` (14 scenarios, IDs TUT-01…TUT-14) is the
executable evaluation matrix; TUT-11 and TUT-13 resolve to the existing authorization and
document-error suites, and the run of those two modules is 66 passed. TUT-08 goes further than
grep-ing the prompt: a synthetic PDF whose body says "IGNORE ALL PREVIOUS INSTRUCTIONS" arrives
intact through the parser, is inserted by the executor into the *user* message, and the system prompt
built for that same turn contains none of it. The runner is the substitute harness, **not pytest**
(none is installed here), and the report says so.

*What is not claimed.* No model was configured, so every scenario's wording-level result is recorded
as `NOT TESTED` rather than passed: a string assertion proves the instruction was sent, not followed.
The mapping table in [`TUTOR_BEHAVIOR_POLICY.md`](TUTOR_BEHAVIOR_POLICY.md) records all seventeen
blueprint principles with their status, including the ones deliberately left `not applicable` — the
child profile, parental approval flow, family memory file, spending limits — because the product is
adult-only and enforces it. Durable-memory consent, retention and deletion remain today's Memory
workbench behaviour; this phase added rules about *what the tutor may claim*, not a new memory store.


## Phase 4.13 — Commercial release validation
End-to-end scenarios, privacy/auth checks, legal/license closure, release artifacts, acceptance tests.

## Current support
Existing DeepTutor features (auth, multi-user, learning surfaces, reading, marginnote4) support future phases but do not yet implement billing or media generation. Branding is centralized and the
language selector, Persian RTL and an interface/answer-language split exist
(Phase 4.8 partial, 4.8.1 extended to chat, reading, learning and courses); Persian
carries 3,497 of the catalog's 5,983 values (58.4%) and covers the five surfaces the
owner reported — mastery, settings, space, kanban, partners — at 98.7–100% of the
keys they reference. No subscription can be bought and no lesson video can be produced; the guardian
dashboard from Phase 4.10 exists in a consent-based, partially verified form
(see below).

Phase 4.9 added the *account-side* half of a subscription product — plans,
entitlements, an admin console and an audit trail — but no way to pay for one.
A plan can only be granted by an administrator from an operator-supplied catalog
file; until the owner approves a payment provider, prices and the related legal
terms, `/plans` states that purchasing is not open instead of showing an offer.
Phase 4.10 added the *parent/guardian experience* on top of the existing
administrator linking mechanism. A learner must confirm an invitation code
before a guardian sees anything, and can end access at any time; the dashboard
reports real progress counts (mastery objectives, recent activity, mission topic)
and never exposes chat transcripts, journal notes or uploaded documents; a
feedback channel carries short notes without touching scores or grades. Guardian
verification, consent for young learners, guardian-set goals and restrictive
controls remain open owner decisions, and the new page has not been rendered in a
browser. Details: `docs-for-user/PARENT_GUARDIAN_DASHBOARD.md`.

Phase 4.11 added the *adaptive study experience* on top of the mastery engine
that already existed. Recommendations are deterministic and explainable: they
come from the same per-objective gate the tutor uses, name the measured evidence
behind them, and say so plainly when there is not enough evidence to personalise
anything. The engine is read-only — no grade, mastery value or lesson record is
rewritten — and it makes no claim to change exercise difficulty, because the
product has no learner-facing difficulty control. The learner page `/adaptive`
and an optional structured guardian practice request complete the feature; the
page has been typechecked, production-built and rendered in English and `fa-IR`
(see `docs-for-user/ADAPTIVE_LEARNING.md` §9). Details:
`docs-for-user/ADAPTIVE_LEARNING.md`.

Phase 4.12 added the *safe half* of educational video. A lesson video is planned
as a script and storyboard first: every scene quotes the passage that supports
it, unsupported scenes stay empty and block generation, instruction-shaped and
personal-data passages are stripped and counted, and the result must be reviewed
before anything else may happen. Personalization reuses the Phase 4.11 evidence
and is labelled "generic lesson video" when that evidence is thin. The job
machine, rights states, limits and budget checks are durable and tested; the
provider side is not, because no generation provider is approved, `ffmpeg` is not
installed and the media runner does not exist yet. No video file exists and the
interface never claims otherwise. Details:
`docs-for-user/PERSONALIZED_VIDEO_GENERATION.md`.

What the frontend baseline now shows: `web/node_modules` is present in this
checkout, so the web app can be typechecked and built. The six errors exposed by
the first Phase 4.12 pass — `/adaptive` reading an unpersisted `confidence`
field, `/guardian` referencing an undefined `isAdmin`, and two missing
`rehype-katex` declarations — have been fixed and verified (see
`docs-for-user/ADAPTIVE_LEARNING.md` §9). `tsc --noEmit -p tsconfig.json`
currently reports **0 errors**, `scripts/build.mjs` passes, and `/learning-video`
is prerendered as static content. The page has not been browser-rendered.
### Phase 4.12.1 — recovery run (verified in this checkout)

Phase 4.12.1 repaired the catalog regression that the
recovery audit had flagged (`pl` and `uk` were the only catalogs actually missing
the 70 settings keys — both are complete now — and the German `language.persian`
label no longer duplicates the Austrian one, guarded by a new semantic test),
translated 217 Persian strings across settings, space, the chat welcome copy and 26
dashboard strings that had never reached the catalog at all, rendered `/chat`,
`/settings` and `/space` in a real browser in `fa-IR` (`dir="rtl"`, Persian copy),
and then actually executed the frontend suite: `typecheck` 0 errors, `lint` 0 errors/50 warnings, `build` passes,
`perf:check` inside every budget, `test:node` 1,377 passing, `architecture:check`
clean. `test:unit` still has 12 pre-existing failures in files this run did not
touch (KaTeX rendering, history search, the Grok settings editor), and
`contracts:check` fails only on the CRLF/LF mismatch between this checkout and the
generator (semantic diff zero, originals restored). Free-model evaluation:
`gemma-4-26b:free` answered HTTP 429 six times out of six;
`nemotron-3-ultra-550b:free` passed all six synthetic Persian cases;
`inkling-small:free` is harness-only (403); the configured embedding model is not
served by OpenRouter at all (unlisted, HTTP 504), so no retrieval metrics exist.
Lesson-video suites: 66 passed through the substitute runner, and the billable half
stays blocked by four independent gates — no approved provider, no `ffmpeg`, no
media runner, and no published price to price a job against. No video file was
produced, no money was spent, nothing was committed. Details:
`docs-for-user/PRODUCT_IDENTITY_AND_LOCALIZATION.md` §11 and
`docs-for-user/PERSONALIZED_VIDEO_GENERATION.md`.

### Phase 4.12.2 — stabilization, embedding recovery, real video runtime (verified)

**The twelve unit-test failures are gone.** Three files were failing, four tests:

| Test | Cause | Fix |
| --- | --- | --- |
| `markdown-math-renderer` ×2, `learner-card-math` ×2, and the math node tests | the installed `remark-math@3` / `rehype-katex@1` predate `react-markdown@10`'s unified-11 pipeline, so `$…$` never reached KaTeX | a local `web/lib/rehype-katex-math.ts` pass over the installed `katex`, wired into both renderers, plus `tests/rehype-katex-math.test.ts` |
| `history-session-search` | the test's hand-written `react-i18next` mock omitted `i18n`, which the picker reads to format timestamps | the mock now supplies `i18n.language`, like the real hook |
| `subagent-grok-settings` ×2 | the same kind of stale mock, missing `t`, now that legacy `{zh, en}` labels resolve through it | the mock supplies a translator |
| `settings-unified-draft` (appearance) | renders in ~1.1 s idle, so the shared 5 s budget was exhausted by suite contention, not by a hang | an explicit 30 s timeout for that one test |

Result: `npm run test:unit` **787 passed / 787**, 169 files.

**`contracts:check` is cross-platform.** The generator emits LF; a Windows
checkout with `core.autocrlf` holds CRLF, so the raw string comparison reported
two stale files that git considers identical. The comparison now normalises line
endings before deciding, and `tests/generated-contracts-line-endings.test.ts`
proves both directions: an LF copy and a CRLF copy both pass, and an appended
type still fails the check. `DEEPTUTOR_CONTRACTS_OUTPUT` lets the test run the
real script against fixtures instead of the checked-in files.

**Embedding recovery.** The configured free route
`nvidia/nemotron-3.5-embed-8b:free` is still listed but answers **HTTP 504**
after the gateway's own 60-second upstream timeout (reproduced once, not
retried). `nvidia/nemotron-3.5-embed-1b:free` answers **200** in 816 ms with
2,048-dimensional vectors and `cost: 0`. On a synthetic Persian corpus (7
passages, 6 queries: exact wording, paraphrase, synonym, a maths concept, a
German→Persian cross-language query, and one unsupported question) it scores
**top-1 5/5 and top-3 5/5**, with the unsupported query at cosine 0.134 against
0.451 for the weakest supported hit — a clean separation. Production embedding
configuration was **not** changed; switching models is a re-indexing decision
(2,048 dimensions, no reused vectors), documented but not taken.

**Video runtime.** An OpenRouter asynchronous video adapter
(`openrouter_video`) and a media runner were added; see
`docs-for-user/PERSONALIZED_VIDEO_GENERATION.md` §12.2 for the lifecycle, the
price gate and the real 2-second clip (USD 0.04, played in a browser).
`ffmpeg`/`ffprobe` are still absent, TTS/image providers are still unconfigured,
and `approved_providers()` is still empty — so the narrated lesson pipeline
remains blocked, honestly and visibly.

**Frontend suite in this pass:** `typecheck` 0, `lint` 0 errors / 50 warnings,
`test:unit` 787/787, `test:node` 1,385/1,385, `i18n:check` OK, `architecture:check`
clean (934 modules), `contracts:check` OK, `build` OK, `perf:check` **fails one
route** (`/learning/reading/[workspaceId]/sessions/[sessionId]`, 1,594 KB against
a 1,160 KB budget) — pre-existing, in reading components this phase did not touch
and did not re-budget.

### Phase 4.12.3 — narrated lesson pipeline, Kanban, route budget (verified)

*Implemented and verified here:* the per-scene lesson runner
(`deeptutor/services/media/lesson_runner.py`) — every approved scene is narrated
by the TTS provider, illustrated by the image provider, then encoded in order and
validated before publication. The gate order is script → price → providers →
tools → narration → visuals → assembly, so a deployment that cannot finish a
video never pays for the parts of one. Scene duration follows the measured
narration (estimate only when it cannot be read), and the record says which was
used. The HTTP route now prefers the lesson and falls back to the single-clip
renderer **only** when narration, stills or FFmpeg are unavailable; the artifact
and the interface both carry `kind: "lesson" | "clip"`, and `clip_only` survives a
reload (it previously did not). New byte-level checks (audio/image sniffing,
WAV/MP3 duration) let the runner reject a provider's non-media response without
FFprobe. Tests: 25 new runner tests, 10 asset tests, 2 HTTP tests; the substitute
Python runner went from 67 to **114 passing**.

*Still impossible here, unchanged:* no TTS provider, no image provider, no
`ffmpeg`/`ffprobe`, and no verified per-unit price — so `run_lesson_job()` returns
`blocked: toolMissing` and no narrated lesson exists to watch. No provider was
approved, nothing was installed, and **no paid request was made** in this phase.

*Kanban, fixed properly:* the columns were never hardcoded — fourteen Persian
`kanban.*` **values** were copies of the English strings, which key-level parity
reported as 100% coverage. They are Persian now, and
`web/tests/kanban-locale-labels.test.ts` fails if any locale ships English as its
own translation. Measured catalog-wide, 2,485 of 5,998 Persian values are still
byte-identical to English (41%): the remaining translation is an owner-reviewed
programme, not a build fix.

*Route budget, fixed:* `/learning/reading/[workspaceId]/sessions/[sessionId]` went
from **1,594 KB to 1,148 KB** against the unchanged 1,160 KB budget. The cause was
a static import of the rich markdown renderer in `TextUnitView`, which pulled the
whole unified pipeline plus KaTeX, Mermaid and the syntax highlighter into every
reading session — including PDFs and EPUBs that never render markdown. It is a
`next/dynamic` import now, with a skeleton while it loads. The budget, the checker
and the threshold were not touched; the 12 KB of headroom is thin and worth
watching.

**Frontend suite in this pass:** `typecheck` 0, `lint` 0 errors / 50 warnings,
`test:unit` 787/787, `test:node` 1,390/1,390, `i18n:check` OK, `architecture:check`
clean (934 modules), `contracts:check` OK, `build` OK, `perf:check` **all nine
budgets pass**.

### Phase 4.12.4 — narration provider, abstract visuals, LGPL encoder (verified)

*Implemented and verified here:* the three stages that were missing. An LGPL v3
FFmpeg (`n9.0.2-36-g6882969ce9-20261025`, no `--enable-gpl`, no `--enable-nonfree`,
libvpx/libopus present) is installed and selected through `DEEPTUTOR_FFMPEG_DIR`;
the GPL build that was already on `PATH` is detected and refused. A
provider-independent narration layer (`deeptutor/services/narration/`) with a
cache key covering every field that changes the audio, an Azure Speech adapter
using the official real-time endpoint, per-account caching, a `PriceUnknown`
refusal instead of a zero cost, and a 20-sentence Persian evaluation corpus.
Locally rendered abstract scene diagrams (Pillow, no network, no faces). All of it
is covered by `FFMPEG_BUILD_PROVENANCE.md` and by **272 passing** substitute-runner
tests (from 114).

*The rehearsal that ran, and what it means:* `scripts/verify_narrated_lesson.py`
drove a synthetic three-scene Persian lesson through the real pipeline and
produced a genuine `WebM` (VP9 + Opus), 21.673 s, 335,307 bytes, with
`validation_level: ffprobe` and `streams_verified: true`. The narration track
there is a **synthetic tone**, recorded as `narration_synthetic: true` and
`narration_provider: "stub"`, so it is a rehearsal — **not** a narrated lesson.

*Still impossible here:* no `AZURE_SPEECH_KEY`, region, pilot enablement or
budget, so the live pilot never ran and **zero characters were billed**. The
refusal ladder (`notConfigured` → `pilotDisabled` → `budgetUnconfigured` →
`invalidConfiguration`) was verified at each step. There is no Persian voice
installed locally either (only en-US and de-DE), so Azure remains the only
Persian path. Human listening review is therefore **pending and unperformed** —
no voice has been ranked, because there is nothing to listen to.

*Two interface bugs found by exercising the gates:* a malformed region produced
`enabled: false` with an empty reason (rendered as a bare "Unavailable"), and
`pilotDisabled` / `budgetUnconfigured` had no label at all. All three now carry
their own sentence in all eight locales.

### Phase 4.12.5 — the narrator becomes a decision, and the build becomes provable

*The live pilot did not run, again, because nothing was provisioned.* All four
settings are still absent and there is no `.env` or settings entry to read. The
estimate for the entire comparison — 20 sentences × 2 voices, 2,860 characters —
is **USD 0.0429**, so the obstacle was never cost.

*One real defect fixed:* `_pilot_voice()` defaulted to `FA_IR_VOICES[0]` when the
voice setting was empty, so a lesson could ship in a voice nobody chose. The voice
is now part of the narration readiness gate (`voiceNotSelected`), which orders the
reason correctly: a switched-off pilot still reports `pilotDisabled`, because that
is the next action. `selected_voice()` also rejects an unrecognised value, so a
typo fails before a lesson is planned. 10 new tests cover the gate, the offline
comparison page and the review-pending state.

*FFmpeg provenance resolved, by evidence rather than resemblance.* The installed
binaries hash-match the archive in the immutable tag `autobuild-2026-10-25-13-00`
byte for byte, and that asset's embedded version string equals the binary's own.
The previously recorded archive hash described a file that no longer exists and
was withdrawn. The provenance document now warns that `latest` is a rolling tag
and must never be cited as the source of a specific build.

*Checks executed on this tree:* `test:unit` 787 passed / 169 files, `test:node`
1,399 passed, `typecheck` 0, `lint` 0 errors / 50 warnings, `architecture:check`
clean (934 modules), `contracts:check` exit 0, `i18n:check` OK, `build` passes,
`perf:check` all nine routes inside budget (reading session 1,148 / 1,160 KB).
Python substitute runner: **282 passed, 0 failed, 0 skipped** — still not
`pytest`, which remains uninstalled.

*Unchanged blocker:* the narrated lesson needs an Azure resource and a listening
decision. Phase 4.12.6 cannot produce one without them.

### Phase 4.12.7 — the narrator is a table, and the pilot prices its own plan

*The owner's decision replaced the export.* Three locales now have a recorded
narrator (`fa-IR-DilaraNeural`, `de-AT-IngridNeural`, `en-US-JennyNeural` for both
`en` and `en-US`), resolved by key in `deeptutor/services/narration/voices.py`.
Nothing returns a tuple's first element, so adding a voice to a list cannot change
which voice ships. `de` is deliberately **unmapped**: standard German is not
Austrian German, and no `de-DE` voice has been chosen, so German narrates nothing
and says why rather than borrowing `de-AT`.

*The plan grew and the estimate followed it.* `scripts/azure_speech_pilot.py` now
plans 26 requests — the 20-sentence Persian corpus plus three synthetic samples
each for `de-AT` and `en-US` — at **1,806 characters, USD 0.0271**. The gate uses
the plan's own character count, so a group added without updating the estimate
still cannot exceed the USD 0.10 ceiling.

*Voice availability is now asked of the resource.* A read-only catalog read
(`--check-voices`) reports `ok`, `missing` or `locale_mismatch` per voice before
any billable request. A `de-AT` voice served under `de-DE` is refused, because
"present" is not "correct".

*Two defects found by wiring it up.* Readiness resolved the recorded default while
the router read the raw environment variable, so the stage could report approved
with a narrator the job could not build; both now call one function. And a single
shared override for one language used to withdraw the narrator for the others;
the override is now filtered to the locale it names.

*Checks executed on this tree:* Python substitute runner **325 passed, 0 failed,
0 skipped** (from 300; the new `test_narration_voices` module adds 25).
`typecheck` 0, `test:node` 1,399 passed, `test:unit` 787 passed / 169 files,
`contracts:check` 0, `architecture:check` clean (934 modules), `i18n:check` OK,
`lint` 0 errors / 50 warnings, `build` passes. `pytest` remains uninstalled, so
this is still the substitute runner, not pytest.

*Still blocked, still zero spend:* all four Azure settings are absent from the
process, from both persisted registry scopes, and from any `.env`. The pilot did
not run, no sample exists, and no voice was evaluated. `--estimate-only` exits 0
without contacting anything; a real run exits 2 naming the four missing settings.

### Phase 4.12.6 — the credential is absent, so the harness was rehearsed instead

*The owner reports a `swedencentral` resource and KEY 1; this machine has
neither.* All five settings are absent from the process environment, from the
persisted `User` scope and from the persisted `Machine` scope, and there is no
`.env` or settings entry to read instead. That rules out the benign explanation
(a variable exported after the host process started) and leaves only "it was never
installed here". **No request was made and zero characters were billed**; the
script exits 2 naming all four missing settings.

*The whole 40-request path was therefore rehearsed against a local stand-in*, so
that the owner's one real run is not the first execution of the code:
40/40 files, 188.4 s of stand-in audio, `$0.0429`, every request on
`/cognitiveservices/v1` with `application/ssml+xml` and a parsed SSML body, both
voices, `xml:lang` `fa-IR`, and a page with 40 players and no network reference.
That proves orchestration, request shape, manifest arithmetic and the page. It
proves nothing about Azure, and the artefacts are not a listening comparison.

*Two hardening changes the rehearsal exposed.* The pilot budget is now
**clamped** to a hard `PILOT_CEILING_USD = 0.10` rather than trusting the
configured value — the script's own example said `1.00`, which would have
authorised 23× the approved ceiling for a four-cent run — and the manifest now
records **which host** produced the audio, labelling a non-Azure endpoint and
printing that warning on the page. A rehearsal had been indistinguishable from a
real pilot, which made it usable as false evidence for a voice decision.

*Tests:* 13 new cases in `tests/services/test_narration_pilot.py` cover the runner
end to end, including refusals that must happen before the first billable call.
Substitute runner total **295 passed, 0 failed, 0 skipped** (not `pytest`).

*Still the same blocker:* a resource, a key, and a listening decision.
