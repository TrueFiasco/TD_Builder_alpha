"""Ticket 74, the smaller gaps: places where td_validate and the build read a component
differently. Two are one reading now; one turned out to be no gap between the tools and is
pinned here; one is left as it is and pinned, with the reason in docs/KNOWN_ISSUES.md.

  a wire into a component that has no In ops
      The build refuses it when it writes the component. td_validate judged such a wire
      only at the top level (with another sentence); inside a container or a component
      it said nothing, so a design td_validate passed stopped in the build. The rule is
      now one of the shared wire rules (``core/wires.py``), which both walk at every depth.
  a component operator that gives no name
      The build names it ``container``; the layout planner looked it up as ``op<index>``,
      found no place for it and the build wrote it at [0, 0], on top of the first node.
  a component operator that gives no family
      td_validate refuses it. The builder class builds it, but no tool call gets that
      far: td_build_project checks every type first and refuses it too.
  a wire between two families
      td_validate refuses it; the build writes it. Not changed: see the known issue.

KB-free but for the tests marked ``requires_kb``: no other build here writes a parameter,
and td_validate's half of each wire test is a test of its own because td_validate reads
the KB to judge a wire.
"""
import copy
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import node_layout, wires  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402


def _top(name, **kw):
    return {"name": name, "type": "null", "family": "TOP", **kw}


def _in(name="in1"):
    return {"name": name, "type": "in", "family": "TOP"}


def _comp(kids, name="c", **kw):
    return {"name": name, "type": "base", "family": "COMP", "operators": kids, **kw}


def _build(tmp_path, design, tox=False):
    out = Path(tmp_path) / ("tox" if tox else "toe")
    out.mkdir(parents=True, exist_ok=True)
    if tox:
        from meta_agentic.execution.tox_builder import ToxBuilder
        b = ToxBuilder(str(out), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(copy.deepcopy(design), "p")
    else:
        from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
        b = ToeBuilderBridge(out, verbose=False)
        b._collapse = lambda name: None
        b.build_from_design(copy.deepcopy(design), "p")
    return b


def _validate_refusal(design):
    """The sentences td_validate refuses a design with before its stages run, or []."""
    try:
        FormatConverter().from_builder(copy.deepcopy(design))
    except DesignError as e:
        return list(e.problems)
    return []


def _build_refusal(tmp_path, design, tox=False):
    try:
        _build(tmp_path, design, tox)
    except ValueError as e:
        return str(e)
    return ""


# ---------------------------------------------------------------------------
# A wire into a component with no In ops
# ---------------------------------------------------------------------------
_WIRE = [{"from": "a", "to": "c"}]
NO_IN_OPS = {
    "at the top level": {"operators": [_top("a"), _comp([_top("x")])], "connections": _WIRE},
    "in a container": {"containers": [{
        "name": "box", "operators": [_top("a"), _comp([_top("x")])], "connections": _WIRE}]},
    "in a component operator": {"operators": [
        _comp([_top("a"), _comp([_top("x")])], name="box", connections=_WIRE)]},
    "into a container, nested": {"containers": [{
        "name": "box", "operators": [_top("a")],
        "containers": [{"name": "c", "operators": [_top("x")]}], "connections": _WIRE}]},
    "into a container with nothing in it": {
        "operators": [_top("a")], "containers": [{"name": "c"}], "connections": _WIRE},
    "two levels down": {"containers": [{"name": "outer", "containers": [{
        "name": "box", "children": [_top("a"), _comp([_top("x")])], "connections": _WIRE}]}]},
}
# ... and the component by its path, which the sentence names (ticket 153)
PATHS = {"at the top level": "c", "into a container with nothing in it": "c",
         "two levels down": "outer/box/c"}


def _sentence(where):
    comp = PATHS.get(where, "box/c")
    return (f"Cannot wire 'a' -> 'c' into component '{comp}': '{comp}' contains no In "
            f"operators, so it has no inputs. Add an In op inside '{comp}' and wire to it.")


@pytest.mark.parametrize("where", list(NO_IN_OPS))
def test_a_wire_into_a_component_with_no_in_ops_is_refused_by_the_rules_and_the_builds(
        tmp_path, where):
    design = NO_IN_OPS[where]
    assert wires.design_wire_problems(design) == [_sentence(where)]
    for tox in (False, True):
        assert _build_refusal(tmp_path, design, tox) == _sentence(where)


@pytest.mark.requires_kb   # td_validate reads how many inputs an operator takes
@pytest.mark.parametrize("where", list(NO_IN_OPS))
def test_td_validate_refuses_it_in_the_same_sentence(where):
    assert _validate_refusal(NO_IN_OPS[where]) == [_sentence(where)]


def test_it_is_said_once_for_a_component_however_many_wires_reach_it():
    design = {"containers": [{"name": "box", "operators": [
        _top("a"), _top("b"), _comp([_top("x")])],
        "connections": [{"from": "a", "to": "c"}, {"from": "b", "to": "c"}]}]}
    assert wires.design_wire_problems(design) == [_sentence("in a container")]


@pytest.mark.parametrize("design", [
    # the component has an In op
    {"containers": [{"name": "box", "operators": [_top("a"), _comp([_in(), _top("x")])],
                     "connections": _WIRE}]},
    # children under "network", the In op among them
    {"operators": [_top("a"), {"name": "c", "type": "base", "family": "COMP",
                               "network": {"operators": [_in()]}}], "connections": _WIRE},
    # a component with nothing inside is an ordinary operator: the wire is written as given
    {"operators": [_top("a"), {"name": "c", "type": "base", "family": "COMP"}],
     "connections": _WIRE},
], ids=["an In op", "an In op under network", "an empty component operator"])
def test_a_wire_the_build_writes_is_not_refused(tmp_path, design):
    assert wires.design_wire_problems(design) == []
    for tox in (False, True):
        assert _build(tmp_path, design, tox).wires_written == 1


_WRITTEN = test_a_wire_the_build_writes_is_not_refused.pytestmark[0]


@pytest.mark.requires_kb
@pytest.mark.parametrize(*_WRITTEN.args, **_WRITTEN.kwargs)
def test_td_validate_does_not_refuse_it_either(design):
    assert _validate_refusal(design) == []


_INTO_A_PARENT = {"operators": [_top("a"), {"name": "c", "type": "base", "family": "COMP"},
                                dict(_in(), parent="c")], "connections": _WIRE}


def test_a_parent_of_the_parent_form_takes_no_wire(tmp_path):
    """Its children are the operators that name it, here an In op, so nothing may claim it
    has none. No build can write the wire, and both tools say so (ticket 204)."""
    (said,) = wires.design_wire_problems(_INTO_A_PARENT, as_tox=True)
    assert "enters component 'c' from outside" in said and "no In op" not in said
    assert _build_refusal(tmp_path, _INTO_A_PARENT, tox=True) == said


@pytest.mark.requires_kb
def test_td_validate_says_so_too():
    assert _validate_refusal(_INTO_A_PARENT) == \
        wires.design_wire_problems(_INTO_A_PARENT, as_tox=True)


@pytest.mark.parametrize("design", [
    {"containers": [{"name": "box", "operators": [_top("a"), _comp([_top("x")])],
                     "connections": [{"from": "a", "to": "c", "to_input": 0}]}]},
    # an operator's own "inputs" list numbers its wires by their place in it
    {"containers": [{"name": "box", "operators": [_top("a"), _comp([_top("x")], inputs=["a"])]}]},
], ids=["to_input", "the operator's own inputs"])
def test_a_numbered_wire_keeps_its_own_sentence(design):
    """A wire that asks for an input by number was refused at every depth already."""
    problems = wires.design_wire_problems(design)
    assert len(problems) == 1 and "no In ops, so it takes no wires" in problems[0]


# ---------------------------------------------------------------------------
# A ``containers`` entry that gives no name (an operator with none is refused: ticket 153)
# ---------------------------------------------------------------------------
def _nameless(**kw):
    return {"type": "base", "family": "COMP", "operators": [_top("x")], **kw}


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_a_component_without_a_name_gets_the_place_a_named_one_gets(tmp_path, tox):
    ops = [_top("a"), _top("b"), _top("d")]
    nameless = {"operators": ops, "containers": [_nameless()]}
    named = {"operators": ops, "containers": [_nameless(name="container")]}
    b1, b2 = _build(tmp_path / "1", nameless, tox), _build(tmp_path / "2", named, tox)
    assert b1._placed == b2._placed
    assert tuple(b1._placed[""]["container"][:2]) != (0, 0)
    assert not [w for w in b1.build_warnings if w.startswith("Advisory")]
    assert node_layout.design_layout(nameless, as_tox=tox) == b1._placed


def test_inside_a_container_too(tmp_path):
    design = {"containers": [{"name": "box", "operators": [_top("a"), _top("d")],
                              "containers": [_nameless()]}]}
    b = _build(tmp_path, design)
    assert [n for n in b._placed["box"]] == ["a", "d", "container"]
    places = [tuple(t[:2]) for t in b._placed["box"].values()]
    assert len(set(places)) == 3
    assert node_layout.design_layout(design) == b._placed


def test_a_position_the_design_gives_is_kept(tmp_path):
    design = {"operators": [_top("a")], "containers": [_nameless(position=[900, -300])]}
    b = _build(tmp_path, design)
    assert tuple(b._placed[""]["container"][:2]) == (900, -300)


# ---------------------------------------------------------------------------
# A component operator that gives no family: both tools refuse it
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def srv():
    import mcp_server
    if not mcp_server.UNIFIED_SYSTEM_ENABLED:
        pytest.skip("validation stack unavailable")
    return mcp_server


def _typed(kind, key="operators", **kw):
    kids = [_top("x")]
    return {"name": "c", "type": kind, key: {"operators": kids} if key == "network" else kids,
            **kw}


@pytest.mark.requires_kb
@pytest.mark.parametrize("key", ["operators", "network", "children"])
@pytest.mark.parametrize("kind", ["container", "base", "geo", "basecomp", "baseComp"])
def test_a_component_with_no_family_is_refused_by_td_validate_and_by_the_build_tool(
        srv, tmp_path, kind, key):
    """The builder class takes it (and writes the children), which is how the ticket came
    to call it a gap. A tool call never gets that far."""
    design = {"operators": [_typed(kind, key)]}
    refusal = _validate_refusal(design)
    assert len(refusal) == 1 and "has no operator family" in refusal[0]
    stopped = srv._type_refusal(design)                   # td_build_project stops here,
    assert stopped["unknown_types"] == [kind]             # in td_validate's sentence
    assert refusal[0] in stopped["message"]
    built = _build(tmp_path, design)
    assert (Path(built.output_dir) / "p.toe.dir" / "project1" / "c" / "x.n").is_file()


@pytest.mark.requires_kb
@pytest.mark.parametrize("op", [
    _typed("container", family="COMP"), _typed("COMP:container"), _typed("containerCOMP"),
    _typed("baseCOMP", "network"), _typed("geometryCOMP", "children")],
    ids=["family", "prefix", "suffix", "baseCOMP", "geometryCOMP"])
def test_with_its_family_both_tools_take_it(srv, tmp_path, op):
    design = {"operators": [op]}
    assert _validate_refusal(design) == []
    assert srv._type_refusal(design) is None
    built = _build(tmp_path, design)
    assert (Path(built.output_dir) / "p.toe.dir" / "project1" / "c" / "x.n").is_file()


# ---------------------------------------------------------------------------
# A wire between two families
# ---------------------------------------------------------------------------
def _stage_errors(design):
    from api.validate import build_validation_stack
    _registry, converter, pipeline = build_validation_stack()
    report = pipeline.validate(converter.from_builder(copy.deepcopy(design)), "p")
    return [e.message for e in report.get_errors()]


@pytest.mark.requires_kb
def test_the_first_wire_into_a_conversion_operator_is_valid_and_written(tmp_path):
    """Ticket 88. td_validate refused it ("Cannot connect CHOP to TOP") and the build
    wrote it, as the parameter that names the source: a difference the known issues
    listed. The logical stage now knows the seven conversion operators."""
    design = {"operators": [{"name": "ch", "type": "noise", "family": "CHOP"},
                            {"name": "t", "type": "chopto", "family": "TOP"}],
              "connections": [{"from": "ch", "to": "t"}]}
    assert wires.design_wire_problems(design) == []
    assert _validate_refusal(design) == []
    assert _stage_errors(design) == []
    built = _build(tmp_path, design)
    root = Path(built.output_dir) / "p.toe.dir" / "project1"
    assert built.wires_written == 1 and built.build_warnings == []
    assert "op('ch')" in (root / "t.parm").read_text(encoding="utf-8")


@pytest.mark.requires_kb
def test_a_wire_that_repeats_a_reference_is_refused_by_td_validate_and_written_by_the_build(
        tmp_path):
    """Pinned, not wanted: docs/KNOWN_ISSUES.md, "A wire between two families". The
    Render TOP wired from its Geometry COMP stays refused by td_validate until the built
    file has been tried in TouchDesigner (ticket 88)."""
    design = {"operators": [{"name": "geo1", "type": "geo", "family": "COMP"},
                            {"name": "cam1", "type": "camera", "family": "COMP"},
                            {"name": "r", "type": "render", "family": "TOP",
                             "parameters": {"geometry": "geo1", "camera": "cam1"}}],
              "connections": [{"from": "geo1", "to": "r"}]}
    assert wires.design_wire_problems(design) == []
    assert _validate_refusal(design) == []
    assert any("Cannot connect COMP to TOP" in message for message in _stage_errors(design))
    built = _build(tmp_path, design)
    root = Path(built.output_dir) / "p.toe.dir" / "project1"
    assert built.wires_written == 1
    [empty] = built.build_warnings       # the Geometry COMP's own (ticket 212), none on the wire
    assert empty.startswith("'geo1' (Geometry COMP) will draw nothing")
    assert "geo1" in (root / "r.parm").read_text(encoding="utf-8")
