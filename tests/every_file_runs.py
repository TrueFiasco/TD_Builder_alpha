"""``--every-file-runs``: the run fails when a test file ran no test, and names the file.

A file drops out of a lane without a sound when an import is missing that it skips itself for,
or when a condition skips all of its tests: the lane stays green with fewer tests. The lanes
of ci.yml ask for this check (docs/CI.md, "Floors"). It has no number that someone must keep.
"""
from __future__ import annotations

import pytest

# The files that run nothing in these lanes, and why. A file that runs a test has no place here.
RUN_NOTHING = {
    "tests/engine/test_chroma_guard.py": "needs chromadb; retrieval-pr and kb-full run it",
    "tests/engine/test_design_container_wiring_roundtrip.py": "needs TouchDesigner's toecollapse and toeexpand",
    "tests/engine/test_external_tox_manifest.py": "needs TouchDesigner's toecollapse and toeexpand",
    "tests/engine/test_register_user_component.py": "needs TouchDesigner's toecollapse and toeexpand",
    "tests/engine/test_td_census_live.py": "asks a running TouchDesigner",
    "tests/unit/test_kb_index_saved_whole.py": "needs chromadb; retrieval-pr runs it",
}

LAST_LINE = "RUN_NOTHING in tests/every_file_runs.py lists the files that may run nothing, each with its reason."


def pytest_addoption(parser):
    parser.addoption("--every-file-runs", action="store_true",
                     help="Fail when a test file of the folders given ran no test (GitHub's lanes).")


def pytest_configure(config):
    if config.getoption("--every-file-runs"):
        config.pluginmanager.register(EveryFileRuns(config))


class EveryFileRuns:
    def __init__(self, config):
        self.root = config.rootpath
        self.folders = [config.invocation_params.dir / a for a in config.args]
        self.ran, self.left_out, self.why, self.lost = set(), set(), {}, []

    def pytest_deselected(self, items):
        """Tests the lane leaves out by its own choice (``-m``)."""
        self.left_out |= {i.nodeid.split("::")[0] for i in items}

    def pytest_collectreport(self, report):
        self._skipped(report)

    def pytest_runtest_logreport(self, report):
        self._skipped(report)
        if report.failed or report.when == "call" and (report.passed or hasattr(report, "wasxfail")):
            self.ran.add(report.nodeid.split("::")[0])

    def _skipped(self, report):
        if report.skipped and isinstance(report.longrepr, tuple):
            self.why.setdefault(report.nodeid.split("::")[0], report.longrepr[2])

    def pytest_sessionfinish(self, session):
        if session.shouldstop or session.shouldfail or session.exitstatus not in (0, 1, 5):
            return                                                  # not run to its end
        files = {p.relative_to(self.root).as_posix() for f in self.folders for p in f.rglob("test_*.py")}
        self.lost = [(f, self.why.get(f, "pytest found no test in it"))
                     for f in sorted(files - self.ran - set(RUN_NOTHING))
                     if f in self.why or f not in self.left_out]
        self.lost += [(f, "runs a test, and RUN_NOTHING says it does not") for f in RUN_NOTHING if f in self.ran]
        self.lost += [(f, "is in RUN_NOTHING and gone") for f in RUN_NOTHING if not (self.root / f).is_file()]
        if self.lost:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED

    def pytest_terminal_summary(self, terminalreporter):
        if self.lost:
            terminalreporter.section("test files that ran nothing (--every-file-runs)", red=True)
            for f, why in self.lost:
                terminalreporter.line(f"{f}: {why}")
            terminalreporter.line(LAST_LINE)
