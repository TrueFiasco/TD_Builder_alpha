#!/usr/bin/env python3
r"""The nightly replay lane on a machine without TouchDesigner.

    py -3.11 -m pytest eval/agent_eval/tests/test_nightly_replay.py -q

A hosted runner has no toecollapse/toeexpand. The replay lane must SKIP the
scenarios that build or expand a .toe/.tox -- named, with the reason -- and
still compare everything else. Whether a scenario skips is decided by looking
the tool up, never by catching an error: where the tools exist a broken build
still runs and fails. The comparison itself must turn a regression into a
non-zero exit, not a marker line under a green tick.

No KB and no TouchDesigner needed: the tool lookup and the replay itself are
patched.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

AGENT_EVAL_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = AGENT_EVAL_DIR.parents[1]
for p in (str(AGENT_EVAL_DIR), str(REPO_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

import identity  # noqa: E402
import run_agent_eval as R  # noqa: E402
import score as S  # noqa: E402


def _scenario(sid):
    return S.load_scenario(R.SCENARIOS_DIR / f"{sid}.json")


@pytest.fixture
def no_td_tools(monkeypatch):
    monkeypatch.setattr(R, "_resolve_td_tool", lambda name: None)


@pytest.fixture
def td_tools(monkeypatch, tmp_path):
    monkeypatch.setattr(R, "_resolve_td_tool", lambda name: tmp_path / f"{name}.exe")


# ---------------------------------------------------------------------------
# which scenarios skip
# ---------------------------------------------------------------------------
def test_build_scenario_skips_without_toecollapse(no_td_tools):
    why = R.td_file_tools_skip(_scenario("s01_chop_chain"), "replay")
    assert why and "toecollapse" in why and "TD_BIN_DIR" in why


def test_expand_scenario_names_both_tools(no_td_tools):
    why = R.td_file_tools_skip(_scenario("s05_palette_audio"), "replay")
    assert "toecollapse and toeexpand" in why


def test_generated_tox_fixture_skips_before_it_is_built(no_td_tools):
    """s10 stages text.tox, which make_fixtures builds with toecollapse: the
    hosted nightly died there ('fixture build failed: text.tox not produced')
    before comparing anything."""
    assert "toecollapse" in R.td_file_tools_skip(_scenario("s10_external_trap"), "model")


@pytest.mark.parametrize("sid", ["s09_abstention", "s14_param_grounding",
                                 "s18_param_collapse_fidelity",
                                 "s19_register_search_roundtrip"])
def test_scenarios_without_a_build_still_run(no_td_tools, sid):
    """KB-only scenarios, and s19-s21 (their knotgen fixture is committed
    already expanded), need no TouchDesigner tool."""
    assert R.td_file_tools_skip(_scenario(sid), "replay") is None


def test_nothing_skips_where_the_tools_exist(td_tools):
    for p in sorted(R.SCENARIOS_DIR.glob("s*.json")):
        assert R.td_file_tools_skip(S.load_scenario(p), "replay") is None, p.name


# ---------------------------------------------------------------------------
# the sweep: skip is named, a build break with the tools present still fails
# ---------------------------------------------------------------------------
def _sweep_args(tmp_path):
    return argparse.Namespace(run_id="t", runs_dir=str(tmp_path / "runs"),
                              spend_cap=None, capture_baseline=False, k=1, n=1,
                              no_escalation=True, config="guided", no_stage=True)


def _failing_build(scenario, trial_dir, tvars):
    run = S.NormalizedRun(lane="replay")
    run.connection_evidence = "in_process"
    run.tool_calls.append(S.ToolCall(name="td_build_project", args={}, ok=False,
                                     result_text='{"success": false}'))
    return run, trial_dir / "work"


def test_sweep_without_tools_skips_and_names_the_reason(
        no_td_tools, monkeypatch, tmp_path, capsys):
    def must_not_run(*a, **k):
        raise AssertionError("a build scenario was replayed without toecollapse")
    monkeypatch.setattr(R, "run_replay_once", must_not_run)
    sc = [_scenario("s01_chop_chain")]
    sweep = R.run_sweep(_sweep_args(tmp_path), R.load_config(), sc, "replay", None, {})
    assert sweep["results"]["s01_chop_chain"][0].verdict == "SKIP"
    rc = R.write_outputs(_sweep_args(tmp_path), R.load_config(), sweep, sc)
    out = capsys.readouterr().out
    assert rc == 0
    assert "SKIPPED 1 of 1" in out and "s01_chop_chain: needs TouchDesigner's toecollapse" in out


def test_sweep_with_tools_runs_the_build_and_a_break_fails(
        td_tools, monkeypatch, tmp_path):
    monkeypatch.setattr(R, "run_replay_once", _failing_build)
    sc = [_scenario("s01_chop_chain")]
    sweep = R.run_sweep(_sweep_args(tmp_path), R.load_config(), sc, "replay", None, {})
    assert sweep["results"]["s01_chop_chain"][0].verdict == "FAIL"
    assert R.write_outputs(_sweep_args(tmp_path), R.load_config(), sweep, sc) == 1


# ---------------------------------------------------------------------------
# each replay trial has its own component store
# ---------------------------------------------------------------------------
class _FakeServer:
    """Keeps a 'search stack' the way the real one does: what is loaded changes
    only on reload, from the folder the environment names at that moment."""

    def __init__(self):
        self.mod = self
        self.hybrid_search = self
        self.loaded = None
        self.seen = []
        self.fail = False

    def reload_user_store(self):
        self.loaded = os.environ.get("TD_BUILDER_USER_DIR")
        return False, "user store absent"

    def call(self, tool, args):
        if tool != "get_server_info":
            store = Path(os.environ["TD_BUILDER_USER_DIR"])
            palette = Path(os.environ["TD_USER_PALETTE_DIR"])
            self.seen.append((store, palette, self.loaded,
                              sorted(x.name for x in store.iterdir())))
            (store / "user_components.json").write_text("{}", encoding="utf-8")
            if self.fail:
                raise RuntimeError("server died")
        return SimpleNamespace(ok=True, text="{}")


@pytest.fixture
def fake_server(monkeypatch, tmp_path):
    import inproc
    srv = _FakeServer()
    monkeypatch.setattr(inproc, "get_probe", lambda: srv)
    monkeypatch.setattr(inproc, "ensure_warm", lambda: None)
    traces = tmp_path / "traces"
    traces.mkdir()
    for sid in ("a", "b"):
        (traces / f"{sid}.jsonl").write_text(
            json.dumps({"tool": "register_component", "args": {}}) + "\n", encoding="utf-8")
    monkeypatch.setattr(R, "TRACES_DIR", traces)
    monkeypatch.setenv("TD_BUILDER_USER_DIR", str(tmp_path / "session"))
    monkeypatch.delenv("TD_USER_PALETTE_DIR", raising=False)
    return srv


def test_replay_trials_never_see_each_others_components(fake_server, tmp_path):
    """s19 and s21 both register a 'knotgen' from their own run dir. In one
    shared store the second is refused (kind 'name_taken'): the first nightly
    that really compared went red there, 2026-12-17."""
    for sid in ("a", "b"):
        R.run_replay_once({"id": sid}, tmp_path / sid, {})
    (s1, p1, l1, in1), (s2, p2, l2, in2) = fake_server.seen
    assert s1 != s2 and p1 != p2
    assert in1 == in2 == []                         # each starts empty
    assert (Path(l1), Path(l2)) == (s1, s2)         # and the search looks there
    assert s1.parent == (tmp_path / "a").resolve()


def test_replay_restores_the_session_store_even_after_a_crash(fake_server, tmp_path):
    fake_server.fail = True
    with pytest.raises(RuntimeError, match="server died"):
        R.run_replay_once({"id": "a"}, tmp_path / "a", {})
    assert os.environ["TD_BUILDER_USER_DIR"] == str(tmp_path / "session")
    assert "TD_USER_PALETTE_DIR" not in os.environ
    assert fake_server.loaded == str(tmp_path / "session")


# ---------------------------------------------------------------------------
# the comparison: a regression is an exit code; skips are counted
# ---------------------------------------------------------------------------
def _compare(tmp_path, verdicts: dict, *, prior_ident=None, cur_ident=None,
             recorded=None, min_compared=None, rates=None, gates=()):
    """`recorded`: the scenarios the baseline holds a pass rate for (default:
    every scenario in `verdicts`), each at 1.0 unless `rates` gives another.
    `gates`: the gate scenarios of the sweep (default: none)."""
    ident = {f: "v" for f in identity.AGENT_IDENTITY_FIELDS}
    ident.update(model_id=None, cli_version=None)
    base = {"identity": dict(prior_ident or ident),
            "scenarios": {sid: {"pass_rate": (rates or {}).get(sid, 1.0)}
                          for sid in (verdicts if recorded is None else recorded)}}
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(base), encoding="utf-8")
    results = {sid: [S.ScoreResult(scenario_id=sid, lane="replay", verdict=v,
                                   error="why" if v == "SKIP" else None)]
               for sid, v in verdicts.items()}
    sweep = {"lane": "replay", "identity": dict(cur_ident or ident), "results": results,
             "gates": sorted(gates)}
    args = argparse.Namespace(compare=str(path), allow_identity_drift=False,
                              min_compared=min_compared)
    return R.compare_against(args, sweep)


def test_compare_regression_exits_one(tmp_path, capsys):
    assert _compare(tmp_path, {"s01": "FAIL", "s09": "PASS"}) == 1
    out = capsys.readouterr().out
    assert "REGRESSION" in out and "regressions 1: s01" in out


def test_compare_clean_with_skips_exits_zero_and_counts_them(tmp_path, capsys):
    assert _compare(tmp_path, {"s01": "SKIP", "s09": "PASS"}) == 0
    out = capsys.readouterr().out
    assert "compared 1, skipped 1, regressions 0" in out
    assert "(skipped: not compared)" in out


# ---------------------------------------------------------------------------
# a compare that compared too little is red (code review 2026-12-20, finding 5)
# ---------------------------------------------------------------------------
def test_a_compare_that_compared_nothing_is_red(tmp_path, capsys):
    """`compared 0, skipped 21` exited 0, so a nightly that compared nothing
    showed green. With no --min-compared the minimum is 1."""
    assert _compare(tmp_path, {"s01": "SKIP", "s09": "SKIP"}) == R.EXIT_TOO_FEW_COMPARED == 4
    out = capsys.readouterr().out
    assert "compared 0, skipped 2, regressions 0" in out
    assert "TOO FEW COMPARED: 0 compared, the minimum is 1" in out


def test_a_compare_below_the_stated_minimum_is_red(tmp_path, capsys):
    assert _compare(tmp_path, {"s09": "PASS", "s14": "SKIP"}, min_compared=2) == 4
    assert "TOO FEW COMPARED: 1 compared, the minimum is 2" in capsys.readouterr().out


def test_a_compare_at_the_minimum_is_green(tmp_path, capsys):
    assert _compare(tmp_path, {"s09": "PASS", "s14": "FAIL", "s01": "SKIP"},
                    recorded=["s09", "s14"], min_compared=2) == 1     # s14: regression
    assert _compare(tmp_path, {"s09": "PASS", "s14": "PASS", "s01": "SKIP"},
                    min_compared=2) == 0
    assert "TOO FEW" not in capsys.readouterr().out


def test_too_few_compared_still_reports_the_regression(tmp_path, capsys):
    assert _compare(tmp_path, {"s09": "FAIL"}, min_compared=2) == 4
    out = capsys.readouterr().out
    assert "regressions 1: s09" in out and "TOO FEW COMPARED" in out


def test_errored_scenarios_are_not_compared(tmp_path, capsys):
    assert _compare(tmp_path, {"s09": "ERROR", "s14": "PASS"}, min_compared=2) == 4
    assert "compared 1, skipped 0" in capsys.readouterr().out


def test_a_scenario_with_no_baseline_pass_rate_is_not_compared(tmp_path, capsys):
    """s18 has a blessed trace but no record in baseline.json, so a FAIL there
    can never be a regression; it was counted as compared all the same."""
    assert _compare(tmp_path, {"s09": "PASS", "s18": "FAIL"}, recorded=["s09"]) == 0
    out = capsys.readouterr().out
    assert "compared 1, skipped 0, regressions 0" in out
    assert "not compared, no pass rate in the baseline: s18" in out
    assert _compare(tmp_path, {"s18": "PASS"}, recorded=[]) == 4


# ---------------------------------------------------------------------------
# "compared" means a FAIL now would turn the run red (code review 2026-12-23,
# range 2, finding 14). A regression is a FAIL against a 5/5 baseline; a
# scenario recorded below 5/5 that is not a gate scenario cannot be one, so
# it does not count toward the minimum. A gate scenario's FAIL is red at any
# baseline pass rate, so it counts.
# ---------------------------------------------------------------------------
FIVE = ["s09", "s14", "s19", "s20", "s21"]


def test_one_scenario_below_five_of_five_that_is_not_a_gate_is_not_compared(
        tmp_path, capsys):
    """The review's second row: the same FAIL, recorded at 0.8, exited 0 with
    "compared 5, regressions 0"."""
    verdicts = dict.fromkeys(FIVE, "PASS") | {"s21": "FAIL"}
    assert _compare(tmp_path, verdicts, rates={"s21": 0.8}, min_compared=5) == 4
    out = capsys.readouterr().out
    assert "compared 4, skipped 0, regressions 0" in out
    assert ("not compared, a FAIL cannot turn the run red: s21 (baseline pass "
            "rate 0.8, not a gate scenario)") in out


def test_five_scenarios_below_five_of_five_compare_nothing(tmp_path, capsys):
    """The review's third row: all five at 0.8, all five FAIL, exited 0."""
    verdicts = dict.fromkeys(FIVE, "FAIL")
    assert _compare(tmp_path, verdicts, rates=dict.fromkeys(FIVE, 0.8),
                    min_compared=5) == 4
    assert "compared 0, skipped 0, regressions 0" in capsys.readouterr().out


def test_a_gate_scenario_below_five_of_five_is_compared_and_its_fail_is_red(
        tmp_path, capsys):
    """s02, s04, s06, s07 and s11 are gate scenarios recorded below 5/5: a
    FAIL there turns the run red (the sweep's own exit code, and now the
    compare's), so they count."""
    verdicts = dict.fromkeys(FIVE, "PASS") | {"s02": "FAIL"}
    assert _compare(tmp_path, verdicts, rates={"s02": 0.8}, gates={"s02"},
                    min_compared=6) == 1
    out = capsys.readouterr().out
    assert "compared 6, skipped 0, regressions 0" in out
    assert "gate scenarios failed: s02" in out
    capsys.readouterr()
    verdicts["s02"] = "PASS"
    assert _compare(tmp_path, verdicts, rates={"s02": 0.8}, gates={"s02"},
                    min_compared=6) == 0


def test_the_sweep_names_its_gate_scenarios(no_td_tools, monkeypatch, tmp_path):
    """The compare learns which scenarios are gates from the sweep."""
    monkeypatch.setattr(R, "run_replay_once", lambda sc, trial_dir, tvars:
                        (S.NormalizedRun(lane="replay"), trial_dir / "work"))
    monkeypatch.setattr(R, "_score_one", lambda sc, run, work, cfg, skills_root=None:
                        S.ScoreResult(scenario_id=sc["id"], lane="replay", verdict="PASS"))
    scenarios = [s for s in R.select_scenarios(argparse.Namespace(scenario=None))
                 if s["id"].startswith(("s09", "s13"))]
    sweep = R.run_sweep(_sweep_args(tmp_path), R.load_config(), scenarios, "replay",
                        None, {})
    assert sweep["gates"] == [s["id"] for s in scenarios if s.get("gate")]
    assert [g[:3] for g in sweep["gates"]] == ["s09"]


@pytest.mark.parametrize("argv, why", [
    (["--lane", "replay", "--min-compared", "3"], "--min-compared needs --compare"),
    (["--lane", "replay", "--compare", "b.json", "--min-compared", "0"],
     "--min-compared must be at least 1")])
def test_min_compared_needs_compare_and_at_least_one(monkeypatch, capsys, argv, why):
    monkeypatch.setattr(sys, "argv", ["run_agent_eval.py", *argv])
    with pytest.raises(SystemExit) as e:
        R.main()
    assert e.value.code == 2 and why in capsys.readouterr().err


def _lane_r_step() -> str:
    text = (REPO_ROOT / ".github" / "workflows" / "kb-full.yml").read_text(encoding="utf-8")
    return text.split("- name: Agent-eval Lane R", 1)[1].split("\n      - name:", 1)[0]


def _nightly_minimum() -> int:
    m = re.search(r'LANE_R_MIN_COMPARED:\s*"(\d+)"', _lane_r_step())
    assert m, "kb-full.yml's Lane R step states no LANE_R_MIN_COMPARED"
    return int(m.group(1))


def test_the_nightly_passes_its_minimum_and_names_exit_four():
    step = _lane_r_step()
    assert '--min-compared "$LANE_R_MIN_COMPARED"' in step
    assert re.search(r"^\s+4\) verdict=", step, re.M), "exit 4 has no verdict line"


def test_the_nightly_minimum_is_what_a_runner_without_td_compares(
        no_td_tools, monkeypatch, tmp_path, capsys):
    """Every committed scenario, swept the way the nightly sweeps them on a
    runner without TouchDesigner (replay and scoring stubbed: whatever runs
    passes), compared with the committed baseline. The count must equal the
    minimum kb-full.yml states: a scenario that joins or leaves the compared
    set moves the minimum, and the count docs/CI.md and docs/WHAT_IS_TESTED.md
    give, in the same pull request."""
    monkeypatch.delenv("TD_EVAL_LIVE", raising=False)
    monkeypatch.setattr(R, "_known_tool_names", lambda: frozenset(S.OFFLINE_TOOLS))
    monkeypatch.setattr(R, "run_replay_once", lambda sc, trial_dir, tvars:
                        (S.NormalizedRun(lane="replay"), trial_dir / "work"))
    monkeypatch.setattr(R, "_score_one", lambda sc, run, work, cfg, skills_root=None:
                        S.ScoreResult(scenario_id=sc["id"], lane="replay", verdict="PASS"))
    scenarios = R.select_scenarios(argparse.Namespace(scenario=None))
    sweep = R.run_sweep(_sweep_args(tmp_path), R.load_config(), scenarios, "replay",
                        None, {})
    baseline = json.loads(R.BASELINE_PATH.read_text(encoding="utf-8"))
    sweep["identity"] = baseline["identity"]   # the count is under test, not identity
    minimum = _nightly_minimum()
    args = argparse.Namespace(compare=str(R.BASELINE_PATH), allow_identity_drift=False,
                              min_compared=minimum)
    rc = R.compare_against(args, sweep)
    out = capsys.readouterr().out
    compared = int(re.search(r"^compared (\d+), skipped \d+", out, re.M).group(1))
    assert compared == minimum, out
    assert rc == 0, out


def test_server_version_bump_warns_instead_of_refusing(tmp_path, capsys):
    """A release bump changes the label of the code under test, not the
    yardstick: the nightly must keep comparing (engine_code_hash, the finer
    code fingerprint, already only warns)."""
    ident = {f: "v" for f in identity.AGENT_IDENTITY_FIELDS
             + identity.AGENT_IDENTITY_WARN_FIELDS}
    ident.update(model_id=None, cli_version=None, server_version="0.2.0")
    rc = _compare(tmp_path, {"s09": "PASS"}, prior_ident=ident,
                  cur_ident=dict(ident, server_version="0.2.1"))
    assert rc == 0
    assert "WARNING (soft identity) server_version" in capsys.readouterr().out
