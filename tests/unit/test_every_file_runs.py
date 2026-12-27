"""No test file drops out of GitHub's lanes without a sound (ticket 292).

``--every-file-runs`` (tests/every_file_runs.py) names the files of a lane that ran nothing.
It sees only what the lane was given, so the last two tests here look at the workflows: the
lanes ask for the check, and a test file lies in a folder that one of them runs and is called
``test_*.py``.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import every_file_runs
import yaml

pytest_plugins = "pytester"
REPO = Path(__file__).resolve().parents[2]

RUNS = "def test_a(): pass\n"
KB_ONLY = "import pytest\n@pytest.mark.requires_kb\ndef test_a(): pass\n"
SKIPS = "import pytest\n@pytest.mark.skipif(True, reason='no such tool')\ndef test_b(): pass\n"
LANE = {
    "runs": RUNS + SKIPS,
    "fails": "def test_a(): assert False\n",
    "is_expected_to_fail": "import pytest\n@pytest.mark.xfail\ndef test_a(): assert False\n",
    "needs_the_kb": KB_ONLY,
    "listed": SKIPS,
    # and those that the check names:
    "misses_an_import": "import pytest\npytest.importorskip('no_such_module')\n" + RUNS,
    "skips_every_test": SKIPS,
    "leaves_out_one_and_skips_the_other": KB_ONLY + SKIPS,
    "holds_no_test": "def check_a(): pass\n",
    "listed_and_runs": RUNS,
}
NAMED = [
    "lane/test_holds_no_test.py: pytest found no test in it",
    "lane/test_leaves_out_one_and_skips_the_other.py: Skipped: no such tool",
    "lane/test_misses_an_import.py: Skipped: could not import 'no_such_module': No module named 'no_such_module'",
    "lane/test_skips_every_test.py: Skipped: no such tool",
    "lane/test_listed_and_runs.py: runs a test, and RUN_NOTHING says it does not",
    "lane/test_listed_and_gone.py: is in RUN_NOTHING and gone",
]


def _run(pytester, files, *args):
    pytester._monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")     # none is needed here
    pytester.makeconftest("from every_file_runs import pytest_addoption, pytest_configure\n")
    pytester.makeini("[pytest]\nmarkers = requires_kb: needs the KB\n")
    lane = pytester.mkdir("lane")
    for name, text in files.items():
        (lane / f"test_{name}.py").write_text(text, encoding="utf-8")
    result = pytester.runpytest_inprocess("lane", "-q", "-m", "not requires_kb", *args)
    said = result.stdout.str().partition("(--every-file-runs) =")[2].splitlines()[1:]
    return result.ret, said[:said.index(every_file_runs.LAST_LINE)] if said else []


def test_the_files_that_ran_nothing_are_named(pytester, monkeypatch):
    listed = ("listed", "listed_and_runs", "listed_and_gone")
    monkeypatch.setattr(every_file_runs, "RUN_NOTHING", {f"lane/test_{n}.py": "why" for n in listed})
    ret, named = _run(pytester, LANE, "--every-file-runs")
    assert (ret, named) == (1, NAMED)


def test_a_lane_that_passes_every_test_fails_for_a_lost_file(pytester, monkeypatch):
    monkeypatch.setattr(every_file_runs, "RUN_NOTHING", {})
    files = {name: LANE[name] for name in ("runs", "skips_every_test")}
    assert _run(pytester, files, "--every-file-runs") == (1, [NAMED[3]])


def test_nothing_is_named_when_nobody_asks(pytester, monkeypatch):
    monkeypatch.setattr(every_file_runs, "RUN_NOTHING", {})
    assert _run(pytester, {name: LANE[name] for name in ("runs", "skips_every_test")}) == (0, [])


def test_a_run_that_was_stopped_names_nothing(pytester, monkeypatch):
    """What came after the stop did not run, and says nothing about the lane."""
    monkeypatch.setattr(every_file_runs, "RUN_NOTHING", {})
    files = {name: LANE[name] for name in ("fails", "runs", "skips_every_test")}
    assert _run(pytester, files, "--every-file-runs", "-x") == (1, [])


def _commands():
    """The words of each pytest command in the workflows, without those that only count tests."""
    for path in (REPO / ".github" / "workflows").glob("*.y*ml"):
        for job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].values():
            for step in job.get("steps", []):
                for command in re.findall(r"^(?!\s*#).*-m pytest ([^|\n]*)", step.get("run", ""), re.M):
                    if "--co" not in command.split():
                        yield command.split()


def test_the_lanes_ask_for_the_check():
    lanes = [command for command in _commands() if "tests/unit" in command]
    assert lanes and all("--every-file-runs" in command for command in lanes), lanes


def test_every_test_file_is_run_by_a_workflow():
    git = subprocess.run(["git", "grep", "-l", "-E", r"^\s*(async )?def test_", "--", "*.py"],
                         cwd=REPO, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    files, lanes = git.stdout.split(), {word for command in _commands() for word in command}
    assert len(files) > 1 and {"tests/engine", "tests/unit"} <= lanes, (git.stderr, lanes)
    assert {
        "no workflow runs their folder": [
            f for f in files if not any(f == lane or f.startswith(lane + "/") for lane in lanes)],
        "not called test_*.py": [f for f in files if not Path(f).name.startswith("test_")],
    } == {"no workflow runs their folder": [], "not called test_*.py": []}
