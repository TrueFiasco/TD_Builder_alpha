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
import sys
from pathlib import Path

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
# the comparison: a regression is an exit code; skips are counted
# ---------------------------------------------------------------------------
def _compare(tmp_path, verdicts: dict, *, prior_ident=None, cur_ident=None):
    ident = {f: "v" for f in identity.AGENT_IDENTITY_FIELDS}
    ident.update(model_id=None, cli_version=None)
    base = {"identity": dict(prior_ident or ident),
            "scenarios": {sid: {"pass_rate": 1.0} for sid in verdicts}}
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(base), encoding="utf-8")
    results = {sid: [S.ScoreResult(scenario_id=sid, lane="replay", verdict=v,
                                   error="why" if v == "SKIP" else None)]
               for sid, v in verdicts.items()}
    sweep = {"lane": "replay", "identity": dict(cur_ident or ident), "results": results}
    args = argparse.Namespace(compare=str(path), allow_identity_drift=False)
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


def test_compare_kb_drift_still_refuses(tmp_path):
    ident = {f: "v" for f in identity.AGENT_IDENTITY_FIELDS}
    ident.update(model_id=None, cli_version=None)
    assert _compare(tmp_path, {"s09": "PASS"}, prior_ident=ident,
                    cur_ident=dict(ident, kb_sha="other")) == 3

