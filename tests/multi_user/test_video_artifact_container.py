"""Artifact naming and content type for the two containers this product ships.

A provider clip is MP4; a lesson assembled from stills and narration is WebM. The
record has to say which, because the playback endpoint derives its
``Content-Type`` from it and a WebM body served as ``video/mp4`` does not play.
"""

from __future__ import annotations

import pytest

from deeptutor.multi_user import video_store


def test_the_default_artifact_is_still_mp4():
    path = video_store.artifact_path("learner-1", "job-1")

    assert path.name == video_store.ARTIFACT_FILENAME
    assert path.suffix == ".mp4"


def test_a_webm_artifact_is_addressable():
    path = video_store.artifact_path(
        "learner-1", "job-1", filename=video_store.ARTIFACT_WEBM_FILENAME
    )

    assert path.name == "video.webm"


def test_an_unknown_filename_falls_back_to_the_default():
    """A hand-edited record must not resolve a path of its own choosing."""

    path = video_store.artifact_path("learner-1", "job-1", filename="../../etc/passwd")

    assert path.name == video_store.ARTIFACT_FILENAME


def test_media_types_are_mapped_from_the_recorded_name():
    assert video_store.artifact_media_type("video.mp4") == "video/mp4"
    assert video_store.artifact_media_type("video.webm") == "video/webm"
    assert video_store.artifact_media_type(None) == "video/mp4"


def test_mark_ready_refuses_a_filename_it_does_not_publish():
    artifact = {
        "filename": "lesson.mkv",
        "size_bytes": 10,
        "duration_seconds": 4.0,
        "sha256": "a" * 64,
    }

    with pytest.raises(video_store.VideoTransitionError):
        video_store.mark_ready("learner-1", "job-1", artifact=artifact)


def test_mark_ready_refuses_a_webm_artifact_that_is_not_on_disk():
    artifact = {
        "filename": video_store.ARTIFACT_WEBM_FILENAME,
        "size_bytes": 10,
        "duration_seconds": 4.0,
        "sha256": "a" * 64,
    }

    with pytest.raises(video_store.VideoTransitionError):
        video_store.mark_ready("learner-1", "job-1", artifact=artifact)
