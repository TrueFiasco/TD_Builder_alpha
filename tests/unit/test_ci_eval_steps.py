"""The agent-eval steps of CI do what docs/CI.md says they do.

Two steps (ticket 67):

- ci.yml, hermetic job, "Agent-eval harness tests": the harness's own tests on
  every pull request, with a pass floor.
- kb-full.yml, "Agent-eval Lane R": the nightly replay compare, red on any
  non-zero exit of the harness.

These tests live in tests/unit, not in eval/agent_eval/tests, so the plain
hermetic step runs them too: a pull request that deletes the agent-eval step
still runs this file (code review 2026-12-23, range 2, nit 16). The shell
tests run each step's own text under the flags GitHub gives `shell: bash`
(`-eo pipefail`), with a stub in place of the Python call; they need a POSIX
bash and skip without one.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
EVAL_TESTS = "eval/agent_eval/tests"


def _workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _step(workflow: str, job: str, name: str) -> dict:
    steps = _workflow(workflow)["jobs"][job]["steps"]
    found = [s for s in steps if (s.get("name") or "").startswith(name)]
    assert len(found) == 1, f"{workflow}, job {job}: {len(found)} steps named {name!r}"
    return found[0]


def _eval_step() -> dict:
    return _step("ci.yml", "hermetic", "Agent-eval harness tests")


def _lane_r_step() -> dict:
    return _step("kb-full.yml", "kb-full", "Agent-eval Lane R")


def _floor() -> int:
    value = (_eval_step().get("env") or {}).get("EVAL_TESTS_FLOOR")
    assert value is not None, "the agent-eval step states no EVAL_TESTS_FLOOR"
    return int(value)


@pytest.fixture(scope="module")
def programs(tmp_path_factory):
    """Every program these tests look at, four at a time, each in a folder of its own: name ->
    its future result. A step in the shell is some eight small programs, and starting them is
    nearly all of its time (ticket 178)."""
    bash = _posix_bash()
    with ThreadPoolExecutor(4) as pool:
        started = {"collection": pool.submit(_collect_eval_tests)}
        if bash:
            for name, step, log, rc in _outcomes():
                folder = tmp_path_factory.mktemp("step")
                started[name] = pool.submit(_run_step, bash, step, folder, log, rc)
        yield started


# ---------------------------------------------------------------------------
# what the files say
# ---------------------------------------------------------------------------
def test_every_pull_request_runs_the_eval_harness_tests():
    workflow = _workflow("ci.yml")
    # PyYAML reads the bare key `on` as True.
    assert "pull_request" in (workflow.get("on") or workflow.get(True)), \
        "ci.yml no longer runs on pull requests"
    step = _eval_step()
    assert f"python -m pytest {EVAL_TESTS}" in step["run"]
    assert step.get("if") in (None, "${{ !cancelled() }}"), step.get("if")
    assert "runs-on" in workflow["jobs"]["hermetic"]


@pytest.mark.parametrize("step", [_eval_step, _lane_r_step], ids=["pull-request", "nightly"])
def test_both_steps_run_under_bash(step):
    """Without `shell: bash` the step runs without pipefail (and on Windows in
    PowerShell): `pytest | tee` and `python ... > lane_r.out` lose the exit code."""
    assert step().get("shell") == "bash"


def _collect_eval_tests() -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "pytest", EVAL_TESTS, "--collect-only", "-q",
         "-m", "not requires_toecollapse", "-p", "no:cacheprovider"],
        cwd=REPO, capture_output=True, text=True, timeout=300)


def test_the_floor_is_what_a_runner_without_touchdesigner_passes(programs):
    """The floor is the number of harness tests collected without the
    requires_toecollapse marker: on a hosted runner the rest skip. A pull
    request that adds or removes a harness test changes EVAL_TESTS_FLOOR in
    .github/workflows/ci.yml in the same pull request; this test fails until
    it does, so the floor can neither fall behind nor be lowered."""
    out = programs["collection"].result()
    assert out.returncode == 0, out.stdout[-2000:] + out.stderr[-2000:]
    collected = sum(1 for line in out.stdout.splitlines() if "::" in line)
    assert collected > 0, out.stdout[-2000:]
    assert _floor() == collected, (
        f"EVAL_TESTS_FLOOR is {_floor()}, but a runner without TouchDesigner "
        f"passes {collected}: set it to {collected} in .github/workflows/ci.yml")


# ---------------------------------------------------------------------------
# what the shell does with each outcome
# ---------------------------------------------------------------------------
def _posix_bash() -> str | None:
    """bash, never the WSL launcher in System32: Git's on Windows."""
    if os.name != "nt":
        return shutil.which("bash")
    git = shutil.which("git")
    if not git:
        return None
    for up in Path(git).resolve().parents[:3]:
        for cand in (up / "bin" / "bash.exe", up / "usr" / "bin" / "bash.exe"):
            if cand.is_file():
                return str(cand)
    return None


def _run_step(bash: str, step: dict, folder: Path, log: str, rc: int):
    """The step's run text, with `python` answering `log` and exiting `rc`: what the shell
    said, and the folder it ran in."""
    (folder / "stub.log").write_text(log, encoding="utf-8", newline="\n")
    script = (f'python() {{ cat stub.log; return {rc}; }}\n' + step["run"])
    (folder / "step.sh").write_text(script, encoding="utf-8", newline="\n")
    env = dict(os.environ, GITHUB_STEP_SUMMARY="summary.md", GITHUB_RUN_ID="1")
    env.update({k: str(v) for k, v in (step.get("env") or {}).items()})
    return subprocess.run([bash, "--noprofile", "--norc", "-eo", "pipefail", "step.sh"],
                          cwd=folder, env=env, capture_output=True, text=True,
                          timeout=60), folder


# How pytest can end in the pull request step: what it prints, its exit code, is that green?
PYTEST_ENDS = {
    "at-floor": ("{floor} passed, 5 skipped in 1.00s\n", 0, True),
    "warnings": ("{floor} passed, 5 skipped, 2 warnings in 1.00s\n", 0, True),
    "below": ("{below} passed, 6 skipped in 1.00s\n", 0, False),
    # Nit 15: an earlier line with "N passed" in it must not stand in for the
    # summary, which is the last line.
    "earlier-line": ("test_x.py::test_y {above} passed checks\n{below} passed in 1.00s\n",
                     0, False),
    "failed": ("3 failed, {floor} passed in 1.00s\n", 1, False),
    "collection-error": ("ERROR collecting test_x.py\n1 error in 0.10s\n", 2, False),
}
# The exit codes of the nightly harness, with the title of the annotation.
LANE_R_ENDS = [
    (0, None), (1, "Lane R regression"), (2, "Lane R error"), (3, "Lane R refused"),
    (4, "Lane R compared too few"), (137, "Lane R crashed")]


def _outcomes():
    """(name, step, what the harness prints, its exit code) of every run in the shell."""
    floor = _floor()
    for name, (log, rc, _green) in PYTEST_ENDS.items():
        yield name, _eval_step(), log.format(floor=floor, below=floor - 1, above=floor + 1), rc
    for rc, _title in LANE_R_ENDS:
        yield rc, _lane_r_step(), "compared 5, skipped 15, regressions 0\n", rc


def _shell_said(programs, name):
    if name not in programs:
        pytest.skip("no POSIX bash on this machine")
    return programs[name].result()


@pytest.mark.parametrize("end", list(PYTEST_ENDS))
def test_the_pull_request_step_is_red_below_the_floor_or_on_a_failure(programs, end):
    green = PYTEST_ENDS[end][2]
    out, _folder = _shell_said(programs, end)
    assert (out.returncode == 0) is green, out.stdout + out.stderr


@pytest.mark.parametrize("rc, title", LANE_R_ENDS)
def test_the_nightly_step_exits_with_the_harness_code(programs, rc, title):
    """Every non-zero code of the harness turns the step red, with its annotation."""
    out, folder = _shell_said(programs, rc)
    assert out.returncode == rc, out.stdout + out.stderr
    if title:
        assert f"::error title={title}::" in out.stdout, out.stdout
    else:
        assert "::error" not in out.stdout, out.stdout
    assert "Agent-eval Lane R (replay-gate)" in (folder / "summary.md").read_text(
        encoding="utf-8")
