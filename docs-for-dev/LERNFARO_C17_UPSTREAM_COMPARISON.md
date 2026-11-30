# Phase 1J.3-C17 — Upstream comparison and selective adoption

The question was not "what is newest" but "what in the newest upstream release
actually affects the Lernfaro product, and is it safe to take". Version numbers
are treated as claims to verify, not as facts: every conclusion below comes from
`git merge-base`, resolved tag SHAs and path-scoped diffs.

## 1. Verified release metadata (checked live at execution time)

| Item | Value |
| --- | --- |
| Repository | `https://github.com/HKUDS/DeepTutor` (fetch only) |
| Default branch | `main` |
| `upstream/main` HEAD | `122cd9846e692fe8e5637815a626e906d4f7dc9c` |
| **Latest stable release** | **`v1.7.4`** — published `2026-11-20T09:35:43Z`, `prerelease=false`, `draft=false` |
| `v1.7.4` tag commit | `341af371bf8143b2da3569084edf8e6cb46d7404` ("release: v1.7.4 desktop signing security update", committed `2026-11-20T17:35:12+08:00`) |
| Commits after the tag on `main` | **6**, all `.github` CI labeler work ("mirror requested reviewers into assignees", "enforce PR ownership and reviewer routing", "add restrained top-2 PR module auto-labeler") — no runtime code |
| `v1.7.3` | `4c1e000d8563c5ac3b231baaaf149dc4dc4d2406`, published 2026-11-15, `prerelease=false` |
| `v1.7.2` | `60fb3bdfddb30b7740c7ce3bd9b28d908f2af6db`, published 2026-11-06, `prerelease=false` |
| Prereleases | none offered in the releases feed |
| Security notice | v1.7.4 release notes: desktop release credentials were exposed in GitHub Actions artifacts on 20 November; those artifacts were removed and the **desktop runtime signing key was rotated** |
| Migration notes | v1.7.2/v1.7.3/v1.7.4 notes state existing runtime data stays in place; no manual migration is required |

`v1.7.4` is an ancestor of `upstream/main` (`merge-base --is-ancestor` = yes), so
there is no divergence between "newest tag" and "newest main" other than CI
commits.

## 2. Download location and verification

| Item | Value |
| --- | --- |
| Reference clone | `D:\AI\upstream-reference\deeptutor` (new, dedicated, reference-only) |
| Identity check | `git remote get-url origin` → `https://github.com/HKUDS/DeepTutor.git` |
| Checked-out commit | `341af371bf8143b2da3569084edf8e6cb46d7404` (depth-1 at `v1.7.4`) |
| Product checkout | untouched by the download; `upstream` remote remains fetch-only with push URL `https://invalid.invalid/DO-NOT-PUSH.git` |
| Historical upstream clone | not reused, not overwritten |
| Desktop installers | **not** downloaded — this product ships as a browser/self-hosted app and does not use the desktop packaging path |
| Upstream Docker image | **not** deployed |

No upstream install script or unreviewed code was executed; the release was
inspected as source only.

## 3. Exact ancestry — what the product actually contains

| Item | Value |
| --- | --- |
| Recorded baseline (`docs-for-user/upstream-baseline.json`) | `f7aed0744c36c5afef16a4261c31ebee1208cac2` = **tag `v1.7.1`** |
| `git merge-base HEAD upstream/main` | **`f7aed0744c36c5afef16a4261c31ebee1208cac2`** — equals the recorded baseline, so the product's lineage is exactly v1.7.1 plus product commits |
| Product commits on top | 95 |
| Upstream commits `v1.7.1..v1.7.4` | **609** |
| Upstream commits `v1.7.1..upstream/main` | 615 |

So the product is **609 upstream commits behind the latest stable release**. The
product does *not* contain v1.7.2, v1.7.3 or v1.7.4 — and, importantly, the 609
commits are not a homogeneous "version upgrade": they are mostly feature work
that the product never opted into.

### Shape of the delta (`v1.7.1..v1.7.4`, files changed by top directory)

| Path | Files | Reading |
| --- | --- | --- |
| `deeptutor/services` | 139 | providers, parsing, RAG, storage, MCP |
| `tests/services` | 121 | their tests |
| `web/tests` | 83 | their frontend tests |
| `web/components` · `web/features` · `web/lib` | 54 · 22 · 26 | UI surface |
| `deeptutor/agents` · `deeptutor/learning` · `deeptutor/api` | 23 · 17 · 15 | agent loop, learning, routes |
| `apps/desktop` | 10 | desktop shell |
| `deeptutor/book` · `deeptutor/capabilities` · `deeptutor/runtime` | 14 · 10 · 11 | authoring, capabilities, runtime |

## 4. Feature-impact matrix

Classification is about **this product**, not about upstream importance.

| Upstream change | Paths | Class | Decision |
| --- | --- | --- | --- |
| `d697b5af7` rotate the desktop runtime trust key, protect release credentials (v1.7.4 body) | `apps/desktop/*`, `.github/workflows/desktop-*`, `assets/releases/ver1-7-4.md`, `__version__` | UNRELATED_UPSTREAM_FEATURE | **Excluded.** The exposed material was a *desktop release signing* credential consumed only by `apps/desktop` bundles. Lernfaro is deployed as a browser/self-hosted app; it builds no desktop bundle, so no Lernfaro artifact verifies anything with the retired key. The underlying leak (CI artifacts) is not a runtime path in this product. |
| `9d8742e99` sanitize raw agentic chat replay messages | `deeptutor/runtime/agentic/client.py`, `provider_core/openai_compat_provider.py` | **SECURITY_RELEVANT** (privacy) | **ADOPTED.** Raw SDK clients built for the agent loop bypass the services provider's request builder, so internal replay keys (`_provider_response_state`, `_responses_output_items`) could cross the wire to a third-party endpoint. Verified present in the product at v1.7.1. |
| `92a26ae3c` isolate attachment writes (storage hunk) | `deeptutor/services/storage/attachment_store.py` | **SECURITY_RELEVANT** (integrity under concurrency) | **ADOPTED.** A fixed `.tmp` staging name let two concurrent uploads of one target replace or delete each other's staging file, which can persist a truncated attachment. Verified present. |
| `1e86d251b` reserve `_working_brief` | `deeptutor/runtime/agentic/tool_dispatch.py` | SECURITY_RELEVANT *upstream* | **NOT APPLICABLE.** The product has no `RESERVED_ARGUMENT_NAMES` list: it strips **every** name starting with `_` (`tool_dispatch.py:210`). The product is already at least as strict; the upstream bug came from the later refactor. |
| `3a533c6c5` allow chat learners to record/play voice | `deeptutor/api/routers/auth.py` | REQUIRED_COMPATIBILITY | **NOT APPLICABLE.** Verified live: a learner `POST /api/voice/tts` and `/api/voice/stt` reach the handler (422 field validation, not 403). The product's learner surface map already admits voice. |
| `0902053a1` do not hold the workspace lease across a progress stream | `deeptutor/api/routers/auth.py` | BENEFICIAL (availability) | **Deferred.** It relaxes a lease for one GET stream; the product's `auth.py` has diverged substantially (`_learning_surface_for_path` is at a different position), so it is a careful merge, not a cherry-pick. No observed failure in C17. |
| `83464cdf8` give executed code its home/temp folders on Windows | `deeptutor/services/sandbox/backends.py` | BENEFICIAL (Windows) | **Deferred.** Affects the `exec` tool only; no sidestep of a product invariant. Belongs with the Windows-consistency batch. |
| MCP OAuth refresh cluster (`0bbbe2477`, `5b328be25`, `585d7656c`, `03821f364`, `49d727f32`, `b46d9b576`) | `deeptutor/services/mcp/oauth.py`, web MCP UI | BENEFICIAL (token lifetime) | **Deferred.** Lernfaro does not use MCP OAuth in its release path; adopting 134 lines of OAuth state handling without a live MCP server to test against would be unverified change. |
| CodeBuddy auth race/await bounds (`c8bea81cb`, `e6046629e`) | `deeptutor/services/codebuddy_*` | UNRELATED_UPSTREAM_FEATURE | Excluded (provider the product does not qualify). |
| Workspace probe path-length/delete-guard (`92a26ae3c`, `workspace/service.py`) | `deeptutor/services/workspace/service.py` | BENEFICIAL (Windows robustness) | **Deferred** — no failure observed; a long-path message is a usability improvement, not a fix for broken behaviour here. |
| v1.7.2/v1.7.3 feature work (read-aloud, book editing, annotation zoom, learning records, agent connections, desktop downloads) | `web/*`, `deeptutor/book`, `deeptutor/services/*` | UNRELATED_UPSTREAM_FEATURE / HIGH_RISK_CONFLICT | **Excluded from C17.** This is a feature migration touching the product's most customized surfaces (routers, locales, RTL, capability table). It needs its own phase with conflict resolution and product-invariant re-proving. |

## 5. What was actually adopted

Three files, two of them upstream fixes and one product-specific hardening found
while verifying the first.

1. `deeptutor/runtime/agentic/client.py` — `_sanitize_chat_client()` wraps the two
   raw SDK clients (Azure and OpenAI) so `messages` are projected through the
   provider's existing `_sanitize_messages()` before dispatch. Defensive: if a
   client has no `chat.completions.create` chain (test doubles, unusual SDK
   shapes) it is returned untouched, so construction semantics never change.
   *Product adaptation:* upstream returned `AsyncOpenAI(**kwargs)` blindly; the
   product's own tests stub the SDK, so the guard is required for the same fix to
   land without breaking client construction contracts.
2. `deeptutor/services/llm/provider_core/openai_compat_provider.py` — the
   projection became a `@classmethod` (one internal `self.` → `cls.`), which is
   what lets the raw SDK path reuse it instead of duplicating the rule. Byte-for-byte
   the same transformation upstream made.
3. `deeptutor/services/storage/attachment_store.py` — unique staging file per
   write via `tempfile.NamedTemporaryFile(dir=…, delete=False)`, plus a bounded
   retry around `os.replace`. *Product adaptation:* on Windows two simultaneous
   renames onto the same destination fail with `WinError 5`; `os.replace` is not
   a wait-and-swap operation. The retry exists because the product runs on
   Windows; without it the upstream fix alone still surfaces a failed upload
   under the exact concurrency it was meant to make safe. This was found by a
   failing test, not assumed.

Tests added with the patches (both would fail on the pre-patch code):

- `tests/services/storage/test_attachment_store_atomic_writes.py` — 24 concurrent
  writes to one target all succeed and leave one intact payload and no staging
  residue; distinct targets stay isolated.
- `tests/core/test_agentic_chat_wire_messages.py` — private replay keys are not
  sent, `reasoning_content` is replayed, the caller's history is not mutated, tool
  ids stay aligned, non-message requests pass through, and the projection is
  usable without a provider instance.

**Verified no product customization was removed:** the patches touch no product
seam (no `_mount_product_routes`, no audience/egress/mastery/prompt guard, no
locale catalog, no `auth.py`). Tracked diff is exactly 3 source files + 2 test
files.

## 6. Explicitly excluded, and why that is not neglect

- The **v1.7.4 security body does not apply here**. It is a desktop trust-key
  rotation. Lernfaro's runtime path never verifies a desktop bundle. Adopting it
  would mean importing desktop packaging the product does not ship.
- The **six CI commits after v1.7.4** are labeler automation, irrelevant to runtime.
- The **609-commit feature delta** is not a security patch. Merging it inside an
  acceptance phase would be exactly the blind merge the phase forbids: it touches
  the routers, RTL classes, locale catalogs and capability table that the product
  maintains by hand.

## 7. Scoped follow-up (not done here)

A dedicated `integration/upstream-v1.7.4` phase, following
`docs-for-user/UPSTREAM_SYNC.md`:

1. Merge `upstream/v1.7.4` with `--no-ff` in a disposable worktree.
2. Resolve the known seams: locale catalogs as JSON by key, RTL logical classes,
   `_mount_product_routes()` ordering, `native_page_texts`, `_safe_detail`.
3. Re-prove the invariants (adults-only, production preflight, egress allowlist,
   per-account isolation, mastery authority, `adult-tutor-v1`).
4. Re-run this phase's gateway journey and browser sweep unchanged — they are
   product-owned and do not depend on upstream version numbers.
