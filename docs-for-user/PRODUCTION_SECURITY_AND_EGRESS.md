# Production Security Defaults and External Egress (Phase 4.3)

This page describes the production safety gates added in Phase 4.3 and how to run the backend
safely. It is a technical control description, **not** a legal or data-processing clearance.

> **No third-party provider is approved for production by this phase.** The approval list is empty
> by default and this repository does not ship a value for it. Legal, licensing and data-processing
> terms (Phase 4.2: L-1…L-9) remain **unresolved**; adding a provider ID below is an operator act that
> should follow those decisions, not replace them.

All gates live in the uncommitted worktree (`deeptutor/services/security/`); they are not active
anywhere until reviewed, committed and deployed.

---

## 1. The production switch

| Item | Value |
| --- | --- |
| Setting | process environment variable `ENVIRONMENT` = `production` (or `prod`) |
| Read by | `deeptutor/services/security/production.py:production_mode()` (also used by the existing `DISABLE_SSL_VERIFY` refusal in `services/llm/openai_http_client.py`) |
| Persisted? | No. It is not a runtime setting, so nothing saved through the API or `system.json` can turn it off. |
| Container default | `Dockerfile` production stage sets `ENVIRONMENT=production`; the `development` stage sets `ENVIRONMENT=development` explicitly. |
| Bare-metal / `deeptutor start` | Not set by default (development). An operator running a production service outside the image **must** export `ENVIRONMENT=production`. |

Outside production mode every behaviour is unchanged, except two fail-open paths that now deny in
every mode (section 4).

## 2. Fail-closed startup

`enforce_production_security()` runs first in the FastAPI lifespan (`deeptutor/api/main.py`), before
any service is initialised or any route is served. In production it refuses to start when any of
these is unmet; each failure is logged with a code and a message that names the setting, never its
value:

| Code | Requirement |
| --- | --- |
| `auth_disabled` | authentication enabled (`auth.json` `enabled: true`). Production never serves requests as the local administrator. |
| `auth_secret_missing` | a token-signing secret exists (or PocketBase auth is configured) |
| `cookie_not_secure` | `auth.json` `cookie_secure: true` (HTTPS only) |
| `cors_origins_missing` | `system.json` `cors_origins` (or `CORS_ORIGINS`) lists the web app origin(s) |
| `cors_origin_invalid` | every listed origin is an explicit `https://` origin with no wildcard |
| `bind_host_implicit` | `BACKEND_HOST` is set explicitly |
| `ssl_verify_disabled` | `disable_ssl_verify` is false |
| `upstream_updates_enabled` | `DEEPTUTOR_ALLOW_UPSTREAM_UPDATES` is not set |
| `approved_providers_invalid` | every entry of `DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS` is a valid `category:name` ID |
| `pocketbase_not_approved` | a PocketBase URL is loopback or `storage:pocketbase` is approved |
| `audience_undeclared` | `DEEPTUTOR_PRODUCT_AUDIENCE` is set. The product serves adults only, and the per-account age declaration is only asked for once the audience is declared. |
| `audience_invalid` | `DEEPTUTOR_PRODUCT_AUDIENCE` is a recognised spelling of `adults_only` (`adults_only`, `adult_only`, `adults`, `18+`; case and `-`/space separators ignored). Anything else, including `adult`, `true` or `yes`, is refused. |

**Undeclared environments versus adult-only deployments.** Outside production (no
`ENVIRONMENT=production`: `deeptutor start`, bare-metal development, test runs) an unset audience
still resolves to *unresolved*: no account is asked for the age declaration, and providers
restricted for under-18 audiences stay blocked (`deeptutor/multi_user/audience.py`). That is the
documented development behaviour and is unchanged. A production process is a deployment of the
adult-only product, so it must declare the audience explicitly; the three Compose files
(`docker-compose.yml`, `docker-compose.ghcr.yml`, `compose.yaml`) set
`DEEPTUTOR_PRODUCT_AUDIENCE=adults_only`, and the development overlay
(`docker-compose.dev.yml`) states the same value itself, so development mirrors the adult product
and each account is asked for the declaration once. A bare `docker run` of the production image, or
a production service started outside the image, must set it too. The audience is never inferred
from who is signed in.

Deployment modes and what guards each one:

| Deployment mode | `ENVIRONMENT` | Audience | Startup guard | Operator action |
| --- | --- | --- | --- | --- |
| `docker-compose.yml`, `docker-compose.ghcr.yml`, `compose.yaml` (production target) | `production` (image) | `adults_only` (Compose file) | preflight runs; missing or invalid audience refuses start | none beyond section 7 |
| any of the above plus `compose.codex-oauth.yaml` | `production` (image) | inherited `adults_only` | preflight runs | remove the overlay after sign-in |
| `docker-compose.yml` + `docker-compose.dev.yml` | `development` (image) | `adults_only` (overlay) | no preflight; gate on because the overlay declares it | none |
| bare `docker run` of the production image | `production` (image) | none unless passed | preflight refuses start until `-e DEEPTUTOR_PRODUCT_AUDIENCE=adults_only` | pass both settings |
| `deeptutor start` / `deeptutor serve` / `run_server.py` outside the image | unset (development) | unset | **none**: nothing identifies the process as production | a production service must export both settings below |

A production service run outside the image (systemd unit, process manager) is guarded only when its
environment contains both lines:

```
ENVIRONMENT=production
DEEPTUTOR_PRODUCT_AUDIENCE=adults_only
```

Without `ENVIRONMENT=production` the process is development by definition and no startup check can
tell it apart from a developer's laptop. That path is documented, not enforced. The remaining CI
workflows (`tests.yml`, `repository-hygiene.yml`) publish no package or image, so there is no other
packaged deployment to cover.
`.env.example` is host-side Compose interpolation only and does not carry the audience: the
declaration lives in the Compose files themselves so it cannot be dropped by a missing `.env`.

There is no downgrade path: a failed check stops the process; it does not fall back to development
behaviour.

## 3. Authentication, CORS, cookies, CSRF and binding

- **Authentication:** required at startup (above). `require_auth` still installs the local
  administrator when auth is off, but production cannot reach that state.
- **CORS:** in production `_build_cors_settings()` allows only the configured origins, never the
  localhost defaults or the `https?://.*` regex used in single-user development.
- **Cookies / CSRF:** production always issues the session cookie with `SameSite=Lax` and `Secure`
  (`_cookie_samesite` in `deeptutor/api/routers/auth.py`). There is no CSRF token, so the product
  does not send the cookie cross-site in production; `SameSite=None` is never used there. A
  deployment that serves the web app and the API from different *sites* (registrable domains) is
  therefore not supported in production.
- **WebSocket origin:** in production `ws_require_auth` closes a handshake whose `Origin` is not in
  the allowlist (code 4003) before reading any token.
- **Binding:** `BACKEND_HOST` is the single bind setting for the container start script,
  `run_server.py` and `deeptutor start`. Production requires it to be set. `0.0.0.0` is acceptable
  inside a container whose published ports are restricted (for example `compose.yaml` binds
  published ports to `127.0.0.1`); behind a host reverse proxy use `127.0.0.1`. TLS terminates at the
  operator's reverse proxy; `--no-proxy-headers` is unchanged.

**Still outstanding (Phase 4.4, release-blocking):** tokens are not re-validated against the user
store (deleted, disabled or demoted users keep access until expiry), the `disabled` flag is not
enforced at login, resource-level authorization gaps (KB task stream, learner allowlist on some
reading routes, attachment ownership), and the shared admin workspace. Missing identity context is
handled defensively only for command execution (section 4); other code paths that run without a
request user still default to the local administrator identity.

## 4. Command execution

| Path | Development | Production |
| --- | --- | --- |
| `exec` tool / CLI apps (`services/sandbox`) | runner sidecar, bwrap, or host subprocess (`sandbox_allow_subprocess`, default on) | **runner sidecar only** (`DEEPTUTOR_SANDBOX_RUNNER_URL`). bwrap is not auto-selected; the host subprocess backend is never selected, never used as a fallback, and `sandbox_allow_subprocess` is ignored |
| Exec offered to a turn (`agents/loop/pipeline.py:_exec_allowed`) | SYSTEM: everyone; APPLICATION: admins and partner turns | SYSTEM isolation **and** an authenticated request user; admin role and partner turns grant nothing extra |
| Backstop in `SandboxService.run` | per-user grant | same, plus refusal unless the backend is the runner sidecar and a user context exists |
| User lookup or grant check raises | was: allow (fail open) | **deny, in every mode** |
| Local CLI subagents (Claude Code, Codex, Grok, Kimi, opencode, MiMo, Hermes, OpenClaw, DeepSeek) | unchanged | **unavailable** (`services/subagent/policy.py`; enforced in the consult tool and `POST /api/subagents/.../consult`, HTTP 403) |
| Remote subagent (Hermes remote) | unchanged | requires approval `subagent:hermes_remote` and a non-bypass configuration (`permission_mode` not `bypassPermissions`/`acceptEdits`/`dontAsk`, `auto_approve` false, no `danger-full-access`) |
| MCP `stdio` servers | administrator-only | **unavailable** (they launch host processes) |
| Command-based skill hubs (`CommandProvider`) | runs the configured command | **unavailable** |

The runner sidecar exists in `docker-compose.yml` (`Dockerfile.runner`); `compose.yaml` does not
start one, so execution is unavailable there in production. No new runner was built in this phase.
When execution is unavailable the backend reports it (`exec_capability_available()` is false, the
tool returns an explicit error); the frontend's default tool lists do not override this.

## 5. External-provider policy

- **Setting:** `DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS` (process environment, comma or whitespace
  separated). **Default: empty — nothing is approved.**
- **IDs:** `category:name`, lower case, exact match, no wildcards.
- **Credentials do not approve:** an API key or endpoint in the catalog approves nothing.
- **Local exemption:** only for provider kinds that are local servers (catalog `is_local`, or the
  self-hosted engines marked below) **and** a loopback endpoint (`localhost`, `127.0.0.0/8`, `::1`). A
  container hostname (for example `http://ollama:11434`) is not verifiably local and needs approval.
  An OpenAI-compatible or custom endpoint is never treated as local because of its API shape.
- **Refusal:** raises `ExternalProviderDenied` (or the integration's own error type) before a client
  is built and before data is read or sent; no other remote provider is substituted.
- **No consent UI** is added; approval is a deployment policy (Phase 4.2 L-9 decides which providers
  may be approved).

### 5.1 Gated paths (user-derived data)

| Provider ID(s) | Data that would leave | Gate point | Local exemption |
| --- | --- | --- | --- |
| `llm:<provider>` | prompts, history, document text, images, memory, learner profile | `services/llm/provider_factory.py:get_runtime_provider`, `build_isolated_provider`; `runtime/agentic/client.py:build_openai_client` | local catalog kinds on loopback |
| `embedding:<provider>` | knowledge-base chunks, queries, images | `services/embedding/client.py:EmbeddingClient.embed`, `embed_contents` | local kinds on loopback |
| (vision captioning) | image bytes and file names | `reading/captions.py:caption_material_media`; `llamaindex/document_loader.py:_load_image_nodes` — both refuse before any image is read (uses the `llm:`/`embedding:` IDs) | as above |
| `search:<provider>` (incl. `search:duckduckgo` via the third-party `ddgs` library) | search queries | `services/search/__init__.py:web_search` (refusal result, no fallback to an unapproved provider) and `_run_provider` | `searxng` on loopback |
| `moderation:openai`, `moderation:google_web_risk` | result snippets / URLs | `services/search/source_filter.py` request functions | none |
| `tts:<provider>`, `stt:<provider>`, `stt:groq` | text, audio | `services/voice/base.py:synthesize_with_timeout`; `services/voice/__init__.py:transcribe_audio(_cues)`; `partners/channels/base.py:transcribe_audio` | local kinds on loopback |
| `imagegen:<provider>`, `videogen:<provider>` | prompts, reference images | `services/imagegen/__init__.py:generate_image`, `services/videogen/__init__.py:generate_video` | local kinds on loopback |
| `parse:mineru_cloud` | raw document files, file names | `parsing/engines/mineru/cloud.py:parse_cloud` | none |
| `parse:docling_remote`, `parse:tika` | raw document files | `parsing/engines/{docling,tika}/remote.py:parse_remote` | loopback |
| `rag:pageindex_cloud` | whole documents, queries | `rag/pipelines/pageindex/client.py:_cloud_sdk_client` | none |
| `rag:tencent_ima` | media, notes, queries | `rag/pipelines/ima/transport.py:ImaTransport`, `ima/media.py:download_media` | none |
| `rag:weknora`, `rag:lightrag_server`, `rag:kiwix` | documents, queries | client constructors | loopback |
| `partner:<channel>` | chat replies with user and KB content, attachments | `partners/channels/manager.py:_init_channels` (channel not constructed) | none |
| `subagent:<kind>` | consult prompts | `services/subagent/policy.py:subagent_refusal` | in-process partner backends only |
| `mcp:<server>` | model-chosen tool arguments | `services/mcp/manager.py:_open_transport` | none |
| `storage:pocketbase` | sessions, accounts, KB metadata | startup check; `services/pocketbase_client.py:get_pb_client` | loopback |
| `web:fetch` | requested URLs (user or model supplied) | `tools/web_fetch.py`, `web_source/crawler.py:_fetch_page`, `web_source/snapshot_assets.py`, `tools/vision/image_utils.py`, reading URL import | none |
| `media:youtube`, `media:bilibili`, `media:invidious` | video ids, transcript requests | `reading/ingestion.py:process_url`; `video_learning/service.py` resolvers | Invidious on loopback |
| `research:arxiv`, `research:github`, `research:zotero` | search queries, paper/repo ids | `tools/paper_search_tool.py`, `services/research/primitives.py:ResearchClient.fetch`, `tools/tex_downloader.py`, `tools/github_query.py`, `services/github_source/client.py`, `tools/zotero_search.py` | none |
| `hub:skills` | hub queries, published skill packages | `services/skill/hub.py:ClawHubProvider` | none |

### 5.2 Reviewed but not gated (no user content)

| Path | What leaves | Disposition |
| --- | --- | --- |
| Settings "test connection" probes and model listing (`services/settings/provider_probe.py`, `llm/cloud_provider.py`/`local_provider.py:fetch_models`, voice discovery) | the administrator's credentials and fixed test strings to the provider being configured | admin-initiated; no user content. Residual: credentials for an unapproved provider can still be tested. |
| Codex / GitHub Copilot / CodeBuddy sign-in flows, MCP OAuth, Invidious account OAuth, partner channel onboarding | OAuth tokens and account metadata | admin-initiated; the providers cannot be used for user data without approval |
| Model and tokenizer downloads (HuggingFace reranker/MinerU/Docling weights when `allow_local_model_download`, tiktoken BPE) | none (downloads) | not gated; pre-provision models for an offline deployment |
| Upstream version check | product version | off (Phase 4.1 lock) |
| Runner sidecar | commands and workspace files | internal service configured by the operator |

## 6. Browser-originated and build-time egress

| Host | Loaded by | When | Disposition |
| --- | --- | --- | --- |
| `cdn.jsdelivr.net` | `web/lib/iframe-html.ts` (KaTeX CSS/JS in visualization iframes) | automatically when an HTML visualization renders | **Residual, not removed.** KaTeX 0.16.27 is in the npm tree (via `rehype-katex`) and the main app bundles it at build time (`RichMarkdownRenderer.tsx`, `RichInlineMarkdown.tsx`), but no standalone copy is served that the iframe could load; vendoring one (plus CORS headers for its fonts) could not be built or verified in this phase. Production-readiness blocker. |
| `www.geogebra.org` | `web/components/Geogebra.tsx` (`deployggb.js`) | automatically when a GeoGebra figure renders | **Residual.** Disable the GeoGebra tool or self-host the applet before production. |
| `www.youtube.com`, `www.youtube-nocookie.com` | `web/lib/youtube-iframe-api.ts`, `YouTubeReadingPlayer.tsx` | when a stored YouTube material is opened | **Residual (content embed).** New YouTube materials cannot be imported in production without `media:youtube`. |
| `player.bilibili.com` | `web/lib/reading-video-sources.ts` (`bilibiliEmbedUrl`) | when a stored Bilibili material is opened | **Residual (content embed).** New imports need `media:bilibili`. |
| `www.bilibili.com` | `web/lib/reading-video-sources.ts` (`bilibiliOfficialUrl`), rendered as an "open on Bilibili" `<a target="_blank">` in `MediaReadingStage.tsx` | only when the user clicks the link | **User navigation**, not automatic egress. |
| Next.js telemetry | `next build` | build time | **Disabled:** `NEXT_TELEMETRY_DISABLED=1` in `web/scripts/build.mjs` and the Dockerfile build stage. |
| Google Fonts (`next/font/google`: Geist, Lora), npm registry, PyPI, apt | image build | build time | expected build-time dependency fetches; not runtime egress |

A user clicking an external link (for example a YouTube watch link) is user-initiated navigation and
is not counted as application egress. **The application is not free of automatic external requests in
production** until the four residual browser rows are resolved.

## 7. Running safely (operator checklist)

Example environment for a containerised production backend (values are placeholders, no secrets):

```
ENVIRONMENT=production
DEEPTUTOR_PRODUCT_AUDIENCE=adults_only     # required: the product serves adults only
BACKEND_HOST=0.0.0.0                       # container; published ports restricted by the deployment
DEEPTUTOR_SANDBOX_RUNNER_URL=http://sandbox-runner:8900   # or leave unset: execution unavailable
DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS=     # empty until providers are approved (Phase 4.2 L-9)
```

and in the settings files: `auth.json` `enabled: true`, `cookie_secure: true`; `system.json`
`cors_origins: ["https://<your web origin>"]`, `disable_ssl_verify: false`. Terminate TLS at a
reverse proxy. A self-hosted model server must be reachable on loopback to count as local, or be
approved by ID (for example `llm:ollama`).

## 8. Tests and evidence

See `docs-for-user/COMMERCIAL_READINESS_AUDIT.md` section 16 for the exact commands and results.
New tests: `tests/services/security/test_production_mode.py`,
`tests/services/security/test_egress_policy.py`, `tests/services/security/test_egress_gates.py`,
`tests/services/sandbox/test_production_exec_isolation.py`, `tests/test_production_build_egress.py`.

## 9. Residual risks and owner decisions

- No provider approved: a production deployment without approvals has no LLM, embeddings, search,
  voice, generation, cloud parsing, chat apps, MCP, subagents, URL import or research tools; most
  learning features need at least an approved or loopback-local LLM and embedding provider (owner,
  L-9).
- Browser residuals in section 6 (P1).
- Phase 4.4 identity/authorization items in section 3 (P1, release-blocking).
- Provider probes can still send administrator credentials to an unapproved provider (P2).
- bwrap on a production host is not used; accepting it requires a separate reviewed decision (D-10).
- Legal and licensing decisions (L-1…L-9, D-4, D-11) are unchanged by this phase.
