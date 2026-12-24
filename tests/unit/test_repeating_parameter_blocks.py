"""get_parameter_detail knows block N of a repeating block from block 0 (ticket 224),
without the KB. On the real parameter lists: test_kb_answers_from_everything_it_holds.py.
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
import repeating_blocks as rb  # noqa: E402


def _p(code, kind="float", **more):
    return {"code": code, "display_name": code, "type": kind, "description": f"About {code}.",
            **more}


def _group(code, *members):
    return {"code": code, "display_name": code, "description": "", "tuple_group": True,
            "tuple_components": list(members)}


PARAMS = {p["code"]: p for p in (
    _p("vec", "int", description="Sequence of vectors"),
    _p("vec0name", "string", default=""),
    _group("vec0value", "vec0valuex", "vec0valuey"),
    _p("vec0valuex", default=0.5, starts_at={"val": 1}),
    _p("dev", "unknown"), _p("dev0menu", "menu", machine_menu=True),
    _group("color0rgb"), _p("color", "int"),
    _group("aspect", "aspect1", "aspect2"), _p("aspect1"), _p("aspect2"),
    _p("input0preop", "menu"), _p("input1preop", "menu"),
    _p("numblocks", "toggle"), _p("numcolorbufs", "int"), _p("fontcolorr"),
    _p("pt0posx"),
)}


class _FakeGraph:
    nodes = ["x"]

    def get_operator_info(self, name):
        return {"name": name, "family": "TOP",
                "wiki_parameters": {} if name == "Bare TOP" else
                {k: v for k, v in PARAMS.items() if name != "Vec TOP" or k != "numblocks"}}


@pytest.fixture(autouse=True)
def fake_kb(monkeypatch):
    monkeypatch.setattr(srv, "_KB_STATUS", "ready")
    monkeypatch.setattr(srv, "knowledge_graph", _FakeGraph())


def _ask(name, operator="Test TOP"):
    return asyncio.run(srv.call_tool("get_parameter_detail", {
        "operator_name": operator, "parameter_name": name}))[0].text


def test_the_sequences_of_an_operator():
    assert rb.sequences(list(PARAMS.items())) == {
        "vec": ["vec0name", "vec0value", "vec0valuex"], "dev": ["dev0menu"],
        "color": ["color0rgb"], "pt": ["pt0posx"]}
    assert rb.sequences([]) == {} == rb.sequences(None)


def test_block_n_is_block_0_under_its_own_name():
    d = json.loads(_ask("vec12valuex"))
    assert (d["code"], d["type"], d["default"]) == ("vec12valuex", "float", 0.5)
    assert "default_note" not in d               # that was read on a new operator's block 0
    assert "default_note" in json.loads(_ask("vec0valuex"))
    assert d["_note"].startswith("Block 12 of the repeating block 'vec', from the entry of "
                                 "block 0 ('vec0valuex')")
    assert "op('x').seq.vec.numBlocks is 13 or more" in d["_note"]


def test_every_name_in_the_answer_is_of_that_block():
    assert json.loads(_ask("vec2value"))["members"] == ["vec2valuex", "vec2valuey"]
    assert "op('<path>').par.dev3menu.menuNames" in json.loads(_ask("dev3menu"))["options_note"]
    d = json.loads(_ask("color4rgbg"))           # a component without an entry of its own
    assert d["code"] == "color4rgb" and d["requested_parameter"] == "color4rgbg"
    assert "compound parameter 'color4rgb'" in d["_note"]
    assert json.loads(_ask("VEC2VALUEX"))["code"] == "vec2valuex"


@pytest.mark.parametrize("asked", ["input2preop", "aspect1name", "vec1nothing", "vec01name",
                                   "sampler1top", "numcolor0", "nummissing"])
def test_what_does_not_repeat_is_not_found(asked):
    assert _ask(asked).startswith(f"Parameter '{asked}' not found on operator 'Test TOP'")
    assert _ask(asked, "Bare TOP").startswith(f"Parameter '{asked}' not found")


def test_the_number_of_blocks():
    d = json.loads(_ask("numvec"))
    assert d["found"] is False
    assert d["sequences"] == {"vec": {
        "about": "Sequence of vectors", "block_0": ["vec0name", "vec0value", "vec0valuex"],
        "number_of_blocks": "op('x').seq.vec.numBlocks"}}
    assert json.loads(_ask("numblocks"))["type"] == "toggle"         # its own parameter
    d = json.loads(_ask("numBlocks", "Vec TOP"))
    assert list(d["sequences"]) == ["vec", "dev", "color", "pt"]
    assert json.loads(_ask("vec"))["sequence"]["number_of_blocks"] == "op('x').seq.vec.numBlocks"


def test_near_names_from_the_end():
    near = lambda guess: srv._nearest_param_codes(PARAMS, guess)
    assert near("value0") == ["vec0value"]
    assert near("name0") == ["vec0name"]
    assert near("fillcolorr") == ["fontcolorr"]
    assert near("colorr") == ["color", "color0rgb", "fontcolorr"]      # nearest first
    assert near("zzz0") == [] == near("0")
    assert "in block 3 it is 'vec3name'" in _ask("name3")
    assert "in block" not in _ask("name0")
