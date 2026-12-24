"""Tickets 144 and 150: ``td_validate``'s answer says where an error is, and a very long
list of findings stops at the answer budget.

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

Ticket 150. The answer had no stop: 400 operators of a made-up type answered with 62 KB,
where a session reads 24,576 bytes whole and the client cuts the rest in the middle. Now
the lists hold the findings that fit the answer budget, errors before warnings, and
``not_listed`` says how many more there are of each. ``valid``, the totals and the stage
results are the real ones. An answer under the budget is byte for byte what it was. The
command line's ``--json`` shapes a finding with the same function, so it says where too;
it writes to a terminal or a file and lists every finding.

Ticket 169. The answer for a design that cannot be read kept a stop of its own, 50
sentences: 80 wrong wires into a component with 24 In ops answered with 32,415 bytes and
left 30 of them out without a word. It now stops where every other answer does.

Ticket 181. For a design refused before its checks the command line printed no JSON with
``--json``, only a sentence on the error channel. It now prints the tool's answer.

No KB is needed: the tool runs here on a registry of four operator types.
"""
import asyncio
import copy
import importlib
import json
import re
import runpy
import subprocess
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
from api import validate as seam  # noqa: E402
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

    def text(self, design, **more):
        """The answer of the tool as it is sent."""
        return asyncio.run(srv._dispatch_tool(
            "td_validate", {"network": copy.deepcopy(design), **more}))[0].text

    def validate(self, design, **more):
        """The answer of the tool."""
        return json.loads(self.text(design, **more))

    def size(self, design, **more):
        """The answer's size in bytes."""
        return len(self.text(design, **more).encode("utf-8"))

    def command_line(self, design, tmp_path, monkeypatch, capsys, *flags):
        """What ``td_validate.py <file> --json`` prints, and its exit code."""
        cli = importlib.import_module("cli.td_validate")
        monkeypatch.setattr(cli, "build_validation_stack",
                            lambda: (None, self.converter, self.pipeline))
        path = tmp_path / "design.json"
        path.write_text(json.dumps(design), encoding="utf-8")
        monkeypatch.setattr(sys, "argv", ["td_validate.py", str(path), "--json", *flags])
        capsys.readouterr()
        code = cli.main()
        return json.loads(capsys.readouterr().out), code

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


def test_a_refusal_of_table_data_has_the_fields_of_a_finding_without_a_location(tool):
    """Ticket 88's refusal (one table with two different sets of rows) is a sentence the
    tool writes itself, before the validator runs: no validator finding, so no location.
    Its one error is written by hand; this holds it to the shape of a finding."""
    design = {"operators": [_op("a")], "table_data": {"t": [["1"]]}}
    answer = json.loads(asyncio.run(srv._dispatch_tool(
        "td_validate", {"network": design, "table_data": {"t": [["2"]]}}))[0].text)
    assert (answer["valid"], answer["total_errors"], answer["warnings"]) == (False, 1, [])
    (error,) = answer["errors"]
    assert "'t' gets its rows twice" in error["message"]
    said = seam.validate_finding(ValidationError(
        code="TABLE_DATA", stage=error["stage"], severity=error["severity"],
        message=error["message"]))
    assert error == said and "location" not in error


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
    "uniforms that are none, and a mode that is none":
        {"operators": [_op("n1", "glsl", uniforms="speed")], "meta": {"mode": "weird"}},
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
# The answer's size (ticket 150)
# ---------------------------------------------------------------------------
def _wrong(count, renamed=0):
    """``count`` operators of a type that does not exist, ten to a component (an error
    each), and ``renamed`` top-level operators with a renamed parameter (a warning each)."""
    comps = [_op(f"comp{c}", "base", "COMP", operators=[
        _op(f"operator{c}_{i}", "nosuchthing") for i in range(min(10, count - 10 * c))])
        for c in range(-(-count // 10))]
    return {"operators": comps + [_op(f"old{i}", params={"oldseed": 1}) for i in range(renamed)]}


def _former(report, verbose=False):
    """The answer as td_validate gave it before it had a stop: every finding."""
    answer = {
        "valid": report.valid, "total_errors": report.total_errors,
        "total_warnings": report.total_warnings,
        "errors": [srv._validate_finding(e) for e in report.get_errors()],
        "warnings": [srv._validate_finding(w) for w in report.get_warnings()]}
    if verbose:
        answer["stages"] = {s.stage: {"passed": s.status == "PASS", "errors": len(s.errors),
                                      "warnings": len(s.warnings)} for s in report.stages}
    return answer


def test_forty_errors_with_their_places_stay_under_the_answer_budget(tool):
    """The places make the answer longer. Measured with KB 0.2.2 for ticket 144: this
    design takes 6,205 bytes (4,285 before), and an answer of this kind stays under the
    24,576-byte budget up to 159 errors (233 before)."""
    design = _wrong(40)
    answer = tool.validate(design)
    assert answer["total_errors"] == 40 and len(answer["errors"]) == 40
    assert all(e["location"].startswith("/project1/comp") for e in answer["errors"])
    assert tool.size(design) < srv.ANSWER_MAX_BYTES / 2


@pytest.mark.parametrize("verbose", [False, True])
def test_four_hundred_unknown_types_answer_under_the_budget_and_say_how_many_are_left(
        tool, verbose):
    design = _wrong(400)
    report = tool.report(design)
    whole = _former(report, verbose)
    assert len(json.dumps(whole)) > 2 * srv.ANSWER_MAX_BYTES     # 62 KB before the stop

    answer = tool.validate(design, verbose=verbose)
    assert tool.size(design, verbose=verbose) <= srv.ANSWER_MAX_BYTES
    # What says how the design stands is whole and true.
    assert answer["valid"] is False
    assert (answer["total_errors"], answer["total_warnings"]) == (400, 0)
    assert answer.get("stages") == whole.get("stages")
    # The list is the validator's, from its start, and the rest is counted.
    listed = len(answer["errors"])
    assert 100 < listed < 400
    assert answer["errors"] == whole["errors"][:listed]
    assert answer["not_listed"]["errors"] == 400 - listed
    assert answer["not_listed"]["warnings"] == 0
    note = answer["not_listed"]["note"]
    assert str(srv.ANSWER_MAX_BYTES) in note and "td_validate again" in note
    # No room is wasted: one finding more would not fit.
    room = srv.ANSWER_MAX_BYTES - tool.size(design, verbose=verbose)
    assert room < 2 * len(json.dumps(whole["errors"][listed]))


@pytest.mark.parametrize("verbose", [False, True])
@pytest.mark.parametrize("name", list(DESIGNS) + ["150 unknown types"])
def test_an_answer_under_the_budget_is_byte_for_byte_what_it_was(tool, name, verbose):
    design = _wrong(150) if name == "150 unknown types" else DESIGNS[name]
    text = tool.text(design, verbose=verbose)
    assert text == json.dumps(_former(tool.report(design), verbose))
    assert "not_listed" not in json.loads(text)


def test_errors_come_before_warnings(tool, monkeypatch):
    monkeypatch.setattr(srv, "ANSWER_MAX_BYTES", 6000)
    # More errors than fit: no warning is listed, and every warning is counted.
    answer = tool.validate(_wrong(100, renamed=30))
    assert (answer["total_errors"], answer["total_warnings"]) == (100, 30)
    assert 0 < len(answer["errors"]) < 100 and answer["warnings"] == []
    assert answer["not_listed"]["errors"] == 100 - len(answer["errors"])
    assert answer["not_listed"]["warnings"] == 30
    # Every error fits: the room that is left goes to the warnings.
    design = _wrong(10, renamed=100)
    answer, report = tool.validate(design), tool.report(design)
    assert len(answer["errors"]) == 10 == answer["total_errors"]
    listed = len(answer["warnings"])
    assert 0 < listed < 100 == answer["total_warnings"]
    assert answer["warnings"] == _former(report)["warnings"][:listed]
    assert (answer["not_listed"]["errors"], answer["not_listed"]["warnings"]) == (
        0, 100 - listed)
    assert tool.size(design) <= 6000


def test_the_stop_follows_the_budget_and_is_no_typed_number(tool, monkeypatch):
    design, listed = _wrong(400), {}
    for budget in (8 * 1024, 16 * 1024):
        monkeypatch.setattr(srv, "ANSWER_MAX_BYTES", budget)
        answer = tool.validate(design)
        assert tool.size(design) <= budget
        assert str(budget) in answer["not_listed"]["note"]
        listed[budget] = len(answer["errors"])
    assert listed[16 * 1024] > 1.9 * listed[8 * 1024] > 0


@pytest.mark.parametrize("verbose", [False, True])
def test_a_budget_too_small_for_one_finding_lists_none_and_counts_them_all(
        tool, monkeypatch, verbose):
    """What says how the design stands is never cut. It is 352 bytes for 400 errors, 780
    with the seven stage results, which do not grow with the design, so only a budget set
    under that (``TD_ANSWER_MAX_BYTES``) has no room for one finding. The answer is then
    that fixed part alone, longer than such a budget, and still true."""
    design = _wrong(40, renamed=3)
    whole = _former(tool.report(design), verbose)
    monkeypatch.setattr(srv, "ANSWER_MAX_BYTES", 200)
    answer = tool.validate(design, verbose=verbose)
    not_listed = answer.pop("not_listed")
    assert answer == {**whole, "errors": [], "warnings": []}
    assert answer["valid"] is False
    assert (answer["total_errors"], answer["total_warnings"]) == (40, 3)
    assert (not_listed["errors"], not_listed["warnings"]) == (40, 3)
    if verbose:
        assert answer["stages"]["semantic"] == {"passed": False, "errors": 40, "warnings": 3}
    assert tool.size(design, verbose=verbose) < 1024


# One finding longer than the budget (ticket 206). The schema stage prints the value it
# refuses, so the reason is the end of a message as long as the value.
def _cues(count):
    return [[f"cue {i}", i, i * 2.5, "fade"] for i in range(count)]


def _with_cues(count, *beside):
    return {"operators": [_op("t", params={"seed": _cues(count)}), *beside]}


SHORT_FAULTS = (_op("m", "nosuch"), _op("n", params={"nosuch": 1}))


def _is_shortened_from(said, whole):
    """``said`` is ``whole`` with its middle left out: its start, how long it was, its end."""
    start, mark, end = re.fullmatch(r"(.*) \.\.\. (\[.*?\]) \.\.\. (.*)", said, re.S).groups()
    assert whole.startswith(start) and whole.endswith(end), said
    assert f"{len(whole)} characters" in mark, mark
    return len(start), len(end)


@pytest.mark.parametrize("verbose", [False, True])
@pytest.mark.parametrize("beside", [(), SHORT_FAULTS], ids=["alone", "two short faults beside"])
def test_a_finding_longer_than_the_budget_is_shortened_and_not_left_out(tool, beside, verbose):
    design = _with_cues(900, *beside)
    whole = _former(tool.report(design), verbose)
    long = max(whole["errors"], key=lambda e: len(e["message"]))
    assert len(long["message"]) > srv.ANSWER_MAX_BYTES
    answer = tool.validate(design, verbose=verbose)
    assert tool.size(design, verbose=verbose) <= srv.ANSWER_MAX_BYTES
    assert answer["valid"] is False and len(answer["errors"]) == answer["total_errors"]
    # Every finding is there, each as it was but for the long message.
    for said, was in zip(answer["errors"], whole["errors"], strict=True):
        if was is long:
            start, end = _is_shortened_from(said["message"], was["message"])
            assert start > end > 100
            assert {**said, "message": ""} == {**was, "message": ""}
        else:
            assert said == was
    assert len(answer["errors"]) > len(beside)
    # Nothing is left out, so nothing says that something is.
    assert "not_listed" not in answer
    assert {k: v for k, v in answer.items() if k != "errors"} == {
        k: v for k, v in whole.items() if k != "errors"}


def test_long_findings_leave_room_for_the_others(tool):
    """Five of them come first and would take more than five budgets."""
    design = {"operators": [_op(f"t{i}", params={"seed": _cues(900)}) for i in range(5)]
              + [_op(f"u{i}", params={"seed": [[i]]}) for i in range(40)]}
    answer = tool.validate(design)
    assert tool.size(design) <= srv.ANSWER_MAX_BYTES
    assert len(answer["errors"]) == answer["total_errors"] == 45


def test_a_finding_that_does_not_fit_does_not_stop_the_ones_after_it(monkeypatch):
    monkeypatch.setattr(srv, "ANSWER_MAX_BYTES", 1700)

    def finding(n, letters):
        return {"stage": "schema", "message": f"{n} " + "x" * letters, "severity": "error"}
    errors = [finding(n, 118) for n in range(8)] + [finding(8, 100)] * 2 + [finding(9, 2)]
    answer = {"valid": False, "total_errors": len(errors), "total_warnings": 1,
              "errors": errors, "warnings": [finding(10, 1)]}
    cut = srv._validate_lists_that_fit(answer)
    assert len(json.dumps(cut)) <= 1700
    assert cut["errors"][0] == errors[0] and cut["errors"][-1] == errors[-1]
    assert cut["not_listed"]["errors"] == len(errors) - len(cut["errors"]) > 0
    # An error that is not listed keeps every warning out: errors come first.
    assert cut["warnings"] == [] and cut["not_listed"]["warnings"] == 1


@pytest.mark.parametrize("text", ["\u00e9" * 40000, "\U0001f3b5" * 40000, '"' * 40000, "x" * 40000],
                         ids=["accent", "outside the first plane", "quote", "plain"])
def test_a_shortened_message_is_measured_as_it_is_sent(text):
    """A letter that JSON writes with six bytes, or twelve, counts as that many."""
    answer = {"valid": False, "total_errors": 1, "total_warnings": 0, "warnings": [],
              "errors": [{"stage": "schema", "message": text, "severity": "error"}]}
    cut = srv._validate_lists_that_fit(answer)
    said = cut["errors"][0]["message"]
    assert 1400 < len(json.dumps(said)) <= srv.ANSWER_MAX_BYTES // 16
    _is_shortened_from(said, text)


def test_a_message_is_never_longer_for_being_shortened():
    for budget in (400, 401, 1536):
        for length in range(budget - 5, budget + 100):
            was = {"stage": "schema", "message": "y" * length, "severity": "error"}
            said = srv._shortened(was, budget)
            assert len(json.dumps(said["message"])) <= budget
            assert (said is was) == (length + 2 <= budget)


# The place of a finding can be the long part (ticket 243): a shader written as a key.
LONG = 30000
LONG_PLACES = {
    "a parameter's name": {"operators": [_op("n", params={"k" * LONG: 1})]},
    "an operator's name": {"operators": [_op("n" * LONG, "nosuch")]},
    "an operator's name, inside a component": {"operators": [
        _op("c", "base", "COMP", operators=[_op("n" * LONG, "nosuch")])]},
    "the end of a wire": {"operators": [_op("a"), _op("b")],
                          "connections": [{"from": "x" * LONG, "to": "b"}]},
    "the end of a wire inside a component": {"operators": [_op("c", "base", "COMP", operators=[
        _op("a"), _op("b")], connections=[{"from": "a", "to": "x" * LONG}])]},
}


@pytest.mark.parametrize("verbose", [False, True])
@pytest.mark.parametrize("label", list(LONG_PLACES))
def test_a_refusal_lists_its_reason_when_its_place_is_long(tool, label, verbose):
    design = LONG_PLACES[label]
    whole = _former(tool.report(design), verbose)
    assert tool.size(design, verbose=verbose) <= srv.ANSWER_MAX_BYTES
    answer = tool.validate(design, verbose=verbose)
    assert answer["valid"] is False and answer["total_errors"] > 0
    assert len(answer["errors"]) == answer["total_errors"] and "not_listed" not in answer
    for said, was in zip(answer["errors"], whole["errors"], strict=True):
        assert set(said) == set(was)
        for part in was:
            if len(was[part]) > LONG:
                _is_shortened_from(said[part], was[part])
            else:
                assert said[part] == was[part]


def test_some_of_the_long_places_are_places(tool):
    """The case the ticket names: the message and the place are both as long as the key."""
    long = [f for design in LONG_PLACES.values() for f in
            _former(tool.report(design))["errors"] if len(f.get("location", "")) > LONG]
    assert long


@pytest.mark.parametrize("part", ["message", "location"])
def test_either_part_is_held_to_its_own_share(part):
    finding = {"stage": "schema", "message": "no", "severity": "error", "location": "/a.b"}
    said = srv._shortened({**finding, part: "x" * LONG}, 1536)
    assert len(json.dumps(said[part])) <= 1536
    assert {**said, part: ""} == {**finding, part: ""}


@pytest.mark.parametrize("verbose", [False, True])
def test_an_answer_with_no_finding_is_never_changed(tool, monkeypatch, verbose):
    """Nothing can be left out of it, so it says nothing of a stop, whatever the budget."""
    design = DESIGNS["valid"]
    monkeypatch.setattr(srv, "ANSWER_MAX_BYTES", 50)
    text = tool.text(design, verbose=verbose)
    assert text == json.dumps(_former(tool.report(design), verbose))
    assert json.loads(text)["valid"] is True and "not_listed" not in text


# ---------------------------------------------------------------------------
# A design that cannot be read (ticket 169)
# ---------------------------------------------------------------------------
def _into_a_mixer(wires, in_ops):
    """``wires`` operators, each wired to a name that is no In op of a component with
    ``in_ops`` of them."""
    return {"operators": [_op(f"noise{i}") for i in range(wires)] + [
        _op("mixer", "base", "COMP",
            operators=[_op(f"in_channel_{i + 1}", "in") for i in range(in_ops)])],
            "connections": [{"from": f"noise{i}", "to": f"mixer/channel{i}"}
                            for i in range(wires)]}


def _said_of(tool, design):
    """The reader's own list of what is wrong with the design's form."""
    with pytest.raises(Exception) as refused:
        tool.converter.from_builder(copy.deepcopy(design))
    return refused.value.problems


@pytest.mark.parametrize("wires", [80, 400])
def test_a_long_answer_for_an_unreadable_design_stops_at_the_budget_and_says_so(tool, wires):
    design = _into_a_mixer(wires, 24)
    said = _said_of(tool, design)
    answer = tool.validate(design)
    assert tool.size(design) <= srv.ANSWER_MAX_BYTES
    assert (answer["valid"], answer["total_errors"], answer["total_warnings"]) == (
        False, wires, 0)
    listed = [e["message"] for e in answer["errors"]]
    assert listed == said[:len(listed)] and 50 < len(listed) < wires
    assert answer["not_listed"]["errors"] == wires - len(listed)
    assert answer["not_listed"]["warnings"] == 0


def test_an_unreadable_design_whose_answer_fits_lists_every_finding(tool):
    design = {"operators": [{"name": f"n{i}"} for i in range(75)]}    # no type
    answer = tool.validate(design)
    assert tool.size(design) <= srv.ANSWER_MAX_BYTES
    assert [e["message"] for e in answer["errors"]] == _said_of(tool, design)
    assert answer["total_errors"] == len(answer["errors"]) == 75
    assert set(answer) == {"valid", "total_errors", "total_warnings", "errors", "warnings"}


@pytest.mark.parametrize("wire,kind", [
    ({"to": "mixer/channel"}, "in"),                       # no such In op
    ({"to": "mixer"}, "in"),                               # which In op is not said
    ({"to": "mixer", "to_input": 99}, "in"),               # no such input
    ({"from": "mixer/channel", "to": "t"}, "out"),         # no such Out op
    ({"from": "mixer", "to": "t"}, "out"),                 # which Out op is not said
])
def test_a_sentence_names_eight_connectors_and_counts_the_rest(tool, wire, kind):
    def said(count):
        names = [f"{kind}_channel_{i + 1}" for i in range(count)]
        (sentence,) = _said_of(tool, {
            "operators": [_op("n"), _op("t", "null"),
                          _op("mixer", "base", "COMP", operators=[_op(x, kind) for x in names])],
            "connections": [{"from": "n", **wire}]})
        return sentence, names

    sentence, names = said(8)
    assert str(names) in sentence and " more" not in sentence
    sentence, names = said(24)
    assert f"{names[:8]} and 16 more" in sentence and names[8] not in sentence


# ---------------------------------------------------------------------------
# The command line (ticket 150)
# ---------------------------------------------------------------------------
def test_one_function_shapes_a_finding_for_the_tool_and_the_command_line():
    cli = importlib.import_module("cli.td_validate")
    assert srv._validate_finding is seam.validate_finding
    assert cli.validate_finding is seam.validate_finding


@pytest.mark.parametrize("name", list(DESIGNS))
def test_the_command_line_gives_the_findings_the_tool_gives(
        tool, name, tmp_path, monkeypatch, capsys):
    design = DESIGNS[name]
    said, code = tool.command_line(design, tmp_path, monkeypatch, capsys)
    answer = tool.validate(design)
    assert said["errors"] == answer["errors"] and said["warnings"] == answer["warnings"]
    assert (said["valid"], said["total_errors"], said["total_warnings"]) == (
        answer["valid"], answer["total_errors"], answer["total_warnings"])
    assert code == (0 if answer["valid"] else 1)


def test_the_command_line_says_where(tool, tmp_path, monkeypatch, capsys):
    said, _code = tool.command_line(NESTED, tmp_path, monkeypatch, capsys)
    assert said["errors"] == [{"stage": "semantic", "message": NO_SUCH_TYPE,
                               "severity": "error", "location": "/project1/c/n1.type"}]


def test_the_command_line_lists_every_finding(tool, tmp_path, monkeypatch, capsys):
    """It writes to a terminal or a file, which no answer budget cuts."""
    said, _code = tool.command_line(_wrong(400), tmp_path, monkeypatch, capsys)
    assert len(said["errors"]) == 400 and "not_listed" not in said


# ---------------------------------------------------------------------------
# The command line on a design that is refused before its checks (ticket 181)
# ---------------------------------------------------------------------------
REFUSED = {
    "an operator without a family": {"operators": [{"name": "n1"}, {"name": "n2"}]},
    "a value no build reads":
        {"operators": [_op("n1", params={"period": {"x": 1}, "amp": {"x": 2}})]},
    "a design inside a key no build reads": {"network": {"operators": [_op("n1")]}},
    "a part of the design beside its wrapper":
        {"network_design": {"operators": [_op("n1")]}, "operators": [_op("n2")]},
    "no object at all": [1],
}


def _run(tool, monkeypatch, capsys, path, *flags):
    """(what goes to the output, what goes to the error channel, the exit code)"""
    cli = importlib.import_module("cli.td_validate")
    monkeypatch.setattr(cli, "build_validation_stack",
                        lambda: (None, tool.converter, tool.pipeline))
    monkeypatch.setattr(sys, "argv", ["td_validate.py", str(path), *flags])
    capsys.readouterr()
    code = cli.main()
    return (*capsys.readouterr(), code)


def _file(tmp_path, text):
    path = tmp_path / "design.json"
    path.write_text(text if isinstance(text, str) else json.dumps(text), encoding="utf-8")
    return path


@pytest.mark.parametrize("flags", [(), ("--verbose",)], ids=["", "verbose"])
@pytest.mark.parametrize("name", list(REFUSED))
def test_the_command_line_answers_a_refused_design_as_the_tool_does(
        tool, name, flags, tmp_path, monkeypatch, capsys):
    out, err, code = _run(tool, monkeypatch, capsys, _file(tmp_path, REFUSED[name]),
                          "--json", *flags)
    answer = tool.validate(REFUSED[name], verbose=bool(flags))
    assert answer["valid"] is False and answer["errors"]
    assert json.loads(out) == answer
    assert (err, code) == ("", 1)


def test_the_command_line_lists_every_refusal(tool, tmp_path, monkeypatch, capsys):
    """The tool's answer stops at its budget (ticket 169), a file or a terminal does not."""
    design = _into_a_mixer(400, 24)
    out, _err, code = _run(tool, monkeypatch, capsys, _file(tmp_path, design), "--json")
    said = json.loads(out)
    assert [e["message"] for e in said["errors"]] == _said_of(tool, design)
    assert said["total_errors"] == 400 and "not_listed" not in said and code == 1


@pytest.mark.parametrize("name", list(REFUSED))
def test_without_json_a_refused_design_is_said_as_before(
        tool, name, tmp_path, monkeypatch, capsys):
    out, err, code = _run(tool, monkeypatch, capsys, _file(tmp_path, REFUSED[name]))
    said = " ".join(_said_of(tool, REFUSED[name]))
    assert (out, err, code) == ("", f"Error: Failed to convert network: {said}\n", 2)


@pytest.mark.parametrize("flags", [(), ("--json",)], ids=["", "json"])
def test_a_file_that_cannot_be_read_is_no_verdict(tool, flags, tmp_path, monkeypatch, capsys):
    for path, said in ((_file(tmp_path, '{"operators": ['), "Invalid JSON"),
                       (tmp_path / "nowhere.json", "File not found")):
        out, err, code = _run(tool, monkeypatch, capsys, path, *flags)
        assert out == "" and err.startswith(f"Error: {said}: ") and code == 2


def test_a_fault_of_the_command_itself_is_no_verdict(tool, tmp_path, monkeypatch, capsys):
    """Only a refusal lists its problems; anything else that goes wrong is said as such."""
    def breaks(_design):
        raise RuntimeError("no such luck")
    monkeypatch.setattr(tool.converter, "from_builder", breaks)
    out, err, code = _run(tool, monkeypatch, capsys, _file(tmp_path, DESIGNS["valid"]), "--json")
    assert (out, err, code) == ("", "Error: Failed to convert network: no such luck\n", 2)


@pytest.mark.parametrize("meta", [None, "text", ["a"]], ids=["null", "text", "list"])
def test_a_meta_that_is_no_object_is_checked_as_the_tool_checks_it(
        tool, meta, tmp_path, monkeypatch, capsys):
    design = {**DESIGNS["an unknown parameter at the top level"], "meta": meta}
    out, err, code = _run(tool, monkeypatch, capsys, _file(tmp_path, design), "--json")
    assert json.loads(out) == tool.validate(design) and (err, code) == ("", 1)


@pytest.mark.parametrize("design,expected", [
    (DESIGNS["valid"], 0), (REFUSED["an operator without a family"], 1), ("no JSON", 2)],
    ids=["valid", "refused", "no JSON"])
def test_the_launcher_hands_the_exit_code_on(
        tool, design, expected, tmp_path, monkeypatch, capsys):
    """``Tools/offline Builder tools/td_validate.py`` is the way to run it. It dropped the
    code: every design, valid or not, ended with 0."""
    cli = importlib.import_module("cli.td_validate")
    monkeypatch.setattr(cli, "build_validation_stack",
                        lambda: (None, tool.converter, tool.pipeline))
    monkeypatch.setattr(sys, "argv", ["td_validate.py", str(_file(tmp_path, design)), "--json"])
    with pytest.raises(SystemExit) as ended:
        runpy.run_path(str(_REPO_ROOT / "Tools/offline Builder tools/td_validate.py"),
                       run_name="__main__")
    assert ended.value.code == expected


@pytest.mark.parametrize("launcher,options,design,expected", [
    pytest.param("td_validate.py", ["--json"], DESIGNS["valid"], 0,
                 marks=pytest.mark.requires_kb, id="validate, valid"),
    pytest.param("td_validate.py", ["--json"], REFUSED["an operator without a family"], 1,
                 marks=pytest.mark.requires_kb, id="validate, refused"),
    pytest.param("td_validate.py", ["--json"], "no JSON", 2, id="validate, no JSON"),
    pytest.param("td_convert.py", ["-f", "builder", "-t", "canonical"], DESIGNS["valid"], 0,
                 marks=pytest.mark.requires_kb, id="convert, valid"),
    pytest.param("td_convert.py", ["-f", "builder", "-t", "canonical"],
                 REFUSED["an operator without a family"], 2,
                 marks=pytest.mark.requires_kb, id="convert, refused"),
    pytest.param("td_convert.py", ["-f", "builder", "-t", "canonical"], "no JSON", 2,
                 id="convert, no JSON")])
def test_a_launcher_as_a_user_starts_it_ends_with_the_command_s_code(
        launcher, options, design, expected, tmp_path):
    done = subprocess.run(
        [sys.executable, str(_REPO_ROOT / "Tools/offline Builder tools" / launcher),
         str(_file(tmp_path, design)), *options],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    assert done.returncode == expected, (done.stdout, done.stderr)
    assert bool(done.stdout.strip()) == (expected != 2)
    assert ("Error: " in done.stderr) == (expected == 2)
