# Phase 1J.3-C15 — Release acceptance for the consolidated Product

C14 proved the consolidation. C15 asked the harder question: would this product
survive being installed, upgraded, backed up, restored and read in Chinese? Most of it
does. One thing it does not do is drive a multi-stage course through the gateway, and
that stays BLOCKED with the reason on the record rather than a workaround.

**Verdict: GO for a controlled self-hosted release of the tested scope, with the
documented limitations.** No hard quotas, no licensing change, no paid provider, no push.

| Area | Result |
| --- | --- |
| Localization gate | `i18n:parity` **PASS** (zh 94.0 %, de/de-AT/fa-IR/en 100 % of used keys); `i18n:audit` still exits 1 on `ja/pl/pt/vi` |
| `tests/api` | **1223 passed, 3 failed, 23 skipped** — identical to the C12 baseline |
| `tests/services/llm`+`narration`+`rag` | **2124 passed, 3 failed, 46 skipped** — identical to the C12 baseline |
| Frontend | typecheck 0, lint 0 (56 warnings), contracts 0, build 0 |
| Browser | **21/21** (19 preserved + 2 new language tests) |
| Fresh install | PASS |
| Upgrade from the C13-era data tree | PASS, migrations idempotent |
| Backup/restore | PASS, restored app re-authenticated with the same account ids |
| Gateway multi-stage course | **BLOCKED** — single-approved-model invariant, see §5 |
| Hard quotas | **NO-GO**, unchanged |

---

## 1. Starting state and final SHA

| Item | Value |
| --- | --- |
| Starting HEAD | `51a5e1ea707ff72faaf0cca1b868aeb3e4a04a7c` on `product/phase-0.5-preserve-product-layer` |
| Tracked changes at start | none |
| Untracked | 152 porcelain entries / 875 files |
| Restore tag | `product-pre-c13-0f4e2629e` → `0f4e2629e` |
| Disk | 124 GB free on D: |

Final HEAD is recorded in the commit that carries this document (see `git log -1`).

## 2. Localization closure

`i18n:check` failed in C14 because the Chinese catalogue was missing the AI-usage
surface. The inventory was rebuilt from source rather than from the earlier count:

| Locale | Missing app/common keys before | After |
| --- | --- | --- |
| `zh` | 128 (plus one empty `"s"` unit entry) | 0 |
| `de` | 41 (35 app + 6 common) | 0 |
| `de-AT` | 127 | 0 — 126 inherited from `de`, 1 authored |
| `fa-IR` | 1 (`Reporting period filter`) | 0 |

`zh` went from 92.4 % to **94.0 %** translated and **100 %** used-key coverage. The
translations are real Simplified Chinese with one settled term per concept
(预留 capacity, 保留 hold, 已确认 confirmed, 估算 estimated, 对账 reconciliation,
影子评估 shadow evaluation, 账本 ledger), the `{{from}}–{{to}} of {{total}}` placeholder
is preserved, and no entry was filled with English to silence the checker.

`npm run i18n:parity` now exits **0**.

`npm run i18n:audit` still exits **1**, for locales this release does not ship:
`ja`, `pl`, `pt` and `vi` each have 103–107 `t()` literals with no locale entry
(pre-existing), while `fr` is at 96.5 % of the English catalogue against its 65 % floor.
German, Austrian German, Persian, English and Chinese are all at 100 % of used keys.
That is reported as a limitation, not as a passing gate.

New tests:

* `web/tests/chinese-locale-quality.test.ts` — 22 AI-usage keys exist, are non-empty,
  differ from English and contain Chinese characters; terminology is consistent; every
  shared `{{…}}` placeholder survives; no stub entries. **4/4 pass.**
* `web/tests/e2e-live/ai-usage.live.ts` gains **B13b** (Chinese dashboard renders
  translated labels and not the English ones) and **B13c** (Persian renders RTL and the
  dashboard is actually mounted, not the loading line).

## 3. Backend regression from the Product checkout

All commands ran with the working directory in `D:\Project\DeepTutor-Product`,
`PYTHONPATH` pointing there, temporary directories under `D:\AI\tmp`.

An important environment note first. The **first** full `tests/api` run reported
294 failed / 912 passed / 20 errors. That was not a regression: with no isolated home,
the suite reads the Product's own `data/`, where `auth.json` has `enabled: true` and a
real account, so every unauthenticated test client was refused with 403
(`assert 403 == 400`). Re-running the same file with `DEEPTUTOR_HOME` set to an empty
directory gave 41/41. The Product's real settings were **not** modified to make tests
pass.

| Suite | Command | Result |
| --- | --- | --- |
| API | `pytest tests/api` | **1223 passed, 3 failed, 23 skipped** (10:14) |
| LLM + narration + RAG | `pytest tests/services/llm tests/services/narration tests/services/rag` | **2124 passed, 3 failed, 46 skipped** (17:11) |
| Now-fixed drift | `pytest tests/api/test_router_loader.py tests/api/test_canonical_route_surface.py` | 7 passed |

Both totals match the C12 baseline exactly (1223/3/23 and 1025+1099 with 3+46 skipped),
so no test was repaired by weakening an assertion.

The six remaining failures are all environmental, each verified by its own error text:

| Test | Cause |
| --- | --- |
| `tests/api/test_plugins_router.py::test_real_wheel_http_flow_uses_managed_worker_subprocess` | isolated `pip` dependency install exits 1 in this sandbox |
| `tests/api/test_render_storage.py::test_chat_output_reveal_requires_local_browser` | needs a locally installed browser |
| `tests/api/test_subagents_router.py::test_connect_list_and_disconnect_roundtrip` | Windows path normalisation: `\tmp` vs `/tmp` |
| `tests/services/llm/test_claude_code_provider.py::test_missing_login_is_reported_as_error_response` | the Claude Code CLI is not installed here |
| `tests/services/llm/test_github_copilot_provider.py::test_unavailable_model_does_not_send_inference[False]` / `[True]` | no Copilot credentials/proxy in this environment |

One genuine, in-scope defect was found and fixed: `deeptutor/api/router_index.json` was
stale relative to the router sources (`test_repository_index_matches_router_sources`
asked for `scripts/build_router_index.py`). Rebuilding it (67 routers, 844 routes) is the
repository's own instruction; the tracked file is the only backend change in C15.

## 4. Gateway and model-approval qualification

The C14 live results stand: tool schemas and `json_schema` response formats reach the
pinned `lernfaro-gettok:30a9779` gateway and its deterministic upstream with the Product's
own provider stack (134 counted tokens of tool overhead; the schema arrived as
`json_schema:lesson_body:strict` and validated).

C15 asked whether a **multi-stage** course can run through the gateway. The gate was
probed directly (`deeptutor/learning/course_factory/generator.py`):

| Condition | `resolve_generator()` |
| --- | --- |
| `DEEPTUTOR_COURSE_FACTORY_PROVIDER=configured-llm`, approved model == configured model | `ConfiguredLLMGenerator` — approved |
| same provider, approved model different from the configured model | `None`, `approved_model_mismatch` |
| no provider configured | `None`, `provider_not_approved` |

So the requirement is an **intended security invariant**: approval is bound to the one
model the installation actually runs, and it fails closed when the chat model is switched.
It is not a defect, and C15 did not weaken it.

The consequence is a genuine block: one approved model means one upstream model, and the
deterministic fixture selects its answer by upstream model name. A single model therefore
answers outline, lesson and practice requests with the same payload, and the Product's
schema validation correctly refuses the stages that do not match. Driving the whole chain
through the gateway would require either a fixture that routes on request content or a
relaxed approval contract; both would change what the gate is for.

**Classification: the gateway-backed multi-stage course journey is BLOCKED.** The
deterministic chain (below) is the passing path, and gateway-backed single-stage
generation plus tool/schema transmission are proven.

## 5. Educational workflow

From the upgrade fixture (§7) and the C14 journey, on the authoritative source:
course creation → grounded outline → outline approval → lesson with blocks → lesson
approval → `ready_for_publication` → practice **refused** with `not_published` before
publication → publish → practice draft **201**. Authorization and approval gates behaved
as designed; nothing was published without an explicit approval.

## 6. Frontend and browser

| Check | Result |
| --- | --- |
| `npm run typecheck` | 0 |
| `npm run lint` | 0 (56 warnings) |
| `npm run contracts:check` | 0 |
| `npm run build` | 0 |
| `npm run i18n:parity` | 0 |
| `npm run i18n:audit` | 1 (ja/pl/pt/vi, §2) |
| Playwright `ai-usage.live.ts` | **21/21** (1.4 min) |

Screenshots were inspected, not merely counted: Chinese dashboard (correct terminology,
no overflow), Persian dashboard (RTL shell, Persian labels, Latin status tokens inline),
German dashboard (long compounds fit). The first Persian capture showed only the loading
line — the test asserted `dir` and Persian characters, which the loading text satisfies —
so it was tightened to wait for the dashboard card before asserting and capturing.

## 7. Fresh install, upgrade, backup/restore

See `LERNFARO_INSTALL_UPGRADE_RESTORE_VALIDATION.md`; all three PASS with the exact
fixtures named there.

## 8. Deployment safety

* Setup is first-user-wins (`/api/auth/is_first_user` → `/api/auth/register` returns
  `role: admin, is_first_user: true`), and self-registration closes afterwards — observed
  in the fresh install and in the C15 test home.
* The adults-only declaration is enforced before any authenticated route (403 until
  `POST /api/audience/acknowledge`).
* The gateway credential is masked (`********`) on API reads, and `data/` holds
  `model_catalog.json` in plain JSON — the backup document already warns about this.
* No secrets appear in the frontend bundle path used here; the browser talks to the
  backend proxy, and the gateway key is server-side.
* `organization_usage_policy.json` does not exist in the Product data tree, so the policy
  is the audit-only default. No admission prototype was started.

## 9. Remaining limitations

1. Multi-stage course generation through the gateway is blocked by the approval invariant.
2. `ja`, `pl`, `pt`, `vi` remain incomplete and are not release languages; `i18n:audit`
   exits 1 because of them.
3. Six environment-dependent tests cannot run here (plugin wheel install, local browser,
   Windows path, Claude CLI, Copilot).
4. The three "known" LLM provider failures are the same three as C12: no provider
   credentials exist on this machine.
5. Provider token counts in every automated test are fixture values; hard quotas remain
   NO-GO for the reasons C14 recorded (gateway failover, alias drift, provider-confirmed
   billing).
6. The first `tests/api` run reading the Product's real `data/` shows what an
   unauthenticated client sees against a configured installation — expected behaviour,
   documented here so nobody mistakes it for a regression next time.

## 10. Next phase

Nothing in this list blocks normal development. The smallest justified next step is a
release-hardening pass that (a) decides the multi-model approval contract for
gateway-backed course generation, (b) finishes or formally drops `ja/pl/pt/vi`, and
(c) runs the environment-dependent tests on a machine that can host them. No new
architecture is required.
