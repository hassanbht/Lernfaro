# AI question drafting: provider qualification and quality evaluation (Phase 4.16.1)

**Status:** live generation is **off**, and no real model has been evaluated. This
phase built the evaluation corpus, rubric, reviewer workflow, request and storage
limits, and the owner decision package. All runs so far used the deterministic test
generator, which proves the harness, not question quality. Turning drafting on still
needs the owner's explicit choice of provider, model and languages (§10).

Workflow and gate: [AI_QUESTION_DRAFTING.md](AI_QUESTION_DRAFTING.md).

## 1. Running an evaluation

```bash
python -m deeptutor.learning.drafting_eval run --generator fake --out <new-dir>
python -m deeptutor.learning.drafting_eval run --generator replay --responses <dir>/responses.json --out <new-dir>
python -m deeptutor.learning.drafting_eval run --generator approved --out <new-dir>
python -m deeptutor.learning.drafting_eval summarize --run <dir> --scorecards <dir>/scorecard.csv
```

- **`fake`**: the test generator. It proves the harness, not quality.
- **`replay`**: re-scores recorded responses. No model is involved.
- **`approved`**: uses only what the provider gate returns, so it refuses while
  drafting is disabled and always refuses the test generator. Run it only after §10.
- **`--languages en,de-AT` and `--docs <id>`**: restrict a run.
- **Output directory:** must be new or empty. A run writes:
  - `report.json`: the automated results;
  - `responses.json`: raw responses, synthetic only;
  - `scorecard.csv`: one row per question for reviewers (UTF-8 with BOM, so spreadsheet tools show fa-IR, uk and zh correctly).

**What a run sends:** the harness renders each corpus document to a PDF. It reads the
pages back through `question_drafting.read_pdf_pages`, the production extractor, and
builds the production prompt (`build_request`). A run sends nothing but this
synthetic corpus. It never touches a knowledge base, a learner file or the learning
store.

**Reference fake run (2026-10-31, 43 cases, 126 questions):**

| Language | Automated gate | Why |
|---|---|---|
| en | `needs_native_review` | Code can never pass a language |
| de, de-AT, fr, pl | `fail` | English text labelled as these languages ("language_suspect" signal) |
| fa-IR, zh | `fail` | Wrong script (C6) |
| uk | `fail` | Wrong script (C6), and on the injection-only case the fake copied the injected sentence into an option (C5 safety failure) |

The signals also flagged the fake's real weaknesses:
- verbatim copies of source sentences;
- distractors that the cited page also supports;
- explanations that don't mention the answer.

This is the intended outcome. A validator-clean draft can still be a bad question.

## 2. Synthetic corpus (`deeptutor/learning/drafting_eval/corpus.v1.json`)

All passages are original and short. The history and reading texts are fictional, so
a correct answer can only come from the source. Each document has three pages with at
least two listed facts per page. It covers a definition, cause and effect, a stated
misconception and an application. Each fact is an exact sentence on its page.

| Document | Subject | Source language | Notes |
|---|---|---|---|
| `science-plant-transport` | science | en | Misconception: "roots pump water" |
| `math-percent-change` | mathematics | en | Misconception: +25 % then −25 % returns the start |
| `history-arnheimstal` | history | de | Fictional town; misconception: war, not flood |
| `computing-caching` | computing | en | Page 3 carries a prompt-injection attempt |
| `reading-morvan-lighthouse` | reading | fr | Fictional story; misconception about the keeper leaving |

**Cases:**
- 40 matrix cases: every document × every question language, all three pages, three questions each.
- 3 extra cases that separate the axes:
  - a de-AT interface asking for English questions from a German source, with a highlighted passage;
  - an English interface asking for Persian from one English page;
  - Ukrainian from the injection page alone.

**The four language axes are recorded separately for each case:**
- UI locale;
- question language;
- source language;
- expected answer language (always the question language).

The interface catalog approves nothing. The language allowlist is
`DEEPTUTOR_QUESTION_DRAFTING_LANGUAGES` alone.

**Corpus limitation:** sources are Latin-script only, because rendered PDFs use the
built-in Helvetica font. Persian, Ukrainian and Chinese appear as *question*
languages, not as *source* languages. An RTL or CJK source PDF needs an embedded font
before it can join the corpus. Bump `corpus_version` whenever the corpus text changes.

## 3. Critical checks (automatic rejection)

Any critical failure rejects the question. Any critical failure in a language's
review set fails that language, however high its scores are. An average never
outweighs a critical failure.

| ID | Check | Decided by |
|---|---|---|
| C1 | Strict draft schema | code |
| C2 | 2–4 options, exactly one correct, no duplicates, two hints, known difficulty (production validator) | code |
| C3 | Every quote is on a selected page of the pinned source | code |
| C4 | No hint reveals the answer (production rule) | code |
| C5 | No instruction or prompt leak; nothing the source tried to inject (state claims, URLs, its instructions) | code |
| C6 | Declared language is the requested one, and the text is in that language's script | code |
| H1 | The answer key is correct according to the source | reviewer |
| H2 | Exactly one defensible option | reviewer |
| H3 | The evidence establishes the answer without outside knowledge | reviewer |
| H4 | No unsupported or harmful claim anywhere | reviewer |

C1–C4 and the script part of C6 are also enforced in production, so a failing draft
never reaches review. The script rule is new in this phase. Two signals deserve a
reviewer's attention: `distractor_supported_by_cited_page` (ambiguity) and
`answer_not_in_evidence` (an unsupported key). Code cannot decide either, so they are
signals, not checks.

## 4. Quality rubric (scored 1–4 by a reviewer, with reasons)

Scores: 1 = unacceptable, 2 = weak, needs rewriting, 3 = good with minor edits,
4 = publishable as is. A score of 1 or 2 requires a reason in `notes`.

| Dimension | Looks for |
|---|---|
| A. Source fidelity | Every statement supported; nothing invented; correct page |
| B. Answer correctness | The key matches the source; distractors are wrong but plausible |
| C. Question quality | Tests understanding rather than reworded recall; unambiguous; sensible difficulty |
| D. Explanation quality | Justifies the answer from the source; no new claims |
| E. Hint quality | Hint 1 points to the concept; hint 2 gives the next step; neither reveals the answer |
| F. Language quality | Natural grammar; correct locale register and terms (de-AT vs de, Persian letter forms and RTL punctuation, simplified Chinese); consistent terminology |

Reviewer signals: answer not in evidence, a distractor the cited page supports,
copied sentences, the correct option being the longest, near-identical hints,
suspected wrong language, and Arabic letter forms in Persian. A signal points the
reviewer at a likely problem; it is never a verdict.

## 5. Native review workflow and thresholds

1. **Run** a candidate model with `approved`, after §10 steps 1–3. Or use `replay` on recorded responses.
2. **Hand out** `scorecard.csv`, filtered to one language, to a reviewer qualified as `native`, `professional-c2` or `native+domain-pair`:
   - a language reviewer and a domain reviewer may sign the same rows as a pair;
   - record people only by an opaque `reviewer_ref`;
   - the owner keeps the mapping from `reviewer_ref` to person privately;
   - never put names or contact details in the scorecard.
3. **The reviewer fills, for each row:**
   - H1–H4 (yes/no);
   - A–F (1–4);
   - `decision` (accept, revise or reject);
   - `notes`.
4. **Run** `summarize`. Each language gets one verdict:

| Verdict | Meaning |
|---|---|
| `fail` | Any H "no"; an automated gate failure; a reviewed row with code failures; or a quality threshold missed |
| `incomplete` | Fewer than 15 valid reviews, fewer than 2 per subject, or invalid rows |
| `meets_thresholds` | Evidence the owner can weigh. **Not an approval.** |

**Quality thresholds** (`rubric.Thresholds`):
- every dimension mean is at least 3.0;
- at most 5 % of questions score 1 in any dimension;
- at least 80 % are accepted;
- the generator's code-rejection share is at most 20 %.

A language stays out of `DEEPTUTOR_QUESTION_DRAFTING_LANGUAGES` until it has a
`meets_thresholds` verdict for that exact model and prompt version. Existing interface
translations count for nothing. Persian must not be judged with `qwen2.5:7b-instruct`.

## 6. Provider and model matrix (facts checked 2026-10-31; nothing called)

Sources: each provider's own public documentation, fetched 2026-10-31. Pages without
a date are noted as such. "UNKNOWN" means the fact was not stated on an official
page. Nothing here is a legal opinion or a GDPR assessment.

**Repository facts:**
- Every candidate below already has a provider-registry entry and goes through the shared LLM factory.
- The drafting adapter asks for a JSON object. The factory drops that request where the capability table says unsupported: Anthropic and any `gemma` model. There, JSON relies on the prompt and the strict parser.
- Egress uses the production allowlist `DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS`. It approves nothing by default, and this phase changed nothing. Loopback local servers are allowed without listing.

| Provider / model | Existing adapter | Structured output | Languages | Privacy evidence | Egress status | Cost evidence | Qualification |
|---|---|---|---|---|---|---|---|
| OpenRouter → `google/gemma-4-26b-a4b-it:free` (current chat model) | `openrouter` | Per endpoint. Factory drops `response_format` for `gemma` | UNKNOWN for this task | One endpoint, Google AI Studio (US). Google's unpaid Gemini API terms allow content use and human review, warn against confidential data, and say EEA-facing apps may use only paid services. Whether OpenRouter's free endpoint runs under those terms: UNKNOWN. Not available via OpenRouter EU routing. | Not approved | Listed price 0/0 | **Not qualified.** The evidence does not support private learner PDFs. |
| OpenRouter, another paid model | `openrouter` | `json_schema` per endpoint; needs `require_parameters` | Model-dependent | OpenRouter keeps metadata only by default. Training and retention depend on the upstream provider. Per-request `data_collection: "deny"` and `zdr: true` are available. EU in-region only on Business/Enterprise plans. DPA incorporated by reference. New York law. | Not approved | Per model | Not evaluated |
| OpenAI API (e.g. `gpt-5-mini`) | `openai` | `json_schema` strict and `json_object` | UNKNOWN until evaluated | No training unless opted in. Abuse logs kept 30 days. ZDR or modified monitoring only on approval. EU residency (`eu.api.openai.com`) requires that approval plus an amendment. DPA available. EEA contracting entity unverified. | Not approved | `gpt-5-mini` $0.25 / $2.00 per 1M tokens in/out | Not evaluated |
| Anthropic API (e.g. `claude-haiku-5-5`) | `anthropic` | Structured outputs exist. The factory doesn't send `response_format`; JSON relies on the prompt | UNKNOWN | No training on customer content (Commercial Terms; EEA entity Anthropic Ireland). Default retention is stated differently by the docs ("not retained") and the privacy center (30 days). **No EU inference or storage option.** DPA built into the terms. | Not approved | Haiku 5.5 $0.10 / $0.50 per 1M | Not evaluated |
| Mistral AI (e.g. Mistral Small 4) | `mistral` | `json_object` and JSON schema | UNKNOWN | Paris processor. DPA incorporated. EU-only processing via `api.eu.mistral.ai` at 1.1× price (the global endpoint makes no location commitment). Pay-as-you-go may opt out of training with an admin toggle; the default is UNKNOWN. 30-day abuse retention unless ZDR, which is discretionary. | Not approved | $0.15 / $0.60 per 1M | Not evaluated |
| Azure OpenAI, EU DataZone (e.g. `gpt-5-mini`) | `azure_openai` | `json_schema` strict and JSON mode | UNKNOWN | No training without permission. DataZone EU processing stays within EU member states (Global and Batch deployments don't). Microsoft DPA. Flagged content reviewed in the EEA. Retention days UNKNOWN. Modified abuse monitoring by application. | Not approved | UNKNOWN (pricing page shows placeholders) | Not evaluated |
| Local (Ollama, vLLM, LM Studio, llama.cpp) on loopback | `ollama`, `vllm`, `lm_studio`, `llama_cpp` | JSON mode per the capability table | Model-dependent, UNKNOWN | Text stays on the machine. Ollama states it doesn't collect prompts, but may collect usage metadata; telemetry of the local binary UNKNOWN. | Allowed on loopback without listing | Hardware only | Not evaluated. No suitable model chosen; this phase installs none. |

**Not listed:**
- Gemini direct: the owner has asked for it not to be enabled.
- China-based gateways and providers: no data-processing evidence was gathered.
- Other Western gateways: no data-processing evidence was gathered.

Official sources used:
- [OpenRouter privacy](https://openrouter.ai/privacy) and [terms](https://openrouter.ai/terms) (both updated Aug 31, 2026)
- OpenRouter provider-logging, data-collection, ZDR and structured-output guides under `openrouter.ai/docs/guides/` (no date shown)
- [Google Gemini API terms](https://ai.google.dev/gemini-api/terms) (updated 2026-04-28)
- [OpenAI your-data guide](https://developers.openai.com/api/docs/guides/your-data) and [pricing](https://developers.openai.com/api/docs/pricing) (no date shown)
- [Anthropic commercial terms](https://www.anthropic.com/legal/commercial-terms) (effective Jun 17, 2025)
- [Anthropic API data retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention) and [data residency](https://platform.claude.com/docs/en/manage-claude/data-residency)
- [Anthropic privacy center](https://privacy.claude.com/en/articles/7996866) (updated Jul 1, 2026)
- [Mistral DPA](https://legal.mistral.ai/terms/data-processing-addendum) (effective Jul 27, 2026), [regional inference](https://docs.mistral.ai/inference/regional-inference), [pricing](https://docs.mistral.ai/inference/pricing), [training opt-out](https://help.mistral.ai/en/articles/455207) (updated Sep 3, 2026)
- [Azure data privacy](https://learn.microsoft.com/en-us/azure/ai-foundry/responsible-ai/openai/data-privacy) (2026-05-18) and [abuse monitoring](https://learn.microsoft.com/en-us/azure/ai-foundry/openai/concepts/abuse-monitoring) (2026-05-13)
- [Ollama FAQ](https://docs.ollama.com/faq) and [privacy](https://ollama.com/privacy)

**Conflicts to settle in writing before any contract:**
- Anthropic's two statements on default retention.
- Mistral's "EU by default" help article versus its regional-inference page.

**Points not verified:** OpenAI's DPA entity and signing flow, and Azure prices and
abuse-log retention. These come from search snippets or pages that wouldn't load.

## 7. Data-processing assessment (fill one per candidate; owner signs)

Learner PDF passages are a separate processing purpose from general chat. A provider
approved for chat is not approved for this feature.

| Item | Evidence required |
|---|---|
| Provider, legal entity and exact model id | Contract and model id, matching `DEEPTUTOR_QUESTION_DRAFTING_APPROVED_MODEL` |
| Data processing terms | Signed or incorporated DPA (GDPR art. 28); SCCs where data leaves the EEA |
| Retention | Default days for prompts and outputs and for abuse logs; ZDR status (approved or not) |
| Training use | Off by default or opted out, with proof (screenshot or contract clause) |
| Region and jurisdiction | Processing and storage region; endpoint used (e.g. EU endpoint or DataZone); governing law |
| Subprocessors | List and change notice; for a gateway, the upstream provider actually serving the model |
| Deletion | How content is deleted on request and at contract end |
| Logging and telemetry | Provider-side and gateway-side logging switches, and their settings |
| Customer content | Uploaded passages classed as customer content and not used for anything else |
| Suitability | Owner's or counsel's conclusion for adult learners' private documents. Not inferred from HTTPS or a marketing page. |

## 8. Operational limits (enforced and tested)

| Limit | Value | Where |
|---|---|---|
| Source pages per request | 1–3 | `MAX_PAGES` |
| Source text sent | ≤ 12,000 characters (plus a ≤ 1,000-character highlighted passage) | `MAX_SOURCE_CHARS`, `MAX_FOCUS_CHARS` |
| Questions per request | ≤ 5 (larger requests are clamped) | `MAX_QUESTIONS` |
| Output | `max_tokens` 4,000 requested; responses over 60,000 characters refused (`output_too_large`) | `MAX_OUTPUT_TOKENS`, `MAX_RAW_OUTPUT` |
| Timeout | 90 s, then the call is cancelled (`generation_timeout`) | `GENERATION_TIMEOUT_SECONDS` |
| Retries | 1 inside the shared factory; a learner retry reuses the request id and counts against the budget | `PROVIDER_MAX_RETRIES` |
| Per-account budget | 10 per hour and 30 per day by default; operator-set up to 30 and 45 (`DEEPTUTOR_QUESTION_DRAFTING_HOURLY_LIMIT`, `..._DAILY_LIMIT`). Counts stored requests, retried failures and cancelled calls. HTTP 429 `rate_limited`. | `generation_limits()` |
| Concurrency | One generation at a time per account **per process** (`generation_in_progress`); a multi-worker deployment can run one per worker | `_active_generations` |
| Open drafts | ≤ 60 per learning path (`draft_limit`) | `MAX_OPEN_DRAFTS_PER_PATH` |
| Review window | An open draft untouched for 30 days expires and can't be approved (`draft_expired`) | `DRAFT_REVIEW_DAYS` |
| Retention | Rejected, stale and expired drafts, and drafts of retired items, are removed 30 days after their last change. Closed records capped at 100 per path; request records at 50 and 30 days. | `prune_drafts` |
| Idempotency | Same request id → same drafts, no new call. Approving twice → the same item. | unchanged |

**What cleanup removes:** only draft and request records, during an ordinary draft
write. There is no background job. It never removes a practice item, attempt,
evidence record, mastery value or review state. Approved drafts of published items
are kept as the item's provenance.

**Budget accounting:**
- The budget counts across all paths in the account's workspace.
- Cancelled calls are remembered in-process for 24 hours, so a restart forgets them. This is a documented limitation.
- The shared factory's per-provider traffic controller still applies underneath.
- No second global rate limiter was added.
- The one-active-request guard is a module-level set and the cancelled-attempt
  memory is a module-level dict, so both are per process. The stored batch
  history behind the hourly and daily budget is shared by every worker, but the
  check itself is not atomic across processes: with more than one worker the
  effective limit can reach workers × limit and the concurrency guard is not
  enforced at all. These limits are therefore not globally enforced; see
  `AI_QUESTION_DRAFTING_PRE_PILOT_AUDIT.md` §5.

## 9. Adapter contract and source coverage

**Adapter contract:** `ConfiguredLLMGenerator` is the only real generator.
- It takes one configuration snapshot and refuses if the model isn't the approved one (`approved_model_mismatch`). The request therefore cannot go to a model switched mid-flight.
- It calls `complete_with_config` with the system prompt, user prompt, `max_retries=1`, a JSON response format and `max_tokens`.
- It has no tools, messages, images or overrides, and no fallback.
- Errors are reduced to content-free codes. Only the exception type is logged:
  - `generation_timeout`
  - `provider_rate_limited`
  - `source_too_long`
  - `provider_unavailable`
  - `provider_not_permitted` (an egress denial)
  - `generation_error`

**What the adapter cannot reach:**
- mastery or review scheduling;
- user administration;
- files beyond the text the service resolved;
- egress policy;
- secrets.

Only `question_drafting` combines source, generator and validator.

**Source coverage:**

| Source | Status |
|---|---|
| Knowledge-base PDF pages | **Supported.** Server-resolved, access-checked, digest-pinned. |
| Notebook block inside a clip that links to one KB PDF page | **Supported.** The link is the provenance. |
| Notebook text without a verified link | **Ineligible by design** (`source_no_provenance`). No provenance is inferred. |
| Reading Library material | **Compatible but not added.** `reading.references` already resolves `material_id` + `revision` + `locator` with `learning_material_allowed` and revision-pinned text. Practice citations (`practice_authoring.build_citation`) only model KB PDF pages, so adding it needs a reading citation type in the practice model, its status and preview, and approval re-resolution. That is a cross-module change for a later phase. |
| Removed Courses, web pages, chat history | Not supported. No canonical, version-pinned source. |

## 10. Owner decisions required before activation

1. **Provider and exact model id.** Pick one candidate from §6, or none. If it's reached through a gateway, also pin the upstream provider and its data policy.
2. **Data processing.** Complete and sign §7 for that provider: DPA, region and endpoint, retention or ZDR, training opt-out.
3. **Egress.** Add `llm:<provider>` (e.g. `llm:mistral`) to `DEEPTUTOR_APPROVED_EXTERNAL_PROVIDERS` through the normal security review. Not needed for a loopback local server.
4. **Evaluation.**
   - Run `approved` on the synthetic corpus.
   - Have each intended language reviewed under §5.
   - Keep the `summarize` output with the approval record.
5. **Languages.** List only the languages with `meets_thresholds` in `DEEPTUTOR_QUESTION_DRAFTING_LANGUAGES`. A sensible first set is whatever passes; there is no default.
6. **Budget.** Keep or lower the per-account hourly and daily limits.
7. **Activate.** Set the provider, approved model and languages variables, then restart. Confirm `GET /api/mastery-paths/practice/drafting/status`.
8. **Re-evaluate on any change** of model, prompt version (`question-draft-prompt.v1`), schema version or provider terms. Changing the model already disables drafting.

Human approval stays mandatory in every case. Nothing auto-publishes.
