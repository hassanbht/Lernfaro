# Phase 4.56.2 — Course Factory Gate Failure: Root Cause and Restoration

**Status: PASS**

The canonical live-acceptance gate is green again — 7/7 suites, 52/52 tests, 0 failed,
0 skipped, exit 0 — and the failure that blocked it is diagnosed from evidence rather than
assumed. The defect was in this suite's own login helper, not in the product, the locale
data, the build, or the audience gate.

This report is deliberately split: **the gate is PASS**; **Austrian German localization is
not commercially ready** (92.5% against a 95% floor, §6). The gate's PASS does not imply the
localization work is finished.

---

## 1. What failed, exactly

Two gate runs failed identically, at the same line, with the same symptom:

| Run | Result | Failure |
| --- | --- | --- |
| `20261111T202255Z-1641` | 6/7, 44/52 (1 failed, 7 not run) | A1 timeout at `course-factory-practice-authoring.live.ts:162` |
| `20261111T204348Z-75` | 6/7, 44/52 (1 failed, 7 not run) | A1 timeout at `course-factory-practice-authoring.live.ts:162` |

```
Error: locator.click: Test timeout of 240000ms exceeded.
  waiting for getByRole('button', { name: /New knowledge base/i }).first()
```

A1 signs in, opens `/knowledge-bases`, and waits for a product button that exists on that
page for every signed-in user (`web/components/knowledge/KnowledgeHome.tsx`, header action
and empty state). It waited four minutes and the button never appeared.

## 2. Candidates checked and eliminated

| Candidate | Evidence | Verdict |
| --- | --- | --- |
| Audience/age gate blocking the route | Fixture home records acceptance for all three fixture accounts (`data/system/audience_acceptance.json`, policy `2026-10-adults-only`); `needsAgeDeclaration` is therefore false | eliminated |
| Locale regression | Runtime locale was `en`; the same build passes the other six suites and passes this suite standalone | eliminated |
| Stale/reused frontend build | Failure reproduced with the runner's own build; each suite's frontend started exactly once, with no bind conflicts | eliminated |
| `"next start" does not work with "output: standalone"` warning | Present in the passing 4.56 run as well (run `20261111T192210Z-1179`) | eliminated |
| Product defect on the knowledge-base page | The page renders and works for the same fixture in standalone runs and in the green gate | eliminated |

## 3. Proven root cause

The suite carries its **own** login helper, and that helper decided whether a session already
existed by sampling the page once after a fixed delay:

```ts
await page.goto(`${WEB}/login`, { waitUntil: "domcontentloaded" });
await page.waitForTimeout(800);
const username = page.locator("#username");
if (!(await username.isVisible().catch(() => false))) {
  // Already authenticated: /login redirected…
  return;
}
```

The app's login page is not painted at 800 ms: it first resolves `/api/auth/status`,
`/api/settings/ui` and `/api/auth/is_first_user` before it can render the form. When those
calls were still in flight, `isVisible()` was false, the helper concluded "already
authenticated", and returned **without signing in**. A1 then navigated to `/knowledge-bases`
in a signed-out shell where no product button can ever exist, and sat on the locator until
the 240 s test timeout.

The failing run's own backend log proves the test never authenticated (evidence:
`e2e-evidence/phase-4-56-2/failing-run-204348-backend-requests.txt`):

```
GET /api/auth/status            200 OK
GET /api/auth/status?dt_workspace=  200 OK
GET /api/settings/ui?dt_workspace=  200 OK
GET /api/auth/is_first_user?dt_workspace=  200 OK
```

- `POST /api/auth/login` occurrences: **0**
- `GET /api/knowledge-bases` occurrences: **0**

The page booted and then nothing the test did reached the backend. The same suite's backend
log in the green run is 448 lines instead of 25, because the test actually performed the
course-factory work. No console error, no 500, no `error-context.md`: there was nothing to
report, because the application was never asked to do anything.

Only this suite failed because only this suite uses that heuristic; the other suites log in
through the shared runtime helper.

## 4. The fix

Scope: the suite's own login helper in
`web/tests/e2e-live/course-factory-practice-authoring.live.ts`. No product code, no locale
data, no timeout, no skip, no assertion change.

1. **Deterministic sign-in decision.** Instead of one sample at 800 ms, wait for *either* the
   form (`#username` visible, up to 20 s) *or* a redirect away from `/login`. A redirect is
   the only real evidence of an existing session; if neither happens, the helper now fails
   loudly instead of silently continuing signed out.
2. **Tolerate the authenticated redirect while submitting.** The first version of the fix
   exposed a second race in the gate (`run-20261111T211323Z-1659`: A1 passed, A2 failed with
   `button[type="submit"] … element was detached from the DOM`): when a session check
   resolves after first paint, the form is replaced by the redirect and the submit button
   detaches under the click. The helper now treats "the page left `/login`" at any point
   during fill/submit as success, and re-throws any error where the page is still on `/login`.

The helper as shipped is captured in `e2e-evidence/phase-4-56-2/loginPage-helper-after.txt`
(the test file is untracked in this checkout, so a git diff is not available for it).

## 5. Verification

| Check | Command | Result |
| --- | --- | --- |
| Suite, before fix | `run_live_acceptance.sh --suite course-factory-practice-authoring` (run `20261111T210556Z-1563`) | 8/8 passed, 174 s, exit 0 — proving the failure is not deterministic |
| Suite, after fix | same (run `20261111T212857Z-1535`) | 8/8 passed, 195 s, exit 0 |
| **Canonical gate** | `run_live_acceptance.sh --all` (run **`20261111T213259Z-671`**) | **7/7 suites, 52/52 tests, 0 failed, 0 skipped, exit 0** |
| Typecheck | `npm run typecheck` | exit 0 |
| Lint | `npm run lint` | exit 0 (56 warnings, 0 errors) |
| Build | `npm run build` | exit 0 |
| i18n | `npm run i18n:check` | **exit 1** — de-AT 92.5% < 95% floor (§6) |

Gate run `20261111T213259Z-671` (21:32:59Z → 21:45:59Z): authentication 38 s, tutor-practice
63 s, source-to-course-adaptive 271 s, mastery-progression 47 s, **course-factory-practice-authoring
195 s**, chat-practice 131 s, onboarding 31 s — all `exit 0`.

Note on the build: one build attempt returned `exit 1` with *"Another next build process is
already running"* — a leftover lock from a build killed when the run environment restarted.
No build was running by the time it was re-checked, and the clean, isolated rerun above
finished with exit 0. That was environmental, not a source failure.

Hosted CI remains **not verified**: the gate above is a local run on this machine.

## 6. Austrian German coverage — read-only audit

`npm run i18n:check` exits 1. Numbers as measured, unchanged by this phase:

| Locale | Translated | Coverage | Floor |
| --- | ---: | ---: | ---: |
| de-AT | 6499/7026 | **92.5%** | 95.0% (FAIL) |
| fa-IR | 3661/7026 | 52.1% | 26.0% (pass) |
| zh | 6936/7026 | 98.7% | none |

Shortfall: **176 values** (6675/7026 = 95.0%). Nothing was translated, no threshold lowered,
no exemption added.

Of the 527 untranslated values, 374 are short labels/terms, 74 sentences, 14 phrases, 53 are
raw keys leaking through, 7 product names, 5 URLs/technical strings.

| Value (English) | Classification | Recommended Austrian German | Contributes to shortfall |
| --- | --- | --- | --- |
| "Dashboard" | must translate | Übersicht | yes |
| "Tools" | must translate | Werkzeuge | yes |
| "Memory" | must translate | Gedächtnis | yes |
| "Workspace" | must translate | Arbeitsbereich | yes |
| "Knowledge Bases" | must translate | Wissensbasen | yes |
| "Provider" | must translate | Anbieter | yes |
| "Model" | must translate | Modell | yes |
| "Upload" | must translate | Hochladen | yes |
| "Write together, ask for feedback, or turn this page into a lesson." | must translate | Gemeinsam schreiben, um Feedback bitten oder diese Seite in eine Lektion verwandeln. | yes |
| "What should this block teach?" | must translate | Was soll dieser Baustein vermitteln? | yes |
| "Name", "Status", "Chat", "Code", "Material", "Online", "Offline", "Optional" | legitimate unchanged | identical in Austrian German (Material, Status, Chat, Code, Online, Offline) | no |
| "GitHub", "LLM", "TTS", "RAG", "KB", "N/A", "Embedding" | legitimate unchanged | technical identifiers stay as-is | no |
| "Deep Solve", "Smart Solver", "Vision Solver", "IdeaGen", "Deep Research" | legitimate unchanged (brand) | product names are not translated | no |
| "http://127.0.0.1:7890 (optional)", "https://docs.deeptutor.info/", "http://localhost:8080" | legitimate unchanged | URLs/placeholders | no |
| "settingsTour.status.title", "settingsTour.knowledge.title", "language.french", "language.german" | owner decision — English-source defect | these are keys rendered as English text; fix belongs in `en`, not `de-AT` | no |
| "s" | owner decision — legacy artifact | remove the stray key from `en` | no |

Reaching 95% does **not** require translating brand names or technical identifiers: the 88
sentences/phrases plus roughly 90 ordinary UI labels cover the 176 needed. That is a
translation decision for the owner (terminology: e.g. *Übersicht* vs *Dashboard*,
*Wissensbasen* vs *Knowledge Bases*), so no values were written in this phase.

**Localization readiness: FAIL for de-AT.** Gate PASS and commercial de-AT readiness are
different claims; only the former is being made here.

## 7. Repository state

No staging, commit, push, reset, clean or restore was performed. Pre-existing modifications
and untracked files are preserved.

- Branch `feat/phase-4.19-visual-tutor-foundation`, HEAD `159ca107d29c826783a3c9a8a64b9862471c1bdf`
- **101 modified, 956 untracked, 0 staged**, no new commits — the 101 modified files are the pre-existing baseline and are unchanged by this phase; the untracked count was 921 at phase start and the difference is this phase's probe scripts, logs, evidence bundle and report
- Changed in this phase: `web/tests/e2e-live/course-factory-practice-authoring.live.ts` (helper only; file is untracked in this checkout), plus this report and the evidence bundle

## 8. Evidence

`docs-for-user/e2e-evidence/phase-4-56-2/`

| File | Contents |
| --- | --- |
| `gate-7of7-summary.md` / `.json` | Green gate, run `20261111T213259Z-671` |
| `gate-course-factory-playwright.log` | 8/8 inside the green gate |
| `failing-run-204348-backend-requests.txt` | Proof: page bootstrap calls, zero `POST /api/auth/login`, zero `GET /api/knowledge-bases` |
| `intermediate-run-211323-A2-playwright.log` | The first fix's A2 detach race, which the shipped helper handles |
| `loginPage-helper-after.txt` | The helper as shipped |
| `standalone-suite-210556.log`, `standalone-suite-212857.log` | Standalone runs before/after the fix |

Phase 4.56 and 4.56.1 evidence was left untouched.
