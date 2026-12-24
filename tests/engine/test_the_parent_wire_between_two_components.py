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

from core import design as design_reader  # noqa: E402
from core import wires  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from validation.component_source_validator import ComponentSourceValidator  # noqa: E402

BOTH = pytest.mark.parametrize("mode", ["toe", "tox"])
LEVELS = pytest.mark.parametrize("path", ["", "a", "x/a"], ids=["top", "one down", "two down"])


@pytest.fixture(autouse=True)
def _names_without_the_kb(monkeypatch):
    if not (_REPO_ROOT / "KB" / "operators.json").exists():     # the names of parameters
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, given: given)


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
    """What the shared rules say about the wires of the design as both builds read it."""
    misfits, built = [], design_reader.read(design, as_tox=as_tox).network
    return wires.design_wire_problems(built, docked={}, misfits=misfits) + [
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


# A component that one of its parameters fills when TouchDesigner loads the file: nobody
# knows its In and Out ops here.
FILLED = {"externaltox": {"externaltox": "x.tox"}, "clone": {"clone": "k"},
          "an object with a value": {"externaltox": {"value": "x.tox"}}}


def _filled(name, kind, how="externaltox"):
    return _op(name, kind, parameters=copy.deepcopy(FILLED[how]))


def _said(design, tmp_path, mode):
    b = _build(tmp_path, design, mode)
    return [w for w in b.build_warnings if w.startswith("Connection")]


UNSEEN = pytest.mark.parametrize("kinds", [
    ("base", "base"), ("geo", "base"), ("container", "geo"), ("base", "container"),
    ("null", "constraint")], ids="-".join)


@BOTH
@LEVELS
@UNSEEN
@pytest.mark.parametrize("how", FILLED)
def test_a_wire_between_two_filled_components_is_built_as_given(tmp_path, kinds, how, path, mode):
    """An Out op and an In op may wait for it: it is not refused, and the build says that
    nobody checked it."""
    design = _at(path, [_filled("s", kinds[0], how), _filled("t", kinds[1], how)],
                 [_wire("s", "t")])
    assert _rules(design) == []
    said, = _said(design, tmp_path, mode)
    assert _rows(tmp_path, "t") == [("0", "s")]
    shown = f"{path}/" if path else ""
    assert f"fills both '{shown}s' and '{shown}t'" in said and "was not checked" in said


@pytest.mark.requires_kb
@LEVELS
@UNSEEN
def test_td_validate_takes_it_and_warns_in_the_same_words(tmp_path, kinds, path):
    design = _at(path, [_filled("s", kinds[0]), _filled("t", kinds[1])], [_wire("s", "t")])
    assert _validate(design) == []
    (sentence, place), = _warnings(design)
    assert _said(design, tmp_path, "toe") == [f"{sentence[:-1]} ({place})."]


def test_several_wires_into_a_filled_component(tmp_path):
    """It may have several In ops: no "one parent" for it."""
    design = _at("a", [_filled("s", "base"), _filled("s2", "geo"), _filled("t", "base")],
                 [_wire("s", "t"), _wire("s2", "t")])
    assert len(_said(design, tmp_path, "toe")) == 2
    assert _rows(tmp_path, "t") == [("0", "s"), ("1", "s2")]


@BOTH
@LEVELS
@pytest.mark.parametrize("ops", [
    [_op("s", "null"), _filled("t", "geo")], [_filled("s", "geo"), _full("t", "geo")],
    [_full("s", "geo"), _filled("t", "geo")], [_op("s", "text"), _filled("t", "container")],
    [_filled("s", "container"), _full("t", "container")]], ids=[
        "a Null into one", "one into a Geometry", "a Geometry into one", "a Text into one",
        "one into a Container"])
def test_the_parent_wire_does_not_ask_what_is_inside(tmp_path, ops, path, mode):
    design = _at(path, ops, [_wire("s", "t")])
    assert _said(design, tmp_path, mode) == [] and _rows(tmp_path, "t") == [("0", "s")]


@BOTH
@LEVELS
@pytest.mark.parametrize("kind", ["geo", "container"])
def test_two_filled_ones_may_have_been_meant_for_data(tmp_path, kind, path, mode):
    """The parent wire of two objects or two panels: it carries nothing of what is inside."""
    ops = [_filled("s", kind), _filled("t", kind), _op("m", "null", "TOP")]
    design = _at(path, ops, [_wire("s", "t")])
    said, = _said(design, tmp_path, mode)
    assert _rows(tmp_path, "t") == [("0", "s")]
    assert "no data goes through it" in said and "not known here" in said


@pytest.mark.requires_kb
@LEVELS
@pytest.mark.parametrize("kind", ["geo", "container"])
def test_td_validate_says_so_too(tmp_path, kind, path):
    design = _at(path, [_filled("s", kind), _filled("t", kind)], [_wire("s", "t")])
    assert _validate(design) == []
    (sentence, place), = _warnings(design)
    assert _said(design, tmp_path, "toe") == [f"{sentence[:-1]} ({place})."]


@BOTH
@pytest.mark.parametrize("ops, holds", [
    ([_filled("s", "geo"), _full("t", "geo", "in1:in:SOP")],
     ["In op ['in1'] of 't' gets nothing", "the Out ops of 's' are not known here"]),
    ([_full("s", "geo", "out1:out:SOP"), _filled("t", "geo")],
     ["Out op ['out1'] of 's' feeds nothing", "the In ops of 't' are not known here"])],
    ids=["filled source", "filled target"])
def test_a_filled_end_is_not_told_to_lack_the_op(tmp_path, ops, holds, mode):
    said, = _said(_at("", ops, [_wire("s", "t")]), tmp_path, mode)
    for part in ["is the parent wire", '"external_tox" field', *holds]:
        assert part in said
    assert " has no " not in said and "inside" not in said


@BOTH
@LEVELS
@pytest.mark.parametrize("ops, holds", [
    ([_op("s", "base"), _filled("t", "base")], "'{}s' contains no Out operators"),
    ([_op("s", "geo"), _filled("t", "container")], "'{}s' contains no Out operators"),
    ([_filled("s", "base"), _op("t", "base")], "'{}t' contains no In operators"),
    ([_filled("s", "container"), _op("t", "geo")], "'{}t' contains no In operators"),
    ([_filled("s", "geo"), _op("t", "constraint")], "'{}t' (COMP:constraint)"),
    ([_op("s", "null"), _filled("t", "constraint")], "'{}t' (COMP:constraint)")], ids=[
        "an empty Base", "an empty Geometry", "into an empty Base", "into an empty Geometry",
        "into a Constraint", "into a filled Constraint"])
def test_beside_a_filled_one_the_empty_one_is_told_what_it_lacks(tmp_path, ops, holds, path, mode):
    """What the filled one holds makes no difference then, and nothing is said about it."""
    design = _at(path, ops, [_wire("s", "t")])
    said, = _rules(design)
    assert holds.format(f"{path}/" if path else "") in said
    with pytest.raises(ValueError) as stopped:
        _build(tmp_path, design, mode)
    assert str(stopped.value) == said and not list(tmp_path.rglob("*.n"))


@BOTH
@LEVELS
def test_out1_to_in1_between_two_filled_components_stays_built(tmp_path, path, mode):
    design = _at(path, [_filled("s", "base"), _filled("t", "base")], [_wire("s/out1", "t/in1")])
    assert _rules(design) == []
    _build(tmp_path, design, mode)
    (slot, source), = _rows(tmp_path, "t")
    assert slot == "0" and source.split("/")[0] == "s"


@pytest.mark.requires_kb
@LEVELS
def test_td_validate_takes_out1_to_in1_between_them(path):
    assert _validate(_at(path, [_filled("s", "base"), _filled("t", "base")],
                         [_wire("s/out1", "t/in1")])) == []


G = [_op("a", "null"), _full("b", "geo")]
# name -> (the design's own list, a wire in it whose ends sit together further down, the file)
FROM_ABOVE = {
    "by the parent's name": (
        [_op("p", "base"), _op("g", "geo", parent="p", operators=G)], "p/g/{}", "p/g/b"),
    "without it": ([_op("p", "base"), _op("g", "geo", parent="p", operators=G)], "g/{}", "p/g/b"),
    "no operator of that name": ([_op("g", "geo", parent="p", operators=G)], "p/g/{}", "p/g/b"),
    "one deeper": (
        [_op("p", "base"), _op("g", "geo", parent="p", operators=[_op("h", "geo", operators=G)])],
        "p/g/h/{}", "p/g/h/b"),
    "beside other parents' operators": (
        [_op("p", "base"), _op("k", "null", "TOP", parent="q"), _op("g", "geo", operators=G)],
        "g/{}", "g/b"),
}


@pytest.mark.parametrize("name", FROM_ABOVE)
def test_a_wire_of_the_parent_form_written_above_its_ends(tmp_path, name):
    """The parent both ends stand in is that of the design's own list. A wire that goes on
    into a component there stands in that component."""
    ops, end, place = FROM_ABOVE[name]
    design = {"meta": {"mode": "tox"}, "operators": copy.deepcopy(ops),
              "connections": [_wire(end.format("a"), end.format("b"))]}
    assert _rules(design, as_tox=True) == []
    b = _build(tmp_path, design, "tox")
    assert _rows_of(next(tmp_path.rglob(f"{place}.n"))) == [("0", "a")] and b.wires_written == 1


@pytest.mark.requires_kb
@pytest.mark.parametrize("name", FROM_ABOVE)
def test_td_validate_takes_it_from_above(name):
    ops, end, _place = FROM_ABOVE[name]
    assert _validate({"meta": {"mode": "tox"}, "operators": copy.deepcopy(ops),
                      "connections": [_wire(end.format("a"), end.format("b"))]}) == []


@BOTH
@pytest.mark.parametrize("path", ["g", "x/g"], ids=["one down", "two down"])
def test_a_wire_written_above_its_ends(tmp_path, path, mode):
    design = _at(path, G, [])
    design["connections"] = [_wire(f"{path}/a", f"{path}/b")]
    assert _rules(design, as_tox=mode == "tox") == []
    _build(tmp_path, design, mode)
    assert _rows(tmp_path, "b") == [("0", "a")]


@pytest.mark.parametrize("wire", [_wire("p/g/b", "p/g/m"), _wire("g/b", "g/m")])
def test_it_counts_with_the_wires_of_the_list_it_goes_into(tmp_path, wire):
    """Two wires into a Null TOP, one written in its own list and one above it."""
    inner = [_op("a", "noise", "TOP"), _op("b", "noise", "TOP"), _op("m", "null", "TOP")]
    design = {"meta": {"mode": "tox"}, "operators": [_op("p", "base"), _op(
        "g", "base", parent="p", operators=inner, connections=[_wire("a", "m")])],
        "connections": [wire]}
    with pytest.raises(ValueError, match="would take input 1 of"):
        _build(tmp_path, design, "tox")
    assert not list(tmp_path.rglob("*.n"))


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
