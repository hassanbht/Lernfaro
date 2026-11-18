# SmartTutor Brand Migration Inventory

**Date:** 2026-11-08  
**Phase:** 4.51 — SmartTutor Brand Migration & Acceptance

This inventory lists all occurrences of "DeepTutor" in the repository, grouped by category. Customer-facing primary branding must be zero occurrences of "DeepTutor" as the product name; all other categories are intentionally retained.

---

## 1. Legal / Upstream Attribution — RETAINED

These references must remain to satisfy Apache License 2.0 attribution requirements and preserve upstream provenance.

| File | Location | Context |
|------|----------|---------|
| `web/lib/productIdentity.ts` | `upstreamAttribution` | `"Based on DeepTutor (HKUDS)."` |
| `web/lib/productIdentity.ts` | `upstreamUrl` | `"https://github.com/HKUDS/DeepTutor"` |
| `web/features/settings/sections/AboutSettingsSection.tsx` | Legal & Notices | "Based on DeepTutor (HKUDS)", "SmartTutor is not affiliated with or endorsed by HKUDS..." |
| `web/features/settings/sections/AboutSettingsSection.tsx` | Project section | GitHub link to `https://github.com/HKUDS/DeepTutor` |
| `web/locales/{en,de,de-AT,fa-IR,zh}/app.json` | Various keys | "Upstream attribution: Based on DeepTutor (HKUDS)." |
| `LICENSE` | Root | Apache License 2.0 (upstream copyright) |
| `THIRD_PARTY_NOTICES.md` | Root | Third-party notices (if present) |
| `docs-for-user/UPSTREAM_SYNC.md` | Throughout | Upstream sync process documentation |
| `docs-for-user/UPSTREAM_V1_7_1_INTEGRATION.md` | Throughout | Upstream v1.7.1 merge documentation |
| `deeptutor/api/main.py` | Root handler | `"Welcome to DeepTutor API"` (internal diagnostic, not customer-facing brand) |

## 2. Technical Compatibility Identifiers — RETAINED

These identifiers are never renamed, per Phase 4.51 restrictions. They are internal compatibility surfaces, not customer-facing branding.

| Category | Examples |
|----------|----------|
| Python package/import namespace | `deeptutor` (package, directory, all `import deeptutor`) |
| API route paths | `/api/settings/license`, `/api/settings/provisioning/*`, etc. |
| Database tables / migration identifiers | Unchanged (SQLite/PocketBase file-based storage) |
| Session/cookie names | `dt_token` |
| Environment variables | `DEEPTUTOR_*` (e.g., `DEEPTUTOR_HOME`, `DEEPTUTOR_PRODUCT_AUDIENCE`) |
| Storage paths | `data/system`, `data/user`, `data/users/<uid>`, `data/partners` |
| Settings keys | `model_catalog.json`, `system.json`, `auth.json` |
| CLI commands / entry points | `deeptutor start`, `deeptutor serve`, `deeptutor init`, `deeptutor bootstrap-token` |
| Internal module identifiers | `deeptutor.license.*`, `deeptutor.services.auth`, etc. |

## 3. Historical Records — RETAINED (UNCHANGED)

These files are historical phase reports and must NOT be rewritten to pretend the earlier phases were originally named SmartTutor.

| File |
|------|
| `docs-for-user/PHASE_4_45_*.md` |
| `docs-for-user/PHASE_4_46_*.md` |
| `docs-for-user/PHASE_4_47_*.md` |
| `docs-for-user/PHASE_4_48_*.md` |
| `docs-for-user/PHASE_4_49_*.md` |
| `docs-for-user/PHASE_4_50_*.md` |
| All other `PHASE_*` reports in `docs-for-user/` |

## 4. Developer-Only References — RETAINED OR UPDATED SELECTIVELY

| File | Location | Decision |
|------|----------|----------|
| `deeptutor/**/*.py` | All Python source | RETAIN — internal package namespace, not customer-facing |
| `deeptutor_cli/**/*.py` | CLI source | RETAIN — internal tooling |
| `web/app/(utility)/avatar-preview/page.tsx` | Comments in utility page | RETAIN — developer utility, not customer-facing brand |
| `web/app/(workspace)/co-writer/sampleTemplate.ts` | Sample template content | RETAIN — sample/developer template, not production UI |
| Various TSX comments | `// DeepTutor ...`, `/** DeepTutor ... */` | RETAIN — internal developer comments, not customer-facing |
| `web/features/chat/trace/TracePresentation.tsx:1565` | Fallback agent name | UPDATED — `"DeepTutor"` → `"SmartTutor"` |
| `web/components/sidebar/SidebarShell.tsx` | Logo + aria-label | UPDATED — `/brand/smarttutor-logo.svg`, `"SmartTutor"` |
| `web/features/ui-layout/classic/ClassicSidebarShell.tsx` | Logo + aria-label | UPDATED — `/brand/smarttutor-logo.svg`, `"SmartTutor"` |
| `web/app/layout.tsx` | Favicon + metadata | UPDATED — SVG favicon, `PRODUCT_IDENTITY` |
| `web/lib/productIdentity.ts` | Product identity manifest | UPDATED — `"SmartTutor"`, `"AI-Powered Personalized Learning Platform"` |

## 5. Customer-Facing Primary Branding — ZERO OCCURRENCES

After migration, no customer-facing surface uses "DeepTutor" as the product name. All of the following now use "SmartTutor":

| Surface | Status |
|---------|--------|
| Product identity manifest (`productIdentity.ts`) | SmartTutor |
| Browser document title / layout metadata | SmartTutor |
| Favicon / brand logo | SmartTutor SVG (original asset) |
| Sidebar brand link + aria-label | SmartTutor |
| About page header + description | SmartTutor |
| Setup Wizard page | SmartTutor |
| License page | SmartTutor |
| Login page | SmartTutor |
| Dashboard / main application shell | SmartTutor |
| Locale files (en, de, de-AT, fa-IR, zh) | SmartTutor |

The brand regression test (`tests/brand/test_brand_regression.py`) verifies:
- No customer-facing file uses "DeepTutor" as the product name
- Product identity declares SmartTutor
- Upstream attribution is preserved in productIdentity.ts and About page
- All 5 maintained locales use SmartTutor, not DeepTutor

## 6. Files Added or Modified by Phase 4.51

### Brand assets (new)
- `web/public/brand/smarttutor-logo.svg` — Original SmartTutor logo
- `web/public/brand/favicon.svg` — Original SmartTutor favicon

### Brand identity (modified)
- `web/lib/productIdentity.ts` — SmartTutor name, subtitle, upstream attribution preserved
- `web/app/layout.tsx` — SVG favicon, SmartTutor title

### UI branding (modified)
- `web/features/ui-layout/classic/ClassicSidebarShell.tsx` — SmartTutor logo + aria-label
- `web/components/sidebar/SidebarShell.tsx` — SmartTutor logo + aria-label
- `web/app/(admin)/admin/users/page.tsx` — SmartTutor Admin · User Management
- `web/features/settings/sections/AboutSettingsSection.tsx` — SmartTutor + Legal & Notices section
- `web/features/settings/sections/SetupWizardSection.tsx` — SmartTutor references
- `web/features/chat/trace/TracePresentation.tsx` — SmartTutor fallback agent name
- Various components: `AttachmentProcessingStatus.tsx`, `KbKiwixArticlesSection.tsx`, `MemoryHub.tsx`, `ModulesPanel.tsx`, `RegistryControls.tsx`, `CalendarRail.tsx`, `DocumentParsingSettingsSection.tsx`, `ChatComposer.tsx`, etc.

### Locale files (modified)
- `web/locales/en/app.json` — SmartTutor strings
- `web/locales/de/app.json` — SmartTutor strings
- `web/locales/de-AT/app.json` — SmartTutor strings
- `web/locales/fa-IR/app.json` — SmartTutor strings (RTL-compatible)
- `web/locales/zh/app.json` — SmartTutor strings

### Tests (new)
- `tests/brand/test_brand_regression.py` — Brand regression guard

### Documentation (new)
- `docs-for-user/TRADEMARK_RESEARCH.md` — Preliminary trademark research (NOT VERIFIED)
- `docs-for-user/SMARTTUTOR_BRAND_MIGRATION_INVENTORY.md` — This file
- `docs-for-user/PHASE_4_51_SMARTTUTOR_BRAND_AND_ACCEPTANCE_REPORT.md` — Final phase report

## 7. Verification

- Brand regression test: **10/10 passed**
- Frontend typecheck: **Passed**
- Frontend lint (changed files): **Passed**
- i18n parity: **Passed** (pre-existing zh coverage gaps only)
- Backend tests: **No regressions** (pre-existing test_service failures unrelated)
