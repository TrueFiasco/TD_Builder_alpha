"""Ticket 178, PROOF ONLY, never merged: the tests in a random order.

    T178_SEED=1 python -m pytest tests/engine tests/unit -q -p t178_order

The files are shuffled, and the tests inside each file. (A file's tests stay together, so that
a set-up made once per file is still made once.)
"""
import os
import random

import pytest


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(items):
    rnd = random.Random(os.environ.get("T178_SEED", "178"))
    by_file = {}
    for item in items:
        by_file.setdefault(item.nodeid.split("::")[0], []).append(item)
    files = list(by_file)
    rnd.shuffle(files)
    for f in files:
        rnd.shuffle(by_file[f])
    items[:] = [item for f in files for item in by_file[f]]


def pytest_report_header():
    return f"T178 random order, seed {os.environ.get('T178_SEED', '178')}"
