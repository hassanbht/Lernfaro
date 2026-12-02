# Lernfaro — C19 Local Sub2API Provider Readiness

Status vocabulary: **PASS**, **PARTIAL**, **BLOCKED**, **NOT_TESTED**.

Target: `http://localhost:8080/v1` as reported by the owner; verified over
`http://127.0.0.1:8080/v1` on this host. The two are equivalent only when
Lernfaro and the gateway run in the same network namespace — see §4.

## 1. Reachability — **PASS**

| Check | Result |
| --- | --- |
| TCP `8080` | listening on `0.0.0.0:8080` (container publish) and `127.0.0.1:8080` |
| `GET /health` | `200 {"status":"ok"}` |
| `GET /` | `200`, administration UI (HTML, `zh-CN`) |

## 2. Authenticated availability — **BLOCKED**

`GET /v1/models` answers `401 API_KEY_REQUIRED` without a credential. No key was
available to the agent:

- `LERNFARO_SUB2API_TEST_KEY` is **absent** from the environment;
- no key was requested in chat, printed, committed or read from an unrelated store.

The suite in `LERNFARO_C19_SUB2API_E2E_ACCEPTANCE.md` proves the Product side
against a Sub2API-shaped double. **Authenticated discovery against the installed
service remains BLOCKED** until an operator sets `SUB2API_API_KEY` in
`/settings/ai` (admin) or exports `LERNFARO_SUB2API_TEST_KEY` for a local run.
No result is invented for it.

## 3. Endpoints the install exposes (unauthenticated probes)

| Route | Exists | Auth required |
| --- | --- | --- |
| `GET /health` | yes | no |
| `GET /v1/models` | yes | yes |
| `POST /v1/chat/completions` | yes | yes |
| `POST /v1/responses` | yes | yes |
| `POST /v1/messages` | yes | yes |

Models returned, capabilities and account/group metadata: **not observed**
(blocked by the same missing credential). Nothing is inferred from the route list:
a route existing says nothing about which models an account may use.

## 4. Deployment and network limitations

- The container publishes `8080` on `0.0.0.0`, not loopback only. That is a
  finding about the installed service, not a Lernfaro setting: anything on the
  network can reach the administration UI and the API. The C19 change does not
  widen it, and does not narrow it either — the install was left untouched.
- Lernfaro's default for this provider is `http://127.0.0.1:8080/v1`, and the URL
  is used verbatim, never rewritten.
- If the Lernfaro backend itself runs in a container, `localhost` inside that
  container is the container, not the Windows host. The operator must supply the
  address that resolves to the Sub2API container on the shared network (for
  example a compose service name, or `host.docker.internal` on Docker Desktop).
  Lernfaro neither guesses nor rewrites that address.
- Outside production a non-loopback endpoint is accepted; in production it is
  unknown to the egress allowlist unless the operator adds
  `llm:sub2api_standalone`.

## 5. Readiness for a bounded real model call — **BLOCKED**

Not ready, for two concrete prerequisites:

1. `SUB2API_API_KEY` must be configured in the provider profile (or supplied as
   `LERNFARO_SUB2API_TEST_KEY` for a local run), and the provider saved and
   applied.
2. `GET /v1/models` must succeed with that key, so one model can be approved:
   `DEEPTUTOR_COURSE_FACTORY_APPROVED_MODEL` must name the active model and
   `DEEPTUTOR_COURSE_FACTORY_LANGUAGES` must list an approved language.

No real model call was made in C19. `REAL_UPSTREAM_DISPATCH_ALLOWED = false`.

## 6. Compliance boundary

The installed image is the Wei-Shaw upstream (`weishaw/sub2api:latest`,
`0.2.26`, revision `9494105c…`), not `agent-teams-ai/sub2api-standalone`.
The team source documents that using such a gateway may violate upstream provider
terms and that its authors do not authorize commercial operation. No terms were
accepted on the owner's behalf, no compliance endpoint was called, and no
subscription-account redistribution was enabled. A commercial deployment that
relies on subscription credentials needs its own legal review before it can be
called production-ready.
