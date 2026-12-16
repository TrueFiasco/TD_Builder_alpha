"""KB lookups that can outgrow the answer budget come in parts (TE1).

`find_operator_examples` (up to 47 KB on the current KB), `find_parameter_usage`
(up to 97 KB) and `query_graph` (up to 42 KB) returned their whole answer in
one go, past the 24 KB a session can read. Over budget, each now answers in
parts of WHOLE entries: every part fits, says which part it is and the exact
call that returns the next, and the parts together are the whole answer. Under
budget the answer is unchanged, byte for byte. These are the long forms
(compact=false); the short defaults are tested in test_kb_short_answers.py.

Hermetic: the knowledge graph is faked at the module-global seam the handlers
read; the real call_tool is driven.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

import mcp_server as srv  # noqa: E402

BUDGET = 24 * 1024  # pinned literal, independent of the server constant


def _example(i: int, fam: str = "TOP") -> dict:
    return {
        "example_id": f"{fam}/thing{fam}/example{i}",
        "operator_type": f"thing{fam}",
        "text_explanation": "x" * 1200,
        "operators": [{"name": f"op{i}_{k}", "type": f"{fam}:thing",
                       "parameters": {"amp": k, "mode": "add"}} for k in range(12)],
        "connections": [{"from": f"op{i}_0", "to": f"op{i}_1"}],
    }


class _FakeGraph:
    nodes = ["x"]

    def __init__(self, n_examples=20):
        self.n = n_examples

    def find_examples_by_operator(self, operator, limit=10, family=None):
        if operator == "multi":
            return {"_resolution": "multi-family", "_query": "multi",
                    "_families": ["CHOP", "TOP"],
                    "results_by_family": {"CHOP": [_example(i, "CHOP") for i in range(8)],
                                          "TOP": [_example(i) for i in range(8)]}}
        return [_example(i) for i in range(self.n)][:limit if operator == "big" else 2]

    def resolve_operator(self, name, family=None):
        return {"query": name, "status": "exact", "suggestions": [],
                "operators": [{"name": "Thing TOP", "family": "TOP",
                               "tokens": ["TOP:thing"]}]}

    def find_parameter_usage(self, operator_type, parameter_name, limit=10, op_tokens=None):
        return [{"parameter_name": "amp", "parameter_value": i % 3,
                 "operator_instance": f"op{i}", "operator_type": "TOP:thing",
                 "example": _example(i)} for i in range(limit)]

    def get_operators_by_family(self, family):
        return [{"name": f"Thing{i} {family}", "source": "wiki",
                 "data": {"family": family, "blurb": "y" * 600}} for i in range(80)]

    def get_operator_parameters(self, operator):
        return {f"par{i}": {"code": f"par{i}", "description": "z" * 500} for i in range(80)}

    def get_related_operators(self, operator):
        return [{"name": "Other TOP"}]


@pytest.fixture(autouse=True)
def fake_kb(monkeypatch):
    monkeypatch.setattr(srv, "_KB_STATUS", "ready")
    monkeypatch.setattr(srv, "knowledge_graph", _FakeGraph())


def _call(tool, args):
    return asyncio.run(srv.call_tool(tool, args))[0].text


def _size(text):
    return len(text.encode("utf-8"))


def _all_parts(tool, args):
    first = _call(tool, args)
    assert _size(first) < BUDGET, _size(first)
    data = json.loads(first)
    meta = data["_part"]
    assert meta["part"] == 1 and meta["of"] >= 2
    assert f"part=2" in meta["next"] and tool in meta["next"]
    parts = [data]
    for k in range(2, meta["of"] + 1):
        text = _call(tool, {**args, "part": k})
        assert _size(text) < BUDGET, (k, _size(text))
        d = json.loads(text)
        assert d["_part"]["part"] == k
        parts.append(d)
    assert parts[-1]["_part"]["next"] is None
    return parts


def test_examples_under_budget_unchanged():
    text = _call("find_operator_examples", {"operator": "small", "compact": False})
    assert text == json.dumps(_FakeGraph().find_examples_by_operator("small"))


def test_examples_over_budget_come_in_whole_parts_that_rebuild_the_answer():
    args = {"operator": "big", "family": "TOP", "limit": 20, "compact": False}
    full = _FakeGraph().find_examples_by_operator("big", 20)
    assert _size(json.dumps(full)) > BUDGET
    parts = _all_parts("find_operator_examples", args)
    # the exact call for the next part repeats the caller's own arguments
    assert "operator='big'" in parts[0]["_part"]["next"]
    assert "family='TOP'" in parts[0]["_part"]["next"]
    joined = [ex for p in parts for ex in p["results"]]
    assert joined == full  # whole examples: names, types, parameter values intact
    # part 1 says what every part holds
    idx = parts[0]["_part"]["index"]
    assert sum(len(v) for v in idx.values()) == len(full)


def test_multi_family_examples_regroup_by_family():
    parts = _all_parts("find_operator_examples", {"operator": "multi", "compact": False})
    full = _FakeGraph().find_examples_by_operator("multi")
    rebuilt = {}
    for p in parts:
        r = p["results"]
        assert r["_resolution"] == "multi-family"
        for fam, exs in r["results_by_family"].items():
            rebuilt.setdefault(fam, []).extend(exs)
    assert rebuilt == full["results_by_family"]


def test_part_out_of_range_is_an_error_naming_the_count():
    text = _call("find_operator_examples", {"operator": "big", "limit": 20, "part": 99,
                                            "compact": False})
    assert text.startswith("ERROR") and "part 99" in text and " of " in text


def test_parameter_usage_over_budget_comes_in_parts():
    args = {"operator_type": "TOP:thing", "parameter_name": "amp", "limit": 20,
            "compact": False}
    parts = _all_parts("find_parameter_usage", args)
    joined = [h for p in parts for h in p["results"]]
    assert joined == _FakeGraph().find_parameter_usage("TOP:thing", "amp", 20)
    assert "compact=true" in parts[0]["_part"]["note"]


def test_query_graph_family_and_params_come_in_parts():
    fam = _all_parts("query_graph", {"command": "family", "family": "TOP", "compact": False})
    assert [o for p in fam for o in p["results"]] == _FakeGraph().get_operators_by_family("TOP")
    assert "compact=true" in fam[0]["_part"]["note"]
    prm = _all_parts("query_graph", {"command": "params", "operator": "Thing TOP",
                                     "compact": False})
    rebuilt = {}
    for p in prm:
        rebuilt.update(p["results"])
    assert rebuilt == _FakeGraph().get_operator_parameters("x")
    assert "get_parameter_detail" in prm[0]["_part"]["note"]


def test_query_graph_small_answer_unchanged():
    text = _call("query_graph", {"command": "related", "operator": "Thing TOP"})
    assert text == json.dumps([{"name": "Other TOP"}])


def test_part_argument_is_in_each_schema():
    tools = {t.name: t for t in asyncio.run(srv.list_tools())}
    for name in ("find_operator_examples", "find_parameter_usage", "query_graph"):
        assert "part" in tools[name].inputSchema["properties"], name
