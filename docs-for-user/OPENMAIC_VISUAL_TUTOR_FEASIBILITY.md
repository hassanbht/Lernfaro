# OpenMAIC and visual-tutor feasibility (Phase 4.16.5)

**Nothing was integrated, installed, or called.** No OpenMAIC code was added to this
repository, no `@openmaic/*` package was installed, no model/ASR/TTS/avatar provider
was contacted, and no key was read. This is an architecture and feasibility record.

## 1. Exact versions reviewed

| Artifact | Value |
|---|---|
| Repository | <https://github.com/THU-MAIC/OpenMAIC> ("Open Multi-Agent Interactive Classroom") |
| Latest release | `v1.3.0`, published 2026-10-29, tag target `c0f296aa36096ec3d1e1e2b94a7a48e20075e0a1` |
| `main` tip at review | `fe2cf7dade345f4eaaf9afb1771e6734e17edaab` (2026-10-30) |
| In-repo version | `1.3.0`, `private: true`, `engines.node >= 22.19.0`, `packageManager pnpm@10.28.0` |
| Stack | Next.js 16.3.3, React 19.2.3, TypeScript, Tailwind v4, Zustand, ProseMirror, Vercel AI SDK, PostgreSQL |
| Skill | `skills/openmaic/SKILL.md` + `skills/openmaic/references/*.md` at the same commit |
| npm packages (live `latest`) | `@openmaic/dsl` 0.12.0 · `renderer` 0.2.0 · `editor` 0.0.12 · `generation` 0.3.28 · `storage` 0.39.1 · `importer` 0.3.1 · `geometry` ^0.1.0 |

The Skill's own SDK reference is **stale** (`dsl` 0.8.0, `renderer` 0.1.0,
`storage` 0.2.5 …). Treat the npm registry as truth for pins; treat the Skill the same
way — a point-in-time document.

## 2. What the Skill is, and what it is not

`skills/openmaic/SKILL.md` is a **thin router plus confirmation rulebook** for an agent.
It is not the classroom runtime. It chooses between three modes and delegates every
procedure to `references/*.md`:

1. **Live Demo** — the hosted instance `https://open.maic.chat`, authorised by an
   `sk-` access code sent as `Authorization: Bearer`, quota 10 generations/day.
2. **Run locally** — clone, configure provider keys in `openmaic.yml` + `.env.local`,
   start, verify `GET /api/health`.
3. **Extend / 二次开发** — `references/extend.md`, `extend-cookbook.md`, `extend-sdk.md`.

Its hard rules are worth adopting as policy regardless of integration: one phase at a
time; explicit confirmation before state-changing actions; **never ask a user to paste
API keys into chat**; generation uses the server's own configuration and accepts **no
request-time provider/model overrides**; do not poll aggressively; a `404` on a poll is
terminal (owner mismatch) rather than something to retry.

Operational facts it documents, which already answer several integration questions:

- `POST /api/generate-classroom` accepts exactly `requirement` (string) and
  `materialIds` (≤5). `pdfContent` is rejected.
- Materials are uploaded as a **raw body** with `X-Material-Filename`, then extracted
  asynchronously (`extracting → ready|failed`); the server never fetches a caller URL.
- Jobs: `queued → initializing → researching → generating_outlines → generating_scenes →
  generating_media → completed|failed`, polled roughly every 60 s; two concurrent runs
  per owner by default.
- Self-hosted access uses a cookie (`POST /api/access-code/verify`), not a bearer token;
  anonymous owners get one library per browser cookie, and a classroom generated under
  an anonymous cookie opens **read-only** elsewhere.

## 3. Licensing

- The repository `LICENSE` is **MIT** (`Copyright (c) 2026 THU-MAIC`), and each
  `@openmaic/*` package declares MIT.
- The project states it was **"relicensed to MIT"** at v0.3.0; the earlier licence is
  not stated anywhere we could read.
- **Unresolved third-party question:** `@openmaic/renderer` is described as a renderer
  for **PPTist**-style slide JSON, and the monorepo carries forked `pptxgenjs` and
  `mathml2omml`. Upstream PPTist is AGPL-3.0. No `THIRD_PARTY_NOTICES`/`NOTICE` file was
  found at the repository root. **This is a legal-review item, not an engineering one**:
  embedding `@openmaic/renderer` in a distributed SmartTutor build may carry
  attribution/source obligations that the MIT declaration does not express.
- Runtime obligations that are *not* code licensing but do bind us: CJK webfonts are
  fetched from `https://file.maic.chat/...`; model/media providers are called with the
  deployer's keys; `ffmpeg` is a system dependency.

**Decision: do not embed `@openmaic/*` in shipped SmartTutor code until the PPTist
provenance question is reviewed by the owner/legal.** Clean-room reimplementation of the
scene contract, or a self-hosted OpenMAIC as a *separate service*, avoid the question.

## 4. Architecture findings (what we would reuse)

| Layer | OpenMAIC implementation | Reuse verdict for SmartTutor |
|---|---|---|
| Scene contract | `@openmaic/dsl` — types + JSON Schema + validators + version/migration helpers, zero runtime deps | **Best candidate.** A versioned, schema-validated lesson format is exactly what a Course Factory needs, and it is dependency-free. |
| Rendering | `@openmaic/renderer` (`SlideCanvas`, `slideToPng`) — React, needs React ≥18, motion ≥11, **Tailwind v4** | Compatible with this app (React 19, Tailwind v4 already used). Blocked only by §3 licensing. |
| Editing | `@openmaic/editor` (`EditableSlideCanvasWithUI`, ProseMirror) | Heavier; our authoring surface is form-based review, not slide editing. Defer. |
| Generation | `@openmaic/generation` — `generateSceneContent`, two-stage outline → scenes, prompts packaged | Contract is useful; the actual prompts/calls must go through our egress allowlist and provider approval — **not** reusable as a black box. |
| Storage | `@openmaic/storage` with `document|runtime|asset|kv` × `browser|http|pg|s3` backends, plus `ensureSchema`/schema constants | Teaches a clean separation we can mirror. Do **not** run a second PostgreSQL for learning data. |
| Import | `@openmaic/importer` (`importPptx`) | Optional PPTX ingestion for the Course Factory; MIT-adjacent risk as above. |
| Playback | `lib/playback/` state machine documented to this review level as `idle → playing → live` | Internals beyond that were **not verified** (README tail truncated). Do not design against assumed states. |
| Actions | `lib/action/` execution engine: speech, whiteboard draw, spotlight, laser pointer (secondary sources claim 21–28 action types; **count unverified**) | This is the "animated teacher" core and is the most valuable thing to borrow conceptually. |
| Whiteboard | `components/whiteboard/` SVG, real-time shared board | Conceptual reference; our implementation would need its own authorization model. |
| Voice | `lib/audio/` provider-neutral TTS/ASR slots; MiniMax/TokenDance/OpenAI-compatible/Lemonade/VoxCPM2 for TTS, OpenAI/Lemonade/FunASR for ASR | **Architectural template for §6 provider contracts.** |
| Agents | `lib/orchestration/` + server-side Pi director loop, SSE, roundtable/debate/Q&A modes | Interesting, but classroom discussion needs a provider decision first. |
| Export | PPTX, Resource Pack, offline single-file HTML, `.maic.zip`, MP4 via a Chromium+FFmpeg render service | HTML export is the realistic first target for us. |

## 5. What it actually costs to run OpenMAIC itself

- **PostgreSQL 16 is mandatory** (`DATABASE_URL`; the server exits 1 without it).
- A persistent `data/` directory for uploads, extractions, narrated media, usage records
  and `instance-secret.key`.
- A **long-running Node ≥ 22.19 process** — serverless is explicitly unsupported since
  1.2.0 because generation outlives requests.
- Optional `render-service` container (Chromium + FFmpeg) for MP4.
- Per-owner asset quota default 10 GiB; material library 100 files / 2 GiB.
- Generation caps: 4 concurrent runs per process, 2 per owner.
- No vendor-published CPU/RAM minimum exists; none should be invented. The app is
  CPU-only when models are remote; self-hosted TTS/ASR/Ollama need their own GPU/RAM.

For SmartTutor this is a **second runtime with its own database and secret key**. That is
the decisive operational fact: hosting OpenMAIC inside the learning app would double the
state surface, the backup surface and the failure modes.

## 6. Provider-neutral capability contracts (to build, regardless of vendor)

These interfaces belong in SmartTutor *before* any provider is chosen. All calls are
server-side, all are subject to the existing egress allowlist, provider approval and
usage accounting; the browser never receives a provider URL or a long-lived key.

```
SpeechToText.stream(account, session_id, audio_frames) -> TranscriptDelta[]
TextToSpeech.stream(account, text, voice_id) -> AudioChunk[]
RealtimeConversation.open(account, session_id, context_ref, voice_id) -> TurnEvents
AvatarRenderer.speak(session_id, audio_ref, viseme_timeline) -> RenderState
LessonComposer.compose(lesson_spec, media_budget) -> SceneTimeline
MediaGenerator.image|video(prompt, budget_ref) -> AssetRef
```

Mandatory constraints, restated because they are easy to lose in a demo:

1. **Credentials stay server-side.** If a provider requires a client SDK, the server
   mints a short-lived, narrowly scoped session token and records it.
2. **No client-chosen endpoints.** A request may name a *capability*, never a URL.
3. **Private uploads never leave the system.** A live tutor may use a lesson context the
   learner is authorised to read, but the source text sent to a speech/avatar provider is
   the *utterance*, not the book. Synthetic materials only for this phase.
4. **Budget first.** Every media/realtime call carries a reservation and is charged;
   a missing approval is a refusal, not a silent fallback.

## 7. Interactive AI classroom — feasibility

Scope: visual teacher + narration + slides/spotlight/whiteboard + quizzes + simulations +
multi-agent discussion + voice/text participation + export.

| Concern | Assessment |
|---|---|
| Rendering in our stack | **Feasible.** React 19 + Tailwind v4; a slide canvas built on our own DSL rendering is straightforward. Reusing `@openmaic/renderer` is technically easy but licensing-blocked (§3). |
| Determinism and safety | A classroom is *generated content*; it must go through the same untrusted-input and citation rules as drafting. A scene must cite the page it came from, and a scene without provenance must be refused. |
| Narration | Needs TTS. Today the product has **no approved TTS provider** (video lessons use Edge fallback upstream; our `videogen` path is provider-gated). Blocked on an owner provider decision. |
| Multi-agent discussion | Requires an approved chat model *plus* a runtime; classroom chat always uses the provider's tool-calling loop upstream. Higher risk than the slides themselves. |
| Export | HTML export is achievable; PPTX/MP4 need additional services. |
| Delivery vehicle | Either (a) a separate self-hosted OpenMAIC service that SmartTutor links to, or (b) a native SmartTutor classroom module reusing only the DSL idea. |
| Verdict | **Feasible in stages**, with the DSL + static playback + quizzes first, narration second, multi-agent discussion last. |

## 8. One-to-one live avatar tutor — feasibility

Pipeline under consideration:

```
Microphone → Streaming ASR → Tutor Orchestrator (context + policy)
           → LLM Response → Streaming TTS → Avatar Renderer / Lip Sync
```

| Stage | Reality today | Risk |
|---|---|---|
| Mic capture | `getUserMedia`, needs HTTPS or localhost + explicit consent | Low |
| Streaming ASR | No STT exists in this product at all | **High** — new provider class, new egress path, new privacy surface (voice is biometric-adjacent) |
| Orchestrator | The turn engine + `MasteryPath` policy already exist and must stay authoritative | Medium — must not let a voice turn bypass answer/state guards |
| LLM | Provider approval gate exists; live generation is **off** | Blocked by policy, not by code |
| Streaming TTS | No approved TTS provider | **High** |
| Lip sync | Requires a viseme timeline from the TTS engine, or forced alignment | **Very high** without provider cooperation |
| Real talking-head video | Requires a real-time avatar video provider (server GPU or hosted) | Highest cost, least predictable latency |

Four different products hide behind "avatar tutor" and must not be conflated:

1. **Voice-only conversation** (no face) — cheapest, most robust; a transcript + audio
   UI is enough.
2. **Animated 2D/3D tutor** — a rigged character driven by visemes/emotion tags; no
   per-second provider cost, but a large animation build.
3. **Real-time talking-head video** — provider-dependent, per-minute cost, latency-bound
   (target < ~800 ms round trip for natural turn-taking), hardest to test without a pilot.
4. **Pre-rendered AI video lesson** — already partially present (`video_lesson`,
   `videogen`); asynchronous, cacheable, cheap per view.

**Recommendation:** build (1) first behind the existing tutor policy, then (4) — which is
already half-built — and treat (2)/(3) as separate, owner-funded decisions. Hands-free
barge-in is the single hardest interaction requirement; a push-to-talk interface should
be accepted as the v1 UX rather than silently claimed as "natural conversation".

## 9. Privacy, egress and cost boundaries

- Voice leaves the machine. That is a materially different privacy posture from text and
  must be an explicit, per-account, revocable consent — not a settings toggle buried in
  a page.
- No private uploaded book may be sent to an avatar/speech provider. Utterances and the
  learner's own question are the maximum payload.
- Realtime conversation costs are per minute; classroom generation is per job and can
  produce many images/videos. Both need reservations, ceilings and visible spend.
- The existing egress allowlist and production preflight must be extended, not bypassed:
  a new provider host is an **egress policy change**, which is an owner decision.

## 10. What cannot be proven without a provider-approved live pilot

1. Whether lip sync looks acceptable at our latency target.
2. Whether conversational barge-in works reliably on consumer hardware.
3. Real per-minute cost and the failure rate of long sessions.
4. Whether generated classrooms are pedagogically useful (not merely impressive).
5. Whether any of it survives a real network — everything above assumes a good link.

No claim in this document should be read as evidence that a visual tutor exists, that
OpenMAIC is integrated, or that real-time avatar behaviour was tested.

## 11. Decision record

| # | Decision | Status |
|---|---|---|
| D1 | Do not embed `@openmaic/*` in shipped code until PPTist provenance is reviewed | **Proposed** |
| D2 | Adopt the *idea* of a versioned, schema-validated lesson/scene contract in our own module | **Proposed** |
| D3 | Never run a second database for learning data; classroom state lives in our storage layer | **Proposed** |
| D4 | Provider-neutral ASR/TTS/realtime contracts before any vendor selection | **Proposed** |
| D5 | Voice features require explicit per-account consent and a new egress entry | **Required** |
| D6 | Build voice-only tutoring before any avatar rendering | **Proposed** |
| D7 | If OpenMAIC is used at all, host it as a separate service behind our auth | **Proposed** |
| D8 | Approve a TTS provider (and an ASR provider) before Phase 4.17/4.18 begin | **Owner decision required** |
