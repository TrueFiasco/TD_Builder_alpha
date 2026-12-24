"""An unregistered palette name is refused at every depth, by both tools (ticket 217).

HERMETIC: one registry of one component, the same for td_validate (as the server runs it,
on a registry of three operator types) and for the two builder classes writing into a
temporary folder. No KB, no model, no TouchDesigner.

WHY. ``{"name": "pal", "palette": "nosuchthing"}`` at the top level is refused by both
tools in one sentence, with the nearest names. Inside a component (in ``operators`` or in
``containers``, one level down or two) both builds refuse it in that sentence and
td_validate said the design is valid: its check (validation/component_source_validator.py)
saw the top-level operators only. The warning that parameter values on a palette
reference are not applied had the same reach: every build gives it at every depth,
td_validate only at the top level.
"""
import asyncio
import copy
import json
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
from core.component_registry import (  # noqa: E402
    palette_param_drop_message, unknown_component_message)
from core.format_converter import FormatConverter  # noqa: E402
from validation.component_source_validator import ComponentSourceValidator  # noqa: E402
from validation.pipeline import ValidationPipeline  # noqa: E402


class _Registry:
    """Four operator types and their parameters (a "containers" entry is a Container COMP)."""
    KNOWN = {("TOP", "noise"): {"seed", "period"}, ("TOP", "null"): set(),
             ("COMP", "base"): {"externaltox"}, ("COMP", "container"): {"w", "h"}}

    def validate_operator_type(self, family, type_name):
        return (family.value, type_name) in self.KNOWN

    def get_parameters(self, family, type_name):
        return [types.SimpleNamespace(code=c)
                for c in self.KNOWN.get((family.value, type_name), ())]

    def has_parameter(self, family, type_name, name):
        return name in self.KNOWN.get((family.value, type_name), ())

    def get_operator(self, family, type_name):
        return types.SimpleNamespace(current_name=lambda name: None)

    def get_operators_by_family(self, family):
        return []


# One registered component, ``fader``: one CHOP In op, one CHOP Out op.
COMPONENTS = {"components": {"fader": {
    "source": "project", "tox_path": "tox/fader.tox", "wrapper": False,
    "inner_type": "COMP:base",
    "inputs": [{"index": 0, "in_op": "in1", "family": "CHOP"}],
    "outputs": [{"index": 0, "out_op": "out1", "family": "CHOP"}]}}, "skipped": {}}


@pytest.fixture
def tools(monkeypatch):
    """(td_validate's answer, the build's result) for a design, on one component registry."""
    from meta_agentic.execution import toe_builder_bridge as bridge
    monkeypatch.setattr(bridge, "_PALETTE_COMPONENTS_CACHE", COMPONENTS)
    monkeypatch.setattr(bridge, "_PALETTE_COMPONENTS_CACHE_KEY", None)
    registry = _Registry()
    monkeypatch.setattr(srv, "UNIFIED_SYSTEM_ENABLED", True)
    monkeypatch.setattr(srv, "_converter", FormatConverter(
        registry=registry, component_registry=lambda: COMPONENTS))
    pipeline = ValidationPipeline(registry=registry)
    pipeline.component_source_validator = ComponentSourceValidator(
        component_registry=lambda: COMPONENTS)
    monkeypatch.setattr(srv, "_validator", pipeline)
    return types.SimpleNamespace(validate=_validate, build=_build)


def _validate(design):
    return json.loads(asyncio.run(srv._dispatch_tool(
        "td_validate", {"network": copy.deepcopy(design)}))[0].text)


def _build(design, tmp_path, kind):
    """(the sentence the build stopped with or None, the build's warnings)."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    out = tmp_path / kind
    out.mkdir()
    if kind == "tox":
        builder = ToxBuilder(str(out), verbose=False)
        builder._collapse_tox = lambda name: None
        run = lambda: builder.build_tox(copy.deepcopy(design), "t")  # noqa: E731
    else:
        builder = ToeBuilderBridge(out, verbose=False)
        builder._collapse = lambda name: None
        run = lambda: builder.build_from_design(copy.deepcopy(design), "t")  # noqa: E731
    try:
        run()
    except ValueError as refused:
        return str(refused), list(builder.build_warnings)
    return None, list(builder.build_warnings)


def _pal(name="pal", palette="nosuchthing", **more):
    return {"name": name, "palette": palette, **more}


def _comp(name, inside, **more):
    return {"name": name, "type": "base", "family": "COMP", "operators": inside, **more}


def _noise(name="n"):
    return {"name": name, "type": "noise", "family": "TOP"}


def _place(where, *, palette="nosuchthing", name="pal", **more):
    """The design with a palette reference at ``where``: (design, the path the build gives it)."""
    pal = _pal(name, palette, **more)
    return {
        "at the top level": ({"operators": [_noise(), pal]}, f"/project1/{name}"),
        "one level down, operators": (
            {"operators": [_comp("c", [_noise(), pal])]}, f"/project1/c/{name}"),
        "two levels down, operators": (
            {"operators": [_comp("c", [_comp("d", [pal])])]}, f"/project1/c/d/{name}"),
        "one level down, containers": (
            {"containers": [{"name": "box", "operators": [_noise(), pal]}]},
            f"/project1/box/{name}"),
        "two levels down, containers": (
            {"containers": [{"name": "box", "containers": [
                {"name": "inner", "operators": [pal]}]}]}, f"/project1/box/inner/{name}"),
        "in a component inside a containers entry": (
            {"containers": [{"name": "box", "operators": [_comp("c", [pal])]}]},
            f"/project1/box/c/{name}"),
        "in the parent form": (
            {"operators": [_comp("c", []), dict(pal, parent="c")]}, f"/project1/c/{name}"),
    }[where]


WHERE = ["at the top level", "one level down, operators", "two levels down, operators",
         "one level down, containers", "two levels down, containers",
         "in a component inside a containers entry", "in the parent form"]
NESTED = [w for w in WHERE if w != "at the top level"]
SENTENCE = unknown_component_message("nosuchthing", COMPONENTS, "pal")


@pytest.mark.parametrize("kind", ["tox", "toe"])
@pytest.mark.parametrize("where", WHERE)
def test_every_build_refuses_an_unknown_palette_name_in_one_sentence(tools, tmp_path,
                                                                     where, kind):
    """What td_validate is held to: the builds already refuse it at every depth."""
    design, _path = _place(where)
    refused, _warnings = tools.build(design, tmp_path, kind)
    assert refused == SENTENCE


@pytest.mark.parametrize("where", WHERE)
def test_td_validate_refuses_it_at_every_depth_in_the_build_s_sentence(tools, where):
    design, _path = _place(where)
    answer = tools.validate(design)
    assert answer["valid"] is False
    assert [e["message"] for e in answer["errors"]] == [SENTENCE]


@pytest.mark.parametrize("where", NESTED)
def test_td_validate_says_the_component_s_path(tools, where):
    """Inside a component the name alone does not say which one: the location is the path
    the build gives the component, in the form td_validate gives every nested finding
    (ticket 144)."""
    design, path = _place(where)
    errors = tools.validate(design)["errors"]
    assert [e.get("location") for e in errors] == [path]


def test_one_error_for_each_unknown_component(tools):
    """Two unknown names in one component, and one more in another: three errors, one for
    each, each naming its own component; a wire to one of them adds none."""
    design = {"operators": [
        _comp("c", [_pal("pal"), _pal("pal2", "nosuch2"), _noise("m")],
              connections=[{"from": "pal", "to": "m"}]),
        _comp("d", [_pal("pal3", "nosuch3")])]}
    answer = tools.validate(design)
    assert answer["valid"] is False
    assert sorted(e["message"] for e in answer["errors"]) == sorted([
        SENTENCE,
        unknown_component_message("nosuch2", COMPONENTS, "pal2"),
        unknown_component_message("nosuch3", COMPONENTS, "pal3")])


@pytest.mark.parametrize("where", WHERE)
def test_a_registered_name_is_valid_at_every_depth(tools, tmp_path, where):
    """The guard: a name the registry has is no error, for either tool."""
    design, _path = _place(where, palette="fader")
    assert tools.validate(design)["valid"] is True
    assert tools.build(design, tmp_path, "tox")[0] is None


DROPPED = palette_param_drop_message("fader", "pal", ["Gain"])


@pytest.mark.parametrize("where", WHERE)
def test_dropped_parameter_values_are_said_where_the_build_says_them(tools, tmp_path, where):
    """Parameter values on a palette reference are not applied: every build says so at
    every depth, and td_validate says the same sentence, once, as a warning."""
    design, _path = _place(where, palette="fader", parameters={"Gain": 2})
    for kind in ("tox", "toe"):
        refused, warnings = tools.build(design, tmp_path, kind)
        assert refused is None and warnings.count(DROPPED) == 1, (kind, refused, warnings)
    answer = tools.validate(design)
    assert answer["valid"] is True, answer["errors"]
    assert [w["message"] for w in answer["warnings"]].count(DROPPED) == 1


@pytest.mark.parametrize("where", [w for w in NESTED if w != "in the parent form"])
def test_the_component_stage_reads_a_builder_dict_the_same_way(where):
    """Given the builder's dict instead of the converted network (as its own tests give it),
    the component-wiring stage finds the same palette references at the same paths."""
    design, path = _place(where)
    report = ComponentSourceValidator(component_registry=lambda: COMPONENTS).validate(
        copy.deepcopy(design))
    assert [(e.code, e.message, e.location) for e in report.errors] == [
        ("UNKNOWN_COMPONENT", SENTENCE, path)]
    design, path = _place(where, palette="fader", parameters={"Gain": 2})
    report = ComponentSourceValidator(component_registry=lambda: COMPONENTS).validate(
        copy.deepcopy(design))
    assert report.errors == []
    assert [(w.message, w.location) for w in report.warnings] == [(DROPPED, path)]
