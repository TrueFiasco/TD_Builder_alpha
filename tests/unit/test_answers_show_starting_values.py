"""The two short lookup answers say what a new operator starts with (ticket 127).

Camera COMP `tz` is declared 0 and stands at 5 on every new camera. The KB says so in
`starts_at` beside `default` (ticket 101), and get_parameter_detail and the short
get_operator_info pass it on in words, only where the KB has the field: 65 device and
window operators were not measured, and a KB before the field (0.2.2) says nothing at all.

KB-free: a small registry goes through the real loader.
"""
from __future__ import annotations

import asyncio
import contextlib
import copy
import io
import json
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_SERVER_CORE = _REPO / "MCP" / "server_core"
if str(_SERVER_CORE) not in sys.path:
    sys.path.insert(0, str(_SERVER_CORE))

import mcp_server as srv  # noqa: E402
import unified_graph_query as ugq  # noqa: E402

BUILD = "099.2025.33550"
STARTS = _REPO / "kb_build" / "corrections_data" / "starting-values-2025.33550.json"


def _p(code, type_, default, **more):
    return {"code": code, "display_name": code, "type": type_, "default": default, **more}


REGISTRY = {
    "metadata": {"starts_measured_on": BUILD},
    "operators": [
        {"name": "Lamp COMP", "family": "COMP", "summary": "A lamp.", "parameters": [
            _p("tz", "float", 0.0, starts_at={"val": 5.0}),
            _p("tx", "float", 0.0),
            _p("lit", "toggle", False, starts_at={"val": True}),
            _p("order", "menu", "xyz", menuNames=["xyz", "zyx"], menuLabels=["X", "Z"],
               starts_at={"val": "zyx"}),
            _p("glow", "float", 1, starts_at={"expr": "ui.colors['lamp'][0]"}),
            _p("top", "string", "", starts_at={"val": "./back", "points_at": "own_operators"}),
            _p("clone", "string", "", starts_at={"expr": "op.TDTox.op('lamp')",
                                                 "points_at": "touchdesigner"}),
            _p("width", "float", 2, former_names=["w"], starts_at={"val": 3})]},
        # Not measured, or nothing to say: the KB cannot tell the two apart here.
        {"name": "Screen TOP", "family": "TOP", "summary": "A screen.", "parameters": [
            _p("size", "int", 256)]}]}


def _without_the_field():
    old = copy.deepcopy(REGISTRY)
    del old["metadata"]["starts_measured_on"]
    for op in old["operators"]:
        for p in op["parameters"]:
            p.pop("starts_at", None)
    return old


def _graph(tmp_path, registry):
    (tmp_path / "operators.json").write_text(json.dumps(registry), encoding="utf-8")
    (tmp_path / "graph.gpickle").write_bytes(b"")       # refused: an empty example graph
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return ugq.UnifiedGraphQuery(
            graphrag_json_path=str(tmp_path / "graphrag.json"),
            enhanced_graph_path=str(tmp_path / "graph.gpickle"),
            enriched_wiki_path=str(tmp_path / "operators.json"))


@pytest.fixture
def ask(tmp_path, monkeypatch):
    def _ask(tool, registry=REGISTRY, **args):
        monkeypatch.setattr(srv, "knowledge_graph", _graph(tmp_path, registry))
        return asyncio.run(srv._dispatch_tool(tool, args))[0].text
    return _ask


@pytest.fixture
def detail(ask):
    return lambda code, op="Lamp COMP", **kw: json.loads(
        ask("get_parameter_detail", operator_name=op, parameter_name=code, **kw))


# --- get_parameter_detail ------------------------------------------------------------
@pytest.mark.parametrize("code, says", [
    ("tz", "Declared default 0.0; a new operator starts at 5.0"),
    ("lit", "Declared default false; a new operator starts at true"),
    ("order", "Declared default 'xyz'; a new operator starts at 'zyx'"),
    ("glow", "Declared default 1; a new operator starts at the expression "
             "ui.colors['lamp'][0]"),
])
def test_one_parameter_says_both_values_and_the_build(detail, code, says):
    d = detail(code)
    assert d["default_note"] == f"{says} (measured on TouchDesigner 2025.33550)."
    keys = list(d)
    assert keys.index("default_note") == keys.index("default") + 1


def test_the_declared_default_stays_as_it_is(detail):
    assert detail("tz")["default"] == 0.0


@pytest.mark.parametrize("code, where", [
    ("top", "It names an operator inside the component itself, which a built file may not hold."),
    ("clone", "It names a component built into TouchDesigner, which a built file may not hold."),
])
def test_a_value_that_names_an_operator_says_so(detail, code, where):
    assert detail(code)["default_note"].endswith(f"2025.33550). {where}")


def test_an_old_parameter_name_says_it_too(detail):
    d = detail("w")
    assert d["code"] == "width" and "starts at 3 " in d["default_note"]


@pytest.mark.parametrize("op, code", [("Lamp COMP", "tx"), ("Screen TOP", "size")])
def test_without_the_field_nothing_is_said(detail, op, code):
    assert "default_note" not in detail(code, op)


def test_a_kb_that_does_not_name_the_build_gets_no_invented_one(detail):
    registry = {**REGISTRY, "metadata": {}}
    assert (detail("tz", registry=registry)["default_note"]
            == "Declared default 0.0; a new operator starts at 5.0.")


# --- the short get_operator_info -----------------------------------------------------
def test_the_short_answer_lists_what_starts_elsewhere(ask):
    d = json.loads(ask("get_operator_info", operator_name="Lamp COMP"))
    assert d["parameters"]["tz"] == "float" and "tx" in d["parameters"]
    assert d["new_operator_starts_at"] == {
        "tz": "5.0 (declared default 0.0)",
        "lit": "true (declared default false)",
        "order": "'zyx' (declared default 'xyz')",
        "glow": "the expression ui.colors['lamp'][0] (declared default 1)",
        "top": "'./back' (declared default ''). It names an operator inside the component "
               "itself, which a built file may not hold.",
        "clone": "the expression op.TDTox.op('lamp') (declared default ''). It names a component "
                 "built into TouchDesigner, which a built file may not hold.",
        "width": "3 (declared default 2)"}
    assert "new_operator_starts_at" in d["_note"] and "TouchDesigner 2025.33550" in d["_note"]


def test_an_operator_without_the_field_is_not_said_to_start_at_its_defaults(ask):
    text = ask("get_operator_info", operator_name="Screen TOP")
    assert "starts" not in text and "33550" not in text


# --- a KB from before the field ------------------------------------------------------
@pytest.mark.parametrize("tool, args", [
    ("get_operator_info", {"operator_name": "Lamp COMP"}),
    ("get_parameter_detail", {"operator_name": "Lamp COMP", "parameter_name": "tz"}),
])
def test_an_older_kb_answers_as_before(ask, tool, args):
    d = json.loads(ask(tool, registry=_without_the_field(), **args))
    if tool == "get_operator_info":
        assert list(d) == ["name", "family", "type", "summary", "parameters", "has_examples",
                           "_note"]
        assert d["_note"].endswith("get_operator_info(..., compact=false).")
    else:
        assert list(d) == ["code", "name", "type", "description", "section", "default",
                           "options", "range"]


# --- size ----------------------------------------------------------------------------
def test_the_field_stays_small_on_every_operator_of_the_tracked_data(ask):
    """The short answer is the one always asked for; the tracked values decide its growth."""
    tracked = json.loads(STARTS.read_text(encoding="utf-8"))["operators"]
    heaviest = max(tracked, key=lambda name: len(json.dumps(tracked[name])))
    params = [_p(code, "string", "", starts_at=s) for code, s in tracked[heaviest].items()]
    new = {"metadata": {"starts_measured_on": BUILD}, "operators": [
        {"name": heaviest, "family": heaviest.split()[-1], "parameters": params}]}
    old = {"operators": [{**new["operators"][0], "parameters": [
        {k: v for k, v in p.items() if k != "starts_at"} for p in params]}]}
    size = [len(ask("get_operator_info", registry=r, operator_name=heaviest).encode("utf-8"))
            for r in (new, old)]
    assert 0 < size[0] - size[1] < 2000, (heaviest, size)
