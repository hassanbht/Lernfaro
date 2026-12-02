# Lernfaro — C18 GitHub Synchronization

Destination authorised by the owner: **https://github.com/hassanbht/Lernfaro**
(private). This document records what was audited, what was pushed and how to
sync safely next time.

## 1. Remote audit

| Ref | URL | Visibility | State at audit |
| --- | --- | --- | --- |
| `origin` (historical) | `git@github-personal:hassanbht/SmartTutor.git` | private | default `main` @ `4287b8c83` (2026-11-03); the SSH alias `github-personal` no longer resolves on this machine, so this remote is currently unreachable for push |
| `lernfaro` (new) | `https://github.com/hassanbht/Lernfaro.git` | private | empty (no refs, no default branch) when the push started |
| `upstream` | `https://github.com/HKUDS/DeepTutor.git` (fetch) / `https://invalid.invalid/DO-NOT-PUSH.git` (push) | public | fetch-only on purpose |
| `lernfaro-src` | `D:/Project/DeepTutor-Upstream` | local clone | read-only reference |

Authenticated identity: `gh` CLI account `hassanbht` with `repo`, `gist`,
`read:org`, `admin:public_key` scopes. HTTPS pushes use the gh credential helper
(`gh auth setup-git`); no token was written into the repository or the shell
history.

Local state before the push:

- branch `product/phase-0.5-preserve-product-layer`, HEAD `5151478fc` at the
  start of C18; this phase added `0687d9787` (licence fixes, README,
  `.gitignore`), `19094ce05` (inventory, licence acceptance, Sub2API record) and
  `2faf266ea` (workflow inventory, pushed as the publication point);
- **51 commits ahead of `origin/main`, 0 behind**;
- 1,019 commits across all local refs are not reachable from any `origin/*`
  ref — the month of unpushed Product work the owner described;
- 4,587 commits total, no local tags beyond the upstream release tags and
  `product-pre-c13-0f4e2629e`.

Nothing was reset, rebased or force-pushed at any point.

## 2. Pre-push security audit

Scan of every blob reachable from any local ref (35,392 blobs, script:
`D:\AI\release-validation\c18\tools\scan_history_secrets.py`, output
`evidence\history-secret-scan.txt`):

| Pattern | Hits | Disposition |
| --- | --- | --- |
| Private key blocks (`BEGIN … PRIVATE KEY`) | **0** | — |
| GitHub PATs (`ghp_/gho_/ghs_/ghu_`, `github_pat_`) | **0** | — |
| AWS access keys | **0** | — |
| Slack tokens / Google API keys / long bearer tokens | **0** | — |
| OpenAI-style `sk-…` strings | 3 | all upstream-public example values (see below) |
| Suspicious `*_SECRET/TOKEN/API_KEY=` assignments | 4,219 | code-level assignments and placeholders; the scan's allowlist does not model Python attribute access — reviewed by sampling, no value looked live |

The three `sk-` hits:

1. `test/test_llm_minimax.py` — a fallback default for `DASHSCOPE_API_KEY`;
2. `test/test_llm_minimax.py` in an older commit;
3. `.env.example_CN` — the same placeholder in the Chinese example env, in two
   commits.

Both are **already in the public upstream history** (`git log -S` on the local
`D:/Project/DeepTutor-Upstream` clone finds them), so publishing them again to a
private repository exposes nothing new. `HEAD` contains **no** `sk-…` match.

Current-tree hygiene: no `.env`, database file, key or credential JSON is
tracked. Tracked files that match a "secret" name are template or public
material: `.env.example`, `.env.example_CN`, `.secrets.baseline` (detect-secrets
baseline), `apps/desktop/assets/runtime-public.pem` (public half), and source
modules named `*credentials*.py`.

`.gitignore` gained local scratch/evidence rules before the push
(`.tmp-*`, `tmp_debug_*.py`, `seed_*.py`, `create_*.py`, `clear_path.py`,
`start_backend_*.ps1`, `start-next.bat`, `git_status.txt`, `.cloud-attachments/`,
`web/.tmp-*`, `docs-for-user/e2e-evidence/`).

**Outcome: PASS.** Nothing sensitive will be transmitted that is not already
public upstream.

## 3. Pre-push recovery point

`D:\AI\backups\lernfaro\lernfaro-product-c18.bundle` — created with
`git bundle create --all`, **verified** (`The bundle records a complete
history.`), 281 MB, contains all 4,587 commits, every local branch, `HEAD` and
the tags. `lernfaro-product-c18.txt` records the exact HEAD at bundle time.

This is a *Git* recovery point, not an application backup; the application data
backups remain in `D:\AI\backups\lernfaro\*.tar.gz` and are unchanged.

## 4. Push

Command (non-destructive, fast-forward into an empty repository):

```bash
git push lernfaro product/phase-0.5-preserve-product-layer:refs/heads/product/phase-0.5-preserve-product-layer
git push lernfaro main:refs/heads/main
git push lernfaro --tags
```

No `--force`, no `--mirror`, no deletion, no default-branch overwrite exists to
perform (the repository was empty). `origin` and `upstream` were not modified.

### Result

Both refs were created non-destructively into the empty repository. No
`--force`, no `--mirror`, no tag push, no deletion.

| Ref | Command | Exit | Result |
| --- | --- | --- | --- |
| `refs/heads/product/phase-0.5-preserve-product-layer` | `git push lernfaro product/…:refs/heads/product/…` | 0 | `* [new branch]` |
| `refs/heads/main` | `git push lernfaro 2faf266ea:refs/heads/main` | 0 | `* [new branch]` (same commit, so `main` matches the product tip exactly) |
| tags | — | — | **not pushed**: the 93 local tags are upstream release tags plus a pre-C13 recovery tag; none is a Lernfaro release |

`main` is a mirror, not a second line of development: it only ever
fast-forwards to the product-branch tip, so it can never diverge.

The first attempt was rejected because the `gh` OAuth token lacked the
`workflow` scope (`refusing to allow an OAuth App to create or update workflow
’.github/workflows/desktop-notarization-diagnostics.yml’ without ‘workflow’
scope`). The owner approved the added scope through GitHub’s device flow; the
same command then succeeded unchanged. No history was rewritten to work around
the rejection, and no workflow file was altered.

## 5. Verification after the push

Read from the remote, not inferred from the push exit code:

```
git ls-remote lernfaro
2faf266ea5d87bf38bec23980c3e4aa483cfd51e	HEAD
2faf266ea5d87bf38bec23980c3e4aa483cfd51e	refs/heads/main
2faf266ea5d87bf38bec23980c3e4aa483cfd51e	refs/heads/product/phase-0.5-preserve-product-layer
```

| Check | Result |
| --- | --- |
| Repository | `hassanbht/Lernfaro`, `isPrivate: true`, `isEmpty: false` |
| Branch SHAs | `main` and the product branch both at `2faf266ea5d87bf38bec23980c3e4aa483cfd51e`, equal to the local HEAD at publication |
| Default branch | `main` (set explicitly after the push; GitHub had initially adopted the first branch pushed) |
| Tags on the remote | 0 (`git ls-remote --tags` empty) |
| README | server-side blob `f5c5f264709f8b53e1274144343d6152d03ae0f5` is byte-identical to the local `README.md` blob |
| Secrets | `GET /contents/.env` → 404; no database, key or credential file in the tree |
| Actions | repository Actions enabled, no release, no workflow run; at verification time GitHub had registered three of the seven workflows and they were already `disabled_manually` (see C18-R1, §7) |

This record is committed after the publication above, so the tip that follows
it is the record commit itself (`git log -1` on either branch); the SHAs in the
table are the reviewed publication point that was verified.

## 6. Future synchronization

```bash
# one-time, on a machine holding the credential
git remote set-url origin https://github.com/hassanbht/Lernfaro.git   # or keep 'lernfaro'
git push lernfaro HEAD:refs/heads/product/phase-0.5-preserve-product-layer
```

Rules that keep the three histories separate:

- `upstream` stays fetch-only; upstream releases never merge directly into the
  product branch.
- `origin`/`lernfaro` carry the Product history only.
- Historical integration/recovery refs (`product/lernfaro-consolidated-j3c`,
  `product-pre-c13-0f4e2629e`, local worktrees, bundles) are intentionally not
  rewritten or deleted.
- Never push a recovery database, a `.env`, a licence signing key or an evidence
  archive. The pre-push scan is the gate; rerun it before any public visibility
  change.

## 7. GitHub Actions inventory and disposition

All workflows under `.github/workflows/` are inherited from upstream DeepTutor
except `smarttutor-learning-journey.yml`, which is the product's own acceptance
gate. No workflow was added, deleted or edited in C18: the files stay in the
reviewed history, and irrelevant ones are switched off in repository settings
(see the disposition column) rather than removed from the Git graph.

### C18-R1 outcome

C18-R1 added the fail-closed guard described below to the two desktop files
and changed nothing else in the tree. Audited through the API at
`bdc8a9e7b`:

- `GET /actions/workflows` → `total_count: 3`: `tests.yml`,
  `smarttutor-learning-journey.yml`, `memory-evaluation.yml`, all three
  `disabled_manually` (owner-disabled before the audit; C18-R1 left them as
  found).
- `repository-hygiene.yml`, `modules.yml`, `desktop-release.yml` and
  `desktop-notarization-diagnostics.yml` are published but unregistered, so
  the API cannot disable them (`HTTP 404: workflow … not found`).
- `GET /releases` → `[]`; `gh run list --all` → empty. No job has run.

Fail-closed source change (both desktop files):

```yaml
# desktop-release.yml, jobs.build and
# desktop-notarization-diagnostics.yml, jobs.inspect
if: vars.LERNFARO_DESKTOP_PIPELINES == 'enabled'
```

The repository variable is unset, so every trigger — a published release, a
tag, a push to `dev` — skips the job; nothing is built, signed, notarized or
attached. Re-enabling is deliberate and reversible:

```bash
gh variable set LERNFARO_DESKTOP_PIPELINES --body enabled --repo hassanbht/Lernfaro
```

This is narrower than deleting the workflows (which needs a history rewrite) and
narrower than disabling repository Actions (which would also stop the tests).

Full audit: `docs-for-dev/LERNFARO_GITHUB_ACTIONS_AUDIT.md`.
`YAML validated with PyYAML: build/inspect both carry the guard; the two files
keep their existing `permissions` (`contents: write` and `contents: read`).

| Workflow | Trigger | Writes | Secrets | Deploys or publishes | Disposition |
| --- | --- | --- | --- | --- | --- |
| `tests.yml` | `push` (main/dev/preview, path-filtered), `pull_request`, nightly `schedule`, dispatch | `contents: read` | none | no — uploads test artifacts only | keep: the regression signal is product-relevant |
| `smarttutor-learning-journey.yml` | `workflow_dispatch`, `pull_request`, `push` to main/dev/preview (path-filtered) | `contents: read` | none | no — uploads sanitized acceptance results | keep: product acceptance gate |
| `repository-hygiene.yml` | `push`/`pull_request` to main/dev/preview | `contents: read` | none | no | keep |
| `modules.yml` | `pull_request` (path-filtered), dispatch | `contents: read` | none | no — builds wheels locally | keep (pull-request only) |
| `memory-evaluation.yml` | `push`/`pull_request` (path-filtered), dispatch | `contents: read` | none | no | keep |
| `desktop-release.yml` | `release: published`, `push` to `dev` (path-filtered), `pull_request`, dispatch | **`contents: write`** | `DESKTOP_RUNTIME_SIGNING_KEY`, Apple signing/notarization secrets | **yes** — attaches desktop installers to a GitHub Release when `PUBLISH` is true | disable: inherited desktop packaging; Lernfaro ships no desktop build |
| `desktop-notarization-diagnostics.yml` | `workflow_dispatch`, `push` to `dev` (path-filtered) | `contents: read` | `APPLE_ID`, `APPLE_TEAM_ID`, `APPLE_APP_PASSWORD` | no — uploads Apple notarization reports | disable: diagnostics for the upstream macOS builds only |

Why nothing fires unintentionally:

- Neither desktop workflow triggers on the product branch, on `main` pushes of
  non-`apps/desktop` paths, or on tags; `desktop-release.yml` also needs a
  published GitHub Release. C18 publishes no release and no tag.
- The only third-party action in the tree is `astral-sh/setup-uv@v6`, used by
  `desktop-release.yml`; the kept workflows use only first-party `actions/*`.
- `desktop-release.yml` is the single workflow holding `contents: write`; it is
  also the only one able to attach anything to a release.
- With repository Actions disabled or the two desktop workflows set to
  "Disabled", nothing in this repository can build, sign, notarize or publish an
  artifact.

Former owner step (superseded by the source guard above):

```bash
gh workflow disable "Desktop Release" --repo hassanbht/Lernfaro
gh workflow disable "Desktop Notarization Diagnostics" --repo hassanbht/Lernfaro
```

C18 planned this API step, but at that time GitHub's Actions registry for the
new repository answered `total_count: 0`, and `gh workflow disable` refuses an
unregistered workflow (`HTTP 404: workflow … not found on the default branch`).
C18-R1 replaced it with the source-controlled guard, which works whether or not
GitHub ever registers the files.

Note for the next push: GitHub refuses an OAuth/`gh` credential without the
`workflow` scope to create or update any file under `.github/workflows/`, which
is why this history cannot be transmitted with the current token scopes even
though the workflow files themselves are unchanged by this phase.
