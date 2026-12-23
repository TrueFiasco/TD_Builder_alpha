"""Ticket 83: the unknown-parameter-name check does what the owner ruled.

``td_validate``'s semantic stage reports a parameter name the KB does not list for an
operator: "Parameter 'nosuchpar' does not exist for TOP:noise". It reads the ``params``
spelling of a top-level operator of a design and nothing else.

Pull request 148 (ticket 59) handed every other node the builder writes to that stage
with its ``params`` too, so the check ran on every nested operator, on a ``containers``
entry itself and on the top level of a design wrapped in ``network_design``, while its
changelog said it did not. The owner's ruling of 23 December 2026: the check is not
widened until the rebuilt KB, whose parameter lists come from measurement, is the one in
use. Today's lists miss 209 names that exist in TouchDesigner (``pageindex`` and 208
more); widened to every spelling the check refuses 639 of the 669 Track A designs.

  below the top level      no parameter name is reported, whatever it is. The operator
                           TYPE of a nested node is still checked (that part of 148
                           stays).
  at the top level         as before 148: a name under ``params`` the KB does not list
                           is an error, the same name under ``parameters`` is not read.
  custom parameters        a name a COMP declares in ``customPars`` is that COMP's own
                           parameter and never unknown, at the top level (an older
                           fault) or below.

The first part of the file needs no KB: the converter and the semantic stage run on a
registry of four operator types. The tests marked ``requires_kb`` ask the whole
``td_validate`` stack and the tool.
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

from core import custom_pars  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402
from validation.semantic_validator import SemanticValidator  # noqa: E402


class _Registry:
    """Four operator types with a parameter list each, and one renamed parameter."""
    KNOWN = {("TOP", "noise"): {"seed", "period"}, ("TOP", "null"): set(),
             ("COMP", "base"): {"externaltox"}, ("COMP", "container"): {"w", "h"}}
    RENAMED = {("TOP", "noise", "oldseed"): "seed"}

    def validate_operator_type(self, family, type_name):
        return (family.value, type_name) in self.KNOWN

    def get_parameters(self, family, type_name):
        return [types.SimpleNamespace(code=c)
                for c in self.KNOWN.get((family.value, type_name), ())]

    def has_parameter(self, family, type_name, name):
        return name in self.KNOWN.get((family.value, type_name), ())

    def get_operator(self, family, type_name):
        return types.SimpleNamespace(
            current_name=lambda name: self.RENAMED.get((family.value, type_name, name)))

    def get_operators_by_family(self, family):
        return []


def _converter():
    return FormatConverter(registry=_Registry(),
                           component_registry=lambda: {"components": {}, "skipped": []})


def _semantic(design):
    """[(code, location, message)] of the semantic stage for a builder design."""
    report = SemanticValidator(_Registry()).validate(
        _converter().from_builder(copy.deepcopy(design)))
    return [(e.code, e.location, e.message) for e in report.errors + report.warnings]


def _codes(design):
    return [code for code, _where, _message in _semantic(design)]


def _noise(name="n1", **kw):
    return {"name": name, "type": "noise", "family": "TOP", **kw}


def _base(name="b", **kw):
    return {"name": name, "type": "base", "family": "COMP", **kw}


SPEED = [{"name": "Speed", "type": "float", "default": 1}]


def _nested(params):
    """The places below the top level where a node carries ``params``."""
    return {
        "an operator in a containers entry":
            {"containers": [{"name": "box", "operators": [_noise(params=params)]}]},
        "a child of a component (operators)":
            {"operators": [_base(operators=[_noise(params=params)])]},
        "a child of a component (children)":
            {"operators": [_base(children=[_noise(params=params)])]},
        "a child of a component (network.operators)":
            {"operators": [_base(network={"operators": [_noise(params=params)]})]},
        "a grandchild":
            {"operators": [_base(operators=[_base("c", operators=[_noise(params=params)])])]},
        "a containers entry itself":
            {"containers": [{"name": "box", "params": params, "operators": [_noise()]}]},
        "a container inside a container":
            {"containers": [{"name": "box", "containers": [
                {"name": "inner", "params": params, "operators": [_noise()]}]}]},
    }


PLACES = list(_nested({}))
# a made-up name, a name TouchDesigner has and the KB's list lacks, a renamed one
NAMES = ["nosuchpar", "pageindex", "oldseed"]


# ---------------------------------------------------------------------------
# Below the top level: no parameter name is reported
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("place", PLACES)
def test_no_parameter_name_is_reported_below_the_top_level(place, name):
    assert _semantic(_nested({name: 1})[place]) == []


@pytest.mark.parametrize("place", PLACES)
def test_a_nested_node_is_handed_on_without_parameters(place):
    """What the converter keeps of a nested node for the semantic stage: its path and
    type, and no parameter (the stage would look each name up)."""
    network = _converter().from_builder(_nested({"nosuchpar": 1, "seed": 2})[place])
    assert network.nested_operators, "the nested nodes are still kept"
    assert [n["parameters"] for n in network.nested_operators] \
        == [{}] * len(network.nested_operators)


def test_the_type_of_a_nested_node_is_still_checked():
    """That half of pull request 148 stays: a made-up type is an error at every depth."""
    for design in (
            {"operators": [_base(operators=[{"name": "x", "type": "nosuch", "family": "TOP"}])]},
            {"containers": [{"name": "box", "operators": [
                {"name": "x", "type": "nosuch", "family": "TOP"}]}]},
            {"network_design": {"operators": [{"name": "x", "type": "nosuch", "family": "TOP"}]}}):
        assert _codes(design) == ["UNKNOWN_OPERATOR_TYPE"], design


def test_a_declared_custom_parameter_below_the_top_level():
    """The third pinned case. Nothing is reported for it today because no name is; the
    node also carries the names it declares, so the day the check is widened (ticket 59,
    stage 3) a component's own parameter is still not taken for an unknown one."""
    design = {"operators": [_base(operators=[_base("b2", customPars=SPEED,
                                                   params={"Speed": 2})])]}
    assert _semantic(design) == []
    nested = {n["name"]: n for n in _converter().from_builder(design).nested_operators}
    assert nested["b2"]["custom_parameters"] == ["Speed"]
    widened = dict(nested["b2"], parameters={"Speed": 2, "nosuchpar": 1})
    found = SemanticValidator(_Registry())._validate_operator(widened, 0)
    assert [(e.code, e.location) for e in found] \
        == [("UNKNOWN_PARAMETER", "/project1/b/b2.parameters.nosuchpar")]


# ---------------------------------------------------------------------------
# At the top level: as it was before pull request 148
# ---------------------------------------------------------------------------
def test_a_made_up_name_under_params_at_the_top_level_is_an_error():
    assert _semantic({"operators": [_noise(params={"nosuchpar": 1, "seed": 2})]}) == [
        ("UNKNOWN_PARAMETER", "operators[0].parameters.nosuchpar",
         "Parameter 'nosuchpar' does not exist for TOP:noise")]


def test_a_design_in_network_design_is_the_design_itself():
    """Ticket 151: the wrapper is not a level of the design. The operators inside it are
    top-level operators for td_validate as they are for the build, so a name under their
    ``params`` is looked up as it is without the wrapper. (Ticket 83 had listed this
    place among those below the top level, where td_validate then read only types.)"""
    for params in ({"nosuchpar": 1, "seed": 2}, {"oldseed": 1}, {"seed": 2}):
        plain = {"operators": [_noise(params=params)]}
        for wrapped in ({"network_design": plain}, {"network_design": {"network_design": plain}}):
            assert _semantic(wrapped) == _semantic(plain)
            assert _converter().from_builder(wrapped).nested_operators == []
    assert _codes({"network_design": {"operators": [_noise(params={"nosuchpar": 1})]}}) \
        == ["UNKNOWN_PARAMETER"]


def test_a_renamed_name_under_params_at_the_top_level_is_a_warning():
    assert _codes({"operators": [_noise(params={"oldseed": 1})]}) == ["RENAMED_PARAMETER"]


def test_the_parameters_spelling_is_not_read_at_any_depth():
    """Older than 148 and unchanged: only ``params`` is looked up."""
    assert _semantic({"operators": [_noise(parameters={"nosuchpar": 1})]}) == []
    assert _semantic({"operators": [_base(operators=[
        _noise(parameters={"nosuchpar": 1})])]}) == []


def test_the_parent_form_lists_its_operators_at_the_top_level():
    """An operator that names a ``"parent"`` stands in the top-level list, so its
    ``params`` are read as a top-level operator's, as before."""
    design = {"operators": [_base("c"), _noise(parent="c", params={"nosuchpar": 1})]}
    assert _codes(design) == ["UNKNOWN_PARAMETER"]


# ---------------------------------------------------------------------------
# A component's own custom parameters are never unknown
# ---------------------------------------------------------------------------
def test_declared_names():
    assert custom_pars.declared_names(_base(customPars=SPEED)) == {"Speed"}
    assert custom_pars.declared_names(_base(custom_pars=SPEED)) == {"Speed"}
    assert custom_pars.declared_names(_base(customPages=[
        {"name": "Controls", "parameters": SPEED + [{"name": "Tint", "type": "rgb"}]}])) \
        == {"Speed", "Tint", "Tintr", "Tintg", "Tintb"}
    assert custom_pars.declared_names(_base(customPars=[
        {"name": "Pos", "type": "xyz"}, {"name": "Size", "type": "float", "size": 2}])) \
        == {"Pos", "Posx", "Posy", "Posz", "Size", "Size1", "Size2"}
    assert custom_pars.declared_names(_base()) == set()
    assert custom_pars.declared_names(_noise()) == set()


def test_declared_names_of_a_faulty_declaration_are_the_names_as_written():
    """A declaration with a fault is an error of its own (the td_rules stage, and the
    build). Its names are not reported as unknown on top of that."""
    assert custom_pars.declared_names(_base(customPars=[
        {"name": "speed", "type": "float"}, {"name": "Gain", "type": "nosuchstyle"},
        "not a parameter", {"type": "float"}])) == {"speed", "Gain"}
    assert custom_pars.declared_names(_base(customPars="Speed")) == set()
    assert custom_pars.declared_names(_base(customPars=SPEED, customPages=[
        {"name": "P", "parameters": [{"name": "Gain", "type": "float"}]}])) == set()


@pytest.mark.parametrize("key", ["customPars", "custom_pars"])
def test_a_declared_custom_parameter_at_the_top_level_is_not_unknown(key):
    """The older half: 'Parameter 'Speed' does not exist for COMP:base' for a parameter
    the component itself declares, which the build writes."""
    assert _semantic({"operators": [_base(**{key: SPEED}, params={"Speed": 2})]}) == []


def test_each_value_of_a_declared_custom_parameter_is_known():
    tint = [{"name": "Tint", "type": "rgb"}]
    assert _semantic({"operators": [
        _base("b1", customPars=tint, params={"Tintr": 0.5, "Tintg": 0.25}),
        _base("b2", customPars=tint, params={"Tint": [1, 0, 0]}),
        _base("b3", customPages=[{"name": "Look", "parameters": tint}],
              params={"Tintb": 1})]}) == []


def test_a_name_the_component_does_not_declare_is_still_unknown():
    assert _semantic({"operators": [_base(customPars=SPEED, params={"Speed": 2,
                                                                    "Gain": 1})]}) == [
        ("UNKNOWN_PARAMETER", "operators[0].parameters.Gain",
         "Parameter 'Gain' does not exist for COMP:base")]


def test_custom_parameters_on_an_operator_that_is_no_component_declare_nothing():
    """They have no effect there (a warning of the td_rules stage) and the build writes
    ``Speed`` as an ordinary parameter of the Noise TOP, which has none of that name."""
    assert _codes({"operators": [_noise(customPars=SPEED, params={"Speed": 2})]}) \
        == ["UNKNOWN_PARAMETER"]


# ---------------------------------------------------------------------------
# The whole td_validate stack, and the tool
# ---------------------------------------------------------------------------
def _td_validate(design):
    """(valid, [the error messages])."""
    from api.validate import build_validation_stack
    _registry, converter, pipeline = build_validation_stack()
    try:
        network = converter.from_builder(copy.deepcopy(design))
    except DesignError as refused:
        return False, list(refused.problems)
    report = pipeline.validate(network, "t")
    return report.valid, [e.message for stage in report.stages for e in stage.errors]


THREE_NESTED = {
    "a made-up name": _base(operators=[_noise(params={"nosuchpar": 1})]),
    "pageindex": _base(operators=[_noise(params={"pageindex": 1})]),
    "a declared custom parameter": _base(operators=[
        _base("b2", customPars=SPEED, params={"Speed": 2})]),
}


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", list(THREE_NESTED))
def test_td_validate_passes_the_three_nested_cases(case):
    assert _td_validate({"operators": [THREE_NESTED[case]]}) == (True, [])


@pytest.mark.requires_kb
@pytest.mark.parametrize("place", PLACES)
def test_td_validate_passes_a_made_up_name_in_every_nested_place(place):
    valid, errors = _td_validate(_nested({"nosuchpar": 1})[place])
    assert valid and errors == []


@pytest.mark.requires_kb
def test_td_validate_at_the_top_level():
    assert _td_validate({"operators": [_noise(params={"nosuchpar": 1})]}) == (
        False, ["Parameter 'nosuchpar' does not exist for TOP:noise"])
    assert _td_validate({"operators": [_noise(parameters={"nosuchpar": 1})]}) == (True, [])
    assert _td_validate({"operators": [_base(customPars=SPEED, params={"Speed": 2})]}) \
        == (True, [])


@pytest.mark.requires_kb
def test_a_bad_value_of_a_custom_parameter_is_the_one_error():
    """Pull request 148 made td_validate check a custom parameter's value under
    ``params``. The value's own error is all that is said, at the top level and below."""
    bad = _base("b2", customPars=SPEED, params={"Speed": "fast"})
    for design in ({"operators": [bad]}, {"operators": [_base(operators=[bad])]}):
        valid, errors = _td_validate(design)
        assert not valid and len(errors) == 1 and "'Speed'" in errors[0] \
            and "is not a number" in errors[0], errors


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", list(THREE_NESTED))
def test_the_tool_passes_the_three_nested_cases(server, case):
    answer = json.loads(asyncio.run(server.call_tool(
        "td_validate", {"network": {"operators": [copy.deepcopy(THREE_NESTED[case])]}}))[0].text)
    assert answer["valid"] is True and answer["errors"] == [], answer
