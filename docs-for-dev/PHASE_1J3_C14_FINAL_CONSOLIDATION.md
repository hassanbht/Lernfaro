# Phase 1J.3-C14 — Final Product consolidation and post-migration acceptance

C13 stopped one command short of the goal, on purpose: the advance was rehearsed, but
the smoke gate that proves it follows the advance. C14 ran that command and then ran
the gate.

`D:\Project\DeepTutor-Product` is now the authoritative checkout at the integrated
HEAD. Its 875 untracked files came through byte-identical, its three SQLite databases
still pass `PRAGMA integrity_check`, the backend serves from that folder, the frontend
built there, and the 19-test live browser suite passes against it.

---

## 1. Starting state

| Item | Value |
| --- | --- |
| Product checkout | `D:\Project\DeepTutor-Product`, branch `product/phase-0.5-preserve-product-layer` |
| Product HEAD before | `0f4e2629ef6a5600548ffdd2001b68661b965ee2` |
| Integration worktree | `D:\AI\integration\lernfaro`, branch `product/lernfaro-consolidated-j3c` |
| Integration HEAD | `61db905c10044355dc038889a4f017832636b0ce` |
| Ancestry | `0f4e2629e` is an ancestor of `61db905c1` — fast-forward, no merge commit |
| Product tracked/staged changes | none |
| Registered worktrees | 9 |
| Disk free | 125 GB on D: |

## 2. Backup integrity

All four C13 artefacts were re-verified, not assumed:

| Artefact | Check |
| --- | --- |
| `product-refs-c13.bundle` (320 MB) | `git bundle verify` from the Product repo: "records a complete history", sha1; contains every ref, including the seven stale worktree HEADs and the `product-pre-c13-0f4e2629e` tag |
| `product-untracked-c13.tar.gz` (35.5 MB) | 875 entries listed, restored into `D:\AI\tmp\c14-restore\untracked` → 875 files |
| `product-data-c13.tar.gz` (0.6 MB) | 2 961 entries (832 files) restored into `D:\AI\tmp\c14-restore\data`, including `data/user/chat_history.db`, `data/user/workspace/library/library.db` and a per-user `chat_history.db` |
| Tag `product-pre-c13-0f4e2629e` | resolves to `0f4e2629e` in the Product repo |

The restore rehearsal used an isolated directory under `D:\AI\tmp`; nothing was written
over the Product tree. The bundle is a history backup only — it says nothing about the
875 untracked files, which is why they have their own archive.

## 3. Fresh safety audit

| Check | Result |
| --- | --- |
| Untracked inventory vs C13 | **identical** (875 files, `diff` of both sorted lists is empty) |
| Ignored inventory | 162 846 entries (`.venv`, `web/`, `.tmp-e2e-homes`, `data/`, tool caches) |
| Collisions against the 95 changed paths | 0 untracked, 0 ignored |
| Case-insensitive duplicate untracked paths | none |
| Symlinks / junctions in tracked files or at depth ≤ 2 | none |
| Files locked by a process | none — no container mounts `D:\Project\DeepTutor-Product`, and no `node`/`python` process held it |
| Pre-advance manifest | sha1 of all 875 untracked files, `D:\AI\c13\untracked-manifest-pre-ff.json` |

## 4. The advancement

Executed from the Product repository only, after every check above:

```
cd /d/Project/DeepTutor-Product
git merge --ff-only product/lernfaro-consolidated-j3c
```

* exit code **0**
* HEAD `0f4e2629e…` → **`61db905c1…`**
* 34 commits entered, `git log 0f4e2629e..HEAD | wc -l`
* tracked status afterwards: 0 modified, 0 staged
* untracked status: 152 porcelain lines / 875 files, unchanged

No `reset --hard`, no `clean -fdx`, no forced checkout, no branch switch, no recursive
copy, no merge commit.

## 5. Data preservation

| Check | Result |
| --- | --- |
| Untracked files after ff | **875 identical, 0 missing, 0 changed** by sha1 against the pre-advance manifest |
| SQLite | 3 databases, `PRAGMA integrity_check` = `ok` for all |
| Commit reachability | `0f4e2629e`, `3bdbdd319`, `61db905c1` all ancestors of the new HEAD |
| Backups | untouched, still verifiable |
| Runtime import root | `python -c "import deeptutor"` → `D:\Project\DeepTutor-Product\deeptutor\__init__.py` |

Nothing was re-seeded to make a comparison pass; the manifest compares the same bytes.

## 6. Acceptance from the Product checkout

Every command ran with the working directory inside `D:\Project\DeepTutor-Product` and
that folder first on `PYTHONPATH`; `deeptutor.__file__` was printed and confirmed before
the suites ran.

| Check | Command | Result |
| --- | --- | --- |
| Dedicated token / reservation / admission suites | `pytest tests/services/llm/test_token_reservation.py test_model_bounds.py test_admission_integration.py` | **68 passed** (1:56) |
| OpenAPI contracts | `npm run contracts:check` | exit 0 |
| TypeScript | `npm run typecheck` | exit 0 |
| ESLint | `npm run lint` | exit 0 — 56 warnings, 0 errors |
| Localization | `npm run i18n:check` | **exit 1 — pre-existing**, see §9 |
| Production build | `npm run build` | exit 0, compiled in 2.1 min + type phase |
| Live browser suite | `playwright test --project=live-e2e tests/e2e-live/ai-usage.live.ts` | **19/19 passed** (1.2 min) |
| Backend health on the Product tree | `GET /health` | 200 |

Screenshots (19, sanitised) are under
`D:\AI\integration\lernfaro\evidence\c14\screenshots`. Two were opened and read, not
just counted: the learner dashboard in English and in German both show confirmed /
estimated / active-reserved / conservatively-held capacity as separate figures, with
`0` estimated usage and the request-outcome breakdown. UI acceptance in this phase
rests on those inspections plus the assertions in the suite.

Not run in C14: the full `tests/api` set (1 223 in C12) and the full
`tests/services/llm` + `narration` set (1 025). No source file changed between C13 and
C14 — `git diff --name-only 3bdbdd319..HEAD` lists documents only — so those counts
describe the same code; they are not presented as new evidence.

## 7. Gateway G4/G5 — the two cases C13 could not test

Harness: `D:\AI\c14\harness\g4g5_live.py`, run from the Product checkout. It writes the
gateway settings through `PUT /api/ai-gateway`, reads the route back from the Product,
and dispatches through the Product's own `factory.complete_with_config` with an isolated
`LLMConfig` — the same `openai_compat` provider stack the chat path uses. (`complete()`
resolves the model against runtime settings, where a local `llama_cpp` binding wins over
the gateway; the isolated config is the route the Product's settings describe.)

| Case | Evidence | Verdict |
| --- | --- | --- |
| **G4 tool schema** | Two function tools reached the upstream: receipt `model=fake-gpt-mini`, `tools_count=2`, `tool_names=[record_practice_answer, advance_mastery]`, `tool_choice=auto`, auth present. Measurement counted the surface: `components_measured=[messages, tools]`, **134 tokens of tool overhead** over the same messages without tools, `QUALIFIED` / `o200k_base`. | **PASS** |
| **G5 structured output** | `response_format` reached the upstream intact: receipt `response_format=json_schema:lesson_body:strict`, `scenario=lesson`, `model=fake-gpt-lesson`. The reply parsed as JSON, matched the declared shape (title + non-empty blocks, each with heading/body, one with evidence). Measurement `components_measured=[messages, response_format]`, 131 tokens, `QUALIFIED`. | **PASS** |

Both used the pinned `lernfaro-gettok:30a9779` image and the deterministic fixture; no
paid provider, no get-tok source change. The fixture's receipts gained `tools_count`,
`tool_names`, `tools_chars` and `tool_choice` — a harness change under
`D:\AI\gateway-runtime\gettok-stack`, because tool surfaces travel outside the prompt and
were otherwise invisible in a receipt.

## 8. Learning journey from the authoritative checkout

Harness: `D:\AI\c14\harness\learning_journey.py`, evidence
`D:\AI\c14\evidence\learning-journey.json`.

| Step | Result |
| --- | --- |
| Authenticate | admin session via `dt_token` cookie + adults-only acknowledgement |
| Synthetic content | one PDF seeded into a knowledge base, source visible to the course factory |
| Create course | 201 |
| Generate outline | 200, `state=outline_needs_review`, 1 module grounded in the page it was given (`grounded_in_page: true`) |
| Review gate before approval | nothing published |
| Approve outline | 200, revision `state=outline_approved` |
| Generate lesson | 200, 1 lesson with 2 blocks |
| Approve lesson | 200 → `ready_for_publication` |
| Practice before publication | **blocked**, `404 not_published` — the gate works |
| Publish own course in the test home | 200, revision 1 `published` |
| Practice readiness | 200 |
| Author a practice draft | **201** |

Two honest limits:

1. **Generation ran on the deterministic test generator, not the gateway.** The
   deployment's generator gate (`resolve_generator`) accepts either the deterministic
   provider or one `configured-llm` whose approved model must *equal* the configured chat
   model, while the fixture selects its branch by upstream model name. A multi-stage
   journey (outline, then lesson, then practice) therefore cannot be gateway-backed in a
   single process without either changing the fixture's routing model or relaxing an
   approval gate. Both would weaken what the gate is for, so the journey is labelled
   offline-deterministic and the gateway is proven by §7 and the C13 matrix instead.
2. **No reservations were written by this journey** (`/api/admin/ai/usage/requests` → 0
   rows) precisely because no provider was called. That is the correct answer, not a gap
   in accounting.

## 9. Post-migration defects and known gaps

No defect was introduced by the advance: the Product tree is byte-identical to the
integration tree at the same commit, all checks pass, and nothing needed repair.

Two pre-existing items are carried forward unchanged:

1. **`i18n:check` exits 1** — 169 keys added for the AI-usage surfaces in C11/C12 have
   no `zh` translation, so `zh` sits at 92.4 %. English, German (de-AT) and Persian
   (fa-IR) are complete and the German dashboard was inspected. This predates C14 and is
   a translation backlog, not a regression.
2. **Gateway-backed course generation** is blocked by the single-approved-model gate
   described in §8.1.

## 10. Worktrees

| Registration | State | Action |
| --- | --- | --- |
| `D:\Project\DeepTutor-Product` | Product, now at `61db905c1` | retained — authoritative |
| `D:\AI\integration\lernfaro` | `product/lernfaro-consolidated-j3c` | retained — recovery reference, still used by harnesses |
| 7 × `C:\Users\…\.local\share\opencode\worktree\273c64\*` and `…\kilo\worktree-pool\…` | `prunable`, detached, owned by other tools | **not touched**: they are interrupted registrations in other tools' folders, and the brief forbids force-pruning them |

Removed: none. Retained: 9. No directory was deleted with a filesystem command.

## 11. Gates

| Gate | Verdict |
| --- | --- |
| A. History and all local user data preserved | **PASS** — 875/875 identical, 3 DBs intact, tag + bundle + two archives |
| B. Real fast-forward completed safely | **PASS** — exit 0, no force, no merge commit |
| C. HEAD contains the C3–C13 implementation | **PASS** — 34 commits, all SHAs reachable |
| D. Backend runs from the Product checkout | **PASS** — import root printed, `/health` 200, 68 tests |
| E. Learning capabilities functional | **PASS (deterministic provider)** — course → outline → lesson → publish → practice draft |
| F. Gateway and accounting behaviour | **PASS** — C13's 20 live cases plus G4/G5 in C14 |
| G. Learner/admin dashboards in a real browser | **PASS** — 19/19, two screenshots inspected |
| H. Setup Wizard, auth, localization, licence | **PASS with a known gap** — auth and de/en/fa intact, `zh` parity backlog open |
| I. Worktree cleanup verified and non-destructive | **PASS** — nothing removed, reasons recorded |
| J. No paid calls, quotas, licensing, consent, public activity | **PASS** — local fixture only, audit-only policy, no push |

## 12. Remaining release-readiness issues

1. `zh` translations for the AI-usage strings (169 keys).
2. Gateway-backed multi-stage course generation needs an approval model that allows a
   per-stage model name, or a fixture that routes on something other than the model.
3. Provider token counts are fixture values; hard quotas stay **NO-GO** until real
   provider billing data exists (`provider_confirmed` is still a constant `False`).
4. Full `tests/api` / `llm`+`narration` suites were not re-run in C14 (no source change).

## 13. Next phase

C15 should be release-readiness only: close the `zh` parity backlog, re-run the full
backend suites once on the authoritative checkout, and decide the gateway-backed
generation approval model. No product surface, no enforcement.
