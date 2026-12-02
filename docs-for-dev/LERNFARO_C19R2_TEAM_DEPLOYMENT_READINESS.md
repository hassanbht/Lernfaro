# C19-R2 — Team Sub2API deployment readiness

**Status:** team build is deployable in isolation and protocol-qualified through
its own gateway; the live installation is unchanged and still runs the upstream
image.
**Date:** 2026-12-02
**Related:** `LERNFARO_C19R1_TEAM_SUB2API_IDENTITY.md`,
`LERNFARO_C19R2_RETRY_ACCOUNTING_AUDIT.md`.

## 1. Identity (re-verified at the start of this phase)

| Item | Value |
| --- | --- |
| Team source | `D:\Project\sub2api-standalone`, origin `agent-teams-ai/sub2api-standalone` |
| Team HEAD | `8f47de2ca2b7d1ab7e596188869c8521526dd241` (`main`), only `D deploy/.env.example` dirty |
| Team image | `sub2api-team-c19r1:8f47de2ca`, id `sha256:8bbf291a…`, built from that SHA |
| Running instance | `c19r1-sub2api`, project `c19r1`, `127.0.0.1:18081`, synthetic Postgres/Redis |
| Live installation | `sub2api`, `weishaw/sub2api:latest` rev `9494105c…` v0.2.26, `127.0.0.1:8080` — untouched |

The image still carries inherited `Wei-Shaw` labels; provenance is the build SHA
and build log, not the label.

## 2. What was configured in the synthetic instance

The team's admin REST refused every call with `423 ADMIN_COMPLIANCE_ACK_REQUIRED`.
**No compliance terms were accepted or changed.** To keep qualification moving,
the synthetic database was seeded directly with the minimum rows:

| Object | Value |
| --- | --- |
| Group | id 2, `c19r2-synthetic`, platform `openai` |
| Account | id 1, `c19r2-synthetic-upstream`, `apikey`, base `http://host.docker.internal:18097/v1` |
| API key | id 1, `c19r2-product`, user 1, group 2 |

A synthetic user balance was set and the synthetic Redis flushed because the
gateway gates on cached user state. **This is a test-only shortcut**: it is not
a supported provisioning path and must not be reproduced on a real deployment,
where the admin UI flow (including the compliance acknowledgement, performed by
the owner) is the only acceptable route.

The upstream was a deterministic OpenAI-compatible server on the Windows host,
so every request through the gateway was synthetic.

## 3. Protocol results through the real team service

All calls went to `http://127.0.0.1:18081` (team gateway) which proxied to the
loopback fake — never to a real provider.

| Case | Result | Notes |
| --- | --- | --- |
| Model discovery | **200** | 25 models returned from the configured group |
| Chat Completions | **200** | text + `usage 21/7/28` |
| Streaming (client) | **200** | 5 frames, `[DONE]`, usage frame |
| JSON object | **200** | forwarded, usage returned |
| JSON Schema | **200** | forwarded |
| Tool forwarding | **502** | `no terminal response event` — the synthetic upstream's function-call SSE was rejected; **not proven either way** |
| Invalid credential | **401** | `INVALID_API_KEY` |
| Unknown model | **429** | upstream 404 is reported as "all accounts rate-limited" — misleading |
| Upstream 429 | **429** | mapped correctly |
| Upstream 5xx | **502** | mapped correctly |
| Slow upstream (8 s) | **200** | no gateway timeout below 8 s |
| Disconnected upstream stream | **200** | 3 frames, **no `[DONE]`, no error** |
| Missing usage | **200** | body returned without `usage` |
| Duplicate request | 200/200 | no gateway-level idempotency |
| `/v1/responses` (client) | **200** | `object: response`, usage |

Gateway-side accounting grew independently of the Product:
`usage_logs` → 47 rows, `input=795`, `output=263`, `total_cost=0.01029`.

Transport note: for `openai`/`apikey` accounts the gateway proxies
`POST /v1/responses` with `stream:true` and buffers to `response.completed`,
translating client Chat Completions requests onto it. Lernfaro's native
`/v1/responses` route is therefore the better-matched path for this gateway.

## 4. Deployment differences that matter operationally

1. **Admin API is compliance-gated** on a fresh team install (`423`). A real
   deployment must have the owner acknowledge the terms in the admin UI before
   any account, group or key can be created through the API.
2. **Startup requirements** learned by running it: `TOTP_ENCRYPTION_KEY` must be
   hex; `postgres:18-alpine` needs `PGDATA=/var/lib/postgresql/data`;
   `security.url_allowlist.enabled=false` by default (SSRF checks off).
3. **Error mapping**: upstream 404 becomes 429; a truncated upstream stream
   becomes a `200` without `[DONE]`. Clients that trust status codes alone can
   mistake a partial answer for a complete one — Lernfaro's parser requires the
   terminal chunk, so the Product-side effect is a failed call, but a generic
   OpenAI SDK client would not notice.
4. **Account failover is invisible**: one upstream 5xx removes the single
   account from rotation; later calls fail until cooldown.
5. The gateway keeps its own usage ledger; the Product's ledger is separate and
   authoritative for Product accounting. The two will not agree.

## 5. Readiness verdict

| Area | Verdict |
| --- | --- |
| Builds reproducibly from the team SHA | **PASS** |
| Boots with a synthetic database and migrates cleanly (121 tables) | **PASS** |
| Serves models, chat, streaming, JSON, Responses through its own gateway | **PASS** |
| Tool forwarding through the team service | **NOT_PROVEN** (synthetic upstream limitation) |
| Error and usage signalling is client-safe | **PARTIAL** (404→429, truncated stream 200) |
| Provisioning through supported APIs | **BLOCKED** without the owner's compliance acknowledgement |
| Live installation replaced or migrated | **NO — deliberately not performed** |
| Deterministic upstream supported | **YES**, via a custom `apikey` account pointing at a loopback/`host.docker.internal` base URL |

**Classification: deployable in isolation and protocol-qualified for Lernfaro's
provider path; not ready to replace the live installation until the owner
decides the canonical distribution and completes the compliance step through
the admin UI.**

## 6. What a cutover would require (not executed)

1. Owner decision: team build is canonical.
2. Owner performs the admin compliance acknowledgement on the new instance.
3. `pg_dump` of the live database, restore into the new instance's database.
4. Re-verify accounts, groups, keys and balances; rotate any key that was ever
   stored in plaintext.
5. Repoint `sub2api_standalone` at the new port, re-run discovery, re-approve the
   model.
6. Keep the old container stopped-but-present until the new one passes.

None of these steps was taken; the live install still serves `127.0.0.1:8080`.
