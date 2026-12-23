"""Ticket 144: ``td_validate``'s answer says where an error is.

For an operator inside a component whose type does not exist, the tool answered

    {"stage": "semantic", "message": "Operator type 'TOP:nosuchthing' does not exist",
     "severity": "error"}

with no name and no path, also with ``"verbose": true``. ``td_build_project`` says
``Operator type 'TOP:nosuchthing' does not exist (/project1/c/n1.type).`` for the same
design. The validator's error object holds that place (``ValidationError.location``); the
tool dropped it when it shortened the error to three fields.

Now every error and warning of the answer carries the validator's location as a field of
its own, ``"location"``. The message is the validator's, unchanged. A finding for which
the validator has no location has no such field.

No KB is needed: the tool runs here on a registry of four operator types.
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
from core.format_converter import FormatConverter  # noqa: E402
from core.models import ValidationError  # noqa: E402
from validation.pipeline import ValidationPipeline  # noqa: E402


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


class _Tool:
    """``td_validate`` and the type check of ``td_build_project`` as the server runs
    them, on the small registry."""

    def __init__(self, monkeypatch):
        registry = _Registry()
        self.converter = FormatConverter(
            registry=registry, component_registry=lambda: {"components": {}, "skipped": []})
        self.pipeline = ValidationPipeline(registry=registry)
        monkeypatch.setattr(srv, "UNIFIED_SYSTEM_ENABLED", True)
        monkeypatch.setattr(srv, "_converter", self.converter)
        monkeypatch.setattr(srv, "_validator", self.pipeline)

    def validate(self, design, **more):
        """The answer of the tool."""
        text = asyncio.run(srv._dispatch_tool(
            "td_validate", {"network": copy.deepcopy(design), **more}))[0].text
        return json.loads(text)

    def size(self, design):
        """The answer's size in bytes, as the server's budgets measure one."""
        text = asyncio.run(srv._dispatch_tool(
            "td_validate", {"network": copy.deepcopy(design)}))[0].text
        return len(text.encode("utf-8"))

    def report(self, design):
        """What the validator itself reports: its error objects."""
        return self.pipeline.validate(self.converter.from_builder(copy.deepcopy(design)),
                                      "network")

    def build_refusal(self, design):
        """The sentence td_build_project refuses the design's operator types with."""
        return srv._type_refusal(copy.deepcopy(design))["message"]


@pytest.fixture
def tool(monkeypatch):
    return _Tool(monkeypatch)


def _op(name, type_name="noise", family="TOP", **more):
    return {"name": name, "type": type_name, "family": family, **more}


# The design of the ticket: an operator of a made-up type inside a component.
NESTED = {"operators": [_op("c", "base", "COMP", operators=[_op("n1", "nosuchthing")])]}
NO_SUCH_TYPE = "Operator type 'TOP:nosuchthing' does not exist"


# ---------------------------------------------------------------------------
# The measured case
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("verbose", [False, True])
def test_a_nested_unknown_type_says_where(tool, verbose):
    answer = tool.validate(NESTED, verbose=verbose)
    assert answer["errors"] == [{"stage": "semantic", "message": NO_SUCH_TYPE,
                                 "severity": "error", "location": "/project1/c/n1.type"}]
    assert answer["valid"] is False and answer["total_errors"] == 1


TYPE_FAULTS = {
    "inside a component": NESTED,
    "at the top level, the second operator":
        {"operators": [_op("a"), _op("n1", "nosuchthing")]},
    "in a containers entry":
        {"containers": [{"name": "box", "operators": [_op("n1", "nosuchthing")]}]},
    "a grandchild":
        {"operators": [_op("c", "base", "COMP", operators=[
            _op("d", "base", "COMP", operators=[_op("n1", "nosuchthing")])])]},
    "at the top level and inside a component":
        {"operators": [_op("a", "nosuch"),
                       _op("c", "base", "COMP", operators=[_op("n1", "nosuchthing")])]},
}


@pytest.mark.parametrize("place", list(TYPE_FAULTS))
def test_the_location_is_the_place_td_build_project_names(tool, place):
    """One form for both tools: what td_build_project writes in brackets after the
    sentence is what td_validate gives as ``location``."""
    design = TYPE_FAULTS[place]
    errors = tool.validate(design)["errors"]
    assert errors and all(e["location"] for e in errors)
    refusal = tool.build_refusal(design)
    for error in errors:
        assert f"{error['message']} ({error['location']})." in refusal


# ---------------------------------------------------------------------------
# No location in the validator: no field
# ---------------------------------------------------------------------------
def _finding(**more):
    return ValidationError(code="X", stage="logical", severity="error", message="Wrong.",
                           **more)


def test_a_finding_without_a_location_has_no_such_field():
    three = {"stage": "logical", "message": "Wrong.", "severity": "error"}
    assert srv._validate_finding(_finding()) == three
    assert srv._validate_finding(_finding(location=None)) == three
    assert srv._validate_finding(_finding(location="")) == three      # not an empty field
    assert srv._validate_finding(_finding(location="connections[2]")) == {
        **three, "location": "connections[2]"}


def test_a_design_that_cannot_be_read_has_no_location_field(tool):
    """The reader's own sentences name the node; the validator has no location for them."""
    answer = tool.validate({"operators": [{"name": "n1"}]})
    assert answer["valid"] is False and answer["errors"]
    for error in answer["errors"]:
        assert set(error) == {"stage", "message", "severity"}
        assert "operators[0] ('n1')" in error["message"]


# ---------------------------------------------------------------------------
# Every finding of every stage: the validator's own, plus its location
# ---------------------------------------------------------------------------
DESIGNS = {
    "valid": {"operators": [_op("a"), _op("b", "null")],
              "connections": [{"from": "a", "to": "b"}]},
    "an unknown type inside a component": NESTED,
    "an unknown parameter at the top level":
        {"operators": [_op("n1", params={"nosuchpar": 1})]},
    "a renamed parameter (a warning)":
        {"operators": [_op("n1", params={"oldseed": 1})]},
    "a wire to a node that is not there":
        {"operators": [_op("n1")], "connections": [{"from": "n1", "to": "ghost"}]},
    "a name with a space, and a mode that is none":
        {"operators": [_op("n 1")], "meta": {"mode": "weird"}},
    "several faults at once":
        {"operators": [_op("a", "nosuch", params={"x": 1}), _op("n1", params={"nosuchpar": 1}),
                       _op("c", "base", "COMP", operators=[_op("n1", "nosuchthing")])],
         "connections": [{"from": "a", "to": "ghost"}]},
}


@pytest.mark.parametrize("name", list(DESIGNS))
def test_stage_message_and_severity_are_the_validator_s_and_nothing_else_is_added(tool, name):
    """The message texts do not move: each finding is the validator's stage, message and
    severity, in its order, and the one field more is its location."""
    design = DESIGNS[name]
    answer, report = tool.validate(design), tool.report(design)
    for said, found in ((answer["errors"], report.get_errors()),
                        (answer["warnings"], report.get_warnings())):
        assert [{k: v for k, v in s.items() if k != "location"} for s in said] == [
            {"stage": f.stage, "message": f.message, "severity": f.severity} for f in found]
        assert [s.get("location") for s in said] == [f.location or None for f in found]
        assert all("location" not in s or s["location"] for s in said)
    assert (answer["valid"], answer["total_errors"], answer["total_warnings"]) == (
        report.valid, report.total_errors, report.total_warnings)


def test_the_designs_above_reach_four_stages_and_a_warning(tool):
    """So the test above is not about the semantic stage alone."""
    stages, warnings = set(), 0
    for design in DESIGNS.values():
        answer = tool.validate(design)
        stages |= {e["stage"] for e in answer["errors"] + answer["warnings"]}
        warnings += len(answer["warnings"])
    assert {"schema", "semantic", "reference", "td_rules"} <= stages
    assert warnings >= 1
    assert tool.validate(DESIGNS["valid"])["errors"] == []


def test_a_warning_says_where_too(tool):
    warnings = tool.validate(DESIGNS["a renamed parameter (a warning)"])["warnings"]
    assert [w["location"] for w in warnings if w["stage"] == "semantic"] == [
        "operators[0].parameters.oldseed"]


# ---------------------------------------------------------------------------
# The answer's size
# ---------------------------------------------------------------------------
def _forty_wrong():
    """Forty operators in four components, each of a type that does not exist."""
    return {"operators": [
        _op(f"comp{c}", "base", "COMP",
            operators=[_op(f"operator{c}_{i}", "nosuchthing") for i in range(10)])
        for c in range(4)]}


def test_forty_errors_with_their_places_stay_under_the_answer_budget(tool):
    """The places make the answer longer. Measured with KB 0.2.2 for ticket 144: this
    design takes 6,205 bytes (4,285 before), and an answer of this kind stays under the
    24,576-byte budget up to 159 errors (233 before). td_validate does not cut it."""
    design = _forty_wrong()
    answer = tool.validate(design)
    assert answer["total_errors"] == 40
    assert all(e["location"].startswith("/project1/comp") for e in answer["errors"])
    assert tool.size(design) < srv.ANSWER_MAX_BYTES / 2
