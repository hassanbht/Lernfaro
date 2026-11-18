# SmartTutor Owner Acceptance Pack

**Product:** SmartTutor (private customization of HKUDS/DeepTutor)  \n**Phase:** 4.53 — Final Browser Acceptance, Release Candidate & Owner Handover  \n**Date:** 2026-11-10  \n**Status:** Engineering Release Candidate — ready for product-owner acceptance

---

## How to use this pack

This is a **manual acceptance document** for the product owner. It is not an
implementation phase. Complete sections A–D yourself, then fill in section E
(owner sign-off). Do not ask the engineering team to fill owner-only results.

**Restrictions during acceptance:**
- No real AI provider credentials or external model calls.
- The product owner will personally perform Local and Cloud model quality
  testing after engineering completion — do not perform those on the owner's
  behalf.
- Use synthetic data and test-only keys only.
- Do not perform destructive operations against the existing development store.

---

## A. Installation acceptance

| Step | Action | Result (owner fills in) |
|------|--------|--------------------------|
| A1 | Fresh installation from a clean `DEEPTUTOR_HOME` | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| A2 | Initial administrator created through secure bootstrap | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| A3 | Signed test license activated | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| A4 | Organization setup completed | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| A5 | User provisioned within licensed seat limit | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| A6 | Backup performed (entire `data/` tree) | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| A7 | Restore to isolated target; license, users, provider config, learning records intact | ☐ PASS ☐ FAIL ☐ NOT TESTED |

**Notes:**
- The entire `data/` tree is one directory to back up.
- Installation ID, license validity, and provider settings survive restore.
- Restore to a different installation requires license reissue (installation mismatch protection).

---

## B. Native provider configuration

The administrator configures AI providers through **Settings > Language models**
(the existing DeepTutor native provider catalog, `data/user/settings/model_catalog.json`).
SmartTutor does not pay for inference; the customer organization owns its
provider accounts, API credentials, and AI consumption costs.

| Provider type | Supported in installed catalog? | Configured by owner? | Notes |
|---------------|---------------------------------|----------------------|-------|
| Existing local provider profiles | ☐ Yes ☐ No | ☐ PASS ☐ FAIL | |
| OpenAI-compatible local endpoints | ☐ Yes ☐ No | ☐ PASS ☐ FAIL | e.g. `http://localhost:11434/v1` |
| OpenAI API | ☐ Yes ☐ No | ☐ PASS ☐ FAIL | Customer-owned API key |
| Anthropic Claude API | ☐ Yes ☐ No | ☐ PASS ☐ FAIL | Customer-owned API key |
| Other supported profiles | ☐ Yes ☐ No | ☐ PASS ☐ FAIL | List: ________________ |

**Security verification (owner confirms):**
- Provider API keys are redacted (`***`) on API reads — not visible to standard users
- No arbitrary client-side provider override
- No silent fallback to an unconfigured provider
- Provider error bodies do not leak credentials or prompts

**Do not claim a provider is supported unless it actually exists in the installed
provider catalog and has a working adapter.**

---

## C. Model testing

The product owner will personally perform Local and Cloud model quality testing
after engineering completion. This section provides a repeatable test matrix.

**Important distinction:** Testing through a **real provider** (Local/Cloud
model with real credentials) is different from the earlier local mock-provider
conformance tests. The mock provider is deterministic-test-fake and returns
canned responses; real provider testing uses actual model inference.

| Test area | Scenario | Real provider test (owner) | Result |
|-----------|----------|---------------------------|--------|
| Language — English | Course outline generation | | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| Language — German | Course outline generation | | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| Language — Austrian German | Course outline generation | | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| Language — Persian (RTL) | Course outline generation | | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| Course lesson | Lesson drafting with citations | | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| Practice drafting | Practice item drafting and approval | | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| Grounded responses | Responses cite actual source content | | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| Invalid evidence rejection | Citations not on the page are refused | | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| Structured-output reliability | Malformed structured output fails the batch | | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| Response latency | Time-to-first-token within acceptable range | | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| Failure behavior | Provider errors remain content-free | | ☐ PASS ☐ FAIL ☐ NOT TESTED |

**No real provider credentials or external model calls are allowed during this
engineering phase.** The owner performs these separately.

---

## D. Commercial acceptance

| Area | Item | Result (owner fills in) |
|------|------|--------------------------|
| D1 | License status displays correctly (valid / expired / seat limit reached) | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| D2 | Seat counts enforced (creation refused at seat ceiling) | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| D3 | Feature permissions enforced (unlicensed features rejected) | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| D4 | Customer-owned provider credentials | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| D5 | Customer-owned AI usage costs acknowledged | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| D6 | Deployment responsibilities (self-hosted / dedicated) | ☐ PASS ☐ FAIL ☐ NOT TESTED |
| D7 | License renewal and expiry handling (grace period / read-only) | ☐ PASS ☐ FAIL ☐ NOT TESTED |

---

## E. Owner sign-off

**Do not fill this section on behalf of the product owner.**

| Reviewer | Role | Result | Date | Signature |
|----------|------|--------|------|-----------|
| | Product owner | ☐ PASS ☐ FAIL ☐ NOT TESTED | | |
| | Engineering lead | ☐ PASS ☐ FAIL ☐ NOT TESTED | | |

**Overall release decision:** ☐ APPROVED FOR RELEASE CANDIDATE ☐ NOT APPROVED

**Conditions / blockers:**
________________________________________________________________________
________________________________________________________________________

---

## Related documents

- `docs-for-user/PHASE_4_53_FINAL_RELEASE_CANDIDATE_REPORT.md` — engineering evidence
- `docs-for-user/SMARTTUTOR_RELEASE_READINESS_CHECKLIST.md` — readiness checklist
- `docs-for-user/TRADEMARK_RESEARCH.md` — trademark preliminary research (NOT VERIFIED)
- `docs-for-user/PHASE_4_52_RELEASE_HARDENING_ACCEPTANCE_REPORT.md` — Phase 4.52 report
