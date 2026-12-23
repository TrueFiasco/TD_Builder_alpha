"""Ticket 178, PROOF ONLY, never merged: which assertions every test really ran.

    T178_ASSERTS=out.json python -m pytest <files> -q -p t178_asserts \
        -o enable_assertion_pass_hook=true

pytest calls ``pytest_assertion_pass`` for every ``assert`` of a test file that holds. The file
written has, for each test, its outcome and how often each assertion (by its text) held, so two
versions of the tests can be compared assertion by assertion.
"""
import collections
import json
import os

_ran = collections.defaultdict(collections.Counter)
_outcome = {}


def pytest_assertion_pass(item, lineno, orig, expl):
    _ran[item.nodeid][orig] += 1


def pytest_runtest_logreport(report):
    if report.when == "call" or report.outcome != "passed":
        _outcome[report.nodeid] = report.outcome


def pytest_sessionfinish(session):
    with open(os.environ["T178_ASSERTS"], "w", encoding="utf-8") as f:
        json.dump({n: [_outcome.get(n, "?"), dict(_ran.get(n, {}))] for n in _outcome}, f)
