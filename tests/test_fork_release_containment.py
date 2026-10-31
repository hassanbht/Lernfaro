"""Static guards that keep the private product from publishing as upstream.

Nothing here runs a workflow, Docker, or the network: every check reads files.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
GITHUB = REPOSITORY_ROOT / ".github"
WORKFLOWS = GITHUB / "workflows"
REFERENCE = REPOSITORY_ROOT / "docs" / "upstream-reference"

# Anything that publishes to, or pulls from, the upstream project's namespaces,
# plus the generic publish steps the two disabled workflows used.
UPSTREAM_PUBLISH_MARKERS = (
    "ghcr.io/hkuds",
    "hkuds/deeptutor",
    "pypa/gh-action-pypi-publish",
    "docker/login-action",
    "twine upload",
    "id-token: write",
)

# Steps that publish an artifact anywhere, not only upstream. Product publishing
# stays disabled until the owner approves a destination, identity and license.
PUBLISH_STEP_MARKERS = (
    "docker/build-push-action",
    "docker push",
    "--push",
    "gh-action-pypi-publish",
    "twine upload",
    "uv publish",
    "poetry publish",
    "npm publish",
    "gh release create",
    "gh release upload",
    "upload.pypi.org",
)

# Events that start a workflow outside an ordinary push/PR/schedule: publishing
# a release or package, another workflow finishing, an external dispatch, or a
# PR run with the base repository's privileges.
FORBIDDEN_TRIGGERS = frozenset(
    {"release", "registry_package", "workflow_run", "repository_dispatch", "pull_request_target"}
)

# The reviewed set. Adding a workflow means reviewing it against this module.
# modules.yml (upstream v1.7.0) builds and install-checks module wheels on pull
# requests; it publishes nothing.
REVIEWED_WORKFLOWS = frozenset({"tests.yml", "repository-hygiene.yml", "modules.yml"})

COMPOSE_FILES = ("compose.yaml", "docker-compose.yml", "docker-compose.ghcr.yml")


def _active_workflows() -> list[Path]:
    return sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")])


def _workflow(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _triggers(workflow: dict) -> set[str]:
    # YAML 1.1 reads the bare key ``on`` as boolean True.
    raw = workflow.get(True, workflow.get("on")) or {}
    if isinstance(raw, str):
        return {raw}
    return set(raw)


def _assert_read_only(permissions: object, where: str) -> None:
    if isinstance(permissions, str):
        assert permissions == "read-all", f"{where} grants {permissions!r}"
        return
    assert isinstance(permissions, dict), f"{where} has no explicit permissions"
    for scope, level in permissions.items():
        assert level in {"read", "none"}, f"{where} grants {scope}: {level}"


def test_upstream_release_workflows_are_not_active() -> None:
    names = {path.name for path in _active_workflows()}

    assert "docker-release.yml" not in names
    assert "pypi-release.yml" not in names


@pytest.mark.parametrize("path", _active_workflows(), ids=lambda path: path.name)
def test_no_active_workflow_publishes_to_upstream_namespaces(path: Path) -> None:
    text = path.read_text(encoding="utf-8").lower()

    for marker in UPSTREAM_PUBLISH_MARKERS:
        assert marker.lower() not in text, f"{path.name} contains {marker!r}"

    triggers = yaml.safe_load(text).get(True) or yaml.safe_load(text).get("on") or {}
    assert "release" not in triggers, f"{path.name} runs on release events"


def test_active_workflows_have_no_write_to_packages_or_oidc_permissions() -> None:
    for path in _active_workflows():
        text = path.read_text(encoding="utf-8")
        assert "packages: write" not in text, path.name
        assert "id-token: write" not in text, path.name


def test_active_workflow_set_is_the_reviewed_one() -> None:
    assert {path.name for path in _active_workflows()} == REVIEWED_WORKFLOWS


def test_workflow_directory_holds_no_dormant_files() -> None:
    # A reference copy parked here is one rename away from running.
    for path in WORKFLOWS.rglob("*"):
        if path.is_file():
            assert path.parent == WORKFLOWS, f"{path} is outside the read location"
            assert path.suffix in {".yml", ".yaml"}, f"{path} does not belong here"


@pytest.mark.parametrize("path", _active_workflows(), ids=lambda path: path.name)
def test_no_active_workflow_publishes_any_artifact(path: Path) -> None:
    text = path.read_text(encoding="utf-8").lower()

    for marker in PUBLISH_STEP_MARKERS:
        assert marker not in text, f"{path.name} contains publish step {marker!r}"


@pytest.mark.parametrize("path", _active_workflows(), ids=lambda path: path.name)
def test_no_active_workflow_runs_on_release_or_privileged_events(path: Path) -> None:
    forbidden = _triggers(_workflow(path)) & FORBIDDEN_TRIGGERS

    assert not forbidden, f"{path.name} runs on {sorted(forbidden)}"


@pytest.mark.parametrize("path", _active_workflows(), ids=lambda path: path.name)
def test_active_workflows_declare_read_only_token_permissions(path: Path) -> None:
    workflow = _workflow(path)

    _assert_read_only(workflow.get("permissions"), f"{path.name} (workflow)")
    for job_name, job in (workflow.get("jobs") or {}).items():
        if "permissions" in job:
            _assert_read_only(job["permissions"], f"{path.name}:{job_name}")


def test_pull_app_hard_reset_config_is_not_active() -> None:
    assert not (GITHUB / "pull.yml").exists()
    assert not (GITHUB / "pull.yaml").exists()
    for path in GITHUB.rglob("*"):
        if path.is_file():
            assert "hardreset" not in path.read_text(encoding="utf-8", errors="ignore").lower(), (
                f"{path} configures a hard-reset sync"
            )


def test_disabled_reference_copies_are_preserved_and_inert() -> None:
    pull = REFERENCE / "disabled-config" / "pull.yml.disabled"
    docker = REFERENCE / "disabled-workflows" / "docker-release.yml.disabled"
    pypi = REFERENCE / "disabled-workflows" / "pypi-release.yml.disabled"

    pull_config = yaml.safe_load(pull.read_text(encoding="utf-8"))
    assert [rule["upstream"] for rule in pull_config["rules"]] == ["HKUDS:main", "HKUDS:dev"]
    assert {rule["mergeMethod"] for rule in pull_config["rules"]} == {"hardreset"}
    assert "ghcr.io/hkuds/deeptutor" in docker.read_text(encoding="utf-8")
    assert "pypa/gh-action-pypi-publish" in pypi.read_text(encoding="utf-8")
    # GitHub only reads *.yml / *.yaml under .github/workflows, and only
    # .github/pull.yml for the Pull App; none of these paths qualify.
    for reference in (pull, docker, pypi):
        assert reference.suffix == ".disabled"
        assert GITHUB not in reference.parents


def _compose(name: str) -> dict:
    return yaml.safe_load((REPOSITORY_ROOT / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", COMPOSE_FILES)
def test_no_compose_manifest_runs_the_upstream_image(name: str) -> None:
    services = _compose(name)["services"]

    for service_name, service in services.items():
        image = str(service.get("image", "")).lower()
        assert "hkuds" not in image, f"{name}:{service_name} uses upstream image {image!r}"


@pytest.mark.parametrize("name", COMPOSE_FILES)
def test_deeptutor_service_builds_the_production_target_from_this_checkout(name: str) -> None:
    service = _compose(name)["services"]["deeptutor"]

    assert service["build"]["context"] == "."
    assert service["build"]["dockerfile"] == "Dockerfile"
    assert service["build"]["target"] == "production"
    assert "image" not in service
    assert service.get("pull_policy") != "always"


def test_converted_manifests_keep_topology_and_persistent_volumes() -> None:
    podman = _compose("compose.yaml")["services"]
    ghcr = _compose("docker-compose.ghcr.yml")["services"]

    assert set(podman) == {"redis", "pocketbase", "deeptutor"}
    assert set(ghcr) == {"redis", "deeptutor"}
    assert podman["deeptutor"]["volumes"] == [
        "./data:/app/data:U",
        "${DEEPTUTOR_WORKSPACE_HOST:-./data/user/workspace}:/workspace:U",
    ]
    assert ghcr["deeptutor"]["volumes"] == [
        "./data:/app/data",
        "${DEEPTUTOR_WORKSPACE_HOST:-./data/user/workspace}:/workspace",
    ]
    assert podman["deeptutor"]["read_only"] is True
    assert podman["deeptutor"]["userns_mode"] == "keep-id"
    assert podman["deeptutor"]["depends_on"].keys() == {"redis", "pocketbase"}
    assert ghcr["deeptutor"]["depends_on"].keys() == {"redis"}


def test_dockerfile_declares_the_production_stage_the_manifests_build() -> None:
    dockerfile = (REPOSITORY_ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert " AS production" in dockerfile


@pytest.mark.parametrize("name", ("Dockerfile", "Dockerfile.runner"))
def test_images_never_install_the_upstream_image_or_package(name: str) -> None:
    text = (REPOSITORY_ROOT / name).read_text(encoding="utf-8").lower()

    assert "hkuds" not in text, f"{name} references the upstream namespace"
    for command in ("pip install deeptutor", "pip install -u deeptutor"):
        assert command not in text, f"{name} installs the public upstream package"


def test_product_self_update_stays_disabled_with_the_operator_opt_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from deeptutor.runtime.update_worker import build_update_command
    from deeptutor.services import app_update

    # The opt-in re-enables read-only version checks, never a self-update.
    monkeypatch.setenv(app_update.ALLOW_UPSTREAM_UPDATES_ENV, "1")

    assert app_update.upstream_updates_allowed() is True
    assert app_update.product_self_update_allowed() is False
    assert app_update.detect_installation().automatic_update is False
    with pytest.raises(RuntimeError, match="disabled for this product build"):
        build_update_command("9.9.9")
