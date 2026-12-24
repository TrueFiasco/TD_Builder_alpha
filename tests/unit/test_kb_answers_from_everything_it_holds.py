"""The knowledge base answers from everything it holds (ticket 224), on the real KB.

Some answers said "not found" or "no example" although the data is in the file:

  * `KB/operators.json` holds 592 Python class records; get_operator_info('Matrix') said
    that no such entry exists, and 'Par' came back as an operator of the SOP family.
  * get_parameter_detail knew `const0value` and not `const1value`: the KB records block 0
    of a repeating block, TouchDesigner has as many blocks as the operator is given.
  * a guess that is the end of a real name (`value0`) got "no close match".
  * 97 operators have no example network of their own and are used in the examples of
    others; the answer said there was no example.

Drives the real call_tool over the real knowledge graph (requires_kb). The rules without
the KB: test_python_class_answers.py, test_repeating_parameter_blocks.py.
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import re
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.requires_kb

REPO = Path(__file__).resolve().parents[2]
KB = REPO / "KB"
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

import mcp_server as srv  # noqa: E402

BUDGET = 24 * 1024


@pytest.fixture(scope="module")
def kg():
    if not (KB / "operators.json").exists():
        pytest.fail("KB not fetched: KB/operators.json is missing")
    import unified_graph_query as ugq
    with contextlib.redirect_stdout(io.StringIO()):
        return ugq.UnifiedGraphQuery(
            graphrag_json_path=str(KB / "graphrag.json"),
            enhanced_graph_path=str(KB / "knowledge_graph_enhanced.gpickle"),
            enriched_wiki_path=str(KB / "operators.json"),
        )


@pytest.fixture(autouse=True)
def server_on_real_graph(kg, monkeypatch):
    monkeypatch.setattr(srv, "_KB_STATUS", "ready")
    monkeypatch.setattr(srv, "knowledge_graph", kg)


def _call(tool, **args):
    with contextlib.redirect_stdout(io.StringIO()):
        text = asyncio.run(srv.call_tool(tool, args))[0].text
    assert len(text.encode("utf-8")) < BUDGET, (tool, args, len(text))
    return text


def _info(name, **args):
    return json.loads(_call("get_operator_info", operator_name=name, **args))


def _param(operator, parameter):
    return _call("get_parameter_detail", operator_name=operator, parameter_name=parameter)


def _run_call(call: str) -> dict:
    """Run a call as an answer spells it."""
    m = re.search(r"get_operator_info\((.*?)\)", call)
    assert m, call
    return _info(**{{"operator_name": "name"}.get(k, k): v
                    for k, v in eval(f"dict({m.group(1)})").items()})


# --- 1. Python classes ----------------------------------------------------------
@pytest.mark.parametrize("asked", ["Matrix", "matrix", "Matrix Class", "Matrix_Class",
                                   "tdu.Matrix", "class:Matrix"])
def test_a_class_answers_with_its_members(asked):
    d = _info(asked)
    assert d["found"] is True and d["python_class"] == "Matrix"
    assert "4x4 matrix" in d["description"]
    assert d["members"]["invert()"] == "None: Inverts the values in the matrix."
    assert len(d["members"]) == 26


def test_no_record_holds_a_read_only_member_so_every_answer_says_it_is_not_whole(kg):
    """`Channel.owner`, `OP.path` and `Matrix.rows` stand in TouchDesigner's help and in no
    record. When a KB build brings them, this fails: then the sentence can go."""
    signatures = {m[0] for r in kg.class_records for m in r[3]}
    assert not {"path", "inputs", "inputConnectors", "outputConnectors", "connections",
                "owner", "numRows", "width", "module"} & signatures
    for name in ("Channel", "OP", "timerCHOP", "noiseTOP", "Monitor"):
        for compact in (True, False):
            told = _info(f"class:{name}", compact=compact)["incomplete"]
            assert "read-only" in told and f"get_td_class_details(class_name='{name}')" in told


def test_the_classes_of_the_tdu_module_are_those_its_page_lists(kg):
    page = next(p for p in kg.guide_records if p["name"] == "TDU Class")
    listed = set(re.findall(r"\w+ \u2192 tdu\. ?(\w+) \(Read Only\)", page["sections"][0]["content"],
                            re.I))
    assert listed == set(srv.python_classes.IN_TDU)
    assert "get_td_module_help(target='tdu.Matrix'" in _info("Matrix")["incomplete"]


def test_a_name_that_is_a_page_and_a_class_gives_the_page_and_names_the_class(kg):
    pages, pc, both = srv._guide_pages(), srv._python_classes(), 0
    for name in pages.lookup_names():
        c, info = pc.resolve(name), kg.get_operator_info(name)
        if c is None or (info and (info.get("has_wiki_docs") or info.get("has_enriched"))):
            continue                                              # an operator's name
        d = _info(name)
        assert "page" in d and "members" not in d, name
        assert _run_call(d["python_class"])["python_class"] == c.name
        both += 1
    assert both >= 15
    assert "eval(index)" in _info("Channel Class")["members"]
    assert _run_call(_info("Channel Class")["guide_page"])["page"] == "Channel"


def test_par_is_the_class_and_no_operator():
    d = _info("Par")
    assert d["python_class"] == "Par" and "family" not in d
    assert d["members"]["eval()"] and d["members"]["menuNames"]


def test_a_useful_page_stays_and_names_the_class():
    d = _info("POP")
    assert d["page"] == "POP" and "outline" in d
    c = _run_call(d["python_class"])
    assert c["python_class"] == "POP"
    assert "numPoints(delayed=False, max=False)" in c["members"]


def test_an_operator_stays_the_answer_and_names_the_class():
    d = _info("Project")                              # Project SOP, and the class `Project`
    assert d["family"] == "SOP" and d["parameters"]
    assert _run_call(d["python_class"])["python_class"] == "Project"
    d = _info("Timer CHOP")
    assert d["family"] == "CHOP" and d["parameters"]
    c = _run_call(d["python_class"])
    assert c["python_class"] == "timerCHOP"
    assert any(m.startswith("goTo(") for m in c["members"])


def test_an_operator_class_gives_what_it_adds_and_says_what_it_inherits():
    d = _info("timerCHOP Class")
    assert d["inherits"] == ["CHOP", "OP"]
    assert not {"numSamples", "nodeX"} & set(d["members"])
    whole = _info("class:timerCHOP", compact=False)
    assert {m.get("from") for m in whole["members"]} == {None, "CHOP", "OP"}
    assert _run_call(d["operator"])["name"] == "Timer CHOP"


def test_a_class_names_its_operator_and_no_other(kg):
    """`COMP` is also the build token of the Composite TOP and CHOP."""
    assert "operator" not in _info("class:COMP")
    pc = srv._python_classes()
    named = 0
    for name in {r[0] for r in kg.class_records}:
        d = _info(f"class:{name}")
        if "operator" in d:
            named += 1
            operator = eval(d["operator"].split("operator_name=")[1].rstrip(")"))
            assert pc.of_operator(kg.get_operator_info(operator)) is pc.resolve(name)
    assert named > 480


def test_the_whole_of_the_longest_class_fits_one_answer():
    """17.8 KB in KB 0.2.2 (test_python_class_answers.py has one that comes in parts)."""
    names = [m["name"] for m in _info("class:webrtcDAT", compact=False)["members"]]
    assert len(names) == len(set(names)) and {"openConnection()", "nodeX"} <= set(names)


def test_an_operator_without_a_class_record_says_so_and_names_its_family():
    d = _info("Accumulate POP Class")
    assert d["found"] is False and "class:POP" in d["message"]


def test_every_operator_name_and_every_useful_page_answers_as_before(kg):
    """No class takes the place of a documented operator or of a page worth reading."""
    for info in kg.enriched_wiki.values():
        assert "parameters" in _info(info["operator_name"]), info["operator_name"]


# --- 2. repeating blocks ----------------------------------------------------------
@pytest.mark.parametrize("operator, asked, first", [
    ("GLSL POP", "sampler1top", "sampler0top"),
    ("Constant CHOP", "const1value", "const0value"),
    ("Constant CHOP", "const12name", "const0name"),
    ("GLSL POP", "attr1customname", "attr0customname"),
    ("GLSL TOP", "vec1valuex", "vec0valuex"),
])
def test_block_n_answers_with_the_entry_of_block_0(operator, asked, first):
    d, d0 = json.loads(_param(operator, asked)), json.loads(_param(operator, first))
    assert d["code"] == asked
    assert (d["type"], d["description"], d["options"]) == (
        d0["type"], d0["description"], d0["options"])
    number = int(re.search(r"\d+", asked).group())
    assert f"block {number}" in d["_note"].lower() and first in d["_note"]
    assert ".seq." in d["_note"] and "numBlocks" in d["_note"]


def test_a_group_of_block_n_names_the_members_of_that_block():
    d = json.loads(_param("GLSL TOP", "vec3value"))
    assert d["code"] == "vec3value"
    assert d["members"] == ["vec3valuex", "vec3valuey", "vec3valuez", "vec3valuew"]


def test_the_number_of_blocks_is_named_with_the_sequence():
    d = json.loads(_param("Constant CHOP", "numconst"))
    assert d["found"] is False
    assert d["sequences"]["const"]["block_0"] == ["const0name", "const0value"]
    assert "op('x').seq.const.numBlocks" in d["_note"]
    assert json.loads(_param("Constant CHOP", "numblocks"))["sequences"] == d["sequences"]
    many = json.loads(_param("GLSL TOP", "numblocks"))["sequences"]
    assert {"vec", "color", "array", "matrix", "ac", "const", "buffer"} == set(many)


def test_a_real_parameter_of_that_name_stays_the_answer():
    d = json.loads(_param("Parameter DAT", "numblocks"))
    assert d["code"] == "numblocks" and d["type"] == "toggle"


@pytest.mark.parametrize("operator, asked", [
    ("Noise TOP", "sampler0top"), ("Noise TOP", "sampler1top"),   # no samplers there
    ("GLSL TOP", "sampler1top"),                                  # nor on this one
    ("Constant CHOP", "const1nonsense"),                          # no such field
    ("Transform CHOP", "input2preop"),                            # two inputs, no block
    ("Noise TOP", "numblocks"), ("Constant CHOP", "numvec"),
])
def test_what_does_not_repeat_stays_not_found(operator, asked):
    assert _param(operator, asked).startswith(
        f"Parameter '{asked}' not found on operator '{operator}'")


# --- 3. near names ------------------------------------------------------------------
@pytest.mark.parametrize("operator, guess, real", [
    ("Constant CHOP", "value0", "const0value"),
    ("Constant CHOP", "name0", "const0name"),
    ("GLSL TOP", "chopuniname0", "array0chop"),
    ("Text TOP", "fillcolorr", "fontcolorr"),
])
def test_a_guess_that_is_the_end_of_a_real_name_finds_it(kg, operator, guess, real):
    text = _param(operator, guess)
    assert text.startswith(f"Parameter '{guess}' not found on operator '{operator}'")
    near = re.search(r"Closest names on this operator: ([^.]+)\.", text).group(1).split(", ")
    assert real in near[:2]
    assert set(near) <= set(kg.get_operator_info(operator)["wiki_parameters"])


# --- 4. "no example" ------------------------------------------------------------------
def test_an_operator_used_in_the_examples_of_others_says_where():
    d = json.loads(_call("find_operator_examples", operator="Math Mix POP"))
    assert d["_resolution"] == "no-examples" and d["examples"] == []
    assert "of its own" in d["message"] and d["used_in_count"] >= len(d["used_in"]) > 0
    ex = json.loads(_call("find_operator_examples", operator="Math Mix POP",
                          example_id=d["used_in"][0]))
    ex = ex.get("results", ex)
    assert "POP:mathmix" in {o["type"] for o in ex["operators"]}
    info = _info("Math Mix POP")
    assert info["example_count"] == 0 and info["used_in_other_examples"] == d["used_in_count"]


def test_an_operator_no_example_uses_says_that():
    d = json.loads(_call("find_operator_examples", operator="Kinect Azure CHOP"))
    assert d["_resolution"] == "no-examples" and "used_in" not in d
    assert "gap in the examples" in d["message"]
    assert "used_in_other_examples" not in _info("Kinect Azure CHOP")


def test_no_operator_that_an_example_uses_is_said_to_be_in_none(kg):
    types = {(o.get("type") or "").lower() for n in kg.nodes.values()
             if n.get("type") == "ExampleNetwork" and n.get("is_useful")
             for o in n.get("operators", [])}
    elsewhere = 0
    for info in kg.enriched_wiki.values():
        name = info["operator_name"]
        r = kg.find_examples_by_operator(name, 1)
        if not isinstance(r, dict) or r.get("_resolution") != "no-examples":
            continue
        used = any(t.lower() in types for ref in kg.resolve_operator(name)["operators"]
                   for t in ref["tokens"])
        assert bool(r.get("used_in")) is used, name
        elsewhere += used
    assert elsewhere >= 90


@pytest.mark.parametrize("bare, name", [("Audio File In", "Audio File In CHOP"),
                                        ("Math Mix", "Math Mix POP")])
def test_a_bare_name_finds_what_the_whole_name_finds(kg, bare, name):
    """'Audio File In' said that no example network shows it: the examples write
    `audiofilein`."""
    assert kg.find_examples_by_operator(bare) == kg.find_examples_by_operator(name) != []


def test_a_bare_name_of_several_operators_gives_each_family(kg):
    r = kg.find_examples_by_operator("Blob Track")
    assert r["_resolution"] == "multi-family" and r["_families"] == ["CHOP", "TOP"]
    assert r["results_by_family"]["TOP"] == kg.find_examples_by_operator("Blob Track TOP")


def test_an_empty_family_of_a_bare_name_says_where_its_operator_is_used(kg):
    r = json.loads(_call("find_operator_examples", operator="constant", limit=1))
    assert r["results_by_family"]["MAT"] == [] and r["results_by_family"]["TOP"]
    assert set(r["none_of_its_own"]) == {"Constant MAT"}
    used = r["none_of_its_own"]["Constant MAT"]
    assert used["used_in_count"] >= len(used["used_in"]) > 1
    assert "MAT:constant" in {o["type"] for o in kg.get_example(used["used_in"][0])["operators"]}
