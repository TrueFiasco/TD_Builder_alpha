"""Ticket 231: a Null COMP wired into a Geometry COMP is the parent wire of a 3D scene.

``td_validate`` refused it ("a component is never itself a data source") and so did the
build, once one of the two listed operators: "contains no In operators". Read in
TouchDesigner 2025.33550 from a built file: a wire stays from an object into an object and
from a panel into a panel, on input 0, except on Blend and Camera Blend COMPs, which take
several. It drops every other wire between two components without an error. Both tools
follow that now, at every level (``core/wires.py``, ``parent_link``).

KB-free but for the tests marked ``requires_kb``: td_validate reads the KB to judge a wire.
"""
import copy
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import wires  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from validation.component_source_validator import ComponentSourceValidator  # noqa: E402

BOTH = pytest.mark.parametrize("mode", ["toe", "tox"])
LEVELS = pytest.mark.parametrize("path", ["", "a", "x/a"], ids=["top", "one down", "two down"])


def _op(name, kind, family="COMP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _full(name, kind, *inner):
    """A component with operators inside: its In and Out ops, and one that is neither."""
    return _op(name, kind, operators=[_op("box1", "box", "SOP"), *(
        _op(*w.split(":")) for w in inner)], connections=[])


def _wire(src, dst, n=None):
    return {"from": src, "to": dst, **({} if n is None else {"to_input": n})}


def _at(path, ops, conns):
    ops, conns = copy.deepcopy(list(ops)), list(conns)
    for name in reversed([p for p in path.split("/") if p]):
        ops, conns = [_op(name, "base", operators=ops, connections=conns)], []
    return {"operators": ops, "connections": conns}


def _rules(design, as_tox=False):
    """What the shared rules say about the wires."""
    misfits = []
    return wires.design_wire_problems(design, docked={}, as_tox=as_tox, misfits=misfits) + [
        m["sentence"] for m in misfits]


def _validate(design):
    """What td_validate says about the wires: the converter's refusal, or the errors of the
    stage that judges components."""
    try:
        network = FormatConverter().from_builder(copy.deepcopy(design))
    except DesignError as e:
        return list(e.problems)
    return [e.message for e in ComponentSourceValidator().validate(network).errors]


def _warnings(design):
    """What td_validate warns about a parent wire, with the place it names."""
    network = FormatConverter().from_builder(copy.deepcopy(design))
    return [(w.message, w.location) for w in ComponentSourceValidator().validate(network).warnings]


def _warned(b):
    return [w for w in b.build_warnings if "is the parent wire" in w]


def _build(folder, design, mode):
    if mode == "tox":
        b = ToxBuilder(str(folder), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(copy.deepcopy(design), "p")
        return b
    b = bridge.ToeBuilderBridge(folder, verbose=False)
    b._collapse = lambda name: None
    b.build_from_design(copy.deepcopy(design), "p")
    return b


def _rows(folder, name):
    """The rows of the target's own ``inputs`` block, where TouchDesigner saves this wire."""
    return _rows_of(*Path(folder).rglob(f"{name}.n"))


def _rows_of(node):
    block = re.search(r"^inputs\n\{\n(.*?)^\}", node.read_text(encoding="utf-8"), re.S | re.M)
    return [tuple(line.split("\t")) for line in block.group(1).splitlines()] if block else []


# name -> (operators, wires, the rows of the target 't')
KEPT = {
    "a Null into a Geometry with its SOP": (
        [_op("s", "null"), _full("t", "geo")], [_wire("s", "t")], [("0", "s")]),
    "a Geometry into a Geometry, both with a SOP": (
        [_full("s", "geo"), _full("t", "geo")], [_wire("s", "t")], [("0", "s")]),
    "both empty": ([_op("s", "cam"), _op("t", "light")], [_wire("s", "t")], [("0", "s")]),
    "a Geometry with an Out op into a Null": (
        [_full("s", "geo", "out1:out:SOP"), _op("t", "null")], [_wire("s", "t")], [("0", "s")]),
    "a Null into a Geometry with an In op": (
        [_op("s", "null"), _full("t", "geo", "in1:in:SOP")], [_wire("s", "t")], [("0", "s")]),
    "the input named": (
        [_op("s", "null"), _full("t", "geo", "in1:in:SOP")], [_wire("s", "t", 0)], [("0", "s")]),
    "three into a Blend": (
        [_op("s", "null"), _op("s2", "null"), _full("s3", "geo"), _op("t", "blend")],
        [_wire("s", "t"), _wire("s3", "t", 2), _wire("s2", "t")],
        [("0", "s"), ("1", "s2"), ("2", "s3")]),
    "a Constraint into a Null": (
        [_op("s", "constraint"), _op("t", "null")], [_wire("s", "t")], [("0", "s")]),
    "a panel into a panel": (
        [_op("s", "text"), _full("t", "container")], [_wire("s", "t")], [("0", "s")]),
    "a panel into an empty panel": (
        [_op("s", "container"), _op("t", "container")], [_wire("s", "t")], [("0", "s")]),
    "written on the target": (
        [_op("s", "null"), dict(_full("t", "geo"), inputs=["s"])], [], [("0", "s")]),
}


@pytest.mark.requires_kb
@LEVELS
@pytest.mark.parametrize("name", KEPT)
def test_td_validate_takes_a_parent_wire(name, path):
    ops, conns, _rows_wanted = KEPT[name]
    assert _validate(_at(path, ops, conns)) == []


@BOTH
@LEVELS
@pytest.mark.parametrize("name", KEPT)
def test_the_build_writes_it_where_touchdesigner_does(tmp_path, name, path, mode):
    ops, conns, rows = KEPT[name]
    b = _build(tmp_path, _at(path, ops, conns), mode)
    assert _rows(tmp_path, "t") == rows
    assert b.wires_written == len(rows)
    assert len(_warned(b)) == (name == "a Geometry with an Out op into a Null")
    assert not list(tmp_path.rglob("t.network"))    # that block is for the In ops


@BOTH
def test_a_parent_and_a_wire_into_the_in_op(tmp_path, mode):
    """As TouchDesigner saved it in its own help examples: both blocks, each its own."""
    design = _at("a", [_full("n", "geo"), _op("b", "box", "SOP"), _full("t", "geo", "in1:in:SOP")],
                 [_wire("n", "t"), _wire("b", "t/in1")])
    assert _rules(design) == []
    b = _build(tmp_path, design, mode)
    assert _rows(tmp_path, "t") == [("0", "n")] and b.wires_written == 2
    assert _warned(b) == []     # the In op has a wire of its own
    network, = tmp_path.rglob("t.network")
    assert re.search(r"0 \tb\n\tin1\n\tSOP", network.read_text(encoding="utf-8"))


# name -> (operators, what the sentence holds): a wire 's' to 't' that may be meant for data
WARNED = {
    "an In op that gets nothing": (
        [_full("s", "geo"), _full("t", "geo", "in1:in:SOP", "in2:in:SOP")],
        ["In op ['in1', 'in2'] of '{}t' gets nothing", "add an Out op inside '{}s'"]),
    "an Out op that feeds nothing": (
        [_full("s", "geo", "out1:out:SOP"), _full("t", "geo")],
        ["Out op ['out1'] of '{}s' feeds nothing", "add an In op inside '{}t'"]),
    "... into an empty one": (
        [_full("s", "geo", "out1:out:SOP"), _op("t", "geo")], ["add an In op inside '{}t'"]),
}


@BOTH
@LEVELS
@pytest.mark.parametrize("name", WARNED)
def test_the_build_warns_when_the_wire_leaves_an_in_or_out_op_alone(tmp_path, name, path, mode):
    """It was refused before ticket 231. TouchDesigner keeps it as the parent wire, so it is
    built, but a design may have meant the SOP to go through it."""
    ops, holds = WARNED[name]
    b = _build(tmp_path, _at(path, ops, [_wire("s", "t")]), mode)
    assert _rows(tmp_path, "t") == [("0", "s")]
    said, = _warned(b)
    for part in ["Connection 's' -> 't'", "no data goes through it", "connections[0].to", *holds]:
        assert part.format(f"{path}/" if path else "") in said


@pytest.mark.requires_kb
@LEVELS
@pytest.mark.parametrize("name", WARNED)
def test_td_validate_warns_in_the_same_words(tmp_path, name, path):
    design = _at(path, WARNED[name][0], [_wire("s", "t")])
    (sentence, place), = _warnings(design)
    assert _warned(_build(tmp_path, design, "toe")) == [f"{sentence[:-1]} ({place})."]


@pytest.mark.parametrize("extra", [_wire("s/out1", "k"), _wire("s", "k")])
def test_an_out_op_with_another_wire_is_no_oversight(tmp_path, extra):
    ops = [_full("s", "geo", "out1:out:SOP"), _full("t", "geo"), _op("k", "null", "SOP")]
    b = _build(tmp_path, {"operators": ops, "connections": [_wire("s", "t"), extra]}, "toe")
    assert _rows(tmp_path, "t") == [("0", "s")] and _warned(b) == []


@BOTH
def test_an_out_op_into_an_in_op_stays_the_data_wire(tmp_path, mode):
    design = _at("", [_full("s", "geo", "out1:out:SOP"), _full("t", "geo", "in1:in:SOP")],
                 [_wire("s", "t")])
    assert _rules(design) == []
    _build(tmp_path, design, mode)
    assert _rows(tmp_path, "t") == []
    network, = tmp_path.rglob("t.network")
    assert "s/out1" in network.read_text(encoding="utf-8")


FLAT = {"operators": [_op("n", "null"), _op("g", "geo"), _op("k", "geo"),
                      _op("box1", "box", "SOP", parent="g"),
                      _op("out1", "out", "SOP", parent="g"),
                      _op("box2", "box", "SOP", parent="k"),
                      _op("in", "null", parent="k"), _op("deep", "light", parent="k")],
        "connections": [_wire("n", "g"), _wire("g", "k"), _wire("k/in", "k/deep")]}


@pytest.mark.requires_kb
def test_td_validate_takes_it_in_the_parent_form():
    assert _validate(dict(FLAT, meta={"mode": "tox"})) == []


def test_the_parent_form_of_a_tox(tmp_path):
    """Operators that name their component in "parent": a flat design is often that."""
    assert _rules(FLAT, as_tox=True) == []
    _build(tmp_path, FLAT, "tox")
    assert [_rows(tmp_path, n) for n in ("g", "k", "deep")] == [
        [("0", "n")], [("0", "g")], [("0", "in")]]


def _in(parent, *ops):
    return [dict(o, parent=parent) for o in ops]


# name -> (the design's own list, its wires, {file below the project: its rows})
PARENTED = {
    "a target that lists operators": (
        [_op("p", "base"), *_in("p", _op("n", "null"), _full("g", "geo"))], [_wire("n", "g")],
        {"p/g": [("0", "n")]}),
    "a chain of them": (
        [_op("p", "base"), *_in("p", _full("n", "geo"), _full("g", "geo"), _op("e", "null"))],
        [_wire("n", "g"), _wire("p/g", "p/e")], {"p/g": [("0", "n")], "p/e": [("0", "g")]}),
    "written on the target": (
        [_op("p", "base"), *_in("p", _op("n", "null"), dict(_full("g", "geo"), inputs=["n"]))], [],
        {"p/g": [("0", "n")]}),
    "both names in two parents": (
        [_op("p", "base"), _op("q", "base"), *_in("p", _op("n", "null"), _full("g", "geo")),
         *_in("q", _op("n", "null"), _full("g", "geo"))], [_wire("q/n", "q/g")],
        {"p/g": [], "q/g": [("0", "n")]}),
    "both names at the top level too": (
        [_op("p", "base"), _op("n", "null"), _full("g", "geo"),
         *_in("p", _op("n", "null"), _full("g", "geo"))], [_wire("n", "g")],
        {"g": [("0", "n")], "p/g": []}),
    "... and the wire in the parent": (
        [_op("p", "base"), _op("n", "null"), _op("g", "geo"),
         *_in("p", _op("n", "null"), _full("g", "geo"))], [_wire("p/n", "p/g")],
        {"g": [], "p/g": [("0", "n")]}),
    "the parent itself": (
        [_op("p", "geo"), _op("n", "null"), *_in("p", _op("box1", "box", "SOP"))],
        [_wire("n", "p")], {"p": [("0", "n")]}),
    "inside a component that names its parent": (
        [_op("p", "base"), *_in("p", _op("g", "geo", operators=[
            _op("ab", "null"), _full("cd", "geo")], connections=[_wire("ab", "cd")]))], [],
        {"p/g/cd": [("0", "ab")], "p/g": []}),
}


@pytest.mark.parametrize("name", PARENTED)
def test_a_parent_wire_stands_where_its_parent_is(tmp_path, name):
    """The row is in the target of the same place, whatever the target holds, and the build
    does not stop after its files are written."""
    ops, conns, files = PARENTED[name]
    design = {"meta": {"mode": "tox"}, "operators": ops, "connections": conns}
    assert _rules(design, as_tox=True) == []
    b = _build(tmp_path, design, "tox")
    root = next(tmp_path.rglob("p.n")).with_suffix("")      # the .tox itself is called p too
    for place, rows in files.items():
        assert _rows_of(root / f"{place}.n") == rows, place
    assert b.wires_written == sum(len(rows) for rows in files.values())


@pytest.mark.requires_kb
@pytest.mark.parametrize("name", PARENTED)
def test_td_validate_takes_it_in_any_parent(name):
    ops, conns, _files = PARENTED[name]
    assert _validate({"meta": {"mode": "tox"}, "operators": ops, "connections": conns}) == []


# name -> (operators, wires, what the sentence holds)
REFUSED = {
    "an object into a panel": (
        [_op("s", "null"), _op("t", "container")], [_wire("s", "t")],
        ["'{}s' (COMP:null)", "'{}t' (COMP:container)", "from an object", "into a panel"]),
    "a panel into an object": (
        [_op("s", "text"), _op("t", "geo")], [_wire("s", "t")], ["from a panel", "into an object"]),
    "two Base COMPs": (
        [_op("s", "base"), _op("t", "base")], [_wire("s", "t")],
        ["'{}s' (COMP:base)", "Add an Out op inside 's' and an In op inside 't'"]),
    "into a Constraint": (
        [_op("s", "null"), _op("t", "constraint")], [_wire("s", "t")],
        ["'{}t' (COMP:constraint)", "\"actor1\" and \"actor2\""]),
    "into a Constraint that lists operators": (
        [_op("s", "null"), _full("t", "constraint")], [_wire("s", "t")],
        ["can be the parent of an object and has none itself"]),
    "a Geometry into a Constraint that lists operators": (
        [_full("s", "geo"), _full("t", "constraint")], [_wire("s", "t")], ["has none itself"]),
    "two parents": (
        [_op("s", "null"), _full("s2", "geo"), _full("t", "geo")],
        [_wire("s", "t"), _wire("s2", "t")], ["'{}t'", "one parent", "'s2' -> 't'"]),
    "a second input": (
        [_op("s", "null"), _op("t", "cam")], [_wire("s", "t", 1)],
        ["'{}t'", "one parent", "input 1", "in a Blend COMP"]),
    "a second panel": (
        [_op("s", "text"), _op("s2", "button"), _op("t", "container")],
        [_wire("s", "t"), _wire("s2", "t")], ["one parent", "without an error. Remove it ("]),
    "into itself": ([_op("t", "null")], [_wire("t", "t")], ["wires component '{}t' into itself"]),
    "an In op that is not there": (
        [_op("s", "null"), _op("t", "geo")], [_wire("s", "t/in1")],
        ["reaches inside component '{}t'", "In ops: none"]),
    "an Out op that is not there": (
        [_op("s", "null"), _op("t", "geo")], [_wire("s/out1", "t")],
        ["Cannot wire 't' from component '{}s'", "contains no Out operators"]),
    "a name that is no Out op": (
        [_op("s", "null"), _op("t", "geo")], [_wire("s/x", "t")],
        ["from inside component '{}s'", "Out ops: []"]),
    # what looks like a forgotten In or Out op is told as before
    "a panel that forgot its Out op": (
        [_full("s", "container"), _full("t", "container", "in1:in:TOP")], [_wire("s", "t")],
        ["contains no Out operators"]),
    "a panel that forgot its In op": (
        [_full("s", "container", "out1:out:TOP"), _full("t", "container")], [_wire("s", "t")],
        ["contains no In operators"]),
    "a Base with operators into a Geometry": (
        [_full("s", "base"), _op("t", "geo")], [_wire("s", "t")], ["contains no Out operators"]),
}


@BOTH
@LEVELS
@pytest.mark.parametrize("name", REFUSED)
def test_any_other_is_refused_by_both_in_one_sentence(tmp_path, name, path, mode):
    ops, conns, holds = REFUSED[name]
    design = _at(path, ops, conns)
    said, = _rules(design, as_tox=mode == "tox")
    for part in holds:
        assert part.format(f"{path}/" if path else "") in said
    with pytest.raises(ValueError) as e:
        _build(tmp_path, design, mode)
    assert str(e.value).startswith(said)
    assert not list(tmp_path.rglob("*.n"))      # before a file is written


@pytest.mark.requires_kb
@LEVELS
@pytest.mark.parametrize("name", REFUSED)
def test_td_validate_refuses_it_in_the_same_sentence(name, path):
    ops, conns, _holds = REFUSED[name]
    design = _at(path, ops, conns)
    said, = _rules(design)
    assert [s.split(" (at ")[0] for s in _validate(design)] == [said.split(" (at ")[0]]


@pytest.mark.requires_kb
@LEVELS
def test_a_type_nobody_read_is_not_judged(path):
    """An Engine COMP was not read in TouchDesigner: td_validate refused this wire at the top
    level only, and the build wrote it."""
    assert _validate(_at(path, [_op("s", "engine"), _op("t", "engine")], [_wire("s", "t")])) == []
