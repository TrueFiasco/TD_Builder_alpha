#!/usr/bin/env python3
r"""A branch's search against `main`'s, on one machine (ticket 339).

`.github/workflows/ranking-experiment.yml` runs `run_eval.py` three times: on `main`, on the
branch, and on `main` again. This script does what stands around those runs:

  prepare  notes which files of the search differ between the two sides, and puts this
           folder's eval/ into both, so that one scorer and one set of questions judge them
  check    loads the search of one side and notes whether its reranker and its keyword index
           run. A side that lost one still answers, with other numbers. Run it online: a model
           that is not on the machine yet is fetched here, and the eval itself runs offline.
  report   prints the summary page

It compares the two sides with each other only, never with the committed baseline.json, which
was measured on another machine.

  python eval/ranking_experiment.py prepare --sides sides --results <folder>
  python eval/ranking_experiment.py check   --sides sides --results <folder> --side main --kb KB
  python eval/ranking_experiment.py report  --results <folder> --branch=<name> --queries <file>
"""
from __future__ import annotations

import argparse
import contextlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(EVAL_DIR))

import diff_arms  # noqa: E402

SIDES = ("main", "branch")
# What each side runs from its own checkout, and what both take from this one.
SEARCH = ("MCP/server_core", "Config", "paths.py")
SHARED = ("eval", "KB", "pyproject.toml", "scripts/vector_db_release.json")
MOST_MOVED = 15
MOST_FILES = 12


class NoResult(Exception):
    """The runs cannot be compared; the text says why."""


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# prepare
# ---------------------------------------------------------------------------
def _files(root: Path, place: str) -> dict[str, Path]:
    at = root / place
    found = [at] if at.is_file() else [p for p in at.rglob("*") if p.is_file()]
    return {p.relative_to(root).as_posix(): p for p in found if "__pycache__" not in p.parts}


def differing(a: Path, b: Path, places) -> list[str]:
    """The files under `places` that are not the same in the two checkouts."""
    out = []
    for place in places:
        left, right = _files(a, place), _files(b, place)
        out += [name for name in sorted(left.keys() | right.keys())
                if name not in left or name not in right
                or left[name].read_bytes() != right[name].read_bytes()]
    return out


def _commit(checkout: Path) -> str:
    return subprocess.run(["git", "-C", str(checkout), "rev-parse", "--short=8", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()


def prepare(sides: Path, results: Path) -> None:
    main, branch = (sides / side for side in SIDES)
    _write(results / "sides.json", {
        "commits": {side: _commit(sides / side) for side in SIDES},
        "search_files": differing(main, branch, SEARCH),
        "not_tried": [place for place in SHARED if differing(main, branch, [place])],
    })
    for side in (main, branch):
        shutil.rmtree(side / "eval", ignore_errors=True)
        shutil.copytree(EVAL_DIR, side / "eval", ignore=shutil.ignore_patterns("__pycache__"),
                        dirs_exist_ok=True)


# ---------------------------------------------------------------------------
# check
# ---------------------------------------------------------------------------
def check(sides: Path, results: Path, side: str, kb: Path) -> None:
    results, kb = results.resolve(), kb.resolve()       # the search changes the folder
    sys.path.insert(0, str((sides / side / "eval").resolve()))
    import run_eval
    adapter = run_eval.build_adapter(False, kb / "vector_db", kb / "knowledge_graph_enhanced.gpickle")
    with contextlib.redirect_stdout(sys.stderr):
        backend = adapter.search("blur an image", n_results=5).get("_retrieval_backend") or {}
    parts = {"reranker": backend.get("reranker_active"), "keyword index": backend.get("bm25_active")}
    _write(results / f"check_{side}.json", parts)
    print(f"{side}: {parts}")
    if side == "main" and not all(parts.values()):
        raise NoResult(f"the search of main does not run whole on this machine ({parts}), so its "
                       "numbers would not be those of the shipped search")


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------
def _load(folder: Path) -> dict:
    """One run of run_eval.py: its result, and the questions of its middle trial by id."""
    if not (folder / "result.json").exists():
        raise NoResult(f"the eval of `{folder.name}` left no result")
    result = _read(folder / "result.json")
    if "error" in result["baseline"]:
        raise NoResult(f"the eval of `{folder.name}` stopped: {result['baseline']['error']}")
    rows = diff_arms._load_per_query(str(folder / "details.json"), result["baseline_backend"])
    return {**result["baseline"], "config": result["config"], "kb": result["identity"],
            "questions": diff_arms._index(rows)}


def _band(block: dict, key: str) -> list[float]:
    """Lowest and highest value over the trials of a run."""
    return block.get("_band", {}).get(key) or [block[key], block[key]]


class Measure:
    """One number of both sides. The noise is the distance between the lowest and the highest
    value that `main` gave, over every trial of its two runs. `up` and `down` are the words for
    a higher and a lower number. `carried_by` is how many questions moved it, where that is known:
    `main` often gives one value every time, and then a single question is beyond the noise."""

    def __init__(self, label, main, again, branch, key, up="better", down="worse", carried_by=None):
        self.label, self.main, self.again, self.branch = label, main[key], again[key], branch[key]
        low, high = zip(_band(main, key), _band(again, key))
        self.noise = round(max(high) - min(low), 4)
        self.difference = round(self.branch - self.main, 4)
        self.word = up if self.difference > 0 else down
        self.carried_by = "" if carried_by is None else (
            f" ({carried_by} question{'s' * (carried_by != 1)})")

    @property
    def reading(self) -> str:
        if not self.difference:
            return "the same"
        if abs(self.difference) <= self.noise:
            return "inside the noise"
        return self.word


def _number(value) -> str:
    return str(value) if isinstance(value, int) else f"{value:.4f}"


def _signed(value) -> str:
    return "0" if not value else f"+{_number(value)}" if value > 0 else _number(value)


def _table(head, rows) -> list[str]:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head),
            *("| " + " | ".join(str(cell) for cell in row) + " |" for row in rows), ""]


def _plain(text: str) -> str:
    """Text from outside, safe in a table cell."""
    return " ".join(str(text).replace("|", "/").replace("`", "'").replace("<", "&lt;").split())


def _with_right_answers(run: dict, category: str | None) -> dict:
    """A run's numbers for one category (None: all), with its right answers in the lists."""
    block = run["aggregate"] if category is None else run["per_category"][category]
    return {**block, "right": sum(q["n_relevant_retrieved"] for q in run["questions"].values()
                                  if category in (None, q["category"]))}


def _measures(runs: dict, category: str | None) -> list[Measure]:
    config = runs["main"]["config"]
    k, n = config["k"], config["ndcg_k"]
    blocks = [_with_right_answers(runs[run], category) for run in ("main", "main_again", "branch")]
    before, after = runs["main"]["questions"], runs["branch"]["questions"]

    def measure(label, key, of_a_question, **words):
        return Measure(label, *blocks, key, **words, carried_by=sum(
            abs(after[qid][of_a_question] - q[of_a_question]) > 1e-6
            for qid, q in before.items() if category in (None, q["category"])))

    # The last one is a count, not a judgement: a page that is on several operators and is shown
    # once instead of three times makes it smaller, and the list no worse.
    return [measure(f"recall@{k}", f"recall_at_{k}", "recall_at_k"), measure("MRR", "mrr", "rr"),
            measure(f"nDCG@{n}", f"ndcg_at_{n}", "ndcg_at_n"),
            measure(f"right answers in the first {config['retrieve']}", "right",
                    "n_relevant_retrieved", up="more", down="fewer")]


def _other_measures(runs: dict) -> list[Measure]:
    out = []
    trio = [runs[run] for run in ("main", "main_again", "branch")]
    if all(run.get("negative") for run in trio):
        n = trio[0]["negative"]["n"]
        out.append(Measure(f"no confident answer to the {n} questions that have none",
                           *(run["negative"] for run in trio), "abstention_rate"))
    for label, key in (("answers that name an unknown operator", "unresolved_violations"),
                       ("answers with a wiki title (`Blur_TOP`) for the operator's name",
                        "retokenized_name_surfaced")):
        out.append(Measure(label, *(run["name_integrity"] for run in trio), key,
                           up="worse", down="better"))
    return out


def moved(a: dict, b: dict) -> list[dict]:
    """The questions whose answer list got better or worse from a to b, the largest move first:
    in or out of the first k, then the place of the first right answer, then nDCG."""
    out = []
    for qid, before in a.items():
        after = b[qid]
        steps = [round(after[key] - before[key], 6) for key in ("recall_at_k", "rr", "ndcg_at_n")]
        if any(steps):
            out.append({"id": qid, "before": before, "after": after, "steps": steps,
                        "better": next(s for s in steps if s) > 0})
    return sorted(out, key=lambda m: ([-abs(s) for s in m["steps"]], m["id"]))


def _comparable(runs: dict) -> None:
    first = runs["main"]
    for name, run in runs.items():
        if (run["config"], run["kb"]["kb_sha"], run["questions"].keys()) != (
                first["config"], first["kb"]["kb_sha"], first["questions"].keys()):
            raise NoResult(f"`{name}` and `main` did not answer the same questions from the same "
                           "knowledge base")


def _result_line(measures: list[Measure], moves: list[dict], asked: int) -> str:
    beyond = {reading: [m.label + m.carried_by for m in measures if m.reading == reading]
              for reading in ("better", "worse")}
    if not any(beyond.values()):
        text = ("The branch is not different from `main` beyond the noise."
                if any(m.difference for m in measures) else "The branch gives the same numbers as `main`.")
    else:
        text = "Beyond the noise the branch is " + " and ".join(
            f"{reading} in {', '.join(labels)}" for reading, labels in beyond.items() if labels) + "."
    up = sum(m["better"] for m in moves)
    return f"**{text}** {len(moves)} of {asked} questions moved: {up} better, {len(moves) - up} worse."


def _sides(sides: dict, checks: dict, branch: str) -> list[str]:
    def runs(side, part):
        return {True: "runs", False: "**does not run**"}.get(checks[side].get(part), "not known")

    lines = ["## The two sides", "", *_table(["", "`main`", f"`{branch}`"], [
        ["Commit", *(f"`{sides['commits'][side]}`" for side in SIDES)],
        *([part.capitalize(), *(runs(side, part) for side in SIDES)]
          for part in ("reranker", "keyword index"))])]
    files = sides["search_files"]
    if files:
        more = f" and {len(files) - MOST_FILES} more" if len(files) > MOST_FILES else ""
        lines += ["Files of the search that differ: "
                  + ", ".join(f"`{_plain(f)}`" for f in files[:MOST_FILES]) + more
                  + ". If one stands here that the branch did not change, the branch is behind "
                    "`main`: merge `main` into it and start the job again.", ""]
    else:
        lines += ["No file of the search differs, so any difference on this page is noise.", ""]
    if sides["not_tried"]:
        lines += ["Different too, and not tried here: "
                  + ", ".join(f"`{place}`" for place in sides["not_tried"])
                  + ". Both sides ran with this job's own questions, scorer, knowledge base and "
                    "Python packages.", ""]
    return lines


def page(results: Path, branch: str, queries: Path) -> str:
    runs = {name: _load(results / name) for name in ("main", "branch", "main_again")}
    _comparable(runs)
    branch = _plain(branch)
    first, config = runs["main"], runs["main"]["config"]
    asked, k, n = len(first["questions"]), config["k"], config["ndcg_k"]
    text = {q["id"]: q["query"] for q in map(json.loads, filter(
        str.strip, queries.read_text(encoding="utf-8").splitlines()))}
    measures = _measures(runs, None) + _other_measures(runs)
    moves = moved(first["questions"], runs["branch"]["questions"])
    restless = {m["id"] for m in moved(first["questions"], runs["main_again"]["questions"])}

    lines = [
        f"# Ranking experiment: `{branch}` against `main`", "",
        _result_line(measures, moves, asked), "",
        "**How to read it:** a difference that is not larger than the noise beside it says nothing "
        "about the branch; a larger one comes from the branch, but one or two questions can make it, "
        "so look at how many moved, and which, before calling it a win.", "",
        f"Both sides answered the {config['n_queries']} questions of `eval/{queries.name}` on this "
        f"machine, from the same knowledge base ({first['kb'].get('kb_manifest_version')}). `main` "
        f"ran twice, each run is the median of {first['repeats']} trials, and the noise is the "
        "distance between the lowest and the highest value `main` gave in all of them. Right answers "
        "and single questions are counted in the middle trial of each run.", "",
        "## All questions", "",
        *_table(["Measure", "`main`", "`main`, second run", "branch", "Difference", "Noise",
                 "Reading (questions that moved it)"],
                [[m.label, *map(_number, (m.main, m.again, m.branch)), f"**{_signed(m.difference)}**",
                  _number(m.noise), m.reading + (m.carried_by if m.difference else "")]
                 for m in measures]),
        f"- **recall@{k}**: the share of the {asked} questions with a right answer among the first "
        f"{k}. One question more or less is {1 / asked:.4f}.",
        "- **MRR**: 1 for a right answer in first place, 1/2 in second, 1/3 in third; the mean.",
        f"- **nDCG@{n}**: how early the right answers stand in the first {n}, divided by the best "
        f"list there could be. That best list has as many right answers as the whole knowledge base "
        f"holds (at most {n}). Both sides searched the same knowledge base, so it is the same for "
        "both, and a difference comes from the answer lists alone. The number of right answers "
        "beside it shows what the lists did: where only these two fall, the branch may just show a "
        "page once that stood in the list several times. An nDCG measured with another knowledge "
        "base does not compare with this one.", "",
    ]
    rows = []
    for category in sorted(first["per_category"]):
        cells = [f"{_number(m.main)}, the same" if not m.difference else
                 f"{_number(m.main)} → {_number(m.branch)} ({_signed(m.difference)})"
                 + (f", noise {_number(m.noise)}" if m.noise else "")
                 for m in _measures(runs, category)]
        rows.append([f"`{category}`", first["per_category"][category]["n"], *cells])
    lines += ["## By kind of question", "",
              "`main` → branch. Where no noise is named, `main` gave one value every time.", "",
              *_table(["Kind", "Questions", *(m.label for m in _measures(runs, None))], rows)]

    lines += ["## The questions that moved most", ""]
    if moves:
        def place(question):
            return question["first_relevant_rank"] or "none"
        lines += _table(
            ["Question", "Kind", "Place of the first right answer",
             f"Right answers in the first {config['retrieve']}", f"nDCG@{n}", "Reading"],
            [[f"{_plain(text.get(m['id'], ''))} (`{m['id']}`)", f"`{m['before']['category']}`",
              f"{place(m['before'])} → {place(m['after'])}",
              f"{m['before']['n_relevant_retrieved']} → {m['after']['n_relevant_retrieved']}",
              f"{m['before']['ndcg_at_n']:.3f} → {m['after']['ndcg_at_n']:.3f}",
              ("better" if m["better"] else "worse")
              + (", but it moves on `main` too" if m["id"] in restless else "")]
             for m in moves[:MOST_MOVED]])
        if len(moves) > MOST_MOVED:
            lines += [f"And {len(moves) - MOST_MOVED} more; the answers of every question are in the "
                      "`details.json` files of this run's artifact.", ""]
    else:
        lines += ["None.", ""]
    if restless:
        lines += [f"Questions that moved between the two runs of `main`: "
                  f"{', '.join(f'`{qid}`' for qid in sorted(restless))}.", ""]

    checks = {side: _read(results / f"check_{side}.json") for side in SIDES}
    return "\n".join(lines + _sides(_read(results / "sides.json"), checks, branch))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="A branch's search against main's, on one machine")
    ap.add_argument("command", choices=["prepare", "check", "report"])
    ap.add_argument("--sides", type=Path, help="the folder with the checkouts main/ and branch/")
    ap.add_argument("--results", type=Path, required=True)
    ap.add_argument("--side", choices=SIDES)
    ap.add_argument("--kb", type=Path)
    ap.add_argument("--branch")
    ap.add_argument("--queries", type=Path)
    args = ap.parse_args(argv)
    try:
        if args.command == "prepare":
            prepare(args.sides, args.results)
        elif args.command == "check":
            check(args.sides, args.results, args.side, args.kb)
        else:
            print(page(args.results, args.branch, args.queries))
    except NoResult as why:
        print(f"# Ranking experiment: no result\n\nNothing was compared: {why}.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
