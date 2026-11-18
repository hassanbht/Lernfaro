"""The canonical live-suite registry and result report (Phase 4.43.7).

Three consumers must agree on which suites the acceptance gate runs, and only
this module decides:

* ``scripts/e2e/run_live_acceptance.sh`` reads :data:`MANIFEST_PATH` through
  ``--shell`` and never keeps a suite list of its own;
* the same script calls ``report`` to write the machine-readable
  ``live-acceptance-summary.json`` and the Markdown job summary;
* the GitHub Actions live job invokes the runner, so it has no YAML copy of the
  list either.

``validate`` (also run by ``tests/e2e_fixtures/test_live_suites.py``) fails
closed on the mistakes that would quietly shrink the gate: a duplicate ID, a
missing spec or config, an unknown key, or a target path that is not a plain
repository-relative path.

Test counts are never hardcoded. They come from the Playwright JSON reporter's
per-run ``stats`` block; a suite with no readable report is an infrastructure
failure, not a pass.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tests.e2e_fixtures.paths import repo_root

SCHEMA_VERSION = 1
MANIFEST_PATH = repo_root() / "scripts" / "e2e" / "live-suite-manifest.json"
WEB_ROOT = repo_root() / "web"
EVIDENCE_ROOT = repo_root() / "docs-for-user" / "e2e-evidence" / "phase-4-41"

_TOP_KEYS = {"schema_version", "description", "defaults", "suites"}
_DEFAULT_KEYS = {"api_port", "web_port"}
_SUITE_KEYS = {"id", "name", "mandatory", "playwright", "requires"}
_PLAYWRIGHT_KEYS = {"project", "spec", "config"}
_SUITE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_TARGET = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
_REQUIRES = {"backend", "frontend"}


class ManifestError(ValueError):
    """The registry is not safe to execute."""


def _unknown(mapping: dict[str, Any], allowed: set[str], where: str) -> list[str]:
    return [f"{where}: unknown key {key!r}" for key in sorted(set(mapping) - allowed)]


def load_manifest(path: Path | str | None = None) -> dict[str, Any]:
    """Parse the registry. Raises :class:`ManifestError` with every problem found."""

    manifest_path = Path(path) if path is not None else MANIFEST_PATH
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ManifestError(f"cannot read {manifest_path}: {exc}") from exc
    except ValueError as exc:
        raise ManifestError(f"{manifest_path} is not valid JSON: {exc}") from exc
    errors = validate_manifest(payload, path=manifest_path)
    if errors:
        raise ManifestError("\n".join(errors))
    return payload


def _resolve_target(value: str) -> Path:
    return (WEB_ROOT / value).resolve()


def validate_manifest(payload: Any, *, path: Path | str | None = None) -> list[str]:
    """Every reason this registry cannot run the six-suite gate.

    ``path`` only changes the message prefix; target existence is always checked
    against the real ``web/`` directory so a test copy under ``tmp_path`` still
    validates the checked-in spec paths.
    """

    where = str(path) if path is not None else str(MANIFEST_PATH)
    errors: list[str] = []
    if not isinstance(payload, dict):
        return [f"{where}: the manifest must be a JSON object"]

    errors.extend(_unknown(payload, _TOP_KEYS, where))
    if payload.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"{where}: schema_version must be {SCHEMA_VERSION}")

    defaults = payload.get("defaults", {})
    if not isinstance(defaults, dict):
        errors.append(f"{where}: defaults must be an object")
    else:
        errors.extend(_unknown(defaults, _DEFAULT_KEYS, f"{where}.defaults"))
        for key, value in defaults.items():
            if not isinstance(value, int) or isinstance(value, bool) or not 0 < value < 65536:
                errors.append(f"{where}.defaults.{key} must be a TCP port number")

    suites = payload.get("suites")
    if not isinstance(suites, list) or not suites:
        errors.append(f"{where}: suites must be a non-empty array")
        return errors

    seen_ids: dict[str, int] = {}
    seen_targets: dict[Path, str] = {}
    mandatory = 0
    for index, suite in enumerate(suites):
        label = f"{where}.suites[{index}]"
        if not isinstance(suite, dict):
            errors.append(f"{label}: must be an object")
            continue
        errors.extend(_unknown(suite, _SUITE_KEYS, label))

        suite_id = suite.get("id")
        if not isinstance(suite_id, str) or not _SUITE_ID.match(suite_id):
            errors.append(f"{label}.id must match {_SUITE_ID.pattern}")
            suite_id = ""
        elif suite_id in seen_ids:
            errors.append(
                f"{label}.id {suite_id!r} duplicates suites[{seen_ids[suite_id]}]"
            )
        else:
            seen_ids[suite_id] = index

        if not isinstance(suite.get("name"), str) or not str(suite.get("name")).strip():
            errors.append(f"{label}.name must be a non-empty string")

        if not isinstance(suite.get("mandatory"), bool):
            errors.append(f"{label}.mandatory must be true or false")
        elif suite["mandatory"]:
            mandatory += 1

        requires = suite.get("requires", [])
        if not isinstance(requires, list) or any(item not in _REQUIRES for item in requires):
            errors.append(f"{label}.requires must be a subset of {sorted(_REQUIRES)}")

        playwright = suite.get("playwright")
        if not isinstance(playwright, dict):
            errors.append(f"{label}.playwright must be an object")
            continue
        errors.extend(_unknown(playwright, _PLAYWRIGHT_KEYS, f"{label}.playwright"))
        config = playwright.get("config")
        project = playwright.get("project")
        spec = playwright.get("spec")
        has_config = isinstance(config, str) and bool(config)
        has_project = isinstance(project, str) and bool(project)
        has_spec = isinstance(spec, str) and bool(spec)
        if has_config and (has_project or has_spec):
            errors.append(
                f"{label}.playwright must name either a config or a project+spec, not both"
            )
            continue
        if not has_config and not (has_project and has_spec):
            errors.append(f"{label}.playwright needs a config, or a project and a spec")
            continue
        # ``project`` is a Playwright project name from the config, not a path;
        # only ``config`` and ``spec`` are resolved against ``web/``.
        if has_project and (not isinstance(project, str) or not _TARGET.match(project)):
            errors.append(f"{label}.playwright.project must be a plain project name")
        for key, value in (("config", config), ("spec", spec)):
            if value is None:
                continue
            if not isinstance(value, str) or not _TARGET.match(value):
                errors.append(f"{label}.playwright.{key} must be a plain repository path")
                continue
            target = _resolve_target(value)
            if not target.exists():
                errors.append(f"{label}.playwright.{key} does not exist: {value}")
                continue
            if key == "config":
                seen_targets.setdefault(target, suite_id)
            elif suite_id and seen_targets.setdefault(target, suite_id) != suite_id:
                errors.append(
                    f"{label}.playwright.{key} {value} is also used by "
                    f"{seen_targets[target]!r}"
                )

    if mandatory == 0:
        errors.append(f"{where}: at least one suite must be mandatory")
    return errors


def manifest_suites(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return list(payload["suites"])


def mandatory_suites(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [suite for suite in manifest_suites(payload) if suite["mandatory"]]


def playwright_target(suite: dict[str, Any]) -> str:
    """The Playwright arguments for one suite, relative to ``web/``."""

    playwright = suite["playwright"]
    if "config" in playwright:
        return f"--config={playwright['config']}"
    return f"--project={playwright['project']} {playwright['spec']}"


def suite_row(suite: dict[str, Any]) -> str:
    """One ``--shell`` line: id, name, mandatory flag, Playwright target."""

    return "|".join(
        (
            suite["id"],
            suite["name"],
            "1" if suite["mandatory"] else "0",
            playwright_target(suite),
        )
    )


# ── results ──────────────────────────────────────────────────────────────

_COUNT_KEYS = ("expected", "unexpected", "skipped", "flaky")


def read_playwright_counts(result_path: Path | str) -> tuple[dict[str, int] | None, str]:
    """Passed/failed/skipped counts from Playwright's JSON reporter.

    ``None`` plus a reason means the report is missing or malformed — the suite
    result is then an infrastructure failure, never a pass.
    """

    path = Path(result_path)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        return None, f"report missing or unreadable: {exc}"
    except ValueError as exc:
        return None, f"report is not valid JSON: {exc}"
    stats = payload.get("stats") if isinstance(payload, dict) else None
    if not isinstance(stats, dict):
        return None, "report has no stats block"
    counts: dict[str, int] = {}
    for key in _COUNT_KEYS:
        value = stats.get(key, 0)
        counts[key] = int(value) if isinstance(value, (int, float)) else 0
    return counts, ""


def classify(exit_code: int, counts: dict[str, int] | None) -> str:
    """One word for a suite: did it actually run and pass?

    A suite only passes when it exited zero, no test was unexpected, and at
    least one test actually ran. Retries are disabled by the runner, so a flaky
    test is recorded as a failure here instead of quietly turning green.
    """

    if counts is None:
        return "infrastructure"
    if exit_code or counts["unexpected"] or counts["flaky"]:
        return "failed"
    if counts["expected"] + counts["skipped"] == 0:
        return "not_executed"
    if counts["expected"] == 0:
        return "skipped"
    return "passed"


def build_summary(
    *,
    manifest: dict[str, Any],
    rows: list[dict[str, Any]],
    meta: dict[str, Any],
    gate: str = "full",
) -> dict[str, Any]:
    """Assemble the machine-readable result from what actually executed."""

    suites: list[dict[str, Any]] = []
    totals = {"tests": 0, "passed": 0, "failed": 0, "skipped": 0}
    for row in rows:
        counts, report_error = read_playwright_counts(row["result_json"])
        result = classify(int(row["exit_code"]), counts)
        entry: dict[str, Any] = {
            "id": row["id"],
            "name": row["name"],
            "mandatory": bool(row["mandatory"]),
            "result": result,
            "exit_code": int(row["exit_code"]),
            "duration_seconds": int(row["duration_seconds"]),
            "tests": counts["expected"] + counts["unexpected"] + counts["skipped"]
            if counts
            else None,
            "passed": counts["expected"] if counts else None,
            "failed": counts["unexpected"] if counts else None,
            "skipped": counts["skipped"] if counts else None,
            "flaky": counts["flaky"] if counts else None,
            "playwright_report": row["result_json"],
            "log": row["log"],
            "evidence": row.get("evidence", ""),
        }
        if report_error:
            entry["report_error"] = report_error
        if counts:
            totals["tests"] += entry["tests"]
            totals["passed"] += entry["passed"]
            totals["failed"] += entry["failed"]
            totals["skipped"] += entry["skipped"]
        suites.append(entry)

    registered = len(manifest_suites(manifest))
    mandatory = mandatory_suites(manifest)
    executed_ids = {row["id"] for row in rows}
    missing = [suite["id"] for suite in mandatory if suite["id"] not in executed_ids]
    failed = [suite["id"] for suite in suites if suite["mandatory"] and suite["result"] != "passed"]
    gate_passed = gate == "full" and not missing and not failed

    if gate != "full":
        overall = "subset"
    elif gate_passed:
        overall = "passed"
    elif missing:
        overall = "failed"
    else:
        overall = "failed"

    summary: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "run_id": meta.get("run_id", ""),
        "started_at": meta.get("started_at", ""),
        "finished_at": meta.get("finished_at", ""),
        "duration_seconds": int(meta.get("duration_seconds", 0)),
        "platform": meta.get("platform", ""),
        "python": meta.get("python", ""),
        "node": meta.get("node", ""),
        "playwright": meta.get("playwright", ""),
        "backend_url": meta.get("backend_url", ""),
        "frontend_url": meta.get("frontend_url", ""),
        "gate": gate,
        "result": overall,
        "registered_suites": registered,
        "mandatory_suites": len(mandatory),
        "executed_suites": len(rows),
        "passed_suites": sum(1 for suite in suites if suite["result"] == "passed"),
        "failed_suites": sum(1 for suite in suites if suite["result"] != "passed"),
        "missing_mandatory_suites": missing,
        "totals": totals,
        "suites": suites,
    }
    return summary


def render_markdown(summary: dict[str, Any]) -> str:
    """The human-readable summary, generated from the JSON above."""

    totals = summary["totals"]
    lines = [
        "### Live acceptance — six-suite gate",
        "",
        f"Run `{summary['run_id']}` · {summary['duration_seconds']}s · "
        f"Python {summary['python'] or '?'} · Node {summary['node'] or '?'} · "
        f"Playwright {summary['playwright'] or '?'}",
        "",
        "| Suite | Tests | Passed | Failed | Skipped | Duration | Exit | Result |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for suite in summary["suites"]:
        tests = "—" if suite["tests"] is None else suite["tests"]
        lines.append(
            f"| {suite['name']} (`{suite['id']}`) | {tests} | "
            f"{suite['passed'] if suite['passed'] is not None else '—'} | "
            f"{suite['failed'] if suite['failed'] is not None else '—'} | "
            f"{suite['skipped'] if suite['skipped'] is not None else '—'} | "
            f"{suite['duration_seconds']}s | {suite['exit_code']} | {suite['result']} |"
        )
    lines.extend(
        [
            "",
            f"**{summary['passed_suites']}/{summary['executed_suites']} suites passed · "
            f"{totals['tests']} tests: {totals['passed']} passed, {totals['failed']} failed, "
            f"{totals['skipped']} skipped**",
            "",
        ]
    )
    if summary["result"] == "subset":
        lines.append(
            "> **Subset run.** This executed "
            f"{summary['executed_suites']} of {summary['mandatory_suites']} mandatory suites, "
            "so it is not evidence that the six-suite gate passed."
        )
    elif summary["result"] == "passed":
        lines.append(
            f"> On this machine, all {summary['mandatory_suites']} mandatory suites passed. "
            "Hosted GitHub Actions remains NOT VERIFIED until an actual run occurs."
        )
    else:
        lines.append(
            "> **Gate failed.** Missing or non-passing mandatory suites: "
            + (", ".join(summary["missing_mandatory_suites"]) or "none")
        )
    return "\n".join(lines) + "\n"


def write_report(
    *,
    summary: dict[str, Any],
    out_path: Path | str,
    markdown_path: Path | str | None = None,
) -> None:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    if markdown_path:
        markdown = Path(markdown_path)
        markdown.parent.mkdir(parents=True, exist_ok=True)
        markdown.write_text(render_markdown(summary), encoding="utf-8")


_MSYS_DRIVE = re.compile(r"^/([A-Za-z])/(.*)$")


def _native_path(value: str, *, windows: bool | None = None) -> Path:
    """A path the running interpreter can open.

    The runner is a POSIX shell (Git Bash on Windows), so it writes
    ``/d/Project/…`` absolute paths into its rows. The reporter is a native
    interpreter, which cannot open that form; every Playwright report then looks
    missing and each suite is graded ``infrastructure``. Translating the MSYS
    drive form here keeps the runner's paths portable and makes a real pass
    visible on Windows as well as on Linux CI.
    """

    text = str(value or "")
    is_windows = os.name == "nt" if windows is None else windows
    if is_windows:
        match = _MSYS_DRIVE.match(text)
        if match:
            text = f"{match.group(1).upper()}:/{match.group(2)}"
    return Path(text)


def _parse_rows(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        parts = line.split("|")
        if len(parts) < 6:
            raise ManifestError(f"malformed result row: {line!r}")
        rows.append(
            {
                "id": parts[0],
                "mandatory": parts[1] == "1",
                "exit_code": int(parts[2]),
                "duration_seconds": int(parts[3]),
                "log": parts[4],
                # Kept as the path the reporter must actually open.
                "result_json": str(_native_path(parts[5])),
                "evidence": parts[6] if len(parts) > 6 else "",
            }
        )
    return rows


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Canonical live-suite registry and report")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="print the registry as a table")
    sub.add_parser("ids", help="print mandatory suite ids, one per line")
    sub.add_parser("shell", help="print id|name|mandatory|playwright-target rows")
    sub.add_parser("validate", help="validate the registry; exit 1 on any problem")

    report = sub.add_parser("report", help="build the machine-readable result")
    report.add_argument("--rows", required=True, help="id|mandatory|exit|seconds|log|json rows")
    report.add_argument("--out", required=True)
    report.add_argument("--markdown")
    report.add_argument("--gate", choices=("full", "subset"), default="full")
    report.add_argument("--run-id", default="")
    report.add_argument("--started-at", default="")
    report.add_argument("--finished-at", default="")
    report.add_argument("--duration", type=int, default=0)
    report.add_argument("--platform", default="")
    report.add_argument("--python", default="")
    report.add_argument("--node", default="")
    report.add_argument("--playwright", default="")
    report.add_argument("--backend-url", default="")
    report.add_argument("--frontend-url", default="")

    args = parser.parse_args(argv)

    try:
        manifest = load_manifest()
    except ManifestError as exc:
        print(exc, file=sys.stderr)
        return 1

    if args.command == "validate":
        mandatory = mandatory_suites(manifest)
        print(f"manifest valid: {len(manifest_suites(manifest))} suites, {len(mandatory)} mandatory")
        return 0
    if args.command == "list":
        for suite in manifest_suites(manifest):
            flag = "mandatory" if suite["mandatory"] else "optional"
            print(f"{suite['id']:<34} {suite['name']:<34} {flag:<9} {playwright_target(suite)}")
        return 0
    if args.command == "ids":
        for suite in mandatory_suites(manifest):
            print(suite["id"])
        return 0
    if args.command == "shell":
        for suite in manifest_suites(manifest):
            print(suite_row(suite))
        return 0

    rows = _parse_rows(Path(args.rows))
    known = {suite["id"]: suite for suite in manifest_suites(manifest)}
    for row in rows:
        if row["id"] not in known:
            print(f"result row for an unknown suite: {row['id']!r}", file=sys.stderr)
            return 1
        row["name"] = known[row["id"]]["name"]
        row["mandatory"] = known[row["id"]]["mandatory"]
    meta = {
        "run_id": args.run_id,
        "started_at": args.started_at,
        "finished_at": args.finished_at,
        "duration_seconds": args.duration,
        "platform": args.platform,
        "python": args.python,
        "node": args.node,
        "playwright": args.playwright,
        "backend_url": args.backend_url,
        "frontend_url": args.frontend_url,
    }
    summary = build_summary(manifest=manifest, rows=rows, meta=meta, gate=args.gate)
    write_report(summary=summary, out_path=args.out, markdown_path=args.markdown)
    # A subset is not a gate result, so its exit code only reflects the suites
    # that actually ran; a full gate must also be complete and passing.
    if summary["gate"] == "subset":
        return 0 if summary["failed_suites"] == 0 else 1
    return 0 if summary["result"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(_main())
