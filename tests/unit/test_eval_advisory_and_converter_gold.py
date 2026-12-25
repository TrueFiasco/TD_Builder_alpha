"""The advisory question set is never a floor, and a converter's own page is a right answer (ticket 324).

HERMETIC: the committed question files, made-up chunks and made-up results; no KB, no model.

WHY. `eval/advisory_queries.jsonl` holds 81 questions whose numbers are reported and gate
nothing until two knowledge-base builds have been measured with them (owner, 25 Dec 2026).
And for the questions that ask how to get from one operator family to another, the gate
counted only the short `build_instruction` chunk as right, not the overview page of the very
operator that does the job.
"""
from __future__ import annotations

import copy
import json
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
EVAL = REPO / "eval"
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(EVAL))

import ci_compare_eval as G  # noqa: E402
import predicates as P  # noqa: E402

BASELINE = EVAL / "baseline.json"
ADVISORY = "advisory_queries.jsonl"
METRICS = ("recall_at_5", "mrr", "ndcg_at_10")

CONVERTERS = {
    "bi-01": "CHOP to TOP", "bi-02": "DAT to CHOP", "bi-03": "SOP to CHOP", "bi-07": "CHOP to SOP",
    "bi-08": "TOP to CHOP", "bi-09": "CHOP to DAT", "bi-10": "SOP to DAT",
}
CONVERTER_ROWS = [(file, qid + tail, name)
                  for file, tail in (("labeled_queries.jsonl", ""), ("heldout_queries.jsonl", "-h"))
                  for qid, name in CONVERTERS.items()]


def _rows(name):
    return [json.loads(line) for line in (EVAL / name).read_text(encoding="utf-8").splitlines() if line.strip()]


def _row(name, qid):
    (row,) = [r for r in _rows(name) if r["id"] == qid]
    return row


# ---------------------------------------------------------------------------
# the advisory question file
# ---------------------------------------------------------------------------
def test_the_advisory_file_has_its_81_questions():
    rows = _rows(ADVISORY)
    assert len(rows) == 81
    assert len({r["id"] for r in rows}) == 81
    assert Counter(r["category"] for r in rows) == {
        "advisory_operator": 12, "advisory_howto": 7, "advisory_python": 6, "advisory_palette": 4,
        "advisory_build": 6, "advisory_param_by_meaning": 24, "advisory_param_operator_named": 14,
        "advisory_param_name_only": 8}
    assert sum("targets" in r for r in rows) == 46
    for r in rows:
        assert all(len(pair) == 2 for pair in r.get("targets", []))


def test_every_advisory_clause_uses_keys_the_matcher_knows():
    known = set(P.FIELD_MATCHERS) | {"text_contains_any"}
    for r in _rows(ADVISORY):
        assert r["relevant_predicate"]["clauses"], r["id"]
        for clause in r["relevant_predicate"]["clauses"]:
            assert clause and set(clause) <= known, r["id"]


def test_advisory_ids_meet_no_other_question_file():
    """Every advisory id starts with `adv-`, so none meets an id of another question file
    (the proposal's own `pu-01` to `pu-06` would have met `param_unnamed_queries.jsonl`)."""
    ids = {r["id"] for r in _rows(ADVISORY)}
    met = {}
    for path in EVAL.glob("*.jsonl"):
        if path.name != ADVISORY:
            both = ids & {r["id"] for r in _rows(path.name)}
            if both:
                met[path.name] = both
    assert all(i.startswith("adv-") for i in ids)
    assert met == {}


def test_the_scorer_ignores_keys_it_does_not_know():
    import run_eval

    row = next(r for r in _rows(ADVISORY) if r["id"] == "adv-pu-01")
    assert row["targets"]
    pyclass, code = row["targets"][0]
    hit = {"content": "", "score": 0.9,
           "metadata": {"type": "parameter_group", "python_class": pyclass, "parameters": f"other|{code}"}}
    adapter = SimpleNamespace(search=lambda query, n_results: {"semantic_results": [hit]})
    truth = SimpleNamespace(pyclass_ok=lambda c: True, name_ok=lambda n: True, canonical_for=lambda n: None)
    args = SimpleNamespace(retrieve=10, k=5, ndcg_k=10, score_floor=0.2)
    trial = run_eval._run_trial("enhanced", adapter, [row], truth, args, 1)
    assert trial["per_category"]["advisory_param_by_meaning"]["recall_at_5"] == 1.0


# ---------------------------------------------------------------------------
# advisory is never a floor
# ---------------------------------------------------------------------------
def _committed():
    return json.loads(BASELINE.read_text(encoding="utf-8"))


def _with_advisory(doc, value):
    doc = copy.deepcopy(doc)
    b = doc["baseline"]
    b["per_category"]["advisory_operator"] = {"n": 12, **{m: value for m in METRICS}}
    cats = b["per_category"].values()
    n = sum(c["n"] for c in cats)
    for m in METRICS:
        b["aggregate"][m] = round(sum(c[m] * c["n"] for c in cats) / n, 4)
    b["aggregate"]["n"] = n
    doc["config"]["n_queries"] += 12
    return doc


def _compare(tmp_path, capsys, committed, candidate):
    paths = []
    for name, doc in (("committed", committed), ("candidate", candidate)):
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(doc), encoding="utf-8")
        paths.append(str(path))
    code = G.main(["ci_compare_eval.py", *paths])
    return code, capsys.readouterr().out


def test_an_advisory_category_that_falls_does_not_fail(tmp_path, capsys):
    """Even when the committed baseline holds it."""
    code, out = _compare(tmp_path, capsys, _with_advisory(_committed(), 1.0), _with_advisory(_committed(), 0.0))
    assert code == 0, out
    lines = [line for line in out.splitlines() if "category:advisory_operator" in line]
    assert lines and all(line.startswith("ADV") for line in lines), out


def test_an_advisory_category_on_one_side_only_does_not_fail(tmp_path, capsys):
    with_it = _with_advisory(_committed(), 0.0)
    code, out = _compare(tmp_path, capsys, _committed(), with_it)
    assert code == 0, out
    code, out = _compare(tmp_path, capsys, with_it, _committed())
    assert code == 0, out


def test_a_normal_category_that_falls_still_fails(tmp_path, capsys):
    """And a rise of the advisory questions does not hide it."""
    candidate = _with_advisory(_committed(), 1.0)
    for cat in ("python", "howto"):
        candidate["baseline"]["per_category"][cat]["ndcg_at_10"] -= 0.15
    code, out = _compare(tmp_path, capsys, _with_advisory(_committed(), 0.0), candidate)
    assert code == 1
    failed = [line for line in out.splitlines() if line.startswith("FAIL")]
    assert any("category:python" in line for line in failed), out
    assert any("aggregate" in line and "ndcg_at_10" in line for line in failed), out


def _advisory_alone(value):
    doc = _with_advisory(_committed(), value)
    b = doc["baseline"]
    b["per_category"] = {"advisory_operator": b["per_category"]["advisory_operator"]}
    b["aggregate"] = dict(b["per_category"]["advisory_operator"])
    b["negative"] = None
    b["name_integrity"]["unresolved_violations"] = 3
    doc["config"]["n_queries"] = 12
    return doc


def test_a_run_of_the_advisory_file_alone_is_reported_and_passes(tmp_path, capsys):
    code, out = _compare(tmp_path, capsys, _committed(), _advisory_alone(0.0))
    assert code == 0, out
    assert "category:advisory_operator" in out
    assert "nothing was gated" in out


def test_a_run_with_no_categories_still_fails(tmp_path, capsys):
    """Only a run that holds advisory questions and nothing else is let through."""
    candidate = _committed()
    candidate["baseline"]["per_category"] = {}
    code, _ = _compare(tmp_path, capsys, _committed(), candidate)
    assert code == 1


@pytest.mark.parametrize("target", [["--write-baseline"], ["--out", str(BASELINE)]])
def test_the_driver_does_not_write_advisory_numbers_into_the_baseline(monkeypatch, target):
    import run_eval

    def no_kb(*args, **kwargs):
        raise AssertionError("the driver went on to the knowledge base")

    monkeypatch.setattr(run_eval, "resolve_kb_root", no_kb)
    before = BASELINE.read_bytes()
    monkeypatch.setattr(sys, "argv", ["run_eval.py", "--queries", str(EVAL / ADVISORY), *target])
    with pytest.raises(SystemExit) as stop:
        run_eval.main()
    assert "advisory" in str(stop.value)
    assert BASELINE.read_bytes() == before


@pytest.mark.parametrize("argv", [["--queries", str(EVAL / ADVISORY)], ["--write-baseline"]])
def test_the_driver_goes_on_with_every_other_run(monkeypatch, argv):
    """The advisory file without the baseline, and the baseline from the gate's own file."""
    import run_eval

    class WentOn(Exception):
        pass

    def kb(*args, **kwargs):
        raise WentOn

    monkeypatch.setattr(run_eval, "resolve_kb_root", kb)
    monkeypatch.setattr(sys, "argv", ["run_eval.py", *argv])
    with pytest.raises(WentOn):
        run_eval.main()


# ---------------------------------------------------------------------------
# "X to Y": the operator's own page is right too
# ---------------------------------------------------------------------------
def _chunk(kind, name, content=""):
    return {"content": content, "metadata": {"type": kind, "name": name, "family": name.split()[-1]}}


@pytest.mark.parametrize("file, qid, name", CONVERTER_ROWS)
def test_the_converters_own_page_is_right(file, qid, name):
    predicate = _row(file, qid)["relevant_predicate"]
    assert P.is_relevant(_chunk("operator_overview", name), predicate)
    assert P.is_relevant(_chunk("build_instruction", name), predicate)
    assert not P.is_relevant(_chunk("operator_overview", "Noise TOP"), predicate)
    assert not P.is_relevant(_chunk("parameter_group", name), predicate)
    others = [n for n in CONVERTERS.values() if n != name]
    assert not any(P.is_relevant(_chunk("operator_overview", n), predicate) for n in others)


@pytest.mark.parametrize("file, qid, name", CONVERTER_ROWS)
def test_the_new_clause_is_the_last_and_the_old_two_stay(file, qid, name):
    first, second, new = _row(file, qid)["relevant_predicate"]["clauses"]
    assert first == {"type_any": ["build_instruction"], "op_name_any": [name]}
    assert second["type_any"] == ["build_instruction", "recipe", "pattern"]
    assert new == {"type_any": ["operator_overview"], "op_name_any": [name]}


@pytest.mark.parametrize("file", ["labeled_queries.jsonl", "heldout_queries.jsonl"])
def test_no_other_question_has_an_overview_clause(file):
    have = {r["id"] for r in _rows(file)
            for clause in r.get("relevant_predicate", {}).get("clauses", [])
            if "operator_overview" in clause.get("type_any", [])}
    assert have == {qid for f, qid, _ in CONVERTER_ROWS if f == file}


# ---------------------------------------------------------------------------
# the advisory set keeps the same rules
# ---------------------------------------------------------------------------
ADVISORY_CONVERTERS = {"adv-ob-01": ["TOP to CHOP"], "adv-ob-02": ["DAT to SOP"],
                       "adv-ob-03": ["CHOP to SOP", "CHOP to POP"], "adv-ob-04": ["POP to SOP"]}


@pytest.mark.parametrize("qid, names", sorted(ADVISORY_CONVERTERS.items()))
def test_an_advisory_x_to_y_question_accepts_the_converters_own_page(qid, names):
    predicate = _row(ADVISORY, qid)["relevant_predicate"]
    for name in names:
        assert P.is_relevant(_chunk("operator_overview", name), predicate)
        assert P.is_relevant(_chunk("build_instruction", name), predicate)
    assert not P.is_relevant(_chunk("operator_overview", "Noise TOP"), predicate)


def test_targets_and_clauses_of_an_advisory_question_name_the_same_parameters():
    for r in _rows(ADVISORY):
        if "targets" in r:
            accepted = {(pyclass, code) for clause in r["relevant_predicate"]["clauses"]
                        for pyclass in clause.get("python_class_any", [])
                        for code in clause.get("param_code_any", [])}
            assert accepted == {tuple(pair) for pair in r["targets"]}, r["id"]


@pytest.mark.parametrize("qid, operators", [
    ("adv-pk-01", 4), ("adv-pk-02", 2), ("adv-pk-03", 22), ("adv-pk-05", 2), ("adv-pk-08", 4),
    ("adv-pu-01", 4), ("adv-pu-07", 3)])
def test_a_question_that_names_no_operator_accepts_every_operator_with_that_parameter(qid, operators):
    """Counted in `operators.json` of the fourth build of 0.3.0: the operators with the same
    parameter code and label (22 have "Pre-Multiply RGB by Alpha"). With one of them
    accepted alone, a right answer on any other was counted as wrong."""
    assert len({pyclass for pyclass, _ in _row(ADVISORY, qid)["targets"]}) == operators


def test_reading_a_parameter_does_not_accept_the_entry_on_setting_one():
    clauses = _row(ADVISORY, "adv-oy-01")["relevant_predicate"]["clauses"]
    assert [n for clause in clauses for n in clause.get("meta_name_any", [])] == ["get_parameter"]


def test_no_workflow_runs_the_advisory_file():
    """A run of that file alone passes the comparison with nothing gated, so it is never
    the file of a gate step."""
    for path in (REPO / ".github" / "workflows").glob("*.yml"):
        assert "advisory_queries" not in path.read_text(encoding="utf-8"), path.name
