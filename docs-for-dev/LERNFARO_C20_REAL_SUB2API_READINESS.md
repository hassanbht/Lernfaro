# C20 — real Sub2API connection readiness

**2026-12-02 — BLOCKED on Product configuration; no live inference authorized.**
`REAL_UPSTREAM_DISPATCH_ALLOWED=false`. Starting Product HEAD was
`94fc5b9a048051232fecd08f0eeb7f1187105e42` on
`product/phase-0.5-preserve-product-layer`; origin development branch matched.
C19-R7 synthetic acceptance and its 202-test focused evidence remain intact.
Unrelated untracked Product files and the team checkout's existing changes were
left alone. No account, OAuth, balance, volume, policy or service was changed.

## Gateway and topology

The team checkout origin is `https://github.com/agent-teams-ai/sub2api-standalone.git`,
HEAD `8f47de2ca2b7d1ab7e596188869c8521526dd241`; its `deploy/` deletions and
untracked `sub2api/` predate this assessment and were not altered. The running
container's Compose project is `sub2api`, configuration path
`D:\Project\sub2api-standalone\sub2api\docker-compose.local.yml`. Compose
ownership does not establish binary provenance. Docker image metadata identifies
`weishaw/sub2api:latest`, version `0.2.26`, source
`https://github.com/Wei-Shaw/sub2api`, revision
`9494105c7e350937a61bd78b3f913a5a10867f58`, image ID and repo digest
`sha256:2fae951d1050f0e0d4d62c1691af9ff919439201f3fec0b5ab7f4aefee83a8fa`.
Classification: **WEISHAW_UPSTREAM_BUILD**, based on image metadata, not an
independent build attestation. Container is healthy; host `GET /health` is 200.
Read-only model route `/v1/models` responds. Inference endpoint and protocol
support for this binary are not established by that health check.

Port 8080 is published `0.0.0.0:8080->8080/tcp`, potentially exposing the
gateway's administrator surface to reachable LAN hosts, subject to host firewall
and application access controls; no external reachability test was made. Restrict
to `127.0.0.1:8080:8080` after an operator reviews Docker/host requirements. The
PostgreSQL and Redis containers have no published host ports; they belong to the
same Compose project and have persistent mounts. Database contents and account
ownership were not inspected, so actual database-owner roles are **unverified**.

The running Product container mounts `D:\AI\integration\lernfaro\data` at
`/app/data`, is unhealthy (health checks exit 7), and host backend health was
unreachable. From within that container, `http://host.docker.internal:8080/health`
returned 200: network path exists, not Product application readiness. Container
loopback `127.0.0.1` refers to the Product container, not the gateway host.

## Configuration and discovery

The mounted `user/settings/model_catalog.json` has no connections and no LLM
profiles or active model. The running container has no LLM/OpenAI/Sub2API key
environment variable; Course Factory provider, approved model and languages
environment gates are unset. Thus no Product Sub2API credential, endpoint,
approved model or generation purpose is configured in this observed runtime.
Other stores or stopped installations were not asserted to be empty. Credential
association with this gateway cannot be proven. No key was copied or printed.

Authenticated discovery was **not attempted**: no configured Product key exists
to use safely. One bounded unauthenticated `GET /v1/models` returned HTTP 401,
`API_KEY_REQUIRED`; this confirms unauthenticated refusal, not an invalid owner
credential. Exact discovered model IDs: none established. Prior 401/403 results
are historical, not a current authenticated result. The Product probe constructs
`<base>/models` and standard authentication headers; synthetic fixture verifies
Bearer authentication, credential masking and unauthorized access, not this
installation's account key.

## Operator procedure

1. Restore Product backend health using its normal operator procedure; do not
   change the gateway account or volumes as a troubleshooting shortcut.
2. As administrator open Settings → Connections, Add provider, select **Sub2API
   Standalone**. On a host-native backend use `http://127.0.0.1:8080/v1`; inside
   the observed Docker backend use `http://host.docker.internal:8080/v1` if that
   route remains valid. Assess egress allowlists and container networking.
3. Enter the existing API-user key in the masked UI, never chat or logs. Test
   connection; this uses read-only discovery, not generation. Save and Apply.
4. Discover models or manually enter exact IDs in Settings → Language models.
   Candidate labels do not imply discovery or capability. Select the connection,
   profile and active model, assign available purposes, Save and Apply, reload,
   and confirm provider status and masked credentials.
5. Course Factory additionally requires operator-controlled
   `DEEPTUTOR_COURSE_FACTORY_PROVIDER=configured-llm`, an exact matching
   `DEEPTUTOR_COURSE_FACTORY_APPROVED_MODEL`, and approved languages via
   `DEEPTUTOR_COURSE_FACTORY_LANGUAGES`. These are separate gates, not an
   inference qualification. Follow deployment policy before changing them.
6. Diagnose 401 as missing/invalid credential or wrong endpoint; 403 as access,
   policy or balance restriction (inspect sanitized code); 429 as rate limiting
   or gateway account availability. Never bypass these restrictions. Do not
   assume a listing proves inference or commercial eligibility.

## Request and accounting audit

`resolve_generator` checks the configured model equals the explicit approved
model and languages exist. `resolve_generation_model` resolves the active
native LLM config and checks its local JSON capability table; purpose is
validated but does not independently select a purpose-specific model. The
generator rechecks model equality, calls `complete_with_config` non-streaming
with `json_object`, 8,000 max output tokens, 120 seconds and `max_retries=1`.
It has no model fallback. This is JSON mode plus application parsing/validation,
not evidence of strict schema enforcement. Capability tables are not live proof.

The shared OpenAI-compatible provider chooses Chat Completions or Responses
according to configuration/auto policy, forwards tools in supported paths and
parses text and usage. SDK retries are disabled, and the C19-R2 one-key 429
correction remains; distinct keys may rotate. Auto Responses can fall back to
Chat, and a rejected response format can be retried without it; other compatibility
retry paths exist. These mean a one-wire-call limit must be proved per actual
execution path, not assumed from `max_retries`. Gateway-internal failover is
outside Product control. Correlation is limited to Product reservations and
available provider receipts; an end-to-end live correlation ID is unverified.

Canonical reservation, dispatch intent, conservative settlement and authenticated
ownership were tested against synthetic services, including concurrent authors
(C19-R7: five calls and five durable correctly attributed rows). No live receipt
or real account attribution has been verified. See capability matrix and plan.

## Regression review

C19-R7 raw focused and multi-user logs were reviewed. Five broader failures are
not all proven harmless: the 429 test expects two attempts despite the intentional
C19-R2 single-key no-replay correction, making its expectation stale; the
correction's safety tests passed here. Read-only SQLite failure passed isolated
historically and is environment-suspected, not proved universally fixed. Two
WinError 3 deep-path failures are consistent with MAX_PATH; upstream now has a
related Windows path fix, so real Windows deployments may also be affected. A
spawned backend readiness timeout is unresolved (environment suspected, not
proven). The recorded i18n audit flags code fragments, `tokens` and brand text
in untouched components; triage remains open, not blanket-exempt. These wider
suite failures remain release-qualification limitations until reproduced or
resolved; they do not justify unrelated source edits in C20.

Upstream fetch found 615 upstream-only commits versus local `main` (105 local-only)
since the recorded baseline. Notable changes include LLM/Responses streaming,
model settings, Windows paths, desktop signing security, parsing, and reading
data/features. No dependency or migration safety conclusion was established.
An unrelated upstream merge was not authorized by this qualification phase.

## Gates

| Gate | Result |
|---|---|
| A C19 preservation | PASS |
| B Gateway image identity | PASS (metadata provenance; not attestation) |
| C credential | BLOCKED (not configured) |
| D authenticated discovery | BLOCKED (no key); unauthenticated 401 observed |
| E twelve reconciled | PARTIAL (all remain candidates) |
| F actual routing | PARTIAL (empty runtime catalog; source traced) |
| G synthetic protocol and approval | PASS (105 focused tests; synthetic only) |
| H accounting | PARTIAL (synthetic only) |
| I regression classification | PARTIAL (historical evidence, unresolved failures) |
| J network | PASS (binding assessed; no firewall verification) |
| K no unauthorized inference | PASS |
| L bounded live plan | PARTIAL (hard dispatch and budget controls not established) |
| M branch synchronization | See commit/push verification; no main movement. |
