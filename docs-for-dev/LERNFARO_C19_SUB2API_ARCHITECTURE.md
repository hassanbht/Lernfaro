# Lernfaro — C19 Sub2API-Standalone Provider Architecture

Status vocabulary for this section is **PASS**, **PARTIAL**, **BLOCKED**,
**NOT_TESTED**.

Baseline: `cbb6898ea43627fcb99e35a798f30b8f31364a61` (Product branch
`product/phase-0.5-preserve-product-layer`). This phase integrates Sub2API as a
**provider entry in the existing provider registry**, not as a second gateway.

## 1. What the installed local service actually is

The owner reported an `agent-teams-ai/sub2api-standalone` install at
`http://localhost:8080/v1`. The running instance was inspected without touching
its configuration, accounts, quotas or credentials:

| Fact | Value |
| --- | --- |
| Container | `sub2api` |
| Image | `weishaw/sub2api:latest` |
| Image digest | `sha256:2fae951d1050f0e0d4c62c1691af9ff919439201f3fec0b5ab7f4aefee83a8fa` |
| Image version label | `0.2.26` |
| Image source revision | `9494105c7e350937a61bd78b3f913a5a10867f58` (`https://github.com/Wei-Shaw/sub2api`) |
| Created / started | `2026-11-30T22:11:44Z` / `2026-12-02T07:08:20Z` |
| Published binding | `0.0.0.0:8080` → container `8080` (in addition to a `127.0.0.1:8080` listener) |
| Dependencies | `sub2api-redis` (`redis:8-alpine`), `sub2api-postgres` (`postgres:18-alpine`), both unpublished on the host |

**Identity finding:** the installed image is the Wei-Shaw upstream
(`Wei-Shaw/sub2api`), *not* the team repository `agent-teams-ai/sub2api-standalone`
named in the mission. The install was left untouched rather than updated to match,
as required. Lernfaro therefore integrates the **Sub2API protocol surface**, and the
provider is named `sub2api_standalone` for the configuration the team will run;
pointing it at either distribution is an administrator decision, because both speak
the same wire protocol.

## 2. Verified API contract (read-only, unauthenticated probes)

No credential was sent; these probes only establish which routes exist and which
require authentication.

| Probe | Result |
| --- | --- |
| `GET /health` | `200 {"status":"ok"}` |
| `GET /v1/models` | `401 API_KEY_REQUIRED` — Bearer, `x-api-key` and `x-goog-api-key` accepted |
| `POST /v1/chat/completions` | `401` (route exists) |
| `POST /v1/responses` | `401` (native Responses route exists) |
| `POST /v1/messages` | `401` (Anthropic Messages route exists) |
| `POST /v1/models` | `404` (GET-only route) |
| `GET /` | `200` HTML administration UI (`zh-CN`) |

So Chat Completions, native Responses and Anthropic Messages are all served by the
install. Lernfaro's OpenAI-compatible transport supports the first two
(`api_format` `openai_chat` / `openai_responses`); the Anthropic Messages route is
reachable only through the existing Anthropic backend, and the provider does not
enable it by default because Sub2API's OpenAI-facing contract is what the
integration targets.

## 3. Implementation

The entire change is one registry entry plus alias tolerance in
`deeptutor/services/provider_registry.py`:

```python
ProviderSpec(
    name="sub2api_standalone",
    keywords=("sub2api",),
    env_key="SUB2API_API_KEY",
    display_name="Sub2API (Standalone)",
    backend="openai_compat",
    is_gateway=True,
    default_api_base="http://127.0.0.1:8080/v1",
)
```

What this reuses, unchanged:

- **Transport** — `OpenAICompatProvider`, the same class as OpenAI, OpenRouter,
  Ollama and every other OpenAI-speaking provider. No Sub2API client exists.
- **Model catalogue** — `model_catalog.json` profiles under `services.llm`, the
  normal save/apply/draft path, the same masking (`***`) for the API key.
- **Model discovery** — `POST /api/settings/fetch-models` calls
  `factory.fetch_models(binding, base_url, api_key, api_format)`, which lists
  `GET {base}/models` with the configured credential.
- **Approved-model gate** — the Course Factory `configured-llm` provider still
  requires `DEEPTUTOR_COURSE_FACTORY_APPROVED_MODEL` to equal the active model,
  whatever binding serves it.
- **Accounting** — the canonical `reserve → mark_dispatch_intent → settle`
  pipeline, fed by the provider's reported usage.
- **Administration UI** — the provider list is derived from the registry
  (`settings.py::_provider_choices`), so the entry appears as a selectable
  provider with its default endpoint and API formats. No web code changed.

### Why `is_gateway=True` and `is_local=False`

The default endpoint is loopback, and the provider is installed beside Lernfaro.
That does **not** make its data path local: a request that leaves Lernfaro for this
endpoint is forwarded off the machine to an upstream vendor. The production egress
allowlist (`services/security/egress.py`) grants a loopback exemption only to
providers that answer locally (`model_provider_is_local`), so marking this one
local would approve the data path implicitly. Instead a production deployment must
list `llm:sub2api_standalone` in `DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS`,
which is where its operator acknowledges the upstream terms. Outside production
nothing changes, so local testing keeps working.

`is_gateway=True` also keeps the provider out of `find_by_model`, so a model name
never silently re-routes a call into Sub2API.

### Aliases

`canonical_provider_name` snake-cases its input, and pydantic's generator splits
the digits (`sub2api` → `sub_2_api`). The alias table lists the spellings an
operator types, and the lookup also tries the compact key form, so
`sub2api`, `sub2api_standalone`, `sub2api-standalone`, `Sub2API` and
`Sub2API-Standalone` all resolve to the registry entry. Only aliases are listed
compactly; no existing provider name resolves differently.

## 4. Intended chain

```
Lernfaro → Sub2API-Standalone → authorized upstream provider
Lernfaro → get-tok            → fake/authorized upstream   (unchanged)
```

Sub2API is not routed through get-tok, and get-tok is not routed through Sub2API.
Each is an independent provider entry.

## 5. Deliberately unchanged

- Sub2API account ownership, OAuth custody, billing, quotas, upstream credentials.
- No compliance acknowledgement was posted, and none is auto-accepted: the install's
  terms remain the operator's to accept, in its own UI.
- No hard monetary quota is activated; usage accounting stays audit-only as before.
- No Sub2API code was vendored, copied or added to this repository.
