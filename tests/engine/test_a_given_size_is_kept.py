"""Ticket 214: a TOP that is given a size gets that size.

``"resolution": [64, 32]`` wrote the two numbers and left the Output Resolution menu at "Use
Input". With a wire into the TOP TouchDesigner then takes the input's size: a Level TOP behind
a 16 x 16 input came out 16 x 16 (read on 2025.33550), td_validate said valid, the build said
SUCCESS, and nothing named it.

  both numbers, no menu     ``resolution: [w, h]``, or ``resolutionw`` and ``resolutionh``: the
                            build writes the menu as ``custom``
  the menu is given         it stays; where a wire into the TOP (or the parent panel) decides
                            the size all the same, both tools say so in one warning
  one number, no menu       stays as given: the other number would be TouchDesigner's 256, which
                            no design asked for. With a wire into the TOP both tools say that it
                            counts for nothing

Which TOPs work another way was read of ``par.enable`` for 93 of the 147 with the menu (ticket
220): the numbers go off with a wire on the first input, on a few also without one, and on
fifteen (Null, In, Out TOP) they and the menu are always off. The sizes named in these tests
were read of files this build wrote, loaded into 2025.33550 on 24 December 2026.
"""
import asyncio
import copy
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402

bootstrap.setup()

from core import design_parts, menu_values  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402

BOTH_MODES = pytest.mark.parametrize("mode", ["toe", "tox"])
pytestmark = pytest.mark.requires_kb

FRAG = "out vec4 fragColor;\nvoid main(){ fragColor = vec4(1.0); }\n"
CUSTOM = "outputresolution 0 custom"


def _op(name, kind="level", family="TOP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _behind(name="l1", kind="level", **params):
    """A TOP with a Constant TOP wired into it."""
    return {"operators": [_op("in1", "constant"), _op(name, kind, parameters=params)],
            "connections": [{"from": "in1", "to": name}]}


def _files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def _through_the_tools(server, monkeypatch, folder, design, mode="toe"):
    """(td_validate's answer, the build's answer, {name of an operator: its .parm lines})"""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def packed(ending):
        def write(self, name):
            path = Path(self.output_dir) / f"{name}.{ending}"
            path.write_bytes(b"packed " * 60)
            return path
        return write

    monkeypatch.setattr(ToeBuilderBridge, "_collapse", packed("toe"))
    monkeypatch.setattr(ToxBuilder, "_collapse_tox", packed("tox"))
    ask = lambda tool, **arguments: json.loads(asyncio.run(  # noqa: E731
        server.call_tool(tool, copy.deepcopy(arguments)))[0].text)
    return (ask("td_validate", network=design),
            ask("td_build_project", design=design, project_name="p", output_dir=str(folder),
                mode=mode), _parms(folder))


def _parms(folder):
    return {p.stem: p.read_text(encoding="utf-8").splitlines()
            for p in Path(folder).rglob("*.parm")}


def _size(lines):
    return sorted(line for line in lines if "resolution" in line.split(" ")[0])


def _said(answer):
    """The warnings of either tool that are about a size."""
    texts = [w["message"] if isinstance(w, dict) else w for w in answer.get("warnings") or []]
    return [t for t in texts if "resolution" in t and not t.startswith("Written unchecked")]


# ---------------------------------------------------------------------------
# Both numbers and no menu: the size is set
# ---------------------------------------------------------------------------
SIZES = {
    "resolution": {"resolution": [64, 32]},
    "in another letter case": {"Resolution": [64, 32]},
    "the two names": {"resolutionw": 64, "resolutionh": 32},
    "the two names in another letter case": {"resolutionW": 64, "resolutionH": 32},
    "a list in an object": {"resolution": {"value": [64, 32]}},             # ticket 290
}


@BOTH_MODES
@pytest.mark.parametrize("label", list(SIZES))
def test_a_size_without_the_menu_is_built_with_it(server, tmp_path, monkeypatch, label, mode):
    verdict, answer, parms = _through_the_tools(
        server, monkeypatch, tmp_path / "out", _behind(**SIZES[label]), mode)
    assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
    assert _size(parms["l1"]) == [CUSTOM, "resolutionh 0 32", "resolutionw 0 64"]
    assert _said(verdict) == _said(answer) == []


def test_a_size_that_runs_on_an_expression_is_a_size(server, tmp_path, monkeypatch):
    design = _behind(resolution=[{"expr": "me.digits"}, {"raw": 32}])
    _verdict, _answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out", design)
    assert CUSTOM in parms["l1"]


PLACES = {
    "in a component": {"operators": [_op("c", "base", "COMP", **_behind(resolution=[64, 32]))]},
    "two levels down": {"operators": [_op("c", "base", "COMP", operators=[
        _op("d", "container", "COMP", **_behind(resolution=[64, 32]))])]},
    "in containers": {"containers": [{"name": "c", **_behind(resolution=[64, 32])}]},
    "under params": {"operators": [_op("l1", params={"resolution": [64, 32]})]},
    "listed apart from the operator": {
        "operators": [_op("l1", parameters={"resolutionh": 32})],
        "expressions": [{"operator": "l1", "parameter": "resolutionw", "expression": "me.digits"}]},
    # it has a parameter writer of its own
    "a GLSL TOP with uniforms": {"operators": [
        _op("l1", "glsl", pixel_shader=FRAG, uniforms=[{"name": "uA", "value": 1}],
            parameters={"resolution": [64, 32]})]},
}


@BOTH_MODES
@pytest.mark.parametrize("place", list(PLACES))
def test_at_every_depth_and_by_every_writer(server, tmp_path, monkeypatch, place, mode):
    verdict, answer, parms = _through_the_tools(
        server, monkeypatch, tmp_path / "out", PLACES[place], mode)
    assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
    assert [line for line in _size(parms["l1"]) if line.startswith("output")] == [CUSTOM]


def test_under_a_named_parent(server, tmp_path, monkeypatch):
    design = _behind(resolution=[64, 32])
    for op in design["operators"]:
        op["parent"] = "holder"
    _verdict, answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out", design,
                                                 "tox")
    assert answer["status"] == "SUCCESS" and CUSTOM in parms["l1"]


def test_every_type_that_has_the_menu_gets_it():
    """Told by the KB's own list. What starts at ``custom`` anyway is left alone."""
    from core import kb_operators
    has, already = [], {"TOP:render", "TOP:rendersimple", "TOP:script", "TOP:nvflex"}
    for op in kb_operators.entries():
        if op.build_token and any(p.code == "outputresolution" for p in op.parameters):
            has.append(op.build_token)
    none = menu_values._NO_SIZE
    assert len(has) > 140 and all(token.startswith("TOP:") for token in has)
    assert none | menu_values._SOURCE_DECIDES | menu_values._NOT_JUDGED <= set(has)
    design = {"operators": [_op(f"n{i}", token[4:], parameters={"resolution": [64, 32]})
                            for i, token in enumerate(has)]}
    parts = design_parts.settle(design)
    without = {node.token for node in parts.design.walk() if design_parts.writer_params(
        node, parts) != {"resolution": [64, 32], "outputresolution": "custom"}}
    assert without == (already & set(has)) | none


def test_the_command_line_builds_it_too(tmp_path, stand_in):
    from test_command_line_builds_like_the_tool import _run
    code, out, err = _run(PLACES["in a component"], tmp_path / "out" / "p.toe",
                          collapse=stand_in)
    assert code == 0, (out, err)
    assert CUSTOM in _parms(tmp_path / "out")["l1"]


# ---------------------------------------------------------------------------
# The menu is given: it stays
# ---------------------------------------------------------------------------
@BOTH_MODES
@pytest.mark.parametrize("word", ["custom", "fit", "limit", {"expr": "me.digits"},
                                  {"raw": "custom"}], ids=str)
def test_a_given_menu_stays_and_nothing_is_said(server, tmp_path, monkeypatch, word, mode):
    design = _behind(resolution=[64, 32], outputresolution=word)
    verdict, answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out", design, mode)
    menu, = [line for line in parms["l1"] if line.startswith("outputresolution ")]
    assert menu == (f"outputresolution 0 {word}" if isinstance(word, str)
                    else "outputresolution 0 custom" if "raw" in word
                    else "outputresolution 49 0 me.digits"), menu
    assert _said(verdict) == _said(answer) == []


@pytest.mark.parametrize("params, words", [
    ({"resolution": [64, 32], "outputresolution": "useinput"},
     ["'l1': resolution counts for nothing", '"useinput"', "the input's size", '"custom"']),
    ({"resolutionw": 64, "resolutionh": 32, "outputresolution": "half"},
     ["'l1': resolutionw and resolutionh count for nothing", '"half"']),
    ({"resolutionw": 64, "OutputResolution": "Use Input"},
     ["'l1': resolutionw counts for nothing", '"Use Input"']),
    ({"resolution": [64, 32], "outputresolution": {"raw": "2x"}},
     ["'l1': resolution counts for nothing", '"2x"']),
])
@BOTH_MODES
def test_a_menu_that_leaves_the_size_to_the_input_is_named(server, tmp_path, monkeypatch,
                                                           params, words, mode):
    verdict, answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out",
                                                _behind(**params), mode)
    assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
    said, = _said(verdict)
    assert _said(answer) == [said]
    assert all(word in said for word in words), said
    assert CUSTOM not in parms["l1"]


@pytest.mark.parametrize("given, counts", [
    ({"Resolution": [16, 16], "resolution": [64, 32]}, "resolution"),
    ({"resolution": [64, 32], "Resolution": [16, 16]}, "Resolution"),
    ({"resolutionW": 16, "resolution": [64, 32]}, "resolution"),
], ids=str)
@pytest.mark.parametrize("menus, built", [
    ({}, "custom"),
    ({"outputresolution": "useinput", "OutputResolution": "custom"}, "custom"),
    ({"OutputResolution": "custom", "outputresolution": "useinput"}, "useinput"),
], ids=str)
@BOTH_MODES
def test_a_size_in_two_spellings(server, tmp_path, monkeypatch, given, counts, menus, built, mode):
    """Where tickets 211 and 214 meet: the last spelling counts, of the size and of the menu,
    in the file and in what both tools say. One warning names each pair, and the one about the
    size is there only when the menu that counts loses it, and names what counts."""
    verdict, answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out",
                                                _behind(**given, **menus), mode)
    assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
    size = given[counts]
    assert _size(parms["l1"]) == [f"outputresolution 0 {built}", f"resolutionh 0 {size[1]}",
                                  f"resolutionw 0 {size[0]}"]
    twice = [t for t in _said(verdict) if "more than once" in t]
    lost = [t for t in _said(verdict) if "for nothing" in t]
    assert len(twice) == (2 if menus else 1) and sorted(twice + lost) == sorted(_said(answer))
    assert len(lost) == (built == "useinput")
    assert all(f"'l1': {counts} counts for nothing" in t and '"useinput"' in t for t in lost)


def test_the_parent_panels_size_needs_no_wire(server, tmp_path, monkeypatch):
    design = {"operators": [_op("n1", "noise", parameters={"resolution": [64, 32],
                                                           "outputresolution": "parpanel"})]}
    verdict, answer, _parm = _through_the_tools(server, monkeypatch, tmp_path / "out", design)
    said, = _said(verdict)
    assert _said(answer) == [said] and "the parent panel's size" in said


def test_without_a_wire_the_numbers_count(server, tmp_path, monkeypatch):
    """Read on 2025.33550: a TOP with no input at "useinput" has the size its numbers give."""
    design = {"operators": [_op("n1", "noise", parameters={"resolution": [64, 32],
                                                           "outputresolution": "useinput"})]}
    verdict, answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out", design)
    assert _said(verdict) == _said(answer) == [] and CUSTOM not in parms["n1"]


# ---------------------------------------------------------------------------
# One number and no menu
# ---------------------------------------------------------------------------
@BOTH_MODES
@pytest.mark.parametrize("given, other", [("resolutionw", "resolutionh"),
                                          ("resolutionh", "resolutionw")])
def test_one_number_is_no_size(server, tmp_path, monkeypatch, given, other, mode):
    verdict, answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out",
                                                _behind(**{given: 64}), mode)
    assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
    assert _size(parms["l1"]) == [f"{given} 0 64"]
    said, = _said(verdict)
    assert _said(answer) == [said]
    assert f"'l1': {given} counts for nothing" in said and other in said


def test_one_number_without_a_wire_counts(server, tmp_path, monkeypatch):
    design = {"operators": [_op("n1", "noise", parameters={"resolutionw": 64})]}
    verdict, answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out", design)
    assert _said(verdict) == _said(answer) == [] and _size(parms["n1"]) == ["resolutionw 0 64"]


WIRED = {
    "by inputs": {"operators": [_op("in1", "constant"),
                                _op("l1", inputs=["in1"], parameters={"resolutionw": 64})]},
    "in a component": {"operators": [_op("c", "base", "COMP", **_behind(resolutionw=64))]},
    "from a component": {"operators": [
        _op("c", "base", "COMP", operators=[_op("out1", "out")]),
        _op("l1", parameters={"resolutionw": 64})], "connections": [{"from": "c", "to": "l1"}]},
}


@pytest.mark.parametrize("label", list(WIRED))
def test_a_wire_counts_however_it_is_written(server, tmp_path, monkeypatch, label):
    verdict, answer, _parm = _through_the_tools(server, monkeypatch, tmp_path / "out",
                                                WIRED[label])
    said, = _said(verdict)
    place = "c/l1" if label == "in a component" else "l1"
    assert _said(answer) == [said]
    assert said.startswith(f"'{place}': resolutionw counts for nothing"), said


def test_only_a_wire_on_the_first_input_counts(server, tmp_path, monkeypatch):
    """A GLSL TOP with a wire on its second input alone was 64 x 32 at "useinput". A TOP that
    takes any number of inputs has no gap: TouchDesigner put the wire of a Composite and of a
    Switch TOP on the first input, and both had the input's size."""
    def said_of(kind, to_input):
        design = {"operators": [_op("in1", "constant"), _op("c1", kind, parameters={
            "resolution": [64, 32], "outputresolution": "useinput"})],
            "connections": [{"from": "in1", "to": "c1", "to_input": to_input}]}
        verdict, answer, _parm = _through_the_tools(
            server, monkeypatch, tmp_path / f"{kind}{to_input}", design)
        assert answer["status"] == "SUCCESS" and _said(verdict) == _said(answer)
        return len(_said(verdict))
    assert {(kind, i): said_of(kind, i) for kind in ("glsl", "comp", "switch") for i in (0, 1)} == {
        ("glsl", 0): 1, ("glsl", 1): 0, ("comp", 0): 1, ("comp", 1): 1, ("switch", 0): 1,
        ("switch", 1): 1}


@pytest.mark.parametrize("to_input", [0, 1])
@pytest.mark.parametrize("wired, other", [("p", "q"), ("q", "p")])
def test_one_name_in_two_parents_is_judged_by_its_own_wire(server, tmp_path, monkeypatch, wired,
                                                           other, to_input):
    """Ticket 235's form of a .tox: the wire in one parent says nothing about the other. The
    two spellings of the size tell which of the two was judged."""
    menu = {"outputresolution": "useinput"}
    design = {"operators": [_op("p", "base", "COMP"), _op("q", "base", "COMP"),
                            _op("in1", "constant", parent=wired),
                            _op("c1", "comp", parent=other, parameters={
                                "resolutionw": 64, "resolutionh": 32, **menu}),
                            _op("c1", "comp", parent=wired, parameters={
                                "resolution": [64, 32], **menu})],
              "connections": [{"from": f"{wired}/in1", "to": f"{wired}/c1", "to_input": to_input}]}
    verdict, answer, _parm = _through_the_tools(server, monkeypatch, tmp_path / "out", design,
                                                "tox")
    assert answer["status"] == "SUCCESS", answer
    said, = _said(verdict)
    assert _said(answer) == [said]
    assert said.startswith(f"'{wired}/c1': resolution counts for nothing"), said


# ---------------------------------------------------------------------------
# The TOPs TouchDesigner switches the numbers off for in another way (ticket 220)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("params", [
    {"resolution": [64, 32]}, {"resolutionw": 64},
    {"resolution": [64, 32], "outputresolution": "custom"}], ids=str)
@BOTH_MODES
def test_a_top_without_a_size_of_its_own_is_named(server, tmp_path, monkeypatch, params, mode):
    """A Null TOP has its input's size at every menu value (16 x 16 at "custom"), and 128 x 128
    without an input, so no menu is written for it."""
    verdict, answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out",
                                                _behind("n1", "null", **params), mode)
    assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
    said, = _said(verdict)
    assert _said(answer) == [said]
    assert "'n1': resolution" in said and "TOP:null" in said and "no size of its own" in said
    assert (CUSTOM in parms["n1"]) == ("outputresolution" in params)


def test_a_script_top_has_the_size_its_script_gives_it(server, tmp_path, monkeypatch):
    """2 x 2 with both numbers, the menu at "custom" and TouchDesigner's own first script."""
    design = {"operators": [_op("s1", "script", parameters={"resolution": [64, 32]})]}
    verdict, answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out", design)
    said, = _said(verdict)
    assert _said(answer) == [said] and "TOP:script" in said and CUSTOM not in parms["s1"]


@pytest.mark.parametrize("params, lost", [
    ({"resolution": [64, 32]}, False),
    ({"resolution": [64, 32], "outputresolution": "fit"}, False),
    ({"resolution": [64, 32], "outputresolution": "useinput"}, True),
    ({"resolutionw": 64}, True)], ids=str)
def test_a_file_decides_without_a_wire(server, tmp_path, monkeypatch, params, lost):
    """A Movie File In TOP has the size of its film until the menu says otherwise."""
    design = {"operators": [_op("m1", "moviefilein", parameters=params)]}
    verdict, answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out", design)
    assert _said(verdict) == _said(answer) and len(_said(verdict)) == lost
    assert all("'m1': resolution" in t and "its source's size" in t for t in _said(verdict))
    assert (CUSTOM in parms["m1"]) == (params == {"resolution": [64, 32]})


@pytest.mark.parametrize("params, lost", [
    ({"resolution": [64, 32]}, False),                                  # 64 x 32
    ({"resolution": [64, 32], "outputresolution": "useinput"}, True),   # 16 x 16
    ({"resolution": [64, 32], "outputresolution": "half"}, True),       # 8 x 8
    ({"resolutionw": 64}, True)], ids=str)                              # 16 x 16
@pytest.mark.parametrize("kind, source", [("select", "top"), ("cacheselect", "cachetop")])
def test_a_named_top_decides_without_a_wire(server, tmp_path, monkeypatch, kind, source, params,
                                            lost):
    """A Select TOP has the size of the TOP it names, though TouchDesigner leaves its numbers
    switched on."""
    design = {"operators": [_op("in1", "constant", parameters={"resolution": [16, 16]}),
                            _op("cache1", "cache", inputs=["in1"]),
                            _op("s1", kind, parameters={source: "cache1", **params})]}
    verdict, answer, _parm = _through_the_tools(server, monkeypatch, tmp_path / "out", design)
    assert _said(verdict) == _said(answer) and len(_said(verdict)) == lost
    assert all("'s1': resolution" in t and "its source's size" in t for t in _said(verdict))


@pytest.mark.parametrize("kind", ["render", "rendersimple"])
def test_no_word_where_the_numbers_stay_on(server, tmp_path, monkeypatch, kind):
    design = {"operators": [_op("x1", kind, parameters={
        "resolution": [64, 32], "outputresolution": "parpanel"})]}
    verdict, answer, _parm = _through_the_tools(server, monkeypatch, tmp_path / "out", design)
    assert _said(verdict) == _said(answer) == []


@pytest.mark.parametrize("starts_at", [None, {"val": "custom"}], ids=str)
def test_a_fit_top_goes_by_what_its_file_holds(monkeypatch, starts_at):
    """A new Fit TOP is at "custom", but one read from a file without the menu was at "useinput",
    16 x 16. A KB that says what a new one starts with makes the build write that menu value
    (core/starting_values.py); then one number alone counts."""
    from core import design as design_reader, param_names
    menu = {"code": "outputresolution", "default": "useinput"}
    if starts_at:
        menu["starts_at"] = starts_at
    kb = {"operators": [{"name": "Fit TOP", "build_token": "TOP:fit", "parameters": [menu]}]}
    monkeypatch.setattr(param_names, "load_kb", lambda path=None: kb)
    design = design_reader.read({"operators": [_op("f1", "fit", parameters={"resolutionw": 64})]})
    node, = design.in_design_order()
    assert len(menu_values.size_findings(design, {id(node.raw)})) == (starts_at is None)


# ---------------------------------------------------------------------------
# What works another way is built as before
# ---------------------------------------------------------------------------
def test_a_type_whose_size_works_another_way_is_built_as_before(server, tmp_path, monkeypatch):
    design = {"operators": [
        _op("render1", "render", parameters={"resolution": [64, 32]}),      # starts at custom
        _op("flex1", "nvflex", parameters={"resolutionw": 64, "resolutionh": 32}),
        _op("box", "container", "COMP", parameters={"w": 64, "h": 32}),     # its size is w, h
        _op("win", "window", "COMP", parameters={"winw": 64, "winh": 32}),
        _op("sop1", "metaball", "SOP", parameters={"resolution": [64, 32]}),    # has no menu
        _op("chop1", "noise", "CHOP", parameters={"resolution": [64, 32]})]}
    verdict, answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out", design)
    assert answer["status"] == "SUCCESS", answer
    assert _size(parms["render1"]) == _size(parms["flex1"]) == [
        "resolutionh 0 32", "resolutionw 0 64"]
    for name in ("render1", "flex1", "box", "win", "sop1", "chop1"):
        assert not [line for line in parms[name] if line.startswith("outputresolution")], name
    # nothing about a size; the SOP and the CHOP have no such parameters (ticket 242)
    assert [said.partition(", and the knowledge base")[0] for said in _said(answer)] == [
        f"'{name}': parameter 'resolution' is written as resolutionw, resolutionh"
        for name in ("sop1", "chop1")]


def test_without_a_kb_nothing_is_added(monkeypatch):
    from core import param_names

    def none(path=None):
        raise FileNotFoundError("no KB")
    monkeypatch.setattr(param_names, "load_kb", none)
    assert menu_values.with_size_menu({"resolution": [64, 32]}, "TOP:level") == {
        "resolution": [64, 32]}


# ---------------------------------------------------------------------------
# A design read back keeps its size settings
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("params", [
    {"resolution": [64, 32]}, {"resolutionw": 64, "resolutionh": 32}, {"resolutionw": 64},
    {"resolution": [64, 32], "outputresolution": "useinput"}], ids=str)
def test_a_converted_design_holds_what_was_given(params):
    design = {"operators": [_op("in1", "constant"), _op("l1", params=params, inputs=["in1"])]}
    before = copy.deepcopy(design)
    converter = FormatConverter(registry=None)
    back = converter.to_builder(converter.from_builder(copy.deepcopy(design)))
    given = next(o for o in back["operators"] if o["name"] == "l1")
    assert given["params"] == params and design == before


def test_the_reading_changes_no_design():
    design = _behind(resolution=[64, 32])
    before = copy.deepcopy(design)
    parts = design_parts.settle(design)
    node = [n for n in parts.design.walk() if n.name == "l1"][0]
    assert design_parts.writer_params(node, parts)["outputresolution"] == "custom"
    assert design == before and node.params == {"resolution": [64, 32]}


def test_a_file_read_back_keeps_the_size_it_holds(tmp_path):
    """TouchDesigner's own files hold sizes beside a menu they leave out. The reader of a
    file and the program that writes it back have nothing to do with the rule for a design."""
    from builders.toe_builder import TOEBuilder
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from parsers.lossless_parser import parse_toe_lossless
    builder = ToeBuilderBridge(str(tmp_path), verbose=False)
    builder._collapse = lambda name: None
    builder.build_from_design(copy.deepcopy(_behind(resolution=[64, 32])), "p")
    parm, = tmp_path.rglob("l1.parm")
    parm.write_text("?\nresolutionw 0 64\nresolutionh 0 32\n?\n", encoding="utf-8")
    network = parse_toe_lossless(tmp_path / "p.toe.dir", verbose=False)
    TOEBuilder(network, verbose=False).build(tmp_path / "again" / "p.toe", mode="toe")
    back, = (tmp_path / "again").rglob("l1.parm")
    assert back.read_text(encoding="utf-8") == parm.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Ticket 290: what a review of the rule found
# ---------------------------------------------------------------------------
def test_a_size_in_an_object_is_judged_like_the_list(server, tmp_path, monkeypatch):
    design = _behind(resolution={"value": [64, 32]}, outputresolution="useinput")
    verdict, answer, _parm = _through_the_tools(server, monkeypatch, tmp_path / "out", design)
    said, = _said(verdict)
    assert _said(answer) == [said] and said.startswith("'l1': resolution counts for nothing")


@BOTH_MODES
def test_a_size_in_an_object_inside_a_component_is_built_with_the_menu(server, tmp_path,
                                                                       monkeypatch, mode):
    design = {"operators": [_op("c", "base", "COMP", **_behind(resolution={"value": [64, 32]}))]}
    verdict, answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out", design, mode)
    assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
    assert _size(parms["l1"]) == [CUSTOM, "resolutionh 0 32", "resolutionw 0 64"]
    assert _said(verdict) == _said(answer) == []


ONE_VALUE = {"a text": "64x32", "an expression": {"expr": "[64, 32]"}, "one number": 512,
             "a text in an object": {"value": "64x32"}}


@BOTH_MODES
@pytest.mark.parametrize("deep", [False, True], ids=["at the top", "in a component"])
@pytest.mark.parametrize("label", list(ONE_VALUE))
def test_a_size_that_is_no_list_is_refused_with_the_names(server, tmp_path, monkeypatch, label,
                                                          deep, mode):
    """It was written as a line for "resolution", which no TOP has: 16 x 16 again."""
    design = _behind(resolution=ONE_VALUE[label])
    if deep:
        design = {"operators": [_op("c", "base", "COMP", **design)]}
    verdict, answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out", design, mode)
    said, = [e["message"] for e in verdict["errors"]]
    assert verdict["valid"] is False and answer["status"] == "ERROR" and said in answer["message"]
    assert said.startswith("'l1': parameter 'resolution' is ") and not parms
    assert "resolutionw" in said and "resolutionh" in said and '"resolution": [1280, 720]' in said


def test_a_parameter_that_is_called_resolution_keeps_its_value(server, tmp_path, monkeypatch):
    """The ZED SOP and the ZED POP have one, a single number; so may a component's own page."""
    design = {"operators": [_op("z1", "zed", "SOP", parameters={"resolution": 0.2}),
                            _op("c", "base", "COMP", parameters={"Resolution": 5},
                                custom_parameters=[{"name": "Resolution", "style": "Int"}])]}
    verdict, answer, parms = _through_the_tools(server, monkeypatch, tmp_path / "out", design)
    assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
    assert "resolution 0 0.2" in parms["z1"]


def test_the_same_loss_is_said_once_with_the_places(server, tmp_path, monkeypatch):
    """Of a design read out of a file there can be many."""
    lost = {"resolution": [64, 32], "outputresolution": "useinput"}
    inside = _op("c", "base", "COMP", operators=[_op("in1", "constant"), _op(
        "l1", inputs=["in1"], parameters=lost)])
    design = {"operators": [_op("in1", "constant"), inside, _op("n1", "null", parameters={
        "resolution": [64, 32]})] + [_op(f"l{i}", inputs=["in1"], parameters=lost)
                                     for i in range(1, 7)]}
    verdict, answer, _parm = _through_the_tools(server, monkeypatch, tmp_path / "out", design)
    assert _said(answer) == _said(verdict) and len(_said(verdict)) == 2, _said(verdict)
    menu, = [t for t in _said(verdict) if '"useinput"' in t]
    assert menu.startswith("'c/l1', 'l1', 'l2', 'l3', 'l4' and 2 more: resolution counts for "
                           "nothing. outputresolution is"), menu


def _read_from_a_file(folder, kind, lines, wired=True):
    """The network read out of a built project whose TOP ``l1`` has ``lines`` for parameters."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from parsers.lossless_parser import parse_toe_lossless
    design = _behind(kind=kind, resolution=[64, 32])
    if not wired:
        del design["connections"]
    builder = ToeBuilderBridge(str(folder), verbose=False)
    builder._collapse = lambda name: None
    builder.build_from_design(design, "p")
    parm, = folder.rglob("l1.parm")
    parm.write_text("\n".join(["?", *lines, "?", ""]), encoding="utf-8")
    return parse_toe_lossless(folder / "p.toe.dir", verbose=False)


NUMBERS = ["resolutionh 0 32", "resolutionw 0 64"]


@pytest.mark.parametrize("wired", [True, False], ids=["wired", "no wire"])
@pytest.mark.parametrize("way", ["builder", "canonical"])
@pytest.mark.parametrize("kind, lines, menu", [
    ("level", NUMBERS, "useinput"),
    ("fit", NUMBERS, "useinput"),       # a new one starts at "custom", one in a file does not
    ("level", NUMBERS + ["outputresolution 0 half"], "half"),
    ("level", NUMBERS + ["outputresolution 0 custom"], "custom"),
    ("level", NUMBERS[1:], None),       # one number: a build writes no menu either
    ("null", NUMBERS, None),            # no size of its own
    ("render", NUMBERS, None),          # at "custom" when it is left out
], ids=str)
def test_a_design_made_from_a_file_builds_what_the_file_meant(tmp_path, kind, lines, menu, way,
                                                              wired):
    """TouchDesigner leaves a menu at its start out of the file. The build's rule for a design
    took the two numbers beside it for a wish, and wrote the menu as "custom"."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    converter = FormatConverter()
    network = _read_from_a_file(tmp_path / "file", kind, lines,
                                wired and kind != "render")     # it takes no wire
    held = [dict(op.parameters or {}) for op in network.operators]
    if way == "canonical":
        network = converter.from_canonical(json.loads(json.dumps(converter.to_canonical(network))))
    made = converter.to_builder(network)
    top, = [op for op in made["operators"] if op["name"] == "l1"]
    assert top["params"].get("outputresolution") == menu, top
    if way == "builder":            # what was read says what the file holds, no more
        assert [dict(op.parameters or {}) for op in network.operators] == held
    builder = ToeBuilderBridge(str(tmp_path / "again"), verbose=False)
    builder._collapse = lambda name: None
    builder.build_from_design({"operators": [top, *(
        op for op in made["operators"] if op["name"] == "in1")]}, "p")
    assert _size(_parms(tmp_path / "again")["l1"]) == sorted(
        lines + [f"outputresolution 0 {menu}"] * (menu == "useinput"))


def test_a_design_a_person_wrote_is_not_changed_by_a_conversion():
    """Only a file leaves the menu out because it is at its start."""
    converter = FormatConverter()
    design = {"operators": [_op("in1", "constant"),
                            _op("l1", inputs=["in1"], params={"resolution": [64, 32]})]}
    back = converter.convert(converter.convert(design, "builder", "canonical"),
                             "canonical", "builder")
    assert [op.get("params") for op in back["operators"]] == [None, {"resolution": [64, 32]}]
