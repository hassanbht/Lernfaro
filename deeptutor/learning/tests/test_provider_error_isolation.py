"""Provider error isolation (Phase 4.46).

The Phase 4.45 conformance suite proved the adapter talks to a real HTTP
boundary. This suite proves the *failure* boundary: a provider error body never
becomes application content, never reaches an exception message, a log, an API
payload or a persisted artifact, while the failure stays classifiable and the
public feature codes stay compatible.

Everything runs against the loopback mock, which deliberately puts a key, a
bearer, an email, a learner id, a source fragment and a prompt fragment into
every error body. If any of them appear downstream, these tests fail.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from loguru import logger as loguru_logger
import pymupdf
import pytest

from deeptutor.learning import question_drafting as drafting
from deeptutor.learning.service import LearningService
from deeptutor.learning.storage import LearningStore
from deeptutor.learning.tests.mock_provider import (
    API_KEY,
    LEAK_CANARIES,
    MODEL,
    MockProvider,
)
from deeptutor.learning.tests.test_practice import PATH, _make_path
from deeptutor.services.llm.config import LLMConfig
from deeptutor.services.llm.exceptions import (
    LLMAPIError,
    LLMAuthenticationError,
    LLMError,
    LLMRateLimitError,
    LLMTimeoutError,
)
from deeptutor.services.llm.factory import complete_with_config
from deeptutor.services.llm.provider_factory import build_isolated_provider

PRACTICE_PAGES = [
    "Photosynthesis happens in the chloroplast of a plant cell. "
    "Light energy is captured by chlorophyll pigments.",
    "The Krebs cycle runs in the mitochondrial matrix of the cell. "
    "It releases carbon dioxide as each acetyl group is oxidised.",
]

#: status, internal category, public feature code, observed attempts, exception
STATUS_MATRIX = [
    (400, "provider_rejected_request", "generation_error", 1, LLMAPIError),
    (401, "provider_authentication", "provider_unavailable", 1, LLMAuthenticationError),
    (403, "provider_permission", "provider_unavailable", 1, LLMAuthenticationError),
    (408, "provider_timeout", "generation_timeout", 1, LLMTimeoutError),
    (429, "provider_rate_limit", "provider_rate_limited", 2, LLMRateLimitError),
    (500, "provider_server_error", "generation_error", 1, LLMAPIError),
    (502, "provider_server_error", "generation_error", 1, LLMAPIError),
    (503, "provider_server_error", "generation_error", 1, LLMAPIError),
    (504, "provider_timeout", "generation_timeout", 1, LLMTimeoutError),
]


def _write_pdf(path: Path, pages: list[str]) -> None:
    document = pymupdf.open()
    for text in pages:
        page = document.new_page()
        page.insert_text((72, 72), text, fontsize=11)
    document.save(path)
    document.close()


def assert_no_canary(value: object) -> None:
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, default=str)
    for canary in LEAK_CANARIES:
        assert canary not in value, f"provider content leaked: {canary!r}"


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch):
    for name in (
        drafting.PROVIDER_ENV,
        drafting.APPROVED_MODEL_ENV,
        drafting.APPROVED_LANGUAGES_ENV,
        "ENVIRONMENT",
    ):
        monkeypatch.delenv(name, raising=False)
    drafting.set_generator_override(None)
    drafting._active_generations.clear()
    drafting._unstored_attempts.clear()
    yield
    drafting.set_generator_override(None)


@pytest.fixture
def mock() -> MockProvider:
    server = MockProvider().start()
    try:
        yield server
    finally:
        server.stop()


@pytest.fixture
def config(mock, tmp_path) -> LLMConfig:
    # The metrics ledger needs a bound identity; a temp file keeps the run quiet.
    return LLMConfig(
        model=MODEL,
        api_key=API_KEY,
        base_url=mock.base_url,
        binding="openai",
        provider_name="openai",
    )


@pytest.fixture
def configured(monkeypatch, config, tmp_path) -> None:
    monkeypatch.setattr("deeptutor.services.llm.get_llm_config", lambda: config)
    monkeypatch.setattr(
        "deeptutor.services.llm.usage_ledger.ledger_path", lambda: tmp_path / "usage.sqlite3"
    )
    monkeypatch.setenv(drafting.PROVIDER_ENV, drafting.CONFIGURED_LLM_PROVIDER_ID)
    monkeypatch.setenv(drafting.APPROVED_MODEL_ENV, MODEL)
    monkeypatch.setenv(drafting.APPROVED_LANGUAGES_ENV, "en")


@pytest.fixture
def practice_service(tmp_path) -> LearningService:
    service = LearningService(LearningStore(root=tmp_path / "store"))
    _make_path(service, {"kp1": "m1"})
    return service


@pytest.fixture
def practice_pdf(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "notes.pdf"
    _write_pdf(path, PRACTICE_PAGES)

    def resolve(kb_ref: str, document_key: str):
        if kb_ref == "kb1" and document_key == "notes.pdf" and path.exists():
            return path
        return None

    monkeypatch.setattr("deeptutor.multi_user.knowledge_access.resolve_kb_document_path", resolve)
    return path


def _generate(service, *, request_id: str = "req-446-1") -> dict:
    return asyncio.run(
        drafting.generate_drafts(
            service,
            path_id=PATH,
            objective_id="kp1",
            language="en",
            count=2,
            request_id=request_id,
            resolve_source=lambda: drafting.resolve_pdf_pages("kb1", "notes.pdf", [1, 2]),
        )
    )


# ---------------------------------------------------------------------------
# Low-level boundary
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("status", "category", "public_code", "attempts", "error_type"), STATUS_MATRIX)
def test_error_response_carries_no_provider_content(
    status, category, public_code, attempts, error_type, mock, config
):
    mock.mode = f"http_{status}"
    provider = build_isolated_provider(config)

    async def _call():
        try:
            return await provider.chat_with_retry(
                messages=[{"role": "user", "content": "hi"}],
                model=MODEL,
                retry_delays=[],
            )
        finally:
            await provider.aclose()

    response = asyncio.run(_call())

    assert response.finish_reason == "error"
    # ``content`` is reserved for successful completion text.
    assert response.content is None
    assert response.error_status == status
    assert response.error_category == category
    assert_no_canary(response.error_category)
    assert_no_canary(response.error_hint)


@pytest.mark.parametrize(("status", "category", "public_code", "attempts", "error_type"), STATUS_MATRIX)
def test_factory_raises_a_classified_unchained_error(
    status, category, public_code, attempts, error_type, mock, config
):
    mock.mode = f"http_{status}"

    with pytest.raises(LLMError) as caught:
        asyncio.run(complete_with_config(config, "hi", max_retries=1, retry_delay=0))

    error = caught.value
    assert isinstance(error, error_type)
    assert error.provider_category == category
    assert error.http_status == status
    # Attempt counts are the preserved policy, measured not assumed.
    assert len(mock.requests) == attempts
    # No provider text in any rendered form, and no chain to the SDK exception.
    for rendered in (str(error), repr(error), str(error.args), error.error_hint):
        assert_no_canary(rendered)
    assert error.__cause__ is None
    assert error.__suppress_context__ is True


def test_a_refused_connection_is_classified_without_text(mock, config):
    mock.stop()

    with pytest.raises(LLMError) as caught:
        asyncio.run(complete_with_config(config, "hi", max_retries=0))

    error = caught.value
    assert error.provider_category == "provider_connection"
    assert_no_canary(str(error))
    assert error.__suppress_context__ is True


# ---------------------------------------------------------------------------
# Feature boundary: public codes, usage, logs, artifacts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("status", "category", "public_code", "attempts", "error_type"), STATUS_MATRIX)
def test_feature_keeps_public_code_and_records_internal_category(
    status, category, public_code, attempts, error_type, configured, practice_service, practice_pdf, mock
):
    mock.mode = f"http_{status}"

    result = _generate(practice_service)

    assert result["batch"]["status"] == "generation_failed"
    assert result["batch"]["error_code"] == public_code
    assert result["drafts"] == []
    usage = result["generation_usage"]
    assert usage["provider_category"] == category
    assert usage["http_status"] == status
    assert usage["error_category"] == public_code
    assert_no_canary(result)
    assert practice_service.store.load(PATH).question_drafts == []


def test_canaries_never_reach_logs_or_persisted_artifacts(
    configured, practice_service, practice_pdf, mock, tmp_path
):
    records: list[str] = []
    sink_id = loguru_logger.add(lambda message: records.append(str(message)), level="DEBUG")
    mock.mode = "http_500"
    try:
        result = _generate(practice_service)
    finally:
        loguru_logger.remove(sink_id)

    assert result["batch"]["status"] == "generation_failed"
    assert_no_canary("\n".join(records))
    for path in (tmp_path / "store").rglob("*"):
        if path.is_file():
            assert_no_canary(path.read_bytes().decode("utf-8", errors="ignore"))


def test_a_timed_out_request_is_bounded_and_publicly_unchanged(
    configured, practice_service, practice_pdf, mock, monkeypatch
):
    mock.delay_seconds = 5.0
    monkeypatch.setattr(drafting, "GENERATION_TIMEOUT_SECONDS", 0.2)

    result = _generate(practice_service)

    assert result["batch"]["status"] == "generation_failed"
    assert result["batch"]["error_code"] == "generation_timeout"
    # The contract's own timeout is not a provider HTTP failure: no invented
    # provider category or status is recorded for it.
    assert result["generation_usage"]["provider_category"] == ""
    assert result["generation_usage"]["http_status"] is None
    assert practice_service.store.load(PATH).question_drafts == []


def test_authentication_and_malformed_responses_are_not_retried(
    configured, practice_service, practice_pdf, mock
):
    mock.mode = "http_401"
    _generate(practice_service, request_id="req-446-auth")
    assert len(mock.requests) == 1

    mock.mode = "invalid_json"
    mock.requests.clear()
    _generate(practice_service, request_id="req-446-json")
    assert len(mock.requests) == 1


def test_a_failed_request_never_creates_a_learning_artifact(
    configured, practice_service, practice_pdf, mock
):
    mock.mode = "http_503"

    for request_id in ("req-446-fail-1", "req-446-fail-2"):
        result = _generate(practice_service, request_id=request_id)
        assert result["batch"]["status"] == "generation_failed"
        assert result["drafts"] == []

    progress = practice_service.store.load(PATH)
    assert progress.question_drafts == []
    assert progress.practice_items == []
    assert progress.quiz_attempts == []
