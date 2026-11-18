# Phase 4.43 — Production AI Provider Decision Brief (vendor-neutral)

Status: **decision support only.** No provider is selected, approved or
configured. Production LLM generation remains NOT AVAILABLE.

## 1. Current provider interfaces

Two independent gates, both in the learning layer:

| Surface | Gate | Approved values | Production |
| --- | --- | --- | --- |
| Course structure/lessons | `course_factory/generator.py` (`DEEPTUTOR_COURSE_FACTORY_PROVIDER`) | `deterministic-test-fake`, `configured-llm` (needs an approved model + language set) | none → `provider_not_approved` |
| Practice drafts | `question_drafting.py` (`DEEPTUTOR_QUESTION_DRAFTING_PROVIDER`) | same | none → `provider_not_approved` |

Both refuse the deterministic generator in production
(`test_provider_in_production`). Neither falls back to an unapproved model.
Chat itself calls no provider: the practice card renders persisted items.

## 2. Operations that need generation

- Course structure (modules/objectives/concepts) from a source.
- Lesson bodies per module.
- Practice drafts (prompt, options, correct label, explanation) grounded in
  cited pages.

## 3. What can stay deterministic

- Evidence selection, page capping, quote verification.
- Item validation (`practice_authoring.validate_item`) and the choice contract.
- Grading, mastery, adaptive selection, SRS — all policy, no model.

## 4. Source data that would be sent

Only the resolved pages of one pinned document: page text (capped at
`MAX_PAGES = 3` for practice), the concept name, and the objective text. No
learner identity, no assessment history, no other learner's data.

## 5. Privacy exposure

Source documents are user-uploaded and may contain personal or licensed
material. Sending page text to a third party is a data-processing decision the
product owner must make explicitly; it cannot be inferred from a vendor's
marketing.

## 6–7. Cloud vs local architecture

- **Cloud API**: fastest to integrate, per-token cost, residency depends on the
  provider/region and on retention settings; requires a DPA decision.
- **Local/self-hosted model**: no third-party transfer, higher operational cost,
  weaker structured-output reliability, needs GPU capacity and versioning.
- A hybrid (local for private sources, cloud for public) is possible but doubles
  the validation and evaluation surface.

## 8. Structured output

Generation must return strict JSON matching the existing pydantic schemas
(`extra="forbid"`). Provider-native JSON modes help but are not sufficient:
the server must validate, and it already re-validates every item and checks each
quote against the cited page. Any adapter must feed that path, never bypass it.

## 9. Streaming

Not required. Course and draft generation are batch operations with progress
events; the existing code path does not stream partial items to the browser.

## 10. Timeouts and retries

The drafting gate already supports bounded retries and reports
`provider_unavailable` rather than fabricating content. An adapter must map
provider errors onto those codes and must not retry into duplicate drafts.

## 11. Secrets

Server-side only, injected as environment/secret values; never in the browser,
never in a project file, never logged. No credentials were added in this phase.

## 12. What must remain provider-independent

Identity resolution, evidence selection and verification, page capping, item
validation, approval lifecycle, revision pinning, grading, mastery, adaptive
policy and SRS.

## 13–15. Decisions the product owner must make

1. Whether source page text may leave the deployment at all.
2. Which jurisdiction/retention guarantees are contractually required (EU
   hosting alone is not a GDPR guarantee).
3. Acceptable cost per course and per draft, and the latency budget.
4. Which model family, and how its output quality is evaluated before enabling
   it for real learners.
5. Who approves enabling generation in production, and how it is rolled back.

Until those are answered, production generation stays unavailable and the
deterministic provider stays confined to tests.
