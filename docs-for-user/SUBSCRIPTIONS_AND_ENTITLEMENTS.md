# Subscriptions, Plans and Entitlements (Phase 4.9)

Scope: the customer account/subscription area, a plan catalog, a server-side
entitlement model with its lifecycle, an administrator console, and a payment
boundary. Everything here is **uncommitted work in the primary worktree**.

**Verdict: partially complete, by design.** The entitlement foundation, the
catalog, the customer pages, the admin console and the audit trail are
implemented and tested. **Purchasing is not implemented and cannot be started**:
no payment provider, product, price, currency, billing interval, cancellation
policy, refund rule, tax treatment or legal term has been approved, so no
provider was chosen, no SDK was added, and checkout returns an explicit closed
state (`503`) instead of a simulated success.

## 1. Status by capability

| Capability | Status | Evidence |
| --- | --- | --- |
| Registration / login reuse | **Working (reused)** | existing `deeptutor/api/routers/auth.py`; no second identity system was added |
| Plan catalog (customer) | **Working, data-dependent** | `GET /api/commerce/catalog`; renders "not configured" until an operator catalog exists |
| Customer account/subscription area | **Working** | `GET /api/commerce/me`, `/plans`, `/subscription` |
| Authoritative entitlement persistence | **Working** | per-account record under `data/system/commerce/entitlements/<account-id>.json` |
| Server-side entitlement enforcement | **Implemented seam, nothing gated yet** | `evaluate_feature()`; the gate is inactive while no catalog marks a feature as paid |
| Lifecycle (pending/active/expired/cancelled/revoked/renewed) | **Working** | `deeptutor/commerce/models.py`, `service.py` |
| Admin entitlement management + audit | **Working** | `/api/commerce/admin/*`, `GET /api/commerce/admin/audit` |
| Checkout | **Blocked on owner decisions** | `POST /api/commerce/checkout` → `503 catalog-unconfigured` / `provider-not-approved` |
| Payment webhook | **Working boundary, no provider registered** | `POST /api/commerce/webhooks/{provider}` refuses unknown providers and unverified events |
| Parent dashboard / adaptive learning / video | **Not implemented (later phases)** | see §14 |

## 2. Audit: what already existed and was reused

* **Identity** — `deeptutor/multi_user/identity.py` is the account store
  (`data/system/auth/users.json`) with a stable `u_<hex>` id per account, roles
  (`admin`/`teacher`/`student`/`user`), `disabled`, and `token_version`.
  `get_user_by_id()` resolves the stable id; usernames are mutable and are never
  used to address entitlements.
* **Authentication** — `deeptutor/api/routers/auth.py` owns login, registration,
  cookies/bearer tokens, `require_auth`, `require_admin` and
  `require_learning_surface`; `decode_token()` revalidates the *current* account
  on every request, so a disabled account loses access without a new token.
* **Authorization** — `require_learning_surface` default-denies any path it does
  not map to `chat`/`reading`/`books`. Commerce is deliberately **not** behind
  it: a restricted learning account still owns its subscription (test
  `test_a_restricted_learning_account_can_still_read_its_subscription`).
* **Per-user state pattern** — `deeptutor/multi_user/grants.py` stores
  per-account JSON with an atomic write plus a cross-process file lock. The
  entitlement store follows that pattern rather than inventing a third one.
* **Audit** — `deeptutor/multi_user/audit.py` appends secret-free JSON lines to
  `data/system/audit/usage.jsonl`; `log_admin_action()` records actor, action,
  target and a short summary.
* **No prior commerce code** — a repository-wide search for
  `subscription|entitlement|billing|checkout|payment` found no existing
  subscription, license or billing implementation to extend.

## 3. Domain model

`deeptutor/commerce/models.py` defines one immutable record:

| Field | Meaning |
| --- | --- |
| `id` | `ent_<hex>`, server-generated |
| `user_id` | the account's stable id — the only owner reference |
| `plan_id` | a plan from the operator catalog |
| `features` | the plan's feature ids **snapshotted at grant time**, so a later catalog edit cannot silently change what an existing customer bought |
| `status` | stored decision: `pending` `active` `cancelled` `revoked` |
| `starts_at` / `expires_at` | UTC timestamps; `expires_at` is required |
| `renewal` | `none` `manual` `auto` |
| `cancel_at_period_end` | cancellation that keeps access until `expires_at` |
| `cancelled_at` / `revoked_at` | when the terminal transition happened |
| `source` | `admin-grant` `provider` `migration` |
| `provider_event_id` | idempotency key for provider activations |
| `note` | the administrator's written reason |
| `created_at` / `updated_at` | record timestamps |

**Effective status** is derived per request (`effective_status(now)`):
`revoked` → `revoked`; `cancelled` → `cancelled`; `starts_at` in the future →
`pending`; `expires_at` reached → `expired`; otherwise `active`. Nothing has to
run for an entitlement to stop granting access — there is no cron, and expiry is
a property of the record, not a scheduled job (test
`test_expiry_needs_no_scheduler`).

## 4. Persistence and its relationship to account identity

```
data/system/auth/users.json                          accounts (existing)
data/system/commerce/plans.json                      operator catalog (optional)
data/system/commerce/entitlements/<account-id>.json  {"version":1,"user_id":…,"entitlements":[…]}
```

* Records are addressed **by account id only**. `entitlement_path()` rejects an
  id that is not a safe token, and `Entitlement.from_record()` refuses a document
  whose `user_id` does not match the file it was found in
  (`test_a_record_stored_under_another_account_is_refused`). A rename or an
  e-mail change therefore cannot detach or hijack a subscription.
* Writes use `atomic_write_text()` inside a thread lock **and** an OS file lock
  (`mutate_entitlements()`), so two concurrent admin/provider writers cannot
  both read the same "before" state and drop each other's record.
* Reads fail loudly: a file that exists but cannot be parsed raises
  `EntitlementStorageError`, which the API maps to `503
  entitlement-storage-unavailable` and which the feature gate treats as **denied**.
  "Cannot read the paid state" is never "this account is unpaid".

**Deliberate non-goal: PostgreSQL.** The authoritative identity store in this
repository is the JSON account store; entitlements live beside it under the same
deployment tree, keyed by the same immutable id. Introducing a second store
would create two competing authorities for the same fact. The limitation is
honest: this is a single-node, single-process deployment model. Multi-worker
deployments already have the same caveat as `users.json`, and a real multi-node
deployment needs a transactional store for accounts *and* entitlements together
— that is a migration project, not a Phase 4.9 change (see
`COMMERCIAL_READINESS_AUDIT.md` §6). No local PostgreSQL work was needed, which
also means the unresolved `pg_hba.conf` restart follow-up did not block this
phase.

## 5. Lifecycle

```
             grant                expiry reached
   (none) ──────────► active ──────────────────────► expired
                        │  ▲                            │
          cancel at end │  │ renew                      │
                        ▼  │                            ▼
                 active(ending) ──period end──► expired
                        │
             cancel now │ revoke
                        ▼
                   cancelled ──revoke──► revoked (terminal)
```

| Operation | Endpoint | Rules |
| --- | --- | --- |
| Grant | `POST /api/commerce/admin/entitlements` | plan must exist in the catalog; account must exist; reason ≥ 3 chars; period 1–3660 days; a second **active** grant for the same plan is refused (`409 entitlement-exists`) |
| Renew (extend) | `…/{id}/renew` | new expiry must be **later** than the current one; refused for `cancelled`/`revoked`; clears `cancel_at_period_end` |
| Cancel at period end | `…/{id}/cancel` (`at_period_end: true`) | access survives until `expires_at`, then lapses |
| Cancel immediately | `…/{id}/cancel` (`at_period_end: false`) | status `cancelled`; access ends now |
| Revoke | `…/{id}/revoke` | terminal; `revoked` can never return to `active`, so a mistake is corrected by a new grant and the audit trail stays readable |
| Provider activation | internal only | only reachable from a *verified* provider event; idempotent on `provider_event_id` |

Transitions are validated by `ALLOWED_TRANSITIONS` in `models.py`, so an invalid
transition raises `EntitlementConflict` → `409 transition-refused` instead of
writing a contradictory record.

## 6. Server-side enforcement

`evaluate_feature(user_id, feature)` is the single decision point:

1. no catalog, or enforcement disabled, or the feature is not listed under
   `enforcement.features` → **allowed** (`not-enforced`) — the default posture;
2. enforcement on and the feature listed → **allowed** only if an entitlement
   that is active *now* carries that feature;
3. entitlement records unreadable → **denied** (`entitlements-unavailable`);
4. catalog unreadable → **denied** (`configuration-unavailable`).

**Nothing is gated in this phase.** No plan or price has been approved, so
attaching the gate to an existing route would invent a paywall and could lock
current users out. The gate is implemented, unit-tested, and inert until an
operator adds a plan and lists the feature under `enforcement.features`. The only
authorization that runs today is the ordinary one: `require_auth` for the
customer surface, `require_admin` for every administrative operation, and
per-account addressing for reads.

## 7. HTTP surface

| Method | Path | Guard | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/commerce/catalog` | authenticated | approved plans + `checkout.available/reason` |
| `GET` | `/api/commerce/me` | authenticated | own entitlements, effective status, features |
| `POST` | `/api/commerce/checkout` | authenticated | starts checkout, or `503` with the missing decision |
| `GET` | `/api/commerce/admin/entitlements` | admin | paginated `query`/`limit`/`offset` account list |
| `POST` | `/api/commerce/admin/entitlements` | admin | grant |
| `POST` | `/api/commerce/admin/entitlements/{id}/renew` | admin | extend expiry |
| `POST` | `/api/commerce/admin/entitlements/{id}/cancel` | admin | cancel (now or at period end) |
| `POST` | `/api/commerce/admin/entitlements/{id}/revoke` | admin | revoke |
| `GET` | `/api/commerce/admin/audit` | admin | recent `commerce.*` audit entries |
| `POST` | `/api/commerce/webhooks/{provider}` | signature | provider callback (public route) |

The account id always comes from the authenticated token on the customer
surface. A `user_id` in a request body is honoured only on the admin router,
after `require_admin` has run. No response contains a filesystem path, a
provider secret, a stack trace or another account's data (asserted in
`test_admin_listing_paginates_filters_and_never_leaks_paths`).

## 8. Administrator console and audit

`/admin/subscriptions` lists accounts with their entitlement state, filters by
username or account id, paginates, and offers grant / extend / revoke inline.
Every mutation requires a typed reason and is written through
`log_admin_action()` as `commerce.entitlement.grant|renew|cancel|revoke|
provider-activation` with actor id, actor username, target account, the reason,
and the changed fields. The page shows the last 15 events; `GET
/api/commerce/admin/audit` exposes them to other admin tooling.

Hiding the UI is not the boundary: every one of these endpoints re-checks
`require_admin` server-side, and a non-admin gets `403` even with a hand-crafted
request (`test_admin_endpoints_refuse_non_admins`).

## 9. Plan catalog (operator data)

`data/system/commerce/plans.json` — absent means "not configured". The file is
validated strictly: a malformed catalog is an error, never an empty offer page.

```json
{
  "version": 1,
  "currency": "EUR",
  "checkout": { "provider": null },
  "enforcement": { "enabled": false, "features": [] },
  "plans": [
    {
      "id": "family",
      "name": "Family",
      "description": "Up to five learners",
      "features": ["family-sharing", "offline-books"],
      "price": { "amount": "9.90", "interval": "month", "currency": "EUR" },
      "trial_days": null,
      "i18n": { "fa-IR": { "name": "…", "description": "…", "features": ["…", "…"] } }
    }
  ]
}
```

* **The block above is a schema illustration, not an approved offer.** No price,
  currency, plan name or term is proposed by this repository; the file does not
  exist in the checkout.
* `price.amount` must be a decimal **string** (a JSON number is rejected, because
  a float would round silently); `interval` ∈ `week|month|year|once`; currency is
  an ISO-4217 code (normalized to upper case).
* `features` are slugs. An `i18n` entry may translate `name`, `description` and
  `features`; a partial feature translation is ignored rather than silently
  under-selling the plan.
* The catalog may not contain `api_key`, `secret`, `token`, `path`, `base_url`
  or any `*_key`, because it is served to customers.

## 10. Checkout: status and owner decisions

**Status: not integrated, and not fake-integrated.** `start_checkout()` returns
`CheckoutUnavailable` with a machine code
(`catalog-unconfigured`, `provider-not-approved`, `provider-not-registered`,
`unknown-plan`) and the API answers `503`. `POST /api/commerce/webhooks/{id}` is
mounted but rejects every callback today: an unknown provider is `404`, and a
registered provider that cannot verify the request is `400 invalid-signature`.
Request JSON alone can never create an entitlement
(`test_an_unverified_webhook_cannot_grant_anything`).

To go live, the owner must decide (and record here):

1. **Payment provider** and hosted-checkout capability (no provider has been
   chosen — deliberately; an SDK was not added to simulate one).
2. **Plans**: names, included features, and whether a trial exists.
3. **Prices, currency and billing interval** per plan.
4. **Recurring vs one-time** payment, and who owns dunning/retries.
5. **Cancellation, renewal and grace-period policy.**
6. **Refund policy, invoicing, and taxes/VAT** (the platform holds no tax logic).
7. **Customer-facing legal information** (terms, imprint, withdrawal rights).
8. **Which role administers grants** (today: `admin` only).

Then, still inside this architecture: register one `PaymentProvider`
implementation server-side (`register_provider`) whose `verify_event()` checks
the provider signature and maps the event to a stable `event_id`, set
`checkout.provider` in the catalog, and add the durable event log the provider
requires. The entitlement write path is already idempotent on `provider_event_id`
and already rejects an activation for an unknown account
(`test_a_verified_webhook_activates_once_even_when_replayed`).

Provider credentials never belong in the catalog, an entitlement record, an API
response or a log line; they belong to the provider object's own configuration.

## 11. Localization and accessibility

74 new interface strings were added and translated for `en`, `fa-IR`, `de-AT`,
`de`, `zh`, `pl` and `uk` (see `PRODUCT_IDENTITY_AND_LOCALIZATION.md` for the
counts and the `fr` gap). The new screens use logical direction utilities
(`ms-*`, `me-*`, `text-start`, `text-end`), labelled form controls, `role="alert"`
errors, a `<caption>` on the table, and `dt-flip-rtl` for the pagination chevrons
rather than a bulk icon mirror. The interface-language preference and the
AI-answer-language preference remain independent; nothing here reads either one
to decide access.

**The Phase 4.8.1 browser-based RTL verification is still outstanding.** No
browser, `node_modules`, typecheck or build was available in this environment, so
the new Persian screens (`/plans`, `/subscription`, `/admin/subscriptions`) are
verified by source/unit tests only.

## 12. Test evidence

Environment: Windows, Python 3.12, Node v24.13.1. **`pytest` is not installed**
and **`web/node_modules` does not exist**, so the project's own runners could not
be used. Results below come from (a) a pytest-compatible harness that executes
the real test files in `tests/multi_user/` and `tests/i18n/`, and (b)
`node --test` with Node's type stripping for the pure TypeScript modules. They
are labelled as such and are **not** a substitute for `pytest`/`vitest`.

| Command | Result |
| --- | --- |
| `python -m compileall -q deeptutor/commerce deeptutor/api/routers/commerce.py` | exit 0 |
| `PYTHONPATH=. python -c "from deeptutor.api.main import app; app.openapi()"` | exit 0, 9 `/api/commerce/*` paths present |
| harness: `tests/multi_user/test_commerce_entitlements.py` + `test_commerce_api.py` | **31 passed, 0 failed** |
| harness: `tests/i18n/test_persian_and_austrian_locales.py`, `test_german_locale.py`, `test_polish_locale.py`, `test_ukrainian_locale.py` | **79 passed, 0 failed** |
| `node web/scripts/i18n_parity.mjs` | exit 0 (fa-IR 27.2%, de-AT 95.7%, no strict-locale gaps) |
| `node --test web/tests/commerce-display.test.ts` | **7 passed, 0 failed** |
| `node --test web/tests/locale-direction.test.ts` | **9 passed, 0 failed** |
| `node --test web/tests/compact-locale-loader.test.ts` | **2 passed, 0 failed** |

Could not run, and therefore not claimed:

* `pytest` (absent) — including the Phase 4.3 security/egress and Phase 4.4
  authorization regressions, which were **not** re-run in this phase.
* `npm run typecheck`, `lint`, the production `build`, and `vitest`
  (`node_modules` absent). The new `.tsx` files are therefore **not
  typechecked**.
* Any browser/Playwright check — see §11.
* `web/tests/language-preferences.test.ts` and
  `web/tests/settings-readiness-i18n.test.ts` — both need the compiled CommonJS
  runner (`__dirname`) or packages that are absent (`lucide-react`); the failure
  is in the harness, not in the assertions.
* No PostgreSQL-dependent test was run, so the unresolved local
  `pg_hba.conf` restart follow-up (see
  `PRODUCTION_OPERATIONS_AND_RECOVERY.md`) remains an owner action.

## 13. Security notes

* Server is the only authority for plan, price, status and expiry. The client
  renders what it is given and never decides access.
* Entitlement ownership is per account id; cross-account addressing is
  impossible on the customer surface and refused with `404` on the admin surface
  (`test_one_account_cannot_revoke_another_accounts_entitlement`).
* `require_admin` is enforced per endpoint, not by hiding UI.
* Privileged changes carry an actor, a target, a reason and a timestamp in the
  audit log; secrets are rejected from summaries by construction (short,
  caller-provided payloads only).
* Deleting an account does not delete its entitlements file; the file is
  unreachable because no token can resolve to that account id, but a *re-created
  account gets a new id*, so it does not inherit them. An operator cleaning up
  should remove the orphan file; nothing in the UI offers that, deliberately, so
  a mistaken deletion cannot be erased silently.
* Disabled accounts are rejected by `decode_token()`, so they cannot read their
  subscription (`test_a_disabled_account_loses_access_to_its_subscription`).

## 14. Later roadmap phases — planned, not implemented

* **Phase 4.10** parent/guardian dashboard — not implemented.
* **Phase 4.11** adaptive learning — not implemented.
* **Phase 4.12** personalized educational video — not implemented.
* No subscription purchase, checkout success, invoice, refund or entitlement
  grant from a browser redirect exists anywhere in this tree.

## 15. Known limitations

1. Checkout is closed; §10 lists the decisions required to open it.
2. No payment-provider SDK or credential is present, by design.
3. The JSON store is single-node; a multi-node deployment needs a transactional
   account + entitlement store (`COMMERCIAL_READINESS_AUDIT.md` §6).
4. No frontend typecheck/build/browser verification (§12).
5. The `fr` catalog still lacks the 73 new commerce strings (English fallback),
   consistent with its pre-existing 530-key gap.
6. `de-AT` shares the German wording for these strings; no Austrian-specific
   term applies to subscription vocabulary (see
   `PRODUCT_IDENTITY_AND_LOCALIZATION.md`).
