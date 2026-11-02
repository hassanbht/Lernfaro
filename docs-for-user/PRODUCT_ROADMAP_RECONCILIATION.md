# SmartTutor ↔ DeepTutor roadmap reconciliation (Phase 4.16.5)

This document compares the **official** DeepTutor roadmap with what this fork actually
ships. It is evidence-based: every status below is backed by a file, a route or a
test in this repository, not by a roadmap bullet.

Sources inspected on 2026-11-01:

- Roadmap issue: <https://github.com/HKUDS/DeepTutor/issues/498> (opened 2026-05-20 by
  `pancacake`, pinned, **no checkboxes, no per-item release state**).
- Releases: <https://github.com/HKUDS/DeepTutor/releases> — latest stable `v1.7.1`
  (commit `f7aed07`, 31 Oct 2026), which is exactly this fork's integrated baseline.
- This repository at `main` = `16e6fc6f6`.

**Important correction to a common misreading:** issue #498 lists 1.4.x, 1.5.x and
1.6.x as *forward-looking* bullets even though those releases already shipped. The
issue body has not been pruned, and it never marked anything as released. A bullet's
presence in #498 therefore says nothing about whether it exists — which is why every
row below is classified from code, not from the issue.

## 1. Status vocabulary

| Status | Meaning |
|---|---|
| `EXISTING_AND_VERIFIED` | Implemented here, and exercised by this phase (browser or exact API/test evidence). |
| `EXISTING_BUT_NEEDS_E2E` | Implemented and covered by tests, but this phase did not drive it in a browser. |
| `PARTIALLY_IMPLEMENTED` | A real subset exists; the roadmap bullet as written is not satisfied. |
| `PLANNED_PRODUCT_EXTENSION` | Does not exist in this product; proposed below. |
| `NOT_REQUIRED_NOW` | Deliberately out of scope for a private adults-only learning product. |
| `OWNER_DECISION_REQUIRED` | Technically feasible, but a product/commercial/licensing decision is pending. |

## 2. DeepTutor 1.7.x

| Roadmap bullet (verbatim) | Status | Evidence in this repository |
|---|---|---|
| "MacOS, Windows APP" | `PARTIALLY_IMPLEMENTED` | `apps/desktop/` (Electron shell + bundled core, `platforms/` per-target builds) exists in the tree; v1.7.1 ships *preview* DMG/Windows builds upstream. No desktop build was produced or launched in this phase. |
| "Online mcp services" | `PARTIALLY_IMPLEMENTED` | MCP is a deferred/local tool source in this product (`deeptutor/agents/_shared/tool_composition.py` mounts deferred MCP/CLI tools). No hosted/online MCP service exists here. |
| "Online web apps" | `PLANNED_PRODUCT_EXTENSION` | No hosted multi-tenant deployment, no public sign-up; the product runs as a private install with admin-provisioned accounts. |
| "Powerful chat functions (i.e., quiz, research, ..)" | `EXISTING_BUT_NEEDS_E2E` | Capabilities `deep_question` (ideation → generation) and `deep_research` (rephrase → decompose → research → report) are registered and documented in `AGENTS.md`; both were merged in v1.7.1. This phase did not drive them (no LLM configured — see §6). |
| "Wider community" | `NOT_REQUIRED_NOW` | A community programme is not a product requirement for a private customization. |

## 3. DeepTutor 1.6.x

| Roadmap bullet (verbatim) | Status | Evidence |
|---|---|---|
| "Independent WebUI for Mastery Path and Immersive Reading" | `EXISTING_BUT_NEEDS_E2E` | Capabilities `mastery_path` and `immersive_reading` own their turns; `web/components/learning/*` and `web/components/reading/*` render them. Learning surfaces were opened in the browser this phase but refused with a model-locked gate (see §6). |
| "More Useful and Flexible Mastery Path" | `PARTIALLY_IMPLEMENTED` | Mastery gate + spaced repetition + adaptive recommendations (`adaptive.v1`, 12 documented reason keys) exist. Objective authoring is still outline-driven; no learner-facing difficulty control exists (deliberately: `ADAPTIVE_LEARNING.md` §3). |
| "Powerful Immersive Reading Capabilities" | `EXISTING_BUT_NEEDS_E2E` | PDF reader with page-level provenance (`services/rag/source_pages.py`), reading workspaces, annotations (W3C), location history. Browser journeys for upload/provenance were **not** completed this phase. |
| "Partner Groups" | `PARTIALLY_IMPLEMENTED` | Partners (IM-connected companions) exist with channel connectors; grouping of partners is not implemented. |
| "Support More Materials like Video, Audio, eBook, ..." | `PARTIALLY_IMPLEMENTED` | Video: `video_lesson` capability (Remotion + TTS narration). eBook: EPUB reader (`epubjs`). Audio: read-aloud/TTS inside lessons. Audio *ingestion* into the knowledge engine is not implemented. |
| "Workspace Mode" | `EXISTING_AND_VERIFIED` | The running app serves a "General workspace" shell (`web/context/AppShellContext.tsx`, `dt_workspace` query parameter visible in every request this phase). |
| "Better connection between chat and customized learning" | `PARTIALLY_IMPLEMENTED` | Dito selection menu hands a Notebook passage to practice drafting/chat (`web/lib/question-draft-handoff.ts`, session storage only). Mastery-path turn routing exists; a full chat↔lesson authoring loop does not. |
| "More flexible for App Customization" | `PARTIALLY_IMPLEMENTED` | Personas/presets (`peer`, `teacher`, `research-assistant` seeded at startup) and per-account settings; no theme/branding plugin surface. |
| "NoteBook, Calendar, and Task panel" | `EXISTING_AND_VERIFIED` | Notebook (`@blocknote/*`, `web/features/notes`), Calendar (`/api/calendar/events` answered 200 with a real time range in this phase) and Task Board appear in the signed-in navigation and were rendered. |
| "Online Web Application with Free Trial (move to 1.7.x)" | `OWNER_DECISION_REQUIRED` | Requires multi-tenant hosting, quotas and billing. The commerce layer exists but checkout intentionally answers 503 (`SUBSCRIPTIONS_AND_ENTITLEMENTS.md`). |

## 4. DeepTutor 1.5.x / 1.4.x

| Roadmap bullet (verbatim) | Status | Evidence |
|---|---|---|
| "Immersive Reading" | `EXISTING_BUT_NEEDS_E2E` | as above |
| "Better Customization Choices" | `PARTIALLY_IMPLEMENTED` | settings, personas, interface language per account |
| "More Knowledge Engine Integration" | `EXISTING_AND_VERIFIED` (code) | LlamaIndex and LightRAG backends wired (`deeptutor/services/rag/*`); KB move tests exist and fail pre-existing (see stabilization record) for environment reasons, not missing integration. |
| "Several Bug Fixed" | n/a | not a capability |
| "TutorBot update — Align with our agent loop, Soul / Skill surfaces, and stablizer service" | `PARTIALLY_IMPLEMENTED` | Partner/TutorBot channels exist; "soul/skill" surfaces are represented here by capabilities + skills, not a separate service. |
| "MCP tool — first-class tool source for every main capability" | `PARTIALLY_IMPLEMENTED` | deferred MCP tools are composition-gated (`ToolMountFlags`); there is no Settings page to register servers. |
| "Voice I/O + Image / Video generation" | `PARTIALLY_IMPLEMENTED` | `imagegen` and `videogen` tools exist (provider-gated, egress-checked). Voice **input** (STT) does not exist; voice **output** exists only inside video/lesson narration. |
| "LightRAG integration" | `EXISTING_BUT_NEEDS_E2E` | selectable RAG backend; not exercised this phase. |
| "Experience update with Learning Space, Notebook and more" | `EXISTING_AND_VERIFIED` | workspace shell + Notebook rendered |

## 5. What the fork has that the roadmap does not list

These are product differentiators and must not be traded away during future upstream
synchronisations:

1. Adults-only audience declaration with fail-closed production preflight.
2. Per-account isolation, material-level reading authorization, safe errors.
3. AI question drafting with a provider approval gate (live generation currently off).
4. Adaptive recommendations (`adaptive.v1`) that never write learning state.
5. Guardian dashboard with consent-based linking.
6. Entitlements + admin console (purchase intentionally closed).
7. Persian (`fa-IR` UI, `fa` answers) and Austrian German (`de-AT`) locales, RTL.

## 6. What this phase proved about the running product

Observed on a private local stack (backend `uvicorn` on `127.0.0.1:8123`, frontend
`next dev` on `127.0.0.1:3100`, isolated `DEEPTUTOR_HOME`, two synthetic accounts):

- Login, `must_change_password` redirect, role-based refusal (learner → `/api/auth/users` = 403)
  and the audience declaration gate (`403 audienceAgeDeclarationRequired`, then 200 after
  acknowledgement) all behave correctly.
- **Learning surfaces are gated on an assigned LLM model.** With no model configured —
  which is this phase's mandated state — `/learning` renders a "Feature locked" panel
  instead of a broken page. This means teaching, mastery, quiz and research journeys
  **cannot** be exercised in a browser without activating a model, and that is why
  §4.2–§4.6 of the phase brief are only partially verified.

## 7. Relationship to the earlier SmartBookTutor design

`docs-for-user/SMARTBOOKTUTOR_PRODUCT_ROADMAP.md` is the chronological phase log of
the product (4.7 → 4.16.x). It remains authoritative for *what was built when*; this
document is the reconciliation layer between that log, upstream issue #498 and the
proposed forward phases in `SMARTTUTOR_PRODUCT_ROADMAP.md`. It does not replace the
earlier document and does not rewrite its history.

Older SmartBookTutor design material (Flutter/ASP.NET Core) informed the *feature*
ambitions only. It does not authorize replacing the current web-first runtime
(Next.js + FastAPI), and no such rewrite is proposed.

## 8. Proposed product priorities (owner approval pending)

Ranked by learner value per unit of risk, and deliberately weighted toward the
existing educational loop rather than new media:

1. **Close the browser evidence gap** (Phase 4.16.6) — the product's biggest
   credibility risk is "written, tested, never driven".
2. **AI Course Factory completion** (4.19) — turns a book into a reviewable course;
   reuses drafting, provenance and approval machinery that already exists.
   *Status 2026-11-01:* whole-book processing landed in 4.17.2 — every page has an
   outcome, structure is detected and reviewable, and modules map to sections.
   4.17.3 then made that evidence durable and retrievable: chunks are stored per
   source version, generation is retrieval-driven, and several PDFs can combine
   without colliding page numbers. 4.17.4 made that usable and measurable: a
   course can be built from up to four PDFs in the UI, sources can be listed and
   detached from a draft, citations name their document, and retrieval no longer
   invents evidence to fill a section. 4.17.5 then verified that surface in a real
   browser (one/two/four-document courses, the fifth-document refusal, add and
   remove, reload persistence, RTL and responsive layouts) and fixed two integrity
   defects it exposed: section ids were not unique across documents, so a module
   could read the wrong book's pages, and the Assessment current-answer tiebreak
   compared opaque attempt ids. Still open on this item: semantic retrieval (with
   German compounding as the recorded case), a terse page failing a whole lesson
   generation, and the multi-source course-list summary.
3. **Adaptive Learning depth** (4.20) — flashcards/FSRS on top of the existing
   scheduler authority; low new surface, high daily value.
4. **Interactive classroom** (4.17) — high visibility, but depends on a media provider
   decision and a rendering runtime.
5. **Live avatar tutor** (4.18) — highest cost/risk (realtime ASR/TTS/lip-sync), lowest
   certainty of educational gain; must not precede 1–3.
6. **Partner groups / MCP / web apps / commerce** (4.22–4.23) — growth features, not
   learning features.

Acceptance criteria and dependency details live in `SMARTTUTOR_PRODUCT_ROADMAP.md`.
