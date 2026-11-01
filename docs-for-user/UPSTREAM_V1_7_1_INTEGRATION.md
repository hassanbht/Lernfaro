# Upstream v1.7.1 integration (2026-11-01)

## 1. Executive summary

SmartTutor now carries upstream DeepTutor **v1.7.1** (`f7aed0744`). The merge kept
the product's Git ancestry, brought in 357 upstream commits over 590 files, and
resolved 31 conflicting files by reading both implementations rather than picking
a side. Every security control in `UPSTREAM_SYNC.md` survived: adults-only
audience, fail-closed production preflight, egress allowlist, per-account
isolation, material-level reading authorization, mastery authority, hidden answer
keys, and AI question drafting with live generation **still disabled**.

No provider was called, no credential was read or written, no egress list was
changed, and no product decision (Courses, adult-only, drafting activation) was
altered.

## 2. Exact Git history and ancestry

| Item | Value |
|---|---|
| SmartTutor starting commit (`main`) | `fcc8e3731` |
| Upstream target | `f7aed0744c36c5afef16a4261c31ebee1208cac2` (`release: v1.7.1`, 2026-11-01T00:50:27+08:00) |
| Tag | `v1.7.1`, pointing at the same commit |
| Upstream `main` tip | identical to the tag — no untagged commits were pulled in |
| Merge base | `1ea7df155447f4caf0e3abc86b3ff5395479cd4a` (the recorded baseline, unchanged) |
| Commits integrated | 357 upstream, over 27 local |
| Diff size | 590 files, +75,759 / −10,402 |
| Integration branch | `integration/upstream-v1.7.1` |
| Merge style | `git merge --no-ff`, upstream ancestry preserved, no rebase, no squash |

`git merge-base main upstream/main` still equals the previously recorded
baseline, so the product's history was linear before this merge and the merge
adds exactly the upstream commits since v1.7.0.

## 3. Upstream changes incorporated

Grouped by area, from the 357 commits:

- **Identity and auth:** `must_change_password` on the account record, a
  temporary-password prompt, scoped password changes.
- **RAG:** MinerU reference lists are indexed (`list_items`), page furniture
  (headers, footers, page numbers) is dropped instead of becoming chunks.
- **Videogen:** a shared task adapter with `_submit_path()` / `_status_url()` hooks
  and a poll budget; new xAI (Grok Imagine) adapter.
- **Reading / learning:** upstream's learning typography block and `rehype-dir`
  markdown plugin.
- **Localization:** `pt`, `vi`, `ja`, `tr` added to the UI, response languages and
  prompt labels.
- **Frontend:** 47 components, 25 features and 23 lib modules changed, including
  a restructured README and new settings surfaces.
- **Desktop app:** `apps/desktop` (50 files) and release workflows.
- **Tests:** ~71 web tests and ~56 service tests added upstream.

## 4. Conflict-by-conflict resolution

31 files conflicted. No file was resolved by a blanket "ours" or "theirs", and no
conflict was resolved by line count.

| # | File | Resolution |
|---|---|---|
| 1 | `README.md` | Kept the product's install/Docker section (`smarttutor:local`, upstream image marked reference-only); upstream moved that detail to its docs site. |
| 2 | `deeptutor/api/router_index.json` | Regenerated with `scripts/build_router_index.py` (63 routers, 778 routes) instead of hand-merging the fingerprint. |
| 3 | `deeptutor/api/routers/knowledge.py` | Kept `_safe_detail(exc)` over upstream's `str(exc)`: parser/provider messages must not reach clients. |
| 4 | `deeptutor/api/routers/settings.py` | Union: `Depends` (product) **and** `field_validator` (upstream) imports; `fa` **and** `vi`/`tr` in the response-language literal. |
| 5 | `deeptutor/core/response_languages.py` | Union of response languages: `fa`, `vi`, `tr`. |
| 6 | `deeptutor/multi_user/identity.py` | Both fields (`token_version`, `must_change_password`) and all three functions (`set_disabled`, `bump_token_version`, `set_must_change_password`). See §5. |
| 7 | `deeptutor/reading/store.py` | Union import: `MARKDOWN_SUFFIXES` (upstream) plus `verify_pdf_original` (product). |
| 8 | `deeptutor/services/config/provider_runtime.py` | Both videogen provider specs: `openrouter` (product) and `xai` (upstream). |
| 9 | `deeptutor/services/prompt/language.py` | Union: `fa`, `vi`, `tr` labels. |
| 10 | `deeptutor/services/rag/source_pages.py` | Kept `native_page_texts()` and adopted upstream's furniture/list helpers; furniture-only pages no longer fall back to the text layer. See §7. |
| 11 | `deeptutor/services/settings/interface_settings.py` | `UiLanguage` = product locales (`fa-IR`, `de-AT`) + upstream's four. |
| 12–13 | `deeptutor/services/videogen/adapters/{__init__,async_task}.py` | Adopted upstream's hooks; base `_submit_path()` reads the class `SUBMIT_PATH` so `openrouter_video` keeps working; both adapters registered. |
| 14 | `web/app/(utility)/profile/page.tsx` | Union of icon imports (product's extra icons + upstream's `Lock`). |
| 15 | `web/app/globals.css` | Both blocks: product RTL/font rules **and** upstream `.learning-text` typography (one extra closing brace added). |
| 16 | `web/components/common/RichMarkdownRenderer.tsx` | Both plugin pushes: `rehypeKatexMath` (product) and `rehypeDirAuto` (upstream). |
| 17 | `web/components/settings/SettingsNav.tsx` | Kept the product comment explaining catalog fallback. |
| 18 | `web/components/space/SpaceDashboard.tsx` | Kept the product's `localizeCopy` (all locales) over upstream's zh-only shortcut. |
| 19 | `web/context/app-shell-storage.ts` | Adopted upstream's single `ResponseLanguage` source and kept `fa` in the supported list. |
| 20–21 | `web/features/chat/messages/ChatMessageList.tsx` | Adopted upstream's card structure, converted `text-left` → logical `text-start`. |
| 22 | `web/features/settings/store/SettingsStore.tsx` | Adopted upstream's re-export, kept the product's `fa` option in the shared module. |
| 23 | `web/i18n/init.ts` | Kept the product's `BUNDLE_LOADERS` map; added `pt`/`vi`/`ja`/`tr` loaders. |
| 24 | `web/i18n/languages.ts` | Union of normalization branches and of the `ResponseLanguage` union (`fa` + upstream's additions). |
| 25–30 | `web/locales/{en,de,fr,pl,uk,zh}/app.json` | Three-way merge **by key against the base**, not by text. |
| 31–32 | `web/tests/language-preferences.test.ts`, `web/tests/settings/settings-store.test.ts` | Updated expectations: 12 app locales, 18 response languages. |

## 5. Authentication and identity changes

Upstream added `must_change_password`; the product already had `token_version`.
They are not alternatives:

- `token_version` is the **authorization boundary**. It is bumped on password
  change, on disable, and on explicit invalidation, so a token issued before the
  change stops being accepted.
- `must_change_password` is an **advisory prompt** recording that an account is
  still on an administrator-assigned password. It grants nothing and blocks
  nothing on its own.

Both fields are canonicalized in `_canonical_record` (so old records read from
`users.json` gain `must_change_password: false` without a migration), and all
three functions coexist. Upstream's provisioning path calls
`set_must_change_password`; the product's admin and logout paths call
`bump_token_version`. Because the merge kept the product's `set_password` (which
bumps the version), changing a password still invalidates every outstanding
token — the property the product's session model depends on.

**Migration:** none needed. The users file is JSON and both fields default
safely; no schema or table changed.

## 6. Database and migration analysis

- No SQL migration, Alembic revision or storage-schema change was introduced by
  the merge. Upstream's only file matching `*migrat*` is
  `deeptutor/services/workspace/data_migration.py` plus its test, which move
  workspace paths and do not touch learning data.
- The product's JSON stores (`users.json`, drafts, batches, reading materials,
  mastery records) keep their shape; the two new identity fields are additive and
  defaulted on read.
- Draft/batch records, reading references and mastery aggregates were not
  rewritten. No destructive migration was run, and no real user data was touched.
- `deeptutor/api/router_index.json` is a generated artifact and was regenerated,
  not merged.

## 7. Product-specific behavior preserved

- **RAG page text.** `native_page_texts()` remains the single definition of page
  text shared by the index and the lesson reader (`_enrich_pages` matches an
  indexed chunk against it). Upstream's improvements were adopted *around* it:
  `_block_text` now includes `list_items`, and a page that held only furniture is
  indexed as empty instead of falling back to the text layer, so a printed page
  number cannot become a chunk.
- **Videogen.** The product's `openrouter_video` adapter keeps its `SUBMIT_PATH`
  class attribute; upstream's base class now reads that attribute through
  `_submit_path()`, so both adapters share one polling loop with a real budget.
  No egress approval was added for either provider.
- **Locales.** `fa-IR`, `de-AT` and all their keys are intact; the four upstream
  locales were added. Persian answers stay `fa` while the interface stays `fa-IR`.
- **RTL.** The RTL block in `globals.css`, logical Tailwind utilities and
  `LanguageScript` are unchanged; upstream's new card structure in
  `ChatMessageList` was converted to `text-start`.
- **Courses.** `/courses` still redirects to `/learning`, `/api/courses` still
  404s, and stored course data is untouched.
- **Adults-only.** `DEEPTUTOR_PRODUCT_AUDIENCE=adults_only`, the per-account
  declaration and the production refusal for a missing/invalid audience are
  unchanged; `adult` is still rejected.
- **Learning state.** Mastery and review scheduling are still written only by the
  learning service; the answer guard and state-claim guard are untouched.

## 8. Security findings

- No product security control was weakened to make the merge pass.
- `routers/knowledge.py` deliberately keeps `_safe_detail`; upstream's `str(exc)`
  would have echoed parser internals to the client.
- `ChatMessageList`'s new structure is presentation-only; no new URL, fetch or
  storage path was introduced.
- Identity: keeping `token_version` means upstream's new prompt cannot be used as
  a session boundary by accident, and password changes still invalidate tokens.
- The egress allowlist and `DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS` were not
  edited. The new xAI videogen adapter is registered but unreachable without an
  approved provider, a key and an allowlist entry — exactly like every other
  adapter.
- Question drafting remains disabled: no `configured-llm`, no approved model, no
  approved language.

## 9. AI question drafting compatibility

Preserved in full: `QuestionDraft` / `QuestionDraftBatch`, source-grounded
generation, human editing, explicit approval and rejection, owner-scoped storage,
approval revalidation, stale-source rejection, idempotent approval, hidden answer
keys, budgets, expiry and retention.

The upstream changes it depends on are compatible:

- `services/rag/source_pages.py` kept `native_page_texts()` and `source_digest()`
  signatures, so the drafting source resolver still gets revision-pinned pages.
- `services/llm/factory.py` `complete_with_config` and the LLM exception classes
  were not touched upstream.
- `provider_runtime.py` gained a videogen provider only; the drafting provider
  gate and `production.py` preflight are unchanged.

**Live generation remains disabled.** `DEEPTUTOR_QUESTION_DRAFTING_PROVIDER` is
unset, no provider name was added to the catalogue or the allowlist, no model was
approved, no language list was written, and the deterministic fake is still
refused in production.

The CSV formula-injection fix in `drafting_eval/scorecard.py` is untouched and
its regression tests still run (they are part of the 140 drafting tests).

## 10. Test commands and exact outcomes

Run from the integration checkout, on this Windows development machine.

| Command | Outcome |
|---|---|
| `python -c "import deeptutor.api.main"` | **ok** (routes mount after the merge) |
| `python -m py_compile` on all 11 changed Python modules | **ok** |
| `python scripts/build_router_index.py` | **ok** — 63 routers, 778 routes; fingerprint regenerated |
| `python -m pytest deeptutor/learning/tests tests/multi_user -q` | **1808 passed, 3 failed** in 10:15 |
| `npm run typecheck` | **exit 0** |
| `npx vitest run` (full suite) | **exit 0 — 233 files, 1299 tests, all passed** |
| `npm run lint` | **exit 0 — 0 errors**, warnings only |
| `npm run build` | **exit 0** — 53/53 static pages, TypeScript phase passed |
| `npm run test:node` | **exit 1** — the Persian language-label assertions (see §11) |

The drafting suites specifically: `test_question_drafting.py`,
`test_drafting_eval.py` and `tests/multi_user/test_question_drafting_isolation.py`
all pass, including the two CSV-escaping regression tests.

Identity and isolation suites (`tests/multi_user/*`: identity and paths, request
identity, resource and workspace authorization, reading material authorization,
WS account authorization, question drafting isolation) all pass.

**Not run, and therefore not claimed:** the whole `tests/` tree (the previous
phase stopped it at ~1 % — it needs hours here), Python 3.11 in Docker (no local
`python:3.11` image and this phase must not pull one), `packages/chat-engine`
`npm test` (not installed in this checkout), and browser end-to-end flows (§11).

## 11. Remaining upstream changes deferred, and known failures

Every failing test above was already in the recorded known-failure list for this
machine before this phase:

| Failure | Classification |
|---|---|
| `test_assessment.py::test_old_submission_retry_cannot_overwrite_newer_answer` | Pre-existing. Reproduced at `e8d6492c2` and still failing at `b24a61e0b`. |
| `tests/multi_user/test_kb_move.py` (2 tests: LlamaIndex retrieval, LightRAG native workspace) | Pre-existing; documented under "known failures after the v1.7.0 integration" (`tests/multi_user (commerce renewal, kb_move)`). |
| `web/tests/i18n-locale-semantics.test.ts` (Persian label, `npm run test:node`) | Pre-existing catalog gap. `language.persian` exists only in `de-AT` and `fa-IR`; upstream's other catalogs lack it too, so this new upstream test cannot pass for `en`, `ja`, `pt`, `tr`, `vi` or `zh` without translating the key into each of them. Not fixable by a merge decision. |

Deferred to later phases (recorded, not addressed here): the multi-worker
rate-limit redesign, persisted request reservations, retry-cost accounting,
background draft cleanup, Reading Library drafting provenance, native-language
qualification, and any provider activation.

Browser/end-to-end verification (§8 of the phase brief) was **not** performed:
no server was started for interactive account/login/reading flows in this phase,
so no claim is made about them beyond the automated suites.

## 12. Owner decisions needed

1. **Persian label gap.** Fill `language.persian` (and `language.germanAustrian`)
   in every shipped catalog, or accept the failing Node test as known. The
   product catalogues would also need the four upstream locales filled.
2. **Courses.** Still removed and redirected. Restoring course grouping remains an
   open product decision; nothing was reintroduced.
3. **Upstream `dev`-only work.** Only `upstream/main` (the v1.7.1 release commit)
   was integrated. Branches such as `dev`, `preview` and `multi-user` were not
   merged.
4. **Drafting activation.** Unchanged and still pending the pre-pilot owner
   decisions in `AI_QUESTION_DRAFTING_PRE_PILOT_AUDIT.md` §10.
