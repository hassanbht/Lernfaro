# Lernfaro — First-Run Setup Guide

**Product:** Lernfaro
**Where:** Settings > Setup (the provisioning wizard)
**Phase:** 4.54
**Date:** 2026-11-11

> **Brand transition note.** Previously branded SmartTutor. All UI copy in this
> wizard now reads Lernfaro; the setup API paths and stored keys are unchanged.

A fresh installation is *unprovisioned*: no administrator account exists and no
license is installed. The wizard walks through eight steps and records each one
in the provisioning state.

---

## 1. Open the application

Start Lernfaro (`deeptutor start`) and open the printed URL. The login page
shows the Lernfaro brand. With no accounts yet, use Settings > Setup.

## 2. The eight setup steps

| # | Step id | Meaning |
|---|---------|---------|
| 1 | `installation_initialized` | A stable installation identity exists for this instance |
| 2 | `administrator_created` | The first organization administrator exists |
| 3 | `license_activated` | A signed license was imported and verified |
| 4 | `features_entitled` | The license grants this organization's features |
| 5 | `provider_configured` | An AI provider is configured in Settings > Language models |
| 6 | `provider_connectivity_tested` | The provider connection test succeeded |
| 7 | `model_permissions_assigned` | Approved model profiles are authorized for generation |
| 8 | `first_learner_provisioned` | At least one learner exists within the seat ceiling |

## 3. Create the first administrator

1. Read the one-time **bootstrap token** printed at first startup.
2. Enter a username, a strong password and the token.
3. Submit. The header `X-Bootstrap-Token` authorizes this first-admin creation.

Without a bootstrap token, first-admin creation is refused. Keep the token out
of logs and chat.

## 4. Choose the deployment profile

Select one profile. It is chosen once and then enforced by the license layer:

| Profile | Default enforcement | Use |
|---------|--------------------|-----|
| Development | Permissive | Local development only |
| Legacy compatibility | Permissive | Existing installations upgraded to this phase |
| Customer self-hosted | Enforced | Customer runs Lernfaro on its own infrastructure |
| Lernfaro-managed dedicated | Enforced | One dedicated installation per organization |

An organization administrator cannot change a production profile or downgrade
it to permissive enforcement.

## 5. Activate the license

Copy the installation identifier shown on the page, request a license bound to
it, and paste the signed artifact into Settings > License. See
`LERNFARO_LICENSE_ACTIVATION_GUIDE.md` for the full procedure.

## 6. Configure the provider

Configure the organization's AI provider in Settings > Language models. Lernfaro
does not supply inference; the organization owns the credentials and the cost.

## 7. Provision the first learner

Create a learner account. If the license has a seat ceiling, creation is refused
once the ceiling is reached; disable an existing account to free a seat.

## 8. Verification

- All eight steps show complete.
- Settings > License shows status `valid` with the expected entitlements.
- The provider connectivity test passes.
- Backup the `data/` tree before handing the installation to users.

## Common problems

| Symptom | Cause | Fix |
|---------|-------|-----|
| "Enter the bootstrap token shown at first startup" | First administrator not yet created | Use the token printed at startup |
| License status `installation_mismatch` | License issued for another installation | Request reissue for this installation identifier |
| License status `seat_limit_reached` | Enabled accounts equal the licensed seats | Disable an account or renew with more seats |
| Provider step incomplete | No provider profile applied | Configure and apply a profile in Settings > Language models |
| Setup page shows no product name | Stale frontend build | Rebuild the web app; identity comes from `web/lib/productIdentity.ts` |
