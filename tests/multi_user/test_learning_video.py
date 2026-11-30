"""Lesson videos over HTTP: ownership, review, refusal and playback.

The interesting failures in this feature are all authorization or honesty ones,
so the tests drive the real router over real signed tokens against real accounts
in an isolated store:

* another account's lesson and job must not exist (``404``, never ``403``);
* a draft is a script, and generating it in this deployment must end in a
  ``blocked`` job that names the missing stages — never ``ready``;
* playback requires ownership *and* a validated artifact, and refuses a file
  whose bytes no longer match what was validated.
"""

from __future__ import annotations

import hashlib

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.learning.models import (
    KnowledgePoint,
    KnowledgeType,
    LearningModule,
    LearningProgress,
    MasteryTopic,
    TopicMetadata,
    TopicSource,
    TopicSourceKind,
)

MATERIAL_TEXT = (
    "A linear equation is an equation in which every term is either a constant "
    "or a constant times a single variable. To solve a linear equation, isolate "
    "the variable on one side by applying the same operation to both sides."
)


def _identity(user_id: str, username: str):
    from deeptutor.multi_user.models import CurrentUser
    from deeptutor.multi_user.paths import scope_for_user

    return CurrentUser(
        id=user_id,
        username=username,
        role="user",
        scope=scope_for_user(user_id, is_admin=False),
    )


def _progress(*, path_id: str = "p1", kp_count: int = 1) -> LearningProgress:
    knowledge_points = [
        KnowledgePoint(
            id=f"kp{index}",
            name="Linear equations" if index == 1 else f"Linear systems {index}",
            type=KnowledgeType.PROCEDURE,
            module_id="m1",
            # Source ids are unique per path: the store keys a topic source row
            # by its id, so two goals sharing "s1" would collide.
            topic_source_ids=[f"{path_id}-src"],
        )
        for index in range(1, kp_count + 1)
    ]
    module = LearningModule(
        id="m1",
        name="Algebra basics",
        order=1,
        objective="Solve simple equations.",
        knowledge_points=knowledge_points,
    )
    return LearningProgress(book_id=path_id, name="Algebra", modules=[module])


def _seed_lesson(
    user_id: str,
    *,
    path_id: str = "p1",
    kp_count: int = 1,
    rights: str = "",
    available: bool = True,
) -> None:
    from deeptutor.learning.storage import LearningStore
    from deeptutor.multi_user.paths import user_context

    with user_context(_identity(user_id, user_id)):
        store = LearningStore()
        store.save(_progress(path_id=path_id, kp_count=kp_count))
        store.put_topic(
            TopicMetadata(path_id=path_id, goal="Learn algebra"),
            [
                TopicSource(
                    id=f"{path_id}-src",
                    kind=TopicSourceKind.BOOK,
                    source_id="b1",
                    label="Textbook",
                    available=available,
                    metadata={"rights": rights} if rights else {},
                )
            ],
        )


def _materials(text: str = MATERIAL_TEXT, **kwargs):
    from deeptutor.learning.topic_materials import TopicMaterial, TopicMaterials

    return TopicMaterials(
        materials=[TopicMaterial(sid="s1", kind="book", name="Textbook", full_text=text, **kwargs)]
    )


def _client(auth_world, monkeypatch) -> tuple[TestClient, dict[str, dict]]:
    from deeptutor.api.routers import learning_video as lv

    learner = auth_world.create("learner", preset="learner")
    other = auth_world.create("other", preset="learner")
    monkeypatch.setattr(lv, "build_topic_materials", lambda sources: _materials())

    app = FastAPI()
    app.include_router(lv.router, prefix="/api/learning-video")
    return TestClient(app), {
        "learner": {"record": learner, "headers": auth_world.headers("learner")},
        "other": {"record": other, "headers": auth_world.headers("other")},
    }


def test_lessons_and_jobs_belong_to_the_authenticated_account(
    mu_isolated_root, auth_world, monkeypatch
):
    client, actors = _client(auth_world, monkeypatch)
    learner_id = actors["learner"]["record"]["id"]
    other_id = actors["other"]["record"]["id"]
    _seed_lesson(learner_id, path_id="p1")
    _seed_lesson(other_id, path_id="p2")

    mine = client.get("/api/learning-video/lessons", headers=actors["learner"]["headers"])
    assert mine.status_code == 200, mine.text
    assert [row["path_id"] for row in mine.json()["lessons"]] == ["p1"]
    assert mine.json()["lessons"][0]["outline_ready"] is True

    theirs = client.get("/api/learning-video/lessons", headers=actors["other"]["headers"])
    assert [row["path_id"] for row in theirs.json()["lessons"]] == ["p2"]

    # Somebody else's lesson id does not exist as far as this account is
    # concerned — not even as a distinguishable refusal.
    foreign = client.post(
        "/api/learning-video/jobs", json={"path_id": "p2"}, headers=actors["learner"]["headers"]
    )
    assert foreign.status_code == 404


def test_a_draft_quotes_the_material_and_stays_a_draft(mu_isolated_root, auth_world, monkeypatch):
    client, actors = _client(auth_world, monkeypatch)
    _seed_lesson(actors["learner"]["record"]["id"])
    headers = actors["learner"]["headers"]

    created = client.post("/api/learning-video/jobs", json={"path_id": "p1"}, headers=headers)
    assert created.status_code == 201, created.text
    job = created.json()["job"]

    assert job["status"] == "draft"
    assert job["review"]["status"] == "pending"
    assert job["artifact"] is None
    assert job["has_video"] is False
    assert job["video_url"] == ""
    segment = job["plan"]["segments"][0]
    assert segment["narration"] in MATERIAL_TEXT
    assert segment["sources"][0]["quote"] in MATERIAL_TEXT
    # Nothing is generated at draft time, and the reasons the later stages
    # cannot run are already recorded.
    codes = [blocker["code"] for blocker in job["blockers"]]
    assert "narration_provider_missing" in codes
    # Which assembly blocker appears depends on what the machine running this
    # test has installed: no binary at all is ``assembly_tool_missing``, while a
    # binary whose build is GPL-obligated is ``assembly_codec_unavailable``.
    # Both are refusals, and the exact mapping of each state to its code is
    # pinned deterministically in ``test_video_policy`` and ``test_ffmpeg_build``.
    assembly_blockers = [row for row in job["blockers"] if row["stage"] == "assembly"]
    assert len(assembly_blockers) == 1
    assert assembly_blockers[0]["code"] in {
        "assembly_tool_missing",
        "assembly_codec_unavailable",
    }
    # The blocker has to say what an operator must change, not just that it failed.
    assert assembly_blockers[0]["params"]

    again = client.post("/api/learning-video/jobs", json={"path_id": "p1"}, headers=headers)
    assert again.status_code == 201
    assert again.json()["deduplicated"] is True
    assert again.json()["job"]["id"] == job["id"]


def test_generation_stops_and_names_the_stages_instead_of_producing_a_video(
    mu_isolated_root, auth_world, monkeypatch
):
    client, actors = _client(auth_world, monkeypatch)
    _seed_lesson(actors["learner"]["record"]["id"])
    headers = actors["learner"]["headers"]
    job = client.post("/api/learning-video/jobs", json={"path_id": "p1"}, headers=headers).json()[
        "job"
    ]

    # A draft cannot be generated before review.
    assert (
        client.post(f"/api/learning-video/jobs/{job['id']}/generate", headers=headers).status_code
        == 409
    )

    approved = client.post(
        f"/api/learning-video/jobs/{job['id']}/approve",
        json={"note": "looks right"},
        headers=headers,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["job"]["status"] == "approved"
    assert approved.json()["job"]["review"]["reviewer_user_id"] == actors["learner"]["record"]["id"]
    assert approved.json()["job"]["review"]["reviewed_at"]

    generated = client.post(f"/api/learning-video/jobs/{job['id']}/generate", headers=headers)
    assert generated.status_code == 200, generated.text
    body = generated.json()
    assert body["blocked"] is True
    assert body["job"]["status"] == "blocked"
    assert body["job"]["artifact"] is None
    assert body["job"]["has_video"] is False
    codes = {blocker["code"] for blocker in body["blockers"]}
    assert "narration_provider_missing" in codes
    # Scene visuals are rendered locally in this phase (abstract diagrams, no
    # provider, no egress), so they are no longer a reason a lesson cannot run.
    assert "visual_provider_missing" not in codes
    # Assembly still is: either the binaries are absent, or the build on this
    # machine is not licence-compatible for encoding.
    assert codes & {"assembly_tool_missing", "assembly_codec_unavailable"}

    # A blocked job has no media to serve.
    assert (
        client.get(f"/api/learning-video/jobs/{job['id']}/video", headers=headers).status_code
        == 409
    )


def test_a_generated_clip_is_published_only_after_validation_and_served_to_its_owner(
    mu_isolated_root, auth_world, monkeypatch
):
    """The runner's success path: store transition, artifact facts, playback, isolation."""

    from deeptutor.api.routers import learning_video as lv
    from deeptutor.multi_user import video_store
    from deeptutor.services.media.video_runner import RunnerOutcome
    from deeptutor.services.videogen.config import VideogenConfig
    from tests.fixtures.synthetic_media import mp4_bytes

    client, actors = _client(auth_world, monkeypatch)
    learner_id = actors["learner"]["record"]["id"]
    _seed_lesson(learner_id)
    headers = actors["learner"]["headers"]

    # This test is about publishing a *clip*: narration and visuals are left
    # unconfigured, which is what makes the deployment take the fallback route.
    # The lesson route is covered by the test below.
    ready = {
        **lv.probe_readiness(),
        "narration": {"configured": False, "approved": False, "reason_key": "x"},
        "visuals": {"configured": False, "approved": False, "reason_key": "x"},
        "assembly": {"available": False, "missing": ["ffmpeg", "ffprobe"]},
        # The clip route gates on this readiness entry, not on the videogen
        # settings the test also mocks; without it the fallback reads as absent
        # and the job is blocked, which made the test depend on whatever
        # provider the machine's settings happened to hold.
        "text_to_video": {"configured": True, "approved": True, "reason_key": ""},
    }
    monkeypatch.setattr(lv, "probe_readiness", lambda: ready)
    real_validate = lv.validate_generation
    monkeypatch.setattr(
        lv,
        "validate_generation",
        lambda **kwargs: {**real_validate(**kwargs), "blockers": []},
    )
    monkeypatch.setattr(
        lv,
        "_videogen_config",
        lambda: VideogenConfig(
            model="x-ai/grok-imagine-video-1.5-lite",
            provider_name="openrouter",
            adapter="openrouter_video",
            api_key="test-key",
            base_url="https://openrouter.ai/api/v1",
        ),
    )
    monkeypatch.setattr(lv, "_videogen_approved", lambda _config: True)

    payload = mp4_bytes(seconds=2)

    async def fake_runner(*, plan, destination, config, max_cost_usd):
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(payload)
        return RunnerOutcome(
            status="ready",
            artifact={
                "size_bytes": len(payload),
                "duration_seconds": 2.0,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "validation_level": "container",
                "streams_verified": False,
                "clip_only": True,
            },
            estimate={"estimated_cost_usd": 0.04},
        )

    monkeypatch.setattr(lv, "run_clip_job", fake_runner)

    job = client.post("/api/learning-video/jobs", json={"path_id": "p1"}, headers=headers).json()[
        "job"
    ]
    client.post(f"/api/learning-video/jobs/{job['id']}/approve", json={}, headers=headers)
    generated = client.post(f"/api/learning-video/jobs/{job['id']}/generate", headers=headers)
    assert generated.status_code == 200, generated.text
    body = generated.json()
    assert body["blocked"] is False
    assert body["clip_only"] is True
    assert body["job"]["status"] == "ready"
    assert body["job"]["has_video"] is True
    assert body["job"]["artifact"]["size_bytes"] == len(payload)
    assert body["job"]["artifact"]["duration_seconds"] == 2.0
    # A single clip must be recorded as one, so the interface can never present
    # it as the narrated multi-scene lesson the script describes.
    assert body["job"]["artifact"]["clip_only"] is True
    assert body["job"]["status_reason_key"] == "clipOnly"

    playback = client.get(body["job"]["video_url"], headers=headers)
    assert playback.status_code == 200
    assert playback.content == payload

    # Another account's id addresses nothing, and the bytes are not served.
    assert (
        client.get(
            f"/api/learning-video/jobs/{job['id']}/video",
            headers=actors["other"]["headers"],
        ).status_code
        == 404
    )

    # A second generate on a finished job must not re-run the provider.
    again = client.post(f"/api/learning-video/jobs/{job['id']}/generate", headers=headers)
    assert again.status_code == 200
    assert again.json()["started"] is False


def test_a_narrated_lesson_is_published_as_a_lesson_not_a_clip(
    mu_isolated_root, auth_world, monkeypatch
):
    """When narration, stills and assembly are all configured, that is the route."""

    from deeptutor.api.routers import learning_video as lv
    from deeptutor.multi_user import video_store
    from deeptutor.services.media.lesson_runner import LessonOutcome
    from deeptutor.services.media.video_runner import RunnerOutcome
    from deeptutor.services.videogen.config import VideogenConfig
    from tests.fixtures.synthetic_media import mp4_bytes

    client, actors = _client(auth_world, monkeypatch)
    learner_id = actors["learner"]["record"]["id"]
    _seed_lesson(learner_id)
    headers = actors["learner"]["headers"]

    ready = {
        **lv.probe_readiness(),
        "narration": {"configured": True, "approved": True, "provider": "tts", "model": "v"},
        "visuals": {"configured": True, "approved": True, "provider": "img", "model": "i"},
        "assembly": {"available": True, "missing": [], "ffmpeg": True, "ffprobe": True},
        "lesson_ready": True,
        "clip_only": False,
    }
    monkeypatch.setattr(lv, "probe_readiness", lambda: ready)
    real_validate = lv.validate_generation
    monkeypatch.setattr(
        lv, "validate_generation", lambda **kwargs: {**real_validate(**kwargs), "blockers": []}
    )
    # A clip provider exists as well; the lesson route must still win.
    monkeypatch.setattr(
        lv,
        "_videogen_config",
        lambda: VideogenConfig(
            model="x-ai/grok-imagine-video-1.5-lite",
            provider_name="openrouter",
            adapter="openrouter_video",
            api_key="test-key",
            base_url="https://openrouter.ai/api/v1",
        ),
    )
    monkeypatch.setattr(lv, "_videogen_approved", lambda _config: True)

    async def forbidden_clip(**_kwargs):  # pragma: no cover - must never run
        raise AssertionError("the fallback clip route must not be used when the lesson can run")

    monkeypatch.setattr(lv, "run_clip_job", forbidden_clip)

    payload = mp4_bytes(seconds=9)
    scenes = [
        {
            "scene_id": "s1",
            "seconds": 4.0,
            "planned_seconds": 8.0,
            "narration_seconds": 3.6,
            "narration_source": "measured",
            "narration_bytes": 128,
            "narration_container": "mp3",
            "still_bytes": 64,
            "still_format": "png",
        },
        {
            "scene_id": "s2",
            "seconds": 5.0,
            "planned_seconds": 8.0,
            "narration_seconds": 4.6,
            "narration_source": "measured",
            "narration_bytes": 140,
            "narration_container": "mp3",
            "still_bytes": 64,
            "still_format": "png",
        },
    ]

    async def fake_lesson(**kwargs):
        target = kwargs["target"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        return LessonOutcome(
            status="ready",
            artifact={
                "size_bytes": len(payload),
                "duration_seconds": 9.0,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "validation_level": "ffprobe",
                "streams_verified": True,
                "track_count": 2,
                "kind": "lesson",
                "clip_only": False,
                "scene_count": 2,
                "narration_seconds": 8.2,
                "scenes": scenes,
            },
            clip_only=False,
        )

    monkeypatch.setattr(lv, "run_lesson_job", fake_lesson)

    job = client.post("/api/learning-video/jobs", json={"path_id": "p1"}, headers=headers).json()[
        "job"
    ]
    client.post(f"/api/learning-video/jobs/{job['id']}/approve", json={}, headers=headers)
    generated = client.post(f"/api/learning-video/jobs/{job['id']}/generate", headers=headers)
    assert generated.status_code == 200, generated.text
    body = generated.json()

    assert body["blocked"] is False
    assert body["clip_only"] is False
    assert body["kind"] == "lesson"
    assert body["job"]["status"] == "ready"
    assert body["job"]["status_reason_key"] == ""
    artifact = body["job"]["artifact"]
    assert artifact["clip_only"] is False
    assert artifact["kind"] == "lesson"
    assert artifact["scene_count"] == 2
    assert [scene["scene_id"] for scene in artifact["scenes"]] == ["s1", "s2"]
    assert artifact["narration_seconds"] == 8.2
    assert artifact["validation_level"] == "ffprobe"
    assert artifact["streams_verified"] is True

    # The distinction survives a reload from disk, not just the response object.
    stored = video_store.get(learner_id, job["id"])
    assert stored["artifact"]["kind"] == "lesson"
    assert stored["artifact"]["clip_only"] is False
    assert len(stored["artifact"]["scenes"]) == 2

    playback = client.get(body["job"]["video_url"], headers=headers)
    assert playback.status_code == 200
    assert playback.content == payload


def test_the_capabilities_report_says_whether_the_lesson_pipeline_can_run(
    mu_isolated_root, auth_world, monkeypatch
):
    client, actors = _client(auth_world, monkeypatch)

    body = client.get(
        "/api/learning-video/capabilities", headers=actors["learner"]["headers"]
    ).json()

    assert body["lesson_ready"] is False
    assert body["video_generation_ready"] is False
    assert isinstance(body["clip_fallback_available"], bool)
    assert body["text_to_video"] is None or isinstance(body["text_to_video"], dict)


def test_a_rejected_script_is_never_generated(mu_isolated_root, auth_world, monkeypatch):
    client, actors = _client(auth_world, monkeypatch)
    _seed_lesson(actors["learner"]["record"]["id"])
    headers = actors["learner"]["headers"]
    job = client.post("/api/learning-video/jobs", json={"path_id": "p1"}, headers=headers).json()[
        "job"
    ]

    rejected = client.post(
        f"/api/learning-video/jobs/{job['id']}/reject",
        json={"note": "wrong emphasis"},
        headers=headers,
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["job"]["status"] == "cancelled"
    assert rejected.json()["job"]["review"]["status"] == "rejected"
    assert rejected.json()["job"]["status_reason_key"] == "reviewRejected"

    assert (
        client.post(f"/api/learning-video/jobs/{job['id']}/generate", headers=headers).status_code
        == 409
    )


def test_restricted_material_cannot_be_approved(mu_isolated_root, auth_world, monkeypatch):
    client, actors = _client(auth_world, monkeypatch)
    _seed_lesson(actors["learner"]["record"]["id"], rights="restricted")
    headers = actors["learner"]["headers"]

    job = client.post("/api/learning-video/jobs", json={"path_id": "p1"}, headers=headers).json()[
        "job"
    ]
    assert job["plan"]["source_summary"][0]["rights"] == "rejected"
    assert "rights_rejected" in [blocker["code"] for blocker in job["blockers"]]

    approval = client.post(
        f"/api/learning-video/jobs/{job['id']}/approve", json={}, headers=headers
    )
    assert approval.status_code == 409
    assert approval.json()["detail"]["code"] == "review_not_allowed"


def test_another_account_cannot_read_approve_generate_or_delete_a_job(
    mu_isolated_root, auth_world, monkeypatch
):
    client, actors = _client(auth_world, monkeypatch)
    _seed_lesson(actors["learner"]["record"]["id"])
    job = client.post(
        "/api/learning-video/jobs",
        json={"path_id": "p1"},
        headers=actors["learner"]["headers"],
    ).json()["job"]
    thief = actors["other"]["headers"]

    for method, path in (
        ("get", f"/api/learning-video/jobs/{job['id']}"),
        ("post", f"/api/learning-video/jobs/{job['id']}/approve"),
        ("post", f"/api/learning-video/jobs/{job['id']}/generate"),
        ("post", f"/api/learning-video/jobs/{job['id']}/cancel"),
        ("get", f"/api/learning-video/jobs/{job['id']}/video"),
        ("delete", f"/api/learning-video/jobs/{job['id']}"),
    ):
        response = getattr(client, method)(path, headers=thief)
        assert response.status_code == 404, f"{method} {path} -> {response.status_code}"
    assert client.get("/api/learning-video/jobs", headers=thief).json()["jobs"] == []


def test_playback_needs_a_validated_artifact_and_untampered_bytes(
    mu_isolated_root, auth_world, monkeypatch
):
    """Drive a job to ``ready`` at the store level with a stand-in file.

    The bytes below are *not* a generated video; they only stand in for one so
    the serving path's ownership, ready-state and integrity checks can be
    exercised on a machine with no media tooling.
    """

    from deeptutor.multi_user import video_store

    client, actors = _client(auth_world, monkeypatch)
    learner_id = actors["learner"]["record"]["id"]
    _seed_lesson(learner_id)
    headers = actors["learner"]["headers"]
    job = client.post("/api/learning-video/jobs", json={"path_id": "p1"}, headers=headers).json()[
        "job"
    ]

    video_store.approve(learner_id, job["id"], reviewer_user_id=learner_id)
    video_store.start_running(learner_id, job["id"])
    video_store.start_assembling(learner_id, job["id"])
    path = video_store.artifact_path(learner_id, job["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = b"stand-in bytes for the serving path"
    path.write_bytes(payload)
    video_store.mark_ready(
        learner_id,
        job["id"],
        artifact={
            "size_bytes": len(payload),
            "duration_seconds": 12.0,
            "sha256": hashlib.sha256(payload).hexdigest(),
        },
    )

    served = client.get(f"/api/learning-video/jobs/{job['id']}/video", headers=headers)
    assert served.status_code == 200
    assert served.content == payload
    assert served.headers["cache-control"] == "no-store"

    downloaded = client.get(
        f"/api/learning-video/jobs/{job['id']}/video?download=true", headers=headers
    )
    assert "attachment" in downloaded.headers["content-disposition"]

    detail = client.get(f"/api/learning-video/jobs/{job['id']}", headers=headers).json()["job"]
    assert detail["status"] == "ready"
    assert detail["has_video"] is True
    assert detail["video_url"] == f"/api/learning-video/jobs/{job['id']}/video"

    # A file that no longer matches what was validated is refused.
    path.write_bytes(payload + b"tampered")
    assert (
        client.get(f"/api/learning-video/jobs/{job['id']}/video", headers=headers).status_code
        == 410
    )


def test_a_ready_job_cannot_be_marked_ready_without_a_file(
    mu_isolated_root, auth_world, monkeypatch
):
    from deeptutor.multi_user import video_store

    client, actors = _client(auth_world, monkeypatch)
    learner_id = actors["learner"]["record"]["id"]
    _seed_lesson(learner_id)
    headers = actors["learner"]["headers"]
    job = client.post("/api/learning-video/jobs", json={"path_id": "p1"}, headers=headers).json()[
        "job"
    ]
    video_store.approve(learner_id, job["id"], reviewer_user_id=learner_id)
    video_store.start_running(learner_id, job["id"])
    video_store.start_assembling(learner_id, job["id"])

    import pytest

    with pytest.raises(video_store.VideoTransitionError):
        video_store.mark_ready(
            learner_id,
            job["id"],
            artifact={"size_bytes": 100, "duration_seconds": 10, "sha256": "abc"},
        )


def test_cancel_then_delete_removes_the_job_and_its_media(
    mu_isolated_root, auth_world, monkeypatch
):
    from deeptutor.multi_user import video_store

    client, actors = _client(auth_world, monkeypatch)
    learner_id = actors["learner"]["record"]["id"]
    _seed_lesson(learner_id)
    headers = actors["learner"]["headers"]
    job = client.post("/api/learning-video/jobs", json={"path_id": "p1"}, headers=headers).json()[
        "job"
    ]

    # An active job must not be erased mid-flight.
    assert (
        client.delete(f"/api/learning-video/jobs/{job['id']}", headers=headers).status_code == 409
    )

    cancelled = client.post(f"/api/learning-video/jobs/{job['id']}/cancel", headers=headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["job"]["status"] == "cancelled"

    removed = client.delete(f"/api/learning-video/jobs/{job['id']}", headers=headers)
    assert removed.status_code == 200
    assert client.get(f"/api/learning-video/jobs/{job['id']}", headers=headers).status_code == 404
    assert not video_store.artifact_dir(learner_id, job["id"]).exists()


def test_the_account_ceiling_stops_a_second_job(mu_isolated_root, auth_world, monkeypatch):
    client, actors = _client(auth_world, monkeypatch)
    learner_id = actors["learner"]["record"]["id"]
    headers = actors["learner"]["headers"]
    _seed_lesson(learner_id, path_id="p1")
    _seed_lesson(learner_id, path_id="p2")
    _seed_lesson(learner_id, path_id="p3")

    assert (
        client.post("/api/learning-video/jobs", json={"path_id": "p1"}, headers=headers).status_code
        == 201
    )
    assert (
        client.post("/api/learning-video/jobs", json={"path_id": "p2"}, headers=headers).status_code
        == 201
    )

    third = client.post("/api/learning-video/jobs", json={"path_id": "p3"}, headers=headers)
    assert third.status_code == 409
    assert third.json()["detail"]["code"] == "account_generation_limit"


def test_a_lesson_reference_cannot_address_files(mu_isolated_root, auth_world, monkeypatch):
    client, actors = _client(auth_world, monkeypatch)
    _seed_lesson(actors["learner"]["record"]["id"])

    for bad in ("../secrets", "p1/../../etc", "C:p1", "p\u00001"):
        response = client.post(
            "/api/learning-video/jobs", json={"path_id": bad}, headers=actors["learner"]["headers"]
        )
        assert response.status_code in (400, 422), (bad, response.status_code)


def test_unauthenticated_requests_are_rejected(mu_isolated_root, auth_world, monkeypatch):
    client, _ = _client(auth_world, monkeypatch)

    assert client.get("/api/learning-video/lessons").status_code == 401
    assert client.get("/api/learning-video/jobs").status_code == 401
    assert client.get("/api/learning-video/capabilities").status_code == 401


def test_capabilities_separate_configuration_from_approval(
    mu_isolated_root, auth_world, monkeypatch
):
    client, actors = _client(auth_world, monkeypatch)

    response = client.get("/api/learning-video/capabilities", headers=actors["learner"]["headers"])
    assert response.status_code == 200, response.text
    body = response.json()

    stages = {row["stage"]: row for row in body["stages"]}
    assert stages["script"]["ready"] is True
    assert body["script_ready"] is True
    # Nothing is generated by a text-to-video model in this pipeline, and the
    # response says so rather than leaving it to be assumed.
    assert body["text_to_video_used"] is False
    assert body["cost"]["priced"] is False
    assert body["rights"]["states"] == ["verified", "unchecked", "rejected"]
    for stage in ("narration", "visuals", "assembly"):
        if not body[stage] or not stages[stage]["ready"]:
            assert stages[stage]["reason_key"]


def test_mark_ready_refuses_facts_that_do_not_match_the_file(
    mu_isolated_root, auth_world, monkeypatch
):
    """A ``ready`` record must describe the bytes that were actually validated."""

    from deeptutor.multi_user import video_store

    client, actors = _client(auth_world, monkeypatch)
    learner_id = actors["learner"]["record"]["id"]
    _seed_lesson(learner_id)
    headers = actors["learner"]["headers"]
    job = client.post("/api/learning-video/jobs", json={"path_id": "p1"}, headers=headers).json()[
        "job"
    ]
    video_store.approve(learner_id, job["id"], reviewer_user_id=learner_id)
    video_store.start_running(learner_id, job["id"])
    video_store.start_assembling(learner_id, job["id"])
    path = video_store.artifact_path(learner_id, job["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = b"stand-in bytes for integrity checks"
    path.write_bytes(payload)
    good = {
        "size_bytes": len(payload),
        "duration_seconds": 12.0,
        "sha256": hashlib.sha256(payload).hexdigest(),
    }

    for label, artifact in (
        ("wrong size", {**good, "size_bytes": len(payload) + 1}),
        ("wrong checksum", {**good, "sha256": "0" * 64}),
        ("not a digest", {**good, "sha256": "abc"}),
        ("not finite", {**good, "duration_seconds": float("nan")}),
        ("zero duration", {**good, "duration_seconds": 0}),
    ):
        with pytest.raises(video_store.VideoTransitionError):
            video_store.mark_ready(learner_id, job["id"], artifact=artifact)
        assert video_store.get(learner_id, job["id"])["status"] == "assembling", label

    ready = video_store.mark_ready(learner_id, job["id"], artifact=good)
    assert ready["status"] == "ready"
    assert ready["artifact"]["sha256"] == good["sha256"]


def test_approval_refuses_a_script_whose_source_changed(mu_isolated_root, auth_world, monkeypatch):
    from deeptutor.api.routers import learning_video as lv

    client, actors = _client(auth_world, monkeypatch)
    learner_id = actors["learner"]["record"]["id"]
    _seed_lesson(learner_id)
    headers = actors["learner"]["headers"]
    job = client.post("/api/learning-video/jobs", json={"path_id": "p1"}, headers=headers).json()[
        "job"
    ]

    # The learner edits the book after the script was prepared: the quoted spans
    # no longer address the same text, so the script cannot be approved as-is.
    monkeypatch.setattr(
        lv, "build_topic_materials", lambda sources: _materials("Preface. " + MATERIAL_TEXT)
    )
    approval = client.post(
        f"/api/learning-video/jobs/{job['id']}/approve", json={}, headers=headers
    )
    assert approval.status_code == 409
    assert approval.json()["detail"]["code"] == "source_changed"
    assert "source_changed" in [b["code"] for b in approval.json()["detail"]["blockers"]]
    assert (
        client.get(f"/api/learning-video/jobs/{job['id']}", headers=headers).json()["job"]["status"]
        == "draft"
    )


def test_generation_refuses_a_script_whose_source_changed(
    mu_isolated_root, auth_world, monkeypatch
):
    from deeptutor.api.routers import learning_video as lv

    client, actors = _client(auth_world, monkeypatch)
    learner_id = actors["learner"]["record"]["id"]
    _seed_lesson(learner_id)
    headers = actors["learner"]["headers"]
    job = client.post("/api/learning-video/jobs", json={"path_id": "p1"}, headers=headers).json()[
        "job"
    ]
    assert (
        client.post(
            f"/api/learning-video/jobs/{job['id']}/approve", json={}, headers=headers
        ).status_code
        == 200
    )

    monkeypatch.setattr(
        lv, "build_topic_materials", lambda sources: _materials("Preface. " + MATERIAL_TEXT)
    )
    generated = client.post(f"/api/learning-video/jobs/{job['id']}/generate", headers=headers)
    assert generated.status_code == 200, generated.text
    body = generated.json()
    assert body["blocked"] is True
    assert body["job"]["status"] == "blocked"
    assert body["job"]["status_reason_key"] == "sourceChanged"
    assert body["job"]["artifact"] is None
    assert "source_changed" in {b["code"] for b in body["blockers"]}


def test_generation_refuses_a_script_whose_source_is_gone(
    mu_isolated_root, auth_world, monkeypatch
):
    from deeptutor.api.routers import learning_video as lv
    from deeptutor.learning.topic_materials import TopicMaterials

    client, actors = _client(auth_world, monkeypatch)
    learner_id = actors["learner"]["record"]["id"]
    _seed_lesson(learner_id)
    headers = actors["learner"]["headers"]
    job = client.post("/api/learning-video/jobs", json={"path_id": "p1"}, headers=headers).json()[
        "job"
    ]
    assert (
        client.post(
            f"/api/learning-video/jobs/{job['id']}/approve", json={}, headers=headers
        ).status_code
        == 200
    )

    monkeypatch.setattr(lv, "build_topic_materials", lambda sources: TopicMaterials())
    generated = client.post(f"/api/learning-video/jobs/{job['id']}/generate", headers=headers)
    assert generated.status_code == 200, generated.text
    body = generated.json()
    assert body["blocked"] is True
    assert body["job"]["status"] == "blocked"
    assert body["job"]["status_reason_key"] == "sourceUnavailable"
    assert body["job"]["artifact"] is None
    assert "source_unavailable" in {b["code"] for b in body["blockers"]}


def test_account_deletion_removes_the_jobs_and_media(mu_isolated_root, auth_world, monkeypatch):
    from deeptutor.multi_user import video_store
    from deeptutor.multi_user.identity import delete_user

    client, actors = _client(auth_world, monkeypatch)
    learner_id = actors["learner"]["record"]["id"]
    _seed_lesson(learner_id)
    job = client.post(
        "/api/learning-video/jobs",
        json={"path_id": "p1"},
        headers=actors["learner"]["headers"],
    ).json()["job"]
    artifact_dir = video_store.artifact_dir(learner_id, job["id"])
    artifact_dir.mkdir(parents=True, exist_ok=True)
    (artifact_dir / "video.mp4").write_bytes(b"stale")
    assert video_store.video_file(learner_id).exists()

    assert delete_user("learner") is True

    assert not video_store.video_file(learner_id).exists()
    assert not artifact_dir.exists()
