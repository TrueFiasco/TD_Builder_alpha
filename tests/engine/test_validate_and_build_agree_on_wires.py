"""Ticket 88: what td_validate and td_build_project still answered differently.

1. The component wire rules the build applied alone. For a component the design defines,
   a wire joins operators that share a parent: it enters through an In op and leaves
   through an Out op. The build stopped on a wire that did anything else; td_validate
   called the design valid. The rules are in ``core/wires.py`` now, so both tools refuse
   such a design, in one sentence, before a file is written, at any depth:

     a wire with no In op named, into a component where it is not clear which one it takes
     a wire with no Out op named, out of a component with several Out ops, or with none
     a wire that names an operator inside a component that is not one of its In ops
     a wire whose source is inside a component and is not one of its Out ops
     a wire from a component into itself

2. The first wire into a conversion operator (``sopto`` CHOP, ``chopto`` TOP, ...). The
   build takes it on purpose: it sets the operator's source parameter. td_validate refused
   it ("Cannot connect SOP to CHOP"). It is valid now when the source is of the family the
   operator converts from.

3. The ``operators`` count of the build's answer, at any depth.

4. ``table_data`` as an argument of td_validate, read the way the build tool reads it.
"""
import asyncio
import contextlib
import copy
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

# Both tools ask the operator registry, which is read from the KB.
pytestmark = pytest.mark.requires_kb


def _validate(server, design, **more):
    return json.loads(asyncio.run(server.call_tool(
        "td_validate", {"network": copy.deepcopy(design), **more}))[0].text)


def _build(server, tmp_path, design, mode="toe", **more):
    """td_build_project's answer. The collapse step, which needs TouchDesigner's file
    tool, is replaced by a placeholder file: these tests read the answer and the folder
    of files, and run where TouchDesigner is not installed."""
    with _no_collapse():
        return json.loads(asyncio.run(server.call_tool("td_build_project", {
            "network_design": copy.deepcopy(design), "project_name": "p",
            "output_dir": str(tmp_path / mode), "mode": mode, **more}))[0].text)


@contextlib.contextmanager
def _no_collapse():
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def placeholder(ext):
        def collapse(self, name):
            path = Path(self.output_dir) / f"{name}.{ext}"
            path.write_bytes(b"placeholder for a collapsed file " * 4)
            return path
        return collapse

    keep = ToxBuilder._collapse_tox, ToeBuilderBridge._collapse
    ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = placeholder("tox"), placeholder("toe")
    try:
        yield
    finally:
        ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = keep


def _messages(verdict):
    return [e["message"] for e in verdict.get("errors", [])]


def _op(name, family="TOP", kind="null", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _in(name, family="TOP"):
    return _op(name, family, "in")


def _out(name, family="TOP"):
    return _op(name, family, "out")


def _comp(name, kids, wires=None, kind="base"):
    return {"name": name, "type": kind, "family": "COMP", "operators": list(kids),
            "connections": list(wires or [])}


def _wire(src, dst, **kw):
    return {"from": src, "to": dst, **kw}


# ---------------------------------------------------------------------------
# 1. The component wire rules
# ---------------------------------------------------------------------------

TWO_IN = _comp("b", [_in("in1"), _in("in2"), _op("x")])
ONE_IN = _comp("b", [_in("in1"), _op("x")])
TWO_OUT = _comp("b", [_op("x"), _out("out1"), _out("out2")])
ONE_OUT = _comp("b", [_op("x"), _out("out1")])
NO_OUT = _comp("b", [_op("x")])

# <b> stands for the component by its path ('b', 'outer/b', 'far/outer/b': the list the
# wire stands in decides); the wire and the example are as that list writes them.
SEVERAL_IN = ("Cannot wire {wire} into component '<b>': '<b>' has {n} In ops: {ins}. Name "
              "the target explicitly, e.g. \"to\": \"b/in1\".")
# One In op and two wires: it takes one wire (ticket 251).
ONE_IN_TWO = ("Cannot wire {wire} into component '<b>': '<b>' has one In op, 'in1', so it "
              "takes one wire, and 2 come. Wire one of them to it, e.g. \"to\": \"b/in1\"; "
              "for the others, combine the wires into one before it (a Composite TOP, or a "
              "Merge CHOP, SOP or POP), or give each wire an In op of its own.")
SEVERAL_OUT = ("Cannot wire '{to}' from component '<b>': a component is never itself a data "
               "source; name its Out op. '<b>' has 2 Out ops: ['out1', 'out2']. Use an "
               "explicit source, e.g. \"from\": \"b/out1\".")
NO_OUT_OPS = ("Cannot wire 'z' from component '<b>': a component is never itself a data "
              "source, and '<b>' contains no Out operators. Add an Out op inside '<b>' and "
              "wire from it, e.g. \"from\": \"b/out1\".")

# label -> (the operators, the wires, the one sentence both tools give)
REFUSED = {
    "no In op named, two In ops": (
        [_op("a"), TWO_IN], [_wire("a", "b")],
        SEVERAL_IN.format(wire="'a' -> 'b'", n=2, ins="['in1', 'in2']")),
    "two wires with no In op named, one In op": (
        [_op("a"), _op("a2"), ONE_IN], [_wire("a", "b"), _wire("a2", "b")],
        ONE_IN_TWO.format(wire="'a' -> 'b'")),
    "the only In op named by one wire and left to another": (
        [_op("a"), _op("a2"), ONE_IN], [_wire("a", "b"), _wire("a2", "b/in1")],
        ONE_IN_TWO.format(wire="'a' -> 'b'")),
    "one wire with a number, one with no In op named": (
        [_op("a"), _op("a2"), TWO_IN], [_wire("a", "b", to_input=0), _wire("a2", "b")],
        SEVERAL_IN.format(wire="'a2' -> 'b'", n=2, ins="['in1', 'in2']")),
    "no Out op named, two Out ops": (
        [TWO_OUT, _op("z")], [_wire("b", "z")], SEVERAL_OUT.format(to="z")),
    "no Out op named, two Out ops, into a component": (
        [TWO_OUT, _comp("c", [_in("in1")])], [_wire("b", "c")], SEVERAL_OUT.format(to="c")),
    "no Out op named, no Out ops": ([NO_OUT, _op("z")], [_wire("b", "z")], NO_OUT_OPS),
    "an operator inside that is not an In op": (
        [_op("a"), ONE_IN], [_wire("a", "b/x")],
        "Connection 'a' -> 'b/x' reaches inside component '<b>', but a wire enters a "
        "component only through one of its In ops. '<b>' In ops: ['in1']. Use \"to\": "
        "\"b/in1\"."),
    "an In op two levels inside": (
        [_op("a"), _comp("b", [_comp("deep", [_in("in1")])])], [_wire("a", "b/deep/in1")],
        "Connection 'a' -> 'b/deep/in1' reaches inside component '<b>', but a wire enters "
        "a component only through one of its In ops. '<b>' In ops: none \u2014 add an In "
        "op inside it. Use \"to\": \"b/<In op>\"."),
    "a source inside that is not an Out op": (
        [ONE_OUT, _op("z")], [_wire("b/x", "z")],
        "Connection 'b/x' -> 'z' takes its source from inside component '<b>', but a wire "
        "leaves a component only through one of its Out ops. '<b>' Out ops: ['out1']. Use "
        "\"from\": \"b/<Out op>\", adding an Out op inside '<b>' if needed."),
    "an Out op two levels inside": (
        [_comp("b", [_comp("deep", [_out("out1")])]), _op("z")], [_wire("b/deep/out1", "z")],
        "Connection 'b/deep/out1' -> 'z' takes its source from inside component '<b>', "
        "but a wire leaves a component only through one of its Out ops. '<b>' Out ops: []. "
        "Use \"from\": \"b/<Out op>\", adding an Out op inside '<b>' if needed."),
    "a component into itself": (
        [_comp("b", [_in("in1"), _out("out1")])], [_wire("b", "b")],
        "Connection 'b' -> 'b' wires component '<b>' into itself."),
}

# where the list stands -> the path of a component 'b' in it
ABOVE = {"at the top level": "", "in a base COMP": "outer/", "in a containers entry": "outer/",
         "two levels down": "far/outer/"}

PLACES = {
    "at the top level": lambda ops, wires: {"operators": ops, "connections": wires},
    "in a base COMP": lambda ops, wires: {"operators": [_comp("outer", ops, wires)]},
    "in a containers entry": lambda ops, wires: {"containers": [
        {"name": "outer", "operators": ops, "connections": wires}]},
    "two levels down": lambda ops, wires: {"containers": [{"name": "far", "containers": [
        {"name": "outer", "children": ops, "connections": wires}]}]},
}


@pytest.mark.parametrize("place", sorted(PLACES))
@pytest.mark.parametrize("label", sorted(REFUSED))
def test_both_tools_refuse_the_wire_in_one_sentence(server, tmp_path, label, place):
    ops, wires, sentence = REFUSED[label]
    sentence = sentence.replace("<b>", ABOVE[place] + "b")
    design = PLACES[place](copy.deepcopy(ops), copy.deepcopy(wires))
    verdict = _validate(server, design)
    assert verdict["valid"] is False, verdict
    assert sentence in _messages(verdict), _messages(verdict)
    for mode in ("toe", "tox"):
        answer = _build(server, tmp_path, design, mode)
        assert answer["status"] == "ERROR", (mode, answer)
        assert sentence in answer["message"], (mode, answer["message"])
        # refused before a file is written
        assert not list((tmp_path / mode).rglob("*.n")), mode


BUILT = {
    "no In op named, one In op": ([_op("a"), ONE_IN], [_wire("a", "b")]),
    "no Out op named, one Out op": ([ONE_OUT, _op("z")], [_wire("b", "z")]),
    "In and Out ops named": (
        [_op("a"), _comp("b", [_in("in1"), _in("in2"), _out("out1"), _out("out2")]), _op("z")],
        [_wire("a", "b/in2"), _wire("b/out2", "z")]),
    "numbers pick the In ops": (
        [_op("a"), _op("a2"), TWO_IN], [_wire("a", "b", to_input=1), _wire("a2", "b", to_input=0)]),
    "one component into another, nothing named": (
        [_comp("b", [_out("out1")]), _comp("c", [_in("in1")])], [_wire("b", "c")]),
    "an Out op of a component into its own In op": (
        [_comp("b", [_in("in1"), _out("out1")])], [_wire("b/out1", "b/in1")]),
    "a wire listed above the component both its ends are in": (
        [_comp("b", [_op("x"), _op("y")])], [_wire("b/x", "b/y")]),
    "the Out suffix on an ordinary operator": (
        [_op("a"), _op("z")], [_wire("a/out1", "z/in1")]),
}


@pytest.mark.parametrize("place", sorted(PLACES))
@pytest.mark.parametrize("label", sorted(BUILT))
def test_the_wires_that_fit_are_still_valid_and_built(server, tmp_path, label, place):
    ops, wires = BUILT[label]
    design = PLACES[place](copy.deepcopy(ops), copy.deepcopy(wires))
    verdict = _validate(server, design)
    assert verdict["valid"] is True, _messages(verdict)
    for mode in ("toe", "tox"):
        answer = _build(server, tmp_path, design, mode)
        assert answer["status"] == "SUCCESS", (mode, answer)
        assert answer["connections"] == len(wires), (mode, answer)


def test_every_wire_rule_is_said_by_the_shared_rules(server):
    """The sentences come from core/wires.py: the build and td_validate call one function."""
    from core import wires
    for label, (ops, conns, sentence) in sorted(REFUSED.items()):
        problems = wires.design_wire_problems({"operators": copy.deepcopy(ops),
                                               "connections": copy.deepcopy(conns)})
        assert sentence.replace("<b>", "b") in problems, (label, problems)


def test_the_example_names_the_component_as_the_wire_wrote_it(server, tmp_path):
    """A wire written in the list above the component both its ends are in: the sentence
    names the component by its path, and the example is right for the list it stands in."""
    design = {"operators": [_comp("outer", [copy.deepcopy(TWO_OUT), _op("z")])],
              "connections": [_wire("outer/b", "outer/z")]}
    sentence = ("Cannot wire 'z' from component 'outer/b': a component is never itself a "
                "data source; name its Out op. 'outer/b' has 2 Out ops: ['out1', 'out2']. "
                "Use an explicit source, e.g. \"from\": \"outer/b/out1\".")
    assert sentence in _messages(_validate(server, design))
    assert sentence in _build(server, tmp_path, design)["message"]
    design["connections"] = [_wire("outer/b/out1", "outer/z")]
    assert _validate(server, design)["valid"] is True
    assert _build(server, tmp_path, design)["status"] == "SUCCESS"


def test_a_wire_with_a_fault_at_its_source_is_still_judged_at_its_target(server, tmp_path):
    """Both faults in one answer: the source is not an Out op, and the target has no input."""
    design = {"operators": [copy.deepcopy(ONE_OUT), _op("c", "TOP", "moviefilein")],
              "connections": [_wire("b/x", "c")]}
    said = _messages(_validate(server, design))
    answer = _build(server, tmp_path, design)
    for start in ("Connection 'b/x' -> 'c' takes its source from inside component 'b'",
                  "Connection 'b/x' -> 'c' is wire 1 into it"):
        assert [m for m in said if m.startswith(start)], (start, said)
        assert start in answer["message"], (start, answer["message"])


def test_one_wire_written_twice_is_one_sentence(server, tmp_path):
    design = {"operators": [copy.deepcopy(NO_OUT), _op("z")],
              "connections": [_wire("b/x", "z"), {"source": "b/x", "target": "z"}]}
    said = [m for m in _messages(_validate(server, design)) if "takes its source" in m]
    assert len(said) == 1, said
    assert _build(server, tmp_path, design)["message"].count("takes its source") == 1


def test_a_component_with_nothing_inside_is_left_to_the_stage_that_knows_it(server, tmp_path):
    """A Geometry COMP with no children the design lists is not a component the design
    defines: the wire rules above say nothing of it. td_validate's component stage refuses
    the wire out of it; the build refuses it as a wire between two families (ticket 216)."""
    design = {"operators": [_op("geo1", "COMP", "geo"), _op("cam1", "COMP", "cam"),
                            _op("r", "TOP", "render",
                                parameters={"geometry": "geo1", "camera": "cam1"})],
              "connections": [_wire("geo1", "r")]}
    verdict = _validate(server, design)
    assert verdict["valid"] is False
    assert any("has no inner out operator" in m for m in _messages(verdict)), _messages(verdict)
    assert any(m.startswith("Cannot connect COMP to TOP: ") for m in _messages(verdict))
    assert "Cannot connect COMP to TOP: " in _build(server, tmp_path, design)["message"]


# ---------------------------------------------------------------------------
# 2. The first wire into a conversion operator
# ---------------------------------------------------------------------------

# the conversion operator, the family it converts from, an operator of that family
CONVERSIONS = [
    ("CHOP", "sopto", "sop", ("SOP", "sphere")),
    ("CHOP", "topto", "top", ("TOP", "noise")),
    ("CHOP", "datto", "dat", ("DAT", "table")),
    ("TOP", "chopto", "chop", ("CHOP", "noise")),
    ("SOP", "chopto", "chop", ("CHOP", "noise")),
    ("DAT", "chopto", "chop", ("CHOP", "noise")),
    ("DAT", "sopto", "sop", ("SOP", "sphere")),
    ("POP", "chopto", "chop", ("CHOP", "noise")),       # these nine since ticket 286
    ("POP", "sopto", "sop", ("SOP", "sphere")),
    ("POP", "topto", "input0top", ("TOP", "noise")),
    ("POP", "datto", "pointsdat", ("DAT", "table")),
    ("SOP", "datto", "pointsdat", ("DAT", "table")),
    ("CHOP", "popto", "pop", ("POP", "sphere")),
    ("SOP", "popto", "pop", ("POP", "sphere")),
    ("TOP", "popto", "pop", ("POP", "sphere")),
    ("DAT", "popto", "pop", ("POP", "sphere")),
]


@pytest.mark.parametrize("family,kind,parameter,source", CONVERSIONS,
                         ids=[f"{k} {f}" for f, k, _, _ in CONVERSIONS])
def test_the_first_wire_into_a_conversion_operator_is_valid(server, tmp_path, family, kind,
                                                            parameter, source):
    design = {"operators": [_op("src", *source), _op("conv", family, kind)],
              "connections": [_wire("src", "conv")]}
    verdict = _validate(server, design)
    assert verdict["valid"] is True, _messages(verdict)
    answer = _build(server, tmp_path, design)
    assert answer["status"] == "SUCCESS", answer
    parm = next((tmp_path / "toe").rglob("conv.parm")).read_text(encoding="utf-8")
    assert any(line.split()[:1] == [parameter] and "src" in line
               for line in parm.splitlines()), parm


def test_the_spellings_of_a_conversion_operator_are_one_operator(server):
    for conv in ({"name": "conv", "type": "soptoCHOP"}, {"name": "conv", "type": "CHOP:sopto"},
                 {"name": "conv", "type": "sopto", "family": "CHOP"}):
        design = {"operators": [_op("src", "SOP", "sphere"), conv],
                  "connections": [_wire("src", "conv")]}
        assert _validate(server, design)["valid"] is True, conv


def test_a_wire_of_another_family_into_a_conversion_operator_stays_refused(server):
    """A SOP to CHOP reads a SOP. A TOP wired into it is still a wire between two families."""
    design = {"operators": [_op("src", "TOP", "noise"), _op("conv", "CHOP", "sopto")],
              "connections": [_wire("src", "conv")]}
    verdict = _validate(server, design)
    assert verdict["valid"] is False
    said, = _messages(verdict)
    assert said.startswith("Cannot connect TOP to CHOP: 'src' (TOP) feeds 'conv' (CHOP).")


def test_a_wire_between_two_families_into_any_other_operator_stays_refused(server):
    design = {"operators": [_op("src", "CHOP", "noise"), _op("lvl", "TOP", "level")],
              "connections": [_wire("src", "lvl")]}
    verdict = _validate(server, design)
    assert verdict["valid"] is False
    said, = _messages(verdict)
    assert said.startswith("Cannot connect CHOP to TOP: 'src' (CHOP) feeds 'lvl' (TOP).")


def test_the_second_wire_into_a_conversion_operator_is_refused_by_both(server, tmp_path):
    design = {"operators": [_op("s1", "SOP", "sphere"), _op("s2", "SOP", "sphere"),
                            _op("conv", "CHOP", "sopto")],
              "connections": [_wire("s1", "conv"), _wire("s2", "conv")]}
    said = _messages(_validate(server, design))
    assert len(said) == 1 and "its first wire only sets its \"sop\" parameter" in said[0], said
    answer = _build(server, tmp_path, design)
    assert answer["status"] == "ERROR" and said[0] in answer["message"], answer


# ---------------------------------------------------------------------------
# 3. The operators count of the build's answer
# ---------------------------------------------------------------------------

DEEP = {
    "operators": [_op("a"), _comp("b", [_op("x"), _comp("deep", [_op("y"), _op("z")])])],
    "containers": [{"name": "box", "children": [_op("k")], "containers": [
        {"name": "inner", "operators": [_op("m"), _op("n")]}]}],
}


def test_the_count_is_every_operator_the_design_lists(server, tmp_path):
    """a, b, x, deep, y, z, k, m, n. A ``containers`` entry is not counted itself, as
    before; the helper DATs the builder docks are not counted either."""
    for mode in ("toe", "tox"):
        answer = _build(server, tmp_path, DEEP, mode)
        assert answer["status"] == "SUCCESS", (mode, answer)
        assert answer["operators"] == 9, (mode, answer)


def test_the_count_of_a_design_two_levels_deep_is_what_it_was(server, tmp_path):
    design = {"operators": [_op("a"), _op("b")],
              "containers": [{"name": "box", "operators": [_op("k"), _op("m"), _op("n")]}]}
    for mode in ("toe", "tox"):
        assert _build(server, tmp_path, design, mode)["operators"] == 5, mode


def test_the_count_does_not_depend_on_how_the_children_are_spelled(server, tmp_path):
    kids = [_op("k"), _op("m")]
    for key in ("operators", "children"):
        design = {"operators": [_op("a")], "containers": [{"name": "box", key: kids}]}
        assert _build(server, tmp_path / key, design)["operators"] == 3, key
    design = {"operators": [_op("a")],
              "containers": [{"name": "box", "network": {"operators": kids}}]}
    assert _build(server, tmp_path / "network", design)["operators"] == 3


def test_the_count_of_a_shader_operator_leaves_its_docked_dats_out(server, tmp_path):
    design = {"operators": [{"name": "g", "type": "glsl", "family": "TOP"}, _op("out1")]}
    assert _build(server, tmp_path, design)["operators"] == 2


def test_the_simple_design_argument_counts_the_same(server, tmp_path):
    with _no_collapse():
        answer = json.loads(asyncio.run(server.call_tool("td_build_project", {
            "design": copy.deepcopy(DEEP), "project_name": "p",
            "output_dir": str(tmp_path / "simple"), "mode": "toe"}))[0].text)
    assert answer["status"] == "SUCCESS" and answer["operators"] == 9, answer


# ---------------------------------------------------------------------------
# 4. table_data in td_validate
# ---------------------------------------------------------------------------

TABLE = {"operators": [{"name": "t1", "type": "table", "family": "DAT"}]}


def test_td_validate_lists_the_table_data_argument(server):
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    assert "table_data" in tools["td_validate"].inputSchema["properties"]
    assert tools["td_validate"].inputSchema["required"] == ["network"]


def test_rows_for_a_name_no_dat_has_are_refused_by_both(server, tmp_path):
    rows = {"nosuch": [["a", "b"]]}
    verdict = _validate(server, TABLE, table_data=rows)
    assert verdict["valid"] is False
    said = _messages(verdict)
    assert len(said) == 1 and said[0].startswith(
        "\"table_data\" gives rows for 'nosuch', and the design has no operator of that name"
    ), said
    answer = _build(server, tmp_path, TABLE, table_data=rows)
    assert answer["status"] == "ERROR" and said[0] in answer["message"], answer


def test_rows_for_a_table_of_the_design_are_valid_and_built(server, tmp_path):
    rows = {"t1": [["a", "b"], ["1", "2"]]}
    assert _validate(server, TABLE, table_data=rows)["valid"] is True
    assert _build(server, tmp_path, TABLE, table_data=rows)["status"] == "SUCCESS"


def test_rows_given_twice_that_differ_are_refused_by_both(server, tmp_path):
    design = dict(TABLE, table_data={"t1": [["x"]]})
    rows = {"t1": [["a", "b"]]}
    said = _messages(_validate(server, design, table_data=rows))
    assert said == ["'t1' gets its rows twice, from the \"table_data\" argument and from "
                    "\"table_data\" in the design, and they differ. Give the rows once."]
    answer = _build(server, tmp_path, design, table_data=rows)
    assert answer["status"] == "ERROR" and answer["message"] == said[0], answer


def test_rows_given_twice_that_are_the_same_are_valid(server, tmp_path):
    design = dict(TABLE, table_data={"t1": [["a", "b"]]})
    rows = {"t1": [["a", "b"]]}
    assert _validate(server, design, table_data=rows)["valid"] is True
    assert _build(server, tmp_path, design, table_data=rows)["status"] == "SUCCESS"


def test_the_argument_does_not_change_the_design_it_is_given_with(server):
    design = copy.deepcopy(TABLE)
    asyncio.run(server.call_tool("td_validate", {
        "network": design, "table_data": {"t1": [["a"]]}}))
    assert design == TABLE


def test_td_validate_without_the_argument_answers_as_before(server):
    assert _validate(server, TABLE)["valid"] is True
    refused = _validate(server, dict(TABLE, table_data={"nosuch": [["a"]]}))
    assert refused["valid"] is False
