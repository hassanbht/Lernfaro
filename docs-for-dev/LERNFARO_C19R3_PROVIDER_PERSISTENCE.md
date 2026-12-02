# C19-R3 — Provider persistence

## Status: PARTIAL (backend promotion verified; admin browser E2E not executed)

| Item | Value |
| --- | --- |
| Starting HEAD | `d8e1c99700a5081252ddd106f74117efa4ddb3c3` (`product/phase-0.5-preserve-product-layer`) |
| Team Sub2API HEAD | `8f47de2ca2b7d1ab7e596188869c8521526dd241` (`main`) |
| Live install | `sub2api` container, image `weishaw/sub2api:latest`, `127.0.0.1:8080` |
| Live compose | `D:\Project\sub2api-standalone\sub2api\docker-compose.local.yml` |
| Team test instance | `c19r1-sub2api`, port `127.0.0.1:18081` |

The C19-R2 browser run reported that a provider configured in the admin UI
(test-provider 200 ×3, `PUT /api/settings/draft` 200, `POST /api/settings/apply`
200) was gone after a reload while an API-created profile persisted. That is a
UI/state-plumbing defect; the endpoint layer is not implicated.

## What was verified now

Two isolated reproductions were run in `D:\AI\release-validation\c19r3` against
the Product source at HEAD, with an isolated home (no Product, live-Sub2API or
team-install data touched):

1. **Service layer** (`repro_provider.py`): load catalog → append a
   `sub2api_standalone` connection with a synthetic key → `merge_draft_secrets`
   → draft save → no-body apply (`restore_catalog_secrets`,
   `reconcile_codex_catalog_update`, `ModelCatalogService.apply`) → draft clear
   → fresh `ModelCatalogService` instance read. Result:
   `draft_has_connection True`, `reloaded_has_connection True`,
   `draft_file_exists False`.
2. **Endpoint layer** (`repro_endpoints.py`): the real router handlers
   `update_settings_draft(SettingsDraftPayload(...))` and `apply_catalog(None)`
   driven with an admin `CurrentUser` bound. Result:
   `draft_saved_has_connection True`, `apply_response_has_connection True`,
   `catalog_after_has_connection True`, `fresh_instance_has_connection True`.

So a new connection with a real key survives draft → apply → reload at the
backend today, and the stored key is not masked on disk.

## What this does not establish

* The real admin **browser** flow was not re-run. `B8–B11` remain `NOT_TESTED`.
* No Product frontend change was made. The R2 symptom is a UI reconciliation
  issue; the store's `applyCatalog` and `draftEnvelope` were read and their
  send path looks correct, so the next step is a browser run against a fresh
  production build with a network capture, not a speculative rewrite.

## Operator note

The team checkout `D:\Project\sub2api-standalone` has no `deploy/` working tree:
`git status` reports every `deploy/*` file as deleted while the live `sub2api`
container still runs from `sub2api/docker-compose.local.yml`. Nothing was
restored or recreated here; review that deletion separately.
