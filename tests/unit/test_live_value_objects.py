"""A parameter value given as an object is checked before anything is sent (ticket 190,
the client's half).

``{"mode": "expression", "expression": "me.time.frame"}`` has its text under a wrong key.
The webserver component reads the missing ``expr`` as an empty text and writes it: on
TouchDesigner 2025.33550 the parameter's expression is gone, its mode is constant, and the
answer counts it as updated. An object without a known mode fails on a number, but a text
parameter takes it and holds the text ``{'a': 1}``. So the client refuses such an object
whatever the parameter, with the right form in the reason, and sends nothing: not the edit,
and not the read of the error check either.

Run through ``call_live_tool`` against scripted replies (``live_answers_harness``), so every
request is seen. Nothing here needs TouchDesigner.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import live_answers_harness as harness  # noqa: E402

live = harness.load_client()

NODE = "/project1/level1"
EXPRESSION_FORM = '{"mode": "expression", "expr": "<text>"}'
BIND_FORM = '{"mode": "bind", "bindExpr": "<text>"}'
CONSTANT_FORM = '{"mode": "constant", "val": <value>}'
EDIT = {"restorePoint": {"status": "ok"}, "undo": {"recorded": True, "step": "TD Builder edit"}}
REPORT = {"failed": [], "readBackChecked": True, "readBackDiffers": {}, "menuChecked": 0,
          "menuRepaired": {}, "menuRule": live._menu_rule()}


def _run(tool, arguments, *replies, check=True) -> dict:
    case = {"id": "ticket190", "tool": tool, "arguments": arguments, "replies": list(replies)}
    if check:
        # the error check is on, as in a session: it would read before the edit
        case["set"] = {"check": {"errors": [{"data": {"errors": [], "warnings": []}}]}}
    outcome = harness.run_case(live, case)
    assert "raised" not in outcome, outcome.get("raised")
    return outcome


def _update(properties, check=True) -> dict:
    names = list(properties) if isinstance(properties, dict) else []
    return _run("update_td_node_parameters", {"node_path": NODE, "properties": properties},
                {"data": {**EDIT, **REPORT, "updated": names}}, check=check)


def _create(parameters, check=True, argument="parameters") -> dict:
    node = {**EDIT, "name": "level1", "type": "levelTOP", "path": NODE, "nodeX": 0, "nodeY": 0,
            "placed": True, "nameChecked": True, "parameters": {**REPORT, "set": list(parameters)}}
    return _run("create_td_node", {"parent_path": "/project1", "node_type": "levelTOP",
                                   argument: parameters}, {"data": node}, check=check)


def _text(outcome) -> str:
    return "\n".join(block["text"] for block in outcome["content"])


def _edit_body(outcome) -> dict:
    return json.loads(next(e for e in outcome["events"]
                           if e.get("method") in ("PATCH", "POST"))["body"])


# =============================================================================
# What is refused
# =============================================================================

REFUSED = [
    # the text under a wrong key
    ({"mode": "expression", "expression": "me.time.frame"}, EXPRESSION_FORM),
    ({"mode": "expression", "value": "me.time.frame"}, EXPRESSION_FORM),
    ({"mode": "expression", "val": "me.time.frame"}, EXPRESSION_FORM),
    ({"mode": "expression", "bindExpr": "me.time.frame"}, EXPRESSION_FORM),
    ({"mode": "bind", "bind": "op('a').par.x"}, BIND_FORM),
    ({"mode": "bind", "expression": "op('a').par.x"}, BIND_FORM),
    # only the mode, in any case
    ({"mode": "expression"}, EXPRESSION_FORM),
    ({"mode": "EXPRESSION"}, EXPRESSION_FORM),
    ({"mode": "bind"}, BIND_FORM),
    ({"mode": "constant"}, CONSTANT_FORM),
    ({"mode": "constant", "expr": "1"}, CONSTANT_FORM),
    # the key is there and holds no text, or no value
    ({"mode": "expression", "expr": None}, EXPRESSION_FORM),
    ({"mode": "expression", "expr": {"expr": "1"}}, EXPRESSION_FORM),
    ({"mode": "bind", "bindExpr": None}, BIND_FORM),
    ({"mode": "constant", "val": None}, CONSTANT_FORM),
    ({"mode": "constant", "val": {"expr": "1"}}, CONSTANT_FORM),
    # the component reads the first key that is there, so the second one does not help
    ({"mode": "bind", "bindExpr": None, "expr": "op('a').par.x"}, BIND_FORM),
    ({"mode": "constant", "val": None, "value": 3}, CONSTANT_FORM),
    # inside "raw": the component gets the object itself
    ({"raw": {"mode": "expression", "expression": "1"}}, EXPRESSION_FORM),
]
NO_MODE = [
    {"expr": "me.time.frame"}, {"bindExpr": "op('a').par.x"}, {"value": 2}, {"val": 2}, {},
    {"mode": "python", "expr": "1"}, {"mode": None, "expr": "1"}, {"mode": 5},
    {"raw": 1, "note": "x"}, {"a": 1},
]


@pytest.mark.parametrize("write", [_update, _create], ids=["update", "create"])
@pytest.mark.parametrize("value,form", REFUSED, ids=[json.dumps(v) for v, _ in REFUSED])
def test_an_object_that_would_write_nothing_is_not_sent(write, value, form):
    outcome = write({"opacity": value})
    assert outcome["events"] == [], "nothing may reach TouchDesigner"
    assert outcome["failure"] is True
    said = _text(outcome)
    assert "opacity" in said and form in said
    assert "Nothing was sent to TouchDesigner" in said


@pytest.mark.parametrize("write", [_update, _create], ids=["update", "create"])
@pytest.mark.parametrize("value", NO_MODE, ids=[json.dumps(v) for v in NO_MODE])
def test_an_object_without_a_known_mode_is_told_all_the_forms(write, value):
    outcome = write({"opacity": value})
    assert outcome["events"] == [] and outcome["failure"] is True
    said = _text(outcome)
    for form in (EXPRESSION_FORM, BIND_FORM, CONSTANT_FORM, '{"raw": <value>}'):
        assert form in said


@pytest.mark.parametrize("name", ["text", "file", "opacity", "wavetype", "Custompar", "nodeX"])
def test_the_refusal_does_not_depend_on_the_parameter(name):
    """A number refuses an object by itself; a text parameter takes it as its text."""
    for value in ({"a": 1}, {"mode": "constant", "val": {"a": 1}}, {"mode": "expression"}):
        outcome = _update({name: value})
        assert outcome["events"] == [] and f"  - {name}: " in _text(outcome), value


def test_one_wrong_object_stops_the_whole_call_and_every_wrong_one_is_named():
    outcome = _update({"seed": 2, "opacity": {"mode": "expression", "expression": "1"},
                       "tx": {"mode": "constant"}, "ty": {"mode": "expression", "expr": "1"}})
    assert outcome["events"] == []
    said = _text(outcome)
    named = [line.split(":")[0] for line in said.splitlines() if line.startswith("  - ")]
    assert named == ["  - opacity", "  - tx"]           # seed and ty are right
    assert '"expression": "1"' in said                  # what was given is shown


def test_a_long_object_and_a_long_list_are_cut_in_the_reason():
    said = _text(_update({f"p{i:03d}": {"mode": "expression", "code": "x" * 5000}
                          for i in range(300)}))
    assert len(said) < 6000 and "p000" in said and "290 more" in said


def test_the_other_name_of_the_argument_is_checked_too():
    outcome = _create({"opacity": {"mode": "expression", "expression": "1"}}, argument="properties")
    assert outcome["events"] == [] and EXPRESSION_FORM in _text(outcome)


@pytest.mark.parametrize("tool,arguments", [
    ("update_td_node_parameters", {"node_path": NODE, "properties": {"tx": {"mode": "bind"}}}),
    ("create_td_node", {"parent_path": "/project1", "node_type": "levelTOP",
                        "parameters": {"tx": {"mode": "bind"}}})])
def test_the_check_does_not_depend_on_the_error_check(tool, arguments):
    outcome = _run(tool, arguments, check=False)
    assert outcome["events"] == [] and BIND_FORM in _text(outcome)


def test_a_refused_wire_sends_nothing_either():
    """The same place: the answer says that nothing was sent, and the read of the error
    check was."""
    outcome = _run("wire_td_node", {"node_path": NODE})
    assert outcome["events"] == [] and "Nothing was sent" in _text(outcome)


# =============================================================================
# What goes out as before
# =============================================================================

# What get_td_node_parameters puts into ``_expressions``, sent back as it is
# (test_parameter_reads.py does the same with what the component's own code gives).
AS_READ = {
    "tx": {"mode": "expression", "expr": "absTime.seconds"},
    "ty": {"mode": "expression", "expr": "op('gone')[0]", "eval_error": "NoneType"},
    "tz": {"mode": "bind", "bindExpr": "op('ctl').par.Z"},
    "rx": {"mode": "bind", "expr": "an unused expression", "bindExpr": "op('ctl').par.X"},
    "ry": {"mode": "export", "exportOP": "/project1/lfo1",
           "exportSource": {"type": "Channel", "name": "chan1"}},
    "rz": {"mode": "export", "expr": "an unused expression"},
}
RIGHT = {
    "a": {"mode": "expression", "expr": ""},            # an empty text, said with its key
    "b": {"mode": "bind", "bindExpr": ""},
    "c": {"mode": "bind", "expr": "op('ctl').par.X"},
    "d": {"mode": "constant", "val": 0},
    "e": {"mode": "constant", "value": False},
    "f": {"mode": "Constant", "val": ""},
    "g": {"mode": "EXPRESSION", "expr": "1", "value": 1.0},
    "h": 2.5, "i": "text", "j": None, "k": [1, 2], "l": True,
}


@pytest.mark.parametrize("write,argument", [(_update, "properties"), (_create, "parameters")],
                         ids=["update", "create"])
@pytest.mark.parametrize("values", [AS_READ, RIGHT], ids=["as_read", "right"])
def test_a_right_object_goes_out_as_it_is(write, argument, values):
    outcome = write(values)
    assert outcome["failure"] is False
    assert _edit_body(outcome)[argument] == values


def test_a_value_that_is_no_object_of_names_is_left_to_the_component():
    assert _edit_body(_update(["seed", 2]))["properties"] == ["seed", 2]


# =============================================================================
# What the tool texts say
# =============================================================================

def _tool(name):
    return next(t for t in live.TD_LIVE_TOOLS if t.name == name)


def test_update_states_the_form_and_create_points_to_it():
    update = _tool("update_td_node_parameters").description
    assert '{"mode": "expression", "expr": "..."}' in update
    assert '{"mode": "bind", "bindExpr": "..."}' in update
    assert '{"mode": "constant", "val": ...}' in update
    create = _tool("create_td_node").inputSchema["properties"]["parameters"]["description"]
    assert "update_td_node_parameters" in create and "expressions" in create
    assert '"expr"' not in create and '"expr"' not in _tool("create_td_node").description
