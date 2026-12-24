"""Ticket 157: the place of a wire is the place the caller wrote it.

``td_validate`` says where a finding is (``"location"``). For a wire it counted the
validator's own list, which holds the wires written on operators (``"inputs": [...]``)
before the ones in the design's ``connections``. With two operators that name their
input and one connection, the fault in that one connection was called
``connections[2].to``: an entry the design does not have.

Now the place is the caller's:

    connections[N].from / .to       N counted in the design's own list
    operators[K].inputs[M]          a wire written on an operator (an entry of "inputs"
                                    names one operator, so there is no .from / .to)
    /project1/c.connections[N].to   the same two inside a component, by its path, as an
    /project1/c/b.inputs[M]         operator's type is (/project1/c/n1.type)

``td_build_project`` writes the same place in brackets after its sentence. Both read it
from ``core/wires.py``.

No KB is needed: ``td_validate`` runs on a registry of a few operator types, and the
collapse step of a build, which needs TouchDesigner's file tool, is a placeholder file.
"""
import asyncio
import copy
import json
import re
import sys
import types
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

import mcp_server as srv  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from validation.pipeline import ValidationPipeline  # noqa: E402


class _Registry:
    KNOWN = {("TOP", "noise"), ("TOP", "null"), ("CHOP", "noise"), ("COMP", "base"),
             ("TOP", "glsl"), ("DAT", "text"), ("TOP", "in"), ("TOP", "out")}

    def validate_operator_type(self, family, type_name):
        return (family.value, type_name) in self.KNOWN

    def get_parameters(self, family, type_name):
        return []

    def has_parameter(self, family, type_name, name):
        return True

    def get_operator(self, family, type_name):
        return types.SimpleNamespace(current_name=lambda name: None)

    def get_operators_by_family(self, family):
        return []


def _components(**specs):
    """A component registry as the tools read one: a palette component per name, with the
    In and Out ops given."""
    return {"components": {
        name: {"source": "project", "tox_path": f"tox/{name}.tox", "wrapper": False,
               "inner_type": "COMP:base",
               "inputs": [{"index": i, "in_op": n, "family": "TOP"} for i, n in enumerate(ins)],
               "outputs": [{"index": i, "out_op": n, "family": "TOP"} for i, n in enumerate(outs)],
               "harvest": {"method": "offline_manifest"}}
        for name, (ins, outs) in specs.items()}, "skipped": []}


REGISTERED = _components(two=(["in1", "in2"], ["out1", "out2"]), closed=([], []))


class _Tools:
    """Both tools as the server runs them, on the small registries."""

    def __init__(self, monkeypatch, out_dir):
        registry = _Registry()
        pipeline = ValidationPipeline(registry=registry)
        from meta_agentic.execution import toe_builder_bridge as bridge
        monkeypatch.setattr(bridge, "_load_palette_components", lambda: REGISTERED)
        monkeypatch.setattr(srv, "UNIFIED_SYSTEM_ENABLED", True)
        monkeypatch.setattr(srv, "_converter", FormatConverter(
            registry=registry, component_registry=lambda: REGISTERED))
        monkeypatch.setattr(srv, "_validator", pipeline)

        def placeholder(ext):
            def collapse(self, name):
                path = Path(self.output_dir) / f"{name}.{ext}"
                path.write_bytes(b"placeholder for a collapsed file " * 4)
                return path
            return collapse
        monkeypatch.setattr(ToxBuilder, "_collapse_tox", placeholder("tox"))
        monkeypatch.setattr(ToeBuilderBridge, "_collapse", placeholder("toe"))
        self.out_dir = out_dir

    def _ask(self, tool, **arguments):
        return json.loads(asyncio.run(srv._dispatch_tool(tool, arguments))[0].text)

    def places(self, design):
        """[(message, location)] of td_validate's errors."""
        answer = self._ask("td_validate", network=copy.deepcopy(design))
        return [(e["message"], e.get("location")) for e in answer["errors"]]

    def build(self, design, mode="toe"):
        return self._ask("td_build_project", network_design=copy.deepcopy(design),
                         project_name="p", output_dir=str(self.out_dir / mode), mode=mode)


@pytest.fixture
def tools(monkeypatch, tmp_path):
    return _Tools(monkeypatch, tmp_path)


def _op(name, inputs=None, type_name="null", family="TOP", **more):
    node = {"name": name, "type": type_name, "family": family, **more}
    if inputs is not None:
        node["inputs"] = inputs
    return node


def _wire(src, dst, **more):
    return {"from": src, "to": dst, **more}


# The four designs of the ticket: (operators, connections or None, the missing operator's
# path below its component, which end it is, the place at the top level, the same place
# inside a component).
FOUR = {
    "two connections, no inputs": (
        [_op("a"), _op("b")], [_wire("a", "b"), _wire("a", "zzz")],
        "target", "connections[1].to", "/project1/c.connections[1].to"),
    "two inputs and one connection": (
        [_op("a"), _op("b", ["a"]), _op("c1", ["b"])], [_wire("a", "zzz")],
        "target", "connections[0].to", "/project1/c.connections[0].to"),
    "three inputs and two connections": (
        [_op("a"), _op("b", ["a"]), _op("c1", ["b"]), _op("d", ["c1"]), _op("e")],
        [_wire("d", "e"), _wire("a", "zzz")],
        "target", "connections[1].to", "/project1/c.connections[1].to"),
    "an input that names nothing": (
        [_op("a"), _op("b", ["zzz"])], None,
        "source", "operators[1].inputs[0]", "/project1/c/b.inputs[0]"),
}


def _lost(wire, name, scope, there):
    """What both tools say of a wire whose target is not there (ticket 153)."""
    return (f"Connection {wire}: the target '{name}' names no operator inside '{scope}', so "
            f"TouchDesigner would drop the wire. Operators there: {there}.")


def _flat(ops, conns):
    return {"operators": ops, **({} if conns is None else {"connections": conns})}


def _nested(ops, conns):
    """The same operators and wires inside a component, beside an operator that shifts
    the component's own number."""
    return {"operators": [_op("first"), _op("c", type_name="base", family="COMP",
                                            **_flat(ops, conns))]}


# ---------------------------------------------------------------------------
# The four designs, at the top level
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", list(FOUR))
def test_the_place_is_the_entry_the_caller_wrote(tools, name):
    ops, conns, end, place, _inside = FOUR[name]
    ((message, location),) = tools.places(_flat(ops, conns))
    assert f": the {end} 'zzz' names no operator at the top level" in message
    assert location == place


@pytest.mark.parametrize("mode", ["toe", "tox"])
@pytest.mark.parametrize("name", list(FOUR))
def test_the_build_names_the_same_place(tools, name, mode):
    ops, conns, _end, place, _inside = FOUR[name]
    answer = tools.build(_flat(ops, conns), mode)
    assert answer["status"] == "ERROR" and f"({place})" in answer["message"], answer["message"]


# ---------------------------------------------------------------------------
# The four designs, inside a component
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", list(FOUR))
def test_the_place_inside_a_component_is_its_path(tools, name):
    ops, conns, end, _place, inside = FOUR[name]
    ((message, location),) = tools.places(_nested(ops, conns))
    assert f": the {end} 'zzz' names no operator inside 'c'" in message
    assert location == inside


@pytest.mark.parametrize("mode", ["toe", "tox"])
@pytest.mark.parametrize("name", list(FOUR))
def test_the_build_names_the_same_place_inside_a_component(tools, name, mode):
    ops, conns, _end, _place, inside = FOUR[name]
    answer = tools.build(_nested(ops, conns), mode)
    assert answer["status"] == "ERROR" and f"({inside})" in answer["message"], answer["message"]


def test_two_components_deep(tools):
    inner = _op("d", type_name="base", family="COMP",
                operators=[_op("a"), _op("b", ["a"])], connections=[_wire("a", "zzz")])
    design = {"operators": [_op("c", type_name="base", family="COMP", operators=[inner])]}
    assert tools.places(design) == [
        (_lost("'a' -> 'zzz'", "zzz", "c/d", ["a", "b"]), "/project1/c/d.connections[0].to")]
    assert "(/project1/c/d.connections[0].to)" in tools.build(design)["message"]


def test_a_source_above_the_component_does_not_hide_its_target(tools):
    design = _nested([_op("a")], [_wire("../first", "zzz")])
    assert tools.places(design) == [
        (_lost("'../first' -> 'zzz'", "zzz", "c", ["a"]), "/project1/c.connections[0].to")]
    assert "(/project1/c.connections[0].to)" in tools.build(design)["message"]


def test_both_tools_take_the_root_from_the_design(tools):
    design = {"meta": {"root_comp": "show"}, **_nested([_op("a")], [_wire("a", "zzz")])}
    assert tools.places(design) == [
        (_lost("'a' -> 'zzz'", "zzz", "c", ["a"]), "/show/c.connections[0].to")]
    assert "(/show/c.connections[0].to)" in tools.build(design)["message"]


# ---------------------------------------------------------------------------
# Which entry of "inputs"
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("inputs,entry", [
    (["a", "zzz"], 1),
    ([None, "zzz"], 1),                                              # null: an empty input
    ([{"src": "a", "index": 1}, {"src": "zzz", "index": 0}], 1),     # the entry, not the input
    ([{"src": "zzz", "index": 1}, {"src": "a", "index": 0}], 0),
])
def test_an_input_is_counted_in_its_own_list(tools, inputs, entry):
    ops = [_op("a"), _op("b", inputs, type_name="glsl")]
    ((_message, location),) = tools.places(_flat(ops, None))
    assert location == f"operators[1].inputs[{entry}]"
    assert f"({location})" in tools.build(_flat(ops, None))["message"]


def test_inputs_given_in_a_containers_entry_are_named_there(tools):
    """A component the design describes twice is one node to both tools; the place stays
    the one the caller wrote."""
    design = {"operators": [_op("a"), _op("fx", type_name="base", family="COMP")],
              "containers": [{"name": "k", "type": "base", "operators": [_op("n")]},
                             {"name": "fx", "inputs": ["zzz"],
                              "operators": [_op("in1", type_name="in")]}]}
    located = [place for message, place in tools.places(design) if "zzz" in message]
    assert located == ["containers[1].inputs[0]"]
    assert "(containers[1].inputs[0])" in tools.build(design)["message"]


def test_a_wire_written_beside_its_component_is_named_there(tools):
    """Both ends inside ``c``, the wire in the design's own list: one finding, its place
    the entry of that list."""
    design = {"operators": [_op("x"), _op("y", ["x"]),
                            _op("c", type_name="base", family="COMP", operators=[_op("a")])],
              "connections": [_wire("c/a", "c/zzz")]}
    assert tools.places(design) == [
        (_lost("'c/a' -> 'c/zzz'", "zzz", "c", ["a"]), "connections[0].to")]
    assert "(connections[0].to)" in tools.build(design)["message"]


# ---------------------------------------------------------------------------
# The other findings that point at a wire
# ---------------------------------------------------------------------------
_SHIFT = [_op("s1"), _op("s2", ["s1"]), _op("s3", ["s2"])]    # two wires written on operators

COMPONENT_WIRES = {
    "an In op the component does not have": (
        [_op("fx", palette="two", type_name="base", family="COMP")],
        [_wire("s1", "fx/nosuch")], "has no in op named 'nosuch'", "connections[0].to"),
    "which In op is not said": (
        [_op("fx", palette="two", type_name="base", family="COMP"), _op("t")],
        [_wire("s3", "t"), _wire("s1", "fx")], "has 2 in ops", "connections[1].to"),
    "a component with no In ops": (
        [_op("fx", palette="closed", type_name="base", family="COMP")],
        [_wire("s1", "fx")], "contains no in operators", "connections[0].to"),
    "an Out op the component does not have": (
        [_op("fx", palette="two", type_name="base", family="COMP"), _op("t")],
        [_wire("fx/nosuch", "t")], "has no out op named 'nosuch'", "connections[0].from"),
    "which Out op is not said": (
        [_op("fx", palette="two", type_name="base", family="COMP"), _op("t")],
        [_wire("fx", "t")], "2 out ops", "connections[0].from"),
    "which Out op is not said, on an operator": (
        [_op("fx", palette="two", type_name="base", family="COMP"), _op("t", ["fx"])],
        [], "2 out ops", "operators[4].inputs[0]"),
    "which In op is not said, on the component": (
        [_op("fx", [{"src": "s1"}], palette="two", type_name="base", family="COMP")],
        [], "has 2 in ops", "operators[3].inputs[0]"),
}


@pytest.mark.parametrize("name", list(COMPONENT_WIRES))
def test_a_component_s_wires_are_named_where_they_are_written(tools, name):
    more, conns, words, place = COMPONENT_WIRES[name]
    design = {"operators": _SHIFT + more, "connections": conns}
    located = [at for message, at in tools.places(design) if words in message]
    assert located == [place]
    answer = tools.build(design)["message"]
    assert words in answer and f"({place})" in answer, answer


@pytest.mark.parametrize("ops,conns,place", [
    ([_op("k", type_name="noise", family="CHOP"), _op("t")], [_wire("k", "t")], "connections[0]"),
    ([_op("k", type_name="noise", family="CHOP"), _op("t", ["k"])], [], "operators[4].inputs[0]"),
])
def test_a_wire_between_two_families_is_named_where_it_is_written(tools, ops, conns, place):
    design = {"operators": _SHIFT + ops, "connections": conns}
    (said, at), = tools.places(design)
    assert said.startswith("Cannot connect CHOP to TOP: 'k' (CHOP) feeds 't' (TOP).")
    assert at == place and f"({place})" in tools.build(design)["message"]


# ---------------------------------------------------------------------------
# What must not change
# ---------------------------------------------------------------------------
SOUND = {
    "wires in both places": _flat([_op("a"), _op("b", ["a"]), _op("t")], [_wire("b", "t")]),
    "the same inside a component": _nested(
        [_op("a"), _op("b", ["a"]), _op("t")], [_wire("b", "t")]),
    "a leading scope name and a slash": _nested(
        [_op("a"), _op("b"), _op("t")], [_wire("c/a", "c/b"), _wire("/b", "t")]),
    "a source by way of the level above": _nested([_op("a"), _op("b", ["../c/a"])], None),
    "a helper DAT the build docks": _nested(
        [_op("g", type_name="glsl"), _op("t", ["g_pixel"], type_name="text", family="DAT")], None),
    "a component inside a component": {"operators": [_op(
        "c", type_name="base", family="COMP",
        operators=[_op("a"), _op("t"),
                   _op("d", type_name="base", family="COMP",
                       operators=[_op("in1", type_name="in"), _op("out1", ["in1"], type_name="out")])],
        connections=[_wire("a", "d/in1"), _wire("d/out1", "t")])]},
}


@pytest.mark.parametrize("name", list(SOUND))
def test_a_wire_that_is_there_is_no_finding(tools, name):
    located = [m for m, _place in tools.places(SOUND[name]) if m.startswith("Connection ")]
    assert located == []
    answer = tools.build(SOUND[name])
    assert answer["status"] == "SUCCESS", answer.get("message")


def test_a_design_with_no_wires_on_operators_keeps_its_places(tools):
    design = _flat([_op("a")], [_wire("a", "y1"), _wire("y2", "a"), _wire("a", "y3")])
    assert [place for _m, place in tools.places(design)] == [
        "connections[0].to", "connections[1].from", "connections[2].to"]


def test_the_build_names_each_wire_it_lists(tools):
    """Several wires that could not be written: each with its own place beside it."""
    design = _flat([_op("a"), _op("b", ["a"])], [_wire("a", "y1"), _wire("b", "y2")])
    message = tools.build(design)["message"]
    assert re.findall(r"'(\w+)' -> '(\w+)':.*?\(([^)]*)\)", message) == [
        ("a", "y1", "connections[0].to"), ("b", "y2", "connections[1].to")]
