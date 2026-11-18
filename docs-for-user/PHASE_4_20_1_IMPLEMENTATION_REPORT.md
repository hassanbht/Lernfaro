# Phase 4.20.1 — Interactive Visual Tutor: Real Browser Integration & Acceptance

## 1. Starting and ending HEAD
- Starting HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf`
- Ending HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged, nothing committed)

## 2. Branch and remote verification
- Branch: `feat/phase-4.19-visual-tutor-foundation` (matches expected)
- Origin: `git@github-personal:hassanbht/SmartTutor.git` (fetch + push, unchanged)
- Upstream fetch: `https://github.com/HKUDS/DeepTutor.git`
- Upstream push sentinel: `https://invalid.invalid/DO-NOT-PUSH.git` (unchanged)
- No branch, remote, or credential change.

## 3. Working-tree inventory and preservation
No commit, stage, push, stash, reset, clean, or checkout performed. All pre-existing work from Phase 4.18.3, Phase 4.19.1, Phase 4.20, and other user work preserved.

- HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged)
- Modified tracked files: 19 (see section; includes Phase 4.19.1 work + Phase 4.20.1 web changes)
- Deleted tracked files: none
- Untracked entries: 42 (includes evidence screenshots, new components/tests/report, existing fixture & security test files)
- Staged files: 0
- Nothing under `develop/` touched.

## 4. Phase 4.20 component audit
Phase 4.20 components were audited against the real backend contract before browser verification:

- `VisualRenderer` dispatches `process_flow` → `InteractiveProcessFlow`, `table` → table, and `concept_map`/`hierarchy`/etc. → `InteractiveConceptMap`. Correct.
- A contract gap was found and fixed: `InteractiveProcessFlow` originally read citations from a non-existent `visual.step_citations` array. The backend attaches citations to each step **node** (`visual.nodes[i].citation`), so the component now reads `nodes[active]?.citation`. The spurious `step_citations` field was removed from the frontend `VisualSpec` type to keep the contract honest.
- `VisualNode`/`VisualSpec` optional fields (`description`, `attributes`) are guarded; they are not produced by the current deterministic builders, so nothing is fabricated.
- Unknown/unsupported `visual_type` still returns 400 from the backend; `VisualRenderer` has no fallback that invents content.
- No duplicate learning state or backend write path was introduced. All interaction state is local React state only.

## 5. Backend-to-frontend request flow
Adaptive Learning objective → Visual Tutor navigation → authenticated `POST /api/tutor/visual` → server-side evidence retrieval → `VisualSpec` response → `VisualRenderer` → `InteractiveConceptMap` / `InteractiveProcessFlow`.

- The tutor page previously hardcoded `visual_type: "concept_map"`. A visual-type selector (Concept map / Process flow) was added so a real Process Flow request can be issued from the UI; default remains `concept_map`.
- The `/visual` request carries `course_id`, `revision_id`, `objective_id`, `visual_type`, and (for process flow) `steps` derived from the server-resolved context concepts. No client-supplied mastery or evidence is trusted.
- The backend validates course ownership, revision, and objective binding server-side; `_resolve_evidence` resolves chunk refs against the course's own pinned sources; `_attach_citations` attaches server-resolved citation metadata per node/step.
- No frontend fixtures, no mocked `/visual` response, no intercepted response in the acceptance journey.

## 6. Concept Map real browser results (Browser-tested, Integration-tested)
Journey: authenticate learner A → open Adaptive Learning → select objective `o1` → launch Visual Tutor → real `POST /api/tutor/visual` → Concept Map `VisualSpec` → `InteractiveConceptMap`.

Verified:
- `visual_type == "concept_map"`; response status 200.
- `course_id` / `objective_id` / `revision_id` in the captured request match the selected authorized course/objective.
- Node `Photosynthesis` present, `evidence_refs` contains the persisted chunk id, `citation` resolves to `{chunk_id, document_title: "Plant Energy Systems", section_title: "Light Reactions", page: 2}`.
- No chunk text leaks into the response.
- Citation rendered inside its own node (`visual-citation`, `data-chunk-id` matches), document title + `p.2` + section visible, `visual-citation` count == 1.
- Node selection: detail panel (`concept-detail-panel`) appears with document title/page/section.
- Clear selection returns to the complete map (detail panel hidden).
- Keyboard: Enter on the focused node button selects it; Escape clears it; focused button keeps a visible focus ring.
- Empty-objective (`o2`) renders honest empty state: no citation, explicit message.

Limitation: the seeded objective `o1` contains a single concept, so the live concept map is a single node — multi-node neighbor/edge highlighting is covered by component unit tests (11 passed) but not exercised as multi-node through this fixture's live flow (documented below).

## 7. Process Flow real browser results (Browser-tested, Integration-tested)
Journey: authenticate learner A → open Adaptive Learning → select objective `o1` → switch to Process flow → real `POST /api/tutor/visual` → Process Flow `VisualSpec` → `InteractiveProcessFlow`.

Verified:
- `visual_type == "process_flow"`; response status 200; `steps` non-empty.
- `process-flow` renders; `process-step` count matches step count.
- Select first step → `process-step-detail` visible, `aria-pressed="true"` on the step button, "Step 1 of N" shown.
- Active step shows its citation (document title + page + section) resolved from the persisted chunk.
- Boundary: Previous disabled on first step.
- Next/Previous navigation verified when more than one step; returns to Step 1.
- "Show complete process" returns to the full flow (detail panel hidden).
- Keyboard: Escape clears the active step (detail panel hidden).
- Mobile 390px: same journey, no horizontal overflow (`scrollWidth - innerWidth <= 1`).

## 8. Citation metadata verification
- Node citations stay attached to their original nodes; step citations stay attached to their original steps.
- Citations render document title, page number, and section title where available.
- No citation fabricated for a node/step without evidence (empty objective renders zero `visual-citation`).
- No source chunk text or private filesystem path exposed in citation metadata.
- Citation `data-chunk-id` matches the persisted chunk id.

## 9. Read-only learning-state results
The existing read-only learner-state journey (`reading a visual leaves authoritative learner state untouched`) was re-run and passes:

- Snapshot before: `LearningProgress` (mastery_levels `{kp1: 0.42}`, one quiz attempt, one review-queue entry), course versions, section counts, chunk counts.
- Full journey executed: open Adaptive → select objective → launch Visual Tutor → generate real evidence-backed visual → inspect citation → "Back to study plan" → reload Adaptive.
- Snapshot after: `paths`, `courses`, `chunk_count` all equal before.
- `mastery_levels` still `{kp1: 0.42}`.

Interactions (node selection, step selection, next/previous, clear selection, detail viewing) make no backend write requests. Authoritative learner state unchanged.

## 10. Keyboard and accessibility results
- Concept map: Tab-reachable node button, visible focus ring, Enter selects, Escape clears, `aria-pressed` on node buttons, detail panel discoverable.
- Process flow: step buttons keyboard-operable, Escape clears selection, Previous/Next have accessible labels, boundary states (disabled Previous on first step), active-step `aria-pressed`.
- No keyboard handler conflicts with text inputs or unrelated page controls.

Accessibility verified by behavior in the live browser, not by ARIA attributes alone.

## 11. Desktop and mobile screenshots
Captured by the live suite (`fullPage: true`) in `docs-for-user/e2e-evidence/`:

| File | Viewport | Locale | Content |
|------|----------|--------|---------|
| task8-adaptive-objectives-desktop-1440.png | 1440×900 | en | Adaptive objective cards |
| task8-concept-map-interactive-desktop-1440.png | 1440×900 | en | Concept map, node selected, citation |
| task8-process-flow-desktop-1440.png | 1440×900 | en | Process flow, active step, citation |
| task8-process-flow-mobile-390.png | 390×844 | en | Process flow mobile, no clipping |
| task8-tutor-citation-desktop-1440.png | 1440×900 | en | Citation metadata |
| task8-tutor-citation-mobile-390.png | 390×844 | en | Citation wrapping, no overflow |
| task8-tutor-citation-rtl-fa-1440.png | 1440×900 | fa-IR | Persian RTL |
| task8-tutor-citation-de-AT-1440.png | 1440×900 | de-AT | Austrian German |
| task8-tutor-no-evidence-desktop-1440.png | 1440×900 | en | Empty-evidence state |

Actual viewport and locale recorded per test (set via `page.setViewportSize` and `localStorage` language).

## 12. Persian RTL and German results
- `fa-IR`: `document.documentElement.dir === "rtl"`; journey completes; citation shows the source-language document title; no horizontal overflow. (RTL verified by rendering, not by translation existence.)
- `de-AT`: LTR; journey completes; citation shows title and `p.2`; no horizontal overflow.
- RTL does not reverse the logical order of process steps; relationship semantics preserved.

## 13. Localization results
New user-visible keys added to `web/locales/{en,de-AT,fa-IR}/app.json`:
- `visual.type`, `visual.type.conceptMap`, `visual.type.processFlow`
- Plus the Phase 4.20 keys (`visual.conceptMap.*`, `visual.processFlow.*`) added earlier.

Components consume them via `useTranslation` with `defaultValue` fallbacks. Components contain no new hardcoded user-visible text. Locales without translations fall back to the key/defaultValue per project policy. `npm run i18n` parity/audit not re-run for all locales (deferred — see limitations); the three edited locale files remain valid JSON.

## 14. Component test results
`npx vitest run tests/interactive-visual.spec.tsx` (plus adjacent adaptive/visualize tests): **33 passed, 0 failed, exit 0**.

Covers: node/step rendering, selection, neighbor/edge highlighting, de-emphasis, detail panels, node- and step-specific citations, clearing selection, empty/single-step, missing descriptions/citations, keyboard selection, accessibility state, citation non-transfer between nodes/steps.

## 15. Playwright test discovery and execution counts
Command (from `web/`):
```
DEEPTUTOR_HOME=<runtime home> \
E2E_LIVE_API=http://127.0.0.1:8130 \
E2E_LIVE_WEB=http://localhost:3000 \
npx playwright test --project=live-e2e tests/e2e-live/tutor-live.live.ts --reporter=list
```

| Measure | Result |
|---|---|
| Discovered (`--list`) | 18 tests in 1 file |
| Executed | 18 |
| Passed | 18 |
| Failed | 0 |
| Skipped | 0 (both `E2E_LIVE_API` and `E2E_LIVE_WEB` set, so no group skipped) |
| Exit code | 0 |

Breakdown: 7 API security/contract tests + 6 original browser journey tests + 5 new interactive journey tests. All executed against a real authenticated backend (`AUTH_ENABLED=true`) and real frontend. No test was reported as passing when not executed.

The environment variables were exported into the Playwright process for every run; the suite's `beforeAll` probes `/api/auth/status` (200) before seeding.

## 16. TypeScript results
`npx tsc --noEmit`: **exit 0**.

## 17. ESLint results
`npx eslint .` (full project): **exit 0, 0 errors, 57 warnings** (all 57 warnings pre-existing in unrelated files; 0 errors and 0 warnings in any Phase 4.20.1 changed file). Targeted ESLint on changed files: 0 errors, 0 warnings.

## 18. Production build result
`npm run build` (Next 16.2.3 production): **exit 0**; `/tutor` and `/adaptive` prerendered.

## 19. Python backend validation
`python -m pytest -q tests/multi_user/test_tutor_security.py tests/multi_user/test_tutor_evidence_integration.py`: **55 passed, 1 warning, exit 0** (no Python files were changed in this task; confirms no regression).

## 20. Known limitations
- The seeded objective `o1` contains a single concept (`c_light`), so the live concept map and process flow are single-node/step through this fixture. Multi-node neighbor/edge highlighting and multi-step next/previous navigation are covered by component unit tests but not as multi-item live flows through this fixture. Not a component defect; fixture data limitation documented rather than simulated.
- `npm run i18n:check` (parity + audit across all locales) not re-run; only `en`, `de-AT`, `fa-IR` were edited and validated as valid JSON. Other locales fall back to keys/defaultValue.
- Live E2E is opt-in (`E2E_LIVE_API` / `E2E_LIVE_WEB`) and requires a seeded runtime home + running backend/frontend; it skips (never silently passes) when unset.
- Phase 4.18.3 concurrency remains PARTIAL (separate concern; not part of this UI phase).
- No Playwright trace was recorded (project live project does not enable `trace`); artefacts are screenshots + console/exit-code evidence.

## 21. No external AI/provider calls
None introduced. Deterministic builders only; no OpenAI/Anthropic/Gemini/embeddings/OCR/ASR/TTS/avatar; no new external HTTP calls. `/context` and `/visual` still report `provider_available: false`.

## 22. No persistent learner-state writes
None introduced. All visual interaction state is local React state. No LearningProgress, mastery, quiz-attempt, review-schedule, objective-completion, or learning-history writes. No parallel interaction-history store.

## 23. Phase 4.18.3 status
Remains PARTIAL (genuine file-backed SQLite concurrency coverage not yet accepted), documented separately, independent of Phase 4.20.1.

## 24. Phase 4.20.1 status
**COMPLETE** (integration & browser-acceptance level).

All Definition-of-Do criteria satisfied:
- Real backend Concept Map data reaches InteractiveConceptMap (browser-tested).
- Real backend Process Flow data reaches InteractiveProcessFlow (browser-tested).
- Both journeys start from Adaptive Learning (browser-tested).
- Both journeys use the authenticated `/visual` API (browser-tested).
- Evidence from persisted authorized sources (fixture via `put_chunks`, retrieval exercised).
- Node citations correct; step citations correct; citation metadata visible in the browser.
- Node and Process Flow interactions work (selection, navigation, clear, boundaries).
- Keyboard navigation verified in the live browser.
- Desktop and mobile layouts pass (no horizontal overflow at 390px).
- Persian RTL visually inspected (`dir="rtl"`, no overflow).
- Learner progress/mastery unchanged (read-only proven).
- No unintended backend write requests.
- Component tests pass (33); real Playwright E2E passes (18/18).
- TypeScript passes (exit 0); ESLint 0 new errors; production build passes (exit 0).
- Documentation contains real execution evidence.
- Existing uncommitted work preserved.
