"""Shared by the agent-eval harness tests.

`requires_toecollapse`: the test's assertions need a COLLAPSED .tox/.toe on
disk, and the builders' collapse step shells out to TouchDesigner's
toecollapse (paths.resolve_td_tool). On a machine without it (a hosted
runner) the builder logs the miss and returns None: the expanded .dir lands,
the .tox/.toe never does. Such a test skips there.

The pull-request step's pass floor (EVAL_TESTS_FLOOR in
.github/workflows/ci.yml) is the number of these tests collected without the
marker, and tests/unit/test_ci_eval_steps.py checks the two agree. A test that
skips on a hosted runner for this reason must carry the marker, or that step
goes red one short of its floor.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]


def _toecollapse_missing() -> bool:
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from paths import resolve_td_tool
    return resolve_td_tool("toecollapse") is None


def pytest_runtest_setup(item):
    if item.get_closest_marker("requires_toecollapse") and _toecollapse_missing():
        pytest.skip("toecollapse not installed: TD-free environment; "
                    "artifact-collapse self-tests need a real TD")
