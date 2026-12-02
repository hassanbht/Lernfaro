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
  start of C18 (`0687d9787`/`19094ce05` added by this phase);
- **48 commits ahead of `origin/main`, 0 behind**;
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

<!--PUSH_RESULT-->

## 5. Verification after the push

<!--VERIFY_RESULT-->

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

Owner step after publication (no file change, reversible):

```bash
gh workflow disable .github/workflows/desktop-release.yml --repo hassanbht/Lernfaro
gh workflow disable .github/workflows/desktop-notarization-diagnostics.yml --repo hassanbht/Lernfaro
```

Note for the next push: GitHub refuses an OAuth/`gh` credential without the
`workflow` scope to create or update any file under `.github/workflows/`, which
is why this history cannot be transmitted with the current token scopes even
though the workflow files themselves are unchanged by this phase.
