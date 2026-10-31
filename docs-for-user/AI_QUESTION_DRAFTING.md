# AI question drafting (Phase 4.16)

Learners can ask for multiple-choice practice-question **drafts** grounded in a PDF
they can read. They review and edit every draft, and approve the ones they want
into Adaptive Practice. **Live generation is off.** No generation provider has been
approved for this feature, so the UI explains that and offers manual authoring
instead. Everything below the provider gate is built and tested with a
deterministic test generator only. That proves the workflow, not question quality.

## Where it lives

| Part | Location |
|---|---|
| Domain: gate, source resolution, prompt, validation, review, approval | `deeptutor/learning/question_drafting.py` |
| Draft records (owner-scoped, on the learning-path aggregate) | `QuestionDraft`, `QuestionDraftBatch` in `deeptutor/learning/models.py`; persisted by `LearningStore._dump_state` |
| HTTP | `/api/mastery-paths/practice/drafting/*` and `/drafts*` in `deeptutor/api/routers/mastery_practice.py`. Mounted only when the `mastery` module is enabled, behind the learning-surface guard (auth + adults-only). |
| Shared publish rules | `practice_authoring.add_item_in_tx`, the same path hand-written questions use |
| Review UI | `web/components/learning/QuestionDrafts.tsx`, inside Adaptive Practice |
| Notebook entry | Dito's selection menu → "Create practice questions" (`NoteEditor.tsx`) |

There is no second question bank, scheduler, notebook or provider registry. A
draft is not a `PracticeItem`. Only approval creates one, through the same
validation, limits and duplicate check as manual authoring, and it is marked
`origin: learner_approved_ai_draft`.

## Flow and guarantees

1. **Source.** The learner picks 1–3 pages of a knowledge-base PDF, or selects text
   in a Notebook block nested in a clip that links to a KB PDF page. The server
   resolves the PDF through the learner's own KB access, pins its SHA-256 digest
   and extracts the page text itself. Client text, page numbers and owner ids are
   never trusted. A block without a single PDF source is refused
   (`source_no_provenance`).
2. **Generate.** Only on an explicit click, with a client request id that makes
   retries idempotent. Page text goes to the generator inside fenced `<source>`
   blocks, marked as untrusted data. A page can't close the fence. The generator
   has no tools.
3. **Validate.** Each proposed question gets:
   - a strict schema check (unknown fields such as `mastery` or `approved` are refused);
   - 2–4 options with exactly one correct and no duplicates;
   - exactly two hints that don't reveal the answer;
   - a known difficulty and the requested language;
   - a policy-leak check;
   - evidence: every quote must appear on a selected page of the pinned
     version. A page number the model names on its own is never a citation.

   Rejected questions are counted by code. Nothing is stored until the whole
   response has been checked, so a cancelled request leaves no trace.
4. **Review.** Every draft is labelled "AI-generated draft — not yet verified". The
   owner sees the proposed key, explanation, hints, objective and quoted evidence,
   with a link to the cited page image. Edits are revalidated and versioned.
5. **Approve, reject or delete.** Approval does the following:
   - re-resolves the source (a changed or revoked PDF marks the draft
     `stale_source` and refuses);
   - re-checks every citation and the question;
   - publishes the item and closes the draft in one transaction.

   Approving twice returns the same item. Approval records no attempt, evidence,
   mastery or review change. Rejected and stale drafts never reach practice.
6. **Practice.** The item is ordinary Adaptive Practice. Its key, explanation and
   hint texts stay hidden until the learner answers or asks for a hint, and
   `grade_interaction` remains the only grading authority.

## Provider gate

Generation is enabled only by an operator setting
(`DEEPTUTOR_QUESTION_DRAFTING_PROVIDER`):

| Value | Effect |
|---|---|
| unset (default) | disabled: `provider_not_approved` |
| `deterministic-test-fake` | the test generator. Refused in production, both at runtime and by the production preflight. |
| `configured-llm` | the shared LLM factory (`deeptutor.services.llm.complete`: same provider registry, egress allowlist and retries), **only if** `DEEPTUTOR_QUESTION_DRAFTING_APPROVED_MODEL` equals the configured model **and** `DEEPTUTOR_QUESTION_DRAFTING_LANGUAGES` lists the approved languages |
| anything else | disabled: `provider_unknown` |

A configured chat model is not an approved one. Switching the model disables
drafting (`approved_model_mismatch`). There is no fallback.

### Before activating a real provider (owner decision, not done in Phase 4.16)

1. Choose the provider and model, and confirm the account's data-processing terms
   cover learners' private PDFs.
2. Approve the provider in the egress allowlist (`approved_providers`) through the
   normal security review. Don't loosen the allowlist for this feature alone.
3. Evaluate drafts on synthetic and owner-approved documents in each language you
   intend to enable, with native reviewers. Persian must not be judged with
   `qwen2.5:7b-instruct`. Check ambiguity, distractors that are also correct,
   unsupported explanations, revealing hints and citation support.
4. Set the three variables above, restart, and confirm `GET
   /api/mastery-paths/practice/drafting/status` reports the expected model and
   languages.
5. Keep human approval mandatory. Nothing in this design auto-publishes.

## Tests

- `deeptutor/learning/tests/test_question_drafting.py`: gate, validation codes,
  injection, provenance, stale sources, idempotency, cancellation, timeouts,
  approval without learning-state change, and the HTTP boundary.
- `tests/multi_user/test_question_drafting_isolation.py`: cross-account isolation
  and the adults-only gate.
- `web/tests/question-drafts.spec.tsx`, `web/tests/question-draft-display.test.ts`:
  UI states, editing, approval, rejection, stale warning, RTL, and catalog coverage.

Translations of the new strings in de, de-AT, fr, fa-IR, pl, uk and zh were
written without native review.
