"""Ticket 286: every operator made for two families takes its source from a wire.

Seven of them did (SOP to CHOP, CHOP to TOP ...). The other nine have the same shape, a
parameter that names the source and no input for it, and the wire was refused: CHOP, SOP, TOP
and DAT to POP, DAT to SOP, and POP to CHOP, SOP, TOP and DAT. All sixteen stand in the one
table both tools read (``input_limits.conversion_params``), so the tests of tickets 168, 174
and 232 hold the nine too. Here is what is new with them:

* The source parameter is no longer called by the family it reads: ``pointsdat``,
  ``input0top``. The family comes from the operator's own name (``source_family``).
* Three of them read several sources (``primsdat`` beside ``pointsdat``). A wire from one the
  design names in another of these parameters is that source, and sets nothing
  (``wires.is_another_source``).

The last tests ask the two tools; the others need no knowledge base.
"""
import asyncio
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

from core import design as reader  # noqa: E402
from core import input_limits, op_paths, switched_off, wires  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")

# the operator, its source parameter, the family it reads, an operator of that family
NINE = [
    ("POP:chopto", "chop", "CHOP", "noise"),
    ("POP:sopto", "sop", "SOP", "box"),
    ("POP:topto", "input0top", "TOP", "noise"),
    ("POP:datto", "pointsdat", "DAT", "table"),
    ("SOP:datto", "pointsdat", "DAT", "table"),
    ("CHOP:popto", "pop", "POP", "box"),
    ("SOP:popto", "pop", "POP", "box"),
    ("TOP:popto", "pop", "POP", "box"),
    ("DAT:popto", "pop", "POP", "box"),
]
EACH = pytest.mark.parametrize("token,parameter,reads,source", NINE, ids=[n[0] for n in NINE])
BOTH = pytest.mark.parametrize("mode", ["toe", "tox"])
# the three with several sources: another of their parameters
SEVERAL = pytest.mark.parametrize("token,parameter,other,reads,source", [
    ("POP:datto", "pointsdat", "primitivesdat", "DAT", "table"),
    ("SOP:datto", "pointsdat", "primsdat", "DAT", "table"),
    ("POP:topto", "input0top", "input1top", "TOP", "noise"),
])


@pytest.fixture(autouse=True)
def _parameter_names(monkeypatch):
    """Without a knowledge base a parameter is written under the name the design gives."""
    if not (_REPO_ROOT / "KB" / "operators.json").exists():
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, name: name)


def _op(name, family, kind, **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _conv(token, **parameters):
    more = {"parameters": parameters} if parameters else {}
    return _op("c", token.split(":")[0], token, **more)


def _comp(name, *ops, conns=()):
    return _op(name, "COMP", "base", operators=list(ops), connections=_wires(conns))


def _wires(conns):
    return [{"from": a, "to": b} for a, b in conns]


def _levels(*ops, conns):
    """The operators at the top level, and again inside a component ``x``."""
    return {"operators": [*ops, _comp("x", *copy.deepcopy(ops), conns=conns)],
            "connections": _wires(conns)}


def _write(folder, design, mode):
    """The folder of files the build writes below the project's root."""
    logging.disable(logging.CRITICAL)
    try:
        if mode == "tox":
            b = ToxBuilder(str(folder), verbose=False)
            b.build_tox(copy.deepcopy(design), "p")
        else:
            b = bridge.ToeBuilderBridge(folder, verbose=False)
            b.build_from_design(copy.deepcopy(design), "p")
    finally:
        logging.disable(logging.NOTSET)
    return b.project_dir / ("p" if mode == "tox" else "project1")


def _line(root, op, parameter):
    text = (root / f"{op}.parm").read_text(encoding="utf-8")
    return [ln for ln in text.splitlines() if ln.split()[:1] == [parameter]]


def _as_built(design):
    """The design as both builds read it: an operator that names a "parent" is inside it."""
    return reader.read(copy.deepcopy(design)).network


def _rules(design, notes=None):
    """Every sentence about a wire, the ones between two families among them."""
    misfits = []
    said = wires.design_wire_problems(copy.deepcopy(design), None, input_limits.limits_for_node,
                                      notes=notes, misfits=misfits)
    return said + [m["sentence"] for m in misfits]


# ---------------------------------------------------------------------------
# The one table
# ---------------------------------------------------------------------------

def test_every_operator_made_for_two_families_is_in_the_table():
    """... of the list TouchDesigner itself gave: a new one is missed here, not by a user."""
    made = {f"{m[2]}:{m[1]}to" for name in input_limits.table()
            if (m := re.fullmatch(r"(chop|sop|top|dat|pop)to(CHOP|SOP|TOP|DAT|POP)", name))}
    assert len(made) == 16
    assert set(input_limits.conversion_params()) == set(input_limits.CONVERSION_DEFAULTS) == made
    for token, parameter, _reads, _source in NINE:
        assert input_limits.conversion_params()[token]["required"] == parameter
        assert input_limits.CONVERSION_DEFAULTS[token]["required"] == parameter


@pytest.mark.parametrize("name,family", [
    ("toptoPOP", "TOP"), ("POP:topto", "TOP"), ("dattoSOP", "DAT"), ("SOP:datto", "DAT"),
    ("poptoCHOP", "POP"), ("CHOP:sopto", "SOP"), ("noiseCHOP", ""), ("TOP:noise", ""), ("", "")])
def test_the_family_an_operator_reads_stands_in_its_name(name, family):
    assert input_limits.source_family(name) == family


def test_no_source_parameter_waits_for_a_switch():
    """A parameter TouchDesigner has switched off does nothing (ticket 220). Of these none is
    off on a new operator, by the reading of 24 December 2026: the build adds no switch."""
    read = json.loads(Path(switched_off.__file__).with_name("switched_off.json").read_text(
        encoding="utf-8"))["operators"]
    for token, info in input_limits.CONVERSION_DEFAULTS.items():
        its = read.get(token, {})       # not listed: nothing is off on it (POP to SOP)
        off = [name for names, _with in its.get("on_with", ()) for name in names]
        assert info["required"] not in off + its.get("no_single_setting", []), token


# ---------------------------------------------------------------------------
# The wire
# ---------------------------------------------------------------------------

@BOTH
@EACH
def test_the_wire_sets_the_source_parameter(tmp_path, mode, token, parameter, reads, source):
    """Beside it, through a component's Out op, and from above (inside ``x``)."""
    shape = _comp("shape", _op("g", reads, source), _op("out1", reads, "out"),
                  conns=[("g", "out1")])
    for i, (wire, named) in enumerate((("a", "a"), ("shape", "shape/out1"),
                                       ("shape/out1", "shape/out1"))):
        notes = []
        design = _levels(_op("a", reads, source), shape, _conv(token), conns=[(wire, "c")])
        assert _rules(design, notes) == [] and not [n for n in notes if "no source" in n]
        root = _write(tmp_path / str(i), design, mode)
        for at in ("c", "x/c"):
            assert _line(root, at, parameter) == [f"{parameter} 49 0 op('{named}')"], (wire, at)
    above = {"operators": [_op("a", reads, source), _comp("x", _conv(token), conns=[("../a", "c")])]}
    assert _rules(above) == []
    assert _line(_write(tmp_path / "up", above, mode), "x/c", parameter) == [
        f"{parameter} 49 0 op('../a')"]


@BOTH
@EACH
def test_the_wire_may_stand_on_the_operator(tmp_path, mode, token, parameter, reads, source):
    design = {"operators": [_op("a", reads, source), dict(_conv(token), inputs=["a"])]}
    assert _rules(design) == []
    assert _line(_write(tmp_path, design, mode), "c", parameter) == [f"{parameter} 49 0 op('a')"]


@EACH
def test_a_wire_from_a_third_family_keeps_its_refusal(tmp_path, token, parameter, reads, source):
    family = token.split(":")[0]
    other = next(f for f in ("CHOP", "TOP", "SOP") if f not in (reads, family))
    design = _levels(_op("a", other, "null"), _conv(token), conns=[("a", "c")])
    said = _rules(design)
    assert said and all(s.startswith(f"Cannot connect {other} to {family}: ") for s in said), said
    with pytest.raises(ValueError, match=f"Cannot connect {other} to {family}: "):
        _write(tmp_path, design, "toe")
    assert not list(tmp_path.rglob("*.n"))


@EACH
def test_a_second_source_wire_is_refused(tmp_path, token, parameter, reads, source):
    design = {"operators": [_op("a", reads, source), _op("b", reads, source), _conv(token)],
              "connections": _wires([("a", "c"), ("b", "c")])}
    said, = _rules(design)
    assert "Connection 'b' -> 'c'" in said and "an input it does not have" in said
    with pytest.raises(ValueError) as stopped:
        _write(tmp_path, design, "toe")
    assert said in str(stopped.value)


# ---------------------------------------------------------------------------
# Several sources
# ---------------------------------------------------------------------------

@BOTH
@SEVERAL
@pytest.mark.parametrize("given", ["b", "op('b')", {"expr": "op('b')"}, "./b"], ids=str)
def test_a_source_another_parameter_names_is_not_the_first(tmp_path, mode, token, parameter,
                                                           other, reads, source, given):
    """``b`` is the table of the primitives, and wired in as well: written as the table of the
    points too, it would build another shape without a word."""
    b, a = _op("b", reads, source), _op("a", reads, source)
    alone = _levels(b, _conv(token, **{other: given}), conns=[("b", "c")])
    beside = _levels(a, b, _conv(token, **{parameter: "a", other: given}),
                     conns=[("a", "c"), ("b", "c")])
    first = _levels(a, b, _conv(token, **{other: given}), conns=[("a", "c"), ("b", "c")])
    for i, (design, lines) in enumerate(((alone, []), (beside, [f"{parameter} 0 a"]),
                                         (first, [f"{parameter} 49 0 op('a')"]))):
        notes = []
        assert _rules(design, notes) == [] and notes == [], i
        root = _write(tmp_path / str(i), design, mode)
        for at in ("c", "x/c"):
            assert _line(root, at, parameter) == lines, (i, at)


@BOTH
@SEVERAL
def test_through_a_component_too(tmp_path, mode, token, parameter, other, reads, source):
    shape = _comp("shape", _op("g", reads, source), _op("out1", reads, "out"),
                  conns=[("g", "out1")])
    n = 0
    for given in ("shape/out1", "shape"):
        for wire in ("shape/out1", "shape"):
            design = _levels(shape, _conv(token, **{other: given}), conns=[(wire, "c")])
            assert _rules(design) == []
            root, n = _write(tmp_path / str(n), design, mode), n + 1
            assert _line(root, "c", parameter) == _line(root, "x/c", parameter) == [], (given, wire)


@BOTH
@SEVERAL
def test_a_wire_from_another_operator_is_the_first(tmp_path, mode, token, parameter, other, reads,
                                                   source):
    """... whatever else the operator reads, and when the other parameter is empty."""
    for i, given in enumerate(("b", "")):
        design = _levels(_op("a", reads, source), _op("b", reads, source),
                         _conv(token, **{other: given}), conns=[("a", "c")])
        assert _rules(design) == []
        root = _write(tmp_path / str(i), design, mode)
        for at in ("c", "x/c"):
            assert _line(root, at, parameter) == [f"{parameter} 49 0 op('a')"]


@SEVERAL
def test_no_note_where_another_parameter_names_a_source(token, parameter, other, reads, source):
    """A DAT to SOP may change the primitives of the SOP it is wired to, and no point."""
    b = _op("b", reads, source)
    for given, count in (("b", 0), ("", 2)):
        notes = []
        assert _rules(_levels(b, _conv(token, **{other: given}), conns=[]), notes) == []
        assert len([n for n in notes if "no source" in n]) == count, notes


def test_the_others_have_one_source_only():
    """A TOP to CHOP has an ``imagetop``, which is no second source: the wire sets ``top``
    whatever stands there, as before."""
    def another(name, optype, reference):
        return wires.is_another_source({name: "a"}, optype, reference, [], ["a"], {"a"})
    assert not another("imagetop", "toptoCHOP", "top")
    assert another("input1top", "toptoPOP", "input0top")
    # no parameter of a TOP to POP is called so: the wire sets the one that is
    assert not another("top", "toptoPOP", "input0top")


@BOTH
def test_an_operator_of_the_same_name_elsewhere_is_another_one(tmp_path, mode):
    """``y/b`` is not the ``b`` beside the operator, however the parameter writes it."""
    b, y = _op("b", "DAT", "table"), _comp("y", _op("b", "DAT", "table"))
    cases = [("y/b", ["pointsdat 49 0 op('b')"]), ("/project1/y/b", ["pointsdat 49 0 op('b')"]),
             ("/project1/b", []), ("../b", ["pointsdat 49 0 op('b')"])]
    for i, (given, lines) in enumerate(cases):
        design = {"operators": [b, y, _conv("SOP:datto", primsdat=given)],
                  "connections": _wires([("b", "c")])}
        assert _rules(design) == []
        assert _line(_write(tmp_path / str(i), design, mode), "c", "pointsdat") == lines, given


@BOTH
@pytest.mark.parametrize("wire", [("b", "c"), ("p/b", "p/c")])
def test_the_parent_form(tmp_path, wire, mode):
    ops = [_op("p", "COMP", "base"), _op("b", "DAT", "table", parent="p")]
    for i, (given, lines) in enumerate((({}, ["pointsdat 49 0 op('b')"]), ({"primsdat": "b"}, []))):
        design = {"operators": ops + [dict(_conv("SOP:datto", **given), parent="p")],
                  "connections": _wires([wire])}
        misfits = []
        assert wires.design_wire_problems(_as_built(design), None, input_limits.limits_for_node,
                                          misfits=misfits) == misfits == []
        assert _line(_write(tmp_path / str(i), design, mode), "p/c", "pointsdat") == lines


# ---------------------------------------------------------------------------
# A DAT to SOP that comes out empty
# ---------------------------------------------------------------------------
# Read in TouchDesigner 2025.33550: its "build" starts at "dat", the table of primitives, and
# with none named it holds no point and shows an error, though "pointsdat" finds its table.
# With a table of primitives and none of points it holds nothing and shows no error.

def _empty(*ops, conns=()):
    got = []
    design = {"operators": list(ops), "connections": _wires(conns)}
    assert wires.design_wire_problems(_as_built(design), None, input_limits.limits_for_node,
                                      empty=got) == []
    return got


@pytest.mark.parametrize("given", [
    {}, {"build": "dat"}, {"build": "Use Primitive DAT"}, {"build": None}, {"build": ""},
    {"build": {"value": "dat"}}, {"build": {"raw": "dat"}}, {"primsdat": ""},
], ids=str)
def test_points_without_primitives_are_said(given):
    table = _op("a", "DAT", "table")
    by_wire, = _empty(table, _conv("SOP:datto", **given), conns=[("a", "c")])
    by_name, = _empty(table, _conv("SOP:datto", pointsdat="a", **given))
    assert by_wire == by_name
    assert "'c' (dattoSOP)" in by_wire and '"primsdat"' in by_wire and '"build"' in by_wire


@pytest.mark.parametrize("given", [
    {"build": "all"}, {"build": "Connect All Points"}, {"build": {"expr": "me.name"}},
    {"primsdat": "b"}, {"primsdat": {"expr": "op('b')"}},
], ids=str)
def test_points_with_a_way_to_join_them_are_not(given):
    ops = _op("a", "DAT", "table"), _op("b", "DAT", "table"), _conv("SOP:datto", **given)
    assert _empty(*ops, conns=[("a", "c")]) == []


@pytest.mark.parametrize("given", [
    {"primsdat": "a"}, {"primsdat": "a", "build": "all"}, {"primsdat": "a", "pointsdat": ""},
    {"PrimsDat": "op('a')"}, {"verticesdat": "a"}, {"primsdat": "a", "detaildat": "b"},
], ids=str)
def test_primitives_without_points_are_said(given):
    """The wire comes from the table that is named already, so it does not name the points."""
    ops = _op("a", "DAT", "table"), _op("b", "DAT", "table"), _conv("SOP:datto", **given)
    for conns in ([("a", "c")], []):
        said, = _empty(*ops, conns=conns)
        assert "'c' (dattoSOP)" in said and 'Name it in "pointsdat"' in said
        assert ("'a' -> 'c'" in said) == bool(conns)
    # what it says to do is taken, beside the wire too
    named = dict(ops[2], parameters={**{k: v for k, v in given.items() if k != "pointsdat"},
                                     "pointsdat": "b", "build": "all"})
    for conns in ([("a", "c")], []):
        assert _empty(*ops[:2], named, conns=conns) == []


@pytest.mark.parametrize("given", [{}, {"primsdat": "a"}], ids=["points", "primitives"])
def test_the_parent_form_says_it_too(given):
    """The same operators, listed inside ``x`` or naming it as their "parent"."""
    ops = _op("a", "DAT", "table"), _conv("SOP:datto", **given)
    listed, = _empty(_comp("x", *ops, conns=[("a", "c")]))
    assert "'x/c' (dattoSOP)" in listed
    put = [dict(o, parent="x") for o in ops]

    def as_listed(said):    # a wire of the form is named by its place
        return said.replace("'x/a' -> 'x/c'", "'a' -> 'c'")
    for form in ([_op("x", "COMP", "base"), *put], put):    # the parent listed, or only named
        said, = _empty(*form, conns=[("a", "c")])
        assert as_listed(said) == listed
    # one name in two parents: each is judged by its own wire
    other = [dict(o, parent="y") for o in (ops[0], _conv("SOP:datto", build="all"))]
    said, = _empty(*put, *other, conns=[("x/a", "x/c"), ("y/a", "y/c")])
    assert as_listed(said) == listed


def test_only_a_dat_to_sop_that_makes_its_own_geometry_is_said():
    table, shape = _op("a", "DAT", "table"), _op("g", "SOP", "grid")
    # a SOP wired in is the geometry the points change
    assert _empty(table, shape, _conv("SOP:datto", pointsdat="a"), conns=[("g", "c")]) == []
    assert _empty(table, shape, _conv("SOP:datto", primsdat="a"), conns=[("g", "c")]) == []
    # a DAT to POP makes its points without primitives
    assert _empty(table, _conv("POP:datto"), conns=[("a", "c")]) == []
    # a component whose Out ops nobody knows may give that geometry
    loaded = _op("f", "COMP", "base", external_tox="f.tox")
    assert _empty(table, loaded, _conv("SOP:datto", pointsdat="a"), conns=[("f", "c")]) == []
    # empty on purpose
    assert _empty(table, _conv("SOP:datto", pointsdat={"raw": ""}), conns=[("a", "c")]) == []
    # locked, it keeps what it holds
    assert _empty(table, dict(_conv("SOP:datto"), flags={"lock": True}), conns=[("a", "c")]) == []
    # without any table the one hint is that it has no source, as for the others
    assert _empty(_conv("SOP:datto")) == []
    notes = []
    assert _rules({"operators": [_conv("SOP:datto")]}, notes) == []
    assert len(notes) == 1 and "has no source" in notes[0]


# ---------------------------------------------------------------------------
# Both tools
# ---------------------------------------------------------------------------

@pytest.mark.requires_kb
@BOTH
@EACH
def test_both_tools_take_it_without_a_word(server, tmp_path, mode, token, parameter, reads, source):
    design = _levels(_op("a", reads, source), _conv(token), conns=[("a", "c")])
    answer = json.loads(asyncio.run(server.call_tool("td_validate", {"network": design}))[0].text)
    assert answer["valid"] is True, answer.get("errors")
    said = [w["message"] for w in answer.get("warnings", [])]
    said = [m for m in said if parameter in m or "'c'" in m or "'x/c'" in m]
    if token == "SOP:datto":        # taken, but points alone are no geometry: see below
        assert len(said) == 2 and all('"primsdat"' in m and '"build"' in m for m in said), said
    else:
        assert not said
    root = _write(tmp_path, design, mode)
    for at in ("c", "x/c"):
        assert _line(root, at, parameter) == [f"{parameter} 49 0 op('a')"]


def _warned(folder, design, mode):
    """The warnings of a build that succeeds."""
    logging.disable(logging.CRITICAL)
    try:
        b = ToxBuilder(str(folder), verbose=False) if mode == "tox" else \
            bridge.ToeBuilderBridge(folder, verbose=False)
        (b.build_tox if mode == "tox" else b.build_from_design)(copy.deepcopy(design), "p")
    finally:
        logging.disable(logging.NOTSET)
    return [w for w in b.build_warnings if "dattoSOP" in w]


@pytest.mark.parametrize("given", [{}, {"primsdat": "a"}], ids=["points", "primitives"])
@BOTH
@pytest.mark.parametrize("form", ["levels", "parent"])
@pytest.mark.requires_kb
def test_an_empty_dat_to_sop_is_said_by_both_tools(server, tmp_path, given, form, mode):
    ops = _op("a", "DAT", "table"), _conv("SOP:datto", **given)
    design = _levels(*ops, conns=[("a", "c")]) if form == "levels" else {
        "operators": [_op("x", "COMP", "base"), *(dict(o, parent="x") for o in ops)],
        "connections": _wires([("a", "c")])}
    answer = json.loads(asyncio.run(server.call_tool("td_validate", {"network": design}))[0].text)
    assert answer["valid"] is True, answer.get("errors")
    said = [w["message"] for w in answer["warnings"] if "dattoSOP" in w["message"]]
    assert len(said) == (2 if form == "levels" else 1)
    assert _warned(tmp_path, design, mode) == said


@pytest.mark.requires_kb
@EACH
def test_the_path_written_passes_the_rule_for_operator_names(server, token, parameter, reads,
                                                             source):
    """``core/op_paths.py`` asks what a parameter names; the path of a wire finds it."""
    design = {"operators": [_op("a", reads, source), _conv(token, **{parameter: "op('a')"})]}
    answer = json.loads(asyncio.run(server.call_tool("td_validate", {"network": design}))[0].text)
    assert answer["valid"] is True
    assert not [w for w in answer.get("warnings", []) if parameter in w["message"]]
