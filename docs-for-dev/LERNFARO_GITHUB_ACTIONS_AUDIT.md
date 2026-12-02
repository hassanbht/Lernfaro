# Lernfaro — GitHub Actions audit

Audited on the published repository `hassanbht/Lernfaro` at
`bdc8a9e7b73f65214f4c206dd434a4a5af26780c`, through the GitHub REST API
(`GET /repos/hassanbht/Lernfaro/actions/workflows`, `/actions/permissions`,
`/releases`, `gh run list`). No run has executed yet.

## 1. Repository Actions settings

| Setting | Value |
| --- | --- |
| Actions enabled | yes |
| Allowed actions | all actions |
| SHA pinning required | no |
| Registered workflows | 3 at audit time (see §2) |
| Workflow runs | none |
| Releases | none |

Actions is left enabled on purpose: the test workflows below must stay able to
run. Nothing is disabled at repository level.

## 2. Registered workflows (API state)

| Workflow | Trigger | Permissions | State |
| --- | --- | --- | --- |
| `tests.yml` | manual, nightly `17 3 * * *`, push/PR on main/dev/preview for code, test, requirements, web paths | `contents: read` | `disabled_manually` |
| `smarttutor-learning-journey.yml` | manual, push/PR on main/dev/preview for code, web, test paths | `contents: read` | `disabled_manually` |
| `memory-evaluation.yml` | manual, path-filtered push/PR for the memory evaluator | `contents: read` | `disabled_manually` |

All three are read-only and none can publish anything. They were disabled by the
owner while the repository was being established; re-enable the ones you actually
want with:

```bash
gh workflow enable tests.yml --repo hassanbht/Lernfaro
gh workflow enable smarttutor-learning-journey.yml --repo hassanbht/Lernfaro
gh workflow enable memory-evaluation.yml --repo hassanbht/Lernfaro
```

## 3. Registration state

At audit time GitHub had registered only the three workflows above, so the API
could not touch the rest (`gh workflow disable` answers `HTTP 404: workflow …
not found on the default branch` for an unregistered file). Registration happens
lazily, on the triggers GitHub sees.

After the C18-R1 push to `main`, GitHub registered the remaining files it could
see, and the final state is:

| Workflow | State | Why |
| --- | --- |
| `desktop-release.yml` | `disabled_manually` **and** guarded in source | registered after the push; disabled through the API as soon as it appeared |
| `desktop-notarization-diagnostics.yml` | `disabled_manually` **and** guarded in source | same |
| `repository-hygiene.yml` | `active` | read-only, ran successfully on the C18-R1 push |
| `modules.yml` | not registered | its only automatic trigger is `pull_request`; it registers with the first matching pull request |
| `tests.yml`, `smarttutor-learning-journey.yml`, `memory-evaluation.yml` | `disabled_manually` | owner choice; enable when wanted |

The desktop pair carries both protections on purpose: the API disable is the
GitHub-side switch, and the source guard survives workflow re-enabling, a fork,
or a re-created repository. Neither is sufficient alone to make the pair
"safe by default" if someone re-enables them without thinking.

## 4. Desktop pipelines: fail-closed in source

`desktop-release.yml` is the only workflow in the repository with
`contents: write`. It builds MacOS and Windows downloads and attaches them to a
GitHub Release on `release: published`, and it also runs on a push to `dev`.

It and `desktop-notarization-diagnostics.yml` now carry a job-level guard:

```yaml
if: vars.LERNFARO_DESKTOP_PIPELINES == 'enabled'
```

The repository variable does not exist, so every trigger — a published release, a
tag, or a push to `dev` — skips the job. Nothing is built, signed, attached or
queried. Verified from the remote after the push: the published
`desktop-release.yml` contains the guard, PyYAML parses both files, and
`jobs.build`/`jobs.inspect` carry the condition while the workflows keep their
original `contents: write` / `contents: read` permissions.

Both workflows are additionally `disabled_manually` through the API. The files
and their history are preserved, and re-enabling is a single deliberate command:

```bash
gh variable set LERNFARO_DESKTOP_PIPELINES --body enabled --repo hassanbht/Lernfaro
```

Remove it again to return to the fail-closed default:

```bash
gh variable delete LERNFARO_DESKTOP_PIPELINES --repo hassanbht/Lernfaro
```

This is preferred over deleting the workflows (which would need history rewriting)
and over repository-wide disablement (which would also stop the tests).

## 5. The remaining five workflows

| Workflow | Secrets | Runners | Network | Writes | Still assumes a DeepTutor desktop app? | Can it validate Lernfaro? |
| --- | --- | --- | --- | --- | --- | --- |
| `tests.yml` | none (synthetic model catalog fixture) | ubuntu-24.04, macos-latest, windows-latest, Redis service container | pip, npm, Playwright browsers | none | only in the `desktop` job, which runs the Electron shell's own `npm test` | yes, it is the main product gate |
| `smarttutor-learning-journey.yml` | none (deterministic fixtures, isolated homes) | ubuntu-24.04 | pip, npm, Playwright | none | no | yes, the learning-path acceptance gate |
| `repository-hygiene.yml` | none | ubuntu-latest | none | none | no | yes, tracked generated-file check |
| `modules.yml` | none | ubuntu-latest | pip | none | no | partly: wheel build/install for modules, no product runtime |
| `memory-evaluation.yml` | none (offline evaluation) | ubuntu-latest, windows-latest | pip | none | no | partly: memory evaluator only |

Proven configuration issues: none found in the five. `tests.yml` deliberately
sets `DEEPTUTOR_TEST_ROOT` and `DEEPTUTOR_HOME` to `${{ runner.temp }}` for
every job, and the memory evaluation workflow does the same, so neither touches
the checkout's real `data/` tree. `smarttutor-learning-journey.yml` documents
that it needs no AI, embedding or external-service credential.

Not proven: that any of them passes. None has run yet, and the three registered
workflows are currently disabled. They are *plausible* gates, not *operational*
ones.

## 6. Recommended minimal Lernfaro CI

1. `repository-hygiene.yml` — seconds, no dependencies, catches stray generated
   files. Enable first.
2. `tests.yml` — the real gate. It is heavy (six jobs, four Python versions, a
   Playwright suite, Redis), so keep it on pull requests to `main` and nightly,
   not on every push to the Product branch.
3. `smarttutor-learning-journey.yml` — enable once its live suites have been run
   locally at least once; it is the acceptance gate, not a quick check.
4. Leave `modules.yml` and `memory-evaluation.yml` for changes that actually touch
   modules or the memory evaluator; their path filters already do that.
5. Keep the desktop pipelines disabled until desktop downloads are a product goal.

## 7. Workload caution

`tests.yml` is the expensive one: its matrix expands to roughly twenty jobs per
run (four Python versions × several jobs, plus Windows/macOS), each installing
the full requirements set. On a private repository those minutes are billed. Run
it on pull requests and nightly rather than on every product-branch push.
