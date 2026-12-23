"""Collect a design corpus: the designs a comparison is run over.

    py -3.11 scripts/design_corpus/collect.py <corpus.jsonl> [--tests] [--track-a <stage folder>]

Always added: the designs of the replay traces (``eval/agent_eval/traces``), the stored
builds of the skills A/B rounds that lost a part (``tests/fixtures/ab_rounds_lost_parts.json``,
ticket 78) and the hand-written designs (``handwritten.py``).
``--tests``     first run the engine, unit and agent-eval tests with the recorder
                (``corpus_recorder.py``): every design a test builds or validates. About
                ten minutes; with the KB in the tree the tests that need it add theirs.
``--track-a``   add the design Track A builds for each operator of the ground truth (one
                per operator, a second where the builder's token differs). The folder is
                where Track A's working files go: give one outside the repository.

A design already in the file is not added again, so the three sources can be collected in
any order and the file extended later. One JSON object per line:
``{"id", "source", "name", "first_seen_as", "design"}``.
"""
import argparse
import copy
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import corpus_recorder  # noqa: E402
import handwritten  # noqa: E402


def rows_from_traces(repo: Path):
    """(source, name, design) of every td_validate and td_build_project call recorded in
    the replay traces."""
    for p in sorted((repo / "eval/agent_eval/traces").glob("*.jsonl")):
        n = 0
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            tool, args = r.get("tool"), r.get("args") or {}
            if tool == "td_validate" and isinstance(args.get("network"), dict):
                n += 1
                yield f"trace:{p.stem}#{n}:validate", None, args["network"]
            elif tool == "td_build_project":
                design = args.get("network_design") or args.get("design")
                if isinstance(design, dict):
                    design = copy.deepcopy(design)
                    if args.get("table_data") and "table_data" not in design:
                        design["table_data"] = args["table_data"]
                    n += 1
                    yield f"trace:{p.stem}#{n}:build", args.get("project_name"), design


def rows_from_stored_builds(repo: Path):
    """(source, name, design) of the td_build_project calls a model sent in the skills A/B
    rounds whose built file lost a part (ticket 78), the ``table_data`` argument in the
    design as the tool puts it there."""
    stored = repo / "tests/fixtures/ab_rounds_lost_parts.json"
    if not stored.is_file():
        return
    for build in json.loads(stored.read_text(encoding="utf-8"))["builds"]:
        args = build["arguments"]
        design = copy.deepcopy(args.get("network_design") or args.get("design"))
        if args.get("table_data") and "table_data" not in design:
            design["table_data"] = args["table_data"]
        yield f"ab:{build['id']}", args.get("project_name"), design


def add(path: Path, rows) -> int:
    """Append the (source, name, design) rows not yet in the corpus file; how many."""
    seen = corpus_recorder.read_ids(path)
    added = 0
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        for source, name, design in rows:
            try:
                line = corpus_recorder.row(design, source, name)
            except (TypeError, ValueError):
                continue
            if line["id"] in seen:
                continue
            seen.add(line["id"])
            added += 1
            f.write(json.dumps(line, sort_keys=True) + "\n")
    return added


TEST_PATHS = ("tests/engine", "tests/unit", "eval/agent_eval/tests")
# Left out of the recorded run: importing it opens a connection to a running
# TouchDesigner (port 9981) before any marker is read. Its tests are ``live_td`` anyway.
NEVER_IMPORTED = ("tests/engine/test_td_census_live.py",)


def record_tests(path: Path, repo: Path) -> int:
    """Run the tests that build or validate designs with the recorder; the designs added.
    Nothing is sent to a running TouchDesigner: the ``live_td`` tests are deselected and
    the one test file that connects when it is imported is not collected."""
    before = len(corpus_recorder.read_ids(path))
    env = dict(os.environ, TD_CORPUS_OUT=str(path), TD_CORPUS_REPO=str(repo),
               PYTHONPATH=os.pathsep.join(
                   [str(HERE)] + [p for p in [os.environ.get("PYTHONPATH")] if p]))
    subprocess.run([sys.executable, "-m", "pytest", "-p", "corpus_recorder",
                    *[p for p in TEST_PATHS if (repo / p).is_dir()],
                    *[f"--ignore={p}" for p in NEVER_IMPORTED if (repo / p).is_file()],
                    "-m", "not live_td", "-q", "-p", "no:cacheprovider"],
                   cwd=str(repo), env=env, check=False)
    return len(corpus_recorder.read_ids(path)) - before


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("corpus", type=Path)
    ap.add_argument("--tests", action="store_true")
    ap.add_argument("--track-a", type=Path, metavar="STAGE")
    ap.add_argument("--repo", type=Path, default=REPO,
                    help="the checkout the tests, traces and Track A are read from")
    a = ap.parse_args(argv)
    corpus, repo = a.corpus.resolve(), a.repo.resolve()
    if a.tests:
        print(f"tests: {record_tests(corpus, repo)} designs added")
    print(f"traces: {add(corpus, rows_from_traces(repo))} designs added")
    print(f"stored A/B builds: {add(corpus, rows_from_stored_builds(repo))} designs added")
    print("hand-written: %d designs added" % add(
        corpus, ((f"extra:{label}", None, d) for label, d in handwritten.designs().items())))
    if a.track_a:
        import track_a
        print(f"track A: {add(corpus, track_a.designs(repo, a.track_a.resolve()))} designs added")
    print(f"corpus: {len(corpus_recorder.read_ids(corpus))} designs in {corpus}")


if __name__ == "__main__":
    main()
