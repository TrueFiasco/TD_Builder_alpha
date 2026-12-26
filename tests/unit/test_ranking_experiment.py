"""A branch's search against main's, on one machine (ticket 339).

The page is tested on files that eval/run_eval.py itself writes, with a stand-in for the
search: a change of what the harness writes turns these tests red, not the job. The job's
workflow is read for what it must never do: start by itself, write, or use the committed
baseline.json.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
EVAL = REPO / "eval"
WORKFLOWS = REPO / ".github" / "workflows"
sys.path.insert(0, str(EVAL))

import ranking_experiment as X  # noqa: E402
import run_eval  # noqa: E402

RIGHT = {"clauses": [{"text_contains_any": ["right"]}]}
QUESTIONS = [
    {"id": "a1", "category": "operator_lookup", "query": "blur | an image", "relevant_predicate": RIGHT},
    {"id": "a2", "category": "operator_lookup", "query": "make noise", "relevant_predicate": RIGHT},
    {"id": "p1", "category": "parameter", "query": "how strong is the blur", "relevant_predicate": RIGHT},
    {"id": "p2", "category": "parameter", "query": "seed of the noise", "relevant_predicate": RIGHT},
    {"id": "n1", "category": "negative", "query": "weather in Paris", "expect_no_match": True},
]
# The ten answers to each question, x for a right one.
MAIN = {"a1": "x.x.......", "a2": ".x........", "p1": "xx........", "p2": "......x..."}


def _search(answers):
    """A search that gives these answers."""
    by_text = {q["query"]: answers.get(q["id"], "") for q in QUESTIONS}
    return SimpleNamespace(search=lambda query, n_results: {"semantic_results": [
        {"content": "right" if mark == "x" else "wrong", "metadata": {}, "score": 0.9}
        for mark in by_text[query]]})


@pytest.fixture
def experiment(tmp_path, monkeypatch):
    """Runs the harness for the three passes and gives the page. Each pass is the answers of
    its three trials, or of all three when it is one; an exception is a search that breaks."""
    kb, results = tmp_path / "KB", tmp_path / "results"
    kb.mkdir()
    (kb / "operators.json").write_text('{"operators": []}', encoding="utf-8")
    (kb / "manifest.json").write_text('{"version": "0.9.9"}', encoding="utf-8")
    queries = tmp_path / "some_queries.jsonl"
    queries.write_text("".join(json.dumps(q) + "\n" for q in QUESTIONS), encoding="utf-8")
    X._write(results / "sides.json", {"commits": {"main": "aaaa1111", "branch": "bbbb2222"},
                                      "search_files": ["MCP/server_core/search/retrieval_stack.py"],
                                      "not_tried": []})
    for side in X.SIDES:
        X._write(results / f"check_{side}.json", {"reranker": True, "keyword index": True})
    monkeypatch.setattr(run_eval, "resolve_kb_root", lambda *args, **kwargs: kb)
    monkeypatch.setattr(run_eval, "collection_count", lambda root: 1)

    def run(name, trials):
        trials = trials if isinstance(trials, list) else [trials] * 3

        def one_trial(backend, root, args, number):
            answers = trials[number - 1]
            if isinstance(answers, Exception):
                raise answers
            gold = {q["id"]: 4 for q in QUESTIONS}
            truth = SimpleNamespace(pyclass_ok=bool, name_ok=bool, canonical_for=lambda name: None)
            return run_eval._run_trial(backend, _search(answers), QUESTIONS, truth, args, number, gold)

        monkeypatch.setattr(run_eval, "_spawn_trial", one_trial)
        monkeypatch.setattr(sys, "argv", [
            "run_eval.py", "--backend", "enhanced", "--queries", str(queries),
            "--out", str(results / name / "result.json"), "--stage-dir", str(results / name)])
        run_eval.main()

    def page(main=MAIN, branch=MAIN, again=MAIN):
        run("main", main)
        run("branch", branch)
        run("main_again", again)
        return X.page(results, "my-branch", queries)

    page.results, page.queries = results, queries
    return page


def _row(text, start):
    """The cells of the table row that begins with this text."""
    (row,) = [line for line in text.splitlines() if line.startswith(f"| {start}")]
    return [cell.strip() for cell in row.strip("|").split("|")]


# ---------------------------------------------------------------------------
# the page
# ---------------------------------------------------------------------------
def test_a_branch_that_changes_nothing(experiment):
    text = experiment()
    assert "**The branch gives the same numbers as `main`.** 0 of 4 questions moved" in text
    assert _row(text, "recall@5") == ["recall@5", "0.7500", "0.7500", "0.7500", "**0**", "0.0000", "the same"]


def test_a_difference_beyond_the_noise_is_shown_with_what_the_lists_did(experiment):
    text = experiment(branch={**MAIN, "a2": "xx........", "p1": ".........."})
    assert _row(text, "recall@5")[3:] == ["0.5000", "**-0.2500**", "0.0000", "worse (1 question)"]
    assert _row(text, "MRR")[1:] == ["0.6607", "0.6607", "0.5357", "**-0.1250**", "0.0000", "worse (2 questions)"]
    assert _row(text, "right answers in the first 10")[1:] == ["6", "6", "5", "**-1**", "0", "fewer (2 questions)"]
    assert "**Beyond the noise the branch is worse in recall@5 (1 question), MRR (2 questions), " \
           "nDCG@10 (2 questions).**" in text
    kind = _row(text, "`operator_lookup`")
    assert kind[1:4] == ["2", "1.0000, the same", "0.7500 → 1.0000 (+0.2500)"]
    assert kind[-1] == "3 → 4 (+1)"
    assert "2 of 4 questions moved: 1 better, 1 worse." in text


def test_a_change_smaller_than_the_noise_is_not_read_as_a_win(experiment):
    """One trial of the second run of main found less. Its median hides that; the noise shows it."""
    unlucky = {**MAIN, "a2": ".........."}
    text = experiment(again=[MAIN, unlucky, MAIN], branch={**MAIN, "p2": ".....x...."})
    mrr = _row(text, "MRR")
    assert mrr[1] == mrr[2] and mrr[4] == "**+0.0060**" and mrr[5:] == ["0.1250", "inside the noise (1 question)"]
    assert "**The branch is not different from `main` beyond the noise.**" in text


def test_two_runs_of_main_that_differ_are_noise_and_the_question_is_named(experiment):
    text = experiment(again={**MAIN, "a2": "x........."}, branch={**MAIN, "a2": "x........."})
    assert _row(text, "MRR")[4:] == ["**+0.1250**", "0.1250", "inside the noise (1 question)"]
    assert "better, but it moves on `main` too" in _row(text, "make noise")[-1]
    assert "Questions that moved between the two runs of `main`: `a2`." in text


def test_the_largest_move_comes_first(experiment):
    text = experiment(branch={"a1": "x..x......", "a2": "..x.......", "p1": "xx........", "p2": "x........."})
    asked = [line.split("(`")[1][:2] for line in text.splitlines() if "(`" in line and line.startswith("|")
             and "→" in line and "`operator_lookup`" not in line[:20] and "`parameter`" not in line[:14]]
    assert asked == ["p2", "a2", "a1"]      # into the first five, second to third place, a later answer
    assert _row(text, "seed of the noise")[2:4] == ["7 → 1", "1 → 1"]
    assert _row(text, "blur / an image")[2] == "1 → 1"      # the bar would end the table cell


def test_a_first_answer_that_appears_or_goes_is_a_move(experiment):
    text = experiment(branch={**MAIN, "p2": ".........."})
    assert _row(text, "seed of the noise")[2:4] == ["7 → none", "1 → 0"]


def test_the_page_says_that_the_ideal_of_ndcg_is_the_same_on_both_sides(experiment):
    text = experiment()
    assert "Both sides searched the same knowledge base, so it is the same for both" in text
    assert "some_queries.jsonl" in text and "0.9.9" in text


def test_a_side_whose_search_does_not_run_whole_is_named(experiment):
    X._write(experiment.results / "check_branch.json", {"reranker": False, "keyword index": True})
    assert _row(experiment(), "Reranker") == ["Reranker", "runs", "**does not run**"]


def test_an_eval_that_broke_is_no_result(experiment, capsys):
    """run_eval.py writes the error into its result and exits with 0."""
    with pytest.raises(X.NoResult, match="`branch` stopped: the branch is broken"):
        experiment(branch=RuntimeError("the branch is broken"))
    code = X.main(["report", "--results", str(experiment.results), "--branch=b",
                   "--queries", str(experiment.queries)])
    assert code == 1 and "no result" in capsys.readouterr().out


@pytest.mark.parametrize("change", [
    lambda result: result["identity"].update(kb_sha="another"),
    lambda result: result["config"].update(n_queries=7),
], ids=["another knowledge base", "other questions"])
def test_runs_that_do_not_compare_are_refused(experiment, change):
    experiment()
    path = experiment.results / "branch" / "result.json"
    result = X._read(path)
    change(result)
    X._write(path, result)
    with pytest.raises(X.NoResult, match="the same questions from the same knowledge base"):
        X.page(experiment.results, "b", experiment.queries)


# ---------------------------------------------------------------------------
# before the runs
# ---------------------------------------------------------------------------
def test_one_scorer_for_both_sides_and_what_differs(tmp_path, monkeypatch):
    monkeypatch.setattr(X, "_commit", lambda checkout: checkout.name)
    for side, number in (("main", "45"), ("branch", "10")):
        for name, content in {"MCP/server_core/search/stack.py": number, "MCP/server_core/same.py": "",
                              "MCP/server_core/__pycache__/x.pyc": number, "docs/page.md": number,
                              "eval/run_eval.py": number, "eval/of_the_side.py": "", "paths.py": ""}.items():
            path = tmp_path / side / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    (tmp_path / "branch" / "MCP/server_core/new.py").write_text("", encoding="utf-8")
    X.prepare(tmp_path, tmp_path / "results")
    assert X._read(tmp_path / "results" / "sides.json") == {
        "commits": {"main": "main", "branch": "branch"},
        "search_files": ["MCP/server_core/new.py", "MCP/server_core/search/stack.py"],
        "not_tried": ["eval"]}
    for side in X.SIDES:
        assert (tmp_path / side / "eval" / "run_eval.py").read_bytes() == (EVAL / "run_eval.py").read_bytes()
        assert not (tmp_path / side / "eval" / "of_the_side.py").exists()


SIDE_RUN_EVAL = """
class build_adapter:
    def __init__(self, legacy, vectors, graph): print("noise on the way")
    def search(self, query, n_results):
        return {"_retrieval_backend": {"reranker_active": %s, "bm25_active": True}}
"""


def _check(folder, environment, side, reranker, code):
    eval_dir = folder / "sides" / side / "eval"
    eval_dir.mkdir(parents=True)
    (eval_dir / "run_eval.py").write_text(SIDE_RUN_EVAL % reranker, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(EVAL / "ranking_experiment.py"), "check", "--sides", "sides", "--results",
         "results", "--side", side, "--kb", "KB"],
        cwd=folder, env=environment, capture_output=True, text=True, timeout=60)


@pytest.mark.ahead(job=_check)
@pytest.mark.parametrize("side, reranker, code", [("main", True, 0), ("main", False, 1), ("branch", False, 0)])
def test_the_check_runs_the_sides_own_search(ahead, tmp_path, side, reranker, code):
    """main without its reranker is not the shipped search: no result. A branch may do without."""
    assert ahead.returncode == code, ahead.stdout + ahead.stderr
    assert X._read(tmp_path / "results" / f"check_{side}.json") == {"reranker": reranker, "keyword index": True}


# ---------------------------------------------------------------------------
# the workflow
# ---------------------------------------------------------------------------
def _workflow(name):
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _job():
    return _workflow("ranking-experiment.yml")["jobs"]["ranking-experiment"]


def test_only_a_person_starts_the_job():
    triggers = _workflow("ranking-experiment.yml")[True]        # PyYAML reads the key `on` as True
    assert list(triggers) == ["workflow_dispatch"]


def test_the_job_cannot_write():
    workflow = _workflow("ranking-experiment.yml")
    assert workflow["permissions"] == {"contents": "read"} and "permissions" not in _job()
    text = (WORKFLOWS / "ranking-experiment.yml").read_text(encoding="utf-8")
    assert "secrets." not in text and "github.token" not in text
    for step in _job()["steps"]:
        uses = step.get("uses", "")
        assert not uses.startswith("actions/cache@") and "cache" not in step.get("with", {}), uses
        if uses.startswith("actions/checkout"):
            assert step["with"]["persist-credentials"] is False


def test_the_committed_baseline_is_not_used():
    commands = "\n".join(step.get("run", "") for step in _job()["steps"])
    assert "baseline" not in commands and "ci_compare_eval" not in commands and "--compare" not in commands
    assert "--out" in commands      # without it and with --write-baseline the harness writes the file


def test_the_inputs_never_stand_in_a_shell_line():
    job = _job()
    assert not [step["run"] for step in job["steps"] if "${{" in step.get("run", "")]
    asked = [step["with"]["ref"] for step in job["steps"] if "ref" in step.get("with", {})]
    assert asked == ["refs/heads/main", "refs/heads/${{ inputs.branch }}"]


def test_the_job_measures_as_the_nightly_does():
    """The same runner, the same knowledge base and the same way to run the eval."""
    ours, nightly = _job(), _workflow("kb-full.yml")["jobs"]["kb-full"]
    assert ours["runs-on"] == nightly["runs-on"]

    def step(job, name):
        return next(s for s in job["steps"] if s.get("name", "").startswith(name))

    for name in ("Restore KB", "HuggingFace model cache"):
        assert step(ours, name)["with"] == step(nightly, name)["with"]
    for name in ("Fetch KB", "Install full deps"):
        assert step(ours, name)["run"] == step(nightly, name)["run"]
    for flag in ("--backend enhanced --repeats 3", "--gt-types eval/ground_truth/operator_types.json"):
        assert flag in step(ours, "Retrieval eval")["run"] and flag in step(nightly, "Retrieval eval")["run"]


def test_every_question_set_on_offer_is_there():
    queries = _workflow("ranking-experiment.yml")[True]["workflow_dispatch"]["inputs"]["queries"]
    assert queries["default"] in queries["options"]
    for name in queries["options"]:
        assert (EVAL / f"{name}.jsonl").is_file(), name
