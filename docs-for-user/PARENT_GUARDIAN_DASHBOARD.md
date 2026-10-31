# Parent / Guardian Dashboard (Phase 4.10)

Working name: SmartBookTutor. This document records what Phase 4.10 actually
implemented, what it reuses from the existing multi-user layer, what it
deliberately refuses to do, and what is still blocked on an owner decision.

## 1. What already existed

Phase 4.10 did not start from zero. The repository already shipped an
administrator-driven guardian mechanism:

| Capability | Where | Reused? |
| --- | --- | --- |
| Relationship records (`data/system/guardians.json`) | `deeptutor/multi_user/guardians.py` | **Extended**, not replaced |
| Administrator authorization / revocation | `POST/DELETE /api/multi-user/guardians` | Unchanged |
| Guardian report (materials, book permission, grant summary) | `GET /learners/{id}/guardian-report` | Unchanged |
| Material assignment (read-only, admin-approved catalogue) | `PUT /learners/{id}/materials` | Unchanged |
| Learning restrictions (age band, upload, surfaces, extensions) | `GET/PUT /learners/{id}/restrictions` | Unchanged |
| Guardian self-service revoke | `GET /api/multi-user/me/guardianships` | Unchanged |
| Guardian audit helper | `log_guardian_action()` | Reused |
| Lock + atomic-write JSON persistence | `deeptutor.services.file_io.atomic_write_text` | Reused |

The gaps were narrower than "no dashboard": an administrator could link two
accounts, but there was no learner consent, no progress view for a guardian, no
feedback channel and no way for a learner to see who had access to them.

## 2. Relationship lifecycle

```
(no record) --request--> pending --learner accepts code--> active --revoke--> history
                    |                       |
                    +--decline/withdraw/expiry/5 wrong codes--> history
```

* **`pending`** is created by the *guardian* (`POST /api/multi-user/guardian-links`
  with the learner's account id). It grants nothing: `guardian_can_access()`
  requires `status == "active"`, so requests, materials, restrictions and
  feedback all return `403` while a link is pending.
* **`active`** is created only by the learner submitting the invitation code
  from their own authenticated session, or by an administrator linking the
  accounts. Administrative linking supersedes a pending request for the same
  pair.
* **History**: revocation is a timestamp (`revoked_at`, `revoked_by`,
  `revocation_reason`), not a status, so an old record can never be re-activated.

### Invitation codes

| Property | Implementation |
| --- | --- |
| Generation | `secrets.token_urlsafe(32)` — 256 bits |
| Storage | SHA-256 hex only; the raw code is returned once to the requester |
| Comparison | `hmac.compare_digest` |
| Lifetime | 72 hours (`LINK_CODE_TTL_HOURS`) |
| Attempts | 5 wrong codes destroys the invitation |
| Fan-out | one open request per guardian/learner pair; re-requesting rotates the code |
| Ceiling | 5 open requests per account (`MAX_OPEN_REQUESTS_PER_ACCOUNT`) |
| Accept/decline scope | the learner named on the record; another account gets `400` |

Possession of a code is **not** treated as proof of guardianship. It only proves
the two accounts exchanged a secret; the learner's acceptance is the
authorization act. A code typed into another learner's session cannot accept a
request addressed to someone else.

### Self-service permission ceiling

A guardian may request `view_reports`, `assign_materials` and
`manage_restrictions` — never `reset_credentials`, which can lock the learner out
of their own account. Credential reset remains administrator-only, and the
request endpoint answers `400` naming the administrator restriction.
`view_reports` is the default request because it is the smallest useful scope.

## 3. Persistence and concurrency

Relationships stay in the single authoritative file the existing code already
used, `data/system/guardians.json`, written under `_GUARDIANS_WRITE_LOCK` with an
atomic replace. Every mutation re-reads the file inside the lock, so two
simultaneous acceptances cannot both activate a record, and a race between a
revocation and an acceptance resolves to one winner.

Feedback is one JSON document per learner:
`data/system/guardian_feedback/<learner_id>.json`, written under a module lock
with the same atomic replace. A learner reading their inbox and a guardian
writing a note serialise on that file, so there is no lost update.

Unreadable feedback raises `FeedbackStorageError` and the endpoint answers
`503` — an unreadable inbox is never presented as an empty one, and a guardian is
never told a note was delivered when it was not.

Both paths are single-node, like the rest of the account layer (`users.json`,
`grants/`). This is not a multi-node design and does not claim to be one.

## 4. Backend endpoints added

All are mounted under `/api/multi-user` and require authentication.

| Method | Path | Who | Notes |
| --- | --- | --- | --- |
| `GET` | `/me/learners` | guardian | active learners + own open requests |
| `POST` | `/guardian-links` | guardian | creates pending, returns code once |
| `GET` | `/me/guardian-links` | learner | who has access + requests waiting |
| `POST` | `/guardian-links/{id}/accept` | learner | code → active |
| `DELETE` | `/guardian-links/{id}` | learner or guardian | decline/end (learner) or withdraw (guardian, pending only) |
| `GET` | `/learners/{id}/progress` | guardian (`view_reports`) | aggregate learning state |
| `GET` | `/learners/{id}/feedback` | guardian (`view_reports`) | **own** notes only |
| `POST` | `/learners/{id}/feedback` | guardian (`view_reports`) | one note |
| `GET` | `/me/feedback` | learner | own inbox, including after revocation |
| `POST` | `/me/feedback/{id}/acknowledge` | learner | idempotent |

**No administrator bypass.** The new endpoints check the relationship directly
and do not accept the `is_admin` shortcut the older report uses, so an operator
cannot read a learner's progress or write to their inbox without the learner's
consent. Administrators keep the existing account report, which is a different
capability with its own audit trail.

### Progress metrics and their source

`GET /learners/{id}/progress` runs inside the **learner's** identity context
(`user_context`), so every store resolves to that learner's workspace; the
caller's id is never used as a path.

| Section | Source | Fields |
| --- | --- | --- |
| `sessions` | per-user chat history store | `recent_count` over a 200-session window, `truncated`, `active_last_7_days`, `last_active_at` |
| `mastery` | `LearningStore.list_topic_snapshots(status="active")` + `learning.policy.map_summary` | per topic: mastered / learning / not started / total, `complete`, `due_reviews`, `session_count`, `updated_at`; capped at 20 topics with `truncated` |
| `journal` | learning journal | mission topic, mission level, `has_session_note`, `insight_count`, `updated_at` |

Each section is read independently and a failing source is listed in
`unavailable` with its metric **omitted**. A missing record and a zero are
different facts, and the UI renders "could not be read", never `0`.

Deliberately absent: session titles, message text, journal `why` text, saved
insight bodies, uploaded document contents, knowledge-base contents, memory, and
any other account. A guardian relationship is not a reading window into the
learner's schoolwork.

A disabled learner returns `409` after the scope check, so an unrelated account
still receives the plain `403` and cannot probe account state.

## 5. Feedback

* One note is `id`, `guardian_user_id`, `learner_user_id`, `relationship_id`,
  `message` (1–2,000 characters, control characters rejected), `created_at`,
  `acknowledged_at`.
* A guardian reads **only their own** notes; the inbox belongs to the learner.
* The learner acknowledges; acknowledgement is idempotent and only the addressed
  learner can do it (`404` otherwise).
* Notes are not linked to scores, mastery, grades or conversation records, and
  cannot change them. There is no attachment, no message thread and no delivery
  channel outside the product.
* Ending the link stops new notes but keeps delivered ones with the learner.
  Deleting an account removes its inbox and the notes it authored.
* Audit records `guardian_feedback_send` with the feedback id only — never the
  message text.

## 6. Parental controls: what is real

| Control | Effect | Where enforced |
| --- | --- | --- |
| Assign approved reading materials (read-only) | changes the learner's shared-book permission | server (`set_book_permission`) + existing read gates |
| Age band | drives the learning policy shown to the tutor | `learning_access.py` |
| Allow/deny learner uploads | uploads rejected when false | `assert_learning_material(upload=True)` |
| Allowed surfaces | chat/reading routes denied when not listed | `assert_learning_surface` (`require_learning_surface` guard) |
| Reading extensions | only listed extensions are available | `allowed_reading_extensions()` |

These already existed and were already enforced server-side; Phase 4.10 did not
weaken or re-implement them, and the existing tests still pass.

**Not implemented:** setting a learner's study goal or mission, blocking the
learner's access, locking the account, or monitoring private content. There is no
owner-approved policy for a guardian writing the learner's mission, and turning
a goal into a restriction would require enforcement that does not exist. Both are
recorded as decisions below rather than shipped as decorative controls.

## 7. Privacy boundaries

| Data | Guardian with `view_reports` | Learner |
| --- | --- | --- |
| Progress counts, mastery, mission topic/level | yes | yes |
| Chat titles / message text | **no** | yes |
| Journal notes, insight bodies, "why" | **no** | yes |
| Uploaded documents, knowledge bases, memory | **no** | yes |
| Feedback they wrote / received | own notes | own inbox |
| Another guardian's notes | **no** | yes (they were addressed to the learner) |
| Another learner | **no** | — |

The Phase 4.9 commerce screens and the administrator console are untouched.

## 8. Localization

69 new strings plus 4 plural variants (`_one`/`_other` in `en`, `de`, `de-AT`,
`fa-IR`, `zh`; `_few`/`_many` additionally in `pl`, `uk`). Four of the strings
belong to the confirmation dialogs that guard ending access and declining a
request, which use the existing `ConfirmDialog` (cancel takes initial focus).

| Locale | New values | Notes |
| --- | --- | --- |
| `en` | 69 + 4 | source text |
| `fa-IR` | 69 + 4 | genuine Persian; total 1,597 translated values (28.2%) |
| `de` | 69 + 4 | "Betreuungsperson", "Lernpfad", "Rückmeldung" |
| `de-AT` | 69 + 4 | identical to `de` except four feedback strings, where Austrian usage says "Feedback" rather than "Rückmeldung" |
| `zh` | 69 + 4 | file-level parity requires the same keys |
| `pl` | 69 + 4 + 2 | plus `_few`/`_many` |
| `uk` | 69 + 4 + 2 | plus `_few`/`_many` |
| `fr` | 0 | knowingly partial catalog; these 73 values fall back to English |

The page uses logical utilities only (`ms-*`, `me-*`, `text-start`), labelled
inputs, `aria-live` status text, `role="alert"` errors, and text rather than
colour alone for mastery. Dates go through `formatDate(…, locale)`.

## 9. Test evidence

Commands actually run, with the tooling that is installed here:

| Command | Result |
| --- | --- |
| `python -m compileall -q deeptutor/multi_user deeptutor/api/routers/guardian.py` | exit 0 |
| `PYTHONPATH=. python <harness> tests/multi_user/test_guardian_dashboard.py` | **14 passed, 0 failed** |
| `… test_guardians.py` | **7 passed, 0 failed** |
| `… test_learning_policy.py`, `test_account_presets.py`, `test_identity_and_paths.py`, `test_role_normalization.py`, `test_request_identity_isolation.py`, `test_learner_profile.py`, `test_ui_language_scoping.py` | **91 passed, 0 failed** |
| `… test_commerce_entitlements.py`, `test_commerce_api.py` | **31 passed, 0 failed** |
| `node web/scripts/i18n_parity.mjs` | exit 0 (`OK`) |
| `python <i18n runner> tests/i18n/test_*.py` | **79 passed, 0 failed** |
| `node --test` (type-stripped) `guardian-display`, `locale-direction`, `commerce-display` | **5 + 9 + 7 passed, 0 failed** |

Covered by the new tests: pending grants nothing; single-use codes; only the
addressed learner can accept; wrong-code cap destroys the invitation; expiry;
self-link refusal; indistinguishable answer for unknown/non-learner targets;
learner-declined revocation is immediate; cross-learner and cross-guardian IDOR;
administrator has no bypass; real progress with private text excluded; feedback
ownership, acknowledgement and retention after revocation; validation and `503`
on storage failure; disabled learner `409`; account deletion cleanup; codes and
note text absent from the audit log.

**Not run — no tooling in this checkout, nothing installed:**

* `pytest` (absent) — including `test_learning_surface_map.py`,
  `test_resource_authorization_isolation.py` and `test_account_revalidation.py`,
  which need fixtures (`method`, `path`, `caplog`, `nested_router`) and
  `monkeypatch.setitem` that the stand-in harness does not provide. They were not
  executed and no result is claimed for them.
* `npm run typecheck`, `lint`, production `build`, `vitest`, Playwright — no
  `node_modules`.
* Any browser or RTL rendering check. The new `/guardian` page is **not
  typechecked and not rendered**; its correctness beyond review rests on the
  catalog tests and the checked pure helpers.
* PostgreSQL-dependent work. The Phase 4.7 `pg_hba.conf`/`trust` follow-up was
  never confirmed by the owner, so nothing that touches the database was run.
  This phase needed no database.

## 10. Outstanding owner decisions

1. **Guardian verification.** The product proves two accounts agreed; it does not
   and cannot prove anyone is a legal guardian. Whether to require
   administrator review, identity documents or a school-issued code is an owner
   (and legal) decision.
2. **Young learners.** A learner who cannot meaningfully consent cannot accept a
   request. The current flow assumes the learner operates their own account;
   administrator-assisted linking is the existing fallback. Whether that is
   acceptable for minors is undecided.
3. **Dispute and termination policy.** A learner can end access unilaterally; a
   guardian whose access was ended has no appeal path. Whether there should be
   one is undecided.
4. **Guardian-set goals.** Writing the learner's mission/goal requires a policy
   for who may change it, whether the learner can reject it, and what enforces it.
5. **Notification channel.** Codes are shown once in the UI and must be passed on
   out of band. Email/SMS delivery would need an approved provider (the Phase 4.3
   provider-approval list is empty).
6. **Retention.** Feedback lives until the learner or guardian account is deleted.
   A retention window is a policy decision.
7. **Commerce (unchanged from 4.9).** Provider, plans, prices, currencies,
   intervals, cancellation/refunds, tax/VAT and legal terms are still unapproved,
   so checkout remains explicitly closed.
8. **PyMuPDF / Artifex licence** remains a separate, unresolved commercial
   decision. This phase did not touch it or the production PDF backend default.

## 11. Verdict

| Capability | Status |
| --- | --- |
| Consensual guardian ↔ learner relationship | **Implemented and tested** |
| Learner visibility and immediate revocation | **Implemented and tested** |
| Guardian dashboard with real progress | **Implemented and tested** (backend); UI **unrendered/untypechecked** |
| Privacy boundary (no transcripts/documents) | **Implemented and tested** |
| Feedback channel | **Implemented and tested** (backend); UI unrendered |
| Existing controls (materials, restrictions) | **Pre-existing, unchanged, still tested** |
| Goal setting / restrictive controls | **Not implemented** — owner policy missing |
| Guardian verification / legal compliance | **Not claimed** |
| Commerce, video (4.12) | **Not started** |
| Structured practice request (added in 4.11) | **Implemented and tested** — see below |

**Phase 4.10 verdict: partially complete.** The consent model, dashboard data,
privacy boundary, feedback and audit behavior are implemented and verified by
backend and catalog tests. The frontend page exists but has never been compiled
or rendered in a browser, and three required policies (guardian verification,
young-learner consent, goal controls) remain owner decisions.

## 12. Update from Phase 4.11 — structured practice request

Phase 4.11 added one optional field to the existing feedback channel and nothing
else to the guardian experience. `POST /api/multi-user/learners/{id}/feedback`
now accepts `focus_path_id` (max 128 characters, `[A-Za-z0-9_-]` only) alongside
the note. It turns a note into a **structured request for extra practice on one
learning path**, recorded as `kind: "practice_focus"`.

Boundaries, all enforced server-side and covered by tests:

- The same active `view_reports` relationship is required; a pending or revoked
  relationship cannot send one, and the learner can still revoke at any time.
- The field is validated separately from the message. The note's prose is never
  parsed, so a guardian cannot phrase an instruction that the system executes.
- The adaptive engine re-checks the relationship **when it reads the request**,
  and only counts a path that is still one of the learner's own active paths. A
  revoked relationship's request stops counting immediately while the note stays
  in the learner's inbox, as before.
- The request only changes which path the learner's next recommendation names; it
  cannot alter mastery, a grade, a threshold or exercise difficulty, and it is
  shown to the learner as "A guardian asked for extra practice on this topic".
- `guardian_focus_request` is written to the guardian audit log with the feedback
  id and path id. The note text is still never logged.

Notes written without the field keep exactly their previous record shape, so
existing inboxes and the Phase 4.10 tests are unaffected. Documents created
before this phase gain nothing retroactively — a guardian must send a new request.

Details of how the recommendation engine consumes the signal:
`docs-for-user/ADAPTIVE_LEARNING.md` §6.

## Phase 4.12.8 — closing the page gaps, and rendering it

The HTTP surface needed no change. Three defects were in the page, and all three
were the kind that reads correct and behaves wrong:

1. **An open invitation could not be withdrawn.** `GET /me/learners` returns the
guardian's unanswered requests and `DELETE /guardian-links/{id}` cancels one, but
the page kept only the confirmed learners and dropped `pending`. A guardian who
mistyped an account id had no way to clear it, and at the server's limit of five
open requests the form began refusing new ones with no recovery in the UI. The
holds are now listed with the expiry the server issued and the permissions asked
for, and can be withdrawn behind a confirmation. Only a `pending`, unrevoked record
offers the button: an active link is ended by the learner, not cancelled by the
person who asked for it, so the action is never shown where the server would
refuse it.

2. **An unreadable inbox erased a readable progress report.** The two reads were
combined with `Promise.all`, so a `503` from the note outbox threw away progress
data that had already arrived, and the panel then said "No learning activity has
been recorded" — the one claim this dashboard is not allowed to make. They are now
settled independently: progress survives a broken outbox, and the outbox renders
"Your notes could not be loaded" instead of an empty list. Empty and unknown stay
distinguishable for the two sources separately.

3. **The learner half was chosen by inference.** The page decided it was showing a
learner when a learning policy had loaded. A learner whose policy failed to load
was therefore shown the guardian view and could not reach the consent screen that
tells them who has access to their learning. The decision now reads the server's
`preset` (`GET /api/auth/status`), falling back to the policy only for an older
payload. Inferring a role from a side effect is exactly how a consent surface
disappears from the person who needs it.

`web/lib/guardian-display.ts` holds all three decisions as pure functions:
`linkIsWithdrawable`, `mergeLearnerSources`, `viewerRole`.

**What was verified.** `npm run typecheck` 0 errors; `npm run build` passes;
`npm run test:node` 1,402 passed (three new display tests); `npm run test:unit`
790 passed across 170 files, including a new rendered component test
(`web/tests/guardian-dashboard.spec.tsx`) that drives the real page against a mocked
API: it withdraws a pending invitation and asserts the active link is untouched,
shows progress while the inbox fails, and renders the consent half for a learner
`preset`. The `.tsx` files are now inside the typecheck and build, not outside
them.

**Browser pass.** The production build was served on a local port and
`/guardian` was loaded in a real browser: the page rendered in its signed-out
state with the expected "The request could not be completed" alert (no backend was
running), no client exception, and the link form and empty-state copy in place.
This is a rendering check, not an authenticated journey: no guardian or learner
session with real records was driven in the browser.

**Still open.** Guardian identity verification, consent rules for young learners,
and guardian-set goals or restrictions remain owner decisions and are unchanged.
`fr` carries no guardian translations, so the page falls back to English there.
Nothing was staged, committed, published or deployed.

## Phase 4.12.9 — the learner's side of the link, driven with real accounts

Phase 4.12.8 ended on an open question: could a learner find what a guardian asks
them for? The answer was no, and the flow was uncompletable without it.

**The mechanism, as it actually exists.** A guardian calls
`POST /api/multi-user/guardian-links` with the learner's account id and a
permission list. The server creates a `pending` relationship, stores only a hash of
a one-time code, and returns the code in that response — once. The learner finds
the request in `GET /api/multi-user/me/guardian-links`, and only their own
authenticated `POST /api/multi-user/guardian-links/{id}/accept` with that code
moves the record to `active`. The invitation expires on the timestamp the server
issues; after five wrong attempts the record is dropped; the learner can decline or
end access at any time, and the guardian can withdraw an unanswered request.

**The missing step.** The account id was already returned by
`GET /api/auth/status` as `user_id`, but the only place the interface used it was
as an avatar seed. The guardian's form said "Ask the learner for their account id"
and no page displayed it, so a guardian could only proceed if the learner happened
to read it out of the API. The learner half of `/guardian` now shows the id, with a
copy button and text that states the limits of sharing it: it lets a guardian *ask*,
nothing becomes visible until the learner enters their code, and access can be ended
at any time. The value is `u_` plus 32 hex characters — opaque, not derived from the
username or email — and it is shown only to the account that owns it. No endpoint,
lookup or account-enumeration surface was added.

**A second defect, found by driving the page.** Every 4xx produced the same
"The request could not be completed." A mistyped invitation code — the most likely
failure in this flow — a full queue of open requests, an id belonging to an
administrator, and the already-authorized case were indistinguishable, and none
told the user what to do. `guardianErrorMessageKey({status, action})` in
`web/lib/guardian-display.ts` now names each case, using the failed action because a
`400` means "wrong code" on `accept` and "not a learner account" on `link`. The
server's English detail string is deliberately not passed through: this page is
translated, and a Persian learner should not meet an English sentence.

**What was verified, in a browser, against a real backend.** The backend ran with an
isolated `DEEPTUTOR_HOME`, so it had its own empty `data/` tree and its own account
store; the deployment's users were untouched and no database authentication was
changed. An admin, a learner (`preset: learner`) and a guardian were created through
the real API, and the journey was driven in Chromium with both accounts signed in at
once in separate browser sessions:

- the learner's consent page showed the id, and `Copy` produced `Copied`;
- the guardian's request returned a code displayed once and listed the hold with
  its expiry and the `view_reports` scope;
- before consent the guardian saw no learner card and no progress at all;
- a wrong code produced the specific message and left the request open;
- the correct code produced "Access confirmed.", the guardian appeared under
  "People with access", and the guardian's reload showed the learner, "Linked
  since", the scope, and "No learning activity has been recorded" (accurate for a
  fresh account, and not a `0%` claim);
- a note sent from the guardian reached the learner's inbox as `1 new`, and
  "Mark as read" became "Acknowledged";
- requesting an administrator's id answered "That account cannot be linked as a
  learner.";
- the learner ending access removed the learner from the guardian's view on reload;
  the learner kept the note, which is the documented behaviour.

**Localization.** Six new keys in all seven maintained catalogs. The panel was
rendered in English, `fa-IR` (RTL, fully translated, no English left in the panel)
and `de-AT`. Two of my own mistakes were caught by the suite rather than shipped:
the localized heading had been written as the *key* in the six non-English files,
so it could never resolve, and the German copy used formal address while the
catalog is informal throughout — `german-locale-quality.test.ts` rejected
`Prüfen Sie` and passes with `Prüfe`.

**Still open.** Unchanged from Phase 4.10: guardian identity verification, consent
rules for young learners, and guardian-set goals or restrictions are owner
decisions, and a shared code proves contact rather than guardianship — the interface
does not claim otherwise. `fr` carries no guardian translations, so the page falls
back to English there. The browser pass used a local isolated backend rather than a
deployment, and no screenshot was captured.
