"""The seven-suite gate contract (Phase 4.43.7 / 4.53).

These tests guard the registry itself, because a suite that silently disappears
from the manifest is a gate that quietly stops testing something:

* the checked-in manifest is valid and names exactly the seven mandatory suites;
* the validator rejects the mistakes that shrink a gate (duplicate id, missing
  spec, duplicate target, unknown key);
* a suite result only counts as passed when Playwright actually ran tests, and
  a subset run is never presented as the full seven-suite gate.
"""

from __future__ import annotations

import copy
import json

import pytest

from tests.e2e_fixtures import live_suites

MANDATORY_IDS = [
    "authentication",
    "tutor-practice",
    "source-to-course-adaptive",
    "mastery-progression",
    "course-factory-practice-authoring",
    "chat-practice",
    "onboarding",
]


@pytest.fixture
def manifest() -> dict:
    return live_suites.load_manifest()


def _stats(expected: int, unexpected: int = 0, skipped: int = 0, flaky: int = 0) -> dict:
    return {
        "stats": {
            "expected": expected,
            "unexpected": unexpected,
            "skipped": skipped,
            "flaky": flaky,
        }
    }


def _row(tmp_path, suite_id: str, *, exit_code: int = 0, stats: dict | None = None) -> dict:
    result = tmp_path / f"{suite_id}.json"
    if stats is not None:
        result.write_text(json.dumps(stats), encoding="utf-8")
    return {
        "id": suite_id,
        "name": suite_id,
        "mandatory": True,
        "exit_code": exit_code,
        "duration_seconds": 3,
        "result_json": str(result),
        "log": str(tmp_path / f"{suite_id}.log"),
        "evidence": "",
    }


def _summary(manifest: dict, tmp_path, rows: list[dict], gate: str = "full") -> dict:
    return live_suites.build_summary(
        manifest=manifest,
        rows=rows,
        meta={"run_id": "test-run"},
        gate=gate,
    )


# ── registry ─────────────────────────────────────────────────────────────


def test_checked_in_manifest_is_valid(manifest):
    assert live_suites.validate_manifest(manifest) == []


def test_manifest_declares_exactly_the_seven_mandatory_suites(manifest):
    assert [suite["id"] for suite in live_suites.mandatory_suites(manifest)] == MANDATORY_IDS


def test_every_mandatory_suite_has_its_own_playwright_target(manifest):
    targets = [live_suites.playwright_target(suite) for suite in manifest["suites"]]
    assert len(set(targets)) == len(targets)


def test_duplicate_suite_id_is_rejected(manifest):
    broken = copy.deepcopy(manifest)
    broken["suites"][1]["id"] = broken["suites"][0]["id"]
    errors = live_suites.validate_manifest(broken)
    assert any("duplicates suites[0]" in error for error in errors)


def test_missing_spec_file_is_rejected(manifest):
    broken = copy.deepcopy(manifest)
    broken["suites"][0]["playwright"]["spec"] = "tests/e2e-live/does-not-exist.live.ts"
    errors = live_suites.validate_manifest(broken)
    assert any("does not exist" in error for error in errors)


def test_duplicate_target_is_rejected(manifest):
    broken = copy.deepcopy(manifest)
    broken["suites"][2]["playwright"]["spec"] = broken["suites"][1]["playwright"]["spec"]
    errors = live_suites.validate_manifest(broken)
    assert any("is also used by" in error for error in errors)


def test_unknown_suite_key_is_rejected(manifest):
    broken = copy.deepcopy(manifest)
    broken["suites"][0]["skip"] = True
    errors = live_suites.validate_manifest(broken)
    assert any("unknown key 'skip'" in error for error in errors)


def test_config_and_project_spec_are_mutually_exclusive(manifest):
    broken = copy.deepcopy(manifest)
    broken["suites"][0]["playwright"]["config"] = "playwright.chat-practice.config.ts"
    errors = live_suites.validate_manifest(broken)
    assert any("not both" in error for error in errors)


def test_playwright_target_derives_from_the_registry(manifest):
    by_id = {suite["id"]: suite for suite in manifest["suites"]}
    assert live_suites.playwright_target(by_id["authentication"]) == (
        "--project=live-e2e tests/e2e-live/authentication.live.ts"
    )
    assert live_suites.playwright_target(by_id["chat-practice"]) == (
        "--config=playwright.chat-practice.config.ts"
    )


def test_shell_row_carries_the_mandatory_flag(manifest):
    by_id = {suite["id"]: suite for suite in manifest["suites"]}
    assert live_suites.suite_row(by_id["chat-practice"]).startswith("chat-practice|")
    assert live_suites.suite_row(by_id["chat-practice"]).split("|")[2] == "1"


# ── results ──────────────────────────────────────────────────────────────


def test_counts_come_from_the_playwright_report(manifest, tmp_path):
    rows = [
        _row(tmp_path, suite_id, stats=_stats(9))
        for suite_id in MANDATORY_IDS
    ]
    summary = _summary(manifest, tmp_path, rows)
    assert summary["result"] == "passed"
    assert summary["passed_suites"] == 7
    assert summary["totals"] == {"tests": 63, "passed": 63, "failed": 0, "skipped": 0}


def test_missing_report_is_an_infrastructure_failure(manifest, tmp_path):
    summary = _summary(manifest, tmp_path, [_row(tmp_path, MANDATORY_IDS[0])])
    (suite,) = summary["suites"]
    assert suite["result"] == "infrastructure"
    assert "report" in suite["report_error"]
    assert summary["result"] == "failed"


def test_an_all_skipped_suite_is_not_a_pass(manifest, tmp_path):
    summary = _summary(
        manifest, tmp_path, [_row(tmp_path, MANDATORY_IDS[0], stats=_stats(0, skipped=4))]
    )
    (suite,) = summary["suites"]
    assert suite["result"] == "skipped"
    assert summary["result"] == "failed"


def test_unexpected_tests_fail_even_with_a_zero_exit(manifest, tmp_path):
    summary = _summary(
        manifest, tmp_path, [_row(tmp_path, MANDATORY_IDS[0], stats=_stats(8, unexpected=1))]
    )
    assert summary["suites"][0]["result"] == "failed"


def test_retried_green_test_is_still_a_failure(manifest, tmp_path):
    summary = _summary(
        manifest, tmp_path, [_row(tmp_path, MANDATORY_IDS[0], stats=_stats(9, flaky=1))]
    )
    assert summary["suites"][0]["result"] == "failed"


def test_subset_run_is_not_a_full_gate(manifest, tmp_path):
    summary = _summary(
        manifest,
        tmp_path,
        [_row(tmp_path, MANDATORY_IDS[0], stats=_stats(4))],
        gate="subset",
    )
    assert summary["gate"] == "subset"
    assert summary["result"] == "subset"
    assert summary["executed_suites"] == 1
    assert summary["missing_mandatory_suites"] == MANDATORY_IDS[1:]


def test_missing_mandatory_suite_blocks_the_gate(manifest, tmp_path):
    rows = [_row(tmp_path, suite_id, stats=_stats(1)) for suite_id in MANDATORY_IDS[:-1]]
    summary = _summary(manifest, tmp_path, rows)
    assert summary["result"] == "failed"
    assert summary["missing_mandatory_suites"] == [MANDATORY_IDS[-1]]


def test_markdown_reports_the_gate_from_the_json(manifest, tmp_path):
    full = _summary(
        manifest,
        tmp_path,
        [_row(tmp_path, suite_id, stats=_stats(9)) for suite_id in MANDATORY_IDS],
    )
    full_markdown = live_suites.render_markdown(full)
    assert full["result"] == "passed"
    assert "7/7 suites passed" in full_markdown
    assert "remains NOT VERIFIED" in full_markdown
    assert "Subset run" not in full_markdown
    summary = _summary(
        manifest, tmp_path, [_row(tmp_path, MANDATORY_IDS[0], stats=_stats(4))]
    )
    markdown = live_suites.render_markdown(summary)
    assert "Gate failed" in markdown

