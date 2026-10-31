"""Static checks for build-time and browser-originated egress (Phase 4.3).

Nothing here builds the frontend or makes a request: the checks read files.
"""

from __future__ import annotations

from pathlib import Path
import re

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
DOC = REPOSITORY_ROOT / "docs-for-user" / "PRODUCTION_SECURITY_AND_EGRESS.md"

#: Frontend modules that make the browser load third-party resources on their
#: own (scripts, stylesheets, embedded players).
AUTOMATIC_LOADERS = (
    "web/lib/iframe-html.ts",
    "web/components/Geogebra.tsx",
    "web/lib/youtube-iframe-api.ts",
    "web/components/reading/workspace/YouTubeReadingPlayer.tsx",
    "web/lib/reading-video-sources.ts",
)


def _dockerfile_stages() -> dict[str, str]:
    text = (REPOSITORY_ROOT / "Dockerfile").read_text(encoding="utf-8")
    stages: dict[str, str] = {}
    current = ""
    for line in text.splitlines():
        match = re.match(r"^FROM\s+\S+(?:\s+\S+)*\s+AS\s+(\S+)", line)
        if match:
            current = match.group(1)
        stages[current] = stages.get(current, "") + line + "\n"
    return stages


def test_frontend_build_disables_next_telemetry() -> None:
    build = (REPOSITORY_ROOT / "web" / "scripts" / "build.mjs").read_text(encoding="utf-8")
    assert re.search(r'NEXT_TELEMETRY_DISABLED:\s*"1"', build)


def test_image_build_stage_disables_next_telemetry_before_building() -> None:
    stage = _dockerfile_stages()["frontend-builder"]
    assert "ENV NEXT_TELEMETRY_DISABLED=1" in stage
    assert stage.index("NEXT_TELEMETRY_DISABLED=1") < stage.index("RUN npm run build")


def test_production_image_fails_closed_and_development_opts_out() -> None:
    stages = _dockerfile_stages()
    assert re.search(r"ENVIRONMENT=production", stages["production"])
    assert re.search(r"ENV ENVIRONMENT=development", stages["development"])


def test_every_automatic_browser_origin_has_a_documented_disposition() -> None:
    documented = DOC.read_text(encoding="utf-8")
    hosts: set[str] = set()
    for relative in AUTOMATIC_LOADERS:
        source = (REPOSITORY_ROOT / relative).read_text(encoding="utf-8")
        hosts.update(re.findall(r"https://([a-z0-9.-]+\.[a-z]{2,})", source))
    assert hosts, "expected the known third-party loaders"
    missing = sorted(host for host in hosts if host not in documented)
    assert not missing, f"undocumented automatic browser egress: {missing}"
