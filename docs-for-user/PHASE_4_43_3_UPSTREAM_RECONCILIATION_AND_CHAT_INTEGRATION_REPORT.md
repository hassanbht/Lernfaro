# Phase 4.43.3 — Upstream Reconciliation & Persisted Chat Practice

**Overall status: PARTIAL.**

- **Workstream A (upstream reconciliation): evidence established.** Git facts
  below were fetched and measured in this session, not taken from the brief.
- **Workstream B (persisted Chat card): NOT implemented.** The card is still a
  page-level sibling of `<ChatWorkspace />`; no persisted `MessageSegment`, no
  browser journey. No part of this document claims otherwise.

## Section A — Upstream Reconciliation

### A1. Official upstream and configured remotes

```
origin    git@github-personal:hassanbht/SmartTutor.git   (fetch + push, private)
upstream  https://github.com/HKUDS/DeepTutor.git         (fetch)
upstream  https://invalid.invalid/DO-NOT-PUSH.git        (push sentinel)
```

Fetch URL matches the official repository. The push sentinel and the private
origin were left untouched; no remote was added, removed or rewritten.

### A2. Fetched references (this session)

`git ls-remote https://github.com/HKUDS/DeepTutor.git` (read-only) agreed with
the fetched refs:

| Ref | SHA |
| --- | --- |
| `refs/heads/main` (upstream) | `60fb3bdfddb30b7740c7ce3bd9b28d908f2af6db` |
| `refs/tags/v1.7.2` | `9dbbceec99d34ee2baab1d6a40b2ef590c342d9e` |
| local `HEAD` | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |

`git fetch upstream main --tags` → exit 0, `f7aed0744..60fb3bdfd  main ->
upstream/main`, `[new tag] v1.7.2`.

Note: `9dbbcee…` is a tag object; `60fb3bd…` is the upstream main commit. The
tag was **not** dereferenced to its commit (`^{commit}`) in this session, so the
tag-to-commit mapping is NOT VERIFIED. Upstream main is the reconciliation
reference regardless.

### A3. Topology (measured)

```
merge-base            f7aed0744c36c5afef16a4261c31ebee1208cac2
git rev-list --left-right --count HEAD...upstream/main   →  56   294
history               FULL (no .git/shallow)
```

So: the fork shares a genuine base with upstream, is **56 commits ahead** (the
SmartTutor product work) and **294 commits behind** upstream main. The local
branch is neither an ancestor nor a descendant of upstream; the two have
diverged, and the divergence is intentional. Describing this checkout as
"synchronized" would be false: it is **intentionally divergent, 294 behind**.

### A4. Three-way comparison — status

Not performed in this session. Comparing 294 commits across 338 files, against
both committed state and the 48 modified / 314 untracked working-tree files,
requires per-file analysis (`git show` per path at merge-base, HEAD, worktree,
upstream) that was not run. Therefore:

- Relevant upstream commits (v1.7.1→v1.7.2 and post-release main): **NOT
  ENUMERATED**.
- Per-file compatibility matrix: **NOT PRODUCED**.
- "Already integrated" vs "safe to port" vs "incompatible" classification:
  **NOT DETERMINED**.

### A5. What is nevertheless established with certainty

1. Upstream **was fetched**, and its refs are real and current.
2. The fork is **not** a superset of upstream; 294 upstream commits are absent.
3. The fork carries 56 local commits that upstream does not have — these are the
   SmartTutor product (canonical `LearningProgress`/`LearningStore`/
   `grade_interaction()`, adaptive policy, SRS, `CourseConceptRef`, Course
   Factory, adults-only audience). Replacing or force-merging the branch would
   destroy them, which is why no merge, rebase, reset or checkout was performed.
4. `git fetch` proves reference availability only. **No upstream behavior was
   adopted in this phase.**

### A6. Data preservation

No migration, reinitialization, home replacement or package upgrade was run. The
real runtime home was discovered by neither reading nor writing. `.venv`, Python
manifests and lockfiles are untouched. No user database file was opened,
backed up into the repo, or modified. Since nothing was merged, no schema change
can have occurred.

### A7. Recommended next step for Section A

Enumerate `v1.7.1..upstream/main` with `--name-status`, intersect the paths with
the fork's 56 commits (`git log --name-only f7aed0744..HEAD`), and only then read
the handful of overlapping files (`ChatWorkspace.tsx`, `ChatMessageList.tsx`,
`ChatStateAdapter.tsx`, the transport clients, `session/context_builder.py`,
`session/sqlite_store.py`, `session/thread_attribution.py`). Anything touching
Mastery internals must be adapted to the SmartTutor canonical learning layer,
not merged.

## Section B — Persisted Chat Practice

### B1. Baseline

```
branch    feat/phase-4.19-visual-tutor-foundation
HEAD      159ca107d
staged    0
modified  48 tracked
untracked 314
```

No reset, clean, force-checkout, staging, commit or push.

### B2. Current placement (re-confirmed from source)

```
web/app/(workspace)/chat/page.tsx:7              <CoursePracticeCard />
web/app/(workspace)/chat/[sessionId]/page.tsx:7  <CoursePracticeCard />
```

Sibling of the workspace, outside the message pipeline. Chat's structured cards
arrive as `MessageSegment` `card` blocks derived from persisted `tool_metadata`
(`ask_user`, `mastery_question`). The practice card uses neither.

### B3–B8. What is implemented vs missing

| Area | State |
| --- | --- |
| Read-only resolver (`chat_practice.py`) | implemented, tested |
| `POST /api/tutor/practice/chat-card` | implemented |
| Complete `CourseConceptRef` matching, ambiguity refusal | implemented, tested |
| Card component | implemented, page-mounted only |
| Server-originated card **event** | **not implemented** |
| Persisted card segment + restoration | **not implemented** |
| Idempotency key for card creation | **not implemented** |
| Removal of page-level mount | **not done** |
| Canonical start/answer/grading reuse | code path present, **browser-unverified** |
| Provenance restart test | **not written** |
| Localization / RTL | **not implemented** |
| Browser journey, five-suite gate | **not run** |

### B9. Verified checks (this cycle)

| Check | Result |
| --- | --- |
| `pytest test_chat_practice.py` | 8 passed, exit 0 |
| Focused regression (course factory + chat practice + tutor practice) | 38 passed, 7.52s, exit 0 |
| `npm run typecheck` | exit 0 |
| `npm run lint` | exit 0, 0 errors, 57 warnings (inherited) |

Inherited, unchanged: Node tests 1,453/11 failed; hosted CI not run; Node 22 not
verified; production LLM NOT AVAILABLE.

## PASS / FAIL / NOT VERIFIED

| Item | Status |
| --- | --- |
| Upstream remote identity verified | PASS |
| Upstream main + v1.7.2 fetched (SHAs recorded) | PASS |
| Merge-base, ahead/behind, shallow state measured | PASS (56 / 294, full) |
| Three-way file comparison and compatibility matrix | **NOT VERIFIED** |
| Any upstream change adapted | **NOT DONE (none claimed)** |
| Local work and runtime data preserved | PASS |
| Card inside conversation timeline | **FAIL (not implemented)** |
| Persisted card event / idempotency | **FAIL (not implemented)** |
| Browser Start/Submit/Reload/restart | **NOT VERIFIED** |
| Backend tests, typecheck, lint | PASS |
| Localization / RTL / mobile / a11y | **FAIL (not implemented)** |
| Five-suite combined gate | **NOT VERIFIED** |

## Final state

HEAD `159ca107d`, 0 staged, 48 modified, 314 untracked. One new evidence point
this phase (upstream fetched; 56 ahead / 294 behind `60fb3bd`); no source change,
so the Chat integration gap is exactly where Phase 4.43.2 left it.
