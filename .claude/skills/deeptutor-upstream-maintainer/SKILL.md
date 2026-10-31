---
name: deeptutor-upstream-maintainer
description: Keep this SmartTutor product (a private customization of HKUDS/DeepTutor) in step with the official upstream. Use at the start of any substantial development phase, whenever the user mentions upstream, HKUDS, a new DeepTutor release, syncing, rebasing or merging the official source, and before committing or pushing product work.
---

# DeepTutor upstream maintainer

The canonical procedure is `docs-for-user/UPSTREAM_SYNC.md`; read it before acting.
The last integrated upstream commit is in `docs-for-user/upstream-baseline.json`.

## At the start of a substantial phase

1. `git remote -v`. Check that `upstream` fetches `https://github.com/HKUDS/DeepTutor.git`
   and pushes to `https://invalid.invalid/DO-NOT-PUSH.git`. If the push URL is wrong,
   set it back with `git config --local remote.upstream.pushurl ...`.
2. `git fetch upstream --tags --prune`, then compare with the recorded baseline:
   `git log --oneline <last_integrated_commit>..upstream/main` and
   `git rev-list --left-right --count main...upstream/main`.
3. Summarize what is new upstream for the user: features, fixes, dependency and
   data-model changes. Flag anything that touches the product seams listed in the guide.
4. Integrate compatible changes before (or alongside) the new feature work. Use a
   separate worktree on `integration/upstream-<date>`, merge `upstream/main` with
   `--no-ff`, and never merge straight into `main`.

## While integrating

- Resolve ordinary conflicts yourself. Read base, ours and theirs, plus upstream's
  commit message. Keep both behaviors when compatible, and move product behavior
  into upstream's new structure when it replaces ours.
- Never weaken the product invariants in the guide: the adults-only audience and
  per-account declaration, the fail-closed production preflight and egress allowlist,
  per-account isolation and material-level reading authorization, mastery changed only
  by the learning service, hidden answer keys, progressive hints, PDF provenance,
  `adult-tutor-v1`, and the answer/state-claim guards.
- Stop and ask only for a real product decision: conflicting security requirements,
  a destructive data migration, private data exposure, or an unapproved provider or
  licence.
- Merge locale catalogs by key against the merge base, not as text.
- Test migrations only on copies of synthetic data in an isolated `DEEPTUTOR_HOME`.

## Before committing and pushing

- Run the focused tests for what changed, then the broad suites listed in the guide.
  Compare against the recorded known failures and fix or report every new one.
  Never skip or weaken tests to get green.
- Commit every legitimate, validated product change in coherent commits. Stage files
  by name (never `git add .` or `-A`), and keep scratch files, credentials, synthetic
  account data and local tool folders out.
- Update `docs-for-user/upstream-baseline.json` in the integration merge.
- Push only to `origin` with a normal fast-forward push (HTTPS URL if the SSH alias is
  not configured). Never push to `upstream`, never force-push, and never rewrite
  published history.
