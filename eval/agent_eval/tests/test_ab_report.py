#!/usr/bin/env python3
"""ab_report.py: the A/B arms counted from runs/<id>/report.json.

No KB, no model, no CLI. Run: py -3.11 -m pytest eval/agent_eval/tests/test_ab_report.py -q
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

AGENT_EVAL_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AGENT_EVAL_DIR))

import ab_report as A  # noqa: E402


def _g(loaded=False, load_turn=None, build_turn=None, reads=0, experts=0):
    return {"skills_offered": ["core"] if loaded is not None else None,
            "skill_loads": [{"skill": "core", "turn": load_turn, "ok": True}] if loaded else [],
            "skills_loaded": ["core"] if loaded else [],
            "first_skill_load_turn": load_turn if loaded else None,
            "skill_file_reads": [{"file": "core/r.md", "turn": 2, "ok": True}] * reads,
            "other_reads": 0,
            "expert_fetches": [{"expert": "critic", "phase": "build", "part": 1,
                                "turn": 3, "ok": True}] * experts,
            "experts_fetched": ["critic/build"] if experts else [],
            "first_build_turn": build_turn}


def _trial(verdict, cost=0.3, turns=10, guidance=None):
    adv = {"cost_usd": cost, "turns": turns, "kb_first_ratio": 0.5}
    if guidance is not None:
        adv["guidance"] = guidance
    return {"verdict": verdict, "advisory": adv}


def _write(runs, rid, report):
    (runs / rid).mkdir(parents=True)
    (runs / rid / "report.json").write_text(json.dumps(report), encoding="utf-8")


def _runs(tmp_path):
    runs = tmp_path / "runs"
    _write(runs, "ab-skill-1", {"lane": "model", "arm": {"config": "skills", "experts": True,
                                                        "skills": ["core"]},
                                "scenarios": {
        "s01": {"trials": [_trial("PASS", 0.4, 12, _g(True, 1, 5, reads=1, experts=1)),
                           _trial("FAIL", 0.5, 14, _g(True, 7, 5))]},
        "s02": {"trials": [_trial("ERROR", 0.1, 3, _g(False)),
                           {"verdict": "SKIP", "error": "no TD"}]}}})
    _write(runs, "old-guided", {"lane": "model", "scenarios": {
        "s01": {"trials": [_trial("PASS", 0.3)]}}})
    _write(runs, "replay-x", {"lane": "replay", "scenarios": {}})
    return runs


def test_labels():
    assert A.arm_label({"config": "bare", "experts": False}) == "none-experts"
    assert A.arm_label({"config": "guided", "experts": True}) == "pasted+experts"
    assert A.arm_label({"config": "skills", "experts": True}) == "skill+experts"
    assert A.arm_label(None) == "?"


def test_summary_of_a_skill_arm_run(tmp_path):
    row, = A.rows(["ab-skill-1"], _runs(tmp_path))
    assert row["arm"] == "skill+experts" and row["trials"] == 3       # SKIP left out
    assert (row["pass"], row["fail"], row["error"], row["pass_rate"]) == (1, 1, 1, 0.5)
    assert row["cost_usd_total"] == 1.0 and row["cost_usd_median"] == 0.4
    assert row["recorded"] == 3 and row["skill_loaded"] == 2
    assert row["skill_loaded_before_build"] == 1                     # turn 7 > build turn 5
    assert row["skill_files_read"] == 1
    assert row["expert_trials"] == 1 and row["expert_calls"] == 1


def test_by_scenario_and_old_runs(tmp_path):
    runs = _runs(tmp_path)
    table = A.rows(["ab-skill-1", "old-guided", "replay-x"], runs, by_scenario=True)
    assert [(r["run"], r["scenario"]) for r in table] == [
        ("ab-skill-1", "s01"), ("ab-skill-1", "s02"), ("old-guided", "s01")]
    old = table[-1]
    assert old["arm"] == "?" and old["skill_loaded"] is None and old["expert_calls"] is None
    text = A.render(table)
    assert text.splitlines()[0].split()[:3] == ["run", "arm", "scen"]
    assert "old-guided" in text and " - " in text


def test_globs_and_main(tmp_path, capsys):
    runs = _runs(tmp_path)
    assert A.expand(["ab-*", "old-guided"], runs) == ["ab-skill-1", "old-guided"]
    assert A.main(["ab-*", "--json", "--runs-dir", str(runs)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data[0]["skill_loaded"] == 2
