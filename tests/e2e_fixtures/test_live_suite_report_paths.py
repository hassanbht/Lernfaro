"""The gate reporter must be able to open the paths the shell runner writes.

On Windows the runner is Git Bash, so it records ``/d/Project/...`` absolute
paths; the reporter is native Python. When those were passed through unchanged,
every Playwright report was unreadable and six passing suites were summarised as
``0/6``. This pins the translation, and that POSIX paths are left alone.
"""

from __future__ import annotations

from tests.e2e_fixtures import live_suites


def test_an_msys_drive_path_becomes_a_native_windows_path():
    resolved = live_suites._native_path("/d/Project/DeepTutor/web/result.json", windows=True)
    assert resolved.as_posix().lower() == "d:/project/deeptutor/web/result.json"


def test_a_relative_path_is_unchanged():
    assert live_suites._native_path("runs/a/result.json", windows=True).as_posix() == (
        "runs/a/result.json"
    )


def test_posix_absolute_paths_are_untouched():
    # A POSIX runner's own absolute path must not be rewritten into a drive.
    assert live_suites._native_path("/d/Project/a.json", windows=False).as_posix() == (
        "/d/Project/a.json"
    )


def test_a_non_drive_absolute_path_is_not_guessed_at():
    assert live_suites._native_path("/home/user/a.json", windows=True).as_posix() == (
        "/home/user/a.json"
    )
