# Lernfaro — Provider & Model Configuration Guide

**Product:** Lernfaro
**Where:** Settings > Language models
**Phase:** 4.54
**Date:** 2026-11-11

> **Brand transition note.** Previously branded SmartTutor. Provider settings,
> storage keys (`model_catalog.json`) and API paths are unchanged.

---

## 1. Principle

Lernfaro licenses the software. The customer organization configures and pays
for its own AI provider. Lernfaro never supplies inference, never shares an API
key between organizations and never requires a subscription login for a provider.

## 2. Where configuration lives

- UI: Settings > Language models.
- Storage: `data/user/settings/model_catalog.json` (part of the `data/` backup).
- Runtime: applied profiles are read at generation time; **Save Draft** writes
  all profiles, **Apply** activates the selected one and refreshes runtime
  clients.

Keys are redacted (`***`) on API reads, but they are stored in plain JSON on
disk. Protect the backup accordingly.

## 3. Supported provider families

Use only what the installed catalog offers. The catalog in this release includes
these families (availability depends on the modules installed):

| Family | Typical use | Credential |
|--------|-------------|------------|
| OpenAI-compatible HTTP endpoint | OpenAI API and any compatible server (including a local server such as `http://localhost:11434/v1`) | API key or none for a local endpoint |
| Anthropic | Claude models through the Anthropic **API** | Anthropic API key |
| Azure OpenAI | Deployment-scoped OpenAI models | Endpoint + key |
| Other catalog profiles | Provider adapters shipped in the module set | Provider-specific |

**Not supported:** signing in with a Claude.ai subscription, sharing a ChatGPT
subscription, or any consumer-chat credential as an API integration. Lernfaro
requires provider **API** access.

## 4. Configure a local provider

1. Start your local inference server (for example an OpenAI-compatible server on
   port 11434).
2. Settings > Language models > add a profile with base URL
   `http://<host>:<port>/v1`.
3. Select a model the server actually serves.
4. Save Draft, then Apply.
5. Run the connectivity test.

In Docker, `localhost` inside the Lernfaro container is not the host. Use the
documented shared-network service name or `host.docker.internal` with the
published port.

## 5. Configure OpenAI

1. Create an API key in the OpenAI account owned by your organization.
2. Add a profile with that API key and the models you are entitled to use.
3. Save Draft, Apply, then test connectivity.

## 6. Configure Anthropic

1. Create an API key in the Anthropic account owned by your organization.
2. Add an Anthropic profile with the key and the Claude models you will use.
3. Save Draft, Apply, then test connectivity.

## 7. Assign models to Lernfaro purposes

Lernfaro's generation purposes (`course_outline`, `course_lesson`,
`practice_draft`) resolve through the native model catalog. Assign a model to
each purpose you intend to use; a purpose with no capable model fails closed with
a configuration error instead of silently falling back.

Also set which model profiles learners may use, if your deployment restricts
that.

## 8. Security expectations

- Provider error bodies are content-free: no prompts, no keys.
- No arbitrary client-side provider override.
- No silent fallback to an unconfigured provider.
- A configured provider does not grant unlicensed features, and a valid license
  does not supply inference credits.

## 9. Verification after any provider change

1. Connectivity test passes.
2. One course outline generation succeeds (spends provider credits).
3. One lesson generation with citations succeeds.
4. One practice draft is produced and can be approved.
5. Ask a source-grounded question and confirm citations resolve; confirm an
   invalid citation is rejected.

## 10. Costs

Every generation spends the organization's provider credits. Lernfaro shows no
inference pricing and does not bill for AI usage. Monitor spend in your provider
account.
