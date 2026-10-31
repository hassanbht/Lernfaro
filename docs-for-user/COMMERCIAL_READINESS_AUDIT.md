# Commercial Readiness Audit (Phase 4.0)

Audit date: 2026-10-23. Scope: read-only assessment of the working tree in `D:\Project\DeepTutor-Product`
against the commercial product direction (web-first, private materials, PostgreSQL, distinct brand,
`fa-IR` / `de-AT` / `en`). **This document is not a legal opinion and does not declare the product
release-ready.** No application code, schema, dependency declaration, Docker or compose file, stored
material, or test was changed to produce it; this file is the only change.

Evidence labels used throughout:

- **V**: verified in this phase by reading the cited code/config directly, or by a run recorded in section 9.
- **R**: read in the cited code by a delegated read-only audit pass in this phase; the citation was not
  re-opened line by line afterwards (high-impact R items were spot-checked and promoted to V).
- **Inferred**: a reasoned consequence of V/R facts that was **not** exercised by a test or run.
- **Unverified**: not checked; stated only as an open question.
- **Ext**: an upstream fact retrieved from an official source on 2026-10-23 (URL given).

Status vocabulary used for conclusions (sections 4–8, register): **Verified** (all supporting evidence V
or Ext), **Partially verified** (rests partly on R, or the code path was read but not exercised),
**Unverified** (Inferred or not checked), **Blocked** (cannot be settled without an environment change or
an owner/legal decision). Severity and verification status are independent: a P0 must be Verified.

This document was finalized in a continuation pass on the same day. That pass recovered the G4–G6
results from the original logs (no rerun was needed, no test process was still running), re-read the
release workflows, the exec gate and the auth control flow, and edited only this file (section 9.4).

---

## 1. Executive summary

The repository is a working, feature-rich fork of HKUDS/DeepTutor v1.6.15 with a substantial uncommitted
hardening layer (Phases 1.4–3.14: PDF text boundary, input validation, render-mode invariant, read-only
inventory, upstream-update containment). The PDF safeguards are real and well tested. The product as a
whole is **not ready for a commercial release**. The blockers are mainly about governance, licensing and
safe defaults, not missing features:

1. **No product source of record (P0).** `HEAD` equals `upstream/main` exactly (`a31d8262`, zero product
   commits). Every product change, including the containment of upstream automation, exists only as
   uncommitted files in one local worktree. The last-fetched `origin/main` still contains `.github/pull.yml`
   (hard-reset of `main` to `HKUDS:main`) and the upstream PyPI/GHCR publishing workflows.
2. **PyMuPDF licensing (P0).** PyMuPDF (AGPL-3.0 or an Artifex commercial license) is a core dependency, the
   production-default PDF text engine and is imported by about a dozen production modules. Whether a
   closed-source web service may ship it requires a legal/licensing decision.
3. **Fail-open defaults (P0).** Authentication is disabled by default. In that mode every request is a
   local admin, CORS reflects any origin with credentials, the server binds `0.0.0.0`, and host-side
   (application-level) code execution is enabled by default. A production deployment that misses one
   setting is fully open. There is no "production profile" that refuses to start in this state.
4. **Upstream product identity (P0, owner decision).** The DeepTutor name, HKU logos, upstream links and
   upstream About page are hard-coded across the UI, API and package names, with no central brand
   configuration. Apache-2.0 §6 grants no trademark rights.

Next tier (P1, before production rollout): identity/session revocation (JWT role is never re-validated;
the `disabled` flag is not enforced), user deletion that leaves all user data behind, raw exception text
in API responses, a reading upload that runs extraction on the event loop, no PostgreSQL/migration
framework and no backup/restore procedure, no dependency lock files, missing `fa-IR` locale and RTL
support, third-party data egress (LLM providers, MinerU/PageIndex cloud) without a documented data
processing position, 11 failing tests in the uncommitted update-containment work (CR-31), and host
code execution offered through application-level isolation by default with exec gates that fail open
(CR-32).

Recommended next step: Phase 4.1, make the reviewed work the product source of record and replace the
upstream release automation, with the license decision gate (4.2) in parallel (section 11).

What is solid (V): the reading engine's PDF render-mode invariant and read-only inventory (133 tests
pass), the shared PDF text boundary (1390 passed, 1 xfailed), per-user filesystem isolation of the main
stores, KB grant and book-sharing checks that re-read permissions per request, zip extraction limits,
admin-only plugin installation, and the upstream self-update lock (`product_self_update_allowed()` always
returns `False`; verified by reading the code, while its tests currently fail, see CR-31).

---

## 2. Verified repository state and application architecture

### 2.1 Repository state (V)

| Item | Value |
| --- | --- |
| Root | `D:/Project/DeepTutor-Product` |
| HEAD | `a31d82624c27d75f4e771d4fcb78dce16470b383` (`release: v1.6.15`, upstream author) |
| Branch / tag | `main` / `v1.6.15` (tag points at HEAD) |
| Relation to upstream | `HEAD == upstream/main` (last fetch); `git rev-list --count HEAD ^upstream/main` = 0 |
| `origin/main` (last fetch, not re-fetched) | `a31d8262`, i.e. identical to upstream; contains `.github/pull.yml`, `docker-release.yml`, `pypi-release.yml` |
| Remotes | `origin` = private product repository; `upstream` = `https://github.com/HKUDS/DeepTutor.git` |
| Worktree at start | 65 entries: 3 deletions (`.github/pull.yml`, release workflows), 38 modified, 24 untracked (incl. `.serena/`, `deeptutor/utils/pdf_text.py`, `deeptutor/reading/inventory.py`, `scripts/reading_inventory.py`, `docs/upstream-reference/`, PDF fixtures and tests) |
| Other worktree | `.../opencode/worktree/f6b387/quiet-mountain` (detached, prunable): **not used** |

Snapshot hashes of `git diff` and of every untracked file were taken before the audit and compared at the
end (section 9.4).

### 2.2 Architecture (V, from `AGENTS.md` and code)

- Backend: FastAPI (`deeptutor/api/main.py`), routers under `deeptutor/api/routers/`, a durable turn
  service (`TurnApplicationService`) over a per-user SQLite session store, capabilities and tools
  registries, and a WebSocket entry point (`unified_ws.py`).
- Frontend: Next.js 16 / React 19 (`web/`), with an auth-redirect proxy (`web/proxy.ts`). The proxy is a
  UX gate only; backend authorization is evaluated separately below.
- Persistence: stdlib `sqlite3` (about 13 databases) plus JSON files under `data/` (section 6).
- Multi-user: `deeptutor/multi_user/` (identity in `users.json`, per-user path scopes, grants, guardians,
  learning policies).
- Packaging: wheel `deeptutor` (includes a built frontend under `deeptutor_web/` when prepared by
  `scripts/prepare_web_package.py`), CLI-only package `packaging/deeptutor-cli`, and Docker images built
  from local source.

### 2.3 PDF baseline from Phases 1.4–3.14 (V)

- `get_pdf_text_backend()` returns `PyMuPDFTextBackend()` (`deeptutor/utils/pdf_text.py:619-627`); no
  automatic engine fallback exists.
- Dependencies (uncommitted): `PyMuPDF>=1.26.0` and `pypdfium2>=5.14.0,<5.15.0` in `pyproject.toml:73-74,137-138`,
  `requirements/cli.txt:52-53`, `packaging/deeptutor-cli/pyproject.toml:62-63`; optional
  `parse-pymupdf4llm = ["pymupdf4llm>=1.28.2"]` (`pyproject.toml:232`).
- `scripts/reading_inventory.py` declares `--store-root` with `required=True` and no default
  (`scripts/reading_inventory.py:50-53`).
- Test environment: the isolated Phase 3.11 venv (Python 3.12.0, PyMuPDF 2.0 / MuPDF 1.28.5, pypdfium2
  5.14.0, pytest 9.1.1), outside the repository. The **system** interpreter has pypdfium2 5.12.1, which
  does not satisfy the declared range (R; consistent with Phase 3.11's note).

---

## 3. License and provenance evidence matrix

### 3.1 Facts

- `LICENSE`: Apache-2.0, "Copyright 2025 Data Intelligence Lab, The University of Hong Kong" (V). The
  appendix contains non-standard wording ("Alarm or alarm" copyright header, `LICENSE:186-188`) inherited
  from upstream (V). There is **no `NOTICE` file** (V).
- `THIRD_PARTY_NOTICES.md` lists three MIT sources (CSSwitch, NousResearch/hermes-agent concepts,
  thinking-orbs vendored at `web/vendor/thinking-orbs/` with its own LICENSE) (R).
- `pyproject.toml` / `packaging/deeptutor-cli/pyproject.toml`: `license = {text = "Apache-2.0"}`, package
  name `deeptutor` (R). `web/package.json`: `"private": true`, name `opentutor-web`, no license field (R).
- Authorship: all commits reachable from HEAD are upstream commits (V: HEAD is an ancestor of, and equal
  to, `upstream/main`).
- No lock file (no `uv.lock`, `poetry.lock`, hashed requirements). Direct Python dependencies are mostly
  floors or ranges; the only exact pin is `lightrag-hku==1.5.7` (extra) (R). `web/package-lock.json`
  exists (v3, about 1,030 packages) (R).
- Docker images are built from the local checkout; no compose file pulls `ghcr.io/hkuds/deeptutor`
  (V: `compose.yaml`, `docker-compose.yml`, `docker-compose.ghcr.yml` image lines).
- Upstream automation is inert only in the working tree: copies under
  `docs/upstream-reference/{disabled-config,disabled-workflows}/` (V).

### 3.2 Matrix

Use column: S = shipped in package/image, RT = imported at runtime, O = optional extra, B = build only,
T = test only. Severity refers to the risk register (section 10).

| Component | Version / provenance | Location | Repository evidence | Official source (Ext) | Use | Conditions needing review | Conf. | Sev. / blocks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DeepTutor upstream code | v1.6.15, `a31d8262` | entire repo | `LICENSE` Apache-2.0 (HKU) | https://github.com/HKUDS/DeepTutor/blob/main/LICENSE (Apache-2.0, same copyright) | S, RT | Apache §4: keep license, notices, mark modified files; §6: no trademark grant; `CITATION.cff` and README attribution | High | P1 (notices); brand P0 (CR-04) |
| PyMuPDF (+ `pymupdf4llm`, `pymupdf_layout` shims) | 2.0 / MuPDF 1.28.5 installed; declared `>=1.26.0` | core deps; `Dockerfile.runner` pip install; ~12 production modules (`deeptutor/reading/{export,extract,inventory,page_render}.py`, `services/rag/{source_pages,source_visuals}.py`, `llamaindex/document_loader.py`, `services/research/primitives.py`, `mineru/normalization.py`, `utils/document_images.py`, `utils/pdf_text.py`) | package metadata: "Dual Licensed - GNU AFFERO GPL 3.0 or Artifex Commercial License" | https://raw.githubusercontent.com/pymupdf/PyMuPDF/main/COPYING (AGPL-3.0 text); https://pymupdf.readthedocs.io/en/latest/about.html (AGPL or commercial) | S, RT (default engine) | AGPL §13 network-use obligation vs. closed service; Artifex commercial license; the pinned major version | High | **P0** (CR-02) |
| pypdfium2 + PDFium | 5.14.0 in test venv; 5.12.1 in system env; declared `>=5.14.0,<5.15.0` | core deps (uncommitted); alternate adapter in `utils/pdf_text.py` | wheel `LICENSES/` (Apache-2.0, BSD-3-Clause, CC-BY-4.0) and `BUILD_LICENSES/` | https://github.com/pypdfium2-team/pypdfium2 (Apache-2.0 or BSD-3-Clause; PDFium BSD-style; dependency licenses must accompany binaries) | S, RT (non-default) | ship PDFium/dependency notices; environment drift below declared range | High | P1 (notices, reproducibility) |
| pyte | 0.8.2 | core dep; lazily imported `deeptutor/services/subagent/claude_models.py:153` | LGPLv3 classifier | Unverified | S, RT (optional path) | LGPL obligations for a Python dependency | Med | P3 |
| certifi, tqdm | transitive | system env | MPL-2.0 (tqdm MPL-2.0 AND MIT) | Unverified | RT | file-level MPL notice | Med | P3 |
| qrcode | 8.2 | core dep | "BSD" plus an "Other/Proprietary" classifier | Unverified | RT | metadata inconsistency | Low | P3 |
| Redis server image | `redis:7.4-alpine` | `compose.yaml:70`, `docker-compose.yml:31`, `docker-compose.ghcr.yml:46` | none in repo | https://redis.io/legal/licenses/ (7.2 and earlier BSD-3; 7.4.x RSALv2 or SSPLv1; 8.x adds AGPLv3) | S (sidecar), needed for multi-worker | RSALv2/SSPLv1 terms for a hosted commercial service | High | P1 (legal review) |
| PocketBase image | `ghcr.io/muchobien/pocketbase:latest`, `pull_policy: always` | `compose.yaml:92-94`, `docker-compose.yml:51` | none | Unverified | O | unpinned third-party community image | Med | P2 |
| Debian packages in images (LibreOffice, git, fonts-noto-cjk, fonts-liberation; runner: build-essential, fonts-wqy-zenhei, nodejs) | apt, unpinned | `Dockerfile`, `Dockerfile.runner` | none | Unverified | S (images) | MPL/LGPL/GPL notices and source offers for distributed images; SBOM | Med | P2 |
| Base images | `node:22-slim`, `python:3.11-slim` (tag, no digest); `rustup` via `curl \| sh` | `Dockerfile:23,59,64,90,104`, `Dockerfile.runner:19` | none | Unverified | B / S | reproducibility, supply chain | Med | P2 |
| npm production tree | ~1,030 packages | `web/package-lock.json` | per-package `license` fields: MIT 824, ISC 82, Apache 49, BSD 25, MPL-2.0 13, LGPL-3.0+ 10 (sharp/libvips, optional), CC0 4; jszip "MIT OR GPL-3.0+"; caniuse-lite CC-BY-4.0; **missing** license field: buffers 0.1.1, format 0.2.2, khroma 2.1.0 | Unverified | S (standalone build in wheel/image) | notices bundle, elect MIT for jszip, confirm whether sharp/libvips ships | Med | P2 |
| thinking-orbs | vendored | `web/vendor/thinking-orbs/` | MIT LICENSE + entry in `THIRD_PARTY_NOTICES.md` | Not fetched | S | keep notice | High | — |
| Provider/agent/engine icons | — | `web/public/{provider-icons,agent-icons,knowledge-engine-icons}/` | `LICENSE.lobehub` (MIT), `LICENSE.llama-brand` (CC BY-NC 4.0) with a separate nominative-use grant, `sources.json`, agent-icons README ("rights remain with their respective owners") | Not fetched | S | third-party trademarks; NC terms on the llama mark | Med | P2 |
| DeepTutor logos, banner, favicons, screenshots, roster SVGs | upstream | `web/public/{logo*.png,banner.png,favicon*}`, `assets/` | no license file for assets | — | S | upstream brand assets (trademark) | High | **P0** via CR-04 |
| Built-in skills | — | `deeptutor/skills/builtin/{docx,pdf,pptx,xlsx,skill-creator}/SKILL.md`, top-level `SKILL.md` | no license/provenance note | — | S | provenance undocumented | Low | P3 |
| Test PDFs | — | `tests/fixtures/lightrag_bridge/*.pdf`; `tests/fixtures/pdf_text/persian_mixed.pdf` (untracked, embeds Tahoma) | Phase 2.3 audit in `PDF_BACKEND_PILOT.md:671-807` | Microsoft font FAQ cited there | T | open Win32 "documents with embedded fonts" clause; **the Phase 2.3 text maps `fsType 0x0008` to "installable"; in the OpenType spec 0x0008 is the Editable-embedding bit** (`PDF_BACKEND_PILOT.md:798-800`); document metadata contains a personal name and company name | Med | P3 (+ legal note) |
| Optional extras not installed here (manim, pycairo, manimpango, matrix-nio/libolm, lightrag, graphrag, markitdown, liteparse, mineru, docling models, edge-tts, yt-dlp, ffmpeg binary) | — | `pyproject.toml` extras, runtime `DEEPTUTOR_EXTRAS` / `DEEPTUTOR_APT_PACKAGES` | none | Unverified | O | GPL/LGPL/model-weight licenses possible | Low | P2 before enabling |

### 3.3 Technical interpretation (not legal advice)

- **PyMuPDF**: AGPL-3.0 §13 addresses users interacting with a *modified* version over a network, and the
  AGPL's general conditions apply when the program or a work based on it is conveyed (e.g. wheels or
  images delivered to customers). How these apply to an unmodified PyMuPDF imported by a closed product
  that is hosted and possibly also distributed, and whether that creates an obligation to offer the
  product's source, is a question for counsel; Artifex's commercial license is the documented
  alternative. Keeping the
  `PdfTextBackend` abstraction or making a dependency "optional" does not by itself change the obligation
  while PyMuPDF is the default and is imported by reading, RAG, research and MinerU paths.
- **Apache-2.0 upstream**: obligations attach on redistribution (notices, license copy, marking modified
  files). Whether a hosted-only service "redistributes" (e.g. the browser receives a bundled frontend, or
  wheels/images are delivered to customers) is a legal question.
- **Redis 7.4**: RSALv2/SSPLv1 are not OSI licenses; using an unmodified server as an internal sidecar is
  commonly considered permissible under RSALv2, but this must be confirmed for the intended hosting model.
  Alternatives exist (Redis 7.2 BSD, Valkey) but none was evaluated here.

### 3.4 Items requiring legal review or a business decision

L-1 PyMuPDF path (commercial Artifex license, AGPL compliance, or completing a reviewed migration).
L-2 Redis 7.4 licensing for the hosting model. L-3 Apache-2.0 notice/NOTICE/modified-file marking and
whether hosting counts as distribution. L-4 Trademark: use of "DeepTutor"/HKU logos, `CITATION.cff`,
README attribution text that must remain. L-5 Third-party brand icons (incl. CC BY-NC llama mark).
L-6 npm notice bundle, jszip license election, missing license fields. L-7 Persian fixture (Tahoma
embedding level correction, Win32 clause, personal metadata). L-8 pyte LGPL, MPL transitive packages.
L-9 GDPR position for third-party processing (section 5.6).

A missing `NOTICE` file is not by itself evidence of non-compliance (upstream ships none either); it is
listed because the product will need a notices bundle once its distribution model is decided. Conversely,
a declared license is not evidence that SaaS use, redistribution, modification, fonts, models or brand
assets are cleared.

### 3.5 Release automation: HEAD versus the uncommitted containment

| Item | At `HEAD` (= upstream v1.6.15, and the last-fetched `origin/main`) | In the uncommitted worktree | Status |
| --- | --- | --- | --- |
| `.github/pull.yml` (config for the third-party "Pull" GitHub App, not an Actions workflow) | rules `base: main` ← `HKUDS:main` and `base: dev` ← `HKUDS:dev`, `mergeMethod: hardreset`, `mergeUnstable: true` (`git show HEAD:.github/pull.yml`, V) | deleted; inert copy `docs/upstream-reference/disabled-config/pull.yml.disabled` | Effective only if the App is installed on the product repository: **Blocked** (GitHub state not inspected; no fetch was made). If installed and reading the published branch, it can hard-reset `main` to upstream. |
| `docker-release.yml` | trigger `release: published`; job `if: startsWith(github.event.release.tag_name, 'v')`; `permissions: contents: read, packages: write`; logs in to `ghcr.io` with `secrets.GITHUB_TOKEN`; builds the checked-out tag and pushes `ghcr.io/hkuds/deeptutor` (`HEAD:.github/workflows/docker-release.yml:6,13-19,69-107`, V) | deleted; inert copy under `docs/upstream-reference/disabled-workflows/` | Active on the published branch. No repository-owner guard. It builds the **product repository's** tagged source (not upstream code) but targets the upstream image name; whether the push succeeds depends on GHCR namespace permissions (Unverified). |
| `pypi-release.yml` | trigger `release: published`; tag guard; `permissions: contents: read, id-token: write`; environment `pypi`; checks out the release tag; builds web assets and publishes with `pypa/gh-action-pypi-publish` to project `deeptutor` (`HEAD:.github/workflows/pypi-release.yml:16-25,60-68,179`, V) | deleted; inert copy | Active on the published branch. Trusted publishing succeeds only if PyPI trusts this repository (Unverified; unlikely without configuration). Permissions are minimal **for upstream's purpose** but point at an upstream distribution channel. |
| `tests.yml` | unchanged in worktree | triggers: `workflow_dispatch`, daily `schedule`, `push`/`pull_request` on `main`/`dev` with path filters; no `permissions:` block (default token permissions apply); installs dependencies from public indexes (e.g. `pip install "lightrag-hku==1.5.7"`, `npm ci`) (`.github/workflows/tests.yml:3-32,81,127,274-282`, V) | Runs the product's own checkout; fetches packages, not upstream application code. Default token scope depends on repository settings (Unverified). |
| `repository-hygiene.yml` | unchanged | `push`/`pull_request` on `main`/`dev`; no `permissions:` block (V) | as above |
| Runtime update path | upstream feed and pip target present | `product_self_update_allowed()` returns `False`; launcher, worker and API refuse (`services/app_update.py:65-74`, V); 11 containment tests fail (CR-31) | Verified by reading; test evidence red |

Reproducible release from the current state: **not possible.** The reviewed source exists only as
uncommitted changes (no commit, tag or branch identifies it), Python dependencies are unlocked, and no
product release workflow exists. Any build from `HEAD` or the last-fetched `origin/main` would be upstream
v1.6.15 without the Phase 1.4–3.14 work. Nothing in this section was modified.

---

## 4. Authentication, authorization and material ownership

### 4.1 Status overview

| Capability | Status | Evidence |
| --- | --- | --- |
| User identity and authentication | **Implemented, off by default** | `DEFAULT_AUTH_SETTINGS["enabled"] = False` (`deeptutor/services/config/runtime_settings.py:104-106`, V); HS256 JWT via python-jose, bcrypt hashes (`deeptutor/services/auth.py:81-97,260-345`, V); cookie `dt_token` or Bearer (R) |
| Behaviour with auth disabled | **Fail-open as admin** | `require_admin` returns a local admin payload when `not AUTH_ENABLED` (`deeptutor/api/routers/auth.py:592-593`, V); `authenticate()` returns an admin payload (`services/auth.py:419-423`, V); `require_auth` installs `local_admin_user()` (`routers/auth.py:447-450`, R) |
| Authorization at API boundaries | **Partially implemented (per router)** | most routers mount `Depends(require_learning_surface)` (`api/main.py:600-788`, R); routers without a router-level dependency authenticate in-handler (`outputs`, `workspace.files_router`, `plugins`, `marginnote4`, all WebSocket routers) or are public (`auth`, `/`, `/health/*`, `GET /api/settings/ui`) (R) |
| Roles / admin separation | **Partial** | roles `admin`, `user`; admin decided by the JWT `role` claim only (`routers/auth.py:595-599`, V); first account becomes admin, env/`auth.json` user merged as `env-admin` (R) |
| Session revocation | **Missing** | `decode_token` does not re-read the user store for role, existence or `disabled` (only device tokens are re-validated) (`services/auth.py:311-345`, V); password login ignores `disabled` (`services/auth.py:425-443`, V); default token lifetime 24 h (R) |
| User isolation | **Implemented by filesystem scope** | admins: `data/`; users: `data/users/<uid>` (`multi_user/paths.py:89-106`, R); reading store root resolved per request (`reading/store.py:164-191`, V); session DB per user (`services/session/sqlite_store.py:4692-4697`, R) |
| Ownership of uploaded materials | **Implicit (location), no owner column** | reading catalog tables have no owner column (R); ownership = resolvable under caller's root |
| Explicit sharing | **Implemented for KBs, books, guardians, learner assignments** | KB grants re-read per request (`multi_user/knowledge_access.py:113-195`, R); books (`multi_user/book_access.py:84-116`, R); guardians (`multi_user/guardians.py:203-222`, R); learner reading assignment copies admin material into the learner root (`api/routers/multi_user.py:247-276`, R) |
| Admin data separation | **Missing** | every admin-role account shares the `data/` workspace (R) |
| Deletion / revocation | **Partial** | material delete staged (`reading/store.py:1167-1200`, R); user delete removes the `users.json` record, guardian links and avatar only (`multi_user/identity.py:367-386`, `api/routers/auth.py:1828-1847`, V); user data directory remains (Inferred) |
| Legacy records without ownership | **Implicit** | ownership follows the directory; tokens without `uid` fall back to a username lookup (`services/auth.py:322-325`, V) |
| Login brute-force protection | **Missing by default** | no lockout or rate limit in `routers/auth.py` login path (V: only handoff routes return 429); `security_guard` off by default (`runtime_settings.py:79-80`, R) |

### 4.2 Route and data-flow inventory (private material)

Identity always comes from `require_auth` / `ws_require_auth` (ContextVar). **No route compares a resource
owner with the caller**; access means "resolvable under the caller's scope", plus the learner allowlist
(`assert_learning_material`, `multi_user/learning_access.py:82-95`, V), which is a learner-assignment
policy and is a no-op for accounts without a learning policy.

| Operation | Route (handler) | Resource id | Check on the resource | Missing / denied | Bypass notes |
| --- | --- | --- | --- | --- | --- |
| Reading upload | `POST /api/reading/materials` (`reading.py:1038-1117`, V) | content hash | `assert_learning_material(upload=True)`; streamed 200 MiB cap | 400/413/403 | extraction runs synchronously on the event loop (`reading.py:1091`, V) |
| Reading list/get/units/transcript | `reading.py:1025,1120,1250,1209` (V) | `material_id` | caller root + allowlist | 404/403 | — |
| Raw / render | `reading.py:1298-1338` (V) | `material_id` | caller root + allowlist + Phase 3.13 PDF verifier for `pdf` mode | 404/400/403 | no `X-Content-Type-Options` on this response (V) |
| Revisions, revision units, media list, media file | `reading.py:1266,1276,1370,1380` (V) | `material_id`, name | **caller root only, no allowlist** | 404 | a learner keeps reading a revoked assignment's copy through these routes (R + Inferred) |
| EPUB pairings list/delete | `reading.py:1141,1165` (V) | pairing id | caller root only | 404 | no allowlist (V) |
| Export | `reading.py:1522` (V) | `material_id` | caller root + allowlist + PDF verifier | 404/403/400 | — |
| Delete | `reading.py:1178-1206` (V) | `material_id` | `assert_learning_material_mutation` | 404/403 | — |
| KB upload | `knowledge.py:3398` (R) | KB name | `_writable_kb` → `assert_writable` | 403/404 | files stream directly into `raw/` (R) |
| KB raw / preview / source page / visual | `knowledge.py:3084,3188,3210,3227,3272` (R) | KB + path | `resolve_kb` + traversal and symlink checks (`services/rag/source_visuals.py:42-55`, R) | 404/403/422 | — |
| KB task log stream | `GET /api/knowledge-bases/tasks/{task_id}/stream` (`knowledge.py:3384-3393`, V) | `task_id` | authenticated only; **global stream manager, no owner check** (V) | — | any authenticated user who obtains a task id can read its log; ids contain the KB name, a timestamp and 8 hex chars (`knowledge.py:260-263`, V) |
| KB progress WebSocket | `/ws/knowledge-bases/{kb}/progress` (`knowledge.py:4435`, R) | KB name | `ws_require_auth`; broadcaster keyed by bare KB name process-wide (R) | — | Inferred: progress for same-named KBs of different users is shared |
| RAG / chat | WS `/ws` (`unified_ws.py`, R) | session, turn, KB refs | per-user session DB; `resolve_for_rag` → `resolve_kb` (R) | no events | WebSocket has no Origin check (R) |
| File preview | `api/routers/file_preview.py:186,194` (R) | local URL | re-dispatches to attachment/output/workspace/KB resolvers | 400/404/403 | — |
| Attachments | `GET /files/attachments/{sid}/{aid}/{fn}` (`attachments.py:40`, R) | session id | traversal-safe join under per-user root; **no session-ownership check** | 404 | if `chat_attachment_dir` is configured, all users share one root keyed only by session id (`services/storage/attachment_store.py:299-301`, R) |
| Outputs | `/files/outputs/{path}` (`outputs.py:75`, R) | relative path | confined to `<root>/user` + suffix allowlist; fails closed without a user (R) | 404 | — |
| File library | `/files/library/{file_id}/download` (`file_library.py:106`, R) | `file_id` | per-user DB | 404 | — |
| KB health | `GET /api/knowledge-bases/health` (`knowledge.py:1384-1410`, V) | — | authenticated | — | returns absolute `config_file` / `base_dir` and, on error, `traceback.format_exc()` (V) |

No test was found for cross-user access to the reading raw/media/revision routes, the attachment
session-id boundary, or the KB task-stream/progress channels (R).

### 4.3 Identity-provider boundary (decision required)

The product decision on an identity provider is unresolved. The integration boundary that exists today is
`require_auth` / `ws_require_auth` → `user_from_token_payload` → `multi_user.context` ContextVar →
`scope_for_user`. A future provider (OIDC or other) must supply at minimum: a stable subject id mapped to
the existing `uid`, a role claim **re-validated server-side per request or on a short TTL**, an account
state (`disabled`), and logout/revocation. PocketBase mode exists as an optional alternative
(`services/auth.py:299-309`, R) and is not evaluated here.

### 4.4 Authentication control flow (V unless marked)

1. **Setting.** `auth.json` → `DEFAULT_AUTH_SETTINGS = {"enabled": False, ...}`
   (`services/config/runtime_settings.py:104-106`). Process overrides `AUTH_ENABLED` or
   `NEXT_PUBLIC_AUTH_ENABLED` replace it (`RuntimeSettings._apply_auth_process_overrides`,
   `runtime_settings.py:952-958`).
2. **Snapshot at import.** `deeptutor/services/auth.py:40-61` reads the settings once into module
   constants `AUTH_ENABLED`, `POCKETBASE_ENABLED`, `AUTH_SECRET` (secret created on first use when enabled).
   Changing the setting requires a restart (Partially verified: read, not exercised).
3. **HTTP dependency.** `require_auth` (`api/routers/auth.py:420-472`): when `not AUTH_ENABLED` it installs
   `None` → `user_from_token_payload(None)` → `local_admin_user()` (`multi_user/context.py:30-32`) and returns
   without checking anything (`auth.py:447-450`). Otherwise it decodes the cookie/Bearer JWT.
   `require_learning_surface` builds on it and is attached as `_auth = [Depends(require_learning_surface)]`
   to most routers (`api/main.py:593-600` onward). `require_admin` returns a synthetic admin when auth is off
   (`auth.py:592-593`).
4. **WebSocket.** `ws_require_auth` (`auth.py:541-575`) reads `?token=` or the cookie; no `Origin` check
   (V: no origin handling in `unified_ws.py` or `ws_require_auth`).
5. **Default identity.** `get_current_user()` returns `local_admin_user()` whenever no user is set in the
   ContextVar (`multi_user/context.py:22-23`). Any code path that runs without a request user (CLI, cron,
   threads started without copying context) therefore runs as the local admin. HTTP callers do not reset the
   ContextVar (`auth.py:399-419` docstring), so FastAPI `BackgroundTasks` keep the caller's identity
   (Partially verified: read, not exercised). Path resolution itself does not silently fall back
   (`services/path_service.py:516-521`).
6. **Cookies and CSRF.** `cookie_secure` false (default) → `SameSite=Lax`; true → `SameSite=None`
   (`auth.py:32-37`). No CSRF token or Origin/Referer validation was found under `deeptutor/api` (V, grep).
   Whether a cross-site request can change state with `SameSite=None` cookies (e.g. JSON content-type
   enforcement, WebSocket hijacking) was **not tested** (Unverified; CR-33).

Consequences:

| Question | Answer | Status |
| --- | --- | --- |
| Can sensitive endpoints be reached without authentication? | With the default (auth off): **yes, every endpoint, as admin**. With auth on: only the public set (`/api/auth/*` login/logout/status, `/register` while no user exists, `/`, `/health/*`, `GET /api/settings/ui`, MarginNote device-token routes) (R for the list; V for the mechanism) | Verified (default) / Partially verified (auth on) |
| Is there an enforced production authentication boundary? | **No.** Nothing refuses to start or warns fatally when auth is off on a non-loopback bind; `run_server.py:82` binds `0.0.0.0` | Verified |
| Is authorization checked on the resource itself? | No owner comparison anywhere; access = resolvable under the caller's scope, plus learner allowlists and KB/book grants | Partially verified |
| Admin permissions and token revalidation | admin = JWT claim; no per-request revalidation; `disabled` unenforced | Verified |
| Multi-user isolation | per-user directories for the main stores; shared admin workspace; global KB task stream; KB progress keyed by bare name | Partially verified (task stream Verified; progress WS Unverified) |
| Can background tasks expose one user's data to another? | No path found for HTTP background tasks (identity is retained). Global channels (KB task log stream, KB progress WS) can; any context-less execution runs as admin | Partially verified |

### 4.5 Resource ownership and multi-user isolation: status

| Resource | Isolation mechanism | Ownership check on the resource | Status |
| --- | --- | --- | --- |
| Reading materials (store, catalog, raw/render/export) | per-user root (`ReadingStore.root`, `reading/store.py:164-191`) | none; learner allowlist on most routes, missing on 6 (`reading.py:1141,1165,1266,1276,1370,1380`) | Verified (routes), Partially verified (root resolution per scope) |
| Knowledge bases | per-user base dir; admin KBs via grants (`multi_user/knowledge_access.py:113-195`) | grant re-read per request | Partially verified |
| KB task logs / progress | process-global (`knowledge.py:3384-3393`; progress broadcaster) | none | Verified (task stream) / Unverified (progress leakage) |
| Chat sessions / turns | per-user `chat_history.db` | session lookup within the user's DB | Partially verified |
| Attachments | per-user root; global when `chat_attachment_dir` is set | session id only | Partially verified |
| Outputs, workspace items, file library | per-user roots / derived ids | path confinement, id re-derivation | Partially verified |
| Admin accounts | one shared `data/` workspace | none between admins | Partially verified; owner decision D-7 |
| Deleted users | record removed; data directory kept; tokens valid until expiry | — | Verified |
| Production readiness of ownership isolation | not demonstrated: no owner columns and no cross-user tests for the gaps above | — | **Not production-ready** |

---

## 5. File-processing security, code-execution isolation (5.4) and stored-material integrity

### 5.1 Phases 3.8–3.14 safeguards (V by tests in section 9)

| Area | Status | Evidence |
| --- | --- | --- |
| PDF input validation at the shared boundary | Implemented, tested | `tests/utils/test_pdf_text_input_validation.py` and siblings (1390 passed) |
| Malformed / encrypted / non-PDF inputs | Implemented, tested | engine verdict (`is_pdf`), encrypted classification; Phase 3.11–3.13 |
| Explicit page selection, terminal errors, no partial results | Implemented, tested | `test_pdf_text_page_selection.py`, `test_pdf_text_failure_contract.py` |
| Render-mode invariant (`verify_pdf_original`) at ingest_units, duplicate upload, no-annotation export, `/raw` and `/render` | Implemented, tested | `deeptutor/reading/extract.py`; `reading.py:1323-1332` (V); `test_pdf_render_mode_invariant.py` |
| Multi-format routes never reach the PDF handler | Implemented, tested | Phase 3.13 section 5 |
| Read-only inventory | Implemented, **fixture-tested only** | `deeptutor/reading/inventory.py`, `scripts/reading_inventory.py`; `test_store_inventory.py` |
| Real stored-material inventory | **Not run; unresolved** | no explicit or documented store root available (the documented `data/user/workspace/reading` was absent in Phases 3.13/3.14). Not attempted in this phase. |

### 5.2 Limits and resource controls

| Control | Status | Evidence |
| --- | --- | --- |
| Upload size | 200 MiB streaming cap for reading and KB uploads | `utils/document_validator.py:17` (V), `reading.py:1068-1080` (V), `knowledge.py:491-507` (R) |
| Zip archives (KB) | entries ≤ 1000, total/entry ≤ 200 MiB, compression ratio ≤ 200, path containment | `utils/archive_extractor.py:44-47,58-137` (V). Limits use declared header sizes; whether actual decompressed bytes are also counted was not verified. |
| DOCX import (co-writer) | per-member and ratio limits | `co_writer/docx_converter.py:154-175` (V) |
| Images extracted from documents | per-document byte budget | `utils/document_images.py:47` (V) |
| Global request body limit | **Missing** (no middleware found) | R |
| PDF page-count / processing-time limit in the reading engine | **Missing** | `_extract_pdf` iterates the whole document (`reading/extract.py:175-190`, V); no timeout around `store.ingest` |
| Event-loop isolation of reading ingest | **Missing** | `upload_material` is `async def` and calls `store.ingest(...)` directly (`reading.py:1091`, V); a large PDF/EPUB extraction blocks the server's event loop for every user (Inferred, not load-tested). KB upload saving is moved off the loop and tested (`tests/api/test_upload_off_event_loop.py`, V). |
| Parser subprocess timeouts | MinerU local 600 s idle / 7200 s total; cloud 300 s; office conversion 45 s | R |
| Decompression-bomb guard for images (`PIL.Image.MAX_IMAGE_PIXELS`) | Not found in `deeptutor/` | V (grep) — Pillow's default warning threshold applies; not tested |

### 5.3 Paths, symlinks and temp files

- Reading uploads go to `tempfile.mkdtemp(prefix="dt-reading-")` with `Path(filename).name` and are removed
  in `finally` (`reading.py:1065-1117`, V). Stored names pass `_safe_filename` (`reading/store.py:344`, V).
- KB raw/source routes reject traversal and symlinks (R). Inventory never follows links (Phase 3.14, V by tests).
- Staging/backup/deleting directories left by a hard crash are not reconciled at startup (R; section 6).

### 5.4 Subprocess and code-execution isolation

**What the setting controls (V).** `sandbox_allow_subprocess` (default `True`, `runtime_settings.py:40`;
coerced at `:1385-1386`) is exported as `DEEPTUTOR_SANDBOX_ALLOW_SUBPROCESS` (`runtime_settings.py:784`)
and read by `SandboxSettings.from_env` (`services/sandbox/config.py:50-62`). It is consumed in two places:
`build_backend` (`config.py:66-85`) selects `RestrictedSubprocessBackend` when no runner URL is set and
no `bwrap` exists (Windows, macOS, most containers), and `SandboxService._try_subprocess_fallback`
(`services/sandbox/service.py:70-97`) replaces a failing `BwrapBackend` with it. `RestrictedSubprocessBackend`
is "Plain subprocess with a scrubbed env and confined cwd (no OS isolation)", `IsolationLevel.APPLICATION`
(`services/sandbox/backends.py:286-315`).

**What runs through it (V).** The `exec` tool (`deeptutor/tools/exec_tool.py`) executes shell scripts or
Python/C/C++ source authored by the model. The model's input includes user prompts and retrieved document
or web content, so the commands are input-derived. A regex deny-list (`exec_tool.py:16-27`: `rm -rf`,
`format`, `shutdown`, `useradd` …) is the only content filter; timeouts default to 30 s, max 300 s
(`exec_tool.py:29-30`). Office-document skills use the same tool.

**Who gets it (V, `agents/loop/pipeline.py:720-751`, `_exec_allowed`).**

| Effective isolation | Offered to | Notes |
| --- | --- | --- |
| SYSTEM (runner sidecar or working bwrap) | everyone unless the per-user grant disables it | intended multi-user posture |
| APPLICATION (host subprocess) | admins; **partner (IM) turns** regardless of role ("exec follows the owner's authority", gated by the partner's built-in tool whitelist); **and any turn where the user lookup raises** (`return True`) | `get_current_user()` never raises and defaults to the local admin (section 4.4), so a turn without a user context counts as admin |
| none | nobody | — |

The second backstop in `SandboxService.run` (`service.py:116-122`) **continues on an exception** in the
per-user policy check (fails open; V).

**Default installations (V from config, not executed).**

| Deployment | Backend chosen | Who can run host commands |
| --- | --- | --- |
| `deeptutor start` / `run_server.py` on Windows or macOS | `RestrictedSubprocessBackend` (APPLICATION) | admins; with auth off (default) **every caller** |
| Linux host with `bwrap` | `BwrapBackend` (SYSTEM); falls back to host subprocess if bwrap cannot create namespaces | everyone (SYSTEM) / admins (fallback) |
| `docker-compose.yml` | runner sidecar via `DEEPTUTOR_SANDBOX_RUNNER_URL=http://sandbox-runner:8900` (`docker-compose.yml:101-107`), read-only rootfs, `cap_drop: ALL`, `mem_limit`, `pids_limit` (R) | everyone, inside the sidecar |
| `compose.yaml` | **no sidecar by design** (`compose.yaml:38-42`); bwrap if present in the image, else host subprocess inside the app container | admins (inside the app container, which holds all user data) |

**Assessment.** The setting is not merely permissive: a reachable path exists from a chat turn to a host
subprocess in the default local installation (auth off → caller is admin → APPLICATION exec offered →
`RestrictedSubprocessBackend.exec`). Prerequisites: a configured LLM that chooses to call `exec`, and an
enabled exec tool for the turn. In a multi-user deployment with auth on and no sidecar, the exposure is
narrowed to admins and partner turns, but in-container execution shares the filesystem holding every
user's data. **No live execution test was performed** (a safe test would need a disposable environment
and a deterministic tool-calling stub); arbitrary-code-execution by an unauthenticated or non-admin
remote user is therefore **Unverified** and stated only with the prerequisites above.

**Application vs. operator responsibilities.** The application decides which backend is selected and who
may use it; the operator decides whether a runner sidecar exists, whether bwrap works, container
privileges, and network egress. A production installation must explicitly: set
`sandbox_allow_subprocess=false`, provide `DEEPTUTOR_SANDBOX_RUNNER_URL` (or verified bwrap), keep auth
on, and decide partner exec policy. None of this is enforced at startup today (CR-03, CR-32).

**Other subprocess sites** (launcher, MinerU, docling worker, office preview via LibreOffice, math
animator/ffmpeg, CLI-app installer, skill hub, plugin runtime, voice adapters) were enumerated by grep (V)
but not individually audited (Unverified). Runtime installs: the container entrypoint can
`pip install $DEEPTUTOR_EXTRAS` and `apt-get install $DEEPTUTOR_APT_PACKAGES` at every start
(`Dockerfile:449-470`, R).

### 5.5 Unsafe content and error propagation

- Raw/render responses are served `inline` with the recorded MIME; text originals are not retained
  (`reading/store.py:341-345`, V), so stored HTML is not served from `/raw` by the ingest path. No
  `nosniff` header on `/raw` (V); snapshot assets do set it (`reading.py:1363-1366`, V).
- API errors: a catch-all returns `"{ExceptionType}: {message}"` to clients (`api/main.py:418-446`, V);
  about 264 handler sites put `str(exc)` in `detail` (R count).

### 5.6 External network access and data egress

User content leaves the deployment whenever the configured LLM/embedding/vision providers are called
(chat, RAG, captions), and when optional services are enabled: MinerU cloud (`MINERU_MODE_CLOUD`,
`runtime_settings.py:151,189-193`, V), PageIndex cloud KBs (`runtime_settings.py:292-300`, V), web search.
The default document-parsing engine is `text_only` (`runtime_settings.py:186`, V). A GDPR position (DPAs,
sub-processor list, region, retention) is a business/legal decision (L-9) and is not addressed by code.

### 5.7 Not verified

Live security tests (fuzzing, load, decompression bombs against the running server, SSRF in URL import /
web crawl, malicious EPUB/PPTX/DOCX) were **not** performed.

---

## 6. Database and persistence readiness

| Question | Finding | Evidence |
| --- | --- | --- |
| Databases in use | stdlib `sqlite3` only, about 13 files (reading `_catalog.sqlite3`, `chat_history.db`, `mastery.sqlite3`, `session_handoff.sqlite3`, `usage.sqlite3`, `jobs.sqlite3`, `workspaces.sqlite3`, `workspace-activity.sqlite3`, `web-source-sync.sqlite`, `tasks.sqlite`, `library.db`, partner `status.sqlite3`, MarginNote) + JSON | R (module list in the delegated report) |
| Accounts | JSON file `data/system/auth/users.json`, atomic replace, `threading.Lock` | `multi_user/identity.py:35-38,103,367-386` (V for path and delete) |
| PostgreSQL / ORM / migrations framework | **None** (no psycopg/asyncpg/SQLAlchemy/Alembic); `aiosqlite` declared but unused | R |
| Schema management | per-store `CREATE TABLE IF NOT EXISTS` + ad-hoc `_migrate_*`; reading catalog has its own `reading_schema` version; only the file library uses `user_version` | R |
| Pragmas | inconsistent: WAL + 30 s busy timeout in several stores; reading catalog without WAL; workspace activity `timeout=0` | R |
| Multi-process safety | locks are in-process (`threading.Lock/RLock`) for users, reading materials, KB config | R; Inferred: unsafe with `backend_workers > 1` (Redis is required for turn coordination only) |
| Bytes vs metadata consistency | reading `ingest` (staging + two `os.replace`) and catalog registration are separate steps (`reading.py:1091-1110`, V); crash windows can leave a content directory without a catalog row, a material only under `.backup`, or a `.deleting` directory (R/Inferred); no startup reconciliation (R) | — |
| Ownership constraints | none at the data level (filesystem scope only) | section 4 |
| Backups / restore | **No procedure or script**; compose comments call `./data` "one tree to back up" (R); workspace export uses SQLite `backup()` (R) | — |
| Restart / failure | KB indexing runs are marked `interrupted` when the owning PID is gone (R; `docs/INDEXING_RECOVERY.md`) | — |
| Test-created defaults | `tests/conftest.py` has no autouse fixture redirecting the data root; it guards only secret/CLI trees and restores env (`tests/conftest.py:28-71,285-296`, V) | Inferred: tests can create default settings/databases under the real runtime home |

**Minimum prerequisites before a PostgreSQL migration** (design only; nothing created):

1. A real, explicit-root read-only inventory of each production store (reading via
   `scripts/reading_inventory.py`; equivalent checks for KBs and sessions) to know what data exists.
2. An explicit ownership model: `owner_id` (and tenant/workspace id) on every material, KB, session,
   notebook and file record, replacing location-implied ownership; a decision on whether admins keep a
   shared workspace.
3. A repository/service boundary for each store (today routers call `ReadingStore`/catalog directly) so
   SQL is not spread across routers.
4. A migration framework and versioned schemas, and a policy for file bytes (object storage vs. disk)
   with a two-phase write or reconciliation job.
5. Backup/restore and erasure procedures defined against the new model.

A successful database connection is not evidence of readiness; none of the above exists yet.

Status summary: SQLite/JSON persistence model — **Partially verified** (store list and pragmas R; account
store and ingest/catalog split V). PostgreSQL readiness — **Verified absent** (no driver, ORM or migration
tooling; R grep, consistent with V reading of the stores touched here). Backup/restore — **Verified
absent** as product feature (R). Crash consistency — **Unverified** (no fault-injection run). Real data
consistency — **Blocked** (no authorized store root, D-5).

---

## 7. Deployment and runtime readiness

| Control | Finding | Evidence | Status |
| --- | --- | --- | --- |
| Source-built images vs. upstream | built from the local checkout; upstream image explicitly forbidden | compose files (V) | Verified |
| Reproducible reviewed source | not possible today: product changes are uncommitted; no lock files | section 2.1, 3.1 (V) | Verified gap |
| Image/package pinning | tags only, no digests; `pocketbase:latest` with `pull_policy: always`; `curl \| sh` rustup; Python deps floors | `Dockerfile:23-104`, `compose.yaml:92-94` (V) | Verified gap |
| Startup defaults | auth off; `cookie_secure` false; backend and frontend bind `0.0.0.0`; ports 8001/3782 | `runtime_settings.py:26-28,104-110` (V/R), `api/run_server.py:80-91` (V) | Verified |
| Network exposure | `compose.yaml` publishes on `127.0.0.1` only; `docker-compose.yml` and `docker-compose.ghcr.yml` publish 8001/3782 (and PocketBase 8090) on all interfaces | `compose.yaml:103,168-169`; `docker-compose.yml:55,85-86`; `docker-compose.ghcr.yml:72-73` (V) | Verified |
| CORS | auth off → `allow_origin_regex=r"https?://.*"` with `allow_credentials=True`; auth on → explicit origins | `api/main.py:92-100,511-518` (V) | Verified |
| TLS / reverse proxy | no TLS in-app; operator must terminate TLS; `--no-proxy-headers` | `CONTAINERIZATION.md:245-247`, `run_server.py:91` (R) | Operator responsibility |
| Secrets | settings JSON is the source of truth; provider API keys stored in plain JSON (masked only in API responses); no encryption at rest; secret files 0600 | R | Partially verified |
| Health/readiness | `/health/live` static; `/health/ready` checks app state and coordinator only (no DB/disk) | `api/main.py:812-827` (V) | Verified |
| Workers | leader-elected supervisor for partners/cron/sync; FastAPI `BackgroundTasks` for captions/transcription; in Docker supervisord as root drops app processes to UID 1000 | R | Partially verified |
| Logging | JSONL + console; no global redaction filter; access log for non-200 only | `deeptutor/logging/` (R) | Partially verified |
| Resource limits | none for the main service (commented out in `compose.yaml:222-226`); runner sidecar limited | R | Partially verified |
| Migrations / startup order | lifespan runs legacy chat/workspace migrations and assessment reconciliation; no ordering for an external DB | `api/main.py:136-163` (R) | Partially verified |
| Product-controlled updates | `product_self_update_allowed()` returns `False` unconditionally (`services/app_update.py:65-74`, V); version check needs `version_check_enabled` and `DEEPTUTOR_ALLOW_UPSTREAM_UPDATES` and still targets upstream GitHub (R); About page offers upstream "stable, published DeepTutor releases" (R) | Verified lock; doc mismatch: `docs/upstream-reference/README.md:20-24` still says the env var re-enables PyPI self-update (V) |
| Upstream workflow isolation | deleted/inert in the worktree only; `origin/main` (last fetch) still has `pull.yml` hard-reset + publishing workflows; Pull GitHub App installation must be checked in GitHub | V | **Not effective until committed and pushed** |
| Backups / recovery | no product procedure | section 6 | Operator + product gap |

Application guarantees vs. operator duties: TLS termination, host firewalling, Redis/PocketBase hardening,
backups and secret storage are operator responsibilities today, but the application provides no
fail-closed production mode to make a wrong configuration visible.

---

## 8. Branding and localization readiness

### 8.1 Product identity (V for the cited lines, R for counts)

- Page metadata: `title: "DeepTutor"` (`web/app/layout.tsx:27`, V); upstream favicons/logos
  (`web/public/logo*.png`, `banner.png`, favicons) used in `AppShell.tsx`, `SidebarShell.tsx`,
  `SessionLoadingView.tsx` (R).
- API title `"DeepTutor API"` (`deeptutor/api/main.py:406`, V) and root message "Welcome to DeepTutor API" (R).
- About page links to `https://github.com/HKUDS/DeepTutor` and `https://docs.deeptutor.info` and describes
  upstream releases (`web/features/settings/sections/AboutSettingsSection.tsx:281,398,404`, R).
- About 72–89 "DeepTutor" strings per locale file and about 175 in TSX (R). Package/CLI name `deeptutor`.
- **No central brand configuration** (no product-name constant or env variable) (R).
- Attribution that must be considered before removal: `LICENSE`, `THIRD_PARTY_NOTICES.md`, vendored
  notices, `CITATION.cff`, LightRAG/HKUDS credit for a third-party engine (`KnowledgeEngineIcon.tsx:7`, R).
  Nothing was removed.

### 8.2 Locales

| Requirement | Finding | Evidence |
| --- | --- | --- |
| `en` | present (5,522 keys) | R |
| `de-AT` | `de` present with full key coverage (≈239 values identical to English, likely partly brand/technical); `normalizeLanguage()` maps `de-*` to `de`; no Austrian variant | `web/i18n/languages.ts:2-14` (V), R |
| `fa-IR` | **absent** in the UI; unknown codes fall back to `en` | `web/i18n/languages.ts:2-8` (V) |
| RTL | **absent**: no `dir` attribute, no RTL plugin, ~327 physical vs ~3 logical spacing classes; `<html lang="en">` server-side, updated client-side | `web/app/layout.tsx:45` (V), R |
| UI language vs. answer language | **separate settings implemented** (`SettingsOverview.tsx`, `RESPONSE_LANGUAGE_OPTIONS` in `SettingsStore.tsx:104-120`) | R |
| Answer languages | 15 codes incl. `de` and `ar`; **no `fa`**; other values rejected | `deeptutor/core/response_languages.py:3-19` (V) |
| Backend messages | English-only (e.g. `ReadingError` texts); capability prompts `en`/`zh` only | R |
| Error UX | raw backend `detail` / `err.message` shown in KB components | `web/components/knowledge/*` (R) |
| Development-only UI | none found | R |

Strings existing in a locale file do not establish that a screen is localized; no screen-level
localization test was run.

> **Superseded by Phase 4.8 / 4.8.1** for the `fa-IR`, `de-AT`, RTL and `fa` answer-language
> rows above: those locales now ship, `dir` is set on `<html>` before first paint, logical
> utilities replaced the physical ones in the four localized workspaces, and `fa` is an accepted
> answer language. The remaining rows (raw backend error `detail` in KB components, English-only
> capability prompts) are still accurate. Current measured state:
> `PRODUCT_IDENTITY_AND_LOCALIZATION.md`.

Status summary: upstream identity in UI/API — **Verified** (page title, API title, locale list V; counts
R). No brand configuration — **Partially verified** (R search). `fa-IR` absent and no RTL — **Verified**
for the language list and `<html lang>`; RTL CSS counts R. UI/answer language separation — **Partially
verified** (R). `de-AT` treatment — **Verified** mapping to `de`; whether `de` copy suits Austrian usage —
**Blocked** (business decision D-6). Final brand — **Blocked** (D-4).

---

## 9. Test evidence

### 9.1 Environment and method

Interpreter: the existing isolated venv from Phase 3.11 (outside the repository; Python 3.12.0,
PyMuPDF 2.0 / MuPDF 1.28.5, pypdfium2 5.14.0, pytest 9.1.1). Nothing was installed. Groups ran strictly
sequentially in one background shell, each as:

```
PYTHONDONTWRITEBYTECODE=1 <venv>\Scripts\python.exe -m pytest -p no:cacheprovider -q -rfEsx <files>
```

The repository's pytest configuration passes `--disable-warnings` (warning counts only).

### 9.2 Results

All groups finished; none timed out (per-group limit 1800 s). Counts are taken from pytest's final line.

| Group | Files (exact arguments) | Exit | Passed | Failed | Skipped | xfailed | Warnings | Time |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| g1 inventory + invariant | `tests/reading/test_store_inventory.py tests/reading/test_pdf_render_mode_invariant.py` | 0 | 133 | 0 | 0 | 0 | 0 | 26 s |
| g2 reading store/export/API | `tests/reading tests/api/routers/test_reading_progress.py tests/multi_user/test_learning_reading_turns.py` | 1 | 616 | 2 | 1 (`uvloop` not installed) | 0 | 1 | 87 s |
| g3 shared PDF boundary, direct readers, extractor, RAG readers | `tests/utils/test_pdf_text_{backends,failure_contract,fidelity,geometry,input_validation,order,page_selection}.py tests/utils/test_pdf_sorted_text_contract.py tests/services/test_direct_pdf_readers_input_contract.py tests/services/research/test_read_pdf_input_validation.py tests/services/research/test_read_pdf_shared_boundary.py tests/utils/test_document_extractor.py tests/services/rag/test_sorted_readers_io_and_failure_contract.py tests/services/rag/test_sorted_readers_shared_boundary.py tests/services/rag/test_llamaindex_pdf_failure_dispatch.py` | 0 | 1390 | 0 | 0 | 1 (documented Phase 3.0 geometry finding) | 0 | 143 s |
| g4 authorization / isolation | `tests/multi_user tests/api/test_auth_contextvar.py tests/api/test_auth_logout_cookie.py tests/api/test_book_permission_api.py tests/api/test_book_shared_access.py tests/api/routers/test_learning_records_access.py tests/api/test_mcp_settings_auth.py tests/api/test_security_guard.py tests/api/test_cors_settings.py tests/api/test_file_preview.py tests/api/test_knowledge_upload_guards.py tests/api/test_knowledge_zip_upload.py tests/api/test_output_files.py tests/api/test_upload_off_event_loop.py tests/api/test_main_exception_handler.py` | 1 | 466 | 2 | 23 (all `fastapi-guard` optional extra) | 0 | 5 | 400 s |
| g5 persistence / turn durability | `tests/core/test_turn_event_store.py tests/app/test_turn_application_service.py tests/app/test_waiting_turn_recovery.py tests/app/test_multiworker_turn_application.py tests/api/test_sessions_permanent_delete.py tests/api/test_knowledge_router.py` | 1 | 152 | 4 | 0 | 0 | 0 | 81 s |
| g6 release / update containment / settings | `tests/test_fork_release_containment.py tests/test_release_workflow_guards.py tests/test_packaging_metadata.py tests/api/test_system_router.py tests/runtime/test_update_worker.py tests/services/test_app_update.py tests/runtime/test_launcher.py tests/services/config/test_runtime_settings.py` | 1 | 188 | 14 | 1 (POSIX-only lifecycle test) | 0 | 0 | 18 s |
| iso-1 (re-run alone) | `tests/app/test_waiting_turn_recovery.py` | 1 | 3 | 1 | 0 | 0 | 0 | 10 s |
| iso-2 (re-run alone) | `tests/app/test_multiworker_turn_application.py` | 1 | 0 | 3 | 0 | 0 | 0 | 10 s |

Comparison runs used a `git archive HEAD` export of `deeptutor/`, `deeptutor_cli/`, `tests/` and
`pyproject.toml` placed in the session scratchpad (outside the repository), with the same venv:

| Comparison (pristine HEAD export) | Result | Use |
| --- | --- | --- |
| g6 files | 41 failed, 120 passed, 1 skipped. **The export omitted `.github/`, `requirements/` and `packaging/`, so the release-guard and packaging-metadata failures there are artifacts of the partial export and are not used as evidence.** The three launcher "terminate/kill" failures are relevant (they read no omitted files). | launcher terminate tests fail on HEAD too |
| `tests/app/test_waiting_turn_recovery.py tests/app/test_multiworker_turn_application.py tests/multi_user/test_kb_move.py` | 6 failed, 15 passed | the same 6 tests fail on HEAD |

Not run in this phase: the full suite, learning/mastery groups, frontend tests (`web/`, Vitest/Playwright),
linters, `scripts/check_*.py` hygiene scripts, and any live server, Docker or load test.

Recovery in the continuation pass: G4, G5 and G6 had **completed** in the original background run (the
group summary ends with `DONE`; each log ends with pytest's final line and the recorded exit code). No
group was stopped, timed out or incomplete, no test process was still running, and nothing was rerun.

| Group | Evidence value |
| --- | --- |
| g1 | **Direct** release evidence for the Phase 3.13/3.14 stored-material safeguards (fixture level only) |
| g2 | Direct for reading routes and store behaviour; red (2 known failures) |
| g3 | **Direct** for the PDF input/extraction contracts of the default engine |
| g4 | Supporting: proves the implemented grants/isolation behave as designed; it contains **no** tests for the gaps in section 4 (they were not written), so a pass does not show isolation is complete |
| g5 | Supporting for turn durability; red on this host (MAX_PATH) |
| g6 | Direct for update containment and release guards; **red** (11 failures from uncommitted work) |
| comparisons | Classification evidence only (pre-existing vs introduced) |

### 9.3 Known failures (status in this phase)

| Test(s) | Seen here | Classification and evidence |
| --- | --- | --- |
| `tests/reading/test_router.py::test_epub_contract_exposes_source_refs_original_and_position` | g2 | Matches Phase 3.13/3.14: host MIME registry returns `application/epub`; failed on a pristine export in Phase 3.14. Not re-exported here. |
| `tests/reading/test_extension_router.py::test_async_reading_action_can_be_retried_after_timeout[True]` | g2 | Matches Phase 3.14 (0.01 s timeout race; failed on a pristine export in Phase 3.14). |
| `tests/multi_user/test_kb_move.py::test_moved_llamaindex_retrieval_keeps_citations_and_images`, `::test_moved_lightrag_search_opens_published_native_workspace` | g4 | **Pre-existing on this host (V):** also fail on the pristine HEAD export; `WinError 3` on a 270-character staging path while `HKLM\...\FileSystem\LongPathsEnabled = 0` (Windows MAX_PATH). Neither the test nor `deeptutor/services/workspace/` is modified in the worktree. Not seen in Phase 3.14 because these files were not in its run. |
| `tests/app/test_waiting_turn_recovery.py::test_live_owner_still_receives_replies`, `tests/app/test_multiworker_turn_application.py::{test_remote_worker_subscribes_and_cancels_owner_turn, test_remote_worker_reply_reaches_owner_waiter, test_remote_cancel_waits_for_waiting_turn_teardown}` | g5, iso-1/2 | **Pre-existing on this host (V):** fail alone and on the pristine export; the workspace write probe path is 284 characters ("The workspace outputs folder is not writable", `services/workspace/service.py:210-225`), consistent with MAX_PATH. Not a test-order effect (fail in isolation). |
| `tests/runtime/test_launcher.py::{test_terminate_warns_when_both_signal_rounds_fail, test_terminate_warns_on_sigterm_but_accepts_kill_escalation, test_kill_port_listeners_reports_kill_round_failures_per_target}` | g6 | **Pre-existing (V):** fail identically on the pristine export (log-capture assertions; root cause not investigated). |
| `tests/api/test_system_router.py::test_managed_update_refuses_systemd_before_reserving_job`; `tests/services/test_app_update.py::{test_detect_installation_keeps_source_and_docker_host_managed, test_systemd_service_cgroup_disables_in_app_update, test_detect_installation_prefers_source_checkout_when_metadata_is_shadowed, test_blocked_installation_never_advertises_an_upstream_update[docker,source,pypi,unknown]}`; `tests/runtime/test_launcher.py::{test_launcher_hands_pending_update_to_worker, test_launcher_keeps_systemd_service_running_for_pending_update, test_launcher_handoff_failure_still_logged_when_marking_fails}` (11) | g6 | **Introduced by the uncommitted update-containment work (V):** these test files and modules are modified in the worktree and the HEAD versions do not fail this way. Causes read from the tracebacks: `NameError: name 'opted_in' is not defined` (`tests/services/test_app_update.py:393`); monkeypatching `deeptutor.runtime.launcher.product_self_update_allowed`, which `launcher.py:1344` imports locally (no module attribute); and assertions expecting the former systemd/source-install messages while the code now returns the blanket "disabled" reason. The implementation lock itself is verified by reading (`services/app_update.py:65-74`). Recorded as CR-31; nothing was changed. |
| `test_llamaindex_storage_layout.py::test_incremental_add_migrates_matching_legacy_index_to_flat_version` (order interaction with `test_mastery_source_pages.py`) | not run | **Not rechecked in this audit.** Phase 3.13 bisected it and reproduced it on a pristine export. Still counted as an open failure. |
| `test_source_visual_grounding.py::test_coverage_and_page_http_routes_retain_source_guard_and_hash` and 9 tests in `test_embedding_binding.py` / `test_lightrag_roles.py` (`main.yaml` absent from `data/user/settings`) | not run | **Not rechecked.** Environment blocker; no substitute `main.yaml` was created. |
| `test_cache.py::test_load_ir_absolutizes_relative_img_paths` (POSIX-path assertion) | not run | **Not rechecked.** Phase 3.13: fails on a pristine export; root cause noted, not investigated. |
| `learning/tests/test_assessment.py::test_old_submission_retry_cannot_overwrite_newer_answer` | not run | **Not rechecked.** Phase 3.13: fails on a pristine export; a possible data-integrity defect (an older retry overwriting a newer answer) that should be triaged before release (part of CR-27). |
| `test_indexing_run.py::test_readiness_is_local_and_cancel_requires_writable_owned_task` | not run | **Not rechecked.** Phase 3.13: fails on a pristine export. |

The MAX_PATH attribution for the six host failures is supported by measured path lengths and the
registry value, but it was **not proven** by a rerun with long paths enabled (that would change the
host's configuration, which this phase does not do). These are classified as test-environment issues,
not production risks, with one caveat: a Windows deployment would hit the same limit with deep content
workspaces (CR-27 note).

The repository is **not green** on the selected release-relevant groups: 22 failures in total
(2 + 2 + 4 + 14), of which 11 are attributable to the uncommitted work, 9 are shown pre-existing on this
host by the pristine comparison, and 2 match Phase 3.14's pristine evidence.

### 9.4 Change control

- `git diff` SHA-256 before and after: identical (`e3ee961e…7932b`). Every untracked file's SHA-256 is
  identical before and after. The only new path is this document. Nothing staged, no stash, HEAD unchanged.
- No application code, schema, dependency declaration, lock, Docker or compose file was modified; no
  package was installed; no migration was run; no stored material or user data was read or changed; the
  inventory command was not run against any real store.
- `develop/` was never read or opened. **Disclosure:** one PowerShell search for an existing test venv
  (`Get-ChildItem -Path D:\Project -Directory -Filter venv514 -Depth 3`) enumerated directory names
  beneath `D:\Project`, which includes the repository and therefore its `develop/` folder, before the
  results were filtered. It returned no matches, no file was opened and nothing was printed from that
  folder; it is still an indirect traversal and is reported here. Every later search used explicit
  non-`develop` paths.
- Test runs wrote only to the OS temp directory (pytest `tmp_path`) and the session scratchpad. Whether
  any test wrote under the ignored runtime `data/` tree was not inspected (ignored user data was not
  listed); see CR-26.
- Continuation pass: only this document was edited (sections 1, 3.4–3.5, 4.4–4.5, 5.4, 6, 8, 9, 10–13).
  The `git diff` hash of tracked files and the hashes of all other untracked files were compared again at
  the end (identical); no test was rerun; release workflows were read via `git show HEAD:<path>` and the
  worktree copies without modification; `develop/` was not accessed in this pass.

---

## 10. Risk register (P0–P3)

Severity: **P0** release blocker; **P1** required before production rollout; **P2** required before
scaling/broad adoption; **P3** planned improvement. "Phase" refers to the roadmap in section 11.

| ID | Title | Sev. | Subsystem | Evidence (see sections) | State | Verification | Impact | Blocks release | Depends on | Phase | Acceptance criteria | Validation tests |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CR-01 | No product source of record; upstream automation active on the published branch | P0 | Provenance / release | HEAD = `upstream/main`, 0 product commits; `origin/main` (last fetch) contains `.github/pull.yml` hard-reset and release workflows (2.1, 7) | Missing | Verified (GitHub App state: Blocked) | product work can be lost or overwritten; no reviewed build is reproducible | Yes | owner: branch/commit policy, Pull App check in GitHub | 4.1 | product branch with all reviewed changes committed; `origin` default branch has no `pull.yml`/publish workflows; Pull App uninstalled or confirmed absent; release built from a tagged product commit | `tests/test_fork_release_containment.py`, `tests/test_release_workflow_guards.py` green on the product branch; CI on the product repo |
| CR-02 | PyMuPDF (AGPL-3.0 / commercial) is the default engine in a closed service | P0 | Licensing / PDF | 3.2 | Unresolved | Verified (use); decision Blocked | possible source-disclosure obligation or license cost | Yes, until decided | legal (L-1), owner | 4.2 | written decision: commercial license obtained, or AGPL compliance accepted, or reviewed migration plan with a dated cut-over; default engine unchanged until then | license manifest check; if migrating, existing Phase 3.x suites against the new default |
| CR-03 | Fail-open production defaults | P0 | Security / deployment | auth off by default; local admin; CORS `https?://.*` + credentials; `0.0.0.0`; host exec on by default; `cookie_secure` false (4.1, 5.4, 7) | Implemented as defaults | Verified | any network-reachable deployment that misses a setting exposes all data and admin functions; Inferred: a malicious web origin could drive the API of a local instance | Yes | none for the mechanism; owner for deployment profile | 4.3 | a production profile that refuses to start unless auth is enabled, a secret is present, CORS origins are explicit, `cookie_secure` is true and host-subprocess exec is off; documented | new tests: startup refuses each unsafe combination; CORS rejects unknown origins; exec unavailable without SYSTEM isolation |
| CR-04 | Upstream brand and identity in the product | P0 | Product identity / legal | 8.1 | Present | Verified | trademark exposure; product presents as upstream; About page advertises upstream releases | Yes (commercial distinct identity is a stated requirement) | owner: brand decision; legal L-4 | 4.7 | central brand config; no user-visible upstream name/logo/link except required attribution; About page shows product version and product release channel | snapshot/grep test for forbidden strings in built UI and API metadata; attribution page test |
| CR-05 | Token/role not re-validated; `disabled` not enforced | P1 | Identity | `services/auth.py:311-345,425-443`; `routers/auth.py:595-599` (4.1) | Missing | Verified | deleted, disabled or demoted users keep access up to token expiry (24 h default) | No | IdP decision affects design | 4.4 | role/existence/disabled re-checked per request or with a bounded cache (≤ 60 s); login refuses disabled accounts; demotion effective immediately | tests: deleted user → 401; disabled user login → 401; demoted admin → 403 on admin route |
| CR-06 | User deletion leaves user data | P1 | Privacy | `identity.py:367-386`, `auth.py:1828-1847` (4.1) | Missing | Verified (record removal); data left behind Partially verified | erasure requests cannot be fulfilled by product means | No | legal L-9 retention policy | 4.5 | documented erasure removing or anonymizing the user root, sessions, KBs, materials and grants, with an audit record | test: delete user → no files under the user root, no DB rows, tokens rejected |
| CR-07 | Raw exception text and server paths in API responses | P1 | Security / UX | `api/main.py:418-446`; `knowledge.py:1384-1410` (5.5) | Present | Verified | information disclosure; untranslated technical messages | No | — | 4.3 | 5xx bodies carry a stable error code and request id only; health endpoints expose no paths or tracebacks; details only in logs | tests on the catch-all and KB health; contract test that no response contains a traceback |
| CR-08 | Reading ingest blocks the event loop; no page/time limit | P1 | File processing / availability | `reading.py:1091`; `extract.py:175-190` (5.2) | Present | Verified (code); impact Unverified (no load test) | one large upload stalls all users; CPU/memory exhaustion | No | — | 4.4 | ingest runs off the loop (worker thread or process) with a page-count and wall-clock limit and a clear 413/422 | test: event loop serves a request while a blocking ingest is held (pattern of `test_upload_off_event_loop.py`); limit tests |
| CR-09 | No PostgreSQL, migration framework, ownership columns, backup/restore | P1 | Persistence | section 6 | Missing | Partially verified | no scalable multi-instance deployment; no recovery story | No for a single-instance pilot; Yes for the intended production architecture | owner: data-model decisions; real inventory | 4.5 | approved data model with owner/tenant ids; migration framework; documented and rehearsed backup/restore | migration up/down tests; restore drill; cross-user isolation tests at the DB level |
| CR-10 | No dependency lock / SBOM; environment drift | P1 | Packaging | 3.1; system pypdfium2 5.12.1 vs `>=5.14.0,<5.15.0` | Missing | Verified | unreproducible builds; license set changes per install | No | — | 4.1 | hashed lock for Python and npm; SBOM generated per release; CI verifies the lock | CI job installing from lock with `--require-hashes`; SBOM diff check |
| CR-11 | Persian locale and RTL missing; `fa` not an answer language; no `de-AT` variant | P1 (P0 if the first launch market includes fa-IR) | Localization | 8.2 | Missing | Verified | required locale unusable | Depends on launch market | owner: launch locales, translation source | 4.7 | `fa-IR` UI with full key coverage; `dir="rtl"` server-side; logical CSS; `fa` answer language; `de-AT` resolution policy decided | i18n key-coverage test; RTL visual/Playwright checks; response-language validation test |
| CR-12 | Login brute force unprotected by default | P1 | Security | 4.1 | Missing | Verified | credential stuffing | No | — | 4.3 | per-account and per-IP throttling on login/register | tests: Nth failed login → 429 |
| CR-13 | Third-party data egress without a documented position | P1 | Privacy / legal | 5.6 | Unresolved | Partially verified; decision Blocked | GDPR exposure | No (legal) | legal L-9 | 4.2 | sub-processor list, DPA status, per-deployment switch to disable cloud parsers/providers | config test that cloud parsers stay off unless enabled |
| CR-14 | Redis 7.4 (RSALv2/SSPLv1) and image notices | P1 | Licensing | 3.2 | Unresolved | Verified (Ext); decision Blocked | license terms for hosted use | No (legal) | legal L-2 | 4.2 | decision recorded; image pinned accordingly | compose lint for pinned image |
| CR-15 | Apache-2.0 notices: no NOTICE, modified files unmarked | P1 | Licensing | 3.1 | Missing | Verified | non-compliance on distribution | No | legal L-3 | 4.2 | NOTICE / third-party notices bundle generated for wheel, images and web bundle | release check that notices are present in artifacts |
| CR-16 | KB task log stream readable by any authenticated user who knows the task id; KB progress WS keyed by bare name | P2 | Authorization | `knowledge.py:3384-3393` (V); progress (R/Inferred) | Present | Verified (task stream); Unverified (progress WS) | cross-user leakage of filenames/progress | No | — | 4.4 | streams bound to the owning user; unknown/foreign ids → 404 | cross-user tests for both channels |
| CR-17 | Reading revision/media/pairing routes skip the learner allowlist; revoked assignment copies persist | P2 | Authorization | `reading.py:1141,1165,1266,1276,1370,1380` (V) | Present | Verified | learner reads revoked material | No | — | 4.4 | allowlist on every material route; revocation removes or hides the copy | parametrized test over all `/materials/{id}/*` routes with a non-assigned id |
| CR-18 | Attachment root shared when `chat_attachment_dir` is set | P2 | Authorization | `attachment_store.py:299-301` (R) | Config-dependent | Partially verified | cross-user access by session id | No | — | 4.4 | per-user subdirectory even with a custom root, or session ownership check | cross-user attachment test |
| CR-19 | All admins share one workspace | P2 | Isolation | `multi_user/paths.py:102-106` (R) | By design | Partially verified; decision Blocked | admins see each other's private materials | No | owner decision | 4.4 | decision recorded; if separate, per-admin scopes | admin isolation tests |
| CR-20 | Exec policy backstop fails open | P2 | Security | `services/sandbox/service.py:116-122` (V) | Present | Verified | a policy-check fault allows execution | No | — | 4.3 | deny on exception | test: policy raising → exec refused |
| CR-21 | In-process locks with multi-worker deployments | P2 | Persistence | section 6 (R) | Present | Partially verified | lost updates / corruption with >1 worker | No (single worker) | CR-09 | 4.5 | single-writer enforcement or DB-backed locking | concurrency test with two processes |
| CR-22 | Crash windows between bytes and catalog; no startup reconciliation | P2 | Integrity | `reading.py:1091-1110` (V); `store.py` staging (R) | Present | Partially verified | orphaned or invisible materials | No | real inventory | 4.5 | reconciliation report at startup (read-only first) | fault-injection tests |
| CR-23 | Real stored-material inventory not performed | P2 | Integrity | 5.1 | Unresolved | Blocked (no authorized store root) | unknown legacy mismatches | No | owner supplies an explicit store root | 4.5 | inventory run on a copy of each production store, results reviewed | n/a (operational) |
| CR-24 | Readiness checks shallow; no resource limits; no log redaction; tag-only image pins; `pocketbase:latest` | P2 | Operations | section 7 | Present | Partially verified | poor failure detection; noisy-neighbour risk; secret/user-content leakage in logs | No | — | 4.6 | readiness covers DB/disk; limits set; redaction filter; digest pins | tests for readiness and redaction; image policy check |
| CR-25 | Frontend/npm and brand-icon license hygiene | P2 | Licensing | 3.2 | Partial | Partially verified | notice gaps | No | legal L-5/L-6 | 4.2 | notices bundle; missing license fields resolved; icon usage approved | license-check job over `package-lock.json` |
| CR-26 | Test isolation from the real data root | P2 | Testing | `tests/conftest.py` (V) | Partial | Verified (fixture scope); effect Unverified | tests may create defaults in a developer/production home | No | — | 4.8 | autouse fixture pins all roots to tmp; guard fails tests that write outside | meta-test asserting no writes outside tmp |
| CR-27 | Known failing tests | P2 | Testing | section 9.3 | Present | Verified | release suite not green | No (individually), Yes for release sign-off | — | 4.8 | each failure fixed or quarantined with a recorded reason | full suite green on CI |
| CR-31 | Update-containment tests fail against the containment code | P1 | Release / update control | 11 failures in g6 (section 9.3) | Present (uncommitted work) | Verified | the self-update lock has no green test evidence; regressions would go unnoticed | No (lock verified by code reading), Yes for release sign-off | — | 4.1 | the 11 tests corrected to assert the product lock (no undefined names, patch targets that exist) and green | `tests/services/test_app_update.py`, `tests/runtime/test_launcher.py`, `tests/api/test_system_router.py`, `tests/test_fork_release_containment.py` |
| CR-32 | Host code execution through APPLICATION isolation is offered by default; exec gates fail open | P1 | Code execution | section 5.4: `runtime_settings.py:40,784`; `agents/loop/pipeline.py:720-751`; `services/sandbox/service.py:116-122`; `compose.yaml:38-42` | Present | Partially verified (code read; no live execution) | default local install: every caller (auth off) and partner turns may have the model run host commands; in-container exec shares all users' data | No once CR-03's production profile exists; Yes if shipped without it | owner: partner exec policy | 4.3 | production profile requires SYSTEM isolation for exec; APPLICATION exec only behind an explicit local-development flag; both gates deny on exception and when no user context exists; partner turns follow the same rule | tests: production profile + no runner → exec tool not mounted; user lookup failure → denied; backstop exception → denied; partner turn under APPLICATION → denied unless explicitly enabled |
| CR-33 | No Origin/CSRF validation while `cookie_secure=true` yields `SameSite=None` | P2 | Web security | section 4.4 (6): `routers/auth.py:32-37,541-575` | Present (mechanism) | Unverified (exploitability not tested) | possible cross-site WebSocket or state-changing requests with the user's cookie | No | — | 4.3 | Origin allowlist on WebSocket handshakes and state-changing HTTP routes; documented CSRF strategy | tests: WS handshake with foreign Origin → refused; cross-origin POST with cookie → 403 |
| CR-34 | CI workflows run without explicit `permissions:` | P3 | CI | section 3.5: `.github/workflows/tests.yml`, `repository-hygiene.yml` | Present | Verified | token scope depends on repository defaults | No | — | 4.1 | least-privilege `permissions:` in every workflow | workflow lint check |
| CR-28 | Documentation inaccuracies | P3 | Docs | `docs/upstream-reference/README.md:20-24`; `PDF_BACKEND_PILOT.md:798-800` fsType mapping | Present | Verified | misleading guidance | No | — | 4.1 / 4.2 | corrected text | doc review |
| CR-29 | Missing `nosniff` on `/raw`/`/render`; EPUB `Content-Type` from host registry | P3 | Hardening | `reading.py:1333-1338`; Phase 3.13 §9 | Present | Verified | minor | No | owner (EPUB) | 4.4 | headers set; EPUB MIME pinned | route header tests; `test_router.py` EPUB contract on any host |
| CR-30 | pyte (LGPL), MPL transitive, skill provenance | P3 | Licensing | 3.2 | Unreviewed | Partially verified | minor | No | legal L-8 | 4.2 | recorded in notices | license manifest |

Why only CR-01 to CR-04 are P0: each one prevents a responsible commercial release regardless of
feature quality. CR-01 means there is no reviewed artifact to release and an active path for upstream
to overwrite the published branch; CR-02 is an unresolved license condition on the default engine of the
core feature; CR-03 makes the safe state depend on every operator getting several settings right with no
fail-closed check; CR-04 conflicts with the stated requirement of a distinct product identity and with
the absence of trademark rights. The remaining items are serious but can be scheduled behind these.

The register records the Phase 4.0 assessment. Later status changes are recorded per phase, starting
with section 14 (Phase 4.1); no row above has been rewritten.

---

## 11. Prioritized implementation roadmap

Phase numbers are proposals; **Phase 4.1 was not started.** The register's "Phase" column uses the
numbering below.

### 11.1 Evaluation of the proposed sequencing

The suggested order was: (1) license/provenance blockers, (2) authentication posture and resource-level
authorization, (3) code-execution isolation, (4) a product-owned release workflow, (5) persistence and
operations, (6) identity/localization and end-to-end validation. The evidence supports it with three
changes:

- **The release workflow / source of record moves to first (4.1).** HEAD is upstream with zero product
  commits, and the published branch still carries a hard-reset `pull.yml` and upstream publish
  workflows (section 3.5). Every later fix must land on a reviewed product branch, and the 11 red
  containment tests (CR-31) belong to work that is not committed yet. Doing anything else first risks
  losing or overwriting it.
- **License work runs alongside 4.1 as a decision gate (4.2),** because it is mostly owner/legal work and
  its main engineering consequence (keeping, licensing or replacing PyMuPDF) changes what later phases
  build on.
- **Authentication posture and code-execution isolation are one phase (4.3).** The exec gate depends on
  identity (admin role, missing-user fallback, auth-off = admin), so a fail-closed production profile
  must cover both. Resource-level authorization follows in 4.4, because it needs the identity decisions
  (revalidation, admin workspace) and a safe default to build on.

Persistence (4.5) follows authorization because the database model must encode the ownership semantics
settled in 4.4. Operations (4.6) needs the persistence decisions for readiness and backups. Identity and
localization (4.7) has no technical prerequisite beyond 4.1 and may run in parallel once the brand
decision exists, but CR-04 is P0 and must be finished before any release. Release validation (4.8) is
last.

### 11.2 Phases

**Phase 4.1: Product source of record and release containment**
- Scope: an owner-approved product branch carrying the reviewed Phase 1.4–3.14 changes; confirm/remove
  the Pull GitHub App; product-owned release workflow (build from a product tag, product registry/index,
  least-privilege `permissions:`); fix the 11 containment tests; Python and npm locks; SBOM per release;
  correct the two documentation errors (CR-28).
- Why first: nothing reviewed can be released or reproduced until it exists in version control, and
  upstream automation is still active on the published branch (CR-01).
- Impacted: `.github/`, `docs/upstream-reference/`, `tests/services/test_app_update.py`,
  `tests/runtime/test_launcher.py`, `tests/api/test_system_router.py`, `tests/test_fork_release_containment.py`,
  lock files (new), `pyproject.toml`/`requirements/*` only for lock generation.
- Dependencies/decisions: D-1 (who commits and reviews), D-2 (GitHub App), registry/index for product
  artifacts (owner).
- Acceptance: CR-01, CR-10, CR-31, CR-34 closed; a clean clone of the product tag plus the lock
  reproduces the reviewed tree byte-for-byte; no workflow references `hkuds`, `HKUDS:` or the public
  `deeptutor` PyPI project; containment tests green.
- Tests: the g6 group green on the product branch; a CI check that installs from the lock with hashes;
  a workflow lint that rejects missing `permissions:` and upstream destinations.
- Out of scope: any application behaviour change, dependency upgrades, the PyMuPDF decision.

**Phase 4.2: License and data-processing decision gate** (parallel with 4.1)
- Scope: written decisions for L-1…L-9; notices bundle generation for wheel, images and web bundle;
  sub-processor list; configuration switch documentation for cloud parsers/providers.
- Why: CR-02 is P0 and determines whether the default PDF engine can stay; CR-13–CR-15 are P1.
- Impacted: `THIRD_PARTY_NOTICES.md`, a NOTICE/notices artifact, packaging scripts, `PDF_BACKEND_PILOT.md`
  (fixture note), compose image choices (only after the Redis decision).
- Decisions: L-1…L-9 (legal), D-4 for attribution wording.
- Acceptance: each L-item has a recorded decision and owner; artifacts carry the notices; if PyMuPDF is
  to be replaced, a separate reviewed migration plan exists (the default stays PyMuPDF until then).
- Tests: a license-manifest check over the locked dependency set and `package-lock.json` that fails on
  unapproved licenses; artifact-content check for notices.
- Out of scope: changing the PDF engine, removing attribution, legal conclusions by engineering.

**Phase 4.3: Production security posture (authentication boundary and code-execution isolation)**
- Scope: a production profile that refuses to start unless auth is enabled, a secret exists, CORS origins
  are explicit and `cookie_secure` is true; exec available only under SYSTEM isolation in that profile;
  both exec gates deny on exception and without a user context; partner exec policy explicit;
  sanitized error bodies and health responses; login/register throttling; Origin validation for
  WebSockets and state-changing routes.
- Why: CR-03 (P0) and CR-32/CR-07/CR-12 (P1) are default-configuration exposures; later authorization
  work is meaningless while the default caller is admin.
- Impacted: `deeptutor/services/config/runtime_settings.py`, `deeptutor/services/auth.py`,
  `deeptutor/api/routers/auth.py`, `deeptutor/api/main.py`, `deeptutor/api/run_server.py`,
  `deeptutor/services/sandbox/{config,service}.py`, `deeptutor/agents/loop/pipeline.py`,
  `deeptutor/api/routers/knowledge.py` (health), deployment docs.
- Decisions: partner exec policy; whether local single-user mode remains a supported product mode.
- Acceptance: CR-03, CR-07, CR-12, CR-20, CR-32, CR-33 closed; each unsafe combination is refused at
  startup with a clear message; no 5xx body contains an exception type or path.
- Tests: startup-refusal tests per unsafe setting; CORS rejection of unknown origins; exec-gate tests
  (APPLICATION level, missing user, exception, partner); WS foreign-Origin refusal; error-body contract
  test; login throttling test.
- Out of scope: identity-provider integration, data-model changes, sandbox runner redesign.

**Phase 4.4: Identity integrity and resource-level authorization**
- Scope: server-side revalidation of role/existence/`disabled` per request (bounded cache), revocation on
  delete/demote; admin workspace decision; owner-bound KB task streams and progress channels; learner
  allowlist on every material route; attachment ownership; reading ingest off the event loop with
  page/time limits; `nosniff` on raw responses; EPUB MIME policy.
- Why: CR-05 (P1) and the authorization gaps CR-16–CR-18 need the safe default from 4.3; CR-08 is a
  multi-user availability risk.
- Impacted: `deeptutor/services/auth.py`, `deeptutor/multi_user/{context,identity,paths}.py`,
  `deeptutor/api/routers/{reading,knowledge,attachments}.py`, `deeptutor/api/utils/task_log_stream.py`,
  `deeptutor/knowledge/progress_events.py`, `deeptutor/reading/store.py` (call site only).
- Decisions: D-3 (identity provider) for the revalidation design; D-7; D-9.
- Acceptance: CR-05, CR-08, CR-16–CR-19, CR-29 closed; a cross-user test matrix covers every private
  route listed in section 4.2 and returns 404/403 for foreign resources.
- Tests: deletion/disable/demotion tests; cross-user matrix (two users, every route); event-loop
  responsiveness test during a held ingest; page-limit and timeout tests.
- Out of scope: PostgreSQL, owner columns, new roles.

**Phase 4.5: Data model, ownership and PostgreSQL readiness**
- Scope: real read-only inventories of authorized store copies; an ownership/tenant data model;
  repository boundaries per store; migration framework; reconciliation of crash leftovers; erasure;
  backup/restore design and drill; decision on file-byte storage.
- Why: CR-09 (P1) and CR-06 (P1 erasure) depend on the ownership semantics from 4.4 and on knowing the
  existing data (CR-23).
- Impacted: all SQLite stores listed in section 6, `deeptutor/multi_user/identity.py` (users.json),
  `deeptutor/reading/{store,catalog_store}.py`, knowledge manager, session store.
- Decisions: D-5 (store roots), D-8 (legacy routing/remediation), retention policy (L-9).
- Acceptance: CR-06, CR-09, CR-21–CR-23 closed; schema migrations reproducible up/down on an empty and
  a copied database; restore drill documented with timings; erasure leaves no user rows or files.
- Tests: migration tests; DB-level cross-user tests; fault-injection tests for ingest/delete; erasure test.
- Out of scope: running migrations on production data without an approved plan; reclassifying stored
  material.

**Phase 4.6: Deployability and operations**
- Scope: readiness checks covering databases and disk; resource limits; log redaction filter; image
  digest pinning; secret storage at rest; TLS/proxy guidance; backup automation from 4.5.
- Why: CR-24 (P2) and the operator duties in section 7; depends on 4.5 for database readiness.
- Impacted: `Dockerfile`, compose files, `deeptutor/logging/`, `deeptutor/api/main.py` (readiness),
  `docs-for-user/CONTAINERIZATION.md`.
- Acceptance: CR-24 closed; a clean deployment from the product tag passes readiness only when its
  dependencies are healthy; no secret or user text appears in logs under a redaction test.
- Tests: readiness failure tests; redaction tests; image-policy check for digests.
- Out of scope: hosting-provider choice, monitoring vendor choice.

**Phase 4.7: Product identity and localization** (technical part may start after 4.1)
- Scope: central brand configuration; replacement of upstream name/logos/links while keeping required
  attribution; product About/release channel; `fa-IR` locale with RTL (server-side `dir`, logical CSS);
  `fa` answer language; `de-AT` policy; localized backend error codes.
- Why: CR-04 is P0 (owner decision dependent); CR-11 is P1 (P0 if the launch market includes fa-IR).
- Impacted: `web/app/layout.tsx`, `web/i18n/*`, `web/locales/*`, `web/public/*`, `web/features/settings/`,
  `deeptutor/api/main.py` (title), `deeptutor/core/response_languages.py`, package metadata (if renamed).
- Decisions: D-4 (brand), D-6 (locales), L-4/L-5 (attribution and icons).
- Acceptance: no upstream brand string or asset in the built UI/API except an approved attribution page;
  `fa-IR` key coverage equals `en`; RTL layout passes visual checks on the main screens.
- Tests: forbidden-string scan of the built bundle and API metadata; i18n coverage test; Playwright RTL
  checks; response-language validation test.
- Out of scope: inventing the brand; marketing content.

**Phase 4.8: Release validation**
- Scope: test isolation from real data roots; triage of every known failure (including the assessment
  retry-overwrite test); full suite on CI (Linux and the supported Windows configuration, with long
  paths enabled or documented); deployment rehearsal from the product tag.
- Why: CR-26/CR-27 and sign-off for all earlier phases.
- Acceptance: CR-26, CR-27 closed; full suite green or each exclusion recorded with owner approval;
  rehearsal checklist signed.
- Tests: the full suite, the release-guard group, the cross-user matrix, and the deployment smoke test.
- Out of scope: new features.

---

## 12. Open decisions and items for legal or business review

| ID | Decision | Owner | Blocks |
| --- | --- | --- | --- |
| D-1 | Commit/branch policy for the uncommitted Phase 1.4–3.14 work; who reviews and merges | product owner | CR-01 |
| D-2 | Confirm in GitHub whether the Pull App is installed on the product repository and remove it if so | product owner | CR-01 |
| D-3 | Identity provider (built-in, PocketBase, OIDC/other) and session model | product owner | CR-05, Phase 4.4 |
| D-4 | Brand name, logo, domain, product release channel | business | CR-04 |
| D-5 | Explicit store roots (copies) for a real read-only inventory | store owner | CR-23, Phase 4.5 |
| D-6 | Launch markets and locales; `de-AT` vs `de`; translation source for `fa-IR` | business | CR-11 |
| D-7 | Whether admins share a workspace | product owner | CR-19 |
| D-8 | Routing policy for PDF bytes under non-PDF names; remediation policy for mismatched legacy records (carried from Phases 3.13/3.14) | product owner | Phase 4.5 |
| D-9 | EPUB `Content-Type` pinning (carried from Phase 3.13) | product owner | CR-29 |
| D-10 | Partner (IM) exec policy under APPLICATION isolation; whether local single-user mode remains a product mode | product owner | CR-32, Phase 4.3 |
| D-11 | Product artifact destinations (container registry, package index) for the release workflow | product owner | CR-01, Phase 4.1 |
| L-1 … L-9 | See section 3.4 | legal | CR-02, CR-13–CR-15, CR-25, CR-30 |

Technical decisions (engineering can propose, owner approves): D-7, D-8, D-9, D-10, D-11. Business
decisions: D-1, D-2, D-4, D-6. Legal: L-1…L-9. D-3 and D-5 are both technical and business.

Environment blockers met in this audit (not product defects unless stated):

| Blocker | Effect | Evidence |
| --- | --- | --- |
| Windows MAX_PATH (`LongPathsEnabled = 0`) | 6 tests fail on long tmp paths; also relevant to Windows deployments with deep workspaces | section 9.3 |
| `data/user/settings/main.yaml` absent | 10 tests in Phase 3.13 fail; not re-run; no substitute created | section 9.3 |
| No authorized real store root | real inventory impossible | CR-23 |
| `fastapi-guard`, `uvloop` not installed | 24 tests skipped | section 9.2 |
| Optional extras not installed (manim, matrix, lightrag, …) | their licenses and behaviour unverified | section 3.2 |
| No network fetch of GitHub state | Pull App installation and live `origin/main` unknown | section 3.5 |
| Images not built; no Linux/bwrap host | container contents and SYSTEM isolation unverified | sections 5.4, 7 |

Pricing, subscription tiers, billing provider and the brand name are intentionally not proposed here.

---

## 13. Release-readiness conclusion

**Not ready for a commercial release.** Four verified blockers stand: no product source of record with
upstream automation still present on the last-fetched published branch (CR-01), an unresolved PyMuPDF
license position for the default PDF engine (CR-02), fail-open security defaults without a production
profile (CR-03), and upstream product identity throughout the UI and API (CR-04).

Distinguished from the blockers:

- **Gaps scheduled before production rollout (P1):** CR-05 to CR-15, CR-31 and CR-32 (CR-32 partially
  verified: code path read, not executed).
- **Production risks vs. test-environment issues:** the 11 containment-test failures are a product
  issue (CR-31); the MAX_PATH and launcher log-capture failures are host/test issues; the assessment
  retry-overwrite failure was not rechecked and may be a product defect (triage in 4.8).
- **HEAD vs. uncommitted:** every containment measure (removed upstream workflows, update lock, PDF
  safeguards) exists only in the uncommitted worktree; HEAD behaves as upstream v1.6.15.
- **Test status:** not green. Of 22 failures in the selected groups, 11 come from the uncommitted
  update-containment tests (CR-31), 9 are shown pre-existing on this Windows host (MAX_PATH, launcher log
  capture), and 2 match Phase 3.14's pristine evidence.
- **Unverified, not to be read as either safe or unsafe:** real stored-material consistency (no inventory
  run), behaviour under load and malicious documents, container image contents (images were not built),
  license metadata of optional extras that are not installed, Redis/PocketBase hardening in a deployment,
  remote GitHub state (no fetch was performed), the cross-user leakage inferred for the KB progress
  WebSocket, cross-site request exploitability (CR-33), and remote code execution through `exec` (path
  established, never executed).

- **Verified strengths:** the Phase 3.8–3.14 PDF safeguards, per-user filesystem isolation of primary
  stores, live-checked KB/book/guardian sharing, zip limits, and the upstream self-update lock (by code
  reading).

**Recommended next phase:** 4.1 (product source of record and release containment), with the 4.2 legal
decision gate started in parallel. Phase 4.1 had not been started when this conclusion was written; see
section 14.

---

## 14. Phase 4.1 — Product source of record and release containment

Date 2026-10-23. Same repository, HEAD `a31d8262…` (`v1.6.15`, branch `main`), worktree with the
Phase 1.4–4.0 changes (66 entries at the start). Remotes, credentials redacted (none are embedded):
`origin` = SSH host alias `github-personal`, repository `hassanbht/SmartTutor`; `upstream` =
`github.com/HKUDS/DeepTutor`. No fetch, push, stage or commit was performed; no remote, branch or history
was changed; nothing was published. Labels as in the rest of this document.

### 14.1 What was found

| Mechanism | Format / consumer | At `HEAD` (and last-fetched `origin/main`) | In the worktree at the start of 4.1 |
| --- | --- | --- | --- |
| `.github/pull.yml` | configuration for the third-party Pull GitHub App (`version: "1"`, `rules`), read on GitHub's side from the default branch; **not** an Actions workflow | `main` ← `HKUDS:main` and `dev` ← `HKUDS:dev`, `mergeMethod: hardreset`, `mergeUnstable: true` (V) | deleted (Phase 1.4); inert copy `docs/upstream-reference/disabled-config/pull.yml.disabled` (V) |
| `.github/workflows/docker-release.yml` | Actions, `release: published`, `packages: write`, GHCR login with `GITHUB_TOKEN`, `docker/build-push-action` `push: true` to `ghcr.io/hkuds/deeptutor`, no repository-owner guard (V) | active | deleted; inert copy `docs/upstream-reference/disabled-workflows/docker-release.yml.disabled` (V) |
| `.github/workflows/pypi-release.yml` | Actions, `release: published`, `id-token: write`, environment `pypi`, `pypa/gh-action-pypi-publish` to project `deeptutor` (V) | active | deleted; inert copy `…/pypi-release.yml.disabled` (V) |
| `.github/workflows/tests.yml`, `repository-hygiene.yml` | Actions, push/PR on `main`/`dev` (+ schedule, dispatch for tests) | no `permissions:` (default token scope) | unchanged |
| In-app self-update | `product_self_update_allowed()` → `False`; API 409, launcher marks job failed, worker refuses (`services/app_update.py:60-74,252-263`; `runtime/launcher.py:1328-1361`; `runtime/update_worker.py`; `api/routers/system.py:273-277`) (V) | upstream behaviour | locked (Phase 1.4) |
| `scripts/update.py` | manual CLI, `git pull --ff-only` (line 357); refuses an `upstream` remote or HKUDS URL without `--allow-upstream` (lines 187-193, 365-383) (V) | no upstream refusal | refusal present, untested |
| Images / compose | all compose files build `Dockerfile` target `production` from `.`; no `hkuds` image; Dockerfiles contain no `hkuds` and no `pip install deeptutor` (V, and asserted by tests) | — | unchanged |

The Phase 1.4 containment was already complete for the two upstream publishing workflows and the Pull
App config; it was not reproduced. Phase 4.1 tightened the remaining workflows, fixed the update-lock
tests, and added policy tests.

### 14.2 Changes made in Phase 4.1 (all uncommitted)

| File | Change |
| --- | --- |
| `.github/workflows/tests.yml` | top-level `permissions: contents: read` (no job needs a write scope: checkout, setup, cache, artifact upload via the runtime token, step summary) |
| `.github/workflows/repository-hygiene.yml` | top-level `permissions: contents: read` |
| `tests/test_fork_release_containment.py` | new checks: reviewed workflow set; no dormant files in `.github/workflows/`; no publish step to **any** destination (build-push, `docker push`, `--push`, PyPI/twine/uv/poetry/npm publish, `gh release create/upload`); no `release`/`registry_package`/`workflow_run`/`repository_dispatch`/`pull_request_target` trigger; read-only token permissions at workflow and job level; hard-reset scan made case-insensitive; Dockerfiles free of upstream image/package; self-update stays disabled with the operator opt-in set |
| `tests/scripts/test_update.py` | two tests: an `upstream` remote is refused before any fetch (HEAD and remote-tracking ref unchanged); HKUDS URLs are recognised under any remote name |
| `tests/services/test_app_update.py`, `tests/runtime/test_launcher.py`, `tests/api/test_system_router.py` | CR-31 fixes (14.4) |
| `docs/upstream-reference/README.md` | corrected the runtime-update paragraph (CR-28 part: the env var re-enables only read-only checks); described `scripts/update.py`; Pull App note |
| this document | section 14 and the register pointer; the Phase 4.0 conclusion's trailing paragraph was moved below its list (no wording change) |

Not changed: application code, dependency declarations, locks, Dockerfiles, compose files, runtime
configuration, the inert reference copies. No product publishing workflow was created.

### 14.3 Release trigger and permission inventory after Phase 4.1 (V)

| Active workflow | Triggers | Token permissions | Publishes |
| --- | --- | --- | --- |
| `tests.yml` | `workflow_dispatch`, `schedule` (daily), `push` and `pull_request` to `main`/`dev` (path-filtered) | `contents: read` | nothing (uploads a test artifact to the run only) |
| `repository-hygiene.yml` | `push`, `pull_request` to `main`/`dev` | `contents: read` | nothing |

No active workflow runs on `release: published`; no active file references `ghcr.io/hkuds`, the
`deeptutor` PyPI project or any publish action; no `packages: write` or `id-token: write` exists in an
active workflow; `.github/` contains no `pull.yml`/`pull.yaml` and no hard-reset rule. The inert copies
are outside `.github/`, carry a `.disabled` suffix, and GitHub reads workflows only from
`.github/workflows/*.yml|*.yaml` and the Pull App only from `.github/pull.yml`.

### 14.4 CR-31: findings and fixes

The production code was correct in every case; the tests were stale against the Phase 1.4 design, in
which `_classify_installation()` keeps upstream's classification and `detect_installation()` overlays
the product block.

| Test(s) | Asserted behaviour | Defect | Fix (behaviour still asserted) |
| --- | --- | --- | --- |
| `test_app_update.py::test_blocked_installation_never_advertises_an_upstream_update[docker,source,pypi,unknown]` | blocked installation keeps the classified mode and never advertises an upstream update | `NameError`: `opted_in` was a leftover name | compares with `_classify_installation()`; asserts the opt-in is set, mode and version preserved, disabled reason/command, no `pip install`, no `ghcr.io` |
| `…::test_detect_installation_keeps_source_and_docker_host_managed` | docker/source/pypi classification; pypi updatable | expected upstream's `automatic_update is True` from `detect_installation()` | classification via `_classify_installation()`; **added**: `detect_installation()` for the same pypi layout is blocked with the disabled reason |
| `…::test_systemd_service_cgroup_disables_in_app_update` | systemd cgroup parsing; systemd guidance | expected the systemd reason from `detect_installation()` | classification keeps the `systemctl` guidance; **added**: callers see the product reason |
| `…::test_detect_installation_prefers_source_checkout_when_metadata_is_shadowed` | shadowed metadata still classified as source | expected `git pull && pip install -e .` | classification asserted unchanged; **added**: callers get the disabled command |
| `test_launcher.py::test_launcher_hands_pending_update_to_worker`, `…_keeps_systemd_service_running_for_pending_update`, `…_handoff_failure_still_logged_when_marking_fails` | handoff mechanics (handoff, systemd refusal, double-failure logging) | patched `deeptutor.runtime.launcher.product_self_update_allowed`, which does not exist: `_handoff_pending_update` imports it from `app_update` at call time | patch `app_update.product_self_update_allowed` (the real lookup site); **added**: the refusal test is parametrized with the opt-in set, proving the env var cannot reopen the handoff |
| `test_system_router.py::test_managed_update_refuses_systemd_before_reserving_job` | systemd refusal before reserving a job | the product gate now answers first | opens the gate by injection, as `test_managed_update_creates_durable_job` already did; gate itself covered by the fail-closed test, now parametrized with and without the opt-in |
| `test_system_router.py::test_managed_update_refuses_live_conversation` (was passing) | refusal while a conversation is live | **passed vacuously**: only the status 409 was asserted, which the product gate (and before it, the host's install layout) produced | opens every earlier gate and asserts the specific "Finish the active conversation" detail |

Mutation checks (in memory or on temporary copies; no repository file modified):
`product_self_update_allowed` forced `True` → 7 failures; `detect_installation` replaced by the raw
classification → 7 failures; router gate opened → 2 failures. Workflow policy, on a temporary copy of
`.github/`: restoring `docker-release.yml`, restoring the PyPI workflow under another name, restoring
`pull.yml`, parking a `.disabled` copy in `workflows/`, dropping or widening `permissions`, adding a
release trigger, adding a generic `docker push` → **9 of 9 caught**; the unmodified copy passes.

### 14.5 Test results

Venv as in section 9 (Python 3.12.0, pytest 9.1.1), command
`PYTHONDONTWRITEBYTECODE=1 <venv>\Scripts\python.exe -m pytest -p no:cacheprovider -q -rfEsx <files>`,
sequential, foreground; nothing stopped or timed out; no warnings reported.

| Run | Files | Exit | Passed | Failed | Skipped | xfailed |
| --- | --- | --- | --- | --- | --- | --- |
| R1 release guards + containment policy | `tests/test_fork_release_containment.py tests/test_release_workflow_guards.py` | 0 | 46 | 0 | 0 | 0 |
| R2 update lock (CR-31) and self-update | `tests/services/test_app_update.py tests/runtime/test_update_worker.py tests/api/test_system_router.py` | 0 | 53 | 0 | 0 | 0 |
| R3 launcher | `tests/runtime/test_launcher.py` | 1 | 60 | 3 | 1 (POSIX-only) | 0 |
| R4 update script | `tests/scripts/test_update.py` | 0 | 6 | 0 | 0 | 0 |
| R5 union of release-related paths | R1–R4 files + `tests/test_packaging_metadata.py tests/services/config/test_runtime_settings.py` | 1 | 218 | 3 | 1 | 0 |

The three failures are `test_terminate_warns_when_both_signal_rounds_fail`,
`test_terminate_warns_on_sigterm_but_accepts_kill_escalation` and
`test_kill_port_listeners_reports_kill_round_failures_per_target`: the launcher log-capture tests shown
pre-existing on a pristine `git archive HEAD` export in section 9.3; they were not touched. Phase 4.0's
G6 set gave 188 passed / 14 failed / 1 skipped; the same files now give 0 CR-31 failures. The six
MAX_PATH failures are outside these files and were not rerun.

### 14.6 Still unverified or open after Phase 4.1

- **External controls (Blocked, owner action):** whether the Pull GitHub App is installed on the product
  repository; whether the product repository is a GitHub fork (the App's behaviour without a config file
  was not verified); the live content of `origin`'s default branch; repository default token
  permissions, branch protection and tag protection; PyPI trusted-publisher and GHCR package
  permissions. None of these were inspected (no network access to GitHub in this phase).
- **Durability:** every protection above, including the Phase 1.4 deletions, exists only in the
  uncommitted worktree. Until a reviewed product commit reaches the product repository's default
  branch, the published branch keeps `pull.yml` and both publishing workflows. **CR-01 stays open.**
- **CR-31:** acceptance criteria met in the worktree (tests corrected, green, mutation-checked); durable
  only once committed.
- **CR-34:** least-privilege `permissions:` now present in both active workflows (worktree).
- **CR-10 (locks/SBOM):** not addressed; a reproducible build of the reviewed source is still not
  possible.
- **No product publishing workflow exists**, by design, until destination, identity and license review
  are approved (D-4, D-11, L-1…L-9).
- Unchanged P0/P1 items: CR-02 (PyMuPDF licence), CR-03 and CR-32 (fail-open auth/CORS and host exec
  defaults), CR-04 (upstream brand), CR-05…CR-15.

Required owner actions to make the source of record durable: (1) review this worktree and commit it to
a product branch; (2) merge it into the product repository's default branch through a reviewed pull
request; (3) uninstall the Pull App and confirm in GitHub settings that no other sync is configured;
(4) enable branch/tag protection on the default branch; (5) decide artifact destinations (D-11) before
any publishing workflow is written.

---

## 15. Phase 4.2 — License, provenance and data-processing audit

Detailed report: [COMMERCIAL_LICENSE_AND_DATA_PROCESSING_AUDIT.md](COMMERCIAL_LICENSE_AND_DATA_PROCESSING_AUDIT.md)
(2026-10-23). Read-only phase; HEAD `a31d8262…`, worktree 69 entries at the start (Phases 1.4–4.1,
uncommitted; not active on GitHub). Official sources were read on the web; no provider endpoint was
called.

What was completed:

- Component/license matrix for Python, services/images, npm (from `web/package-lock.json`) and assets,
  with installed versions marked as local evidence, not a production resolution.
- External data-egress inventory (20 paths) and GDPR-relevant design questions.
- Decision register for L-1…L-9 and D-1…D-11 with options, deciders, priorities and closing conditions.
  **No decision is resolved.**
- Correction of the Phase 2.3 font wording in `PDF_BACKEND_PILOT.md`: the Tahoma embedding in the
  Persian fixture is fsType `0x0008` = **Editable embedding**, not "installable", and the stream was not
  shown to be a subset (4,495 glyphs, 23 tables). The fixture is test-only (not copied into images).

Findings that refine Phase 4.0 (existing rows unchanged):

| Phase 4.0 item | Phase 4.2 evidence |
| --- | --- |
| CR-02 / L-1 PyMuPDF | still P0. `PyMuPDF>=1.26.0` is unbounded, so builds resolve 2.0, which contains the former PyMuPDF Layout and 4LLM code under AGPL-or-commercial terms; `pymupdf-layout` 1.x (reachable through the optional `pymupdf4llm>=1.28.2` extra) was PolyForm Noncommercial or commercial (new LD-02, P1) |
| CR-14 / L-2 Redis | Redis 7.4 (RSALv2/SSPLv1) is started by all compose files but used only when `redis` coordination is configured (default `memory`); the `redis` client is MIT |
| CR-30 / L-8 pyte | verified LGPL-3.0 (0.8.2), one lazy import for an admin feature |
| CR-13 / L-9 data processing | web search is on by default and falls back to DuckDuckGo through the third-party `ddgs` library; KB ingest captions images implicitly when the embedding model is multimodal; no global external-processing switch; provider terms unresolved because no provider is selected (new LD-05, LD-06, P1) |

New findings, recorded in the detailed report's register (LD-01…LD-18): subagent CLIs default to
`permission_mode = "bypassPermissions"` (LD-09, P2); the browser loads KaTeX from jsDelivr (LD-10,
P2); search moderation may send a non-OpenAI key to `api.openai.com` (LD-11, P2, read by delegated
pass); Next.js build telemetry is not disabled (LD-16, P3).

Release gate after Phase 4.2: unchanged, **not cleared**. Blocking decisions: L-1, L-3, L-4, L-9 (legal
with owner), D-1, D-2, D-4, D-11 (owner). The next engineering phase that can proceed without them is
4.3, now including a production profile that disables external processing until approved.

---

## 16. Phase 4.3 — Production security defaults, execution isolation, egress deny-by-default

Operator documentation: [PRODUCTION_SECURITY_AND_EGRESS.md](PRODUCTION_SECURITY_AND_EGRESS.md). All
changes are uncommitted (worktree at HEAD `a31d8262…`); nothing was published, fetched, staged or
committed; no real provider was contacted and no user data was used in tests.

### 16.1 What was implemented

- **One production switch:** the existing `ENVIRONMENT=production|prod` convention, centralised in
  `deeptutor/services/security/production.py`; the production Docker stage sets it, the development
  stage opts out explicitly.
- **Fail-closed startup** (first step of the FastAPI lifespan): refuses to start when authentication is
  off, no signing secret exists, `cookie_secure` is false, the CORS allowlist is empty, contains a
  wildcard or a non-https origin, `BACKEND_HOST` is implicit, TLS verification is disabled, upstream
  updates are enabled, the approval list is malformed, or a remote PocketBase is not approved.
  Diagnostics name settings, never values (tested).
- **CORS/cookies/WebSocket/bind:** production CORS uses only the configured origins; the session cookie
  is never `SameSite=None` in production; WebSocket handshakes from foreign origins are refused;
  `BACKEND_HOST` is honoured by `run_server.py` and `deeptutor start`.
- **Execution:** production executes only in an explicitly configured runner sidecar for an
  authenticated user; the host subprocess backend and auto-detected bwrap are never selected and there
  is no fallback; local CLI subagents, MCP `stdio` and command-based skill hubs are unavailable;
  permission-bypassing subagent modes are refused. Two fail-open paths (user lookup and grant check
  raising) now deny in every mode.
- **Egress:** `deeptutor/services/security/egress.py`, deny-by-default with an empty approval list
  (`DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS`), gated at 30+ provider boundaries (LLM, embeddings,
  captioning, search including the `ddgs` fallback, moderation, voice, generation, cloud/remote
  parsing, remote RAG engines, chat-app channels, subagents, MCP, PocketBase, URL fetching, video
  sources, research tools, skill hub). Credentials and frontend toggles do not approve anything; local
  exemption only for local server kinds on loopback.
- **Build telemetry:** `NEXT_TELEMETRY_DISABLED=1` in `web/scripts/build.mjs` and the Dockerfile build
  stage.

### 16.2 Test evidence

Commands: `PYTHONDONTWRITEBYTECODE=1 <venv>\Scripts\python.exe -m pytest -p no:cacheprovider -q -rfEsx <files>`
(Phase 3.11 venv), sequential, foreground or one background script; nothing stopped or timed out.

| Run | Files | Exit | Result |
| --- | --- | --- | --- |
| Production configuration, CORS, cookies, WS origin | `tests/services/security/test_production_mode.py` + `test_egress_policy.py` | 0 | 50 passed |
| Provider gates (incl. search/`ddgs`, captioning, cloud parsing, voice, generation, chat apps, MCP, research, fetch, PocketBase) | `tests/services/security/test_egress_gates.py` | 0 | 37 passed (35 on first run; 2 added with the captioning fix) |
| Execution isolation and subagent policy | `tests/services/sandbox/test_production_exec_isolation.py` | 0 | 32 passed |
| Build/browser egress | `tests/test_production_build_egress.py` | 0 | 4 passed (first run 1 failed: it found an undocumented host, `www.bilibili.com`, now documented as user navigation) |
| All new security tests together | `tests/services/security tests/services/sandbox/test_production_exec_isolation.py` | 0 | 119 passed |
| Regression: exec, sandbox, subagents, MCP, office tools | 13 files/dirs | 1 | 436 passed, 37 failed, 2 skipped |
| Regression: auth, CORS, settings, launcher, docker, containment | 13 files | 1 | 187 passed, 3 failed (known launcher log-capture tests), 1 skipped |
| Regression: LLM pool/factory, agentic client, embeddings | 7 files/dirs | 0 | 231 passed |
| Regression: search, voice, media generation, channels | 6 files/dirs | 1 | 202 passed, 1 failed, 1 skipped |
| Regression: parsing, remote RAG, image description, captions | 12 files | 1 → 0 | first 269 passed, **15 failed (regression from this phase)**; after the fix 284 passed |
| Regression: fetch, crawler, ingestion, research, GitHub, skill hub, video | 13 files/dirs | 1 | 313 passed, 2 failed, 1 skipped, 6 warnings |
| PDF/inventory/ingestion regression | `tests/reading/test_store_inventory.py`, `test_pdf_render_mode_invariant.py`, `tests/utils/test_pdf_text_{backends,input_validation,page_selection,order}.py`, `tests/reading/test_ingestion.py` | 0 | 605 passed |
| Final focused union | security, sandbox, build egress, containment, release guards, docker, uvicorn flags, CORS, cookies, subagents router, search, captions, image description, document loader, provider pool, embeddings, openai http client | 1 | 498 passed, 29 failed, 1 skipped |

**Regression found and fixed:** the early captioning pre-checks assumed every client exposes
`.config`/`.require_approved`; existing test doubles do not. Fixed with
`egress.vision_egress_refusal` (no-op outside production, fails closed in production when a client's
provider cannot be identified).

**Remaining failures are pre-existing on this Windows host (V):** all 40 failing tests of the
regression groups (exec group 37; channel registry 1; `test_tex_tools` 1; `test_invidious_account` 1)
also fail when their files are run on the pristine `git archive HEAD` export (42 failures there,
superset). Causes seen: POSIX shell/paths (`python3`, `c++`, `/tmp`), file modes (0600), a
case-insensitive filesystem, optional `telegram`/`slack_sdk` SDKs not installed. The 3 launcher
log-capture failures are the known Phase 4.0 baseline. The 29 union failures are a subset of these.

**Mutation check** (in memory, no file modified): disabling each control made the new tests fail —
egress allows all (38 failures), auth check removed (2), runner-only selection removed (1), exec
refusal removed (3), subagent policy removed (11), `SameSite=None` in production (1), permissive CORS
(1): 7 of 7 caught.

### 16.3 Status against the register (no row rewritten)

| Item | Phase 4.3 evidence | Status |
| --- | --- | --- |
| CR-03 fail-open defaults | startup refusal for auth/CORS/cookie/bind; exec only via runner; tests above | **acceptance met in the worktree** (production switch must be set outside the image); durable only once committed |
| CR-32 host exec / fail-open gates | runner-only, no fallback, deny on lookup/grant failure, partner/admin no longer unlock host exec | acceptance met in the worktree |
| CR-33 cross-site requests | production never uses `SameSite=None`; WS Origin enforced; no CSRF token exists (cross-site deployments unsupported) | partially addressed |
| CR-13 / LD-05 / LD-06 external processing | deny-by-default gate with empty allowlist at every reviewed boundary; global switch = production mode + allowlist | technical control in place; **L-9 legal/DPA decisions unresolved** |
| LD-09 subagent `bypassPermissions` | refused in production; local CLIs unavailable | met in the worktree |
| LD-10 browser CDN | KaTeX (jsDelivr), GeoGebra, YouTube/Bilibili embeds documented, **not removed** | open (P1) |
| LD-16 Next telemetry | disabled in builds | met in the worktree |
| CR-05, CR-06, CR-16–CR-19 (Phase 4.4) | not addressed | open, release-blocking |
| CR-02, CR-04, L-1…L-9 | not addressed | open |

No provider was approved; the production allowlist is empty. Release gate: **not cleared**.

---

## 17. Phase 4.4 — Authentication revalidation, resource authorization, multi-user isolation

Operator documentation: [AUTHENTICATION_AND_AUTHORIZATION.md](AUTHENTICATION_AND_AUTHORIZATION.md).
All changes are uncommitted (worktree at HEAD `a31d8262…`); nothing was staged, committed, fetched or
pushed; no real provider was contacted, no stored user material was read or changed, `develop/` was not
touched (apart from reading the phase brief itself), and the Phase 4.3 approval list is still empty.

### 17.1 Phase 4.0/4.3 findings re-verified against the worktree

| Finding | Re-verified state before this phase | Now |
| --- | --- | --- |
| Tokens/roles not revalidated; `disabled` unenforced (CR-05) | **confirmed** (`decode_token` returned claims; `authenticate` ignored `disabled`) | every protected entry resolves the *current* account (`decode_token` → `revalidate_payload`); login refuses disabled accounts; store failure → 503 / WS 1013 |
| `get_current_user()` falls back to `local_admin_user()` | **confirmed**, plus two more fallbacks not in Phase 4.0: the owner-secret and workspace-path resolvers | fail closed when auth is enabled or in production; named system actors for deployment work |
| KB task log stream readable by id (CR-16) | **confirmed** (`stream_task_logs` also created a buffer for any id) | owner-bound; foreign/unknown/ownerless → 404 |
| KB progress WS keyed by bare name (CR-16, "Inferred") | **confirmed by reading** the publisher and the unqualified subscription | channel = catalog path + name; a foreign `task_id` is refused |
| Six reading routes skip the assigned-material rule (CR-17) | **confirmed**: revisions, revision units, media list, media file, EPUB pairings list and delete | all guarded; an AST test fails if a material route lacks the rule |
| Attachment root shared when `chat_attachment_dir` is set (CR-18) | **confirmed** (config-dependent) | the session must belong to the caller's session database when the root is shared |
| All admins share one workspace (CR-19) | confirmed; unchanged | **open owner decision** |
| Phase 4.3 controls (startup gate, WS Origin, exec isolation, provider approval) | — | intact; re-tested (169 passed); a real production-mode boot passes |

New findings: the knowledge-base task-id deduplication key was shared between accounts; the MarginNote 4
device bridge authenticates a device token against the deployment's default (admin) store and is not
bound to an account; `/api/courses` can list and attach resources without the learner allowlist.

### 17.2 What was implemented

* `deeptutor/services/auth.py`: `current_account()`, `revalidate_payload()`, `AuthBackendUnavailable`;
  `decode_token()` now returns the current identity (claims are only verified by `_verify_token()`);
  `authenticate()` refuses disabled accounts. `pocketbase_client.validate_pb_token` distinguishes a
  rejected token from an unreachable backend.
* `deeptutor/api/routers/auth.py`: 401/503 mapping, `ws_require_auth` (4001/1013, Origin check kept),
  `ws_session_valid`; the status endpoint and handoff completion use the same resolution;
  `_install_current_user(None)` is refused when identity is required.
* `deeptutor/multi_user/context.py` and `paths.py`: fail-closed identity, `system_actor`,
  `bootstrap_identity`, `detached_identity`, `revalidated_actor`, `account_active`, strict path/owner
  resolution while serving, `deployment_path_service()` for import-time constants.
* Wiring: the lifespan runs as `system:api-lifespan` and arms strict resolution once ready; the CLI runs
  as `system:cli` and drops it before `serve`; the settings bootstrap runs as `system:bootstrap`.
* Resources: task-stream, task-id and progress-channel binding; owner revalidation of the three KB
  background tasks; cron and web-source scheduler account checks; six reading routes; attachment session
  check; per-message account check on the unified, partner and partner-group sockets.
* No dependency, lock, Docker, compose or schema file was changed; no stored data was migrated.

### 17.3 Test evidence

Commands: `PYTHONDONTWRITEBYTECODE=1 <venv>\Scripts\python.exe -m pytest -p no:cacheprovider -q -rfEsx <files>`
(Phase 3.11 venv, Python 3.12.0, pytest 9.1.1), sequential. Raw outputs are not kept in the repository.

| Group | Files | Exit | Result |
| --- | --- | --- | --- |
| 1 central authentication / user resolution | `test_account_revalidation.py`, `tests/api/test_auth_contextvar.py`, `test_session_handoff.py`, `test_auth_logout_cookie.py` | 0 | 49 passed |
| 2 account disable / delete / demotion / re-creation (`-k` slice across 3 files) | account revalidation, WS authorization, identity isolation | 0 | 34 passed, 49 deselected |
| 3 request-context and background-task identity | `test_request_identity_isolation.py` | 0 | 30 passed |
| 4 KB task stream, progress channels, task operations | `test_kb_task_stream_isolation.py`, `tests/api/test_knowledge_progress_ws.py` | 0 | 29 passed |
| 5 reading ownership and attachments | `test_reading_material_authorization.py`, `test_attachment_authorization.py` | 0 | 65 passed |
| 6 KB / lesson-source / derived content across accounts | `test_resource_authorization_isolation.py` | 0 | 43 passed |
| 7 WebSocket authentication and authorization | `test_ws_account_authorization.py` | 0 | 21 passed |
| 8 Phase 4.3 regression (security, production exec isolation, build egress, containment, release guards) | `tests/services/security`, `tests/services/sandbox/test_production_exec_isolation.py`, `tests/test_production_build_egress.py`, `tests/test_fork_release_containment.py`, `tests/test_release_workflow_guards.py` | 0 | 169 passed |
| 9 focused union of new and changed authorization tests | the 7 new files plus `test_session_handoff.py`, `test_partners_router.py`, `test_knowledge_progress_ws.py`, `test_auth_contextvar.py` | 0 | 283 passed |

Regression sweeps on the final code:

| Sweep | Exit | Result | Classification |
| --- | --- | --- | --- |
| `tests/multi_user` | 1 | 596 passed, 2 failed, 3 warnings | the two `test_kb_move.py` tests also fail on the pristine export (Windows path length, Phase 4.0) |
| `tests/api` | 1 | 1026 passed, 25 failed, 23 skipped, 7 warnings | 16 `test_unified_ws_turn_runtime.py` fail identically on the pristine export; 1 `test_subagents_router.py` is the Phase 4.3 baseline; 7 `test_partners_channel_schema.py` need the uninstalled `telegram` SDK; **1 `test_plugins_router.py` not compared** |
| `tests/app tests/cli tests/config tests/architecture` | 1 | 188 passed, 9 failed, 1 skipped | the 9 `tests/app` failures fail identically on the pristine export; `test_agent_setup` passes (see 17.4) |
| `tests/services` (three optional-SDK modules ignored) | 1 | 5483 passed, 58 failed, 83 skipped, 12 warnings, 22 subtests passed | 46 failures are in files proven identical to the pristine export; **12 in other directories not compared** |
| impacted services/reading/knowledge group (before the last edits) | 1 | 2510 passed, 51 failed, 34 skipped | the 48 non-security failures are the identical id set on the pristine export; 3 `test_production_mode.py` failures came from an import raced against an edit made during the run and pass in isolation (32) |

**Failures are pre-existing where compared (V):** Windows paths, POSIX modes and shell commands, a
case-insensitive filesystem, and missing optional SDKs (`telegram`, `slack_sdk`, `uvloop`). The
repository is **not** claimed to be green.

### 17.4 Regressions found and fixed during the phase

* **CLI `init --home` wrote the model catalog to the wrong root** after the CLI began running as an
  explicit system actor (scope-based admin paths are frozen at import). Fixed: system actors resolve the
  deployment's own re-homeable paths exactly as the implicit fallback did; covered by
  `test_agent_setup.py` and a new test.
* **Server import failed in production mode** when workspace-path resolution was made strict
  unconditionally (settings bootstrap, logging configuration and two import-time constants resolve paths
  before any account exists). Found with a production-mode import probe; fixed by arming strict path
  resolution only once the lifespan reports ready and by routing the import-time constants through
  `deployment_path_service()`.
* **Two existing test fixtures invented accounts** (a handoff fixture and the partner onboarding gate
  test minted tokens for ids that were never in the store). Under the new contract such a token is
  correctly refused, so the fixtures now create real accounts in an isolated store; the assertions are
  unchanged.

### 17.5 End-to-end check: real production-mode boot in an isolated home

A throwaway home (`DEEPTUTOR_HOME` in a temp directory, no project data), `ENVIRONMENT=production`,
auth on, secure cookie, one https origin, explicit bind. The real app started through its lifespan
(strict resolution armed) and a test client logged in as two accounts: 17 of 17 checks passed —
unauthenticated 401, login, authenticated KB/reading lists, non-admin refused on an admin route, unknown
task stream 404, a **disabled account refused on its next call with the same cookie and restored on
re-enable**, a **deleted account refused**, a foreign-Origin WebSocket refused (4003), and an unbound
`get_current_user()` refused; no `MissingIdentityError` appeared in the boot log. Re-run on the final
code after the last edit (plain Python, no pytest needed).

### 17.6 Mutation check (in memory; no file modified)

Eleven controls were disabled in turn and the relevant test file re-run; **11 of 11 mutations were
caught**: revalidation removed (13 failures), login ignores `disabled` (3), identity falls back to admin
(13), strict path resolution off (1), task-stream owner check removed (5), progress channel = bare KB
name (4), task ids shared across owners (6), background owner not revalidated (2), reading assignment
rule removed (16), WebSocket per-message revalidation removed (4), shared-root attachment check removed
(2).

### 17.7 Status against the register (no row rewritten)

| Item | Phase 4.4 evidence | Status |
| --- | --- | --- |
| CR-05 token/role not revalidated, `disabled` unenforced | groups 1–3 and 7; production-mode boot; mutations | **acceptance met for the local account store** (immediate); PocketBase ≤ 60 s; **no server-side token denylist** — logout and password change do not invalidate a token of an active account (needs a token-version field, Phase 4.5) |
| CR-16 task stream and progress channels | group 4; mutations | **acceptance met in the worktree**; task status is in-process memory only |
| CR-17 reading routes skip the allowlist | group 5 (AST guard plus per-route parametrizations) | allowlist on every material route **met**; "revocation removes or hides the copy" **not addressed** |
| CR-18 shared attachment root | `test_attachment_authorization.py`; mutation | met for the shared-root configuration (session ownership); default per-account root unchanged |
| CR-19 shared admin workspace | admins get no implicit access to *user* content (tested); admins still share `data/` | **open — owner decision D-7**; no per-admin split and no impersonation mechanism added |
| CR-06 user deletion leaves data | not addressed (a deleted account is refused everywhere; its data directory remains) | open (Phase 4.5) |
| CR-12, CR-07 | not addressed | open |
| New residuals | MarginNote 4 device tokens not bound to an account; `/api/courses` vs learner allowlist; `/docs` and `/openapi.json` unauthenticated; retained explicit escalations (`get_admin_skill_service`, schedulers' owner contexts, GitHub sync default owner); no per-row ownership metadata | open; AUTHENTICATION_AND_AUTHORIZATION.md section 8 |

### 17.8 Verification blockers (exact)

After the sweeps in 17.3 the session scratchpad (pristine export, scripts, raw outputs) and most of the
Phase 3.11 virtual environment (`Lib/`, `pyvenv.cfg`; pytest and its plugins) were deleted by something
outside this session. No `pytest` exists on the machine's Python 3.12 and this phase forbids installing
packages, so no test could be run after that point. Not done as a result: comparison with the pristine
export of the one `test_plugins_router.py` failure and of 12 `tests/services` failures; a combined sweep of
`tests/runtime`, `core`, `capabilities`, `book`, `agents`, `tools`, `partners`, `integration`, `logging`,
`i18n`, `reading`, `knowledge` (it hit its 40-minute limit and was killed; the per-directory re-run could
not start). The production-boot probe (plain Python) was re-run and passed. The repository is not claimed
green; restoring the environment needs an explicit decision to lift the no-install safeguard.

Release gate: **not cleared** (CR-01, CR-02, CR-04, L-1…L-9, the browser-CDN items, the shared admin
workspace and the persistence/data-model work remain). Nothing in this phase is a claim of legal
clearance or commercial readiness.

---

## 18. Phase 4.4.1 — Authorization stabilization, regression recovery, remaining access-gap closure

Operator documentation: [AUTHENTICATION_AND_AUTHORIZATION.md](AUTHENTICATION_AND_AUTHORIZATION.md), section 10.
All changes are uncommitted (worktree at HEAD `a31d8262…`); nothing was staged, committed, fetched or pushed;
no provider was contacted or approved (the Phase 4.3 approval list is still empty); `develop/` was not
touched; no dependency, lock, Docker, compose, schema or token-format change; no stored data was modified.

### 18.1 Validation environment and re-established results

A disposable venv outside the repository (`--system-site-packages`; pytest 9.1.1 and pytest-asyncio 1.4.0
installed into it only; Python 3.12.0) replaced the environment lost in Phase 4.4. All Phase 4.4 focused
groups were re-run on the final worktree under an isolated runtime home: groups 1–7 and 9 reproduce the
Phase 4.4 counts exactly (49 / 33 slice / 30 / 29 / 65 / 43 / 21 / union **283 passed**), group 8 (Phase 4.3
regression) is **174 passed** (169 + the 5 new docs-policy tests), and the new and related course /
MarginNote suites give 88 passed, 1 xfailed.

### 18.2 Failures that were "unverified" in section 17.8 — now classified (V)

| Item | Result |
| --- | --- |
| `test_plugins_router` (1) | identical failure on pristine `HEAD` |
| 12 uncompared `tests/services` failures | all within a set of 50 failing ids that is **identical** on pristine |
| unfinished `runtime/core/capabilities/book/agents/tools/…` sweep | completed per directory; 65 failing/erroring ids, **identical** on pristine |
| `tests/multi_user` 2, `tests/api` 9, `tests/app` 5 | identical on pristine / missing optional SDKs |
| 9 extra failures seen only on this checkout (`tests/services/session`, `embedding`) and the 16 `test_unified_ws_turn_runtime` failures recorded in section 17.3 | **test-environment artifact**: broad sweeps had written a stale workspace binding into the checkout's default runtime home; they pass under an isolated home. Section 17.3's classification of those 16 as "identical on pristine" is superseded: they are not failures of the code |
| `tests/services/test_courses.py` ordering assertion (one failure inside a combined run) | passes alone on both trees; timer-resolution flake in unchanged code |

**No Phase 4.4 regression was found, so no regression fix was needed.** The repository is not claimed
green: the baseline failures above remain (Windows paths/modes, missing `telegram`/`slack_sdk`/`lark_oapi`,
a pip install inside a plugin test). New finding (test hygiene, not product): the suite writes into the
default runtime home unless `DEEPTUTOR_HOME` is isolated; the polluted `data/` entries were left untouched
because they are stored data.

### 18.3 Access gaps closed in this phase

| Gap (section 17.7 "new residuals") | Now |
| --- | --- |
| `/api/courses` vs learner allowlist | closed: a learning account is offered/attached only resources its policy allows; two-account and admin privacy tests; three mutations caught |
| `/docs`, `/redoc`, `/openapi.json` unauthenticated | closed for production (not mounted under the production policy; development unchanged; offline schema export documented) |
| MarginNote 4 session routes reachable by a learning account | closed (`require_learning_surface`); mutation caught |
| MarginNote 4 device token not bound to an account | **not closed**: needs an owner column on `mn4_devices` (schema) — Phase 4.5; strict-xfail test pins the target behaviour; tokens were verified not to be user credentials and never to reach an account scope |

### 18.4 Register status (no existing row rewritten)

| Item | Status after Phase 4.4.1 |
| --- | --- |
| CR-05 | local-account acceptance met; **token-version revocation implemented in Phase 4.5** (logout and password change invalidate prior tokens; disable does not restore on re-enable) |
| CR-16, CR-17 (allowlist), CR-18 | as section 17.7; focused suites re-run green |
| CR-19 / D-7 shared admin workspace | **open** (owner decision) |
| CR-09 PostgreSQL / migration readiness | **foundation implemented in Phase 4.6** (`dt_accounts`, `0001_accounts`, advisory-lock transactional migrations, account repository, tested against a disposable PostgreSQL 18 database); **production identity integration still pending** |
| Per-row ownership metadata | **not started** (Phase 4.5) |
| CR-06, CR-07, CR-12, CR-01, CR-02, CR-04, L-1…L-9, browser-CDN items | unchanged / open |

Release gate: **not cleared**. Nothing in this phase is a claim of legal clearance or commercial readiness.

## 19. Phase 4.7 — Production deployment, operations, backup, and recovery readiness

What changed (implementation, not documents alone):

| Area | Now |
| --- | --- |
| Health/readiness | `/health/ready` reflects a configured-but-unavailable **required** PostgreSQL service (`503 database_unavailable`), missing schema migrations (`database_schema_missing`), invalid configuration or probe timeout; optional/not-configured states never mask the case or leak URLs/credentials. Recession: verified in `tests/api/test_health_ready_dependencies.py` (5 passed) |
| Backup/restore | New non-destructive operator tool: `scripts/backup_restore.py` (`backup` / `verify` / `restore --dry-run`) over the `data` tree, backed by `deeptutor/services/ops/backup.py`: SHA-256 manifest, integrity verification before any restore, SQLite online-backup snapshots (WAL content test-proven preserved), cache/temp exclusions recorded, staging+atomic rename, explicit refusals (source/destination overlap, overwrite, non-empty destination). 12 tests passed |
| Shutdown | PostgreSQL readiness-probe engine pool disposed at shutdown |
| Operations doc | `docs-for-user/PRODUCTION_OPERATIONS_AND_RECOVERY.md`: persistence/deployment inventory, production config and secret rules, health semantics, migration commands, backup/restore runbook, cross-store consistency limits, blockers |

Not changed / still open (unchanged from earlier phases, do not infer progress):

- PostgreSQL account store still **not** the authoritative identity path (integration plan is a separate decision).
- No lockfile/SBOM — reproducible installations remain an owner decision.
- No TLS at the app boundary: reverse-proxy termination remains the documented deployment contract.
- No built-in log rotation; no metrics/tracing; no external telemetry.
- The Phase 4.3 provider approval list remains empty; execution isolation remains fail-closed without a runner.
- The Artifex/PyMuPDF commercial license purchase remains a recorded **intention**, not a completed obligation.

Phase 4.7 test evidence: see `PRODUCTION_OPERATIONS_AND_RECOVERY.md` §10 — including the
re-run of the Phase 4.5 suites (40 passed) after removing several accidental
compatibility-shim modules from Phase 4.6 (untracked files and alias classes not part of
the designed architecture; removed in Phase 4.7 before any operational change).

## Phase 4.8 — product identity and localization (status)

Customer-facing identity is centralized in `web/lib/productIdentity.ts` and is
not a completed trademark position: the SmartBookTutor name is a working brand,
no ownership or clearance is claimed, and required upstream attribution
(`LICENSE`, `THIRD_PARTY_NOTICES.md`, the "Based on DeepTutor (HKUDS)" notice)
is retained. Internal package names, API paths and `deeptutor-*` storage keys are
deliberately unchanged.

Localization is **partial** and is not presented as complete: `fa-IR`, `de-AT` and
`en` are supported with `en` as the explicit default and single fallback, the
interface language is persisted independently of the model output language, and
Persian RTL is implemented at document level.

Measured coverage after Phase 4.8.1: Persian carries **1,449 of the 3,932 distinct
keys the UI references (36.9%)**, i.e. 1,450 of 5,524 catalog values. Chat (98.6%),
immersive reading (99.6%), learning (100%), courses/quiz (100%), auth (100%) and
the shell (100%) are localized; space (25.8%), partners (18.9%), knowledge bases
(18.4%), notebooks (18.4%), co-writer (14.8%), settings details (14.5%), research
(14.5%), admin (11.4%) and memory (9.1%) still render English for most strings.

`de-AT` is **not** a distinct dialect translation: it differs from `de` in exactly
one catalog value (`Schulstufe` vs `Klassenstufe`) plus `Intl`-driven formats such as
`Jänner`; the rest is standard German, which is natural in Austria. This is stated
rather than dressed up as an Austrian localization.

128 physical direction utilities in 55 files of the localized workspaces were
replaced with logical equivalents (identical LTR rendering), and region-qualified
`Intl` formatting was fixed — `fa-IR` and `de-AT` previously fell through to
`en-US`, so Persian dates were formatted in English.

Residual risks for a commercial release, unchanged in character: the four localized
workspaces were verified by source-level and DOM-contract tests only — **no
frontend build, typecheck, lint or browser rendering check could run** in this
environment (`node_modules` absent, `pytest` absent), so RTL is not visually
verified and the Phase 4.3/4.4 regressions were not re-run. Persian also has no
quiz-judge prompt, so AI quiz feedback falls back to English by design. The full
matrix, RTL inventory and exact test evidence live in
`PRODUCT_IDENTITY_AND_LOCALIZATION.md`.

Not implemented in this phase (unchanged from the roadmap): subscription or
license purchase and any payment provider, parent/guardian dashboard, adaptive
learning, and educational video generation. No database schema, authentication
semantics or provider-approval policy was changed; the Phase 4.3 provider
approval list remains empty.

## Phase 4.9 — subscriptions, entitlements and the payment boundary (status)

Full detail: `SUBSCRIPTIONS_AND_ENTITLEMENTS.md`.

**Reused, not replaced:** the existing JSON account store
(`deeptutor/multi_user/identity.py`, stable `u_<hex>` ids), `require_auth` /
`require_admin` / `require_learning_surface` from
`deeptutor/api/routers/auth.py`, `decode_token()`'s per-request account
revalidation, the per-account JSON + atomic-write + file-lock pattern from
`multi_user/grants.py`, and `audit.log_admin_action()`. No second identity
system, no new dependency, no schema change and no authentication-semantics
change was introduced.

**Added (verified):** `deeptutor/commerce/` (catalog, models, store, service,
checkout boundary), `deeptutor/api/routers/commerce.py` with nine endpoints,
`web/lib/commerce-api.ts`, `web/lib/commerce-display.ts`, and three screens
(`/plans`, `/subscription`, `/admin/subscriptions`).

**Entitlement authority:** one JSON document per account under
`data/system/commerce/entitlements/<account-id>.json`, addressed only by the
immutable account id, compared against the owning file on read, written under a
thread + OS file lock. Effective status is derived per request
(`pending|active|expired|cancelled|revoked`), so expiry needs no scheduler.
Unreadable records raise and are treated as **denied**, never as unpaid.

**Enforcement:** `evaluate_feature()` exists and fails closed, but **no route is
gated**. With no approved plan the gate reports `not-enforced`, which preserves
existing availability instead of inventing a paywall.

**Checkout — blocked, and reported as blocked.** `POST /api/commerce/checkout`
returns `503` with `catalog-unconfigured` or `provider-not-approved`; no provider
SDK was added; `POST /api/commerce/webhooks/{id}` refuses unknown providers
(`404`) and unverified events (`400`) and cannot grant access from request JSON.
Owner decisions still required: provider and hosted checkout, plan
names/features, prices/currency/interval, recurring vs one-time, cancellation and
grace policy, refunds/invoices/taxes (VAT), customer-facing legal terms, and
which role administers grants.

**Against §6 (persistence).** No PostgreSQL work was required or performed, and
this phase does not present JSON as a multi-node authority: accounts and
entitlements share one single-node store by design, and a multi-node deployment
needs a transactional store for both. The unresolved local `pg_hba.conf` restart
therefore blocked nothing here, and no database-dependent test was run.

**Against §4 (authorization).** Commerce is authenticated but deliberately not
behind `require_learning_surface` (that guard default-denies unmapped paths and
would lock a restricted learner out of their own subscription). Cross-account
reads are impossible by addressing; a cross-account revoke returns `404`. A
disabled account loses access via the existing token revalidation.

**Evidence.** 31 backend tests (entitlement lifecycle, isolation, fail-closed,
webhook verification/idempotency, admin authorization, pagination, audit) and 79
existing locale tests pass under a pytest-compatible harness because `pytest` is
not installed here; `i18n_parity` exits 0; 7 frontend unit tests pass. **Not run:**
`pytest`, typecheck, lint, production build, vitest, Playwright and the Phase
4.3/4.4 regressions — `node_modules` and `pytest` are absent and nothing was
installed. The new `.tsx` screens are therefore not typechecked, and the
Phase 4.8.1 browser RTL check remains outstanding.

**Not implemented (unchanged):** no subscription was sold, no invoice, refund or
tax logic exists, and no parent/guardian dashboard (4.10), adaptive learning
(4.11) or educational video (4.12) was built. The Phase 4.3 provider-approval
list remains empty, the production `PyMuPDFTextBackend` default is unchanged, and
the PyMuPDF/Artifex licence decision remains with the owner.

## Phase 4.10 — Parent/guardian dashboard (partially complete)

**What this phase adds to the readiness picture.** A second account role now has
consensual, scoped read access to a learner's *learning state*, with its own audit
trail. That is a new data-sharing surface, so it is documented as one rather than
folded into the admin story.

**Against §4 (authorization).** Access requires an `active` relationship record.
A guardian request alone authorizes nothing: the record is `pending` until the
learner submits a single-use code from their own session. Every dashboard endpoint
re-derives the actor from the session, resolves the learner from the path, and
checks the relationship and its scope per request, so revocation takes effect on
the next call without a cache or a token to invalidate. Cross-account attempts,
including changing the learner id in the URL, return `403`; another account's
relationship id returns `404`; a disabled learner returns `409` only *after* the
scope check, so it cannot be used to probe account state. The new endpoints
deliberately have **no administrator bypass** — an operator keeps the existing
account report instead of gaining a quiet window into learner activity.

**Against privacy expectations.** The progress endpoint reads inside the learner's
identity context and returns counts, statuses and timestamps only. Chat titles,
message text, journal notes, insight bodies, uploaded documents and knowledge-base
contents are never returned. Feedback is a bounded text record (2,000 characters,
no attachments, no delivery channel) that cannot alter scores, mastery or
conversation history. Audit entries carry ids and counts, never the invitation
code or the note text.

**Against the "no fake capability" rule.** No legal guardianship verification is
claimed or implied: a code proves two accounts agreed, nothing more. Goal setting,
blocking a learner, locking an account and content monitoring were **not**
implemented, because no approved policy or enforcement path exists for them. The
materials and restriction controls shown on the page already existed and are
enforced server-side by the learning policy; they were re-tested, not re-invented.

**Evidence.** 14 new backend tests (consent, single-use and expired codes,
attempt cap, self-link and account-probing, revocation, IDOR, admin bypass,
disabled learner, deletion cleanup, audit hygiene, feedback ownership and
retention, storage failure) plus the 7 pre-existing guardian tests and 91
authorization/identity/preset tests pass under a pytest-compatible harness
because `pytest` is not installed here. `i18n_parity` exits 0; 79 locale tests and
21 frontend unit tests pass. **Not run:** `pytest` itself, typecheck, lint,
production build, vitest, Playwright, and any browser or RTL rendering of the new
`/guardian` page — `node_modules` and `pytest` are absent and nothing was
installed. `test_learning_surface_map.py`,
`test_resource_authorization_isolation.py` and `test_account_revalidation.py`
need fixtures the stand-in harness does not provide, so they were not executed and
no result is claimed for them. The unresolved PostgreSQL `pg_hba.conf`/`trust`
follow-up still blocks database-dependent work; this phase needed none.

**Not implemented (unchanged).** No subscription was sold, no checkout exists, no
invoice/refund/tax logic, no adaptive learning (4.11), no educational video
(4.12), no legal guardian verification, and no parental control that restricts an
account. The Phase 4.3 provider-approval list remains empty, the production
`PyMuPDFTextBackend` default is unchanged, and the PyMuPDF/Artifex licence
decision remains with the owner.

## Phase 4.11 — Adaptive learning: commercial and release position

**Nothing in the commercial position changed.** This phase added no payment
provider, no plan, no price, no currency, no billing interval, no checkout, no
invoice, no refund or tax rule, and no entitlement. Checkout remains closed with
the same explicit unavailable state recorded in
`docs-for-user/SUBSCRIPTIONS_AND_ENTITLEMENTS.md`, and no capability is gated
behind a payment.

**What was added, and what it costs to operate.** The adaptive engine is a
deterministic ruleset over local records: no model call, no external service, no
per-recommendation spend and no vendor dependency. Its persistence is one small
JSON document per learner under `data/system/adaptive` (bounded at 50
recommendations and 100 dismissals), so the operational surface is the same file
tree already backed up and restored by the production runbook. Recommendations
are read-only over the learning store; the engine cannot rewrite a grade, an
attempt, a mastery value or a lesson record.

**Not claimed.** No pedagogical or clinical efficacy claim is made, and the
product does not describe the feature as machine-learning-powered. Threshold
tuning (the mastery gate, the +0.05 outcome band, the 48h dismissal cooldown, the
7-day expiry) is a product decision for the owner and would need evidence this
phase cannot produce.

**Verified in this phase** (under a pytest-compatible harness because `pytest` is
not installed): 19 new adaptive tests covering the rules, determinism, dismissal
scope, lifecycle transitions, completion-by-evidence, measured outcomes,
cross-account 404s, guardian-focus revocation, an unchanged learning store,
corrupted-store 503 and deletion cleanup; the 21 pre-existing guardian tests
unweakened; a 143-test
auth/identity/commerce batch; 50 locale tests; `i18n_parity` exit 0; and 31
frontend node tests (10 new). **Not run:** `pytest` itself, typecheck, lint,
production build, vitest, Playwright, and any browser rendering of `/adaptive` —
`node_modules` and `pytest` are absent and nothing was installed.

**Unchanged blockers.** The owner's provider/plan/price/tax/legal decisions, the
guardian-verification and young-learner consent policies, the PostgreSQL
`pg_hba.conf`/`trust` restart follow-up, and the separate PyMuPDF/Artifex licence
decision all remain open. No release was published, nothing was staged or
committed, and Phase 4.12 was not started.

## Phase 4.12 — Personalized educational video: commercial and release position

**Nothing in the commercial position changed.** No payment provider, plan, price,
currency, billing interval, checkout, invoice, refund rule, tax treatment or
entitlement was added, and no capability is gated behind a payment. The Phase 4.9
gate is untouched: checkout stays closed with the same explicit unavailable
state.

**Operating cost today is zero, and not by accident.** The script and storyboard
are composed locally and deterministically — no model call, no external service.
Narration and scene generation are the only billable stages and both are blocked
before any request is constructed: the external-provider allowlist is empty
(`approved_providers() == frozenset()`), no TTS or image provider is configured,
and no price table exists, so `pricing_unverified` and `budget_unconfigured`
block a request even if a provider were configured. This is the deliberate shape
of the phase: spend cannot start until an owner decision and a verified price
table exist, and an existing subscription is never read as permission to spend.

**Storage and retention.** One bounded JSON document per account under
`data/system/video_jobs` (50 jobs) plus that account's own
`lesson-video/<job-id>/` directory. Deleting a job removes its record and media
and leaves the lesson, its sources and every mastery record untouched; deleting
an account removes its store. No new database, queue, scheduler or dependency was
introduced — the store reuses the lock-and-atomic-replace pattern already used by
the guardian and adaptive stores, and no Python or npm package was added.

**Deployment prerequisite, not a purchase.** Media assembly needs `ffmpeg` and
`ffprobe` on the host. They are **not** installed here and were not bundled or
installed by this phase; the readiness report names them and the interface offers
the script instead. Whether a host carries them is a deployment decision.

**Rights, as a commercial question.** Each source carries one of three rights
states with a basis code, and only an explicit uploader/operator clearance reads
as `verified`; an unreadable claim stays `unchecked`. A restricted source blocks
both approval and generation. `rights.require_verified` lets an operator make
`unchecked` blocking. This does not grant the company any right it does not have,
and the product does not describe generated media as copyright-free.

**Provenance and artifact integrity.** Approval and generation both re-read the
lesson's current material. A source the script used that has been detached or
made unreadable blocks with `source_unavailable`; a quotation whose span no
longer matches the current text blocks with `source_changed`; refreshed rights
are fed back into the policy validator rather than trusting the draft's snapshot.
Before a job can be marked `ready`, the store re-derives the file's byte length
and SHA-256 and requires them to match the validated facts, with a finite positive
duration and a 64-character hexadecimal digest. A plan, storyboard or stale file
cannot be published as a video.

**Not claimed.** No video was generated. No provider, model or licence was
approved. No price, quota or subscription term was invented. The pipeline does
not convert a script, storyboard or job record into a deliverable, and the
interface never shows a video that does not exist.

**Verified in this phase** (`pytest` is absent, so the Python suites ran under
`tests/local_harness.py`): 66 Python tests (19 plan, 19 policy, 10 assembly, 18
HTTP/store); the 41 adaptive+guardian regression tests unweakened; `compileall`
clean; 11 `/api/learning-video` operations across 9 paths in the OpenAPI schema;
`i18n_parity` exit 0 after the Phase 4.12 keys were added to all seven catalogs
(de 95.8%, de-AT 95.7% against a 95.0% floor; fa-IR 55.1%; pl 96.8%; uk 97.4%;
zh 98.7%); 34 locale tests passed with 8 parametrized ones unrunnable under the
harness; and 16 frontend node tests (11 display + 5 German locale quality).
`tsc --noEmit` reports **0 errors** and `scripts/build.mjs` passes, with
`/learning-video` prerendered as static content. ESLint passed on the Phase 4.12
files. **Not run:** `pytest`, vitest, Playwright, any browser rendering, and any
real `ffmpeg` encode.

**Earlier baseline defects are closed.** The first Phase 4.12 pass found four
real page errors from Phases 4.10 and 4.11 — `/adaptive` read a `confidence` field
the store never persisted, and `/guardian` referenced an undefined `isAdmin` — plus
two missing `rehype-katex` declarations. They were fixed and verified as recorded
in `docs-for-user/ADAPTIVE_LEARNING.md` §9. The commercial consequence changed
accordingly: a production build now passes, so the video page is typechecked and
build-verified, though still not browser-rendered.

**Open owner decisions specific to this phase.** Approve (or refuse) a
text-to-speech provider; approve (or refuse) an image-generation provider; decide
whether to install `ffmpeg` on production hosts; supply a verified price table
and a per-job budget ceiling if paid generation is wanted; and decide the rights
policy for learner-uploaded material. Engineering-side, the media runner that
calls the approved providers and `assemble()` is the next step and does not exist
yet. No release was published, nothing was staged or committed, and Phase 4.13
was not started.

## Phase 4.12.1 — recovery run: commercial position

**No commercial fact changed.** No payment provider, plan, price, currency, billing
interval, checkout, invoice, refund rule, tax treatment or entitlement was added, and no
capability was placed behind a payment. The Phase 4.9 gate is untouched. No external
provider was added to the production allowlist, so the deny-by-default egress policy is
exactly as it was.

**Spend: zero.** The only outbound calls were free model completions, free listing
endpoints and one free (failing) embedding probe. No paid request was made, so the
reported USD 5 balance was not drawn down; that figure could not be re-verified from the
application, so it is recorded as *untouched, not reconciled*. The per-job video ceiling
of USD 0.50 was never tested because no job was submitted — the provider listing carries
no price field, and an unknown price means no request.

**Localization, as a commercial question.** Persian is the market-facing language and it
was measurably broken: the five surfaces the owner reported are now at 98.7–100% of the
keys they reference, `pl` and `uk` no longer have a 70-key hole that would have shown
English to Polish and Ukrainian readers in settings, and the German picker no longer
lists Austrian German twice instead of Persian. The parity numbers quoted in the Phase
4.12 section above were taken before this repair — `pl` and `uk` are now 97.8% and 98.4%,
and Persian is 58.4% overall with the 26% floor unchanged.

**Release-gate reality, measured now.** The frontend chain was executed rather than
assumed: `typecheck` 0 errors, `lint` 0 errors (50 warnings), `build` passes,
`perf:check` inside every budget, `architecture:check` clean, `test:node` 1,377 passing.
Two things still block a clean `npm run check`:

1. `test:unit` — **12 pre-existing failures** in `markdown-math-renderer.spec.tsx` and
   `learner-card-math.spec.tsx` (KaTeX produces zero `.katex` nodes, i.e. maths does not
   render at all in those paths), `history-session-search.spec.tsx`, and
   `subagent-grok-settings.spec.tsx`. None of these files was touched by this run; they
   are inherited defects from earlier phases and are **commercial blockers**: a product
   that cannot render a formula cannot ship to a maths learner.
2. `contracts:check` — fails only because the generator writes LF while this checkout is
   CRLF. Regenerating produced a zero-line semantic diff and `git` saw no change, so this
   is a Windows checkout artefact, not schema drift; it will pass on a normal CI checkout.

**Provider viability is now a commercial risk, not a preference.** The configured free
chat model returned HTTP 429 on all twelve attempts across two runs, while other free
models answered normally; the configured embedding model is not served by OpenRouter at
all (unlisted in `/models`, `POST /embeddings` → HTTP 504). A product whose retrieval
depends on a model the provider does not host is not deployable as configured, and
switching the embedding model requires a re-index — an owner decision with cost and
privacy consequences, not a config edit.

**Rights, privacy and data handling are unchanged.** No real customer material, learner
record or uploaded document was sent to any free endpoint; the evaluation used six
synthetic Persian prompts and a synthetic water-cycle passage. No new provider was
approved, so no new data-processing agreement is implied. The lesson-video pipeline still
refuses to generate without an explicit rights decision, and no price, quota or
subscription term was invented anywhere in this run.

**Open owner decisions after this run.** Whether to change the default chat model on
one six-case sample; whether the free tier is acceptable for product traffic at all;
how to resolve the embedding model (with a planned re-index); whether to approve a
narration/visual provider and install `ffmpeg` so the video half can exist; who fixes the
four pre-existing frontend defects above; and whether the remaining untranslated
surfaces (knowledge bases, memory, notebooks, co-writer, admin) are in scope for this
release.

## Phase 4.12.2 — stabilization, embedding recovery and a real video clip

**Commercial facts: unchanged, except one measured charge.** No plan, price,
currency, billing interval, checkout, invoice, refund rule, tax treatment or
entitlement was added; no capability was placed behind a payment; the Phase 4.9
gate is untouched. No provider was added to the production allowlist
(`approved_providers()` is still empty), so deny-by-default egress stands.

**Spend, measured rather than assumed.** This is the first phase in which the
account was reconciled against the provider rather than the app's settings:

| Fact | Value |
| --- | --- |
| Balance check before any paid call | `/api/v1/credits` → total 10, used 7.736909, remaining **USD 2.263091**; key limit remaining USD 2 |
| Free model work | embeddings (`nemotron-3.5-embed-1b:free`, `cost: 0`) and chat samples — **USD 0** |
| Paid requests made | **1** — one 2-second, 480p text-to-video clip |
| Charged | total usage 7.736909 → 7.776909 = **USD 0.040000**, equal to the pre-computed estimate (2 s × USD 0.02/s) |
| Phase budget | ceiling USD 0.50 per video and USD 5 total — **met with USD 0.04 spent** |
| Balance after | **USD 2.223091** |

The published SKU read before submitting was
`cents_per_video_output_second_480p: "2"`; no price was inferred, and no second
submission was made after the job completed.

**What is now commercially real.** A learner can reach `/learning-video`, and a
job that passes every policy gate can produce an actual, validated, playable
artifact. The artifact is a **single clip of one grounded scene**, and the record
plus the interface say so (`artifact.clip_only`, `status_reason_key: "clipOnly"`).
No narrated multi-scene lesson is produced, because TTS and image providers are
unconfigured and `ffmpeg`/`ffprobe` are absent. The price gate refuses before
submission when the model is not in the live catalog, when no per-second price
exists for the requested resolution, or when the clip would exceed USD 0.50.

**Release-gate reality, measured now.** `typecheck` 0 errors, `lint` 0 errors
(50 warnings), `test:unit` **787/787**, `test:node` **1,385/1,385**,
`i18n:check` OK, `architecture:check` clean, `contracts:check` OK, `build` OK.
Two inherited items remain, and neither is fixed by weakening a check:

1. **`perf:check` fails one route** —
   `/learning/reading/[workspaceId]/sessions/[sessionId]` ships 1,594 KB against a
   1,160 KB budget. The reading components carrying that weight were already
   modified in this worktree before this phase; this phase did not touch them and
   did not raise the budget. A release needs that route back under budget.
2. **`/kanban` still renders its board columns in English** in `fa-IR` — the
   earlier "Kanban 100%" was a property of the source scan, not of the page. For a
   Persian-first release that surface needs its literals moved into the catalogs.

**Data processing and rights.** Nothing private left the machine: the embedding
evaluation used seven synthetic Persian passages and six invented queries, and the
video prompt was built from one synthetic Persian sentence with a placeholder
source id. The clip carries the provider's own audio track — **it is not narration
of the approved script** — and the documentation says so rather than implying a
narrated lesson. The lesson pipeline still refuses to generate without an explicit
rights decision, and no licence, quota or subscription term was invented.

**Provider approval is still an owner decision.** The video profile
(`openrouter-video-lite`) was added to this development checkout's model catalog
so the runner could be exercised, but that is configuration, not approval: a
production deployment refuses `videogen:openrouter` until an operator adds it to
`DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS` after reviewing its data-processing terms
and regional routing.

**Open owner decisions after this run.** Whether to approve a narration and a
visual provider and install `ffmpeg` (the three gates between "clip" and
"lesson"); whether the free embedding route is acceptable for production
retrieval given its privacy and in-region characteristics, and when to schedule
the re-index that a model change requires; whether the `/kanban` literals and the
reading-route bundle belong in this release; whether to change the default chat
model on the existing sample; and who owns the four inherited frontend defects
that this phase has now closed (all four are fixed and re-run).

## Phase 4.12.3 — recovery run: commercial position

**No commercial fact changed.** No plan, price, currency, billing interval,
checkout, invoice, refund rule, tax treatment or entitlement was added, and no
capability moved behind a payment. No provider was added to the production
allowlist: `approved_providers()` is still empty, so the deny-by-default egress
policy is exactly as it was.

**Spend: zero, and verified as zero.** This phase made no provider request of any
kind. Balance reconciliation was therefore not needed; the previously recorded
USD 2.223091 remaining is untouched by this run, and it was not re-read.

**The release gate is now green except for what no code can fix.** All nine route
budgets pass (`perf:check`), `contracts:check` passes on Windows, and the full
frontend chain is clean: `typecheck` 0, `lint` 0 errors / 50 warnings,
`test:unit` 787/787, `test:node` 1,390/1,390, `i18n:check`, `architecture:check`,
`build`. The route-budget failure that was the last mechanical blocker is gone
(1,594 KB → 1,148 KB, budget unchanged).

**Video: the pipeline exists, the media still cannot.** Per-scene narration,
per-scene stills and FFmpeg assembly are implemented, gated and tested; the
deployment still has no TTS provider, no image provider, no `ffmpeg`/`ffprobe`
and no verified per-unit price, so the runner blocks before spending and no
narrated lesson can be produced. What ships today is the *script* (grounded,
reviewed, rights-checked) and, when a text-to-video provider is configured and
approved, one labelled `clip_only` shot. A product cannot be sold on the script
alone, and nothing here pretends otherwise.

**Localization, as a commercial question — corrected.** The Persian catalog's
"100% coverage" of Kanban was a key-count, not a value-count: fourteen Persian
values were the English strings, so a Persian buyer saw English board columns.
That is fixed and now guarded by a value-level test. But the same test class
shows the wider picture honestly: **2,485 of 5,998 Persian values (41%) are still
byte-identical to English.** Persian is the market-facing language, so this is the
largest remaining commercial gap in the product — and it is translation work with
a reviewer, not engineering. Quoting a per-surface percentage without the
value-level method is what allowed the gap to survive two release checks.

**Rights, privacy and data handling are unchanged.** No customer material, learner
record or uploaded document left the machine; every test used synthetic fixtures
(a two-scene algebra plan, generated WAV/MP3 frames, a one-pixel PNG, an ISO-BMFF
stub). No new data-processing agreement is implied by this phase.

**Open owner decisions after this run.** Approve a narration provider and a visual
provider and install FFmpeg/FFprobe (the three gates between "clip" and "lesson");
publish a verified per-unit price so a lesson can be costed before it runs; decide
whether the ~2,485 English-valued Persian strings are in scope for this release;
and decide who reviews narration before it reaches a learner.

## Phase 4.12.4 — narration, visuals and a licence-clean encoder (commercial position)

**Two of the three gates from 4.12.3 are now closed; the third is a procurement
decision, not an engineering one.**

*Encoder — closed, and now a licence asset.* A verified **LGPL v3** FFmpeg
(`n9.0.2-36-g6882969ce9-20261025`) is installed, with `--enable-gpl` and
`--enable-nonfree` absent and libx264/x265/xvid disabled; the output pair is
WebM/VP9/Opus, neither of which carries the GPL obligation AVC/HEVC encoders
would. The GPL build already on `PATH` is detected and **refused**, so the
pipeline cannot silently encode with a binary the product may not ship. This is
the difference between "we have a video pipeline" and "we have a video pipeline
whose output we are allowed to distribute"; the distribution obligations
(corresponding source, relinking, notice) are recorded in
`FFMPEG_BUILD_PROVENANCE.md` and still need counsel. The Windows installation
proves nothing about a container image — that work is unstarted.

*Visuals — closed.* Scene diagrams are rendered locally with Pillow. No external
image vendor is integrated, approved, or billed, and no learner content leaves
the machine for illustration.

*Voice — open, and it is the commercial blocker.* The Azure Speech adapter, the
provider-independent contract, per-account caching and the fail-closed price gate
are implemented and tested. What does not exist is a **resource**: no key, region,
pilot enablement or budget. The live pilot therefore never ran and **zero
characters were billed**; the USD 5 OpenRouter credit is not an Azure budget and
was not touched. There is no Persian voice installed on this machine either (only
en-US and de-DE), so Azure is the only Persian path — meaning **the product still
cannot produce the thing it sells: a narrated Persian lesson.**

*What a rehearsal does and does not prove.* The pipeline ran end to end on a
synthetic three-scene Persian lesson and produced a genuine WebM (VP9 + Opus,
21.673 s, 335,307 bytes) with `validation_level: ffprobe` and
`streams_verified: true`. The narration track in it is a **tone**, recorded as
`narration_synthetic: true`. Assembly, duration synchronisation, artifact
validation and private publication are all real; the voice is not. Any report
that treats that artifact as a narrated lesson would be overstating the product.

*Pricing position.* Azure bills speech **per character**. The list price recorded
is USD 15 per 1M characters for Standard Voice Neural (real-time and batch), read
from the official Azure pricing page on 2026-10-26, which also confirms the F0
allowance of 0.5M neural characters per month. At that rate the rehearsal lesson
(372 characters, 3 scenes) estimates at **USD 0.0056**. The free allowance is not
subtracted, because it is shared across every use of the resource. A negotiated
rate is set through `DEEPTUTOR_AZURE_SPEECH_USD_PER_MILLION_CHARS`; an unknown
price refuses the job rather than costing zero.

*Rights, privacy, data handling.* Every artefact in this phase used synthetic
content: a synthetic fractions lesson, a synthetic 20-sentence Persian corpus,
locally drawn diagrams. **No book passage, no learner record and no personal data
was sent anywhere.** The pilot is not blanket approval to process licensed book
text through Azure; that needs a data-processing agreement and a rights basis per
source, which the code already enforces through the rights gate but which no
human has yet reviewed for a real title.

*Interface.* Three narration states (`pilotDisabled`, `budgetUnconfigured`, and a
newly discovered `invalidConfiguration`) had no localized text and rendered as
"Unavailable"; all three now have their own sentence in all eight locales. A
malformed region previously produced `enabled: false` with an empty reason — a
configuration mistake presented as an outage. `i18n:check` passes with `fa-IR`
at 59.1%.

**Open owner decisions after this run.**

1. Create the Azure Speech resource (EU region), supply the key through the
   environment or secrets store, and confirm the per-character rate, the
   data-processing terms, and the budget ceiling for the pilot.
2. Have someone listen to all 20 sentences on **both** voices and choose one;
   nothing in this phase ranks them, because no audio exists.
3. Record the FFmpeg archive URL, and obtain legal sign-off on the LGPL v3
   distribution model — plus decide how the container image obtains an equivalent
   build.
4. Publish a per-lesson price ceiling in settings, which is what turns
   `pricing_unverified` into a runnable job.
5. Decide who reviews narration before a learner hears it.

**Verdict for this phase: partially complete.** Two workstreams (encoder,
visuals) are done and verified; the voice is implemented but unreachable without
a resource and a budget that only the owner can authorise. The narrated lesson
remains unproduced.

## Phase 4.12.5 — the narrator is now a decision, and provenance is proven

**The commercial blocker is unchanged: there is still no Azure resource.** All
four settings remain absent, so no pilot ran and **zero characters were billed**.
The one thing that changed is that the product can no longer *pretend* to have
answered the question.

*The silent default is gone.* `_pilot_voice()` used to fall back to
`FA_IR_VOICES[0]`, which meant a shipped lesson would be spoken by Dilara because
she sorts first — not because anyone chose her. For a product whose selling point
is narration quality, an unowned voice is a commercial risk: it obscures whether
the voice was evaluated at all. The narration stage now reports
`voiceNotSelected` until `DEEPTUTOR_AZURE_SPEECH_VOICE` is set, and the lesson
pipeline refuses to build a narrator without it. The state is distinguishable from
`notConfigured`, `pilotDisabled` and `budgetUnconfigured`, so support can tell
"nobody bought the resource" from "we are waiting on a listening decision".

*The pilot costs about four cents.* `--estimate-only` puts the complete
20-sentence, two-voice run at **USD 0.0429** for 2,860 characters at the listed
USD 15/1M. Cost is not what is blocking the pilot; procurement of the resource is.
That is worth stating plainly to whoever funds it.

*FFmpeg provenance is no longer an open item.* The previous report could only say
"the archive came from something like the BtbN lgpl-shared line". It is now
resolved by evidence rather than resemblance: the installed binaries were matched
byte for byte against the archive in the immutable tag
`autobuild-2026-10-25-13-00`, whose asset name carries the same
`n9.0.2-36-g6882969ce9` version string, and whose build-date stamp (`20261025`)
matches the binary's own. The archive hash, size and exact URL are recorded in
`FFMPEG_BUILD_PROVENANCE.md`. Two corrections came with it: the previously
recorded archive hash described a file that no longer exists on disk and has been
withdrawn, and the documentation now warns that `latest` is a *rolling* tag — a
provenance record pointing at it describes a different binary the next day. For a
licence whose obligations attach to a specific build, that distinction is the
difference between an auditable supply chain and a plausible one.

*Still open, and still the commercial blocker.* A learner cannot be sold a
narrated Persian lesson until someone creates the resource, listens to both
voices, and picks one. The engineering is now shaped so that this is the only
thing standing between the pipeline and a real lesson.

**Open owner decisions after this run.**

1. Create the Azure Speech resource (EU region) and supply the key; set the pilot
   switch and a ceiling.
2. Run the pilot, listen to both voices, and set
   `DEEPTUTOR_AZURE_SPEECH_VOICE`. Nothing ships until this exists.
3. Obtain legal sign-off on the LGPL v3 distribution model now that the build is
   identified, and decide how a container image obtains an equivalent build.
4. Confirm the per-character rate and the data-processing terms for the specific
   subscription before any real lesson text is sent.

**Verdict for this phase: blocked on procurement.** The blocking item is a
resource and a listening decision, neither of which is engineering, and neither of
which was faked to close the phase.

## Phase 4.12.7 — three narrators recorded, still nobody to pay for them

**The listening decision is made; the resource still is not.** The owner selected
`fa-IR-DilaraNeural` and proposed `de-AT-IngridNeural` and `en-US-JennyNeural`, so
the product now has a recorded narrator per narrated locale instead of an export
that had to be remembered. That removes an operational footgun and adds no
revenue: all four Azure settings remain absent from the process, from both
persisted registry scopes and from any `.env`, so **no request was made and zero
characters were billed**.

The commercial position is therefore unchanged and slightly sharper. The cost of
the new plan — 26 requests, 1,806 characters, both sample sets included — is
**USD 0.0271** — under three cents. Procurement is not a cost problem; it is a
missing-credential problem, and no amount of engineering moves it.

*What the mapping buys that an export did not:* a locale with no decision fails
visibly. `de` is intentionally unmapped — German and Austrian German are different
voices — so a German learner's request reports `voiceNotSelected` naming `de-AT`
rather than being spoken to in a dialect nobody approved. A wrong-language
override is refused instead of used, and an override for one language no longer
withdraws the narrator for the others.

*Two defects fixed, both of which would have shipped silently.* Readiness resolved
the recorded default while the job router read the raw setting, so a deployed
stage could say "approved" with a narrator the job could not construct. And voice
availability was assumed from documentation; it is now read from the resource's
own catalog, with `missing` and `locale_mismatch` as separate answers, before any
billable request.

*Quality is still unmeasured.* No sample exists for any of the three recorded
voices, because no request could be made. The three defaults are **product choices for
locale compatibility**, not evidence that the voices sound good, and no public
popularity ranking of Azure voices exists to appeal to. The first paid minute of
this resource buys the evidence, not the code.

**Open owner decisions after this run.**

1. Put `AZURE_SPEECH_KEY` and `AZURE_SPEECH_REGION=swedencentral` into the
   environment the pilot actually runs in — a portal key is not a configured
   process.
2. Run `scripts/azure_speech_pilot.py` (USD 0.0271) and listen to all three
   voices; confirm or replace the two proposed defaults.
3. Decide whether German narration needs its own `de-DE` voice; until then `de`
   reports `voiceNotSelected` by design.
4. Legal sign-off on the LGPL v3 distribution model and a container-image build
   strategy — unchanged from the previous phase.
5. Confirm the per-character rate and data-processing terms for this specific
   subscription before any real lesson text is sent.

**Verdict for this phase: partially complete.** The mapping, the regional check,
and the pricing are implemented and tested; the live pilot remains **blocked on a
credential that has never been present in the execution environment**, and no
voice was evaluated.

## Phase 4.12.6 — the credential is still not here, and that is now a measured fact

**The resource the owner describes does not exist in any environment this project
can reach.** `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION`, the pilot switch and the
budget were checked in three places without printing a value: the running
process's environment, the persisted `User` scope and the persisted `Machine`
scope. All absent in all three, and no `.env` or settings file exists to supply
them — the config path is `os.environ` only. That converts a recurring "nobody has
configured it yet" into a specific, reproducible finding: the key was never
persisted on this machine, so no amount of restarting the application would have
found it. **Zero requests, zero characters billed.**

*What was done with the time instead.* The complete 40-request pilot was executed
against a local stand-in endpoint — no Azure, no cost — and passed: 40/40 files,
correct path, headers and SSML on every request, both voices, a page with 40
players and no network reference. The value is narrow but real: the operator's
single billable run is no longer the first time this code executes. It is also
not evidence of anything about Azure, and the artefacts are explicitly not a
listening comparison.

*Two commercial-safety fixes, both found by that rehearsal.*

1. **The pilot can no longer be over-budgeted by accident.** The declared ceiling
   is USD 0.10 total; the runner trusted the configured number while the script's
   example said `1.00`, i.e. a copied example would authorise 23× the ceiling for a
   run costing four cents. The ceiling is now a hard clamp that a configured value
   can only lower, with the requested and effective figures recorded separately.
2. **A pilot artifact now identifies its own source.** A rehearsal produced a
   manifest with `synthetic: false`, plausible durations and a real cost figure —
   materially identical to genuine Azure output, and therefore passable as evidence
   that a voice had been evaluated. The manifest now records the producing host and
   the page states when it was not Azure Speech. For a product whose claim is
   narration quality, the ability to distinguish a demo from a pilot is the
   difference between a defensible launch decision and an invented one.

*Cost position unchanged:* USD 0.0429 for the whole 20-sentence, two-voice
comparison at the recorded USD 15/1M list price. The obstacle to the pilot has
never been its price, and saying so plainly is the useful message to whoever funds
it.

**Open owner decisions after this run.**

1. Persist the key so it is reachable by the process that runs the pilot
   (`setx` for a new shell, or the deployment's secrets store) — then re-check
   presence, because a browser-side or portal-only key is not a configured
   environment.
2. Run the pilot, listen to both voices across all 20 sentences, and set
   `DEEPTUTOR_AZURE_SPEECH_VOICE`. Nothing ships narrated until this exists.
3. Confirm the per-character rate and the data-processing terms for the specific
   subscription before any real lesson text is sent.
4. Legal sign-off on the LGPL v3 distribution model, plus how a container image
   obtains an equivalent build.

**Verdict for this phase: blocked.** The engineering is unchanged and verified;
the missing item is a credential that never reached this machine.

## Phase 4.12.8 — guardian and adaptive closure: commercial position

**No commercial fact changed.** No provider, plan, price, checkout, invoice, refund
or entitlement was added, and no capability was moved behind a payment. The
provider allowlist is untouched, so egress remains deny-by-default. No purchase was
attempted or claimed.

**Spend: zero.** No paid provider was called. The Azure Speech pilot stayed
blocked for the third consecutive phase — none of the five required settings
(`AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION`, both pilot flags, and the voice
selection) exists in this environment — so no synthesis request was sent, no
character was billed, and no narrator was evaluated. A portal-side key is still not
a configured process; the USD 0.10 ceiling and the USD 0.0271 plan for the
26-request pilot are unchanged and unspent.

**What ships instead of a purchase.** The two longest-standing "written but
unverified" customer surfaces were closed and proven: `/guardian` and `/adaptive`
are inside `npm run typecheck` and `npm run build`, both were rendered in a real
browser, and the guardian page gained the one flow a paying family would notice
missing first — withdrawing an invitation the learner never answered. Read
literally, the previous position was that a guardian who mistyped an account id had
no way to undo it, and that an unreachable note inbox could make a learner look
inactive. Neither is a feature gap; both are support tickets on day one.

**Consent and privacy are unchanged and re-verified.** The 41 guardian and adaptive
Python tests pass unweakened, including cross-account 404/403 isolation, the
pending-link-means-no-access rule, revocation taking effect immediately, guardian
notes never readable by another guardian, and codes and note text never reaching
the audit log. The page changes added no new data exposure: the withdrawal acts on
the guardian's own request, and the split progress/inbox read narrows what is shown
rather than widening it.

**Localization as a commercial question.** Eight new keys were translated for
`en`, `zh`, `de`, `de-AT`, `pl`, `uk` and `fa-IR`; `npm run i18n:check` passes and
`en`/`zh`/`de` cover all 4,237 referenced keys. `fr` still has no guardian
translations, so a French-speaking guardian sees English on that page — a visible
gap for a market that is otherwise 80% translated, and a data task, not a code one.

**Open owner decisions carried forward.** Guardian identity verification, consent
rules for young learners, guardian-set goals and restrictions; the Azure credential
so the voice pilot can run; the TTS/image provider and per-job ceiling for narrated
video; the payment provider, plans and prices for checkout; and the LGPL v3 ffmpeg
distribution question. None was decided here, and none was invented.

**Not done.** No staging, commit, fetch, push, publish, deploy or release; Phase
4.13 was not started; `pytest` is still absent, so the Python results come from
`tests/local_harness.py` (a substitute, not pytest); Playwright was not run and no
screenshot was taken. The authenticated guardian and learner journeys with real
records were exercised by a rendered component test and the HTTP suite, not in a
signed-in browser.

**Verdict for this phase: partially complete on documentation of readiness,
complete for the two routes.** Product gaps that were open are closed and verified;
every commercial gate that was blocked is still blocked, for the same reasons.

## Phase 4.12.9 — guardian linking, commercial position

**No commercial fact changed.** No payment provider, plan, price, currency, billing
interval, checkout, invoice, refund rule, tax treatment or entitlement was added, no
capability was placed behind a payment, and the Phase 4.9 gate is untouched. The
production provider allowlist and its deny-by-default egress policy are exactly as
they were.

**Spend: zero.** No paid request was made. The only outbound traffic was to this
machine's own loopback backend. The Azure Speech pilot remains blocked for the same
reason as Phases 4.12.6–4.12.8 — none of the five required settings is present — so
the USD 0.10 ceiling is still unspent and no narrator has been evaluated. No narrated
video exists and none is claimed.

**What this phase is worth commercially.** The consent-based guardian link is now a
flow a real pair of accounts can complete without reading the API, which it was not
before: the learner's account id had no interface anywhere in the product. A
guardian-facing feature that cannot be started has no commercial value regardless of
how sound its authorization model is, so this closes a gap in the *deliverable*, not
just in the code. The authorization half was already correct and is unchanged: a
`pending` relationship grants nothing, a revoked one stops granting immediately, and
both were re-exercised (41 Python tests, 0 failed) rather than assumed.

**Two corrections to previous records.** Phase 4.12.8's browser evidence was a
signed-out rendering check; the authenticated journey has now actually been driven,
against a real backend on an isolated `DEEPTUTOR_HOME` with synthetic accounts, so
the "not browser-verified" caveat on this feature can be retired for the linking
journey specifically. It has not been driven against a deployment, and no screenshot
was captured. Separately, the German catalog's informal-address rule is now
demonstrably enforced against new copy: my first draft used `Prüfen Sie` and
`german-locale-quality.test.ts` failed the build's node suite until it was rewritten.

**Open owner decisions, unchanged and still blocking.** Legal guardian identity
verification; consent rules for young learners; whether guardians may set goals or
restrictions; a text-to-speech provider and per-job ceiling for narrated video; an
image/video provider; the LGPL v3 ffmpeg distribution question; and the payment
provider, plans, prices and terms. None was decided here and none was invented.

**Not done.** No staging, commit, fetch, push, publish, deploy or release, and Phase
4.13 was not started. `pytest` is still absent, so every Python figure below comes
from `tests/local_harness.py`, which is a substitute rather than pytest: it does not
apply `conftest` collection rules, plugins or xdist. Playwright was not run.

**Verified in this phase:** `contracts:check` and `architecture:check` exit 0 (934
modules); `typecheck` 0 errors; `test:node` 1,403 passed / 0 failed; `test:unit` 793
passed across 170 files; `lint` 0 errors with 50 pre-existing warnings;
`i18n:check` parity OK (de 95.9%, de-AT 95.8% against a 95.0% floor, fa-IR 59.2%, pl
97.8%, uk 98.4%, zh 98.7%); `build` passes and `perf:check` reports every route
within budget; 41 guardian/guardians/adaptive Python tests and 50 locale tests
passed. `fr` still carries no guardian translations, so `/guardian` falls back to
English there.

**Verdict for this phase: complete for the guardian linking journey and its
verification; blocked, unchanged, for the paid pilot, narrated video and checkout.**

## Phase 4.12.10 — the pilot stopped at the credential, and the media stack got cheaper

**Spend: zero.** No Azure request was made, so no cost was incurred and the USD 0.10
pilot ceiling is unspent. The five settings were checked for presence only and all were
absent from this process. Nothing was read, printed or truncated, and no request was
attempted from an unconfigured environment. A key exported in the owner's own PowerShell
window is a separate process environment: it is not evidence their configuration failed,
and it does not authorise a request from here.

**What this changed commercially, in one line:** the remaining gap to a narrated lesson
is no longer the media toolchain. Re-running readiness found `ffmpeg`/`ffprobe` present
but the `PATH` build under **GPL v3** — correctly refused by the codec gate — and the
LGPL v3 build already on the machine cleared assembly completely when selected through
`DEEPTUTOR_FFMPEG_DIR` (VP9 + Opus in WebM, `codec_blocked` empty, `redistributable:
true`). With that, narration is the only blocked stage. Two consequences for planning:
the licence/distribution question is now a *packaging* question (how the image obtains
an LGPL build) rather than a research one, and the estimated pilot cost is small enough
to be a rounding error — **USD 0.0271** for 1,806 characters, recomputed from the
current corpus at $15 per 1M characters (price verified 2026-10-26), 27% of the ceiling.

**The configuration boundary is now an enforced rule, not a paragraph.** The Azure
Speech key lives in the process environment and nowhere else: not `model_catalog.json`,
not `data/user/settings/*.json`, not the database, no administrative form field. A test
added in this phase fails if the adapter ever grows a reference to a settings loader,
`model_catalog`, `sqlite3` or `psycopg`, or starts honouring a differently named key
variable. That matters beyond tidiness: a resource key typed into an admin form ends up
in a backup, a support bundle and a log line, and key rotation then requires a data
migration. The documented production route is Azure Key Vault with Entra ID and a
Managed Identity — the process holds no standing secret — and it is recorded as a
decision to implement, not as something this phase delivered. Operational, non-secret
settings (`AZURE_SPEECH_REGION`, the pilot switch, the budget, the optional per-locale
voice override) stay in the environment, so no migration or settings UI was added for
them.

**Voice choice is still an owner decision and still unmade.** No audio exists, so no
sample was heard, and `DEEPTUTOR_AZURE_SPEECH_VOICE` stays unset; readiness reports
`voiceNotSelected` for a lesson rather than picking the first voice in a list. Quality is
recorded as **awaiting owner evaluation**, not as assessed.

**Verified in this phase.** Python via `tests/local_harness.py` — a substitute, not
`pytest`: **326 passed, 0 failed**, including 25 Azure adapter cases and the new boundary
test; guardian/adaptive regression **41 passed, 0 failed**. Frontend gates all re-run:
`contracts:check` and `architecture:check` exit 0 (934 modules), `typecheck` 0 errors,
`test:node` 1,403 passed, `test:unit` 793 passed across 170 files, `lint` 0 errors with
50 pre-existing warnings, `i18n:check` parity OK, `build` passes, `perf:check` 9/9 route
budgets OK.

**Open decisions, unchanged and still blocking:** approving the Azure Speech provider
and its privacy/DPA terms for sending narration text; the owner's listening decision
that records a voice; how the packaged image obtains an LGPL FFmpeg build (and the LGPL
distribution obligations that follow); an image-generation provider if per-scene
photographic stills are ever wanted, since the local abstract renderer needs none; and
the payment provider, plans, prices and terms for checkout. None was decided here.

**Not done.** No staging, commit, fetch, push, publish, deploy or release; Phase 4.13 not
started; `develop/` not touched; no package or system binary installed; no video job
submitted.

**Verdict for this phase: blocked for the live pilot at the credential, complete for
every check that the credential gates on.**

## Phase 4.12.11 — re-gated, still blocked at the credential, still zero spend

**Spend: zero.** All five Azure settings were checked for presence and all five are
absent from the process that ran this phase, so no request was made and the USD 0.10
pilot ceiling remains unspent. Presence only: no value, prefix, suffix, length or hash
was read, and nothing was hunted for in files, logs or the database. A key set in the
owner's own PowerShell window is a different process environment — not evidence their
setup failed, and not authorisation to request from here.

**The gates were re-derived rather than re-quoted.** The estimate now recomputes to the
same **3 groups / 1,806 characters / USD 0.0271** at $15 per 1M characters (price
verified 2026-10-26), 27% of the ceiling. `--check-voices` again refused before touching
the network (`checked: false`, `not_configured`, exit 2, no HTTP request). New in this
phase: the plan and the priced estimate are separate code paths, and they were compared
across three configurations — default (1,806 → $0.0271), `--no-locale-samples`
(1,430 → $0.0215) and two Persian voices (3,236 → $0.0485). They agree in all three, so
the gate prices exactly what the runner would send, including when the German and
English samples are dropped.

**Why the offline work was worth doing again.** The remaining risk in a single approved
run is not the estimate; it is that the run succeeds and the comparison page, manifest
or RTL rendering is wrong — spending the only sanctioned run to discover a defect. The
runner's page, manifest arithmetic, budget clamping and provenance labelling are already
covered: **106 tests pass** across the seven narration and media modules in this phase.
That is preparation, not evidence of Azure.

**Unchanged by this phase:** the voice-quality verdict (`pending_owner_listening`), the
unset `DEEPTUTOR_AZURE_SPEECH_VOICE`, the Key Vault / Entra ID Managed Identity target
(still a decision to implement, not delivered), the Azure privacy and DPA position, the
need for an LGPL FFmpeg build in the packaged image and the LGPL distribution question,
and narrated video — which needs the credential, then the listening decision, before it
can be claimed.

**Not done.** No staging, commit, fetch, push, publish, deploy or release; `develop/`
untouched; no package or binary installed; no paid video job.

**Verdict for this phase: blocked for the live pilot at the credential, complete for
every check the credential gates on.**

## Phase 4.12.12 — a second speech vendor is now a priced option, and still not an approved one

**Spend: zero. Requests: zero. Audio: none.** Neither the Azure settings nor the Gemini key
is present in the process that ran this phase, per presence-only checks, so no request was
made and both ceilings remain untouched — the existing **USD 0.10** pilot ceiling and this
phase's new **USD 0.25** experiment ceiling. The two are separate and neither can borrow the
other's headroom; neither is an OpenRouter credit balance or an Azure Cost Management alert.

The commercial question this phase actually starts to answer is: **what would it cost, and
what would it oblige us to do, to add a second speech vendor for Persian?**

### The money

| | Azure (existing) | Google (this phase) |
| --- | --- | --- |
| Unit | per character of input | per token, **both** input text and audio output |
| Rate | $15 per 1M characters (verified 2026-10-26) | $0.50 per 1M input · $9.00 (Flash) / $6.00 (Flash-Lite) per 1M audio, at 25 audio tokens per second (verified 2026-10-27) |
| Full benchmark plan | **$0.010920** of a $0.10 ceiling | **$0.071080** of a $0.25 ceiling |
| Rate risk | none stated | **both models double on 2027-01-01** |

At the published rates a Persian lesson of this size is cheap on either provider — cents
against a $0.10–$0.25 experiment cap — so **price is not the deciding factor and is not
presented as one.** The two commercial facts that are not about price:

1. **The Gemini models bill audio *output* per token at a published 25 tokens per second**,
   so cost scales with how long the narration runs, not with how much text was submitted. A
   planning model that counted characters would understate a long lesson. The benchmark's
   pre-request gate therefore over-estimates on purpose (a pessimistic 3 characters per
   input token and a slow 10 characters per second), and recomputes the audio side from the
   **measured** duration once audio exists.
2. **Both models' rates double on 2027-01-01.** Any decision taken on today's number should
   carry the date, which is why the price record holds both rates and the change date rather
   than a single figure.

### The privacy obligation, which is the real blocker

Google's own pricing page marks the free tier of these TTS models as
**“used to improve our products: Yes”**, and the paid tier as **“No.”** That is a
data-processing difference, not a pricing difference, and it decides what may be sent:

* **Only synthetic text may go to Gemini on either tier** in this phase, and the corpus is
  synthetic by construction — five educational sentences with no person, book, learner or
  customer in them. Tests assert the corpus carries no email address, phone number or URL.
* **No private lesson text, learner record, child data or customer content may be sent**,
  and this phase does not do so. The paid tier's terms would still need review before any
  real learner material could be considered, and that review has not happened.
* **Gemini is not in the product.** It is not in the production provider allowlist, no egress
  path reaches it, no capability or route imports it, and a test asserts that by reading the
  narration package's public API, the media readiness report and the learning-video route.
* **No automatic provider fallback was built.** A fallback that silently changes which vendor
  reads a learner's lesson is a privacy decision dressed as resilience; it is out of scope by
  design, not by omission.
* Adding a second speech vendor commercially would also need a DPA, sub-processor disclosure,
  retention terms and a data-residency decision (today the Azure pilot prefers an EU region).
  **None of that exists for Google**, and it is the work a follow-up phase would have to do
  before any learner audio could route there.

### The option that adds no vendor at all

The segmented Azure variant is commercially the least expensive path in this comparison: it
uses the **existing Azure resource** and a second voice already documented in this product,
so it needs no new contract, no new DPA and no new sub-processor. Its cost is **quality, not
money** — one utterance per language span joined by a short edit can sound like an edit —
and it is not claimed to be better than the whole-sentence variant merely because the English
term is pronounced correctly.

It does carry one licence obligation: joining audio needs FFmpeg, and this machine's build is
**GPL v3** (`gyan.dev full_build`, `--enable-gpl`), which the code refuses by default exactly
as video encoding does. A segmented narration that ships needs the LGPL build in
`DEEPTUTOR_FFMPEG_DIR`; the explicit `--local-rehearsal` flag exists for private, never
distributed listening artifacts and records `ffmpeg_redistributable: false` so such an
artifact can never be mistaken for a shippable one.

### Custody and hygiene, unchanged

Credentials stay environment-only in this phase. Nothing is written to the database, to any
settings JSON, to the settings UI or to a manifest — the manifest records **presence
booleans** and nothing else, and tests assert that a key set in the environment does not
appear in the manifest or the index page. A key is not logged, printed, hashed or truncated,
and the adapter's settings suppress it from `repr`. The Key Vault / Entra ID Managed Identity
target from earlier phases is still a decision to implement, not delivered.

### Verified in this phase

`pytest` absent (substitute `tests/local_harness.py`, not `pytest`): full substitute suite
**439 passed, 0 failed, 0 skipped**, of which **113 are new**; `contracts:check` exit 0;
`architecture:check` exit 0 (934 modules, 2,955 dependencies — unchanged, since no frontend
surface was added). Two real defects were caught by executing the gates rather than trusting
them: the style instruction was inflating the projected Gemini bill by more than double, and
an explicit `--output-dir` that did not exist crashed the run.

### Not done

No request, no audio, no scorecard. No staging, commit, fetch, push, publish or deploy;
`develop/` untouched; no dependency or binary installed; no paid video job. Provider
fallback, production allowlisting and any egress to Google remain explicitly out of scope.

**Verdict: a second speech vendor is now a measured, capped and testable option, and
deliberately not an approved or shipped one.** On the evidence available there is **no basis
to prefer Google to Azure, or segmented to raw**; the Azure mapping stays the default and the
choice waits on the owner's listening, which is recorded as `pending_owner_listening` with an
empty scorecard.

## Phase 4.12.13 — the spend is real and bounded, and the missing half is a switch

**Spend: USD 0.010920 — 10.9% of the USD 0.10 Azure ceiling.** The Gemini ceiling of USD 0.25
is **entirely untouched**, because no Gemini request was made. This is the first phase in this
series with actual spend, and it stayed inside the cap by design: the pre-request gate
estimated **$0.010920** and the run cost **$0.010920** — the gate priced what the runner would
actually send, to the cent, across 26 provider calls and 728 characters (372 whole-sentence +
356 segmented, at the documented $15 per 1M characters).

**The figure is a cost computed from confirmed usage, not a billing record.** Azure's
short-audio endpoint returns no character-usage field, so the adapter computes cost from the
text it submitted. **No invoice or billing-console evidence exists for this run**, and this
phase does not present an estimate as observed spend.

### Why Gemini produced nothing — and it is not a cost or access problem

`GEMINI_API_KEY` **was present** in the owner's session. `DEEPTUTOR_GEMINI_TTS_PILOT` was
**not set**, so both models were refused as `pilotDisabled` **before any request**, and $0.00
of the $0.25 ceiling was consumed. The earlier phases' "no credential present" statements
were about the coding-agent process and remain accurate for it; they were never evidence
about the owner's shell. **The commercial blocker on the Gemini comparison is therefore a
configuration line, not procurement, quota, model availability or price** — which is the
cheapest kind of blocker to clear and the easiest to mistake for a hard one.

### The commercial assets this phase actually produced

* **A priced, capped, two-vendor comparison that has now been executed on one side**, with a
  verified price basis and a gate that predicted the bill exactly. That is what makes a second
  vendor a *decision* rather than a hypothesis.
* **A real A/B of the Persian voice against itself, split by language**, including a control
  case that was measured rather than assumed (**cosine 0.9987** against the raw baseline on a
  single-span case) — so the join is known not to degrade what it should not touch.
* **A licence constraint with a price attached:** the segmented clips were joined by a **GPL
  v3** FFmpeg and are recorded `ffmpeg_redistributable: false`. They are a private listening
  artifact. **Any commercial segmented narration needs an LGPL build** — the same constraint
  the video encoder already carries, now attached to the audio path too.
* **A confirmed cost-behaviour fact:** Gemini bills audio *output* per token at 25 tokens per
  second (both models, rates doubling 2027-01-01), so its cost scales with narration
  *duration*, not submitted text. Planning a long lesson on a per-character model would
  understate it.

### Privacy position, unchanged and still the real gate

No Gemini request was made, so **no free-tier or paid-tier content-use terms were engaged** and
only synthetic text was ever in scope. Google remains **outside** the production allowlist
with no egress path, no fallback, and a test asserting all three; `fa-IR-DilaraNeural` remains
the production Persian voice. Nothing here approves Google for real learner material — the
paid-tier DPA, retention and residency review has still not happened.

### Verified in this phase

Full substitute suite **441 passed, 0 failed, 0 skipped** (`pytest` absent; the local harness
is a substitute, not `pytest`), including two new regression tests for a real defect this
phase found: the manifest reported `requests_made: 10` and `files_written: 10` for a run that
made **26 billable calls** and wrote **31 files**, contradicting its own budget event. The
first fix then failed its own check on a no-credential run — every row carries its *planned*
spans, so a blocked segmented variant was credited with **21 calls that were never made**.
Calls are now counted only from spans that reached the point of writing audio, and a test
asserts a blocked run reports zero calls and zero files. `check_architecture.py` OK and
`check_repo_hygiene.py` passed; no frontend or route surface changed.

### Not done

No staging, commit, fetch, push, publish or deploy; `develop/` untouched; no dependency or
binary installed; no paid video job. The five rubric scores are **still blank** — the owner's
listening verdict is the outstanding commercial input, and no earlier phase's voice decision
has been revisited on the strength of this run. The five axes are Persian pronunciation,
English technical-term pronunciation, language transitions, intelligibility and educational
suitability; the earlier combined "overall" axis was split so that a clip which is clear but
tiring cannot be given one score that hides which it is.

**Verdict: the first phase with real spend, and it bought a verified Azure A/B for about a
cent — with the competing vendor left untested purely because its pilot switch was off.**
Nothing here changes the product's provider, default voice or allowlist, and nothing here is
approval to ship segmented audio while its FFmpeg is GPL.

## Phase 4.12.14 — the second vendor is finally testable, and one candidate is withdrawn

**Additional spend in this phase: USD 0.000000.** No provider request was made, because this
process holds **no credential of any kind** — presence-checked, and reported as an absence
rather than re-derived. The remaining half is therefore still unbought, and the Gemini ceiling
of USD 0.25 remains untouched at **$0.071080 of headroom** against a recalculated estimate.

### What was actually fixed, and why it was a commercial blocker

The previous phase's "finish it" instruction could not be followed safely: the runner had **no
way to run Gemini without running Azure**, so the documented command would have re-spent the
**26 Azure calls and $0.010920** — into a fresh directory, so the owner's audio survived, but
billed regardless. An inability to run one half without paying for the other is not a
convenience problem; it is what kept a two-vendor decision stalled behind a single switch.

The fix is a `--only` selector, verified against the owner's real artifact on a throwaway copy:
**all 31 Azure files byte-identical by SHA-256**, 10 Azure rows carried forward at their
original costs, `spent_usd.azure_speech == 0.0`, zero calls with no key, and a full run into a
populated directory **refused** (`artifactsAlreadyPresent`) so audio already generated and
billed can never be silently replaced. A clip that already exists is not requested again, and
that skip now happens **before** the request: the first implementation merged after the call
and would have paid twice. The second defect was a run that sent nothing reporting **success**
(exit 0 instead of 2), found only by checking the process exit status rather than the text.

### Commercial findings this phase adds

* **The vendor surface is real.** Both `gemini-3.8-flash-tts` and `gemini-3.8-flash-lite-tts`
  are current documented models and `POST /v1beta/interactions` is a documented endpoint whose
  request shape the adapter matches. The second vendor is a **costable, callable option** — not
  a speculative one.
* **Persian-accented Gemini voices are not established, and the prebuilt list does not supply
  one.** None of the 30 prebuilt voices carries a Persian, `fa-IR` or Iranian accent label;
  Iranian Persian is a supported input *language*, which is not an accent claim. The documented
  route to an accent is the `GET /v1beta/voices` catalogue (now queryable for free via
  `--list-voices`) or a custom Voice design — and Google states that
  `speech_metadata.style` is **not** the documented mechanism for a permanent accent change.
  An accent-prompting approach therefore carries **unmitigated product risk** until the
  catalogue is queried and the result is heard.
* **A licence position moved, in the right direction.** The manifest now records
  `distributable.azure_segmented: false` alongside the audio, so the GPL constraint is attached
  to the artifact rather than discoverable only by reading a report. Nothing about the
  constraint itself changed: **distributable segmented narration still needs an LGPL build.**
* **A cost-behaviour fact is now recorded where pricing is decided**, not just in prose: Gemini
  bills audio output per token at 25 tokens/second against a 2027-01-01 doubling, so its cost
  scales with narration *duration*. A per-character model understates a long lesson.

### A candidate withdrawn on listening, not on measurement

**Segmented Azure is rejected for production pending a redesign.** The owner has listened and
judged the current method unacceptable — unnatural pauses and voice transitions. That is a
human verdict recorded rather than derived, and it sits *alongside* the technical validation
rather than contradicting it: the clips are decodable, correctly-cased, correctly-ordered
speech that is not good narration. The measured corroboration already existed (6.907–15.907 s
against 5.400–6.888 s raw, and 5.6 dB louder). It is deliberately **not** being patched by
stripping silence, which would trade a narration defect for truncated words. `azure-raw`
remains the baseline, `fa-IR-DilaraNeural` remains the production Persian voice, and no default,
allowlist or egress path changed.

### Verified in this phase

Full substitute suite **457 passed, 0 failed, 0 skipped**, **16 of them new** across
provider-isolation, artifact-preservation and the voice-catalogue query. `pytest` is still
absent and **no dependency was installed to change that**; `tests/local_harness.py` is a
substitute runner, not `pytest`. `check_architecture.py` OK; `check_repo_hygiene.py` passed. No
frontend or route surface changed.

### Not done

The five rubric scores remain **blank** and the live Gemini half remains unexecuted, so the
comparison is still half-finished — now by one environment variable rather than by a missing
capability. No staging, commit, fetch, push, publish or deploy; `develop/` untouched; no
dependency or binary installed; no paid video job.

**Verdict: the second speech vendor is now genuinely testable and still unsampled, and the
segmented join is withdrawn on the owner's listening rather than on a failed check.** Nothing
here approves Google for real learner material: the paid-tier DPA, retention and residency
review has still not happened, and the 2027-01-01 rate doubling is still unmodelled in any
budget.

## Phase 4.12.15 — the voice decision is now a configuration, and the spend is still zero

**Spend in this phase: USD 0.00000.** No synthesis request was made to either vendor. The USD 0.10
Azure pilot ceiling and the USD 0.25 Gemini experiment ceiling are both untouched, and the new
production ceiling was never approached because no production request was sent. This is a phase
that bought a *configuration* — which is the cheap half of the decision, and it is honest to say so.

### What actually changed commercially

The owner's listening verdict moved from an opinion to a **persisted, validated route table**. That
matters for cost for one reason: a per-character vendor and a per-token vendor are not
interchangeable on a balance sheet, and now they are interchangeable in a dropdown.

* Gemini bills **audio output per token at 25 tokens per second**, so its cost scales with how long
a lesson *sounds*, not how much text it has. Persian text with English technical terms is
  relatively compact to write and relatively slow to speak, which is the direction that favours a
  per-character price and penalises a per-token one.
* A production ceiling of USD 5.00 per job now exists (`PRODUCTION_CEILING_USD`), separate from the
  benchmark's USD 0.25 and supplied by the learning policy's per-job maximum, clamped so a
  generous policy cannot exceed it. An unpriced job sends nothing.
* **The benchmark cap was deliberately not reused as a production budget.** Raising the experiment
  ceiling to cover a lesson would have raised the experiment's cap at the same time, which is the
  kind of coupling that turns a $0.25 smoke test into an unbounded invoice.

### The commercial risk this phase reduced, and the one it created

Reduced: **a wrong-but-well-formed setting can no longer be billed.** Validation is per provider,
so an Azure identifier cannot be sent to Gemini, a Gemini name cannot be sent to Azure, an Azure
voice cannot read German, and an arbitrary provider id cannot become an endpoint. A whole table is
validated before anything is written.

Created, and stated plainly: **Gemini is now reachable from the product.** It is deny-by-default at
the egress gate (`tts:google_gemini_tts` must be in `DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS` in
production mode) and it needs its own switch, so nothing flows until an operator decides twice —
but the path exists where it did not. That is the correct shape for a vendor the owner has chosen
and whose DPA review has not happened: **selectable is not approved, and this phase was careful not
to conflate them.**

### Credentials are structurally out of reach

Routing is identifiers only — provider, model, voice, style, enabled. The file is deliberately
separate from `model_catalog.json` so an operator editing a route cannot disturb a credential, and
a test asserts no key, token, secret or password field can appear in it. The settings API reports
credential state as a boolean; a test asserts an actual key value does not appear anywhere in the
response.

### Privacy position, unchanged

No request was sent, so no free-tier or paid-tier content-use terms were engaged and only the
synthetic benchmark corpus was ever in scope. **The free tier's terms say content may be used to
improve Google's products; the paid tier's do not.** Choosing the free tier to save money is
therefore a privacy decision, not a cost optimisation, and it is not one this work made. No real
book, learner record or children's data may be sent on either tier until the DPA, retention and
residency review is complete.

### Verified, and not

Full substitute suite **497 passed, 0 failed, 0 skipped** (`pytest` absent; `tests/local_harness.py`
is a substitute runner, not `pytest`), including 39 new routing tests. `check_architecture.py` OK;
`check_repo_hygiene.py` passed; `npm run typecheck`, `npm run i18n:check` and eslint on the changed
frontend files pass. **Not verified: how either vendor sounds, and whether either is ready for
production traffic** — no audio was generated and no provider was contacted.

Two benchmark guards were rewritten rather than deleted: "Gemini is experiment-only" is no longer
true, so they now pin the narrower invariant that is still true — the adapter is reachable only
through the validated route table and is never imported by a router or the readiness module. The
benchmark manifest's `gemini_in_production_path` was corrected from `false` to `true`; leaving it
would have made a generated artifact assert something the product no longer does.

### Not done

No staging, commit, fetch, push, publish or deploy; `develop/` untouched; no dependency or binary
installed; no paid request of any kind. **Remaining owner decisions, in order:** the production
switch and its per-job ceiling, the egress approval entry, Google's DPA/retention/residency review,
the free-versus-paid tier choice, an LGPL FFmpeg build before any joined audio ships, and the
2027-01-01 rate doubling.

**Verdict: a provider decision converted into governed configuration for zero spend, with the
vendor switch, the egress approval and the privacy review still ahead of it. Gemini is selectable;
it is not approved, and this phase keeps those two words apart.**

## Phase 4.12.16 — the route verified end to end, and an audience restriction became a gate

### What was verified

The Phase 4.12.15 claim was that per-locale routing is persisted and used. This phase drove
the chain rather than reading it: save a route through the admin API, resolve it through the
same function the report uses, build the narrator the router builds, and inspect the request
body a mocked transport receives.

| Fact | Evidence |
| --- | --- |
| A saved route is the route the report resolves | `test_a_saved_route_is_the_configured_route_the_readiness_report_resolves` |
| The stored voice, model and style reach the request | `test_the_stored_voice_and_style_reach_the_wire_body` |
| A job narrates the route its gate approved, even after the store changes | `test_a_job_narrates_the_route_its_gate_approved_not_a_later_edit` |
| Readiness and the runner agree on provider and voice | `test_an_ineligible_route_yields_no_narrator`, `test_the_router_narrates_with_the_same_route_readiness_reports` |
| German and English do not follow Persian | `test_german_and_english_do_not_follow_persian_to_gemini` |
| Non-admins cannot read or write routes | two 403 tests |
| No credential in any payload | `test_the_api_response_never_contains_a_credential` |

### One defect fixed

A selected model was stored and never sent: requests were built from the adapter's
`model_version` class attribute rather than from the route, so Flash-Lite could be chosen,
saved and echoed back while every request named Flash. The model now travels on
`NarratorBinding`, and the regression test asserts the request body's `model` field.

### One gate added, and why it is a gate rather than a setting

Google's Gemini API Additional Terms (effective 2026-03-23) exclude applications directed
towards, or likely to be accessed by, individuals under 18. This product has a Guardian role
beside the learner, so its audience includes them. No exemption is assumed — not
server-side synthesis, not pre-generation, not a paid account, not consent UI, not another
Google API surface.

`deeptutor/services/narration/eligibility.py` therefore:

* records the restriction with its source and effective date, and records the separate
  paid-service obligation for EEA, Swiss and UK users;
* defaults to `unresolved`, which blocks, with `reason_key = providerEligibilityUnresolved`;
* accepts only `approved:<reference>` or `prohibited:<reference>`, where the reference is at
  least eight characters — `approved`, `1`, `true` and `approved:1` are all unresolved;
* is enforced in `route_readiness` **and** in the adapter before any socket opens;
* is deliberately not a UI control: `NarrationRoutePayload` has no such field, a smuggled
  key is dropped, and the stored JSON contains no eligibility entry.

The gate applies to production narration only. The pilot switch is not gated by it: an
experiment is the owner sending synthetic text from a workstation, not this product serving
its audience, and treating the two as the same would make an unresolved legal question look
settled.

### Readiness now separates six facts

`configured`, `credential_present`, `available`, `eligible`, `approved`, `ready` — reported
in that order, with the blocked report carrying the ordered list of owner actions. That
ordering is itself a control: it tells an operator to resolve eligibility *before* approving
egress, rather than inviting an approval that would then look like the only remaining step.

### Cost

Still zero. No Azure request, no Gemini request, **USD 0.00000**. The production per-job
ceiling remains USD 5.00 and is clamped; the benchmark ceilings remain USD 0.10 (Azure) and
USD 0.25 (Gemini). Nothing in this phase is evidence about voice quality.

### Verification limits

`tests/local_harness.py` is a substitute runner, not `pytest`: **529 passed, 0 failed, 0
skipped**. Architecture and repository-hygiene checks passed; `npm run typecheck`,
`npm run i18n:check` and eslint on the changed frontend files all exited 0.

An authenticated browser walk-through did **not** happen: no backend was running, and
starting one needs a database, credentials and a real admin session. The admin journey is
therefore asserted against the same endpoints the page calls — authorisation, persistence,
whole-table validation, no partial write, no secret in the response — rather than observed
in a browser. A signed-out render would have proven nothing about authorisation.

### Not done

No staging, commit, fetch, push, publish or deploy; `develop/` untouched; no dependency or
binary installed; no paid request of any kind.

**Remaining owner decisions, in order:** (1) a written determination from Google or
qualified counsel on whether the intended audience may be served through the Gemini API;
(2) record it as `DEEPTUTOR_GEMINI_TTS_ELIGIBILITY='approved:<reference>'`; (3) confirm the
paid-service terms for EEA/CH/UK and review the Google DPA, prompt/output retention and
residency for educational content; (4) only then the production switch, the
`tts:google_gemini_tts` egress entry and a per-job ceiling below USD 5.00; (5) an LGPL FFmpeg
build before any joined audio ships; (6) the 2027-01-01 rate doubling.

**Verdict: the Persian route now reports its real status — selected, configured,
credentialed, and ineligible for this audience until a determination is recorded. The
remaining blocker is a decision only the owner can obtain, not an engineering task, and the
code refuses to pretend otherwise.**
## Phase 4.12.17 — provider eligibility verified against primary sources; alternatives assessed

### The restriction, quoted

[Gemini API Additional Terms](https://ai.google.dev/gemini-api/terms), page states
**"Effective March 23, 2026"**, *Age Requirements*:

> "You must be 18 years of age or older to use the APIs. You also will not use the Services as
> part of a website, application, or other service (collectively, 'API Clients') that is
> directed towards or is likely to be accessed by individuals under the age of 18."

*Use Restrictions*:

> "You may use only Paid Services when making API Clients available to users in the European
> Economic Area, Switzerland, or the United Kingdom."

**No exception, carve-out or approval route is documented.** The only review-and-approval
language on that page concerns less restrictive *safety settings*. This repository cannot
manufacture the determination, and the gate therefore stays closed.

The Cloud Generative AI Services clause is the same in substance — "Customer will not, and will
not allow End Users to, use a Generative AI Service as part of a website, Customer Application,
or other online service that is directed towards or is likely to be accessed by individuals
under the age of 18" — but the current page's Generative AI section did not render during
extraction, so that wording is quoted from an [archived
copy](https://cloud.google.com/terms/service-terms/index-20240715). **Recorded as a limitation,
not as a quotation from the live document.**

### Data-processing consequences are tier-dependent

Unpaid Services use submitted content to improve Google products, with possible human review;
the terms instruct: "Do not submit sensitive, confidential, or personal information to the
Unpaid Services." Paid Services are not used for product improvement and are logged briefly for
safety and legal compliance. For EEA/CH/UK API Clients the terms say the paid-service data
terms apply to *all* Services. **No learner content may be sent on either tier until the
determination and the DPA review exist.**

### Candidate matrix (retrieved 2026-10-27)

| Provider | Persian / fa-IR | Audience eligibility | Lifecycle risk |
| --- | --- | --- | --- |
| Azure Speech | `documented_support` — `fa-IR-DilaraNeural`, `fa-IR-FaridNeural` only | `unverified` (no restriction found; no determination) | low |
| Gemini API TTS | `documented_support` | `prohibited_under_current_terms` | rate change 2027-01-01 |
| Google Cloud TTS | fa-IR `Preview` via Gemini-TTS only | `unverified`, same direction | Preview terms |
| OpenAI Speech API | `documented_support`, "optimized for English" | `unverified`; ZDR approval needed before under-13 data | **shutdown 2027-01-06** for all three TTS models |
| ElevenLabs | `documented_support` v4/v3 | `requires_written_approval`, no published process | evolving model |

Sources: Azure language support, OpenAI TTS guide / deprecations / under-18 guidance / DPA,
ElevenLabs models / use policy / DPA. All official; full URLs in
`PERSONALIZED_VIDEO_GENERATION.md` §4.12.17.

### Commercial conclusions

- **No provider was enabled.** The saved routing is unchanged: Persian selected for Gemini and
  blocked, German and English on Azure. No egress entry added, no determination recorded.
- **OpenAI is disqualified for a new build on lifecycle alone** — the endpoint with the
  style-instruction feature shuts down in ten weeks and its replacement is a different API.
- **ElevenLabs is disqualified pending written approval**, which is the same shape of gate as
  Gemini and is not obtainable by contract tier alone.
- **Azure remains the only currently usable Persian path**, and the recommended next pilot
  targets the actual complaint — mixed Persian/English pronunciation — with an SSML custom
  lexicon rather than a vendor change.

### Verification

Three added tests count transport invocations rather than relying on an exception: unresolved
and prohibited eligibility both yield **zero** Gemini requests, and the two states report
different reason codes. Substitute runner (`tests/local_harness.py`, not pytest): **532
passed, 0 failed, 0 skipped**. No staging, commit, push or deploy; `develop/` untouched; no
dependency installed; **USD 0.00000 spent**; no provider contacted.

**Owner action required before any further move:** send the determination request in
`PERSONALIZED_VIDEO_GENERATION.md` §4.12.17 to Google, and — separately — request ElevenLabs'
written assessment if its voice quality is to be pursued. Neither is an engineering task.


## Phase 4.12.18 — commercial position of the adult-only boundary



**The addressable market narrowed, and the product now says so.** SmartBookTutor serves

adults aged 18 and over. The K-12 family segment that the Guardian role existed to serve is

outside this release's scope, which means: no child account provisioning, no guardian

supervision, no parent-facing progress reports. What remains is the adult learner — a

university student, a professional studying, someone preparing for an exam — which is who the

narration, mastery, reading and lesson-video features were priced for in the first place.



**Why this was the cheaper direction commercially.** The alternative was to keep the family

audience and remove Gemini, losing the voice the owner preferred, or to keep both and rely on

an argument about server-side generation that the published terms do not support. Scoping the

product costs a segment; not scoping it costs the entire narration feature or a contractual

risk. The chosen route costs neither, but it does *not* finish the job: it moves the question

from "our users are under 18, may we use this?" to "we serve adults, does that displace your

clause?", which is a question for Google, not for this codebase.



**What is now enforced, and what it is worth.** The boundary is a server-side gate, not a

banner: an account that has not accepted the age declaration can reach exactly four endpoints

— its own status, logout, read the reason, and accept — and nothing else, over HTTP or

WebSocket. Child-oriented account provisioning and every guardian flow refuse with a named

reason code rather than a generic error, and the refusal is repeated at the router, the

access helper and the store so that a new endpoint cannot quietly inherit the old permissive

behaviour.



**What it is not.** The declaration is an attestation (`method: self_attestation`), stored

with the declaration version and a timestamp, collecting no date of birth. It is not age

verification and should not be described as such in sales material, in a privacy notice, or to

a provider. A reviewer asking "how do you know your users are adults?" gets the honest answer:

we ask, we record the answer, and we scope the product to adults — not "we verify".



**Cost and privacy position unchanged.** The production job ceiling remains USD 5.00 with the

benchmark ceilings of USD 0.10 (Azure) and USD 0.25 (Gemini) confined to their pilots.

Nothing in this phase spends money or contacts a provider. The privacy review that production

narration still needs — retention, residency, the data-processing addendum, and the

educational-content question — applies exactly as it did before; an adult-only audience

narrows what may be sent but does not by itself satisfy any of it.



**Provider eligibility is still a separate, unresolved fact.** Gemini remains selected for

Persian and remains ineligible: the audience declaration is recorded beside the eligibility

decision, never inside it, and the readiness report shows both. Enabling Gemini still requires

a written determination, the paid-service terms for EEA/Swiss/UK users, the data-processing

review, and only then the production switch and an egress entry.



**What a buyer should ask, and what the answer is today.**



| Question | Answer |

| --- | --- |

| Who is this product for? | Adults aged 18 and over, declared per deployment and enforced server-side |

| How is that enforced? | An age declaration recorded per account; every gated route refuses until accepted; child-oriented accounts and guardian flows refuse outright |

| Is it age verification? | No. It is an attested declaration, and this document says so rather than implying otherwise |

| What happens to existing child/guardian data? | Preserved and dormant; nothing deleted, nothing readable while the mode is active |

| Can Persian narration run today? | Configured and credentialed; blocked pending Google's written determination |

| What is the remaining legal work? | That determination, the EEA paid-service terms, the DPA/retention/residency review, and a decision on whether attestation is the intended long-term boundary |



*Verification:* 567 tests passed under the substitute runner (not pytest), typecheck and

`i18n:check` clean, six new locale strings and two corrected eligibility sentences across

eight bundles. No paid request was made; no provider was contacted.

## Phase 4.12.19 — the boundary is readable in every language, and honest about what it is not

**What changed for a buyer, and what did not.** The age declaration is now presented in all
eight shipped languages, with the version it belongs to shown on the gate. What has *not*
changed is its legal character: it remains an attested declaration
(`method: self_attestation`), it collects no date of birth, and it verifies nothing.
Translating a statement does not strengthen it, and this document would be misleading if it
implied otherwise — a translation is the same promise in another language, which is exactly
why the declaration's version was deliberately left unchanged and existing acceptances were
not invalidated.

**The commercial benefit is narrower than it looks, and worth stating.** A Persian,
German, French, Polish, Ukrainian or Chinese reader is now asked to agree in their own
language rather than being shown English above translated buttons. That is a consent-quality
and accessibility improvement in every market the product sells into, and it removes an
obvious objection in a procurement review. It does not create a compliance position: the
answer to "how do you know your users are adults?" is still "we ask, we record the answer,
and we scope the product to adults."

**A real defect was found by using the product, not by testing it.** The gate sat in the root
layout and read its answer once; because signing in is a client-side route change, a
freshly signed-in account kept the signed-out answer and reached a shell where every request
was refused with nothing on screen explaining why. The server behaved correctly throughout —
which is precisely why no server test could see it, and why "the API returns 403" is not the
same claim as "the person is told why". Fixed, with the browser evidence recorded in
`SMARTBOOKTUTOR_PRODUCT_ROADMAP.md` §4.12.19.

**An open defect a buyer's security review will find.** `GET /api/settings/ui` returns 500
in any deployment with authentication enabled: the route is intentionally public so the auth
pages can bootstrap the interface language, but its handler resolves per-user settings and no
identity is bound. It predates this workstream and the shell tolerates it, so it has never
been visible as a failure — only as a console error. It should be closed before a commercial
release, and it is recorded here rather than quietly fixed, because the right fix is a design
decision about what a pre-session endpoint is allowed to read.

**Test-integrity note, because it affects what the evidence means.** The frontend suite
previously reported failures that were machine-load artifacts: tests that pass in isolation
were timing out inside a 5 s default and a 1 s `waitFor` budget while 11 workers oversubscribed
the machine. The budgets and worker count are now explicit and measured, and the suite runs
**171 files / 819 tests with 0 failures**. No assertion was weakened, skipped or deleted to
reach that number.

**Position unchanged on the two questions that actually gate revenue.**

| Question | Answer, unchanged |
| --- | --- |
| Can Persian narration run today? | No. Configured and selected, still `provider_eligible: false` / `unresolved`; blocked pending Google's written determination and the EEA paid-service terms |
| Is the adult boundary a compliance finding? | No. It is enforced scoping plus a recorded attestation; no regulator, auditor or provider has ruled on it |

*Verification:* the substitute runner (not pytest) passes; typecheck, `i18n:check`,
`architecture:check` (938 modules, 0 violations), eslint on the changed files, and the full
frontend unit suite all clean. A live isolated deployment was driven through registration
refusal, sign-in, the gate in English and in Persian (`dir="rtl"`), acceptance, reload
persistence, a second account's independent gate, and the guardian/learner refusals. No
provider was contacted and nothing was billed.


## Phase 4.12.20 — the pre-session endpoint a security review would have found first

**One defect closed, and it was the embarrassing kind.** `GET /api/settings/ui` answered
**500** to every caller in any deployment with accounts enabled. The route is public on
purpose — the sign-in and registration pages bootstrap the interface language before a
session exists — but its handler resolved *per-account* storage, and with no identity bound
that resolution raises `MissingIdentityError`. It was recorded last phase rather than patched,
because the fix depended on deciding what a pre-session endpoint is allowed to read.

**The contract now, stated in one sentence:** the route answers with the caller's own
presentation preferences when the request carries a usable session, and with the documented
defaults when it does not. Never with somebody else's, never with a 500, and never with
anything beyond `theme`, `language` and `response_language`. Three consequences worth a
reviewer's attention:

| Caller | Before | Now |
| --- | --- | --- |
| Signed out (auth enabled) | `500` | `200` + defaults |
| Signed in, accepted | `500` | `200` + that account's stored values |
| Signed in, not yet accepted | `500` | `200` + defaults (the exemption list stays at four paths) |
| Single-user install | install's own values | unchanged |

No credential is advertised on the operation: the new optional-identity dependency reads the
`Authorization` header and `dt_token` cookie off the request object instead of declaring them
as parameters, so `contracts:check` sees the published schema unchanged. There is no
account-data, provider-key or administrative exposure in the projection — the same three
fields as before.

**The local install is finished, and it fails closed in every direction tested.** Declared
`adults_only` with `AUTH_ENABLED=false`: the gate appears with the install's own sentence and
no sign-out button (there is no session to end); accepting writes `local_install` and no
account id; the application loads and survives a full backend restart; a corrupt store returns
`503` and grants nothing; another account's acceptance record does not satisfy the install;
accepting afterwards preserves that record rather than replacing the file. One dead end
remains by design: an unreadable store cannot be accepted past, because silently rewriting a
file that failed to parse hides the disk or permission fault that produced it. The refusal is
now legible in the reader's language and names the operator action.

**A localization defect that no unit test could see.** On a cold load in Persian, the gate
rendered its English strings over a `dir="rtl" lang="fa-IR"` document: the i18n provider that
loads a non-English catalog was nested *inside* the gate, so while the gate was showing, the
catalog was never loaded. Every existing test passed because each one handed the gate a
prepared translation instance. The provider now sits above the gate; the browser shows the
Persian sentence, the Persian disclaimer, the version line and the accept button, and a node
test pins the composition so a future refactor cannot silently re-invert it.

**What this does not change.** The declaration is still an attested statement — no date of
birth, no identity check, no regulator or provider finding — and the policy version was not
bumped, so every acceptance already on record still means what it meant. Persian narration is
still blocked: `fa-IR` resolves to Gemini `gemini-3.8-flash-tts` / `Charon`, eligibility
`unresolved`, `DEEPTUTOR_GEMINI_TTS_ELIGIBILITY`, `DEEPTUTOR_GEMINI_TTS_PRODUCTION` and
`DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS` all unset (the allowlist resolves to an empty set),
and no provider was contacted or billed in this phase.

**Test-integrity note.** Two German catalog-quality assertions were failing at the start of
this phase, on strings added by the previous phase: a formal imperative (`Wählen Sie`) and an
off-glossary term for guardian (`Erziehungsberechtigte` instead of `Betreuungsperson`). Both
are fixed in `de` and `de-AT`. The suite is not reported green by relaxing a rule: the rules
that caught them are unchanged.

*Verification:* substitute runner **629 passed, 0 failed** (not pytest); `test:node` 1,404
passed; `test:unit` **173 files / 831 tests**, 0 failures; `typecheck`, `contracts:check`,
`architecture:check` (938 modules), `i18n:check`, `build` and `perf:check` all exit 0; `lint`
0 errors / 50 pre-existing warnings.

*Decisions still open, unchanged and now one fewer:* the Google written determination for the
intended audience, the EEA/Swiss/UK paid-service and data-processing review, and whether an
attested declaration is the long-term age boundary. The `/api/settings/ui` identity question is
closed.

## Phase 4.13.1 — the learner's own progress, and refusals that stopped being invisible

**What is now proven by execution, not by reading code.** One adult learner journey runs end to
end on persisted state with no model configured: upload a PDF → ingestion reports `ready` with a
page count → open it in the reader (a position is written on open) → the library row reports the
account's own furthest progress, in the reader's language → practise from an imported question
bank (server-checked answers for choice questions, self-report for free text) → the scheduler
records the review, and `/learning/practice` shows it after a reload.

**Three defects were found by using the product, all on the boundary between an unacknowledged
account and the shell it can already see.**

| Defect | Evidence | Fix |
| --- | --- | --- |
| Protected requests fired while the gate was showing | 72 `403`s in one cold load: `/api/dashboard/learning-index`, and `/api/task-board` polled repeatedly | the gate mounts nothing until the audience answer is known; the navigation moved inside the gate. Same cold load is now one request |
| The learning hub rendered English inside Persian | 19 of 24 surface strings were English copies in `fa-IR` while key-presence passed | translated; `de`/`de-AT`/`pl`/`uk`/`zh` were already 0 English-identical |
| A learner's reading was invisible outside a settings page | position persisted per material, library row said nothing | `reading_progress` added to the library payload and the row; `null` until opened, furthest rather than last viewport |

**Data ownership and integrity, unchanged in mechanism and now covered on the new field.** The
library row still comes from the account's own catalogue with `_material_allowed` applied, and the
position comes from that account's learning store — the caller's identity is the server's, never a
request field. Positions keep latest and furthest separately, so going back to an earlier page is
not recorded as lost progress. Published lesson content and historical assessment results are not
touched by any of this.

**Provider posture, unchanged.** Reading quizzes, book quizzes and graded free-text answers need a
configured model; none is configured in this environment, so those legs are reported as blocked
rather than mocked into looking complete. No speech, image, video or LLM request was made; the
Gemini eligibility gate and the egress allowlist were not touched.

**Operator guidance for the one deliberate dead end.** An unreadable `data/system/audience_acceptance.json`
still blocks every account and is still never rewritten by the application. The server log now
names the file, the failure category (`invalid_json`, `permission_denied`, `not_a_file`,
`io_error`, `unexpected`) and the remedy for that category, with no account id or record contents;
the learner sees one translated sentence. Repair, then restart: an invalid file must be fixed or
restored; deleting it is only correct if every account can be asked to accept the declaration again.

*Verification:* `typecheck`, `contracts:check`, `architecture:check` (938 modules), `i18n:check`,
`build` and `perf:check` all exit 0; `lint` 0 errors / 50 pre-existing warnings; `test:node`
**1,405 passed**; `test:unit` **173 files / 832 tests**, 0 failures; substitute Python runner
**678 passed / 0 failed / 0 skipped** (not pytest — none is installed here). Browser evidence:
`fa-IR` (RTL, translated hub and library), `de` (gate, translated corrupt-store refusal, library
`33 % gelesen`), `en` (`33% read`).

**Phase 4.13.2 closed the two holes this audit left open, and found a third.**

| Defect | Evidence | Fix |
| --- | --- | --- |
| The hub's reading card carried no progress | positions are per material; the card is a workspace and `LearningActivity.progress` was never set for reading | `reading_progress` added to the workspace payload, weighted by units, derived from the same position records the library shows |
| Persian plural labels were English | `fa-IR` `_one`/`_other` values for materials/pages/collections/sections/files were the English strings | ten values translated; the library renders `1 منبع` / `6 صفحه` |
| A hub born in a hidden tab never loaded | the mount used the same hidden-tab guard as polling, so `visibilityState === 'hidden'` skipped the one fetch | first load always runs; polling/focus/visibility refreshes still wait to be seen |

**Chat upload was audited, not rebuilt, and is chat-only by contract.** The composer's hidden
`<input type="file">` (accept list from `lib/doc-attachments.ts`) feeds base64 `PendingAttachment`s
that ride a turn; the runtime stores the original under the session's attachment directory and
extracts text for the model (`services/session/turns/executor.py`), served back through
`/files/attachments/{sid}/{aid}/{fn}`. It never enters `ReadingStore`, so it is not a library
material. Browser evidence: a 2,975-byte synthetic PDF attached through that input showed the chip
*This turn only*, sending it wrote the file under the session directory, the file was served back
byte-for-byte, and the library still held exactly one material (`counts.all: 1`). The turn ends
`failed` with no model configured — the expected blocked state.

*Collection progress is a projection, not a second store:*
`deeptutor/reading/progress.py` converts each material's furthest percentage to units and reports
`units read / units held`; a collection with nothing opened, or with no material whose length is
known, answers `percent: null` instead of a number. Tests: 14 cases in
`tests/reading/test_workspace_progress.py`, 2 in
`tests/multi_user/test_reading_workspace_progress_isolation.py` (another account sees an empty hub
and a 404 on the collection route), 6 in `tests/api/test_chat_attachment_contract.py`.

*Verification:* `typecheck`, `contracts:check`, `architecture:check` (938 modules / 2,966
dependencies), `i18n:check`, `build` and `perf:check` all exit 0; `lint` 0 errors / 50
pre-existing warnings; `test:node` **1,407 passed**; `test:unit` **173 files / 832 tests**, 0
failures; substitute Python runner **701 passed / 0 failed / 0 skipped** plus
`test_reading_material_authorization` re-run at **59 passed**. Browser evidence: hub `83%` / `83 %
gelesen` / `83٪ خوانده‌شده` with no ring before the first page was opened, library agreement, and
survival of a reload.
