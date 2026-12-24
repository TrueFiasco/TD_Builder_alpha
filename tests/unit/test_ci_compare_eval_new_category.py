"""The eval gate reports a new question category and does not gate it (ticket 210).

HERMETIC: the committed eval/baseline.json and made-up candidates; no KB, no model.

WHY. Ticket 210 adds 12 questions (`parameter_late`) to the gate's question file for
parameters in the 15th place of a page and later. The committed baseline was measured
without them, so until a re-bless the gate must neither fail on them (the query count and
the aggregate differ) nor let them hide a drop in a committed category.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import ci_compare_eval as G  # noqa: E402

BASELINE = REPO / "eval" / "baseline.json"
LATE = {"n": 12, "recall_at_5": 0.0, "mrr": 0.0, "ndcg_at_10": 0.0}


def _run(tmp_path, candidate, capsys):
    cand = tmp_path / "candidate.json"
    cand.write_text(json.dumps(candidate), encoding="utf-8")
    code = G.main(["ci_compare_eval.py", str(BASELINE), str(cand)])
    return code, capsys.readouterr().out


def _committed():
    return json.loads(BASELINE.read_text(encoding="utf-8"))


def _with_late(doc, late=LATE):
    """The candidate run_eval writes when the question file has the 12 late questions."""
    doc = copy.deepcopy(doc)
    b = doc["baseline"]
    pc = b["per_category"]
    pc["parameter_late"] = dict(late)
    n = sum(v["n"] for v in pc.values())
    for m in ("recall_at_5", "mrr", "ndcg_at_10"):
        b["aggregate"][m] = round(sum(v[m] * v["n"] for v in pc.values()) / n, 4)
    b["aggregate"]["n"] = n
    doc["config"]["n_queries"] += late["n"]
    return doc


def test_the_committed_baseline_against_itself_passes(tmp_path, capsys):
    code, out = _run(tmp_path, _committed(), capsys)
    assert code == 0, out
    assert "NEW" not in out and "committed categories" not in out


def test_a_new_category_is_reported_and_not_gated(tmp_path, capsys):
    cand = _with_late(_committed())
    assert cand["baseline"]["aggregate"]["ndcg_at_10"] < _committed()["baseline"]["aggregate"]["ndcg_at_10"] - G.AGG_TOL
    code, out = _run(tmp_path, cand, capsys)
    assert code == 0, out
    assert "NEW  category:parameter_late" in out
    assert "n_queries (committed categories)" in out
    assert "1 new category (parameter_late; 12 questions) reported, not gated" in out


def test_the_aggregate_of_the_committed_categories_still_gates(tmp_path, capsys):
    """A new category must not hide a drop: python down 0.15 on nDCG (within nothing)."""
    cand = _with_late(_committed())
    cand["baseline"]["per_category"]["python"]["ndcg_at_10"] -= 0.15
    cand["baseline"]["per_category"]["howto"]["ndcg_at_10"] -= 0.15
    code, out = _run(tmp_path, cand, capsys)
    assert code == 1
    assert any(l.startswith("FAIL aggregate (committed categories)") and "ndcg_at_10" in l for l in out.splitlines())


def test_a_changed_committed_category_still_fails_the_count(tmp_path, capsys):
    cand = _with_late(_committed())
    cand["config"]["n_queries"] += 1
    code, out = _run(tmp_path, cand, capsys)
    assert code == 1
    assert any(l.startswith("FAIL config") and "n_queries (committed categories)" in l for l in out.splitlines())


@pytest.mark.parametrize("cat", ["parameter", "python"])
def test_a_missing_committed_category_still_fails(tmp_path, capsys, cat):
    cand = _with_late(_committed())
    del cand["baseline"]["per_category"][cat]
    code, out = _run(tmp_path, cand, capsys)
    assert code == 1
    assert f"category:{cat}" in out and "MISSING" in out


def test_the_question_file_has_the_late_category_the_baseline_lacks():
    """The state this PR leaves: 12 late questions in the file, none in the baseline."""
    rows = [json.loads(l) for l in (REPO / "eval" / "labeled_queries.jsonl").read_text(encoding="utf-8").splitlines()
            if l.strip()]
    late = [r for r in rows if r.get("category") == "parameter_late"]
    assert len(late) == 12
    committed = _committed()
    assert "parameter_late" not in committed["baseline"]["per_category"]
    assert len(rows) - len(late) == committed["config"]["n_queries"]
    for r in late:
        (clause,) = r["relevant_predicate"]["clauses"]
        assert set(clause) == {"python_class_any", "type_any", "param_code_any", "text_contains_any"}
        assert clause["type_any"] == ["parameter_group"]
