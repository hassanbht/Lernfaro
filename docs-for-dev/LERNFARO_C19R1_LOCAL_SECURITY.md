# C19-R1 — Local Sub2API exposure and security assessment

**Status:** exposure is currently loopback-only; no firewall, container or
credential change was made in this phase.
**Date:** 2026-12-02
**Related:** `LERNFARO_C19R1_TEAM_SUB2API_IDENTITY.md`.

## 1. Current binding

| Property | Value | Evidence |
| --- | --- | --- |
| Compose default | `${BIND_HOST:-0.0.0.0}:${SERVER_PORT:-8080}:8080` | `deploy/docker-compose.local.yml` |
| Effective `BIND_HOST` | `127.0.0.1` | `deploy/.env` (edited 2026-12-02 09:40) |
| Published port | `127.0.0.1:8080->8080/tcp` | `docker ps` |
| Container start | 2026-12-02T08:40:54Z | `docker inspect` |

C19 recorded `0.0.0.0:8080`. That observation is **superseded**: between C19 and
this phase the operator set `BIND_HOST=127.0.0.1` and recreated the container.
The narrowing was not performed by this phase, and no restart was issued here.

Consequence: the gateway is not reachable from the LAN on this machine today.
It is still reachable by every local process and by any local user account.

## 2. Authentication surface

Verified against the **isolated team build** (port 18081) and the live service
(port 8080), read-only:

| Surface | Live `:8080` | Team `:18081` |
| --- | --- | --- |
| `GET /v1/models` no key | 401 `API_KEY_REQUIRED` | 401 `API_KEY_REQUIRED` |
| `POST /v1/chat/completions` no key | 401 | 401 |
| `POST /v1/responses` no key | 401 | 401 |
| `POST /v1/messages` no key | 401 | 401 |
| `GET /` | admin UI (login) | admin UI (login) |
| Admin API without an admin session | not reachable | 423 locked / 404 |
| Admin API with admin session | not exercised | 200 on `/api/v1/user/profile` |

No endpoint answered without a credential. Administrator interfaces are not
anonymously readable on either instance.

## 3. Findings

1. **API keys are stored recoverably.** The `api_keys.key` column holds the full
   `sk-…` value (67 characters) in plaintext; the live database has 2 such keys
   (`Agent-teams-ai`, `TradingAgents`, both active, no expiry). Any local
   process able to reach the PostgreSQL container can read a working gateway
   credential. Recommendation: prefer hashed keys with a display prefix, rotate
   the existing two, and keep the database reachable only from the app network.
   C19-R1 read key id 1 to perform `GET /v1/models`; the value was never printed,
   logged or committed.
2. **Administrator secrets live in `deploy/.env`** (`ADMIN_EMAIL`,
   `ADMIN_PASSWORD`, `JWT_SECRET`, `TOTP_ENCRYPTION_KEY`, `UPDATE_GITHUB_TOKEN`,
   `GEMINI_OAUTH_CLIENT_SECRET`). The file is git-ignored by `deploy/.gitignore`
   and was not read beyond key names in this phase.
3. **URL allowlist is disabled by default.** Startup logs
   `security.url_allowlist.enabled=false; allowlist/SSRF checks disabled`. On a
   loopback-only install that is a low exposure; on any routed deployment it
   allows the gateway to reach internal hosts on behalf of a caller.
4. **No TLS.** The API is plain HTTP on loopback. Any reverse proxy or remote
   deployment must terminate TLS in front of it.
5. **Balance-gated gateway.** Both stored keys authenticate but are refused with
   403 `INSUFFICIENT_BALANCE` on `GET /v1/models`; the owning user's balance is
   `0.00000000`. This is an availability finding, not an auth bypass, and it is
   the reason live model discovery is BLOCKED.

## 4. Exact safe configuration

For a self-hosted Lernfaro deployment that keeps the gateway local:

```yaml
# docker-compose.local.yml
ports:
  - "127.0.0.1:8080:8080"      # never 0.0.0.0
```

```dotenv
# deploy/.env
BIND_HOST=127.0.0.1
SERVER_MODE=release
JWT_SECRET=<32-byte hex, fixed>
TOTP_ENCRYPTION_KEY=<32-byte hex, fixed>   # must be hex, not free text
```

```dotenv
# Lernfaro runtime (not the gateway)
ENVIRONMENT=production
DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS=llm:sub2api_standalone
```

Lernfaro registers `sub2api_standalone` with `is_local=False` on purpose: the
gateway forwards to off-host vendors, so a loopback URL does not make the data
path local and production still requires the explicit approval above.

If the gateway must be reachable from another host, put it behind a reverse
proxy with TLS and client authentication, keep the admin UI on a separate
listener or network, and restrict the `/v1` surface to the Lernfaro backend.

## 5. Not done in this phase

* No firewall rule was read, added or changed.
* No container, compose file or `.env` was restarted, edited or replaced.
* No key was rotated, created, revoked or displayed.
* No administrator session was created on the **live** instance; the login used
  for route checks was on the isolated synthetic instance only.
