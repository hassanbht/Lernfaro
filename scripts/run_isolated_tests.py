#!/usr/bin/env python
"""Run the test suite in an isolated DeepTutor home.

Every invocation gets its own ``DEEPTUTOR_HOME`` under the approved test root
(``DEEPTUTOR_TEST_ROOT``, or ``.pytest-homes/`` in this checkout). Nothing here
touches the Product's ``data/`` tree, and the policy in ``tests/_home_guard.py``
refuses a home that would.

Usage:
    python scripts/run_isolated_tests.py tests/multi_user -q
    python scripts/run_isolated_tests.py --suite gateway tests/services/llm
    DEEPTUTOR_TEST_ROOT=D:/AI/release-validation/c17r1/home \
        python scripts/run_isolated_tests.py --suite multi-user tests/multi_user
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests._home_guard import (  # noqa: E402 - path setup above
    EXIT_REFUSED,
    HOME_ENV,
    ROOT_ENV,
    HomeIsolationError,
    new_session_home,
    test_root,
    validate_test_home,
)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument(
        "--suite",
        default="suite",
        help="label for this run's home directory (e.g. multi-user, gateway)",
    )
    parser.add_argument(
        "--root",
        default=None,
        help=f"approved test root (default: ${ROOT_ENV} or .pytest-homes)",
    )
    args, pytest_args = parser.parse_known_args(argv)

    root = Path(args.root).expanduser() if args.root else test_root()
    try:
        root.mkdir(parents=True, exist_ok=True)
        home = new_session_home(root, suite=args.suite)
        # The same policy the conftest enforces — run here first so a bad root is
        # refused before pytest starts, with a message about the root.
        home = validate_test_home(home, root)
    except (HomeIsolationError, OSError) as exc:
        print(f"refusing to run tests: {exc}", file=sys.stderr)
        return EXIT_REFUSED

    os.environ[HOME_ENV] = str(home)
    os.environ[ROOT_ENV] = str(root)
    print(f"{HOME_ENV}={home}")
    print(f"{ROOT_ENV}={root}")

    import pytest  # imported after the home is pinned

    return int(pytest.main(pytest_args))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
