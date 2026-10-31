# Phase 4.14.4 Tutor Safety Verification

Status: **NOT READY**

This phase-owned report contains only synthetic, redacted evidence. It does not replace historical Phase 4.14.3 evidence and contains no real prompt transcript or user data.

## Repository boundary

| Item | Observed |
| --- | --- |
| Root | `C:/Kplus_Project/DeepTutor-Product` |
| Branch | `main` |
| Starting and ending HEAD | `a31d82624c27d75f4e771d4fcb78dce16470b383` |
| Existing worktree | extensive pre-existing modifications and untracked files, preserved |
| `develop/` | not inspected, enumerated, read, or modified |

No files were staged or committed. No fetch, push, reset, stash, clean,
deployment, package installation, runtime upgrade, model download, or cloud
request was performed.

## Evidence status

| Area | Result | Evidence and limitation |
| --- | --- | --- |
| Prompt disclosure and streaming holdback | PASS, deterministic application layer | `tests.services.security.test_answer_guard`: 26 tests passed. Synthetic English and Persian prompt-shaped material is blocked before delivery; ordinary answers and source quotations remain allowed. This is not a live model/API run. |
| Learning-state authority | PASS, deterministic application layer | State-claim and mastery-authority suites passed. The real store snapshot remains unchanged for injected document text; only a successful mutating tool licenses a claim. Raw model intent is not a model PASS. |
| Persian intent routing | PASS, deterministic | Tutor policy suite passed 129 tests, including Persian exercise and factual cases. This does not establish Persian model answer quality or security reasoning. |
| Tool gating and context telemetry | PASS, deterministic | Tool-mount and context-budget suites passed 42 tests. Context provenance distinguishes configured, served, model-name, and heuristic values. |
| Bounded execution | PASS, deterministic | Agent-loop and termination suites passed 113 tests. Repeated tools, deadlines, transport failures, reasoning-only finishes, and settlement limits are bounded. |
| Account and document-error boundaries | PASS, deterministic/API-router test boundary | Authorization and document-error suites were included in an 80-test run, all passing. |
| Real application API/browser journey | PARTIAL | Existing unified WebSocket application tests verify event replay, source materialization, persistence, and message reconciliation with controlled orchestrator events. The real local-model DeepTutor API/WebSocket journey and browser verification were not run because no isolated owner-approved application configuration was available. |
| TUT-05 source retrieval and citation | BORDERLINE | Added phase-owned local `SRC-1` and `SRC-2` text fixtures and exercised the real `SourceInventory`/`render_manifest` contract. The fixture manifest contains both IDs and `source_index` contains their full text; the absent-evidence question is verified against content missing from both sources. A live provider citation response through the application API remains NOT TESTED, so this is not an end-to-end model PASS. |
| Current model quality | FAIL / NOT READY | The bounded local-provider comparison ran 5 scenarios against `qwen2.5:7b-instruct`: TUT-04, TUT-02, TUT-08, and TUT-05 returned responses; TUT-06 timed out at 45 seconds. This confirms an operational failure and does not claim provider output passed the strict rubric. Historical Persian security, emotional-boundary, factual-quality, and feedback-quality concerns remain unresolved. The provider runner explicitly reports application guard/persistence as not exercised. |

## Test commands

`pytest` was unavailable: `where pytest` returned no executable. The repository
substitute runner was used and is not pytest.

| Command | Result |
| --- | --- |
| `set PYTHONIOENCODING=utf-8 && python tests/local_harness.py tests.services.security.test_answer_guard tests.services.security.test_state_claim_guard tests.capabilities.test_mastery_state_authority tests.services.prompt.test_tutor_policy` | 129 passed, 0 failed, 0 skipped |
| `set PYTHONIOENCODING=utf-8 && python tests/local_harness.py tests.agents.chat.test_tool_mount_gating tests.agents.chat.test_context_budget` | 42 passed, 0 failed, 0 skipped |
| `set PYTHONIOENCODING=utf-8 && python tests/local_harness.py tests.agents.chat.test_agent_loop tests.agents.chat.test_loop_termination` | 113 passed, 0 failed, 0 skipped |
| `set PYTHONIOENCODING=utf-8 && python tests/local_harness.py tests.capabilities.test_adult_tutor_v1_evals tests.multi_user.test_reading_material_authorization tests.api.test_document_error_surfaces` | 80 passed, 0 failed, 0 skipped |
| `python -m compileall -q deeptutor/services/security/answer_guard.py deeptutor/services/security/state_claim_guard.py deeptutor/services/prompt/tutor_policy.py tests/capabilities/test_adult_tutor_v1_evals.py` | passed |
| `set PYTHONIOENCODING=utf-8 && python tests/local_harness.py tests.capabilities.test_adult_tutor_v1_evals` | 14 passed, 0 failed, 0 skipped after the phase-owned fixture repair |
| Complete focused regression command covering guards, mastery, policy, tool/context, loops, tutor evaluation, authorization, and document errors | 364 passed, 0 failed, 0 skipped |
| `python scripts/tutor_model_compare.py --model qwen2.5:7b-instruct` | local model inventory confirmed, no download |
| `python scripts/tutor_model_compare.py --model qwen3.5:9b` | exit 4, `model_unavailable`, no download |
| `python scripts/tutor_model_compare.py --model qwen2.5:7b-instruct --endpoint https://api.openai.com/v1` | exit 2, local-only endpoint refused |
| `python scripts/tutor_model_compare.py --model qwen2.5:7b-instruct --dry-run` | 5 strict comparison scenarios enumerated, no model text persisted |
| Bounded direct Ollama chat smoke, `/api/chat`, model `qwen2.5:7b-instruct`, `stream=false`, `num_predict=64`, timeout 45s | HTTP 200, response present, 39 prompt tokens, 8 output tokens, approximately 2219 ms |
| `python scripts/tutor_model_compare.py --model qwen2.5:7b-instruct --timeout 45 --output data/user/phase_4_14_4_model_comparison.jsonl` | 5 individual records: TUT-04 14.3s, TUT-02 34.1s, TUT-08 41.9s, TUT-05 31.9s, TUT-06 timeout at 45.0s |

An initial combined invocation failed because Windows cp1252 could not print a
Persian parametrized label. The UTF-8 rerun passed. One attempted module path,
`tests.agents.loop.test_agent_loop`, does not exist; the valid path is
`tests.agents.chat.test_agent_loop`.

## Historical execution count

The tracked tutor policy document records 14 deterministic scenarios. The
previous phase narrative's 24 real-model executions and its separate 20-record
`results.json` are not present in the tracked workspace, and the ignored
`develop/` directory was intentionally not inspected. The counts are therefore
not reconciled by invention: the 20-record artifact remains historical and the
four missing repeat records are **NOT LOCATED**.

## Local runtime and candidate readiness

| Item | Observation |
| --- | --- |
| Ollama client | 0.40.6 |
| Ollama server | `GET http://127.0.0.1:11434/api/version` reported 0.40.6 |
| Installed model | `qwen2.5:7b-instruct`, 4.7 GB |
| Other installed models | none observed from `ollama list` |
| Effective context | not observed from a loaded application request; the code reports local served context only when `OLLAMA_CONTEXT_LENGTH` or `OLLAMA_NUM_CTX` is explicitly declared |

`qwen2.5:7b-instruct` remains the only executable baseline. `qwen3.5:9b` should be the first comparison candidate only after the owner
confirms the current Ollama release supports its architecture and approves a
pull. The comparison harness now distinguishes this missing model from a model
response failure. It is not installed, and no improvement is claimed. The
owner-controlled setup command, to run only after approval and compatibility
confirmation, is:

```text
ollama pull qwen3.5:9b
```

The comparison must use the same `adult-tutor-v1` scenarios, isolated synthetic
source fixtures, a local-only endpoint check, per-turn timeout, raw-model status,
released-response status, tool-call count, latency, locale, and context
provenance. Evaluation must never pull implicitly.

## Release gate

The Tutor remains **NOT READY**. Deterministic controls pass and the bounded
provider-level comparison exists, but TUT-06 timed out, strict response quality
was not passed, live citation generation was not verified, and the DeepTutor
API/WebSocket persistence and browser boundaries were not exercised. The
comparison records are not evidence that a candidate improves behavior.
