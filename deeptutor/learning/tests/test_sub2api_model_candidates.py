"""The owner-reported Sub2API models stay candidates with honest metadata."""

from deeptutor.services.config.sub2api_model_candidates import (
    SUB2API_OWNER_MODELS,
    SUB2API_PROVIDER_NAME,
    qualify_sub2api_candidate,
    sub2api_model_candidate,
    sub2api_model_candidates,
)

EXPECTED = [
    "gpt-6",
    "gpt-6-astra",
    "gpt-6-sol",
    "gpt-6-luna",
    "gpt-6.1-sol",
    "gpt-6.1-terra",
    "gpt-6.2-sol",
    "gpt-6.2-astra",
    "gpt-5.6",
    "gpt-5.6-sol",
    "gpt-5.6-terra",
    "gpt-5.6-luna",
]


def test_lists_exactly_the_twelve_owner_reported_models():
    assert list(SUB2API_OWNER_MODELS) == EXPECTED
    assert [c.model for c in sub2api_model_candidates()] == EXPECTED


def test_candidates_claim_no_unverified_capability() -> None:
    for candidate in sub2api_model_candidates():
        public = candidate.public_dict()
        assert public["provider"] == SUB2API_PROVIDER_NAME
        assert public["qualification"] == "owner_reported"
        assert public["discovery"] == "not_verified"
        assert set(public["protocols"].values()) == {"unknown"}
        assert public["streaming"] == public["tools"] == "unknown"
        assert public["json_output"] == public["strict_json_schema"] == "unknown"
        assert public["reasoning_controls"] == public["usage_reporting"] == "unknown"
        assert public["pricing"] == public["context_window"] == "unknown"
        assert "token" not in repr(public).lower()


def test_qualification_records_only_observed_fields() -> None:
    qualified = qualify_sub2api_candidate(
        "gpt-6-sol",
        discovery="discovered",
        streaming="supported",
        verified_at="2026-12-02T00:00:00Z",
        evidence="owner roster",
    )
    assert qualified.discovery == "discovered"
    assert qualified.streaming == "supported"
    assert qualified.tools == "unknown"
    assert sub2api_model_candidate("gpt-6-sol") is not None
    assert sub2api_model_candidate("nope") is None
