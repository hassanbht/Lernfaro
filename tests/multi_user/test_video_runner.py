"""Media runner: capability and price gates, one submission, validated artifact.

These are unit tests. The provider is a fake callable, so nothing is rendered and
nothing is charged; what they prove is the decision layer — an ungrounded scene,
a missing model, an unverified price or an over-budget clip stops *before* a
paid request, a failed render leaves no file behind, and only bytes that pass
container validation are published.
"""

from __future__ import annotations

import asyncio
import hashlib
import pathlib

from deeptutor.services.generation_http import GenerationProviderError
from deeptutor.services.media.assembly import MediaTools
from deeptutor.services.media.video_runner import (
    MAX_CLIP_COST_USD,
    build_clip_request,
    run_clip_job,
)
from deeptutor.services.videogen.config import VideogenConfig
from tests.fixtures.synthetic_media import mp4_bytes

MODEL = "x-ai/grok-imagine-video-1.5-lite"
NO_TOOLS = MediaTools(ffmpeg=None, ffprobe=None)


def _plan(*, support: str = "supported", seconds: int = 2) -> dict:
    return {
        "segments": [
            {
                "segment_id": "seg_01",
                "support": support,
                "narration": "گیاهان با نور خورشید غذا می‌سازند.",
                "visual_direction": "diagramAndDefinition",
                "estimated_seconds": seconds,
                "sources": [{"source_sid": "src_1"}],
            },
            {
                "segment_id": "seg_02",
                "support": "unsupported",
                "narration": "",
                "visual_direction": "",
                "estimated_seconds": 0,
                "sources": [],
            },
        ]
    }


def _catalog(price: str | None = "2", model: str = MODEL) -> dict:
    skus = {} if price is None else {"cents_per_video_output_second_480p": price}
    return {"data": [{"id": model, "pricing_skus": skus}]}


def _config(**overrides) -> VideogenConfig:
    settings = {
        "model": MODEL,
        "provider_name": "openrouter",
        "adapter": "openrouter_video",
        "api_key": "test-key-not-a-secret",
        "base_url": "https://openrouter.ai/api/v1",
        "resolution": "480p",
        "duration": "2",
        "poll_interval": 0.01,
        "poll_timeout": 2,
    }
    settings.update(overrides)
    return VideogenConfig(**settings)


class _Generator:
    def __init__(self, payload: bytes | None = None, error: Exception | None = None) -> None:
        self.payload = mp4_bytes(seconds=2) if payload is None else payload
        self.error = error
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, prompt: str, config: VideogenConfig):
        self.calls.append((prompt, config.model))
        if self.error is not None:
            raise self.error
        return self.payload, "video/mp4"


def _run(tmp_path: pathlib.Path, **kwargs):
    destination = kwargs.pop("destination", tmp_path / "media" / "video.mp4")
    return asyncio.run(
        run_clip_job(
            destination=destination,
            tools=NO_TOOLS,
            **kwargs,
        )
    )


def test_ungrounded_script_is_blocked_before_any_request(tmp_path) -> None:
    generator = _Generator()
    outcome = _run(
        tmp_path,
        plan=_plan(support="unsupported"),
        config=_config(),
        generate=generator,
        catalog=_catalog(),
    )
    assert outcome.status == "blocked"
    assert outcome.reason_key == "noGroundedScene"
    assert generator.calls == []


def test_missing_profile_is_blocked(tmp_path) -> None:
    outcome = _run(tmp_path, plan=_plan(), config=None, generate=_Generator(), catalog=_catalog())
    assert outcome.status == "blocked"
    assert outcome.reason_key == "providerNotConfigured"


def test_model_absent_from_the_live_catalog_is_never_submitted(tmp_path) -> None:
    generator = _Generator()
    outcome = _run(
        tmp_path,
        plan=_plan(),
        config=_config(),
        generate=generator,
        catalog=_catalog(model="some/other-model"),
    )
    assert outcome.reason_key == "modelNotAvailable"
    assert generator.calls == [], "an unknown model must not be submitted"


def test_unpublished_price_is_blocked(tmp_path) -> None:
    generator = _Generator()
    outcome = _run(
        tmp_path,
        plan=_plan(),
        config=_config(),
        generate=generator,
        catalog=_catalog(price=None),
    )
    assert outcome.reason_key == "priceUnverified"
    assert generator.calls == []


def test_clip_above_the_ceiling_is_blocked_before_submission(tmp_path) -> None:
    generator = _Generator()
    outcome = _run(
        tmp_path,
        plan=_plan(seconds=15),
        config=_config(),
        generate=generator,
        catalog=_catalog(price="200"),  # $2/second → $30 for 15s
    )
    assert outcome.reason_key == "budgetExceeded"
    assert outcome.estimate["estimated_cost_usd"] == 30.0
    assert generator.calls == []


def test_successful_render_publishes_a_hashable_artifact(tmp_path) -> None:
    generator = _Generator()
    outcome = _run(
        tmp_path,
        plan=_plan(),
        config=_config(),
        generate=generator,
        catalog=_catalog(),
    )
    assert outcome.status == "ready", outcome.detail
    assert len(generator.calls) == 1, "exactly one submission"
    assert outcome.clip_only is True
    assert outcome.estimate["estimated_cost_usd"] == round(0.02 * 2, 4)
    artifact = outcome.artifact or {}
    destination = tmp_path / "media" / "video.mp4"
    assert destination.is_file()
    assert artifact["size_bytes"] == destination.stat().st_size
    assert artifact["sha256"] == hashlib.sha256(destination.read_bytes()).hexdigest()
    assert artifact["duration_seconds"] == 2.0
    assert artifact["validation_level"] == "container"
    assert artifact["streams_verified"] is False
    assert artifact["source_ids"] == ["src_1"]


def test_provider_failure_leaves_no_file_and_reports_the_reason(tmp_path) -> None:
    generator = _Generator(error=GenerationProviderError("Video task failed: prompt rejected"))
    outcome = _run(
        tmp_path,
        plan=_plan(),
        config=_config(),
        generate=generator,
        catalog=_catalog(),
    )
    assert outcome.status == "failed"
    assert outcome.reason_key == "providerFailed"
    assert "prompt rejected" in outcome.detail
    assert not (tmp_path / "media" / "video.mp4").exists()
    assert not list((tmp_path / "media").glob("*.partial")), "no partial file survives"


def test_non_video_bytes_are_rejected_and_not_published(tmp_path) -> None:
    generator = _Generator(payload=b"<html>gateway error</html>")
    outcome = _run(
        tmp_path,
        plan=_plan(),
        config=_config(),
        generate=generator,
        catalog=_catalog(),
    )
    assert outcome.status == "failed"
    assert outcome.reason_key == "invalidArtifact"
    assert not (tmp_path / "media" / "video.mp4").exists(), "an invalid file must not be published"


def test_empty_response_is_not_treated_as_a_video(tmp_path) -> None:
    generator = _Generator(payload=b"")
    outcome = _run(
        tmp_path,
        plan=_plan(),
        config=_config(),
        generate=generator,
        catalog=_catalog(),
    )
    assert outcome.reason_key == "emptyArtifact"
    assert not (tmp_path / "media" / "video.mp4").exists()


def test_clip_request_is_bounded_and_grounded() -> None:
    request = build_clip_request(_plan(seconds=90))
    assert request.segment_id == "seg_01"
    assert request.seconds == 15, "a long scene is capped rather than sent out of range"
    assert request.source_ids == ("src_1",)
    assert "گیاهان" in request.prompt
    assert request.max_cost_usd == MAX_CLIP_COST_USD
