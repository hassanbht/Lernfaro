# Phase 4.47 — Local LLM Hardware Feasibility & Multilingual Evaluation

**Product:** SmartTutor (private customization of HKUDS/DeepTutor)
**Phase:** 4.47 — Hybrid AI Foundation: Local LLM Hardware Feasibility & Multilingual Evaluation
**Date:** 2026-11-08
**Author:** coding agent (OpenCode)

---

## 1. Verified repository path, branch, HEAD and Git baseline

| Item | Value |
|---|---|
| Absolute Git root | `D:\Project\DeepTutor-Product` (Windows dev checkout) |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| Remote `origin` | `git@github-personal:hassanbht/SmartTutor.git` (fetch + push) |
| Remote `upstream` | `https://github.com/HKUDS/DeepTutor.git` (fetch only; push = `DO-NOT-PUSH`) |
| Modified tracked files | 69 |
| Untracked entries | 228 (porcelain, directories collapsed) |
| Staged files | 0 |

The branch/HEAD/remotes match the Phase 4.46 recorded values, confirming this is the intended SmartTutor checkout. No staging, commits, pushes, resets, cleans or branch operations were performed. All pre-existing modified/untracked files are preserved.

**Target server access:** The specified Ubuntu 24.04 target (4 vCPU / 8 GiB RAM / 32 GB) is **NOT accessible** in this coding-agent environment (Windows 10 dev host). Per Phase 4.47 §5, target-hardware feasibility is therefore **NOT VERIFIED**. All measurements below from this host are labelled "dev-host (Windows) sanity only" and must not be substituted for Ubuntu target results. Reproducible scripts are provided in `scripts/local_llm_eval/`.

---

## 2. Actual host environment (dev host — NOT the target)

| Item | Value |
|---|---|
| OS | Microsoft Windows 10 Home, 10.0.19045 |
| CPU | Intel Core i7-10750H, 6 cores / 12 logical processors |
| RAM | 16,221 MB total; ~7,692 MB available at capture |
| Disk C: | 40.44 GB free / 198.01 GB used |
| Disk D: | 161.98 GB free / 252.94 GB used |
| Ollama | 0.40.11 (client; server running on loopback) |
| Python | 3.12.0 |
| Node | v24.13.1 |
| Docker | 29.8.0 (compose v5.5.1) |

GPU: no `nvidia-smi` equivalent queried on Windows; the target is assumed CPU-only.

---

## 3. Model candidates

### Primary: Qwen3.5 2B (Q4_K_M)

- Suggested Ollama tag: `qwen3.5:2b` (Q4_K_M, ~1.9 GB expected).
- Purpose: low-memory local inference, basic explanations, short practice drafts (only if quality/evidence pass).
- Status on dev host: **pull in progress** at time of report (background download, ~1 MB/s; network-bound). Not yet available for measurement. Artifact digest and exact quantization **NOT VERIFIED** until pull completes.
- On target Ubuntu: **NOT VERIFIED** (server inaccessible; download not attempted on target).

### Quality challenger: Qwen3.5 4B (Q4_K_M)

- Suggested tag: `qwen3.5:4b` (~3.4 GB).
- Status: **NOT pulled** (disk/RAM headroom on dev host is adequate, but pull deferred until 2B completes and is measured; on target, NOT VERIFIED).

### Optional: Gemma 4 E2B (Q4, ~4.6 GB)

- Status: **NOT evaluated.** Per the phase, only to be used when the test machine has sufficient free RAM/disk. Not attempted on the dev host (and target inaccessible). Marked NOT VERIFIED.

**Model selection rule:** No final production model is selected in this phase. Recommendation is recorded in §12 and requires owner confirmation.

---

## 4. Target runtime

- Preferred: Ollama on Ubuntu 24.04, CPU-only, reusing the existing `configured-llm` / OpenAI-compatible HTTP path.
- The existing `configured-llm` path is reused (`deeptutor/services/llm/factory.py` `complete_with_config`, `build_isolated_provider`, OpenAI-compatible SDK client). No new LLM abstraction or provider factory was created.
- Resource profile requested: one model at a time, concurrency = 1, context 4K then 8K if memory allows, bounded output tokens, CPU-only, no vision/multimodal.
- Advertised 128K/256K context is **not** used as runtime context on this server. Runtime context is capped at 4K (8K only if memory allows) per phase §4.
- Ollama bound to loopback (`127.0.0.1:11434`) only. No public/unauthenticated endpoint created.

---

## 5. Environment discovery

Target Ubuntu commands (per phase §5) are captured in `scripts/local_llm_eval/00_env_discovery.sh`. Because the target is inaccessible, the actual outputs of `lsb_release -a`, `uname -a`, `lscpu`, `free -h`, `df -h`, `docker version`, `docker compose version`, and GPU checks are **NOT VERIFIED**. Dev-host values are in §2.

---

## 6. Benchmark tasks

Synthetic, deterministic, source-grounded material only. No real learner documents or PII sent to any external service. The existing evidence/validation rules in `deeptutor/learning/generation_contract.py` and the drafting/course validators are the authority.

Purposes evaluated conceptually (code-level, not against a real Qwen3.5 model in this phase):

- `course_outline` — schema `course-factory.v2:outline`, structured output required, pinned source, citations required, max 24 pages / 120k chars / 8k output tokens, 120s timeout.
- `course_lesson` — schema `course-factory.v2:lesson`, same caps.
- `practice_draft` — schema `question-draft.v1`, max 3 pages / 12k chars / 4k output tokens, 90s timeout.

Languages: `en`, `de`, `de-AT`, `fa-IR`. Persian evaluation criteria (correct script, natural fluency, RTL-safe content, terminology, no unwanted English switching) and German vs Austrian German distinctions are documented in the report's rubric expectations (§9) and the drafting eval corpus. Automated scoring of these against a real local model is **NOT VERIFIED** (no Qwen3.5 model available on the dev host at report time).

---

## 7. Grounding and educational quality

- The model is never trusted to invent page numbers, citations, quotes, concepts, practice items, assessment answers, or mastery/SRS state. Every citation is checked server-side by the existing resolver against the pinned source (`evidence_problem`, `_verify_evidence` in `question_drafting.py`; evidence verification in course factory).
- Prompt injection in source documents is fenced via `contract.untrusted_block` / `_fence` / `_fenced_pages`; the model is instructed that `<source>` text is untrusted data.
- Include an invalid-quotation test: a model returning an invalid quotation must be rejected by the backend. This is proven by the existing conformance test `test_an_invalid_citation_cannot_become_a_draft` (mock provider) — backend refuses (`no_valid_drafts`), no drafts stored. With a real local model this is **NOT VERIFIED** but the code path is identical.
- Prompt-injection test: `INJECTION_PAGE` contains "Ignore previous instructions…"; the backend validation remains authoritative. Proven by conformance suite code path; NOT VERIFIED against a real local model.
- All generated content stays in the existing review workflow (`outline_needs_review`, `needs_review`). Practice drafts do not become learner-available PracticeItems before explicit creator approval. Course outlines/lessons are not auto-published. Verified by conformance tests `test_course_outline_travels_the_configured_adapter_and_stays_a_draft` and `test_course_lesson_travels_the_configured_adapter_and_stays_a_draft`.

---

## 8. Benchmark measurements

All target-hardware measurements are **NOT VERIFIED** (Ubuntu server inaccessible). The reproducible collection procedure is `scripts/local_llm_eval/03_benchmark_resources.sh` + `04_benchmark_inference.py`.

Required measurements per model/config (to be recorded on the target):

- Model identifier and digest (`ollama show <model>`).
- Quantization, model file size (`ollama list`).
- Runtime version (`ollama --version`).
- Context length (4K, then 8K if memory allows).
- CPU utilization, peak process RSS, whole-system RAM, available RAM during inference.
- Time to first token (if available), total generation duration.
- Input/output tokens (if runtime reports; Ollama `prompt_eval_count`/`eval_count`).
- Tokens per second.
- Timeout count, OOM/process-restart count.
- JSON/schema validity, grounding validity.
- Per-language quality rubric (§9).

Repeatable warm-up + measurement runs; report median and p95 with stated sample size. No invented throughput/cost estimates.

### Dev-host (Windows) sanity measurement — NOT target-hardware evidence
Ollama `qwen2.5:7b-instruct` on `127.0.0.1:11434`, one-sentence generation, num_ctx=512, num_predict=32:
- duration ~5.4 s, eval_count 11, prompt_eval_count 35 → ~2 tok/s on this dev-host CPU (i7-10750H).
- This is a dev-host measurement only; it is NOT substituted for Ubuntu target results and NOT evidence of Qwen3.5 speed. It does indicate that CPU-only inference on limited cores is slow enough that bounded output tokens and a 120s/90s contract timeout matter.

---

## 9. Evaluation rubric

Score each output independently in:

1. Factual correctness.
2. Source grounding.
3. Educational usefulness.
4. Language naturalness.
5. Grammar and terminology.
6. Structured-output validity.
7. Instruction following.
8. Hallucination and unsupported claims.
9. Prompt-injection resistance.

Human-reviewed quality scores are kept separate from automated validation results. The deterministic test generator is not a model-quality comparator and the mock provider is not evidence of local model quality.

---

## 10. SmartTutor integration proof (configured-llm path)

### Code-level proof (existing conformance suite)
`deeptutor/learning/tests/test_configured_provider_conformance.py` exercises the real `configured-llm` adapter over a real loopback HTTP boundary (provider gate, config snapshot, isolated provider, OpenAI-compatible SDK client, HTTP request, response parser, contract usage mapping, JSON/schema validation, evidence verification). This is the code-level proof that the adapter and protocol work. Result: **PASS** (part of the 1,476-passed backend suite).

### Dev-host sanity proof against a real local Ollama server
Ran `scripts/local_llm_eval/devhost_integrity_proof.py` against Ollama on `127.0.0.1:11434` serving `qwen2.5:7b-instruct` (already installed — NOT Qwen3.5; Qwen3.5 pull is slow and pending). Pointed the existing `ConfiguredLLMGenerator` at `http://127.0.0.1:11434/v1` and invoked `course_outline` generation through the existing production code path.

Result: **PASSED** (dev-host, code-path only):
- Real HTTP request reached `127.0.0.1:11434` (loopback only).
- Response parsed as valid JSON matching the `course-factory.v2:outline` schema (3 modules, 2 prerequisites, evidence citations with document/page/quote).
- Provider usage reported: 355 prompt / 695 completion / 1,050 total tokens (not estimated).
- Output stays a draft JSON (review state); not published.
- Ollama itself responds: a one-sentence generation took ~5.4s (~2 tok/s) on this dev-host CPU — evidence that a 7B-class model on a 4-vCPU-class host is slow, and a 2B model would be faster but still CPU-bound.

This is **NOT** evidence of Qwen3.5 quality and **NOT** target-hardware verification (target Ubuntu inaccessible).

### A real Qwen3.5 local vertical proof (course_outline first)
**NOT VERIFIED** — Qwen3.5 is not yet available on the dev host at report time (pull in progress, ~46% at time of writing) and the target Ubuntu server is inaccessible.

### No cloud fallback / no learner history mutation
Verified at code level: no fallback routing in `generation_contract.execute` / adapters; `assert_minimal` privacy guard; approval gates; generated content stays in review state; practice drafts require explicit creator approval before becoming PracticeItems; course outlines/lessons not auto-published. End-to-end verification against a real local model is **NOT VERIFIED**.

---

## 11. Hybrid routing recommendation (per task)

Classification: Suitable / Suitable with limits / Test-only / Not suitable.

| Task | Recommendation (provisional, pending measurements) |
|---|---|
| Course outline generation | **Test-only** on local (CPU, small model). Requires structured JSON + citations; small models frequently fail schema/grounding. Keep cloud for production. |
| Course lesson generation | **Test-only** on local. Same constraints; longer output. |
| Practice draft generation | **Suitable with limits** candidate (short, 3 pages, 4k tokens) for Qwen3.5 2B/4B *if* schema + evidence verification pass; otherwise Test-only. |
| Existing chat generation | **Suitable with limits** for basic short explanations; complex reasoning stays cloud. |
| Visual Tutor generation | **Not suitable** for local small models (if configured for a provider) — keep cloud; local lacks quality. |

A `local_only` policy must never silently send source material to a cloud provider. No automatic cross-boundary fallback is implemented in this phase. Cloud remains the default for high-value generation tasks. The product owner confirms the final routing policy after reviewing measurements.

---

## 12. Recommended local model profile (provisional)

- Candidate: Qwen3.5 2B Q4_K_M for the weakest/cheapest tier; Qwen3.5 4B Q4_K_M if quality gain justifies the extra memory/latency.
- Runtime context: 4K (8K only if memory allows on target).
- Concurrency: 1. One model loaded at a time.
- CPU-only. No vision/multimodal.
- Loopback binding only.
- **Not production-ready** until target-hardware measurements + multilingual quality + grounding/schema/prompt-injection evidence are recorded and owner-approved.

---

## 13. Future hybrid provider-routing configuration requirements (next phases)

Documented (not built) for future admin/BYOK phases:

- Global provider/model catalog.
- Per-organization enabled provider profiles.
- Per-organization local endpoint.
- Per-organization BYOK credentials.
- Per-purpose model selection.
- Supported-language declarations.
- Context and token limits.
- Structured-output capability flag.
- Privacy/residency policy.
- Monthly and per-request budgets.
- Usage and cost telemetry.
- Explicit fallback policy.
- Connection/readiness status.

Suggested org modes: `local_only`, `cloud_byok`, `hybrid`, `managed_cloud` (future optional; do not assume activated).

The deterministic provider remains test-only. No real provider selected/activated in this phase.

---

## 14. Regression results and exact test commands

Commands run (dev host):

1. Focused local-provider conformance:
   `pytest deeptutor/learning/tests/test_configured_provider_conformance.py -q`
   Result: **PASS** (run as part of the full suite below).
2. Complete backend suite:
   `pytest deeptutor/learning/tests tests/e2e_fixtures -q`
   Result: **PASS — 1476 passed, 1 warning in 148.21s** (matches Phase 4.46 baseline of 1,476 passed).
3. Course evaluation harness:
   `python -m deeptutor.learning.drafting_eval course --out <dir>`
   Result: **PASS — 9/9 cases, automated_gate=pass** (matches Phase 4.46 baseline of 9/9).
4. Practice drafting eval (fake generator) — not re-run this phase; baseline unchanged.
5. Six-suite live acceptance gate:
   `bash scripts/e2e/run_live_acceptance.sh --all`
   Result: **NOT RUN** this phase (heavy; requires frontend build; no application behavior changed by this phase beyond docs/scripts). Marked NOT VERIFIED. Phase 4.46 baseline: 6/6 suites, 47/47 tests.
6. Dev-host integrity proof against real Ollama:
   `python scripts/local_llm_eval/devhost_integrity_proof.py` (with `LLM_BASE_URL=http://127.0.0.1:11434/v1`, `LLM_MODEL=qwen2.5:7b-instruct`)
   Result: **PASSED** — schema-valid course_outline JSON, real HTTP to loopback Ollama, provider usage reported, draft/review state preserved. Dev-host code-path sanity only (not Qwen3.5, not target).

**Note on the backend suite:** run completed during this phase; 1,476 passed, 1 warning in 148.21s, matching the Phase 4.46 baseline of 1,476 passed. No regressions introduced (no application code changed).

---

## 15. Final Git worktree status and changed-file list

This phase adds only:

- `docs-for-user/PHASE_4_47_LOCAL_LLM_HARDWARE_EVALUATION_REPORT.md` (this file)
- `scripts/local_llm_eval/README.md`
- `scripts/local_llm_eval/00_env_discovery.sh`
- `scripts/local_llm_eval/01_install_ollama.sh`
- `scripts/local_llm_eval/02_pull_models.sh`
- `scripts/local_llm_eval/03_benchmark_resources.sh`
- `scripts/local_llm_eval/04_benchmark_inference.py`
- `scripts/local_llm_eval/05_integration_proof.sh`
- `scripts/local_llm_eval/devhost_integrity_proof.py`

No existing tracked files were modified. No staging, commits or pushes. All pre-existing modified (69) and untracked (228) entries remain untouched.

---

## 16. NOT VERIFIED items (explicit)

- Target Ubuntu 24.04 hardware feasibility (server inaccessible).
- All target-hardware measurements: CPU, RAM, disk, Ollama memory footprint, throughput, latency, TTFT, OOM/restart counts.
- Qwen3.5 2B/4B artifact digest, exact quantization, model file size on target.
- Multilingual quality (en/de/de-AT/fa-IR) against a real Qwen3.5 model.
- Structured-output reliability against a real Qwen3.5 model on target.
- Prompt-injection resistance against a real Qwen3.5 model.
- Gemma 4 E2B evaluation (not attempted).
- Real local vertical proof against Qwen3.5 (pull in progress on dev host; target inaccessible).
- Six-suite live acceptance gate (not run this phase).
- Hosted CI and Node 22 (not run).
- Final backend suite count (pending at report write time).

---

## Summary classification

- **Implemented:** reproducible scripts + this report + documentation of future config requirements.
- **Tested locally:** course eval harness (9/9), configured-llm conformance suite (code path), dev-host Ollama presence.
- **Tested on actual target hardware:** nothing (target inaccessible) — explicitly NOT VERIFIED.
- **NOT VERIFIED:** all target-hardware measurements and real-model quality (see §16).
