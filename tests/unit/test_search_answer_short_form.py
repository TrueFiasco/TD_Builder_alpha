"""The default answer of `hybrid_search` is the short form (ticket 324, owner's decision 3).

WHY. Measured over 171 questions with five results: the middle answer was 29.8 KB and 106
of them were over the 24 KB at which a client cuts. Half of the bytes were the first twelve
parameter records of each hit's operator (the asked parameter was among them for 23 of 46
parameter questions), a quarter the sample examples. The short form is 7 KB in the middle
and none is over 24 KB. The long form stays: `compact=false`.

No knowledge base and no model: the handler runs over a made-up search and graph.
"""
from __future__ import annotations

import asyncio
import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))
sys.path.insert(0, str(REPO / "MCP"))

import output_budget as ob  # noqa: E402
import search_answer as sa  # noqa: E402


def _hit(operator, page, pyclass=None, names=("one", "two", "seq[0]{a,b}")):
    hit = {"content": f"{operator} '{page}' parameters: One (one).", "score": 0.9,
           "score_kind": "reranked",
           "metadata": {"type": "parameter_group", "operator_name": operator, "name": operator,
                        "python_class": pyclass or operator.replace(" ", "").lower()},
           "parameter_count": 40}
    if names is not None:
        hit["parameter_names"] = list(names)
    return hit


def _answer():
    return {
        "query": "noise speed",
        "semantic_results": [
            _hit("Noise TOP", "Noise"), _hit("Blur TOP", "Blur"), _hit("Noise TOP", "Transform"),
            {"content": "a recipe", "score": 0.5, "metadata": {"type": "recipe"}},
            _hit("Noise TOP", "Output"),
        ],
        "relationships": {
            "Noise TOP": {"family": "TOP", "common_parameters": {"period": 1},
                          "sample_examples": [{"label": "a", "blob": "x" * 900},
                                              {"label": "b", "blob": "y" * 900}]},
            "Blur TOP": {"family": "TOP", "common_parameters": {}, "sample_examples": []},
            "Gone TOP": {"error": "Operator not found in enhanced graph"},
        },
        "search_type": "hybrid",
    }


# -- the short form -------------------------------------------------------------------

def test_the_names_of_an_operator_come_once():
    out = sa.short_form(_answer())
    first, blur, second, recipe, third = out["semantic_results"]
    assert first["parameter_names"] == ["one", "two", "seq[0]{a,b}"]
    assert blur["parameter_names"] == ["one", "two", "seq[0]{a,b}"]
    for later in (second, third):
        assert "parameter_names" not in later
        assert later["parameter_names_in_result"] == 1      # counted from 1, as a reader counts
        assert later["parameter_count"] == 40               # the true count stays on every hit
    assert "parameter_names_in_result" not in recipe and "parameter_names" not in recipe


def test_an_operator_is_one_by_its_class_and_else_by_its_name():
    answer = {"semantic_results": [
        _hit("Noise TOP", "Noise", pyclass="noiseTOP"), _hit("Noise", "Transform", pyclass="noiseTOP"),
        {**_hit("Wave CHOP", "Wave"), "metadata": {"operator_name": "Wave CHOP"}},
        {**_hit("Wave CHOP", "Channel"), "metadata": {"operator_name": "Wave CHOP"}},
    ]}
    out = sa.short_form(answer)["semantic_results"]
    assert [h.get("parameter_names_in_result") for h in out] == [None, 1, None, 3]


def test_a_later_hit_keeps_its_names_when_the_first_has_none():
    answer = {"semantic_results": [_hit("Noise TOP", "Noise", names=None), _hit("Noise TOP", "Output")]}
    out = sa.short_form(answer)["semantic_results"]
    assert "parameter_names_in_result" not in out[0]
    assert out[1]["parameter_names"] and "parameter_names_in_result" not in out[1]


def test_the_examples_become_a_count_and_the_rest_of_a_relationship_stays():
    out = sa.short_form(_answer())["relationships"]
    assert out["Noise TOP"] == {"family": "TOP", "common_parameters": {"period": 1}, "examples_omitted": 2}
    assert out["Blur TOP"] == {"family": "TOP", "common_parameters": {}, "examples_omitted": 0}
    assert out["Gone TOP"] == {"error": "Operator not found in enhanced graph"}


def test_the_answer_says_how_to_get_what_it_left_out():
    note = sa.short_form(_answer())["_short_form"]
    for call in ("get_parameter_detail(operator_name=", "get_operator_info(operator_name=",
                 "find_operator_examples(operator=", "compact=false"):
        assert call in note
    assert len(note.encode("utf-8")) < 400


def test_nothing_else_changes():
    before = _answer()
    out = sa.short_form(copy.deepcopy(before))
    assert out["query"] == before["query"] and out["search_type"] == before["search_type"]
    for a, b in zip(out["semantic_results"], before["semantic_results"]):
        assert a["content"] == b["content"] and a["metadata"] == b["metadata"] and a["score"] == b["score"]


@pytest.mark.parametrize("answer", [None, [1, 2], "text", {}, {"semantic_results": None, "relationships": []},
                                    {"semantic_results": ["not a hit", {"metadata": None}]}])
def test_an_answer_of_another_shape_passes(answer):
    out = sa.short_form(copy.deepcopy(answer))
    if isinstance(answer, dict):
        assert {k: v for k, v in out.items() if k != "_short_form"} == answer
    else:
        assert out == answer


def test_an_error_answer_gets_no_note():
    assert sa.short_form({"error": "warming up"}) == {"error": "warming up"}


# -- the handler ----------------------------------------------------------------------

@pytest.fixture
def call(monkeypatch):
    import mcp_server as srv

    records = {f"p{i}": {"label": f"P{i}", "description": "d" * 300} for i in range(30)}
    graph = SimpleNamespace(
        get_operator_info=lambda name: {"wiki_parameters": dict(records)},
        resolve_operator=lambda name: {"operators": []})
    monkeypatch.setattr(srv, "knowledge_graph", graph)
    monkeypatch.setattr(srv, "hybrid_search", SimpleNamespace(
        search=lambda query, n_results=5: {**_answer(), "semantic_results": [
            {k: v for k, v in h.items() if k not in ("parameter_names", "parameter_count")}
            for h in _answer()["semantic_results"]]}))

    def go(**arguments):
        (content,) = asyncio.run(srv._dispatch_tool("hybrid_search", {"query": "noise speed", **arguments}))
        return json.loads(content.text), len(content.text.encode("utf-8"))
    return go


def test_the_default_answer_is_the_short_form(call):
    answer, size = call()
    hits = answer["semantic_results"]
    assert all("parameters" not in h for h in hits)
    assert len(hits[0]["parameter_names"]) == 30 and hits[0]["parameter_count"] == 30
    assert hits[2]["parameter_names_in_result"] == 1
    assert answer["relationships"]["Noise TOP"]["examples_omitted"] == 2
    assert "_short_form" in answer
    assert call(compact=True)[0] == answer
    long_answer, long_size = call(compact=False)
    assert size < long_size / 3


def test_the_long_form_is_there_on_request(call):
    answer, _ = call(compact=False)
    hits = answer["semantic_results"]
    assert len(hits[0]["parameters"]) == 12 and hits[0]["parameters_capped"] is True
    assert all(len(h["parameter_names"]) == 30 for h in hits if "parameters" in h)
    assert len(answer["relationships"]["Noise TOP"]["sample_examples"]) == 2
    assert "_short_form" not in answer


def test_the_tool_says_which_form_is_the_default():
    import mcp_server as srv

    (tool,) = [t for t in asyncio.run(srv.list_tools()) if t.name == "hybrid_search"]
    compact = tool.inputSchema["properties"]["compact"]
    assert compact["default"] is True
    assert "get_parameter_detail" in tool.description
    assert "false" in compact["description"] and "24" in compact["description"]


# -- the server's limit is the client's -----------------------------------------------

def test_the_limit_is_24_kb():
    assert ob.HYBRID_SEARCH_MAX_BYTES == 24 * 1024


def _long_hit(i, records=12):
    hit = _hit(f"Op{i} TOP", "Page", names=[f"p{j}" for j in range(30)])
    hit["parameters"] = {f"p{j}": {"description": "y" * 300} for j in range(records)}
    hit["parameters_capped"] = True
    return hit


def test_an_answer_too_long_loses_the_records_of_the_last_hits_first():
    answer = {"query": "q", "semantic_results": [_long_hit(i) for i in range(5)], "relationships": {}}
    one = ob.emitted(_long_hit(0))
    out, cut = ob.budget_hybrid_results(answer, max_bytes=int(one * 3.5))
    assert cut is True
    kept = ["parameters" in h for h in out["semantic_results"]]
    assert kept == [True, True, False, False, False] or kept == [True, True, True, False, False]
    for h in out["semantic_results"]:
        assert h["parameter_names"] and h["parameter_count"] == 40
        assert ("parameters_omitted" in h) != ("parameters" in h)
    assert "last" in out["_truncation"]["reason"]


def test_the_answer_as_sent_fits_the_limit_with_its_note():
    """Measured as the handler sends it: a letter outside ASCII is six bytes there. An
    answer that is under the limit by its UTF-8 bytes and over it as sent is cut too."""
    answer = {"query": "q", "semantic_results": [_long_hit(i) for i in range(5)], "relationships": {}}
    for h in answer["semantic_results"]:
        h["content"] = "é…" * 100
    assert ob.sized(answer) < ob.emitted(answer) - 2000
    limit = (ob.sized(answer) + ob.emitted(answer)) // 2
    out, cut = ob.budget_hybrid_results(answer, max_bytes=limit)
    assert cut is True
    assert len(json.dumps(out).encode("utf-8")) <= limit
    assert "parameters" in out["semantic_results"][0]
