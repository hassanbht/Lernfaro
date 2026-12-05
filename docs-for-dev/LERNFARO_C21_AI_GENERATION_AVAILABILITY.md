# C21 — why AI generation is unavailable, and what is not a defect

**Classification: `NO_CODE_CHANGE_REQUIRED_CONFIGURATION_GATE`.**

AI generation is unavailable for two independent, intentional reasons, neither of
which is an implementation defect:

1. **`provider_not_approved`** — the Course Factory provider gate is a deliberate
   operator-approval gate read from environment variables, and none are set.
2. **`generation_not_licensed`** — the licence is `seat_limit_reached`
   (3 accounts, 2 seats), and the licence engine treats that status as
   not-licensed, so every entitled feature is gated.

No source file was changed. The `/api/tutor/provider-status` stub is unrelated to
Course Factory and is not the cause of anything.

## 1. What was verified (read-only)

| Fact | Value |
| --- | --- |
| Product container | `healthy`, `sha256:42a7775c1aaa…`, project `lernfaro-r5` |
| Provider connection | `conn-17c50ebb…`, `sub2api_standalone`, `http://host.docker.internal:8080/v1` |
| API key | stored, masked `***` |
| Discovery | `connected`, 31 models (verified in C20-R4; not re-run) |
| Active LLM profile | `llm-profile-050195d4…` |
| Active model | `gpt-5.6-terra` |
| Course Factory status | `{"enabled": false, "reason": "provider_not_approved"}` |
| Tutor provider-status | `unconfigured` (constant — see §3) |
| Licence | `ST-JOURNEY-002`, `seat_limit_reached`, features `course_factory`, `adaptive_learning`, `visual_tutor` |
| Licence generation config | `enforcement_mode=enforced`, `generation_admin_enabled=true`, `emergency_kill_switch=false` |

These are distinct states and must not be conflated: **CONNECTED** is proven;
**MODEL_APPROVED**, **GENERATION_ENABLED** and **REAL_INFERENCE_VERIFIED** are not.

## 2. Root cause of "Course generation is not enabled in this deployment"

The message comes from `deeptutor/learning/course_factory/service.py:1088` and
`:1645`, both raised when `gen.resolve_generator()` returns `None`:

```python
generator, reason = gen.resolve_generator()
if generator is None:
    raise CourseFactoryUnavailable(
        reason or "provider_not_approved",
        "Course generation is not enabled in this deployment.",
    )
```

`resolve_generator()` (`deeptutor/learning/course_factory/generator.py:170`) is an
explicit operator gate. Its own module docstring states the design: *"one
operator environment variable selects the generator, a configured chat model is
not an approved one, and there is no fallback between providers."*

It requires `DEEPTUTOR_COURSE_FACTORY_PROVIDER`, and for the real path
(`configured-llm`) additionally `DEEPTUTOR_COURSE_FACTORY_APPROVED_MODEL` and
`DEEPTUTOR_COURSE_FACTORY_LANGUAGES`. All three were **unset** in the live
container, so the first branch returned `(None, "provider_not_approved")`.

Proof that this gate — not a defect — is the blocker, using a per-process
environment override inside the running container (no container change, no
network, no inference):

| Environment | `status()` |
| --- | --- |
| live, as deployed | `enabled=False`, `reason=provider_not_approved`, `provider=""` |
| with the three approval variables | `enabled=True`, `provider=configured-llm`, `model=gpt-5.6-terra`, `languages=['en','de','fa-IR']`, readiness `configured`, generator `ConfiguredLLMGenerator`, `structured_output=True` |

The gate therefore works exactly as designed and opens the moment an operator
approves a model for the purpose.

## 3. The `/api/tutor/provider-status` stub

`deeptutor/learning/tutor.py:15` is a constant:

```python
def provider_status():
    return {"available": False, "status": "unconfigured",
            "reason": "No approved AI provider is configured in this build.", ...}
```

| Question | Answer |
| --- | --- |
| Callers | exactly one production caller: `deeptutor/api/routers/tutor.py:106` (`GET /api/tutor/provider-status`); plus two tests that assert the blocked state |
| Course Factory | **does not use it.** Course Factory calls `gen.resolve_generator()` and reads `/api/course-factory/status` |
| Guided Practice | does not use it; practice drafting has its own sibling gate (`DEEPTUTOR_QUESTION_DRAFTING_PROVIDER` / `…_APPROVED_MODEL`) |
| Adaptive Learning | does not use it |
| Visual Tutor | this is the only consumer: the standalone `/tutor` page (`web/app/(utility)/tutor/page.tsx` via `web/lib/tutor-api.ts:176`) |
| Informational or gate? | **informational only** — it authorizes nothing |
| Architectural role | unfinished integration boundary for the "provider-independent Intelligent Visual Tutor foundation"; deliberately reports the tutor feature as unavailable in this build |

So the stub is a placeholder for a different feature. Removing it or making it
read the configured model would be building the Visual Tutor provider wiring —
a feature, not a fix — and the mission forbids returning `available=true` merely
because discovery succeeded. It was left unchanged.

## 4. The second, independent blocker: the licence gate

Even with the provider approval in place, generation would still be refused.
`license_service.can_generate("course_factory", provider_capable=True)` returns
**False** on the live installation.

The rule (`deeptutor/license/service.py:311`) under enforced mode requires a
valid licence whose status is in:

```python
_LICENSED_STATUSES = frozenset({"valid", "expired_grace_period"})
```

`verify()` downgrades a valid licence to `seat_limit_reached` whenever
`seats_available <= 0` (line 225). With 3 accounts and `max_users=2`, the status
is `seat_limit_reached`, so `feature_entitled()` returns nothing and
`can_generate()` is false for **every** account.

This is intentional and was recorded *before* the upgrade, in
`LERNFARO_C20R3_LIVE_UPGRADE_RUNBOOK.md`: *"Seat-limited features stay gated
after the upgrade until an account is disabled or the licence is updated."*
`tests/license/test_seat_count_integration.py` asserts the status transition at
the ceiling, and `tests/license/test_api.py` asserts `can_generate` is False
without a valid licence and True with one.

It is a licensing control, not a bug. Changing `_LICENSED_STATUSES` to admit
`seat_limit_reached` would let three accounts use a two-seat licence and would
therefore be a seat-limit bypass, which this phase must not do.

**Consequence for the earlier C20-R4 conclusion:** "existing accounts work
normally; only adding a fourth account is refused" was true for sign-in and for
provider-independent features, but it was **wrong for AI generation** — the seat
condition also disables licensed generation for the existing users.

## 5. Decision: no code change

Every branch of `resolve_generator()` and every `can_generate()` condition is
covered by passing tests, and both live blockers are configuration/licensing
state with documented, authorised remedies. No defect was proven, so nothing was
modified. `deeptutor/learning/tutor.py` was left exactly as it was.

## 6. Test evidence (fresh, isolated home)

| Suite | Result |
| --- | --- |
| `deeptutor/learning/tests/test_course_factory.py`, `test_generation_contract.py`, `test_configured_provider_conformance.py`, `test_course_factory_practice.py`, `test_tutor.py`, `test_tutor_visual.py` | **158 passed** in 37.20 s (exit 0) |
| `tests/license` | **96 passed** in 19.24 s (exit 0) |

Together these cover the gate refusals (`provider_not_approved`,
`provider_unknown`, `approved_model_missing`, `approved_model_mismatch`,
`test_provider_in_production`), the API-level `provider_not_approved` refusal,
outline/lesson/practice schema generation through the deterministic test
provider, the real configured-LLM adapter over a loopback HTTP boundary
(gate → `get_llm_config` → SDK client → request → parser → usage mapping → schema
and evidence validation → approval flow), human approval and publication gates,
and the whole licence rule set. `REAL_UPSTREAM_DISPATCH_ALLOWED=false`; no real
provider was contacted and no inference was sent.

No new Docker image is required and the running image is unchanged:
`sha256:42a7775c1aaaa92a5f242e4abc5f8172b7630c63403058b16b2817c3ee73ad7a`.

## 7. Documentation correction

`LERNFARO_C20R4_LIVE_DEPLOYMENT_ACCEPTANCE.md` §10 claimed that
`/api/tutor/provider-status` returning `unconfigured` proved model-approval
enforcement was active. That was wrong: the endpoint returns a constant and is
not evidence of runtime provider state. The sentence now records the correction
and points here.

## 8. What would legitimately enable generation

Both must change; either alone changes nothing.

1. **Resolve the seat condition** so `verify()` returns `valid` — disable one
   account through the supported admin UI, or issue a licence with
   `max_users >= 3`. (Authorised licence issuance only.)
2. **Approve a model for the Course Factory purpose**, as deployment
   configuration in the container environment:
   - `DEEPTUTOR_COURSE_FACTORY_PROVIDER=configured-llm`
   - `DEEPTUTOR_COURSE_FACTORY_APPROVED_MODEL=gpt-5.6-terra`
   - `DEEPTUTOR_COURSE_FACTORY_LANGUAGES=en,fa-IR,...` (subset of the approved
     list)

That is a compose/environment change to the live container, so it needs owner
approval and a container recreation; no rebuild is involved.

For Guided Practice drafting the same two conditions apply with the sibling
variables `DEEPTUTOR_QUESTION_DRAFTING_PROVIDER` and
`DEEPTUTOR_QUESTION_DRAFTING_APPROVED_MODEL`.

## 9. Real-model capability gaps (unchanged)

Discovery proves advertisement only. Still unknown for `gpt-5.6-terra`:
completion success, JSON-schema conformance, streaming, tool calling, token
limits, billing accuracy and Course Factory output quality. Those remain
`not_verified` until one separately authorised live call is made.
