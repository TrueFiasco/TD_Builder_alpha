"""Ticket 178, PROOF ONLY: the seconds of every test (T178_EACH, json), and of the whole run."""
import json, os, time
T0 = time.perf_counter()
each, result, collected = {}, {}, [0.0]
def pytest_runtest_logreport(report):
    each[report.nodeid] = each.get(report.nodeid, 0.0) + report.duration
    if report.when == "call" or report.outcome != "passed": result[report.nodeid] = report.outcome
def pytest_collection_finish(session): collected[0] = time.perf_counter() - T0
def pytest_sessionfinish(session):
    with open(os.environ["T178_EACH"], "w", encoding="utf-8") as f:
        json.dump({"wall": time.perf_counter() - T0, "collected": collected[0], "each": each, "result": result}, f)
