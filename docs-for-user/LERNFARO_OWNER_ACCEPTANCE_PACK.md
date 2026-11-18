# Lernfaro — Owner Acceptance Pack

**Product:** Lernfaro
**Description:** AI-Powered Personalized Learning Platform
**Phase:** 4.55 — Final visual acceptance, full regression and owner handover
**Date:** 2026-11-11
**Status:** Engineering acceptance complete for the items recorded in
`PHASE_4_55_LERNFARO_FINAL_ACCEPTANCE_REPORT.md`. Owner acceptance **NOT STARTED**.

> **Brand transition note.** Previously branded SmartTutor. This pack supersedes
> `docs-for-user/SMARTTUTOR_OWNER_ACCEPTANCE_PACK.md`, which is kept unchanged as
> a historical record. The signed license product claim `SmartTutor` is frozen
> for compatibility and is not a brand.

---

## How to use this pack

This document is for the **product owner**. Engineering has prepared and
verified everything it can locally and has deliberately not performed any step
below. Every owner field starts as `NOT TESTED` and must be filled in by the
owner.

Rules:

- Use test-only licenses and synthetic or non-confidential source documents.
- **Never paste a real API key into a report, screenshot, ticket or chat.** The
  provider key belongs in Settings > Language models only.
- Do not run these steps against the developer's existing data store.
- Do not publish or announce the product; public launch is blocked until
  trademark clearance and the owner decision below.
- Record the exact model you used. "A cloud model" is not a test record.

### Supported providers — check the installed catalog first

Configure providers only through **Settings > Language models**, and only for
provider families that the installed catalog actually offers (OpenAI-compatible
endpoint, Anthropic API, Azure OpenAI, and any other adapter shipped in your
module set). **Claude.ai subscription login and ChatGPT subscription sharing are
not supported API integrations** and must not be tested as if they were.

---

## A. Installation, provisioning and licensing

| # | Step | What to do | Expected result | Owner result |
|---|------|------------|-----------------|--------------|
| 1 | Fresh installation | Install the release candidate into a clean `DEEPTUTOR_HOME` and start it | App starts; browser title and header read **Lernfaro** | NOT TESTED |
| 2 | Administrator bootstrap | Create the first administrator with the one-time bootstrap token | Administrator created; token consumed | NOT TESTED |
| 3 | License activation | Paste the signed license bound to this installation id | Status `valid`; organization, plan and installation id correct | NOT TESTED |
| 4 | User provisioning and seat limit | Create learners up to the licensed ceiling, then try one more | Creation at the ceiling is refused; disabling an account frees a seat | NOT TESTED |
| 20 | License expiry / renewal | Activate a short-dated test license, pass its expiry, then renew | Grace period reported, then read-only; renewal restores full access; data preserved | NOT TESTED |

## B. Provider configuration (customer-owned credentials)

| # | Step | What to do | Expected result | Owner result |
|---|------|------------|-----------------|--------------|
| 5 | Local provider | Add the local OpenAI-compatible endpoint you already run | Connectivity test passes; one generation succeeds | NOT TESTED |
| 6 | OpenAI API | Add an OpenAI profile using **your organization's** key | Connectivity test passes | NOT TESTED |
| 7 | Anthropic API | Add an Anthropic profile using **your organization's** key | Connectivity test passes | NOT TESTED |
| 21 | Credential and cost ownership | Confirm the key belongs to your organization; check provider billing after the test generations | Lernfaro never supplies inference; spend appears in your provider account; the key is not exposed in the UI logs or exports | NOT TESTED |

Record for steps 5–7: provider family, **exact model id**, base URL (local only),
whether the key is organization-owned, and the connectivity-test result. Do not
record the key itself.

## C. Course, practice and grounding

| # | Step | What to do | Expected result | Owner result |
|---|------|------------|-----------------|--------------|
| 8 | Course outline | Generate an outline from a real but non-confidential source document | Outline generated and reviewable; sections trace to the source | NOT TESTED |
| 9 | Course lesson | Approve the outline and generate lessons | Lessons generated from the approved outline | NOT TESTED |
| 10 | Practice drafting | Draft practice items from the same source | Drafts generated, reviewable and approvable | NOT TESTED |
| 11 | Source evidence | Ask a grounded question and open a citation | Citation resolves to the correct source passage | NOT TESTED |
| 12 | Invalid evidence rejection | Force a citation that is not in the source (edit the question or use a source with no matching passage) | The unsupported citation is rejected, not displayed as fact | NOT TESTED |

## D. Languages

| # | Step | What to do | Expected result | Owner result |
|---|------|------------|-----------------|--------------|
| 13 | English | Run the outline/practice flow in English | Correct language; brand reads Lernfaro | NOT TESTED |
| 14 | German | Repeat in German (`de`) | Correct language; canonical `Lernfaro` spelling | NOT TESTED |
| 15 | Austrian German | Repeat in `de-AT` | Austrian variant used; canonical `Lernfaro` spelling | NOT TESTED |
| 16 | Persian + RTL | Repeat in `fa-IR` | RTL layout correct; Latin `Lernfaro` wordmark correctly ordered; no clipped dialogs or misaligned forms | NOT TESTED |

Chinese (`zh`) is maintained too: check Login, Dashboard, Setup, License and
Provider settings render translated and unbranded from the old name.

## E. Learning features

| # | Step | What to do | Expected result | Owner result |
|---|------|------------|-----------------|--------------|
| 17 | Adaptive Learning | Complete practice, then open Adaptive Learning | Recommendations and review follow the recorded mastery | NOT TESTED |
| 18 | Visual Tutor | Ask for a concept map, process flow and comparison matrix | Each renders correctly and is usable by keyboard | NOT TESTED |
| 19 | Backup and restore | Back up `data/`, restore into an isolated target, start it | License, users, provider settings and learning records intact; installation id unchanged | NOT TESTED |

---

## F. Model-quality record (owner only)

Engineering has **not** scored any model. Fill one row per model you actually
test. Leave a row out rather than guessing.

| Field | How to record it |
|-------|------------------|
| Provider / model | Provider family and exact model id |
| Configuration | Local server or API, purpose assignment (outline / lesson / practice), temperature or other non-secret settings |
| Source fixture | Document type and size (no confidential material) |
| Prompt | The objective or question you asked |
| Output summary | What was produced, one or two sentences plus a saved artifact path |
| Latency | Time to first token and total time |
| Token usage | Only if the provider actually returns usage metadata; otherwise `NOT AVAILABLE` |
| Quality score | Your own 1–5 rating with a one-line reason |
| Failures | Any malformed output, refusal, hang or citation failure |
| Decision | Accept / accept with changes / reject |

| Model / provider | Purpose | Latency | Quality (1–5) | Decision |
|------------------|---------|---------|---------------|----------|
| NOT TESTED | | | | |

---

## G. Owner sign-off

**Do not fill this section on behalf of the product owner.**

| Reviewer | Role | Result | Date | Signature |
|----------|------|--------|------|-----------|
| | Product owner | NOT TESTED | | |
| | Engineering lead | NOT TESTED | | |

**Overall release decision:** NOT TESTED

**Conditions / blockers:**
________________________________________________________________________

---

## H. Known blockers before commercial launch

1. **Trademark clearance — NOT VERIFIED.** Professional Austrian/EU similarity
   clearance is required before public launch.
2. **Domain selection — NOT VERIFIED.** `lernfaro.de` was observed registered/in
   use (2026-11-11); `.com`, `.at`, `.eu` were not confirmed available. No domain
   has been purchased and none is hardcoded in the product.
3. **Target environments — NOT VERIFIED.** Ubuntu 24.04, Node 22 LTS and hosted
   CI were not executed.
4. **Owner model testing — deliberately deferred** to the product owner.

## Related documents

- `LERNFARO_RELEASE_READINESS_CHECKLIST.md`
- `PHASE_4_55_LERNFARO_FINAL_ACCEPTANCE_REPORT.md`
- `LERNFARO_LICENSE_ACTIVATION_GUIDE.md`
- `LERNFARO_PROVIDER_MODEL_CONFIGURATION_GUIDE.md`
- `LERNFARO_BACKUP_RESTORE_GUIDE.md`
