# Lernfaro — Administrator Guide

**Product:** Lernfaro
**Audience:** Organization administrator
**Phase:** 4.54
**Date:** 2026-11-11

> **Brand transition note.** Previously branded SmartTutor. Menu labels, page
> titles and notices now read Lernfaro; API paths and stored settings keys keep
> their original `deeptutor`/`settings` names.

---

## 1. Your responsibilities

| Area | What you own |
|------|--------------|
| Accounts | Creating, disabling and removing users; seat usage |
| License | Importing and renewing the signed license; feature entitlements |
| Providers | Configuring AI providers and model profiles for the organization |
| Content | Knowledge bases, source documents, courses and practice |
| Operations | Backups of the `data/` tree; release upgrades |

You do **not** control: the global product brand (set by the deployment),
license signing keys, or Lernfaro's inference spend — your organization pays its
own provider costs.

## 2. User administration

Open Admin > Users.

- **Admins** manage users, licensing and providers.
- **Learners** consume one seat each.
- **Partners** are synthetic accounts used by partner channels.
- Disabling an account frees a seat immediately and invalidates its tokens.
- Re-enabling an account consumes a seat and checks the ceiling first.

All accounts live in one store under `data/system/auth/users.json`. This path is
unchanged by the rebrand.

## 3. Content workflow

1. **Knowledge base** — upload source documents; retrieval uses them as evidence.
2. **Course Factory** — generate an outline from sources, review it, generate
   lessons, then publish.
3. **Practice authoring** — draft practice items from the same sources, review,
   approve.
4. **Learner practice** — learners answer; grading is server-side.
5. **Adaptive Learning** — recommendations and review follow recorded mastery.
6. **Visual Tutor** — concept maps, process flows and comparison matrices from a
   learner objective.

Source-grounded answers cite the document; a citation that is not present in the
evidence is rejected rather than shown. Use Practice > evidence review to check
that behavior after a provider change.

## 4. Provider configuration

Providers and model profiles are managed in Settings > Language models and
persisted in `data/user/settings/model_catalog.json`. The organization owns the
credentials and pays for inference. See
`LERNFARO_PROVIDER_MODEL_CONFIGURATION_GUIDE.md`.

## 5. Licensing

See `LERNFARO_LICENSE_ACTIVATION_GUIDE.md`. In short:

- Settings > License shows status, seats, expiry and entitlements.
- Import a signed artifact to activate or renew.
- Enforcement in production is `enforced`: generation needs a valid license with
  the feature entitlement, an enabled provider and no kill switch.

## 6. Languages and layout

Maintained locales: English, German, Austrian German, Persian (RTL) and Chinese.
The product name stays `Lernfaro` in every locale. Persian renders right-to-left;
verify ordering when you publish content in mixed Persian/English.

## 7. Backup and restore

Back up the whole `data/` tree — it contains accounts, license state, settings,
knowledge bases, courses, practice items and learning records. Procedure:
`LERNFARO_BACKUP_RESTORE_GUIDE.md`.

Restoring the same tree on a new host keeps the installation identifier and the
license stays valid. A brand-new installation gets a new identifier and needs a
reissued license.

## 8. Routine operations

| Task | How |
|------|-----|
| Check health | `GET /health/ready` on the backend |
| Check version | Settings > About |
| Update | Settings > About (managed installations) or the documented install procedure |
| Review license | Settings > License |
| Free a seat | Disable an account in Admin > Users |
| Rotate a provider key | Settings > Language models |

## 9. Things that must not be changed by hand

- `data/system/license/installation.json` — editing it invalidates the license.
- Signed license artifacts — never edit JSON; import a reissued license.
- `data/system/auth/` files — use the admin UI.
- Internal identifiers (`deeptutor` package, API paths, storage keys).

## 10. Support entry points

Settings > About links the upstream project and documentation. No Lernfaro
support URL, email address or company contact has been approved yet, so none is
shown and none should be invented. Report issues through your agreed
organizational channel.
