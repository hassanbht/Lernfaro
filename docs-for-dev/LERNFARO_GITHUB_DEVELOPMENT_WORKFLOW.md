# Lernfaro — GitHub Development Workflow

Canonical remote: `https://github.com/hassanbht/Lernfaro` (PRIVATE).
Historical remote: `https://github.com/hassanbht/SmartTutor` (PRIVATE, read-only).
Upstream: `https://github.com/HKUDS/DeepTutor` (fetch-only).

This document is the operating manual for the published Product repository.
It describes the remotes as they are configured on the owner's machine
(`D:\Project\DeepTutor-Product`) and the branch policy that keeps every future
push unambiguous.

## 1. Remotes

| Remote | Fetch URL | Push URL | Purpose |
| --- | --- | --- | --- |
| `origin` | `https://github.com/hassanbht/Lernfaro.git` | same | The canonical Product remote. Everything new is pushed here. |
| `smarttutor` | `https://github.com/hassanbht/SmartTutor.git` | `https://invalid.invalid/DO-NOT-PUSH.git` | Historical SmartTutor repository. Fetch-only: a stray `git push smarttutor` fails before contacting GitHub. |
| `upstream` | `https://github.com/HKUDS/DeepTutor.git` | `https://invalid.invalid/DO-NOT-PUSH.git` | Official DeepTutor source. Fetch-only. |
| `lernfaro-src` | `D:/Project/DeepTutor-Upstream` | same | Local clone of the official upstream for diffing and merges. |

The historical SmartTutor fetch URL is `https` on purpose: the old SSH alias
(`git@github-personal:hassanbht/SmartTutor.git`) no longer resolves on the
owner's machine, so https keeps the history readable without any push ability.

Verify at any time with:

```bash
git remote -v
```

The expected first two lines:

```text
origin      https://github.com/hassanbht/Lernfaro.git (fetch)
origin      https://github.com/hassanbht/Lernfaro.git (push)
```

## 2. Branch model

| Branch | Role | Rule |
| --- | --- | --- |
| `product/phase-0.5-preserve-product-layer` | Development branch. All Product commits land here first. | Never force-push. |
| `main` | Accepted Product snapshot. | Only fast-forwarded to the reviewed Product tip; never merged from elsewhere, never forced. |
| `history/smarttutor-main` | The old SmartTutor `main` (`4287b8c83`) preserved as a reference. | Frozen. Do not commit to it. |

`main` is a mirror of an accepted Product commit, not a second line of
development. GitHub's default branch is `main`, so cloning the repository shows
the accepted snapshot; the Product branch carries the moving history.

Both `main` and the Product branch currently point at the same published commit
(`bdc8a9e7b73f65214f4c206dd434a4a5af26780c`), and `main` tracks
`origin/main` locally.

## 3. Daily development

```bash
git switch product/phase-0.5-preserve-product-layer
git pull --ff-only            # origin = Lernfaro
# ... edit, run tests, commit ...
git push origin HEAD           # pushes the Product branch only
```

Never push with `--force`, `--mirror`, `--all` or `--tags`. No local tags are
published: the 93 tags in the checkout are upstream release tags (plus one
pre-C13 recovery tag) and belong to HKUDS/DeepTutor, not to Lernfaro.

## 4. Publishing an accepted change

Only after the change is reviewed and its checks pass:

```bash
git switch product/phase-0.5-preserve-product-layer
git push origin HEAD                       # publish the reviewed commit
git push origin HEAD:refs/heads/main        # fast-forward main to it
```

The second command is a fast-forward because `main` is always an ancestor of the
Product tip. If Git ever refuses it as non-fast-forward, stop: that means `main`
diverged (a direct commit was made to it) and the divergence must be reviewed,
not forced over.

## 5. Releases and tags

```bash
# Inspect before publishing anything
git tag --list 'v*' | head
git log -1 --oneline <tag>

# A reviewed Lernfaro release tag, pushed explicitly by name
git push origin refs/tags/<tag>
```

Never run `git push --tags`, `git push --follow-tags` or `git push --mirror`.

## 6. Recovery from local Git mistakes

All of these are local and reversible; none rewrites published history.

| Situation | Safe recovery |
| --- | --- |
| Wrong branch checked out, uncommitted edits | `git stash`, `git switch <branch>`, `git stash pop` |
| Commit on the wrong branch | `git switch <branch>`, `git cherry-pick <commit>`, then `git switch -` and `git reset --hard HEAD~1` **only if that commit was never pushed** |
| Local branch pointer moved by mistake | `git reflog` shows the old commit; `git branch -f <branch> <old-commit>` |
| Local `main` accidentally changed | `git branch -f main origin/main` (it must be a fast-forward; check with `git merge-base --is-ancestor`) |
| Remote URL broken | `git remote -v`, then `git remote set-url origin https://github.com/hassanbht/Lernfaro.git` |
| Need an offline copy | `git bundle create <path>.bundle --all`, verified with `git bundle verify <path>.bundle` |

The recovery point produced with C18 is
`D:\AI\backups\lernfaro\lernfaro-product-c18.bundle` (verified: "The bundle
records a complete history"). It is rebuilt whenever the tip moves.

## 7. Upstream synchronization

`upstream` is fetch-only and its push URL points at an invalid host, so no
command can publish to HKUDS/DeepTutor by accident. Follow
`docs-for-user/UPSTREAM_SYNC.md` and the `deeptutor-upstream-maintainer` skill;
the short version:

```bash
git fetch upstream
git fetch lernfaro-src
git log --oneline upstream/main..origin/main   # what is product-only
```

Merge upstream into the Product branch only in a dedicated, reviewed change, run
the product test gates on the result, and never push upstream.

## 8. Safety checks before any push

```bash
git status --porcelain          # no tracked changes left behind
git log --oneline origin/main..HEAD   # exactly the commits to publish
git diff --stat origin/main..HEAD -- . ':!.github/workflows'
```

If a secret is ever found in the commits to publish, stop: rotating the secret
and rewriting history is a separate, reviewed decision — never push the secret
first and "fix it later".
