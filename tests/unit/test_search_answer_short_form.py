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


def test_the_note_promises_no_more_of_the_long_form_than_it_gives():
    """Of 171 long answers 106 were cut and 13 lost every record: "twelve records per hit"
    was not true of them."""
    assert "as many as fit in 24 KB" in sa.NOTE
    assert "as many as fit in 24 KB" in sa.COMPACT_ARGUMENT
    assert "twelve parameter records per hit and" not in sa.NOTE


def test_a_long_answer_made_short_loses_its_records():
    answer = _answer()
    for hit in answer["semantic_results"]:
        if "parameter_names" in hit:
            hit["parameters"], hit["parameters_capped"] = {"one": {"description": "d"}}, True
    out = sa.short_form(answer, note=sa.LONG_DID_NOT_FIT)
    assert all("parameters" not in h and "parameters_capped" not in h for h in out["semantic_results"])
    assert out["_short_form"] == sa.LONG_DID_NOT_FIT
    assert {k: v for k, v in out.items() if k != "_short_form"} \
        == {k: v for k, v in sa.short_form(_answer()).items() if k != "_short_form"}


def test_the_note_of_a_long_answer_that_did_not_fit_is_no_longer_than_the_usual_one():
    """So that such an answer fits wherever the default answer to the same question fits."""
    assert ob.emitted(sa.LONG_DID_NOT_FIT) <= ob.emitted(sa.NOTE)
    for call in ("compact=false", "n_results", "get_parameter_detail(operator_name=",
                 "find_operator_examples(operator="):
        assert call in sa.LONG_DID_NOT_FIT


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
        get_operator_info=lambda name: {"wiki_parameters": dict(records), "ground_truth_param_count": 28},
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
    assert hits[0]["ground_truth_param_count"] == 28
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


# -- what goes first, and what the long form may never lose ---------------------------

def _made(hits=5, content=600, records=12, record=300, examples=2, example=900, common=10, value=300,
          one_operator=False):
    """An answer as the handler has it for ``compact=false``, before the limit is applied."""
    answer = {"query": "q", "semantic_results": [], "relationships": {}, "search_type": "hybrid"}
    for i in range(hits):
        hit = _hit("Op0 TOP" if one_operator else f"Op{i} TOP", "Page", names=[f"p{j}" for j in range(30)])
        hit["content"] += " " + "c" * content
        hit["parameters"] = {f"p{j}": {"description": "y" * record} for j in range(records)}
        hit["parameters_capped"] = True
        hit["ground_truth_param_count"] = 38        # as the handler stamps it, in both forms
        answer["semantic_results"].append(hit)
        answer["relationships"][hit["metadata"]["operator_name"]] = {
            "family": "TOP",
            "common_parameters": {f"c{j}": "z" * value for j in range(common)},
            "sample_examples": [{"label": f"e{j}", "blob": "w" * example} for j in range(examples)]}
    return answer


def _both(answer, limit):
    """The default answer and the ``compact=false`` answer to one question, as sent."""
    short = copy.deepcopy(answer)
    for hit in short["semantic_results"]:                 # the handler leaves them out
        hit.pop("parameters", None), hit.pop("parameters_capped", None)
    short, _ = ob.fit_search_answer(sa.short_form(short), True, max_bytes=limit)
    long_, _ = ob.fit_search_answer(copy.deepcopy(answer), False, max_bytes=limit)
    return short, long_


def _less(short, long_):
    """Every field the short answer holds and the long one holds less of."""
    out = []
    for place, (a, b) in enumerate(zip(short["semantic_results"], long_["semantic_results"]), start=1):
        for key, value in a.items():
            if key == "parameter_names_in_result":
                if "parameter_names" not in b and b.get(key) != value:
                    out.append((place, key))
            elif key == "content":
                if len(b.get("content", "")) < len(value):
                    out.append((place, key))
            elif key not in ("content_chars_omitted", "content_hint") and b.get(key) != value:
                out.append((place, key))
    for operator, a in short["relationships"].items():
        b = long_["relationships"][operator]
        for key, value in a.items():
            if key == "examples_omitted":
                if len(b.get("sample_examples", ())) != value and b.get(key) != value:
                    out.append((operator, key))
            elif key == "common_parameter_names":
                if list(b.get("common_parameters", ())) != value and b.get(key) != value:
                    out.append((operator, key))
            elif b.get(key) != value:
                out.append((operator, key))
    if len(short["semantic_results"]) != len(long_["semantic_results"]):
        out.append("the number of hits")
    return out


def test_a_hit_that_loses_its_records_keeps_both_counts():
    """The count from the pages and the count read from TouchDesigner: the default answer
    holds both, so the long answer does too (the second was removed with the records)."""
    answer = _made(hits=5)
    out, cut = ob.budget_hybrid_results(answer, max_bytes=ob.emitted(answer) // 2)
    without = [h for h in out["semantic_results"] if h.get("parameters_omitted")]
    assert cut is True and without
    for hit in out["semantic_results"]:
        assert hit["parameter_count"] == 40 and hit["ground_truth_param_count"] == 38


def test_the_examples_go_before_the_values_of_the_common_parameters():
    answer = _made(hits=5, records=0, examples=2, example=2000, common=10, value=300)
    limit = ob.emitted(answer) - 5 * 2 * 1000              # some of the examples' bytes must go
    out, cut = ob.budget_hybrid_results(copy.deepcopy(answer), max_bytes=limit)
    assert cut is True
    for rel in out["relationships"].values():
        assert rel["examples_omitted"] == 2 and "sample_examples" not in rel
        assert len(rel["common_parameters"]) == 10 and "common_parameter_names" not in rel
    note = out["_truncation"]
    assert "sample examples omitted on 5 operator(s)" in note["reason"]
    assert "common parameters" not in note["reason"]
    assert "find_operator_examples(operator=" in note["hint"]


def test_the_values_of_the_common_parameters_go_when_the_examples_were_not_enough():
    answer = _made(hits=5, records=0, examples=2, example=300, common=10, value=900)
    out, cut = ob.budget_hybrid_results(copy.deepcopy(answer), max_bytes=ob.emitted(answer) // 2)
    assert cut is True
    for rel in out["relationships"].values():
        assert rel["examples_omitted"] == 2
        assert rel["common_parameter_names"] == [f"c{j}" for j in range(10)]
    reason = out["_truncation"]["reason"]
    assert reason.index("sample examples omitted") < reason.index("common parameters reduced to names")


def test_a_note_without_omitted_examples_does_not_name_their_call():
    answer = _made(hits=5, examples=0, common=0)
    out, cut = ob.budget_hybrid_results(answer, max_bytes=ob.emitted(answer) - 3000)
    assert cut is True and "find_operator_examples" not in out["_truncation"]["hint"]


def test_a_cut_text_says_that_fewer_results_give_it_whole():
    answer = _made(hits=8, content=6000, records=0, examples=0, common=0)
    out, cut = ob.budget_hybrid_results(answer, max_bytes=ob.emitted(answer) // 2)
    assert cut is True and out["semantic_results"][0]["content_chars_omitted"] > 0
    assert "smaller n_results" in out["_truncation"]["hint"]


def test_the_fullest_note_fits_the_room_kept_for_it():
    answer = _made(hits=9, content=6000, examples=2, example=900, common=10, value=900)
    answer["semantic_results"].append({
        "content": "USER COMPONENT I/O: glowKit (User) " + "z" * 6000, "score": 0.5, "score_kind": "reranked",
        "metadata": {"name": "glowKit", "license_tier": "user", "type": "block_io", "io_parts": 3}})
    out, cut = ob.budget_hybrid_results(answer, max_bytes=ob.HYBRID_SEARCH_MAX_BYTES)
    reason, hint = out["_truncation"]["reason"], out["_truncation"]["hint"]
    for stage in ("parameters omitted from 9 hit(s)", "sample examples omitted", "common parameters reduced",
                  "content trimmed"):
        assert stage in reason
    assert "content_hint" in hint and "find_operator_examples" in hint and "n_results" in hint
    assert ob.emitted({"_truncation": out["_truncation"]}) + 2 <= ob.NOTE_ROOM
    assert ob.emitted(out) <= ob.HYBRID_SEARCH_MAX_BYTES


def test_the_long_form_that_fits_without_its_records_keeps_all_else():
    answer = _made(hits=5)
    without = copy.deepcopy(answer)
    for hit in without["semantic_results"]:
        hit.pop("parameters")
    out, cut = ob.fit_search_answer(answer, False, max_bytes=ob.emitted(without) + ob.NOTE_ROOM + 400)
    assert cut is True and "_short_form" not in out
    assert all("parameter_names" in h and len(h["content"]) > 600 for h in out["semantic_results"])
    assert all(len(r["sample_examples"]) == 2 and len(r["common_parameters"]) == 10
               for r in out["relationships"].values())


def test_a_long_form_that_cannot_fit_is_the_short_form_and_says_so():
    """Not the long form with its values and texts cut below what the default answer holds."""
    answer = _made(hits=6, one_operator=True, records=12)
    short, _ = _both(answer, limit=10 ** 9)
    limit = ob.emitted(short) + 50                          # the default answer fits as it is
    short, long_ = _both(answer, limit)
    assert "_truncation" not in short and "_truncation" not in long_
    assert long_["_short_form"] == sa.LONG_DID_NOT_FIT
    assert {k: v for k, v in long_.items() if k != "_short_form"} \
        == {k: v for k, v in short.items() if k != "_short_form"}
    assert ob.emitted(long_) <= limit


@pytest.mark.parametrize("one_operator", [False, True])
@pytest.mark.parametrize("shape", [
    dict(hits=5), dict(hits=5, content=3000), dict(hits=10, content=1500),
    dict(hits=5, examples=2, example=4000, common=3, value=50),
    dict(hits=5, examples=0, common=20, value=600),
    dict(hits=3, records=12, record=900), dict(hits=8, records=0),
    dict(hits=10, content=4000, common=12, value=400, example=2500),
])
def test_the_long_form_never_holds_less_than_the_short_form(shape, one_operator):
    """For the same hits, at every limit from "all of it fits" down to "hardly any of it":
    whatever the default answer holds, the ``compact=false`` answer holds too."""
    answer = _made(one_operator=one_operator, **shape)
    whole = ob.emitted(answer)
    short_whole = ob.emitted(_both(answer, limit=10 ** 9)[0])
    limits = sorted({whole + 10, whole - 10, short_whole + 2000, short_whole + ob.NOTE_ROOM,
                     short_whole + 300, short_whole + 1, short_whole, short_whole - 1,
                     short_whole - 300, short_whole * 3 // 4, short_whole // 2, short_whole // 4}
                    | set(range(short_whole - 1500, short_whole + 1500, 97)))
    for limit in limits:
        if limit < 2000:
            continue
        short, long_ = _both(answer, limit)
        assert _less(short, long_) == [], (limit, short_whole, whole)
        if ob.emitted(short) <= limit:                      # where the short answer can be made to fit
            assert ob.emitted(long_) <= limit, (limit, short_whole, whole)


def test_the_handler_gives_the_short_form_when_the_long_one_cannot_fit(call, monkeypatch):
    short, size = call()
    monkeypatch.setattr(ob, "HYBRID_SEARCH_MAX_BYTES", size + 100)
    long_, long_size = call(compact=False)
    assert long_["_short_form"] == sa.LONG_DID_NOT_FIT and long_size <= size + 100
    assert {k: v for k, v in long_.items() if k != "_short_form"} \
        == {k: v for k, v in short.items() if k != "_short_form"}
