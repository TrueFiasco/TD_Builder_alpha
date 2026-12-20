#!/usr/bin/env python3
r"""Count what the A/B arms did: one row per model-lane run (AB_GUIDANCE.md).

  py -3.11 eval/agent_eval/ab_report.py ab-none-1 ab-pasted-1 ab-skill-1 ab-skillx-1
  py -3.11 eval/agent_eval/ab_report.py ab-*            # a glob over runs/
  py -3.11 eval/agent_eval/ab_report.py ab-* --by-scenario
  py -3.11 eval/agent_eval/ab_report.py ab-* --json

Reads runs/<run-id>/report.json only: the run's arm and, per trial, the
verdict, the advisory cost/turns/KB-first ratio and the guidance-uptake record
(score.py guidance_uptake). Runs made before the record existed show "-" in
its columns. Counts only trials that ran: SKIP is left out, ERROR is counted
apart and kept out of the pass rate (the harness's own rule). Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

RUNS_DIR = Path(__file__).resolve().parent / "runs"

ARM_LABELS = {"bare": "none", "guided": "pasted", "skills": "skill"}


def arm_label(arm: dict | None) -> str:
    """none | pasted | skill, '+experts' or '-experts'; '?' for old runs."""
    if not arm:
        return "?"
    base = ARM_LABELS.get(arm.get("config"), str(arm.get("config")))
    return base + ("+experts" if arm.get("experts", True) else "-experts")


def _median(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 4) if xs else None


def guidance_counts(gs: list) -> dict:
    """Over recorded guidance uptakes: trials that loaded a skill (and of those, before
    their first build), trials that fetched an expert, and expert calls."""
    loaded = [g for g in gs if g["skills_loaded"]]
    return {
        "skill_loaded": len(loaded),
        "skill_loaded_before_build": sum(
            1 for g in loaded if g["first_build_turn"] is None
            or (g["first_skill_load_turn"] or 0) <= g["first_build_turn"]),
        "expert_trials": sum(1 for g in gs if g["experts_fetched"]),
        "expert_calls": sum(len(g["expert_fetches"]) for g in gs),
    }


def summarize(trials: list) -> dict:
    """Totals over trial dicts as report.json stores them."""
    ran = [t for t in trials if t.get("verdict") != "SKIP"]
    scored = [t for t in ran if t.get("verdict") in ("PASS", "FAIL")]
    guid = [(t.get("advisory") or {}).get("guidance") for t in ran]
    has = [g for g in guid if g is not None]
    counts = guidance_counts(has)
    adv = [t.get("advisory") or {} for t in ran]
    return {
        "trials": len(ran),
        "pass": sum(1 for t in scored if t["verdict"] == "PASS"),
        "fail": sum(1 for t in scored if t["verdict"] == "FAIL"),
        "error": sum(1 for t in ran if t.get("verdict") == "ERROR"),
        "pass_rate": round(sum(1 for t in scored if t["verdict"] == "PASS") / len(scored), 3)
        if scored else None,
        "cost_usd_total": round(sum(a.get("cost_usd") or 0 for a in adv), 4),
        "cost_usd_median": _median([a.get("cost_usd") for a in adv]),
        "turns_median": _median([a.get("turns") for a in adv]),
        "kb_first_ratio_median": _median([a.get("kb_first_ratio") for a in adv]),
        "recorded": len(has),
        "skill_loaded": counts["skill_loaded"] if has else None,
        "skill_loaded_before_build": counts["skill_loaded_before_build"] if has else None,
        "skill_files_read": sum(len(g["skill_file_reads"]) for g in has) if has else None,
        "expert_trials": counts["expert_trials"] if has else None,
        "expert_calls": counts["expert_calls"] if has else None,
    }


def load_run(run_id: str, runs_dir: Path = RUNS_DIR) -> dict:
    report = json.loads((runs_dir / run_id / "report.json").read_text(encoding="utf-8"))
    return report


def rows(run_ids, runs_dir: Path = RUNS_DIR, by_scenario: bool = False) -> list:
    out = []
    for rid in run_ids:
        rep = load_run(rid, runs_dir)
        if rep.get("lane") != "model":
            continue
        groups = ({sid: s["trials"] for sid, s in rep["scenarios"].items()} if by_scenario
                  else {"*": [t for s in rep["scenarios"].values() for t in s["trials"]]})
        for sid, trials in sorted(groups.items()):
            row = {"run": rid, "arm": arm_label(rep.get("arm")), "scenario": sid}
            row.update(summarize(trials))
            out.append(row)
    return out


def _cell(v):
    return "-" if v is None else str(v)


def render(table: list) -> str:
    cols = ["run", "arm", "scenario", "trials", "pass", "fail", "error", "pass_rate",
            "cost_usd_median", "cost_usd_total", "turns_median", "kb_first_ratio_median",
            "skill_loaded", "skill_loaded_before_build", "skill_files_read",
            "expert_trials", "expert_calls"]
    head = ["run", "arm", "scen", "n", "P", "F", "E", "pass", "$med", "$sum", "turns",
            "kb1st", "skill", "early", "reads", "exp.n", "exp.calls"]
    grid = [head] + [[_cell(r[c]) for c in cols] for r in table]
    widths = [max(len(row[i]) for row in grid) for i in range(len(head))]
    return "\n".join("  ".join(cell.ljust(w) for cell, w in zip(row, widths)).rstrip()
                     for row in grid)


def expand(patterns, runs_dir: Path = RUNS_DIR) -> list:
    out = []
    for p in patterns:
        hits = sorted(d.name for d in runs_dir.glob(p) if (d / "report.json").is_file())
        out.extend(h for h in (hits or [p]) if h not in out)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="A/B guidance arms: one row per run")
    ap.add_argument("runs", nargs="+", help="run ids or globs under runs/")
    ap.add_argument("--by-scenario", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--runs-dir", default=None, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    runs_dir = Path(args.runs_dir) if args.runs_dir else RUNS_DIR
    table = rows(expand(args.runs, runs_dir), runs_dir, args.by_scenario)
    print(json.dumps(table, indent=2) if args.json else render(table))
    print("\nskill = trials that loaded a skill; early = of those, loaded before the "
          "first build; exp.n = trials that fetched an expert. '-' = run made before "
          "the uptake record existed.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
