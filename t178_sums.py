"""Ticket 178, PROOF ONLY: the seconds all tests spent in set-up, call and tear-down, one line."""
import gc, time
T0 = time.perf_counter()
sums = {"setup": 0.0, "call": 0.0, "teardown": 0.0}
collected = [0.0]
def pytest_runtest_logreport(report): sums[report.when] += report.duration
def pytest_collection_finish(session): collected[0] = time.perf_counter() - T0
def pytest_terminal_summary(terminalreporter):
    terminalreporter.write_line("SUMS collection %.1f setup %.1f call %.1f teardown %.1f" % (collected[0], sums["setup"], sums["call"], sums["teardown"]))
