"""Ticket 174: when a wire sets the source of a conversion operator.

* An empty source parameter (``"sop": ""``) counted as set, so the wire beside it did
  nothing. It counts as left out, as a helper DAT's link does (ticket 160). A design that
  wants the parameter empty writes ``{"raw": ""}`` (ticket 105).
* Three conversion operators have an input of their own: CHOP to SOP and DAT to SOP (the SOP
  they change) and TOP to CHOP (a CHOP with its sample positions). What was wired in there was
  written as the source as well: a SOP as ``chop``, a CHOP as ``top``. Only a wire from the
  family the operator reads is a source, on each of them.
* td_validate notes a conversion operator with no source at all.
* The others have no input. A wire of their own family is refused (ticket 232):
  TouchDesigner drops it, and it sets no parameter.

Everything but the last tests runs without a knowledge base.
"""
import asyncio
import contextlib
import copy
import json
import logging
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "MCP" / "server_core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bootstrap  # noqa: E402
bootstrap.setup()

from core import input_limits, wires  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

# family, type in full (without a knowledge base "chopto" alone is the CHOP to TOP), its
# source parameter, the family it reads, an operator of that family
CONVERSIONS = [
    ("CHOP", "CHOP:sopto", "sop", "SOP", "box"),
    ("CHOP", "CHOP:topto", "top", "TOP", "noise"),
    ("CHOP", "CHOP:datto", "dat", "DAT", "table"),
    ("TOP", "TOP:chopto", "chop", "CHOP", "noise"),
    ("SOP", "SOP:chopto", "chop", "CHOP", "noise"),
    ("DAT", "DAT:chopto", "chop", "CHOP", "noise"),
    ("DAT", "DAT:sopto", "sop", "SOP", "box"),
    ("POP", "POP:chopto", "chop", "CHOP", "noise"),     # these nine since ticket 286
    ("POP", "POP:sopto", "sop", "SOP", "box"),
    ("POP", "POP:topto", "input0top", "TOP", "noise"),
    ("POP", "POP:datto", "pointsdat", "DAT", "table"),
    ("SOP", "SOP:datto", "pointsdat", "DAT", "table"),
    ("CHOP", "CHOP:popto", "pop", "POP", "box"),
    ("SOP", "SOP:popto", "pop", "POP", "box"),
    ("TOP", "TOP:popto", "pop", "POP", "box"),
    ("DAT", "DAT:popto", "pop", "POP", "box"),
]
EACH = pytest.mark.parametrize("family,kind,parameter,reads,source", CONVERSIONS,
                               ids=[c[1] for c in CONVERSIONS])
BOTH = pytest.mark.parametrize("mode", ["toe", "tox"])
# the three with an input of their own, an operator that input takes, and one they read
OWN_INPUT = pytest.mark.parametrize("family,kind,parameter,takes,reads,source", [
    ("SOP", "SOP:chopto", "chop", "grid", "CHOP", "noise"),
    ("CHOP", "CHOP:topto", "top", "noise", "TOP", "noise"),
    ("SOP", "SOP:datto", "pointsdat", "grid", "DAT", "table")])


@pytest.fixture(autouse=True)
def _parameter_names(monkeypatch):
    """Without a knowledge base a parameter is written under the name the design gives."""
    if not (_REPO_ROOT / "KB" / "operators.json").exists():
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, name: name)


def _op(name, family, kind, **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _comp(name, *ops, conns=()):
    return _op(name, "COMP", "base", operators=list(ops), connections=_wires(conns))


def _wires(conns):
    return [{"from": a, "to": b} for a, b in conns]


def _top(*ops, conns=()):
    return {"operators": list(ops), "connections": _wires(conns)}


def _levels(*ops, conns):
    """The operators at the top level, and again inside a component ``x``."""
    return _top(*ops, _comp("x", *copy.deepcopy(ops), conns=conns), conns=conns)


@contextlib.contextmanager
def _quiet():
    logging.disable(logging.CRITICAL)
    try:
        yield
    finally:
        logging.disable(logging.NOTSET)


def _write(folder, design, mode):
    """The folder of files the build writes (nothing is collapsed)."""
    with _quiet():
        if mode == "tox":
            b = ToxBuilder(str(folder), verbose=False)
            b._collapse_tox = lambda n: None
            b.build_tox(copy.deepcopy(design), "p")
        else:
            b = bridge.ToeBuilderBridge(folder, verbose=False)
            b._collapse = lambda n: None
            b.build_from_design(copy.deepcopy(design), "p")
    return b.project_dir / ("p" if mode == "tox" else "project1")


def _lines(root, op, parameter):
    """The parameter's lines in the operator's file, whatever the case of its name."""
    text = (root / f"{op}.parm").read_text(encoding="utf-8")
    return [ln for ln in text.splitlines() if ln.split()[:1] and ln.split()[0].lower() == parameter]


def _inputs(root, op):
    text = (root / f"{op}.n").read_text(encoding="utf-8")
    block = re.search(r"\ninputs\n\{\n(.*?)\n\}", text, re.S)
    return block[1].splitlines() if block else []


def _rules(design, notes=None):
    return wires.design_wire_problems(copy.deepcopy(design), None, input_limits.limits_for_node,
                                      notes=notes)


# ---------------------------------------------------------------------------
# An empty source parameter
# ---------------------------------------------------------------------------

EMPTY = {"no text": "", "blanks": "  ", "an object with no text": {"value": ""},
         "as td_convert writes it": {"value": "", "mode": "constant"}}


@BOTH
@EACH
def test_an_empty_source_parameter_is_left_to_the_wire(tmp_path, mode, family, kind, parameter,
                                                       reads, source):
    for i, (label, empty) in enumerate(EMPTY.items()):
        design = _levels(_op("b", reads, source),
                         _op("s", family, kind, parameters={parameter: empty}), conns=[("b", "s")])
        assert _rules(design) == []
        root = _write(tmp_path / str(i), design, mode)
        for at in ("s", "x/s"):
            assert _lines(root, at, parameter) == [f"{parameter} 49 0 op('b')"], (label, at)


@BOTH
@pytest.mark.parametrize("given", [None, {"value": None}], ids=["null", "an object with null"])
def test_null_is_no_empty_value_and_stays_refused(tmp_path, mode, given):
    """``null`` says that no value was given, on every parameter (ticket 207)."""
    design = _levels(_op("b", "SOP", "box"), _op("s", "CHOP", "CHOP:sopto", parameters={"sop": given}),
                     conns=[("b", "s")])
    with pytest.raises(ValueError, match="'s': parameter 'sop' is .*null|'sop' is {'value': None}"):
        _write(tmp_path, design, mode)


@BOTH
def test_an_empty_source_parameter_in_capitals_is_written_once(tmp_path, mode):
    design = _levels(_op("b", "SOP", "box"), _op("s", "CHOP", "sopto", parameters={"SOP": ""}),
                     conns=[("b", "s")])
    root = _write(tmp_path, design, mode)
    assert _lines(root, "s", "sop") == _lines(root, "x/s", "sop") == ["sop 49 0 op('b')"]


@BOTH
def test_of_two_spellings_the_last_one_counts(tmp_path, mode):
    """As for every parameter the builder looks for itself (ticket 156)."""
    for i, (given, line) in enumerate((({"SOP": "b", "sop": ""}, ["sop 49 0 op('b')"]),
                                       ({"SOP": "", "sop": "b"}, ["sop 0 b"]))):
        design = _top(_op("b", "SOP", "box"), _op("s", "CHOP", "sopto", parameters=given),
                      conns=[("b", "s")])
        assert _lines(_write(tmp_path / str(i), design, mode), "s", "sop")[-1:] == line


@BOTH
@EACH
def test_raw_keeps_the_source_parameter_empty(tmp_path, mode, family, kind, parameter, reads,
                                              source):
    design = _levels(_op("b", reads, source),
                     _op("s", family, kind, parameters={parameter: {"raw": ""}}),
                     conns=[("b", "s")])
    notes = []
    assert _rules(design, notes) == [] and notes == []      # the design says what it wants
    root = _write(tmp_path, design, mode)
    for at in ("s", "x/s"):
        assert _lines(root, at, parameter) == [f'{parameter} 0 ""'], at


@BOTH
def test_an_empty_source_parameter_with_no_wire_stays_as_written(tmp_path, mode):
    design = _top(_op("s", "CHOP", "sopto", parameters={"sop": ""}))
    assert _lines(_write(tmp_path, design, mode), "s", "sop") == ['sop 0 ""']


@BOTH
def test_a_parameter_that_names_an_operator_is_kept(tmp_path, mode):
    for i, (name, value, line) in enumerate((
            ("sop", "b", "sop 0 b"), ("SOP", "b", "sop 0 b"),
            ("sop", "op('b')", "sop 49 0 op('b')"),
            ("sop", {"expr": "op('b').path"}, "sop 49 0 op('b').path"),
            ("sop", {"value": "", "expr": "op('b').path"}, "sop 49 \"\" op('b').path"),
            ("sop", {"value": "", "expression": "op('b').path"}, "sop 49 \"\" op('b').path"))):
        design = _top(_op("b", "SOP", "box"), _op("s", "CHOP", "sopto", parameters={name: value}),
                      conns=[("b", "s")])
        # without a knowledge base a name keeps the case the design gives it
        assert [ln.replace("SOP ", "sop ", 1) for ln in
                _lines(_write(tmp_path / str(i), design, mode), "s", "sop")] == [line], (name, value)


# ---------------------------------------------------------------------------
# A wire from another family than the source parameter reads
# ---------------------------------------------------------------------------

def _shape(name, family, kind):
    return _comp(name, _op("g", family, kind), _op("out1", family, "out"), conns=[("g", "out1")])


@BOTH
@OWN_INPUT
@pytest.mark.parametrize("wire,row", [("g", "g"), ("shape", "shape/out1"),
                                      ("shape/out1", "shape/out1")])
def test_what_is_wired_into_its_own_input_is_no_source(tmp_path, mode, family, kind, parameter,
                                                       takes, reads, source, wire, row):
    ops = [_op("g", family, takes), _shape("shape", family, takes), _op("s", family, kind)]
    root = _write(tmp_path, _levels(*ops, conns=[(wire, "s")]), mode)
    for at in ("s", "x/s"):
        assert _lines(root, at, parameter) == [], at
        assert _inputs(root, at) == [f"0\t{row}"], at


@BOTH
@OWN_INPUT
def test_a_source_parameter_stays_when_the_wire_is_no_source(tmp_path, mode, family, kind,
                                                             parameter, takes, reads, source):
    """A wire into the operator's own input names nothing the parameter could read: an empty
    one stays empty, and one that is set keeps its operator."""
    for i, (given, line) in enumerate((("", '""'), ("n", "n"))):
        design = _top(_op("g", family, takes), _op("n", reads, source),
                      _op("s", family, kind, parameters={parameter: given}), conns=[("g", "s")])
        root = _write(tmp_path / str(i), design, mode)
        assert _lines(root, "s", parameter) == [f"{parameter} 0 {line}"]
        assert _inputs(root, "s") == ["0\tg"]


# ---------------------------------------------------------------------------
# An operator with no input at all (ticket 232)
# ---------------------------------------------------------------------------

# All but three have none: TouchDesigner 2025.33550 drops a wire of their own family.
WITH_NO_INPUT = [c for c in CONVERSIONS if c[1] not in ("SOP:chopto", "CHOP:topto", "SOP:datto")]
NO_INPUT = pytest.mark.parametrize("family,kind,parameter,reads,source", WITH_NO_INPUT,
                                   ids=[c[1] for c in WITH_NO_INPUT])


def _refused(folder, design, mode):
    """The one sentence both tools refuse the design in; the build wrote no operator."""
    said, = _rules(design)
    with pytest.raises(ValueError) as stopped:
        _write(folder, design, mode)
    assert said in str(stopped.value)
    assert not list(folder.rglob("*.n"))
    return said


@BOTH
@NO_INPUT
def test_a_wire_of_its_own_family_is_refused(tmp_path, mode, family, kind, parameter, reads,
                                             source):
    g, shape = _op("g", family, "null"), _shape("shape", family, "null")
    s = _op("s", family, kind)
    cases = []
    for wire in ("g", "shape", "shape/out1"):
        cases += [("s", wire, _top(g, shape, s, conns=[(wire, "s")])),
                  ("x/s", wire, _top(_comp("x", g, shape, s, conns=[(wire, "s")]))),
                  ("s", wire, _top(g, shape, dict(s, inputs=[wire])))]
    for i, (at, wire, design) in enumerate(cases):
        said = _refused(tmp_path / str(i), design, mode)
        assert f"Connection '{wire}' -> 's'" in said, wire
        assert f"of '{at}'" in said and "takes no inputs" in said, at
        assert "an input it does not have" in said
        assert f'a {family} sets nothing here' in said and f'"{parameter}"' in said
        assert f"reads a {reads}" in said


@BOTH
@NO_INPUT
def test_a_parameter_beside_it_does_not_let_it_pass(tmp_path, mode, family, kind, parameter,
                                                    reads, source):
    """Whatever the source parameter says, there is no input for the wire. That it names the
    wire's own operator is no help either: it cannot read that family."""
    for i, given in enumerate(("", "r", "g", {"raw": ""})):
        design = _top(_op("g", family, "null"), _op("r", reads, source),
                      _op("s", family, kind, parameters={parameter: given}), conns=[("g", "s")])
        assert "an input it does not have" in _refused(tmp_path / str(i), design, mode), given


@BOTH
@NO_INPUT
def test_beside_the_source_wire_it_alone_is_named(tmp_path, mode, family, kind, parameter,
                                                  reads, source):
    ops = _op("g", family, "null"), _op("r", reads, source), _op("s", family, kind)
    for i, order in enumerate((("g", "r"), ("r", "g"))):
        said = _refused(tmp_path / str(i), _top(*ops, conns=[(w, "s") for w in order]), mode)
        assert "Connection 'g' -> 's'" in said and "'r'" not in said, order
    numbered = _top(*ops)
    numbered["connections"] = [{"from": "g", "to": "s", "to_input": 1}, {"from": "r", "to": "s"}]
    assert "asks for input 1" in _refused(tmp_path / "n", numbered, mode)
    twice = _top(*ops, _op("h", family, "null"), conns=[("g", "s"), ("h", "s"), ("r", "s")])
    assert "(1 more wire(s)" in _refused(tmp_path / "t", twice, mode)


@BOTH
@NO_INPUT
def test_its_source_wire_and_what_is_not_known_stay_valid(tmp_path, mode, family, kind,
                                                          parameter, reads, source):
    ops = _op("r", reads, source), _op("s", family, kind)
    root = _write(tmp_path, _top(*ops, conns=[("r", "s")]), mode)
    assert _lines(root, "s", parameter) == [f"{parameter} 49 0 op('r')"]
    loaded = _op("f", "COMP", "base", external_tox="f.tox")
    assert _rules(_top(loaded, ops[1], conns=[("f", "s")])) == []


@BOTH
def test_a_palette_component_and_a_docked_dat_are_judged_too(tmp_path, monkeypatch, mode):
    """The family of a palette component is its Out op's; a GLSL TOP brings its info DAT."""
    monkeypatch.setattr(bridge, "_load_palette_components", lambda: {"components": {"wave": {
        "source": "project", "tox_path": "tox/a.tox", "wrapper": False,
        "inner_type": "COMP:base", "inputs": [],
        "outputs": [{"index": 0, "out_op": "out1", "family": "CHOP"}]}}})
    palette = {"name": "f", "palette": "wave"}, _op("s", "CHOP", "CHOP:sopto")
    docked = _op("g", "TOP", "glsl"), _op("s", "DAT", "DAT:chopto")
    for i, (ops, wire) in enumerate(((palette, "f"), (palette, "f/out1"), (docked, "g_info"))):
        for j, design in enumerate((_top(*ops, conns=[(wire, "s")]),
                                    _top(_comp("x", *ops, conns=[(wire, "s")])))):
            folder = tmp_path / f"{i}{j}"
            with pytest.raises(ValueError, match="an input it does not have"):
                _write(folder, design, mode)
            assert not list(folder.rglob("*.n"))


def test_an_operator_of_the_parent_form_is_refused_too(tmp_path):
    design = _top(_op("a", "COMP", "base"), _op("g", "CHOP", "noise", parent="a"),
                  _op("s", "CHOP", "CHOP:sopto", parent="a"), conns=[("a/g", "a/s")])
    said, = wires.design_wire_problems(copy.deepcopy(design), None, input_limits.limits_for_node,
                                       as_tox=True)
    assert "an input it does not have" in said
    with pytest.raises(ValueError, match="an input it does not have"):
        _write(tmp_path, design, "tox")


@BOTH
@pytest.mark.parametrize("wire,source", [("n", "n"), ("wave", "wave/out1"),
                                         ("wave/out1", "wave/out1")])
def test_a_chop_wired_into_a_chop_to_sop_is_its_source(tmp_path, mode, wire, source):
    ops = [_op("n", "CHOP", "noise"), _shape("wave", "CHOP", "noise"),
           _op("s", "SOP", "SOP:chopto")]
    root = _write(tmp_path, _levels(*ops, conns=[(wire, "s")]), mode)
    for at in ("s", "x/s"):
        assert _lines(root, at, "chop") == [f"chop 49 0 op('{source}')"], at


@BOTH
def test_the_family_of_a_palette_component_is_its_out_ops(tmp_path, monkeypatch, mode):
    def registered(family):
        return {"source": "project", "tox_path": "tox/a.tox", "wrapper": False,
                "inner_type": "COMP:base", "inputs": [],
                "outputs": [{"index": 0, "out_op": "out1", "family": family}]}
    monkeypatch.setattr(bridge, "_load_palette_components", lambda: {
        "components": {"solid": registered("SOP"), "wave": registered("CHOP")}})
    for key, lines in (("solid", []), ("wave", ["chop 49 0 op('f/out1')"])):
        design = _levels({"name": "f", "palette": key}, _op("s", "SOP", "SOP:chopto"),
                         conns=[("f", "s")])
        root = _write(tmp_path / key, design, mode)
        assert _lines(root, "s", "chop") == _lines(root, "x/s", "chop") == lines, key


@BOTH
def test_a_source_above_the_operator_still_sets_the_parameter(tmp_path, mode):
    """What is above is not looked up: its family is not known, and the wire counts."""
    design = _top(_op("n", "CHOP", "noise"),
                  _comp("x", _op("s", "SOP", "SOP:chopto"), conns=[("../n", "s")]))
    assert _lines(_write(tmp_path, design, mode), "x/s", "chop") == ["chop 49 0 op('../n')"]


def test_a_sop_of_the_parent_form_is_an_input_too(tmp_path):
    design = _top(_op("a", "COMP", "base"), _op("g", "SOP", "grid", parent="a"),
                  _op("s", "SOP", "SOP:chopto", parent="a"), conns=[("g", "s")])
    root = _write(tmp_path, design, "tox")
    assert _lines(root, "a/s", "chop") == [] and _inputs(root, "a/s") == ["0\tg"]


@pytest.mark.parametrize("order", [1, -1], ids=["a first", "b first"])
@pytest.mark.parametrize("family,lines", [("SOP", []), ("CHOP", ["chop 49 0 op('{}')"])])
def test_a_source_of_the_parent_form_is_looked_up_in_its_parent(tmp_path, family, lines, order):
    """``a/out1``, and an operator whose name another parent uses too: the family is the
    one of the operator the wire comes from."""
    other = "CHOP" if family == "SOP" else "SOP"
    ops = [_op("out1", family, "out", parent="a"), _op("out1", other, "out", parent="b")][::order]
    comps = _op("a", "COMP", "base"), _op("b", "COMP", "base")
    for at, wire, source, node in (
            ("s", "a/out1", "a/out1", _op("s", "SOP", "SOP:chopto")),
            ("a/s", "a/out1", "out1", _op("s", "SOP", "SOP:chopto", parent="a"))):
        target = "s" if at == "s" else "a/s"
        design = _top(*comps, *ops, node, conns=[(wire, target)])
        root = _write(tmp_path / at.replace("/", "_"), design, "tox")
        assert _lines(root, at, "chop") == [ln.format(source) for ln in lines], at
        assert _inputs(root, at) == [f"0\t{source}"], at
        notes = []
        assert wires.design_wire_problems(design, None, input_limits.limits_for_node,
                                          notes=notes, as_tox=True) == []
        # td_validate gives no note at all about an operator that names a parent
        assert len(notes) == (family == "SOP" and at == "s"), at
        node["parameters"] = {"chop": source}   # the wire's own source, and no other one
        assert wires.design_wire_problems(design, None, input_limits.limits_for_node,
                                          as_tox=True) == [], at


# ---------------------------------------------------------------------------
# The note about an operator with no source
# ---------------------------------------------------------------------------

@EACH
def test_an_operator_with_no_source_is_noted(family, kind, parameter, reads, source):
    s, b = _op("s", family, kind), _op("b", reads, source)
    empty = dict(s, parameters={parameter: ""})
    for op in (s, empty):
        notes = []
        assert _rules(_levels(b, op, conns=[]), notes) == []
        assert len(notes) == 2 and all(f'"{parameter}"' in n and reads in n for n in notes), notes
        assert "'s'" in notes[0] and "'x/s'" in notes[1]
    for design in (_levels(b, s, conns=[("b", "s")]), _levels(b, empty, conns=[("b", "s")]),
                   _levels(b, dict(s, parameters={parameter: "b"}), conns=[]),
                   _levels(b, dict(s, parameters={parameter.upper(): "b"}), conns=[]),
                   _levels(b, dict(s, expressions={parameter: "op('b')"}), conns=[])):
        notes = []
        assert _rules(design, notes) == []
        # a DAT to SOP with points alone has another hint (ticket 286)
        assert [n for n in notes if "no source" in n or kind != "SOP:datto"] == []


@OWN_INPUT
def test_an_operator_with_only_its_own_input_wired_has_no_source(family, kind, parameter, takes,
                                                                 reads, source):
    g, shape = _op("g", family, takes), _shape("shape", family, takes)
    s = _op("s", family, kind)
    for wire in ("g", "shape", "shape/out1"):
        notes = []
        assert _rules(_top(g, shape, s, conns=[(wire, "s")]), notes) == []
        note, = notes
        assert f'"{parameter}"' in note and f"'{wire}' -> 's'" in note, wire


@OWN_INPUT
@pytest.mark.parametrize("node", [{"name": "f", "palette": "any"},
                                  {"name": "f", "type": "base", "family": "COMP",
                                   "external_tox": "f.tox"}], ids=["palette", "external_tox"])
def test_nothing_is_said_of_a_component_whose_out_ops_are_not_known(node, family, kind,
                                                                     parameter, takes, reads,
                                                                     source):
    """Neither that its wire is no source, nor that it is a second one beside the
    parameter: it may be the operator's own input."""
    for given in ({}, {"parameters": {parameter: "n"}}):
        notes = []
        design = _top(node, _op("n", reads, source), _op("s", family, kind, **given),
                      conns=[("f", "s")])
        assert _rules(design, notes) == [] and notes == [], given


# ---------------------------------------------------------------------------
# Both tools
# ---------------------------------------------------------------------------

@pytest.mark.requires_kb
@EACH
def test_td_validate_says_it_as_a_warning(server, family, kind, parameter, reads, source):
    def answer(design):
        got = json.loads(asyncio.run(server.call_tool("td_validate", {"network": design}))[0].text)
        assert got["valid"] is True, got.get("errors")
        return [w["message"] for w in got.get("warnings", []) if "no source" in w["message"]]
    b = _op("b", reads, source)
    said, = answer(_top(b, _op("s", family, kind)))
    assert "'s'" in said and f'"{parameter}"' in said
    assert answer(_top(b, _op("s", family, kind, parameters={parameter: ""}),
                       conns=[("b", "s")])) == []


@pytest.mark.requires_kb
@NO_INPUT
def test_td_validate_refuses_a_wire_with_no_input(server, family, kind, parameter, reads, source):
    g, s = _op("g", family, "null"), _op("s", family, kind)
    for design in (_top(g, s, conns=[("g", "s")]), _top(_comp("x", g, s, conns=[("g", "s")]))):
        got = json.loads(asyncio.run(server.call_tool("td_validate", {"network": design}))[0].text)
        assert got["valid"] is False
        assert [e["message"] for e in got["errors"]] == _rules(design)
