"""A wire to an input an operator does not have is refused, by td_validate and the builder
alike (engine/core/wires.py), from the input counts TouchDesigner reports
(engine/core/op_inputs.json, read by engine/core/input_limits.py).

Fewer wires than an operator needs is work in progress: td_validate gives a warning,
the builder says nothing. An operator type the file does not know is never judged, and
neither is a COMP (its inputs are its In ops, judged by the component check).

The first half needs no knowledge base; the second builds offline with the final collapse
step stubbed (no TouchDesigner program runs) and is KB-gated.
"""
import json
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

LIMITS = {"level": ("levelTOP", 1, 1), "add": ("addTOP", 2, 2),
          "glsl": ("glslTOP", 0, 3), "noise": ("noiseTOP", 0, 0),
          "sopto": ("soptoCHOP", 0, 0), "base": ("baseCOMP", 0, 1),
          "layermix": ("layermixTOP", 0, 9999)}


def _limits(node, scope=None):
    got = LIMITS.get(node.get("type"))
    if got is None:
        return None
    return got + (("sop" if node.get("type") == "sopto" else None),)


def _ops(*pairs):
    return [{"name": n, "type": t, "family": "TOP"} for n, t in pairs]


def _problems(design, notes=None):
    return wires.design_wire_problems(design, None, _limits, notes)


# -- the shipped file --------------------------------------------------------------------

def test_the_file_is_one_sorted_line_per_operator_and_needs_no_kb():
    text = input_limits.DATA.read_text(encoding="utf-8")
    rows = text.splitlines()[1:-1]
    names = [r.split('"')[1] for r in rows]
    assert names == sorted(names) and len(names) == len(set(names)) > 600
    data = json.loads(text)
    assert data["td_build"] and data["operators"]["levelTOP"] == [1, 1]
    assert data["operators"]["glslTOP"] == [0, 3]
    assert input_limits.table()["compositeTOP"] == (0, input_limits.NO_LIMIT)


def test_tokens_resolve_or_stay_silent():
    assert input_limits.limits_for_token("TOP:level") == ("levelTOP", 1, 1)
    assert input_limits.limits_for_token("TOP:levelTOP") == ("levelTOP", 1, 1)
    assert input_limits.limits_for_token("COMP:base") is None  # the component check's
    assert input_limits.limits_for_token("TOP:nosuchoperator") is None  # newer TD
    assert input_limits.limits_for_token("level") is None  # no family: not guessed


# -- the shared rule (no knowledge base) -----------------------------------------------

def test_a_numbered_wire_past_the_last_input_is_refused_in_words():
    design = {"operators": _ops(("n1", "noise"), ("n2", "noise"), ("lev", "level")),
              "connections": [{"from": "n1", "to": "lev", "to_input": 0},
                              {"from": "n2", "to": "lev", "to_input": 1}]}
    (msg,) = _problems(design)
    assert "'n2' -> 'lev'" in msg and "asks for input 1" in msg
    assert "'lev' (levelTOP)" in msg and "has 1 input" in msg
    assert "an input it does not have" in msg


def test_wires_without_a_number_are_placed_in_order_and_the_extra_one_is_caught():
    design = {"operators": _ops(("a", "noise"), ("b", "noise"), ("c", "noise"),
                                ("add1", "add")),
              "connections": [{"from": "a", "to": "add1"}, {"from": "b", "to": "add1"},
                              {"from": "c", "to": "add1"}]}
    (msg,) = _problems(design)
    assert "'c' -> 'add1' is wire 3" in msg and "has 2 inputs" in msg


def test_a_fourth_wire_into_a_glsl_top_and_the_inputs_list_form():
    ops = _ops(("a", "noise"), ("b", "noise"), ("c", "noise"), ("d", "noise"))
    ops.append({"name": "glsl1", "type": "glsl", "family": "TOP",
                "inputs": ["a", "b", "c", "d"]})
    (msg,) = _problems({"operators": ops})
    assert "'d' -> 'glsl1' asks for input 3" in msg and "(glslTOP)" in msg
    ops[-1]["inputs"] = ["a", "b", "c"]
    assert _problems({"operators": ops}) == []


def test_inside_a_container_too():
    design = {"containers": [{"name": "box", "operators": _ops(
        ("n1", "noise"), ("n2", "noise"), ("lev", "level")), "connections": [
        {"from": "n1", "to": "lev"}, {"from": "n2", "to": "lev"}]}]}
    (msg,) = _problems(design)
    assert "'box/lev' (levelTOP)" in msg


def test_unknown_types_and_components_are_never_judged():
    design = {"operators": _ops(("a", "noise"), ("b", "noise"), ("x", "futureop"),
                                ("c", "base")),
              "connections": [{"from": "a", "to": "x"}, {"from": "b", "to": "x"},
                              {"from": "a", "to": "c"}, {"from": "b", "to": "c"}]}
    assert _problems(design) == []


def test_a_wire_that_repeats_a_parameter_reference_is_not_refused():
    ops = _ops(("geo1", "noise"), ("cam1", "noise"))
    ops.append({"name": "r", "type": "noise", "family": "TOP",
                "parameters": {"geometry": "geo1", "camera": {"expr": "op('cam1')"}}})
    design = {"operators": ops, "connections": [{"from": "geo1", "to": "r"},
                                                {"from": "cam1", "to": "r"}]}
    assert _problems(design) == []
    ops.append({"name": "other", "type": "noise", "family": "TOP"})
    design["connections"].append({"from": "other", "to": "r"})
    (msg,) = _problems(design)
    assert "'other' -> 'r'" in msg and "takes no inputs" in msg


def test_a_conversion_operator_takes_its_first_wire_as_its_source():
    ops = [{"name": "box1", "type": "noise", "family": "SOP"},
           {"name": "box2", "type": "noise", "family": "SOP"},
           {"name": "s2c", "type": "sopto", "family": "CHOP"}]
    design = {"operators": ops, "connections": [{"from": "box1", "to": "s2c"}]}
    assert _problems(design) == []
    design["connections"].append({"from": "box2", "to": "s2c"})
    (msg,) = _problems(design)
    assert "'box2' -> 's2c'" in msg and "\"sop\" parameter" in msg


def test_fewer_wires_than_needed_is_only_a_note():
    design = {"operators": _ops(("a", "noise"), ("add1", "add"), ("lev", "level")),
              "connections": [{"from": "a", "to": "add1"}]}
    notes = []
    assert _problems(design, notes) == []
    assert any("'add1' (addTOP) has 1 of the 2" in n for n in notes)
    assert any("'lev' (levelTOP) has 0 of the 1" in n for n in notes)
    assert _problems(design) == []  # no notes list: nothing reported at all


# -- td_validate and the builder (knowledge base) -------------------------------------

@pytest.mark.parametrize("where", ["params", "parameters"])
def test_a_layer_mix_without_a_wire_needs_a_size_of_its_own(where):
    def notes(conns=(), **params):
        got = []
        ops = _ops(("a", "noise"), ("m", "layermix"))
        ops[1][where] = params
        assert _problems({"operators": ops, "connections": list(conns)}, got) == []
        return got

    # measured in TouchDesigner 2025.33070: an error with "firstinput", none with "outputres"
    for params in ({"lay0top": "a"}, {"lay0top": "a", "size": "firstinput"}, {},
                   {"size": "First Input"}, {"size": None}, {"size": {"value": "firstinput"}}):
        hint, = notes(**params)
        assert "'m' (layermixTOP) has no wire" in hint and 'set size to "outputres"' in hint
    assert notes(lay0top="a", size="outputres") == []
    assert notes(lay0top="a", size={"expr": "me.name"}) == []
    assert notes([{"from": "a", "to": "m"}]) == []
    ops = _ops(("a", "noise"), ("m", "layermix"))
    ops[1]["expressions"], got = {"size": "'outputres'"}, []
    assert _problems({"operators": ops}, got) == [] and got == []


def _validate(design):
    from core.format_converter import DesignError, FormatConverter
    from core.operator_registry import OperatorRegistry
    from validation.pipeline import ValidationPipeline
    reg = OperatorRegistry()
    try:
        rep = ValidationPipeline(reg).validate(
            FormatConverter(reg).from_builder(json.loads(json.dumps(design))), "t")
    except DesignError as e:
        return False, e.problems, []
    return rep.valid, [e.message for e in rep.get_errors()], \
        [w.message for w in rep.get_warnings()]


@pytest.fixture()
def build(tmp_path, monkeypatch):
    from meta_agentic.execution import toe_builder_bridge as bridge

    def stub(self, name):
        p = self.output_dir / f"{name}.toe"
        p.write_bytes(b"x" * 200)
        return p
    monkeypatch.setattr(bridge.ToeBuilderBridge, "_collapse", stub)
    count = [0]

    def run(design):
        count[0] += 1
        try:
            bridge.ToeBuilderBridge(tmp_path / f"b{count[0]}", verbose=False) \
                .build_from_design(json.loads(json.dumps(design)), "t")
        except ValueError as e:
            return str(e)
        return ""
    return run


LEVEL_TWICE = {"operators": [
    {"name": "noise1", "type": "TOP:noise"}, {"name": "ramp1", "type": "rampTOP"},
    {"name": "level1", "type": "level", "family": "TOP"}],
    "connections": [{"from": "noise1", "to": "level1"}, {"from": "ramp1", "to": "level1"}]}


@pytest.mark.requires_kb
@pytest.mark.parametrize("spelling", [
    {"type": "level", "family": "TOP"}, {"type": "levelTOP"}, {"type": "TOP:level"},
    {"type": "Level TOP", "family": "TOP"}])
def test_validate_and_build_refuse_a_second_wire_into_a_level_top(build, spelling):
    design = json.loads(json.dumps(LEVEL_TWICE))
    design["operators"][2] = dict({"name": "level1"}, **spelling)
    built = build(design)
    assert "'ramp1' -> 'level1' is wire 2" in built and "(levelTOP)" in built
    valid, errors, _ = _validate(design)
    if spelling["type"] != "Level TOP":  # td_validate refuses that spelling on its own
        assert not valid and any(e in built for e in errors), errors


@pytest.mark.requires_kb
def test_a_fourth_wire_into_a_glsl_top_fails_both(build):
    ops = [{"name": f"n{i}", "type": "TOP:noise"} for i in range(4)]
    ops.append({"name": "glsl1", "type": "TOP:glsl"})
    design = {"operators": ops, "connections": [
        {"from": f"n{i}", "to": "glsl1", "to_input": i} for i in range(4)]}
    built = build(design)
    assert "'n3' -> 'glsl1' asks for input 3" in built and "has 3 inputs" in built
    valid, errors, _ = _validate(design)
    assert not valid and errors == [built]
    design["connections"].pop()
    assert build(design) == "" and _validate(design)[0]


@pytest.mark.requires_kb
def test_a_token_unlike_its_optype_resolves(build):
    """POP:pointgen is the Point Generator POP (pointgeneratorPOP), which takes no input."""
    design = {"operators": [{"name": "src", "type": "POP:null"},
                            {"name": "pg", "type": "pointgen", "family": "POP"}],
              "connections": [{"from": "src", "to": "pg"}]}
    built = build(design)
    assert "'pg' (pointgeneratorPOP), which takes no inputs" in built
    assert _validate(design)[1] == [built]


@pytest.mark.requires_kb
def test_too_few_wires_is_a_validate_warning_and_the_builder_is_silent(build):
    design = {"operators": [{"name": "noise1", "type": "TOP:noise"},
                            {"name": "add1", "type": "TOP:add"}],
              "connections": [{"from": "noise1", "to": "add1"}]}
    assert build(design) == ""
    valid, errors, warnings = _validate(design)
    assert valid and not errors
    assert any("'add1' (addTOP) has 1 of the 2 input wire(s)" in w for w in warnings)


@pytest.mark.requires_kb
def test_a_wired_conversion_operator_still_builds_and_validates(build):
    design = {"operators": [{"name": "box1", "type": "SOP:box"},
                            {"name": "to_chop", "type": "sopto", "family": "CHOP"}],
              "connections": [{"from": "box1", "to": "to_chop"}]}
    assert build(design) == ""
    # (td_validate's logical stage says "Cannot connect SOP to CHOP" on its own.)
    assert not any("does not have" in e for e in _validate(design)[1])
    design["operators"].append({"name": "box2", "type": "SOP:box"})
    design["connections"].append({"from": "box2", "to": "to_chop"})
    built = build(design)
    assert "'box2' -> 'to_chop'" in built and _validate(design)[1] == [built]
