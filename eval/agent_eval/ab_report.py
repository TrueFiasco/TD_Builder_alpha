#!/usr/bin/env python3
r"""Count what the A/B arms did: one row per model-lane run (AB_GUIDANCE.md).

  py -3.11 eval/agent_eval/ab_report.py ab-none-1 ab-pasted-1 ab-skill-1 ab-skillx-1
  py -3.11 eval/agent_eval/ab_report.py ab-*            # a glob over runs/
  py -3.11 eval/agent_eval/ab_report.py ab-* --by-scenario
  py -3.11 eval/agent_eval/ab_report.py ab-* --json

Reads runs/<run-id>/report.json: the run's arm and, per trial, the verdict,
the advisory cost/turns/KB-first ratio and the guidance-uptake record
(score.py guidance_uptake). Runs made before the record existed show "-" in
its columns. Counts only trials that ran: SKIP is left out, ERROR is counted
apart and kept out of the pass rate (the harness's own rule). Stdlib only.

For skill-arm runs three more tables follow: each file of the skill (in how
many trials it was read, and in how many before the first build), the reads
that failed, by the name the model tried, and per trial the files its task
calls for (expected_skill_files.json) beside the files it read. All advisory:
nothing here changes a verdict.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

RUNS_DIR = Path(__file__).resolve().parent / "runs"
EXPECTED_PATH = Path(__file__).resolve().parent / "expected_skill_files.json"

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
        "skill_files_read": sum(1 for g in has for r in g["skill_file_reads"] if r["ok"])
        if has else None,
        "skill_file_reads_failed": sum(1 for g in has for r in g["skill_file_reads"]
                                       if not r["ok"]) if has else None,
        "expert_trials": counts["expert_trials"] if has else None,
        "expert_calls": counts["expert_calls"] if has else None,
    }


# ---------------------------------------------------------------------------
# which files of the skill were read (skill-arm runs)
# ---------------------------------------------------------------------------
def load_expected(path: Path = EXPECTED_PATH) -> dict:
    """{scenario id: [skill files its task calls for]}, named as the uptake
    record names them ("<skill folder>/<file>")."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return {sid: [f"{raw['skill']}/{name}" for name in names]
            for sid, names in raw["scenarios"].items()}


def trial_files(sid: str, n: int, trial: dict, offered: list | None,
                expected: dict) -> dict | None:
    """Trial `n` of scenario `sid`: the skill files it read (file to turn of the
    first read that worked), those it read before its first td_build_project
    call (a read in the same turn as the build is not before it; without a
    build every read is), its failed reads, and, when the scenario has an
    expectation, how the reads compare with it. None without an uptake record.

    `offered`: the files the run's skill has; None for a run from before that
    was recorded. Then, and for a scenario with no entry in `expected`, there
    is nothing to compare with and the expected_* fields are None: not a miss.
    An expected file the skill does not have is no miss either; it is named
    in expected_not_in_skill."""
    g = (trial.get("advisory") or {}).get("guidance")
    if g is None:
        return None
    build = g["first_build_turn"]
    read, failed = {}, []
    for r in g["skill_file_reads"]:
        if r["ok"]:
            read.setdefault(r["file"], r["turn"])
        else:
            failed.append(r["file"])
    want = expected.get(sid)
    rec = {"scenario": sid, "trial": n, "verdict": trial.get("verdict"),
           "first_build_turn": build, "read": read,
           "read_before_build": sorted(f for f, turn in read.items()
                                       if build is None or (turn or 0) < build),
           "failed_reads": failed, "experts_fetched": g["experts_fetched"],
           "expectation": "none" if want is None else
                          "files not recorded" if offered is None else "stated",
           "expected": None, "expected_read": None, "expected_not_read": None,
           "read_not_expected": None, "expected_not_in_skill": None}
    if rec["expectation"] == "stated":
        there = [f for f in want if f in offered]
        rec.update(expected=there,
                   expected_read=[f for f in there if f in read],
                   expected_not_read=[f for f in there if f not in read],
                   read_not_expected=[f for f in read if f not in there],
                   expected_not_in_skill=[f for f in want if f not in offered])
    return rec


def file_counts(recs: list, offered: list | None) -> list:
    """One row per skill file over trial_files records. Counts trials that gave
    a verdict; an ERROR trial's reads are counted apart (read_in_error_trials)
    and a file it did not read is no miss. The file SKILL.md arrives with the
    Skill call, so it has a row only when a trial also read it with Read."""
    scored = [r for r in recs if r["verdict"] in ("PASS", "FAIL")]
    errors = [r for r in recs if r["verdict"] not in ("PASS", "FAIL")]
    judged = [r for r in scored if r["expected"] is not None]
    names = {f for f in offered or () if f.count("/") != 1 or not f.endswith("/SKILL.md")}
    names |= {f for r in recs for f in r["read"]}

    def over(trials, field, f):
        return sum(1 for r in trials if f in r[field])
    return [{"file": f, "trials": len(scored), "read": over(scored, "read", f),
             "read_before_build": over(scored, "read_before_build", f),
             **{k: over(judged, k, f) if judged else None for k in (
                 "expected", "expected_not_read", "read_not_expected")},
             "read_in_error_trials": over(errors, "read", f)} for f in sorted(names)]


def failed_counts(recs: list) -> list:
    """Reads that failed, by the name tried: in how many trials, how often."""
    names = sorted({f for r in recs for f in r["failed_reads"]})
    return [{"file": f, "trials": sum(1 for r in recs if f in r["failed_reads"]),
             "reads": sum(r["failed_reads"].count(f) for r in recs)} for f in names]


def load_run(run_id: str, runs_dir: Path = RUNS_DIR) -> dict:
    report = json.loads((runs_dir / run_id / "report.json").read_text(encoding="utf-8"))
    return report


def rows(run_ids, runs_dir: Path = RUNS_DIR, by_scenario: bool = False,
         expected: dict | None = None) -> list:
    expected = load_expected() if expected is None else expected
    out = []
    for rid in run_ids:
        rep = load_run(rid, runs_dir)
        if rep.get("lane") != "model":
            continue
        arm = rep.get("arm") or {}
        numbered = [(sid, n, t) for sid, s in sorted(rep["scenarios"].items())
                    for n, t in enumerate(s["trials"], 1)]
        groups: dict = {} if by_scenario else {"*": numbered}
        if by_scenario:
            for sid, n, t in numbered:
                groups.setdefault(sid, []).append((sid, n, t))
        for group, items in groups.items():
            row = {"run": rid, "arm": arm_label(rep.get("arm")), "scenario": group}
            row.update(summarize([t for _, _, t in items]))
            if arm.get("config") == "skills":
                offered = arm.get("skill_files")
                recs = [r for r in (trial_files(sid, n, t, offered, expected)
                                    for sid, n, t in items if t.get("verdict") != "SKIP")
                        if r is not None]
                row.update(skill_files=file_counts(recs, offered),
                           failed_skill_file_reads=failed_counts(recs), trial_files=recs)
            out.append(row)
    return out


def _cell(v):
    return "-" if v is None else str(v)


def _grid(head: list, body: list) -> str:
    grid = [head] + [[_cell(c) for c in row] for row in body]
    widths = [max(len(row[i]) for row in grid) for i in range(len(head))]
    return "\n".join("  ".join(cell.ljust(w) for cell, w in zip(row, widths)).rstrip()
                     for row in grid)


def render(table: list) -> str:
    cols = ["run", "arm", "scenario", "trials", "pass", "fail", "error", "pass_rate",
            "cost_usd_median", "cost_usd_total", "turns_median", "kb_first_ratio_median",
            "skill_loaded", "skill_loaded_before_build", "skill_files_read",
            "skill_file_reads_failed", "expert_trials", "expert_calls"]
    head = ["run", "arm", "scen", "n", "P", "F", "E", "pass", "$med", "$sum", "turns",
            "kb1st", "skill", "early", "reads", "failed", "exp.n", "exp.calls"]
    return _grid(head, [[r[c] for c in cols] for r in table])


def render_files(table: list) -> str:
    """The skill-file tables of the skill-arm rows; "" when there are none."""
    arms = [r for r in table if "trial_files" in r]
    parts = []

    def section(title, head, body):
        if body:
            parts.append(f"{title}\n{_grid(head, body)}")
    section("skill files (trials that gave a verdict)",
            ["run", "scen", "file", "n", "read", "early", "expected", "missed", "extra",
             "E.read"],
            [[r["run"], r["scenario"], f["file"], f["trials"], f["read"],
              f["read_before_build"], f["expected"], f["expected_not_read"],
              f["read_not_expected"], f["read_in_error_trials"]]
             for r in arms for f in r["skill_files"]])
    section("skill-file reads that failed, by the name the model tried (every trial that ran)",
            ["run", "scen", "file", "trials", "reads"],
            [[r["run"], r["scenario"], f["file"], f["trials"], f["reads"]]
             for r in arms for f in r["failed_skill_file_reads"]])

    def cell(t, files):
        """`glsl.md@2, live.md@6 late`: file, turn, and whether a build came first."""
        return "-" if not files else ", ".join(
            f.split("/", 1)[-1] + (f"@{t['read'][f]}" if f in t["read"] else "")
            + (" late" if f in t["read"] and f not in t["read_before_build"] else "")
            for f in files)
    body = []
    for r in arms:
        for t in r["trial_files"]:
            stated = t["expectation"] == "stated"
            body.append([
                r["run"], t["scenario"], t["trial"], t["verdict"],
                cell(t, t["expected_read"]) if stated else
                "(no expectation)" if t["expectation"] == "none" else
                "(skill's files not recorded)",
                cell(t, t["expected_not_read"]),
                cell(t, t["read_not_expected"] if stated else list(t["read"])),
                ", ".join(t["experts_fetched"]) or "-"])
    section("per trial: the files its task calls for, and what it read (file@turn)",
            ["run", "scen", "t", "verdict", "expected and read", "expected, not read",
             "also read", "experts"], body)
    absent = sorted({(r["run"], f) for r in arms for t in r["trial_files"]
                     for f in t["expected_not_in_skill"] or ()})
    parts += [f"{run}: {f} is expected ({EXPECTED_PATH.name}) but its skill has no such "
              "file; not counted as a miss" for run, f in absent]
    return "\n\n".join(parts)


def expand(patterns, runs_dir: Path = RUNS_DIR) -> list:
    out = []
    for p in patterns:
        hits = sorted(d.name for d in runs_dir.glob(p) if (d / "report.json").is_file())
        out.extend(h for h in (hits or [p]) if h not in out)
    return out


def env_file_note(run_id: str, report: dict) -> str | None:
    """One line when a `.env` in the checkout gave the run's server settings."""
    found = (report.get("identity") or {}).get("env_file")
    if not found:
        return None
    names = [*found.get("settings", []), *found.get("others", [])]
    more = found.get("names_not_shown")
    what = ("could not be read" if found.get("unreadable")
            else "set " + (", ".join(names) or "no name that can be shown")
            + (f" and {more} more" if more else ""))
    return f"{run_id}: {found['file']} in the checkout {what}; every trial's server loaded it."


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="A/B guidance arms: one row per run")
    ap.add_argument("runs", nargs="+", help="run ids or globs under runs/")
    ap.add_argument("--by-scenario", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--runs-dir", default=None, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    runs_dir = Path(args.runs_dir) if args.runs_dir else RUNS_DIR
    run_ids = expand(args.runs, runs_dir)
    table = rows(run_ids, runs_dir, args.by_scenario)
    files = "" if args.json else render_files(table)
    print(json.dumps(table, indent=2) if args.json else render(table)
          + (f"\n\n{files}" if files else ""))
    for note in filter(None, (env_file_note(r, load_run(r, runs_dir)) for r in run_ids)):
        print(f"\n{note}", file=sys.stderr if args.json else sys.stdout)
    print("\nskill = trials that loaded a skill; early = of those, loaded before the "
          "first build; reads / failed = Read calls on skill files that worked / did not; "
          "exp.n = trials that fetched an expert. '-' = run made before the uptake record "
          "existed.", file=sys.stderr)
    if files:
        print("Skill files: read = trials that read it; early = of those, before the first "
              "build; expected = trials whose task calls for it; missed = of those, never "
              "read; extra = read though not expected; E.read = read in ERROR trials, which "
              "the other columns leave out. '-' = no expectation to compare with. Advisory: "
              "no verdict depends on it.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
