"""Fixtures this directory borrows from the multi-user boundary suite.

``test_mastery_state_authority`` checks the account boundary at the HTTP API,
and that harness (``auth_world`` / ``as_user`` / ``mu_isolated_root``) lives in
``tests/multi_user/conftest.py``. Pytest only offers a conftest to its own
directory subtree, so the two account cases in this directory were erroring on
a missing ``auth_world`` fixture — the boundary was documented but never
executed.

Importing the fixture functions into this conftest makes them visible here
without copying them, so the two suites cannot drift apart. The module defines
no autouse fixtures, so nothing else in this directory changes shape.
``pytest_plugins`` is deliberately not used: pytest 9 rejects it outside the
root conftest, which would break the whole suite's collection.
"""

from tests.multi_user.conftest import (  # noqa: F401
    as_user,
    auth_world,
    make_user,
    mu_isolated_root,
)

__all__ = ["as_user", "auth_world", "make_user", "mu_isolated_root"]
