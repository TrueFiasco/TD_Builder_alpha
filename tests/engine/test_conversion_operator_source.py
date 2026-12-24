"""Ticket 168: a wire into a conversion operator names its source by the path the operator
sees, and never beside a source parameter that names another operator.

A conversion operator (``sopto`` CHOP, ``chopto`` TOP, ...) has no input for a wire from
the family it reads: the build turns its first wire into its source parameter. It kept
only the last part of the source's path, so a wire from a component's Out op
(``shape/out1``) pointed the operator at ``out1`` beside it: another operator, or none.

The rules are in ``core/wires.py`` (``seen_from``, ``source_named``, ``two_sources``), and
td_validate and both builders ask there. The first half needs no knowledge base; the
second goes through the two tools and is KB-gated.
"""
import asyncio
import contextlib
import copy
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "MCP" / "server_core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bootstrap  # noqa: E402
bootstrap.setup()

from core import design as design_reader  # noqa: E402
from core import input_limits, wires  # noqa: E402

# the conversion operator, its source parameter, the family it reads, an operator of it
CONVERSIONS = [
    ("CHOP", "sopto", "sop", ("SOP", "box")),
    ("CHOP", "topto", "top", ("TOP", "noise")),
    ("CHOP", "datto", "dat", ("DAT", "table")),
    ("TOP", "chopto", "chop", ("CHOP", "noise")),
    ("SOP", "chopto", "chop", ("CHOP", "noise")),
    ("DAT", "chopto", "chop", ("CHOP", "noise")),
    ("DAT", "sopto", "sop", ("SOP", "box")),
    ("POP", "chopto", "chop", ("CHOP", "noise")),       # these nine since ticket 286
    ("POP", "sopto", "sop", ("SOP", "box")),
    ("POP", "topto", "input0top", ("TOP", "noise")),
    ("POP", "datto", "pointsdat", ("DAT", "table")),
    ("SOP", "datto", "pointsdat", ("DAT", "table")),
    ("CHOP", "popto", "pop", ("POP", "box")),
    ("SOP", "popto", "pop", ("POP", "box")),
    ("TOP", "popto", "pop", ("POP", "box")),
    ("DAT", "popto", "pop", ("POP", "box")),
]
EACH = pytest.mark.parametrize("family,kind,parameter,source", CONVERSIONS,
                               ids=[f"{k} {f}" for f, k, _, _ in CONVERSIONS])
DEPTHS = pytest.mark.parametrize("deep", [False, True], ids=["top level", "one level down"])


def _op(name, family, kind, **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _comp(name, *ops, wires=()):
    return _op(name, "COMP", "base", operators=list(ops), connections=list(wires))


def _wire(src, dst):
    return {"from": src, "to": dst}


def _shape(family="SOP", kind="box", outs=("out1",), name="shape"):
    """A component with one source inside it, wired to each of its Out ops."""
    return _comp(name, _op("gen", family, kind), *[_op(o, family, "out") for o in outs],
                 wires=[_wire("gen", o) for o in outs])


def _at(deep, *ops, wires=()):
    """The operators at the top level, or inside a component ``x``."""
    if deep:
        return {"operators": [_comp("x", *ops, wires=wires)]}
    return {"operators": list(ops), "connections": list(wires)}


# ---------------------------------------------------------------------------
# The shared rules, with no knowledge base
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("source,scope,seen", [
    ("b", "", "b"),
    ("shape/out1", "", "shape/out1"),
    ("x/b", "x", "b"),
    ("x/shape/out1", "x", "shape/out1"),
    ("x/x/out1", "x", "x/out1"),                     # a component named like its parent
    ("y/x/b/out1", "y/x", "b/out1"),
    ("../b", "x", "../b"),
])
def test_the_source_as_the_operator_sees_it(source, scope, seen):
    assert wires.seen_from(source, scope) == seen


@pytest.mark.parametrize("value,named", [
    ("b", "b"), (" ./b ", "./b"), ("/project1/b", "/project1/b"), ("shape/out1", "shape/out1"),
    ("op('b')", "b"), ('op( "../x/b" )', "../x/b"), ({"expr": "op('b')"}, "b"),
    ({"expr": "op('b').path"}, "b"), ({"value": "b", "mode": "constant"}, "b"),
    ({"raw": "b"}, "b"),                             # written as it is: still a name
    ("", ""), ("  ", ""), (None, ""), ({"value": ""}, ""),
    # only TouchDesigner can say what these name
    ({"expr": "parent().par.Source"}, None), ("op('b' + str(me.digits))", None),
    ("op('b').parent()", None), ({"raw": "op('b')"}, None), ("b*", None), ("b b2", None), (3, None),
    ({"value": {"a": 1}}, None),                     # no value: the build says so itself
])
def test_the_operator_a_source_parameter_names(value, named):
    assert wires.source_named(value) == named


def _limits(node, scope=None):
    return input_limits.limits_for_node(node, scope)


def _problems(design):
    return wires.design_wire_problems(design, None, _limits)


def _two(value, src="b", deep=False, **more):
    ops = [_op("b", "SOP", "box"), _op("b2", "SOP", "box"),
           _shape(outs=("out1",)), _shape(outs=("out1", "out2"), name="many"),
           _op("s", "CHOP", "sopto", parameters={"sop": value}, **more)]
    return _at(deep, *ops, wires=[_wire(src, "s")])


SAID = ("Connection '{src}' -> 's' and the \"sop\" parameter of '{at}' (soptoCHOP) name two "
        "operators, '{source}' and '{value}'. It reads only the one its parameter names, so the "
        "wire would do nothing. Remove the wire, or leave \"sop\" out and the wire sets it.")


@DEPTHS
@pytest.mark.parametrize("value,src,shown", [
    ("b2", "b", "b2"), ("op('b2')", "b", "b2"), ({"expr": "op('b2')"}, "b", "b2"),
    ({"raw": "b2"}, "b", "b2"),
    ("/project1/b2", "b", "/project1/b2"), ("b", "shape", "b"), ("shape/gen", "shape", "shape/gen"),
    ("out1", "shape/out1", "out1"), ("many/out1", "many/out2", "many/out1"),
    ("../b", "b", "../b"),
])
def test_a_wire_beside_a_parameter_that_names_another_operator_is_refused(deep, value, src, shown):
    if value == "../b" and not deep:
        return      # above the design: a .tox may sit in anything
    assert _problems(_two(value, src, deep)) == [
        SAID.format(src=src, at="x/s" if deep else "s", value=shown,
                    # the Out op the build takes, where the wire names none (ticket 238)
                    source="shape/out1" if src == "shape" else src)]


@DEPTHS
@pytest.mark.parametrize("value,src", [
    ("b", "b"), ("./b", "b"), ("op('b')", "b"), ("b", "/b"), ("b", "b/out1"),
    ("shape/out1", "shape"), ("shape/out1", "shape/out1"), ("shape", "shape"),
    ("shape", "shape/out1"), ("many/out2", "many/out2"), ("", "b"), (None, "b"),
    ({"expr": "parent().par.Source"}, "b"),
])
def test_a_wire_beside_a_parameter_that_names_its_source_fits(deep, value, src):
    assert _problems(_two(value, src, deep)) == []


def test_an_absolute_path_is_read_from_the_top_of_the_design():
    assert _problems(_two("/project1/b")) == []
    assert _problems(_two("/project1/x/b", deep=True)) == []
    assert len(_problems(_two("/project1/b", deep=True))) == 1      # it is x/b


def test_the_parameter_counts_however_it_is_spelled():
    for more in ({"parameters": {"SOP": "b2"}}, {"parameters": {}, "params": {"sop": "b2"}},
                 {"parameters": {}, "expressions": {"sop": "op('b2')"}}):
        design = _two("b")
        design["operators"][-1].update(more)
        assert len(_problems(design)) == 1, more
    listed = _two("b")
    listed["operators"][-1]["parameters"] = {}
    listed["expressions"] = [{"op": "s", "param": "sop", "expr": "op('b2')"}]
    assert len(_problems(listed)) == 1
    own = _two("b2")
    own["connections"], own["operators"][-1]["inputs"] = [], ["b"]
    assert len(_problems(own)) == 1


def test_an_absolute_path_the_design_does_not_hold_is_judged_by_its_end():
    """A .tox is loaded where its user puts it: ``/project1/fx/b`` may be ``b``, and
    ``/project1/fx/b2`` can not."""
    assert _problems(_two("/project1/fx/b")) == []
    assert _problems(_two("/project1/fx/shape", "shape/out1")) == []
    assert len(_problems(_two("/project1/fx/b2"))) == 1


@pytest.mark.parametrize("value,count", [("b", 0), ("../x/b", 0), ("b2", 1), ("../b", 1)])
def test_operators_that_name_their_parent(value, count):
    """The flat form: ``b`` and ``s`` sit in ``x``, their wire beside them."""
    design = {"operators": [_op("x", "COMP", "base"), _op("b", "SOP", "box", parent="/p/x"),
                            _op("b2", "SOP", "box", parent="x"),
                            _op("s", "CHOP", "sopto", parent="x", parameters={"sop": value})],
              "connections": [_wire("b", "s")]}
    assert len(_problems(design_reader.read(design).network)) == count


def test_a_sop_wired_into_a_chop_to_sop_is_its_input_and_no_source():
    """CHOP to SOP is the one conversion operator with an input: the SOP it changes."""
    ops = [_op("g", "SOP", "grid"), _shape(), _shape("CHOP", "noise", name="wave"),
           _op("n", "CHOP", "noise"), _op("n2", "CHOP", "noise"),
           # in full: without the knowledge base "chopto" alone is the CHOP to TOP
           _op("s", "SOP", "SOP:chopto", parameters={"chop": "n"})]
    for src, count in (("g", 0), ("shape", 0), ("n", 0), ("n2", 1), ("wave", 1), ("wave/out1", 1)):
        got = _problems({"operators": ops, "connections": [_wire(src, "s")]})
        assert len(got) == count, (src, got)


def test_two_wires_are_still_told_as_two_wires():
    design = _two("b")
    design["connections"].append(_wire("b2", "s"))
    said, = _problems(design)
    assert "its first wire only sets its \"sop\" parameter" in said


# ---------------------------------------------------------------------------
# Both tools
# ---------------------------------------------------------------------------

def _validate(server, design):
    return json.loads(asyncio.run(server.call_tool(
        "td_validate", {"network": copy.deepcopy(design)}))[0].text)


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


def _build(server, folder, design, mode="toe", name="p"):
    with _no_collapse():
        return json.loads(asyncio.run(server.call_tool("td_build_project", {
            "network_design": copy.deepcopy(design), "project_name": name,
            "output_dir": str(folder), "mode": mode}))[0].text)


def _messages(verdict):
    return [e["message"] for e in verdict.get("errors", [])]


def _parm(folder, op, parameter):
    text = next(Path(folder).rglob(f"{op}.parm")).read_text(encoding="utf-8")
    return [line for line in text.splitlines() if line.split()[:1] == [parameter]]


@pytest.mark.requires_kb
@DEPTHS
@EACH
def test_a_wire_from_a_component_names_its_out_op(server, tmp_path, family, kind, parameter,
                                                  source, deep):
    for i, src in enumerate(("shape", "shape/out1")):
        design = _at(deep, _shape(*source), _op("s", family, kind), wires=[_wire(src, "s")])
        verdict = _validate(server, design)
        assert verdict["valid"] is True, (src, _messages(verdict))
        for mode in ("toe", "tox"):
            answer = _build(server, tmp_path / f"{mode}{i}", design, mode)
            assert answer["status"] == "SUCCESS", (src, mode, answer)
            assert _parm(tmp_path / f"{mode}{i}", "s", parameter) == [
                f"{parameter} 49 0 op('shape/out1')"], (src, mode)


@pytest.mark.requires_kb
def test_the_path_keeps_its_letters_and_the_out_op_the_wire_names(server, tmp_path):
    design = _at(True, _shape(outs=("out1", "Out_B"), name="Shape_A"), _op("s", "CHOP", "sopto"),
                 wires=[_wire("Shape_A/Out_B", "s")])
    assert _validate(server, design)["valid"] is True
    assert _build(server, tmp_path, design)["status"] == "SUCCESS"
    assert _parm(tmp_path, "s", "sop") == ["sop 49 0 op('Shape_A/Out_B')"]


@pytest.mark.requires_kb
def test_a_tox_named_like_a_component_in_it(server, tmp_path):
    design = _at(False, _shape(), _op("s", "CHOP", "sopto"), wires=[_wire("shape", "s")])
    assert _build(server, tmp_path, design, "tox", "shape")["status"] == "SUCCESS"
    assert _parm(tmp_path, "s", "sop") == ["sop 49 0 op('shape/out1')"]


@pytest.mark.requires_kb
def test_a_source_above_the_operator_keeps_its_way_up(server, tmp_path):
    design = {"operators": [_op("b", "SOP", "box"), _comp("x", _op("s", "CHOP", "sopto"),
                                                          wires=[_wire("../b", "s")])]}
    assert _validate(server, design)["valid"] is True
    assert _build(server, tmp_path, design)["status"] == "SUCCESS"
    assert _parm(tmp_path, "s", "sop") == ["sop 49 0 op('../b')"]


@pytest.mark.requires_kb
def test_operators_that_name_their_parent_are_built_by_the_same_path(server, tmp_path):
    design = {"operators": [_op("x", "COMP", "base"), dict(_shape(), parent="x"),
                            _op("b", "SOP", "box", parent="x"),
                            _op("s", "CHOP", "sopto", parent="x"),
                            _op("s2", "CHOP", "sopto", parent="x")],
              "connections": [_wire("shape", "s"), _wire("b", "s2")]}
    assert _build(server, tmp_path, design, "tox")["status"] == "SUCCESS"
    assert _parm(tmp_path, "s", "sop") == ["sop 49 0 op('shape/out1')"]
    assert _parm(tmp_path, "s2", "sop") == ["sop 49 0 op('b')"]


@pytest.mark.requires_kb
def test_a_component_of_another_family_stays_refused(server):
    design = _at(False, _shape("TOP", "noise"), _op("s", "CHOP", "sopto"),
                 wires=[_wire("shape", "s")])
    said, = _messages(_validate(server, design))
    assert "Cannot connect TOP to CHOP" in said


@pytest.mark.requires_kb
@DEPTHS
def test_both_tools_refuse_two_sources_in_one_sentence(server, tmp_path, deep):
    design = _two("b2", deep=deep)
    said = SAID.format(src="b", source="b", at="x/s" if deep else "s", value="b2")
    assert said in _messages(_validate(server, design))
    for mode in ("toe", "tox"):
        answer = _build(server, tmp_path / mode, design, mode)
        assert answer["status"] == "ERROR" and said in answer["message"], answer


@pytest.mark.requires_kb
@pytest.mark.parametrize("value,line", [("b", "sop 0 b"), ("op('b')", "sop 49 0 op('b')")])
def test_the_same_source_twice_is_built_as_the_parameter_says(server, tmp_path, value, line):
    design = _two(value)
    verdict = _validate(server, design)
    assert verdict["valid"] is True, _messages(verdict)
    assert _build(server, tmp_path, design)["status"] == "SUCCESS"
    assert _parm(tmp_path, "s", "sop") == [line]
