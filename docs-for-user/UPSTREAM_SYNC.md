# Keeping SmartTutor in step with HKUDS/DeepTutor

This product is a private customization of the open-source
[HKUDS/DeepTutor](https://github.com/HKUDS/DeepTutor). It keeps the upstream Git
history, so upstream improvements arrive as ordinary merges. This guide is the
canonical procedure. The agent skill
`.claude/skills/deeptutor-upstream-maintainer/SKILL.md` is the short checklist
that points back here.

The last integrated upstream commit is recorded in
[`upstream-baseline.json`](upstream-baseline.json). Always update that file in
the same merge that brings in a newer upstream commit.

## 1. Remotes

| Remote | Purpose | Fetch URL | Push URL |
|---|---|---|---|
| `origin` | the product repository (the only place we publish) | `https://github.com/hassanbht/SmartTutor.git` | same |
| `upstream` | the official source, **read-only** | `https://github.com/HKUDS/DeepTutor.git` | `https://invalid.invalid/DO-NOT-PUSH.git` |

Verify them before every sync:

```bash
git remote -v
git config --local --get remote.upstream.pushurl   # must print the invalid URL
```

If the upstream push URL is missing or real, set it again. This changes the push
URL only; the fetch URL stays as it is:

```bash
git config --local remote.upstream.pushurl https://invalid.invalid/DO-NOT-PUSH.git
```

Never push to `upstream`. Never use `--force`, `--force-with-lease` or `--mirror`.

Since Phase 4.16 (2026-10-31) `origin` uses HTTPS on this machine; the
`github-personal` SSH alias was never configured here, and Git Credential Manager
authenticates the push. Never put a token or password in the URL. A machine that
has the SSH alias may use `git@github-personal:hassanbht/SmartTutor.git` instead;
both name the same repository.

The GitHub repository is private. Without an authenticated `gh`, GitHub's "forked
from" metadata can't be read, and it doesn't matter here: synchronization relies on
the shared Git ancestry, not on the GitHub fork badge.

## 2. What is upstream now?

```bash
git fetch upstream --tags --prune
git ls-remote --symref upstream HEAD          # default branch
git describe --tags --abbrev=0 upstream/main  # latest release reachable from main
git log --oneline <last_integrated_commit>..upstream/main
git rev-list --left-right --count main...upstream/main
git merge-base main upstream/main             # must equal last_integrated_commit
```

Integrate the upstream **default branch** (`main`), not only the newest tag,
unless its commits after the tag contain an identified breaking pre-release
change. In that case integrate the tag and record why.

If `git merge-base` finds no common ancestor, stop. Do not use
`--allow-unrelated-histories`, do not copy files over, and do not rewrite history.
Investigate how the history was broken and write a migration proposal.

## 3. Integrate on a branch, in its own checkout

```bash
git worktree add -b integration/upstream-<date> ../smarttutor-integration main
cd ../smarttutor-integration
git merge --no-ff --no-commit upstream/main
```

The product checkout often has untracked local tool folders. Keeping the merge in
a separate worktree keeps those untouched and leaves `main` intact if the
integration has to be abandoned. Abandoning is `git merge --abort` (or removing
the worktree and branch). `main` and `origin` are never affected.

Keep upstream's history. Use a real merge commit, not a squash.

## 4. Resolving conflicts

Resolve ordinary conflicts yourself; that is the expected workflow. For every
conflicted file:

1. Read the base (`git show <merge-base>:<path>`), ours and theirs.
2. Find out why upstream changed it (`git log <merge-base>..upstream/main -- <path>`).
3. Keep both behaviors where they are compatible. Adopt upstream's structure when
   it replaces ours, and move the product behavior into it.
4. Don't keep duplicate services just to avoid a conflict. Don't drop a product
   feature just because upstream has a component with a similar name.
5. Add or adapt tests for any product behavior that moved.

Stop and ask only for genuinely unresolvable decisions: two security
requirements that cannot both hold, a destructive data migration, private data
exposure, or a provider/licensing choice no policy covers.

### Product invariants (never weaken these)

- **Adults only.** `DEEPTUTOR_PRODUCT_AUDIENCE=adults_only` (aliases `adult_only`,
  `adults`, `18+`; `adult` stays rejected). Each account accepts the declaration
  itself. Production refuses to start when the audience is missing or invalid.
  Guardian/child surfaces stay refused while `adults_only` is declared.
- **Production preflight** (`deeptutor/services/security/production.py`) runs
  first in the lifespan and fails closed. The egress allowlist
  (`services/security/egress.py`) is consulted by every outbound client, so new
  upstream HTTP clients must call it too. Don't loosen approvals or the Gemini
  eligibility rules.
- **Privacy and ownership.** Per-account isolation, material-level reading
  authorization, cross-account requests answer 404/403, and documents are
  untrusted input. No private content may reach logs, citations, prompts or
  telemetry.
- **Learning state.** Mastery and progress change only through the learning
  service (`register_question` / `grade_interaction`). Model text and document
  instructions never change them. Answer keys stay server-side, hints are
  progressive, and PDF provenance is preserved.
- **Tutor behavior** `adult-tutor-v1`: hint-first on exercises, direct factual
  answers, no simulated emotional dependency, source-grounded citations. Keep the
  answer guard and the state-claim guard.

### Where product code meets upstream (keep these seams small)

| Seam | Product addition | How it was carried through v1.7.0 |
|---|---|---|
| `deeptutor/api/main.py` | audience, guardian, adaptive, learning video, practice and commerce routes | `_mount_product_routes()` runs after upstream's `mount_module_routes()`. Upstream's manifests are not edited. |
| `deeptutor/agents/loop/loop_host.py` + `python_scheduler.py` + `packages/chat-engine/src/core/run-loop.ts` | turn deadline, repeated-call stop, answer-guard tail release, mutating-tool record | Host effects. `call_round`/`dispatch_tools` may return `stop: true`, and both schedulers honor it. |
| `services/parsing/progress.py` | path redaction in indexing journal entries | `_redact()` calls `redact_paths()` first |
| `deeptutor/services/security/production.py` | refuses `DEEPTUTOR_CHAT_ENGINE=typescript-native` in production (its Node provider calls bypass the egress allowlist) | preflight violation `chat_engine_unreviewed` |
| `deeptutor/modules/manifests/parsing.json` | `pypdfium2` pin for the PDF text backend | regenerate with `python scripts/sync_module_requirements.py` |
| `pyproject.toml` `[tool.deeptutor.optional-dependencies]` | `archil` extra | one line |
| `.gitignore` | tracks `docs-for-user/`, `docs/upstream-reference/` and `.claude/skills/` | upstream ignores `docs-for-user/`. This fork does not. |
| `web/features/notes/components/NoteEditor.tsx` + `NoteWorkspace.tsx` | "Create practice questions" in Dito's selection menu (optional `onDraftQuestions` prop) and the workspace handler that opens the draft review | a menu item after "Ask about the selection…" plus one prop. The selected text travels in session storage (`web/lib/question-draft-handoff.ts`), never the URL. |
| `deeptutor/services/security/production.py` | refuses `DEEPTUTOR_QUESTION_DRAFTING_PROVIDER` values other than unset/`configured-llm` in production | preflight violation `question_drafting_provider_invalid` |
| `deeptutor/services/llm/factory.py` `complete_with_config`, `services/llm/exceptions.py`, `services/rag/source_pages.py` | AI question drafting calls `complete_with_config(config, prompt, system_prompt=, max_retries=, response_format=, max_tokens=)`, classifies `LLMTimeoutError`/`LLMRateLimitError`/`ProviderContextWindowError`/`LLMAuthenticationError`/`LLMModelNotFoundError` and egress `ExternalProviderDenied`, and reads pages with `native_page_texts`/`source_digest` (Phase 4.16.1) | not modified upstream code. Re-run `deeptutor/learning/tests/test_question_drafting.py` and `test_drafting_eval.py` after any upstream change to these signatures, to the capability table, or to the egress check in `provider_factory.py`. |
| `web/next.config.js` `redirects()` | `/courses/:path*` → `/learning` (temporary) | one entry. Keep it temporary while restoring courses is an open decision. |
| `web/locales/*/app.json` | product keys | merge as JSON by key against the merge base, not as text |
| RTL | logical Tailwind classes (`ms-`/`me-`/`ps-`/`pe-`, `text-start`, `border-s`) | new upstream UI arrives with physical classes. Convert them in conflicted lines, and sweep new screens when time allows. |

### Decisions recorded at the v1.7.0 integration

- Upstream removed Courses (API, pages, `course_study`; HKUDS `28c11e2a`). The
  product's course authorization hardening was dropped with it, along with
  `tests/multi_user/test_course_authorization.py`. The MarginNote device-token
  test now uses the sessions router as its "ordinary session route".
- Phase 4.16 audit of that removal: no migration touches stored course data
  (`<workspace>/courses/courses.json` stays on disk, unread). Old `/courses` and
  `/courses/<id>` bookmarks redirect temporarily to `/learning`. `/api/courses`
  answers 404, and only the removed frontend ever called it. Mastery paths,
  reading workspaces and the Learning dashboard cover part of what courses
  grouped. Whether to restore course grouping is an **open product decision**;
  don't reintroduce it silently during a sync.
- Upstream moved its developer handbook to `docs-for-dev/` and ignores
  `docs-for-user/`. Product docs stay in `docs-for-user/`.
- Upstream deleted five chat selectors and the old reading header and library
  filter. Its redesigned components were adopted, and our RTL classes were
  re-applied to the conflicted lines.
- `web/package.json`: the uncommitted 2026-10-25 downgrade (exceljs 3,
  rehype-katex 1, remark-math 3) was not committed. The product follows
  upstream's versions, and `web/lib/rehype-katex-math.ts` stays as a no-op-safe pass.

## 5. Data and migrations
### Decisions recorded at the v1.7.1 integration (2026-11-01)

Target: upstream `main` at `f7aed0744` (tag `v1.7.1`), which is also the tip of
upstream `main`. The merge base was `1ea7df155`, exactly the recorded baseline,
so this merge integrated 357 upstream commits over 27 product commits. 590 files
changed (75,759 additions, 10,402 deletions); 31 files conflicted.

- **Identity.** Upstream added `must_change_password` (an admin-assigned password
  is still in use) and the product already had `token_version` (bump to
  invalidate issued tokens). Both fields are now on every record and both
  functions exist. They answer different questions: `token_version` is the
  authorization boundary, `must_change_password` is a UI prompt. `set_password`
  still bumps the token version, so a password change still invalidates sessions.
- **Locale catalogs.** Merged as JSON by key against the merge base
  (`scripts`-free three-way merge), not as text. `fa-IR`, `de-AT` and their keys
  are kept; upstream's `pt`, `vi`, `ja` and `tr` are added everywhere they belong
  (`APP_LANGUAGES`, `UiLanguage`, `SUPPORTED_RESPONSE_LANGUAGES`,
  `_LANGUAGE_LABELS`, `BUNDLE_LOADERS`, `ResponseLanguage`). Persian keeps the
  bare `fa` *answer* language independent of the `fa-IR` interface locale.
- **Bundle loading.** Kept the product's `BUNDLE_LOADERS` map (one lazy loader per
  locale) instead of upstream's chain of `if` statements, and added the four new
  locales to it.
- **RTL.** `ChatMessageList`'s generated-file cards adopt upstream's wrapper
  structure, with `text-left` converted to the logical `text-start`. The product's
  RTL block in `globals.css` and upstream's new `.learning-text` typography block
  both remain.
- **Videogen.** Adopted upstream's `_submit_path()` / `_status_url()` hooks and
  the poll budget. The base `_submit_path()` reads the class `SUBMIT_PATH`
  attribute so the product's `openrouter_video` adapter keeps working unchanged;
  upstream's `xai` adapter is registered alongside it. No egress policy changed.
- **RAG page text.** Kept the product's `native_page_texts()` boundary (the index
  and the lesson reader must agree on page text) and adopted upstream's
  furniture/list indexing. Furniture-only pages are no longer re-indexed from the
  text layer, so a printed page number cannot become a chunk.
- **Safe errors.** `routers/knowledge.py` keeps `_safe_detail(exc)` rather than
  upstream's `str(exc)`; provider and parser messages must not reach the client.
- **README.** The product's Docker/installation section is kept (it documents
  `smarttutor:local` and that the upstream image is reference-only); upstream
  moved most of that detail to docs.deeptutor.info.
- **Router index.** Regenerated with `scripts/build_router_index.py` (63 routers,
  778 routes) rather than hand-merged.


Before accepting changes to models, storage, workspace paths or notebooks:

- list upstream migration code (`git diff <base>..upstream/main --stat -- '*migrat*' deeptutor/services/storage deeptutor/learning`)
- run the new version against a **copy** of synthetic old data in an isolated
  `DEEPTUTOR_HOME`. Never run an unverified migration on real learning data.
- check that startup, reading, adaptive practice and ownership still work, and
  keep a backup (`scripts/backup_restore.py`).

## 6. Regression checks

Run from the integration checkout, with dependencies installed only into its own
`web/node_modules` and a project or isolated virtualenv:

```bash
python -c "import deeptutor.api.main"
python -m pytest -q tests deeptutor/learning/tests      # or per directory
python scripts/sync_module_requirements.py --check
cd web && npm ci && npm run typecheck && npx vitest run && npm run test:node && npm run build
cd packages/chat-engine && npm ci && npm test
docker compose -f docker-compose.yml config            # each Compose combination
```

Compare against the previous run, never against zero. Known failures after
the v1.7.0 integration (Windows development machine):

- carried from before: 3 pytest collection errors (missing optional
  `slack_sdk`/`telegram`), `tests/i18n/test_persian_and_austrian_locales.py`
  (catalog gaps in de-AT/fa-IR), the Persian/language-label Node tests, and the
  older pytest failures listed in the Phase 4.15.4 report;
- upstream tests that also fail on a clean upstream checkout on Windows (POSIX
  process groups, `/tmp` paths): `tests/modules/test_render_cancellation.py`,
  `tests/modules/test_worker_stream.py`, `tests/services/test_media_gen.py`
  (3), `tests/services/partners/test_safe_filename.py`, and the chat-engine test
  "native memory reads fixed scoped files…";
- environment-dependent: `tests/multi_user/test_learning_video.py::
  test_a_generated_clip_is_published_only_after_validation_and_served_to_its_owner`
  passes only where the runtime settings configure a text-to-video provider.
  (The `/app` versus `/approve` false positive in `test_api_docs_policy.py` was
  fixed in Phase 4.16 with path-aware matching.)
- Python 3.11 in Docker: mount `scripts/` read-only beside `deeptutor/` and
  `pyproject.toml`. Without it the module catalog doesn't see a source checkout,
  treats every feature module as uninstalled, and module routes and
  knowledge-base tests fail.
- Phase 4.16 rerun (2026-10-31, Python 3.14 on Windows): 59 tests in `tests/api`
  (partners channel schema, subagents), `tests/app` (resend/recovery),
  `tests/core` (exec tool), `tests/i18n`, `tests/modules`, `tests/multi_user`
  (commerce renewal, kb_move), `tests/plugins`, `tests/runtime` (launcher),
  `tests/tools`, `tests/utils` (pdf geometry) and `tests/video_learning` fail
  identically on an untouched checkout of `981b00d5`. Treat that list as this
  machine's baseline.

Any **new** failure must be fixed or explicitly reported. Don't skip or weaken
tests. When upstream changes an exception type or an import location, adapt the
test's patch target or expectation to the new contract and keep the asserted
behavior (refusal status, no disclosure, mastery authority).

## 7. Publish

```bash
git commit                                   # the merge, with a message naming the upstream SHA
# update docs-for-user/upstream-baseline.json in the same merge (or the commit right after it)
git checkout main && git merge --ff-only integration/upstream-<date>
git push origin main                         # or the HTTPS URL above; never --force
git ls-remote origin refs/heads/main         # must equal local main
```

If origin has commits you don't have locally, fetch and merge them first. Never
overwrite them.

## 8. Recovery

- The integration fails: `git merge --abort`, or delete the integration
  worktree and branch. `main` is unchanged.
- `main` was fast-forwarded locally and the result turns out wrong before it is
  pushed: keep the work with `git branch rescue/<date> main`, find the previous
  `main` in `git reflog main`, and ask the owner before moving `main` back.
- Once `main` is pushed, fix forward with a new commit. Never reset or
  force-push a published `main`.
