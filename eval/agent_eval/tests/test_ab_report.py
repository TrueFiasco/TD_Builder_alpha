#!/usr/bin/env python3
"""ab_report.py: the A/B arms counted from runs/<id>/report.json.

No KB, no model, no CLI. Run: py -3.11 -m pytest eval/agent_eval/tests/test_ab_report.py -q
"""
from __future__ import annotations

import json
import re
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
    assert row["skill_files_read"] == 1 and row["skill_file_reads_failed"] == 0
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


# ---------------------------------------------------------------------------
# which files of the skill were read (ticket 116)
# ---------------------------------------------------------------------------
OFFERED = ["core/SKILL.md", "core/glsl.md", "core/live.md", "core/offline.md"]


def _reads(*reads, build=5, experts=()):
    """An uptake record: reads are (file, turn) or (file, turn, False)."""
    return dict(_g(True, 1, build),
                skill_file_reads=[{"file": f"core/{r[0]}", "turn": r[1],
                                   "ok": len(r) < 3 or r[2]} for r in reads],
                experts_fetched=list(experts))


def _row(tmp_path, trials, expected=None, offered=OFFERED, sid="s01", config="skills"):
    arm = {"config": config, "experts": True, "skills": ["core"]}
    if offered is not None:
        arm["skill_files"] = offered
    _write(tmp_path / "runs", "r", {"lane": "model", "arm": arm,
                                    "scenarios": {sid: {"trials": trials}}})
    row, = A.rows(["r"], tmp_path / "runs", expected=expected or {})
    return row


def _files(row):
    return {f["file"]: f for f in row["skill_files"]}


def test_a_file_read_before_the_build_and_one_read_after_it(tmp_path):
    row = _row(tmp_path, [_trial("PASS", guidance=_reads(("glsl.md", 2), ("glsl.md", 7))),
                          _trial("PASS", guidance=_reads(("glsl.md", 6))),
                          # the same response as the build: its text came too late
                          _trial("FAIL", guidance=_reads(("glsl.md", 5)))])
    glsl = _files(row)["core/glsl.md"]
    assert (glsl["trials"], glsl["read"], glsl["read_before_build"]) == (3, 3, 1)
    assert [t["read_before_build"] for t in row["trial_files"]] == [["core/glsl.md"], [], []]
    assert "glsl.md@6 late" in A.render_files([row])


def test_every_file_of_the_skill_has_a_row(tmp_path):
    """A file nobody opened is the finding, so it may not be missing. The core
    file comes with the Skill call and has no row until a trial Reads it too."""
    row = _row(tmp_path, [_trial("PASS", guidance=_reads(("offline.md", 2)))])
    assert {f: r["read"] for f, r in _files(row).items()} == {
        "core/glsl.md": 0, "core/live.md": 0, "core/offline.md": 1}


def test_an_expected_file_that_was_not_read_is_a_miss_and_the_verdict_stands(tmp_path):
    trials = [_trial("PASS", guidance=_reads(("offline.md", 2), ("live.md", 3))),
              _trial("FAIL", guidance=_reads(("offline.md", 2), ("glsl.md", 2),
                                             experts=["td_glsl_expert/build"])),
              _trial("ERROR", guidance=_reads(("offline.md", 2)))]
    want = {"s01": ["core/offline.md", "core/glsl.md"]}
    row = _row(tmp_path, trials, want)
    assert (row["pass"], row["fail"], row["error"], row["pass_rate"]) == (1, 1, 1, 0.5)
    first, second, error = row["trial_files"]
    assert first["verdict"] == "PASS"
    assert first["expected_read"] == ["core/offline.md"]
    assert first["expected_not_read"] == ["core/glsl.md"]
    assert first["read_not_expected"] == ["core/live.md"]
    assert second["expected_not_read"] == [] and second["read_not_expected"] == []
    files = _files(row)
    # the ERROR trial is no miss; what it did read is counted apart
    assert {k: files["core/glsl.md"][k] for k in (
        "trials", "read", "expected", "expected_not_read", "read_in_error_trials")} == {
        "trials": 2, "read": 1, "expected": 2, "expected_not_read": 1,
        "read_in_error_trials": 0}
    assert files["core/offline.md"]["read_in_error_trials"] == 1
    assert files["core/live.md"]["expected"] == 0
    assert files["core/live.md"]["read_not_expected"] == 1
    text = A.render_files([row])
    assert re.search(r"s01 +1 +PASS +offline\.md@2 +glsl\.md +live\.md@3 +-$", text, re.M)
    assert "td_glsl_expert/build" in text


def test_nothing_to_compare_with_is_not_a_miss(tmp_path):
    trials = [_trial("PASS", guidance=_reads(("live.md", 2)))]
    want = {"s01": ["core/offline.md"]}
    # a scenario without an entry
    row = _row(tmp_path / "a", trials, want, sid="s09")
    rec, = row["trial_files"]
    assert rec["expectation"] == "none" and rec["expected_not_read"] is None
    assert _files(row)["core/live.md"]["expected"] is None
    assert "(no expectation)" in A.render_files([row])
    # a run from before the skill's files were recorded
    row = _row(tmp_path / "b", trials, want, offered=None)
    rec, = row["trial_files"]
    assert rec["expectation"] == "files not recorded" and rec["expected_not_read"] is None
    assert list(_files(row)) == ["core/live.md"]
    # a skill that has no file of that name
    row = _row(tmp_path / "c", trials, want, offered=["core/SKILL.md", "core/live.md"])
    rec, = row["trial_files"]
    assert rec["expected_not_read"] == [] and rec["expected_not_in_skill"] == ["core/offline.md"]
    assert "core/offline.md is expected" in A.render_files([row])


def test_failed_reads_are_counted_apart_by_the_name_tried(tmp_path):
    """Round 2's one trial without tools: it read what was there and guessed
    the rest. Its verdict is ERROR, and its reads still show."""
    row = _row(tmp_path, [
        _trial("ERROR", guidance=_reads(("reference.md", 4), ("SKILL.md", 6), ("kb_glsl.md", 7, False),
                                        ("kb_glsl.md", 9, False), ("experts", 9, False),
                                        build=None)),
        _trial("PASS", guidance=_reads())], offered=None)
    assert row["skill_files_read"] == 2 and row["skill_file_reads_failed"] == 3
    assert row["failed_skill_file_reads"] == [
        {"file": "core/experts", "trials": 1, "reads": 1},
        {"file": "core/kb_glsl.md", "trials": 1, "reads": 2}]
    assert {f: (r["trials"], r["read"], r["read_in_error_trials"])
            for f, r in _files(row).items()} == {
        "core/SKILL.md": (1, 0, 1), "core/reference.md": (1, 0, 1)}


def test_arms_without_a_skill_have_no_file_tables(tmp_path, capsys):
    row = _row(tmp_path, [_trial("PASS", guidance=_g(None))], {"s01": ["core/glsl.md"]},
               offered=None, config="guided")
    assert "trial_files" not in row and A.render_files([row]) == ""
    assert A.main(["r", "--runs-dir", str(tmp_path / "runs")]) == 0
    assert "Skill files" not in capsys.readouterr().err


def test_the_expected_files_are_files_the_skills_map_names():
    """The table types file names, so it is held to the skill: a renamed or
    folded file fails here and not as a row of misses after a paid run."""
    raw = json.loads(A.EXPECTED_PATH.read_text(encoding="utf-8"))
    skill = AGENT_EVAL_DIR.parents[1] / "Agents" / raw["skill"]
    linked = set(re.findall(r"\]\(([\w.-]+\.md)", (skill / "SKILL.md").read_text(encoding="utf-8")))
    scenarios = {json.loads(p.read_text(encoding="utf-8"))["id"]
                 for p in (AGENT_EVAL_DIR / "scenarios").glob("s*.json")}
    assert raw["scenarios"] and set(raw["scenarios"]) <= scenarios
    for sid, names in raw["scenarios"].items():
        assert names and len(set(names)) == len(names), sid
        for name in names:
            assert (skill / name).is_file(), f"{sid}: {raw['skill']} has no file {name}"
            assert name in linked, f"{sid}: the map in SKILL.md does not link {name}"
    assert set(A.load_expected()) == set(raw["scenarios"])
