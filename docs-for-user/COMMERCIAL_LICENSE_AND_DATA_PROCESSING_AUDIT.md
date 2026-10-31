# Commercial License, Provenance and Data-Processing Audit (Phase 4.2)

Audit date: 2026-10-23. Read-only assessment of the working tree in `D:\Project\DeepTutor-Product`.
Companion to [COMMERCIAL_READINESS_AUDIT.md](COMMERCIAL_READINESS_AUDIT.md), whose decision IDs
(L-1…L-9, D-1…D-11) and risk IDs (CR-xx) are reused unchanged.

**This is not legal advice and grants no clearance.** It separates five kinds of statement, labelled
in the text:

- **[Repo]** a verified repository or local-environment fact (file and line given);
- **[Ext]** verified official upstream text or metadata (source in section 12, retrieved 2026-10-23);
- **[Tech]** technical interpretation of the code and distribution;
- **[Legal?]** an open question for qualified legal or privacy counsel;
- **[Owner]** a product or business decision.

"Read by delegated pass" marks code facts gathered by a read-only sub-audit whose key claims were
spot-checked (section 6 states which).

---

## 1. Executive summary and release gate

**Release gate: not cleared.** No commercial release should proceed until three license questions
(L-1 PyMuPDF, L-3 Apache notices/distribution, L-4 trademarks) and the data-processing position
(L-9) are decided by the owner with counsel, and until the Phase 4.1 containment is committed (D-1,
D-2). Nothing in this phase changed that; it prepares the decisions.

What the evidence shows:

1. **PyMuPDF is a core dependency of every install path and the default PDF engine** [Repo]. It is
   dual-licensed AGPL-3.0 or Artifex commercial [Ext]. The constraint `PyMuPDF>=1.26.0` has no upper
   bound, so a build today resolves to **2.0**, which bundles the former PyMuPDF Layout and
   PyMuPDF4LLM code [Ext]. The optional `parse-pymupdf4llm` extra (`pymupdf4llm>=1.28.2`) may resolve
   the 1.x line, where `pymupdf-layout` 1.x was published under **PolyForm Noncommercial or an Artifex
   commercial license** [Ext]; whether such a resolution happens was not verified. This is the
   highest-impact license item (CR-02, new LD-02).
2. **Redis 7.4 (RSALv2/SSPLv1) is started as a sidecar by all three compose files but is used only if
   the operator configures `redis` coordination** (default `memory`) [Repo/Ext]. The Python client
   `redis` 6.4.0 is MIT [Repo].
3. **pyte 0.8.2 is LGPL-3.0** [Repo/Ext], a core dependency imported lazily for one admin feature.
4. **The codebase is upstream's** (3,875 tracked files, 0 product commits) under Apache-2.0 with HKU
   copyright [Repo/Ext]. Apache-2.0 §6 grants no trademark rights [Ext]; the product is still
   branded DeepTutor with upstream logos (CR-04).
5. **Assets:** no standalone font files are tracked; UI fonts Geist (OFL-1.1 [Ext]) and Lora (license
   not verified) are fetched at build time by `next/font/google`. The Tahoma font in the Persian test
   fixture is a **full-looking, Editable-level embedding** (fsType `0x0008`; the Phase 2.3 text said
   "installable" and is corrected) and ships only with the source repository, not with images.
   Brand icons of ~40 third parties are bundled; the llama.cpp mark carries a commercial
   nominative-use grant on top of CC BY-NC 4.0 [Repo].
6. **Data egress:** a fresh install configures no LLM, embedding, voice or generation provider
   [Repo]. Once an LLM is configured, it receives prompts, chat history, extracted document text,
   images, retrieved chunks, memory and learner-profile text. **Web search defaults on and falls back
   to DuckDuckGo via the third-party `ddgs` scraping library** whenever the configured search provider
   is missing or fails [Repo/Ext]. Cloud document parsing (MinerU, PageIndex) sends **raw files** but
   is off by default. The browser loads KaTeX from jsDelivr and embeds GeoGebra/YouTube/Bilibili.
   There is **no global switch to disable external processing** and no per-user consent [Repo].
   Provider retention/training/region terms are **unresolved** because no provider has been selected
   (L-9).

---

## 2. Repository and worktree provenance [Repo]

| Item | State |
| --- | --- |
| Root / HEAD / branch / tag | `D:/Project/DeepTutor-Product`, `a31d82624c27d75f4e771d4fcb78dce16470b383`, `main`, `v1.6.15` |
| HEAD vs upstream | equal to `upstream/main` (last local fetch); 0 product commits |
| Worktree at start of 4.2 | 69 entries (Phases 1.4–4.1, all uncommitted) |
| At HEAD only | upstream `pull.yml` (hard reset to `HKUDS:main`), `docker-release.yml`, `pypi-release.yml`, upstream update path |
| Phase 1.4–4.1 containment (worktree only) | publishing workflows and `pull.yml` removed with inert copies under `docs/upstream-reference/`; self-update locked; least-privilege CI permissions; policy tests |
| Not verifiable locally | GitHub App installations (Pull), live default branch, repository settings, PyPI/GHCR permissions |
| Remotes (no credentials embedded) | `origin` SSH alias `github-personal` → `hassanbht/SmartTutor`; `upstream` → `github.com/HKUDS/DeepTutor` |

No lock file exists for Python (`pyproject.toml` ranges and floors only); `web/package-lock.json`
(lockfile v3) exists. **Installed versions below describe this audit machine's system interpreter and
the Phase 3.11 test venv, not a production resolution.**

---

## 3. Component / license / provenance matrix

Use: S = shipped in wheel or image, RT = imported at runtime, O = optional extra or operator choice,
B = build only, T = test only.

### 3.1 Python

| Component | Declared | Tested / installed here | Where used [Repo] | Use | License evidence | Distribution / use concern | Conf. |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **PyMuPDF** | core `dependencies` `PyMuPDF>=1.26.0` (`pyproject.toml:73`), `cli` extra (`:137`), `requirements/cli.txt:52` (→ `server.txt` → `partners.txt` → `requirements.txt`, which `Dockerfile:98-99` installs), `packaging/deeptutor-cli/pyproject.toml:62`; runner image unpinned (`Dockerfile.runner:63-71`) | 2.0 / MuPDF 1.28.5 (system and venv) | 12 production modules: `reading/{export,extract,inventory,page_render}.py`, `services/rag/{source_pages,source_visuals}.py`, `rag/pipelines/llamaindex/document_loader.py`, `services/research/primitives.py`, `parsing/engines/mineru/normalization.py`, `parsing/engines/pymupdf4llm/engine.py`, `utils/document_images.py`, `utils/pdf_text.py` (default `PyMuPDFTextBackend`, `:619-627`) | S, RT (default engine) | wheel metadata "Dual Licensed - GNU AFFERO GPL 3.0 or Artifex Commercial License"; the 2.0 wheel's `COPYING` is that single 64-byte line (no AGPL text) [Repo]. PyPI: AGPL v3 or Artifex commercial [Ext] | AGPL obligations (source offer to network users of modified versions; conveyance terms) vs. commercial license [Legal?]; the default stays PyMuPDF (owner decision pending) | High |
| PyMuPDF 2.x bundled modules (`pymupdf/layout`, `pymupdf4llm` shim, `pymupdf_layout` shim) | not declared directly; local 2.0 metadata lists `Requires-Dist` `pymupdf4llm==2.0`, `pymupdf-layout==2.0`, `onnxruntime`, `networkx` … [Repo]; PyPI page says "No mandatory dependencies" [Ext] — **discrepancy unresolved** | 2.0 shims (4 files each, no license metadata) | imported only via the optional `pymupdf4llm` parse engine (`parsing/engines/pymupdf4llm/engine.py`) | S (inside PyMuPDF wheel) | PyPI: pymupdf-2.x "now contains the layout code" and the 4llm code; the shim packages are placeholders [Ext] | covered by PyMuPDF's license in 2.x per PyPI text [Ext]; confirm with Artifex [Legal?] | Med |
| `pymupdf4llm` (extra `parse-pymupdf4llm`, `>=1.28.2`, `pyproject.toml:232`) and `pymupdf-layout` 1.x | optional | not resolved here for 1.x | optional parse engine | O | `pymupdf-layout` 1.27.2.3 on PyPI: "Other/Proprietary License (Dual Licensed - Polyform Noncommercial or Artifex Commercial License)" [Ext] | if any install resolves 1.x layout code, commercial use needs an Artifex license [Legal?]; resolution not verified [Tech] | Med |
| pypdfium2 + PDFium | core `>=5.14.0,<5.15.0` (uncommitted) | 5.14.0 (venv), 5.12.1 (system, outside range) | alternate text backend, not default | S, RT | wheel `LICENSES/{Apache-2.0,BSD-3-Clause,CC-BY-4.0}` + `BUILD_LICENSES/` [Repo] | ship PDFium notices with binaries | High |
| **pyte** | core `pyte>=0.8.1` (`pyproject.toml:39`; cli and packaging mirrors) | 0.8.2 | lazy import in `services/subagent/claude_models.py:153` (scrapes Claude Code's `/model` TUI) | S, RT (one admin path) | classifier LGPLv3; dist `LICENSE` = LGPL v3 text [Repo]; PyPI LGPLv3, repo `selectel/pyte` [Ext] | LGPL conditions on distribution (notice, allow replacement of the library) [Legal?]; unmodified pure-Python use [Tech] | High |
| redis (client) | core `redis>=5.0.0,<7.0.0` (`:93`), server extra (`:181`) | 6.4.0, MIT [Repo] | turn coordination when configured | S, RT | MIT | none material | High |
| certifi, tqdm | transitive | MPL-2.0; MPL-2.0 AND MIT [Repo] | — | S | MPL file-level copyleft (unmodified use) | notices | Med |
| qrcode | core | 8.2: "BSD" + an "Other/Proprietary" classifier [Repo] | device pairing | S | inconsistent metadata | confirm license file [Tech] | Low |
| ddgs (DuckDuckGo search fallback) | via search providers | not checked | `services/search/providers/duckduckgo.py` | S, RT | PyPI: MIT; "metasearch library … for educational purposes only" [Ext] | whether automated querying complies with search engines' terms [Legal?] | Med |
| Optional extras not installed here (manim, matrix-nio/libolm, lightrag-hku, graphrag, markitdown, liteparse, docling models, mineru) | extras | — | — | O | not checked | must be reviewed before an extra is enabled in a product build | Low |

### 3.2 Services and images

| Component | Evidence [Repo] | License [Ext] | Use | Concern |
| --- | --- | --- | --- | --- |
| Redis server | `redis:7.4-alpine` in `compose.yaml:70`, `docker-compose.yml:31`, `docker-compose.ghcr.yml:46`; started on `deeptutor`'s `depends_on`; the app uses it only with coordination backend `redis` (default `memory`, `runtime/coordination/settings.py:20-21`; required for `backend_workers>1`) | 7.2 and earlier BSD-3; **7.4.x RSALv2 or SSPLv1**; 8.x RSALv2, SSPLv1 or AGPLv3 | O (operator pulls the image; not built by the product) | hosted-service terms of RSALv2/SSPLv1 [Legal?]; alternatives are an owner choice (L-2) |
| PocketBase | `ghcr.io/muchobien/pocketbase:latest`, `pull_policy: always`, bound to `127.0.0.1` (`compose.yaml:91-113`) | not verified | O (off unless `pocketbase_url` set) | unpinned third-party community image |
| Base images and apt packages | `node:22-slim`, `python:3.11-slim`; LibreOffice, git, fonts-noto-cjk, fonts-liberation (app); build-essential, nodejs, fonts-wqy-zenhei (runner) | not verified | S if images are distributed | OS-level notices/source offers if images are delivered to customers [Legal?] |

### 3.3 JavaScript / npm (`web/package-lock.json`, lockfile v3) [Repo]

Root `opentutor-web`, 27 dependencies, 21 devDependencies; 1,030 packages: 437 production-tree,
530 dev, 58 optional, 5 dev-optional. Production-tree license fields: MIT 338, ISC 58, Apache-2.0 13,
BSD-3-Clause 12, others below. "Production tree" means reachable from runtime dependencies; which files
end up in the `output: "standalone"` build (`web/next.config.js:116`) was not measured because no build
was run.

| Package (version) | Field | Pulled by | Note |
| --- | --- | --- | --- |
| buffers 0.1.1, chainsaw 0.1.0, traverse 0.3.9 | none / "MIT/X11" | `binary` → `chainsaw` | missing or non-SPDX field; a missing field is not evidence of a proprietary license [Tech] |
| format 0.2.2 | none | `fault` | as above |
| khroma 2.1.0 | none | `mermaid` | as above |
| jszip 3.10.1 | `(MIT OR GPL-3.0-or-later)` | docx-preview, epubjs, exceljs | elect MIT in notices [Owner/Legal?] |
| dompurify 3.4.0 | `(MPL-2.0 OR Apache-2.0)` | jspdf, mermaid | elect Apache-2.0 |
| caniuse-lite | `CC-BY-4.0` | next (and dev tooling) | attribution in notices |
| `@img/sharp-*`, `sharp-libvips-*` | LGPL-3.0-or-later (optional) | next → sharp | whether sharp is present in the standalone output was not verified |
| rgbcolor 1.0.1 | `MIT OR SEE LICENSE IN FEEL-FREE.md` (optional) | — | read the referenced file before release |
| lightningcss*, axe-core | MPL-2.0 (dev) | build/test only | B |
| `web/vendor/thinking-orbs` | MIT LICENSE + `THIRD_PARTY_NOTICES.md` entry | vendored | keep notice |

An SPDX field does not establish the license of every file or asset inside a package [Tech].

---

## 4. Upstream source and trademark findings

- [Repo] All 3,875 tracked files come from upstream commits; the product adds 29 untracked files and
  modifies or deletes 44 tracked files, all uncommitted. No modified file carries an Apache-2.0 §4(b)
  change notice. There is no `NOTICE` file in the product or upstream. `LICENSE` (Apache-2.0, "Copyright
  2025 Data Intelligence Lab, The University of Hong Kong") includes non-standard appendix wording
  inherited from upstream. `THIRD_PARTY_NOTICES.md` lists three MIT sources. `CITATION.cff` cites the
  DeepTutor paper.
- [Ext] Upstream `HKUDS/DeepTutor` shows Apache-2.0, `THIRD_PARTY_NOTICES.md`, a "Cite this repository"
  option and latest release v1.6.15 (2026-10-19). No trademark or logo policy was visible on the
  repository page (page partly read).
- [Ext] Apache-2.0 §4: give recipients the license; mark modified files; keep copyright, patent,
  trademark and attribution notices; propagate any `NOTICE`. §6: no permission to use the licensor's
  trade names, trademarks or product names beyond describing the origin of the work.
- [Tech] Copyright licensing of the code is permissive; obligations attach when the work is
  distributed (wheels, images, possibly the browser bundle). Whether a hosted service with a delivered
  web bundle counts as distribution of the backend is [Legal?].
- [Tech] The name "DeepTutor", the logos (`web/public/logo*.png`, `banner.png`, favicons,
  `assets/figs/logo/*`), the API title, package name `deeptutor`, CLI name and About page links are
  upstream identity, not covered by the code license. [Owner] D-4 decides the product identity;
  [Legal?] L-4 decides which attribution must remain (e.g. "based on DeepTutor by HKU" wording).
- [Repo] Hard-coded upstream network references remain in the product: release feed
  `api.github.com/repos/HKUDS/DeepTutor` (gated off), README badges (documentation only), skill hub
  `eduhub.deeptutor.info` (user-initiated).

---

## 5. Asset, font and icon findings

| Asset | Evidence [Repo] | License / permission | Shipped? | Finding |
| --- | --- | --- | --- | --- |
| DeepTutor logos, banner, favicons, screenshots, roster SVGs | `web/public/`, `assets/` | none in repo; upstream brand | S (`web/public` copied into the image, `Dockerfile:172`) | trademark/brand question (L-4, D-4) |
| UI fonts Geist, Lora | `web/app/layout.tsx:2,14-20` via `next/font/google` | Geist: SIL OFL-1.1 [Ext]; Lora: **not verified** (official page did not render the license) | S (self-hosted copies in the build output) | include OFL notices; verify Lora |
| Image fonts | fonts-noto-cjk, fonts-liberation (app image), fonts-wqy-zenhei (runner) | not verified | S (images) | notices if images are delivered |
| Standalone font files in repo | none tracked or untracked (`git ls-files` for ttf/otf/woff/woff2/eot) | — | — | — |
| **Persian fixture** `tests/fixtures/pdf_text/persian_mixed.pdf` | untracked but explicitly un-ignored (`.gitignore:32`); one embedded font, xref 11, `CIDFont+F1` (Type0, TrueType), 335,748 bytes, 23 tables incl. `DSIG`, **4,495 glyphs**; name table: Tahoma Regular, Version 7.01, © 2020 Microsoft, "Microsoft supplied font. You may use this font to create, display, and print content as permitted by the license terms … of the Microsoft product"; **OS/2 fsType `0x0008`**; document info has author/title/producer/dates (values not reproduced) | OpenType spec: `0x0008` = **Editable embedding** (may be embedded and temporarily loaded; documents may be edited) [Ext]. Microsoft FAQ: document embedding following the spec is allowed; no special restrictions on distributing such documents unless the creating application was licensed only for home/student/non-commercial use; Windows fonts may not otherwise be redistributed [Ext] | **T only**: images copy `deeptutor/`, `deeptutor_cli/`, `scripts/`, web output, never `tests/` (`Dockerfile:170-180`); would be published with the source repository if committed | Phase 2.3 mis-stated the level as "installable" and called the stream a subset; corrected in `PDF_BACKEND_PILOT.md`. Not a subset as far as can be established. Embedding flags do not by themselves establish permission (licence of the creating application; Win32 "application distributed with documents" wording) [Legal?] (L-7). The PDF carries personal/company metadata [Owner] |
| Provider icons | `web/public/provider-icons/` 63 files; `sources.json` (checked 2026-10-07): 5 LobeHub MIT SVGs, 21 "Official website asset" copies, rest vendored from LobeHub per its note; `LICENSE.lobehub` (MIT) | MIT covers the SVG files from LobeHub, not the marks; provider-website copies have no license file | S | trademark/nominative use per provider [Legal?] (L-5) |
| llama.cpp marks | `llama-cpp.svg`, `llama-cpp-dark.svg`; `LICENSE.llama-brand` (CC BY-NC 4.0); `llama-BRAND-USAGE.txt` grants commercial reproduction "for the purpose of identifying or referring to Llama.app and Llama.cpp", excludes implying endorsement; attribution by naming the source repository | CC BY-NC bars commercial use [Ext]; the separate written grant permits commercial nominative use [Repo] | S | appears covered for nominative use; attribution placement to confirm [Legal?] |
| Agent icons | `web/public/agent-icons/` 6 files; README: copied from each project, "Brand and trademark rights remain with their respective owners" | none | S | copyright licence of each source file not recorded [Legal?] |
| Knowledge-engine icons | 7 files (GitHub org avatars incl. HKUDS, Microsoft; vendor logos Tencent, Obsidian, MarginNote) | none | S | as above |
| Built-in skills | `deeptutor/skills/builtin/{docx,pdf,pptx,xlsx,skill-creator}/SKILL.md`, top-level `SKILL.md` | none | S | provenance not documented (names mirror a public skills set; derivation not verified) |

---

## 6. External data-egress and provider inventory

Sources: a delegated read-only trace of `deeptutor/` and `web/` plus direct verification of the rows
marked **V** (code re-read in this phase). Other rows are "read by delegated pass" (**R**). No request
was sent to any endpoint; no user data was read.

Cross-cutting facts: a fresh catalog has no connections (`services/config/model_catalog.py:243-251`, R);
no global offline/egress switch exists (R, grep); per-user controls cover LLM grants
(`multi_user/model_access.py`) and tool grants, not embeddings or search (R); DeepTutor user ids,
usernames and emails are not added to provider requests (R); request bodies are not logged, some
error paths log truncated provider responses (≤2,000 chars) (R).

| # | Path | Entry points | Default reachable? | Data leaving the deployment | Ids sent | Status |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | LLM chat/completions (~40 cloud provider specs; local Ollama/LM Studio/llama.cpp/OVMS) | `services/llm/factory.py`, `provider_core/*`, `provider_registry.py` | only after an LLM profile is configured; nothing preconfigured | prompts, full chat history, extracted attachment text, chat images (prior images re-sent), retrieved chunks and citations, memory and **learner-profile text** in the system prompt (`agents/loop/prompt_blocks.py:163-172`), tool results | provider-account ids (Codex `chatgpt-account-id`, CodeBuddy `X-User-Id`); random `x-session-affinity`; OpenRouter app headers | R |
| 2 | Embeddings | `services/embedding/adapters/*` | only when configured | all knowledge-base chunk text, queries; images if multimodal | no | R |
| 3 | Vision captioning | reading: `reading/captions.py`; KB ingest: `llamaindex/document_loader.py:500-534` | reading: `image_caption` default **False** (`runtime_settings.py:275`, V); KB ingest: **implicit**, runs when the embedding model is multimodal and the LLM supports vision (V: `supports_multimodal_contents` gate) | raw image bytes (base64), MIME, image filename | no | V |
| 4 | MinerU cloud parsing | `parsing/engines/mineru/cloud.py` | `mode` default `local`, token `""`, base `https://mineru.net` (`runtime_settings.py:192-195`, V); default engine `text_only` (`:186`, V) | **raw file bytes** (PDFs split ≤180 pages), original filename, OCR/language flags | no (bearer token) | V gate / R payload |
| 5 | PageIndex Cloud, Tencent IMA, WeKnora, LightRAG server, Kiwix | `services/rag/pipelines/pageindex/*`, `ima/transport.py` | per-KB provider choice; default KB provider `llamaindex` (local) | PageIndex Cloud: **whole documents** and queries; IMA: media/notes; others: to the operator-set URL | no | R |
| 6 | **Web search** | `services/search/*`; fallback `SEARCH_FALLBACK_PROVIDER = "duckduckgo"` (`provider_runtime.py:123`, V), appended after any configured provider (`:1512-1513`, V); default tools include `web_search` (and `exec`) in several capabilities (`web/features/capabilities/presentation.tsx`, V) | **yes once an LLM exists**: no key needed; on by default | LLM-written queries that can contain user text | no | V |
| 7 | Paper search / research | arXiv, alphaxiv, GitHub, Zotero | when the tool runs; `paper_search` default in Research | queries, ids | no (Zotero/GitHub tokens if set) | R |
| 8 | URL import, crawl, video transcripts | `tools/web_fetch.py` (SSRF guard), `web_source/crawler.py`, YouTube/Bilibili APIs | user/tool action | target URLs (GET) | no | R |
| 9 | Voice TTS/STT | `voice/adapters/*` | only when configured | TTS text; **STT audio** | no | R |
| 10 | Image/video generation | `imagegen`/`videogen` adapters | only when configured | prompts, reference images | no | R |
| 11 | Partners (IM channels: Telegram, Slack, Feishu, WeCom, Matrix, Email, …) | `partners/channels/*` | channel `enabled` default False; partner must be created | replies containing user and KB content; attachments | IM platform ids | R |
| 12 | Subagent CLIs (Claude Code, Codex, Grok, Kimi, opencode, Hermes remote, …) | `services/subagent/*` | usable when the CLI is installed on the host or a remote URL set; `permission_mode = "bypassPermissions"`, `forward_images = False`, Codex `network_access = False` (`services/subagent/config.py`, V) | consult prompts with chat context; the CLIs contact their own vendors | no | V (config) / R |
| 13 | MCP servers, CLI apps, skill hub, plugins | `mcp/*`, `skill/hub.py` | when configured; MCP deny-by-default for non-admins | tool arguments (any context) | user-set headers | R |
| 14 | Host-subprocess exec | `sandbox_allow_subprocess=True` (CR-32) | default on (APPLICATION isolation) | model-written code may reach the network (no network isolation in the restricted backend; Inferred) | — | Inferred |
| 15 | PocketBase | `pocketbase_client.py`, `session/pocketbase_store.py` | `pocketbase_url` default `""` | full chat sessions, usernames, passwords, KB metadata — to any configured URL | yes | R |
| 16 | Search moderation / Web Risk | `search/source_filter.py` | defaults False; reads `OPENAI_API_KEY`, which `llm/config.py` may fill with a **non-OpenAI** provider key that would then be sent to `api.openai.com` | result titles/snippets | no | R (defect candidate) |
| 17 | Browser third-party loads | KaTeX from `cdn.jsdelivr.net` (`web/lib/iframe-html.ts:12-17`, V); GeoGebra script; YouTube/Bilibili embeds | whenever such content renders | client IP, Referer, user agent (to the CDN/embed host) | — | V (KaTeX) / R |
| 18 | Next.js telemetry | `NEXT_TELEMETRY_DISABLED` not set in `Dockerfile`, `web/scripts/build.mjs`, `dev.mjs` (V, grep) | `next build` / `next dev` | anonymous build metadata, no user data [Ext] | — | V |
| 19 | Model/weight downloads | reranker (HuggingFace), MinerU/Docling local models (`allow_local_model_download` default False), tiktoken BPE | when configured / first use | none (downloads) | — | R |
| 20 | Upstream version check | `services/app_update.py` | off (env + setting) | version only | — | V (Phase 4.1) |

**Provider terms.** Retention, training use, processing region and deletion terms depend on which
provider and account type the owner selects; none is selected in the repository. They are therefore
**unresolved** for every row. MinerU's terms could not be located through official search in this
phase; `ddgs` describes itself as a third-party metasearch library "for educational purposes only"
[Ext], so its suitability for a commercial default is [Legal?]/[Owner].

---

## 7. GDPR-relevant design questions

Facts from the code (no compliance conclusion is drawn):

| Area | Implementation fact | Open question |
| --- | --- | --- |
| Account data | usernames, bcrypt hashes, roles, ids in `data/system/auth/users.json`; avatars; device credentials | retention after deletion; access logging |
| Learning content | uploaded files, extracted text, annotations, chat sessions, memory and learner profiles per user directory | special-category data inside documents (education, health) and minors as users (guardian features exist) [Legal?] |
| Prompts and retrieval context | full context sent to the configured LLM; learner profile included | provider as processor vs. independent controller; DPA; transfer mechanism (EU/Austria to non-EU providers) [Legal?] |
| Logs | JSONL log without a global redaction filter; truncated provider error bodies | log retention and content review |
| Deletion | user deletion removes the account record and avatar, **not** the user's data directory; tokens live until expiry (CR-05, CR-06) | data-subject erasure and access requests cannot be met by product means today |
| Backups | no product backup procedure (CR-09) | retention of personal data in backups |
| Data location / access | single host data root; admins share one workspace (CR-19) | access policy for administrators |
| External processing control | no global disable, no per-user consent, embeddings/search deployment-wide | lawful basis and transparency for each processing purpose [Legal?] |
| Records of processing / privacy documentation | none found in the repository | required documents [Legal?] |

Qualified review is required for: controller/processor roles (operator, product vendor, each
provider), lawful basis per purpose, DPAs and sub-processor lists, international transfers, retention
periods, data-subject rights, minors and special-category data, and whether the default web-search
fallback is acceptable.

---

## 8. Decision register (existing IDs preserved)

Priority: P0 blocks a commercial release; P1 before production rollout; P2 before scaling.
"Decider": Legal = qualified counsel; Owner = product/business owner.

**L-1 — PyMuPDF path.** Question: commercial Artifex license, AGPL compliance, or a reviewed
migration? Evidence: section 3.1 rows 1–3 [Repo/Ext]. State: unresolved; default unchanged.
Unknown: product distribution model; whether any build resolves `pymupdf-layout` 1.x; Artifex terms
and price. Options: (a) purchase a commercial license covering PyMuPDF 2.x (and layout/4llm code) —
no code change, recurring cost; (b) comply with AGPL for the service — source-offer obligations for the
product [Legal?]; (c) evaluate a replacement architecture in a later phase (pypdfium2 adapter exists for
text only; rendering, export annotations, page images and MinerU normalization also depend on PyMuPDF),
large effort; (d) pin and remove the `parse-pymupdf4llm` extra from product builds to avoid the 1.x
PolyForm line regardless of (a)–(c). Decider: Owner + Legal. Priority: **P0**. Depends on: product
distribution model (D-11). Close when: a written decision exists; if (a), the license scope names the
versions and modules used; if (c), a reviewed migration plan with acceptance tests exists; and the
dependency constraint matches the decision.

**L-2 — Redis.** Question: may the product use Redis 7.4 (RSALv2/SSPLv1) for its hosting model?
Evidence: section 3.2 [Repo/Ext]. State: sidecar started by compose; used only when configured.
Unknown: whether production will run more than one worker (Redis required) and who operates it.
Options: keep 7.4 under counsel's reading of RSALv2; pin Redis 7.2 (BSD-3); use Redis 8.x under AGPLv3;
use a Redis-protocol-compatible alternative (not evaluated); or drop the sidecar from single-worker
deployments. Technical impact: coordination code uses the `redis` client (MIT) and should be unaffected
by a protocol-compatible server, but this was not tested. Decider: Legal + Owner. Priority: P1. Close
when: decision recorded and every compose file matches it.

**L-3 — Apache-2.0 notices and distribution.** Question: what must ship with which artifact (license
copy, NOTICE, modified-file marking), and does hosting plus a delivered web bundle count as
distribution? Evidence: section 4 [Repo/Ext]. State: no NOTICE, no modification notices. Options:
generate a notices bundle for wheel, images and web; mark modified files; add a product NOTICE.
Decider: Legal (scope), engineering (mechanism). Priority: **P0** for any distributed artifact, P1 for
hosted-only. Close when: each artifact carries the agreed notices and a release check verifies them.

**L-4 — Trademarks and attribution.** Question: may the product use "DeepTutor", HKU names and logos,
and which attribution must remain? Evidence: section 4, CR-04. State: upstream identity throughout.
Options: obtain permission from the mark holder; rebrand (D-4) while keeping copyright attribution
and citation where required. Decider: Legal + Owner. Priority: **P0**. Depends on: D-4. Close when:
written permission exists or the built product shows no upstream marks except approved attribution.

**L-5 — Third-party brand icons.** Question: can the roughly 70 bundled third-party marks (provider,
agent and knowledge-engine icons) be shown in a commercial product? Evidence: section 5. State: LobeHub MIT SVGs; 21 website copies without license; llama.cpp
grant. Options: keep as nominative use with counsel's approval; replace with generic icons; remove
specific marks. Decider: Legal. Priority: P2. Close when: every bundled mark has a recorded basis.

**L-6 — npm notices.** Question: notices for the shipped web bundle; jszip and dompurify elections;
packages with missing license fields. Evidence: section 3.3. Options: generate notices from the lock;
elect MIT/Apache; confirm the three missing fields from package sources. Decider: Legal (elections),
engineering (tooling). Priority: P2. Close when: notices artifact exists and a license-check job passes.

**L-7 — Persian fixture.** Question: may the Tahoma-embedded PDF be published with the source
repository? Evidence: section 5 (Editable embedding, likely full font, creating application unknown,
personal metadata). State: wording corrected; test-only; untracked. Options: keep with counsel's
approval; regenerate the fixture with an open font (e.g. OFL) and no personal metadata; keep it out of
published repositories. Decider: Legal + Owner. Priority: P3 (P2 if the repository is published).
Close when: decision recorded and the committed fixture matches it.

**L-8 — pyte (LGPL-3.0) and MPL transitives.** Evidence: section 3.1. State: verified licenses.
Options: keep with LGPL notices and replaceability (Python import); make pyte optional (it serves one
admin feature). Decider: Legal. Priority: P3. Close when: recorded in notices or removed from core.

**L-9 — Data-processing position.** Question: which external processing may the product perform,
under which agreements, regions and retention? Evidence: sections 6–7. State: no provider selected;
search fallback on by default; no global switch. Options: disable-until-approved (all external
processing off in the production profile, enabled per provider after DPA review); approve a fixed
provider set; allow operator-chosen providers with documented obligations. Decider: Legal + Owner.
Priority: **P0** before processing real users' data commercially; engineering work (switch, defaults)
can start now. Close when: approved provider list with DPA/region/retention recorded, and the product
enforces it (tests prove non-approved paths are unreachable).

**D-1 — Commit/branch policy for the uncommitted work.** State: open; Phases 1.4–4.2 uncommitted.
Close when: reviewed product commits exist on a product branch. Priority: P0 (owner).

**D-2 — Pull GitHub App.** State: unverifiable locally. Close when: owner confirms uninstallation in
GitHub. Priority: P0 (owner).

**D-3 — Identity provider and session model.** State: open; no change in 4.2. Priority: P1.

**D-4 — Brand name, logo, domain, release channel.** State: open; blocks L-4 closure. Priority: P0.

**D-5 — Store roots for a real inventory.** State: open; no inventory run. Priority: P2.

**D-6 — Launch markets and locales.** State: open. Data-processing note: launch markets affect
transfer and language-provider choices (L-9). Priority: P1.

**D-7 — Shared admin workspace.** State: open. Privacy note: administrators can read each other's
material (section 7). Priority: P2.

**D-8 — PDF routing/remediation policy.** State: open; unaffected by 4.2. Priority: P2.

**D-9 — EPUB Content-Type pinning.** State: open; unaffected. Priority: P3.

**D-10 — Partner exec policy / local single-user mode.** State: open; also an egress question
(partners send content to IM platforms, exec may reach the network). Priority: P1.

**D-11 — Product artifact destinations.** State: open. License note: distribution model (hosted only
vs. delivered wheels/images) changes the scope of L-1, L-3, L-6 and OS-level notices. Priority: P0
input to L-1/L-3.

No decision is marked resolved in this phase.

---

## 9. Commercial-release risk register (license and data processing)

New IDs use the prefix LD-; existing CR- items are referenced, not rewritten.

| ID | Finding | Sev. | Evidence | State | Related | Acceptance criterion | Verification |
| --- | --- | --- | --- | --- | --- | --- | --- |
| LD-01 | PyMuPDF AGPL/commercial is the default engine | P0 | 3.1 | Verified | CR-02, L-1 | L-1 closed | license record matches resolved version; dependency constraint matches decision |
| LD-02 | Unbounded `PyMuPDF>=1.26.0` resolves to 2.x at build time; `pymupdf4llm>=1.28.2` may resolve the 1.x line whose `pymupdf-layout` was PolyForm Noncommercial | P1 | 3.1 [Repo/Ext] | Partially verified (resolution untested) | L-1, CR-10 | locked versions; layout code covered by the chosen license; extra excluded or licensed | lock review; `pip download` resolution check in an isolated environment |
| LD-03 | Upstream brand in product | P0 | 4, CR-04 | Verified | L-4, D-4 | L-4 closed | forbidden-string scan of built UI/API |
| LD-04 | No notices bundle; no modified-file marking | P1 (P0 if artifacts are delivered) | 4 | Verified | CR-15, L-3, L-6 | notices in every artifact | artifact content check |
| LD-05 | External processing on by default without a documented position: DuckDuckGo search fallback (third-party scraper library), web search and exec in default tool sets, implicit KB image captioning | P1 | 6 rows 3, 6 | Verified | CR-13, L-9 | production profile with all external processing disabled until approved; approved list enforced | tests: no outbound call path without explicit enablement (search provider `none`, captioning off, fallback disabled) |
| LD-06 | No global external-processing switch or per-user consent | P1 | 6 | Partially verified | L-9 | single switch plus per-provider allowlist | config tests |
| LD-07 | Redis 7.4 RSALv2/SSPLv1 sidecar | P1 | 3.2 | Verified (Ext) | CR-14, L-2 | L-2 closed | compose lint |
| LD-08 | User deletion leaves personal data; no backup/retention policy | P1 | 7 | Verified | CR-06, CR-09 | erasure workflow and retention policy | erasure test |
| LD-09 | Subagent CLIs run with `bypassPermissions` and contact their vendors | P2 | 6 row 12 | Verified (config) | CR-32, D-10 | policy decision; production profile disables or constrains subagents | config test |
| LD-10 | Browser loads KaTeX from jsDelivr and third-party embeds (user IP to third parties) | P2 | 6 row 17 | Verified (KaTeX) | L-9 | self-hosted assets or disclosed processing | static scan for external URLs in rendered pages |
| LD-11 | Search moderation may send a non-OpenAI provider key to `api.openai.com` | P2 | 6 row 16 | Read by delegated pass | — | key source fixed or feature disabled | unit test on key resolution |
| LD-12 | PocketBase may be an external URL holding sessions and passwords | P2 | 6 row 15 | Read by delegated pass | L-9 | deployment rule: self-hosted only, or DPA | config validation test |
| LD-13 | OS/image package notices and unpinned third-party images | P2 | 3.2 | Partially verified | CR-24, D-11 | SBOM and notices per image | image scan |
| LD-14 | Third-party brand icons | P2 | 5 | Partially verified | L-5 | L-5 closed | asset register |
| LD-15 | npm license hygiene | P2 | 3.3 | Verified (lock) | L-6 | L-6 closed | license-check job |
| LD-16 | Next.js build telemetry enabled | P3 | 6 row 18 | Verified | — | `NEXT_TELEMETRY_DISABLED=1` in builds | build log check |
| LD-17 | Tahoma fixture (Editable embedding, full font, personal metadata) | P3 | 5 | Verified (metadata) | L-7 | L-7 closed | fixture font probe |
| LD-18 | pyte LGPL-3.0, MPL transitives, qrcode metadata | P3 | 3.1 | Verified | L-8, CR-30 | recorded in notices | license manifest |

---

## 10. Decision-dependent remediation options (not implemented)

| Issue | Option A | Option B | Option C | What can proceed now |
| --- | --- | --- | --- | --- |
| PyMuPDF (L-1) | buy Artifex commercial license for 2.x | AGPL compliance (source offer) | replacement architecture in a later phase | pin the version (lock), exclude the 4llm extra from product builds pending decision, inventory every PyMuPDF call (done above) |
| Redis (L-2) | keep 7.4 with counsel's approval | pin 7.2 (BSD-3) | Redis 8 (AGPLv3) or compatible server | keep `memory` coordination for single-worker pilots |
| Brand (L-4, D-4) | permission from mark holder | rebrand with attribution | — | central brand configuration (no name chosen) |
| Icons (L-5) | nominative use approved | generic icons | remove specific marks | asset register |
| Providers (L-9) | disable-until-approved | fixed approved set | operator-chosen with documented duties | production switch and defaults (engineering) |
| Fixture (L-7) | keep with approval | regenerate with an open font | keep out of published repo | none required now (test-only) |

---

## 11. Sequenced roadmap

Ordered by verified release-blocking dependencies. Phase numbers continue the Phase 4.0 roadmap;
data-processing controls are added to 4.3 because they are fail-closed defaults that do not depend on
which provider is later approved.

| Order | Phase / track | Scope | Rationale and priority | Prerequisites / decisions | Acceptance criteria | Evidence / tests | Out of scope |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | **Owner actions for the source of record** (from 4.1) | review and commit Phases 1.4–4.2 to a product branch; merge via reviewed PR; uninstall Pull App; branch/tag protection | P0; every later phase needs a durable base | D-1, D-2 | product default branch contains containment; App absent | containment tests on the product branch | engineering changes |
| 2 | **4.2-legal track (parallel)** | counsel review of L-1…L-9 using this document | P0 for L-1, L-3, L-4, L-9 | D-4, D-11 | each L-item has a recorded decision | decision register updated | implementation |
| 3 | **Reproducibility prerequisite** (part of 4.1 scope, CR-10) | Python lock with hashes in a clean environment; npm lock already present; SBOM generation | needed to know what is distributed (LD-02, LD-13) | owner approval of the toolchain | lock resolves the reviewed versions; SBOM per build | CI install from lock | license decisions |
| 4 | **4.3 Production security and data-processing posture** | fail-closed auth, CORS, exec isolation (CR-03, CR-32, CR-33) **plus** a production profile that disables external processing until approved: search provider `none` and no DuckDuckGo fallback, captioning off, cloud parsers off, subagents off, self-hosted KaTeX, `NEXT_TELEMETRY_DISABLED` | P0/P1; independent of which provider is approved | D-10; L-9 only for later enablement | startup refuses unsafe settings; no outbound path without explicit enablement | startup-refusal tests; egress static tests; mocked-network tests | provider selection; DPAs |
| 5 | **4.4 Identity and authorization** | as Phase 4.0 roadmap | P1 | D-3, D-7 | as Phase 4.0 | cross-user matrix | — |
| 6 | **License remediation implementation** (after decisions) | apply L-1 outcome (license record, pin, or migration plan), Redis choice, notices bundle, icon register, fixture choice | P0/P1 per item | L-1…L-8 decided | artifacts carry notices; constraints match decisions | license-check and artifact checks | buying licenses (owner) |
| 7 | **4.5 Data model and privacy operations** | erasure, retention, backups, PostgreSQL readiness | P1 | L-9 retention decisions; D-5 | erasure and restore tests pass | as Phase 4.0 | — |
| 8 | **4.6 Deployment** | digests, readiness, redaction, secrets | P2 | 6, 7 | as Phase 4.0 | — | — |
| 9 | **4.7 Identity and localization** | brand configuration and replacement, required attribution, `fa-IR`/RTL, `de-AT`, `en` | P0 (brand) / P1 (locales) | D-4, D-6, L-4 | no upstream marks except approved attribution | forbidden-string scan; i18n checks | choosing the brand |
| 10 | **4.8 Release validation** | SCA evidence from the lock, test gates, reviewed artifacts, approved destination | P0 for release | all above, D-11 | signed-off release checklist | full suite, artifact license check | — |

Can proceed safely now (no pending decision): steps 1, 3, 4, 5 and the technical parts of 9 (brand
abstraction, RTL infrastructure). Cannot proceed: enabling any external provider for production (L-9),
replacing or licensing PyMuPDF (L-1), shipping branded artifacts (L-4/D-4), choosing Redis terms (L-2).

---

## 12. Official sources (retrieved 2026-10-23)

| URL | Owner | Version / date | Proposition supported | Definitive for this project? |
| --- | --- | --- | --- | --- |
| https://pymupdf.readthedocs.io/en/latest/about.html | Artifex / PyMuPDF | docs for PyMuPDF 2.0 | PyMuPDF and MuPDF available under AGPL and commercial agreements; contact Artifex for a commercial license; Artifex is MuPDF's exclusive commercial licensing agent | yes for 2.0 |
| https://pypi.org/project/PyMuPDF/ | PyPI / Artifex | 2.0, 2026-10-19 | license metadata "Dual Licensed - GNU AFFERO GPL 3.0 or Artifex Commercial License"; page states no mandatory dependencies | yes for 2.0 (dependency statement conflicts with local wheel metadata) |
| https://pypi.org/project/pymupdf-layout/ | PyPI / Artifex | 2.0, 2026-10-19 | placeholder; "The pymupdf-2.x package now contains the layout code that used to be in pymupdf_layout-1.x" | yes |
| https://pypi.org/project/pymupdf-layout/1.27.2.3/ | PyPI / Artifex | 1.27.2.3 | "Dual Licensed - Polyform Noncommercial or Artifex Commercial License" | yes for 1.x |
| https://pypi.org/project/pymupdf4llm/ | PyPI / Artifex | 2.0, 2026-10-19 | 2.0 is an empty package required by pymupdf-2.x, which contains the 4llm code | yes for 2.0 |
| https://redis.io/legal/licenses/ | Redis Ltd. | current | 7.2.x and earlier BSD-3; 7.4.x RSALv2 or SSPLv1; 8.x RSALv2, SSPLv1 or AGPLv3 | yes for server licenses |
| https://pypi.org/project/pyte/ | PyPI / selectel | 0.8.2, 2023-11-12 | LGPLv3 | yes |
| https://pypi.org/project/ddgs/ | PyPI | 9.16.0, 2026-08-26 | MIT; third-party metasearch library; "for educational purposes only" | version installed here not checked |
| https://github.com/HKUDS/DeepTutor | HKUDS | v1.6.15 (2026-10-19) | Apache-2.0; THIRD_PARTY_NOTICES.md; CITATION.cff; no trademark policy visible (page partly read) | yes for license; trademark policy unconfirmed |
| https://www.apache.org/licenses/LICENSE-2.0 | Apache Software Foundation | 2.0 | §4 redistribution conditions; §6 no trademark grant | yes |
| https://learn.microsoft.com/en-us/typography/opentype/spec/os2#fstype | Microsoft | OpenType 1.9.1 | fsType 0 Installable; 8 Editable embedding and its meaning | yes |
| https://learn.microsoft.com/en-us/typography/fonts/font-faq | Microsoft | current | document embedding allowed when the spec is followed; no special restriction on distributing documents unless the application is licensed only for home/student/non-commercial use; no other redistribution of Windows fonts | general; application-specific terms unknown |
| https://creativecommons.org/licenses/by-nc/4.0/ | Creative Commons | 4.0 | NonCommercial bars use primarily intended for commercial advantage | yes |
| https://github.com/vercel/geist-font | Vercel | current | Geist under SIL OFL-1.1 | yes |
| https://nextjs.org/telemetry | Vercel | current | telemetry on by default for `next build`/`dev`; anonymous build metadata; `NEXT_TELEMETRY_DISABLED=1` disables | yes |

Not verified externally: Lora's license (official page did not render it); MinerU cloud terms (not
found); terms of any LLM, embedding, voice or search provider (none selected); LibreOffice, Debian font
packages, PocketBase image, `sharp`/libvips, Redis-compatible alternatives; whether upstream HKUDS has a
trademark policy outside the repository page.

---

## 13. Unknowns and questions for owner or counsel

1. [Legal/Owner] L-1: which PyMuPDF path, and does any planned build resolve `pymupdf-layout` 1.x?
2. [Owner] D-11: hosted-only or delivered artifacts? This decides the scope of L-1, L-3, L-6 and OS
   notices.
3. [Legal] L-3/L-4: required attribution wording; permission or rebrand for "DeepTutor" and HKU logos.
4. [Legal/Owner] L-9: which providers, under which DPAs, regions, retention and training terms; is a
   DuckDuckGo/`ddgs` fallback acceptable at all?
5. [Owner] Should the production profile ship with all external processing disabled until each
   provider is approved?
6. [Legal] L-2: Redis 7.4 terms for the hosting model, or a different server choice.
7. [Legal] L-5/L-7/L-8: icons, the Tahoma fixture, pyte.
8. [Legal] GDPR roles, lawful basis, minors and special-category data, erasure and retention.
9. [Tech, unverified] Discrepancy between the local PyMuPDF 2.0 wheel's `Requires-Dist` and the PyPI
   statement of no mandatory dependencies.

---

## 14. Change record for Phase 4.2

Files changed: this document (new); `docs-for-user/COMMERCIAL_READINESS_AUDIT.md` (Phase 4.2 section
and links); `docs-for-user/PDF_BACKEND_PILOT.md` (two Phase 2.3 font statements corrected, marked
"Phase 4.2"). No application code, dependency declaration, lock, Docker or compose file, runtime
configuration, schema, asset, test or stored material was changed. No request was sent to any provider
endpoint; only public documentation pages were read. `develop/` was not accessed. Nothing was staged,
committed, fetched or pushed.
