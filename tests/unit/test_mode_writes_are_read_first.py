"""An expression, bind or constant edit is read whole before the parameter is touched
(ticket 190, the component's half).

``{"mode": "expression", "expression": "me.time.frame"}`` deleted the parameter's
expression: a text under another key than ``expr`` counted as an empty one, which makes the
parameter a constant, and the answer counted it as updated. A constant without a value
changed the mode before it failed.

Since MCP API 1.20.0 an object that is not understood is refused with the right form in the
reason and nothing is changed, and a write TouchDesigner refuses leaves the mode and the text
that were there.

HERMETIC: ``Par`` treats what a script writes as TouchDesigner 2025.33550 does (read live on
2026-12-23): an empty expression removes the text and makes the mode constant, a constant
keeps the text of the expression, a number parameter raises for None and for an object, and a
text parameter takes both and keeps their text.
"""
from __future__ import annotations

import enum
import os
import types

import pytest
from live_fakes import MODULES_DIR, load_webserver_module

api = load_webserver_module(
    os.path.join(MODULES_DIR, "mcp", "services", "api_service.py"),
    "td_webserver_api_service_mode_writes")


class Mode(enum.Enum):
    CONSTANT = 0
    EXPRESSION = 1
    EXPORT = 2
    BIND = 3


class Par:
    """One parameter; ``takes`` names the members it lets a script write."""

    def __init__(self, name, val=0.5, expr="", bind="", mode=Mode.CONSTANT, error=None,
                 takes=("expr", "bindExpr", "val"), **more):
        self.name, self.style, self._takes = name, "Str" if isinstance(val, str) else "Float", takes
        self._val, self._expr, self._bind, self._mode, self._error = val, expr, bind, mode, error
        self.__dict__.update(more)

    def _write(self, member):
        if member not in self._takes:
            raise RuntimeError(f"Cannot set {member} on this parameter.")

    @property
    def mode(self):
        return self._mode

    @mode.setter
    def mode(self, mode):
        self._mode = mode

    @property
    def expr(self):
        return self._expr

    @expr.setter
    def expr(self, text):
        self._write("expr")
        self._expr = "" if text is None else str(text)
        self._mode = Mode.EXPRESSION if self._expr else Mode.CONSTANT

    @property
    def bindExpr(self):
        return self._bind

    @bindExpr.setter
    def bindExpr(self, text):
        self._write("bindExpr")
        self._bind = "" if text is None else str(text)
        self._mode = Mode.BIND

    @property
    def val(self):
        return self._val

    @val.setter
    def val(self, value):
        self._write("val")
        if self.style == "Str":
            self._val = "" if value is None else str(value)
        else:
            try:
                self._val = float(value)
            except (TypeError, ValueError):
                raise RuntimeError("Cannot cast value to a numeric object.") from None

    def eval(self):
        if self._error:
            raise RuntimeError(self._error)
        return self._val

    @property
    def state(self):
        return self._mode.name, self._expr, self._bind, self._val


class Node:
    valid = True
    OPType, id, comment = "noiseTOP", 3, "kept"

    def __init__(self, *pars):
        self.path, self.name, self.docked = "/project1/noise1", "noise1", []
        self.par = types.SimpleNamespace(**{p.name: p for p in pars})
        self._pars = pars

    def pars(self, *patterns):
        return list(self._pars)


@pytest.fixture
def write(monkeypatch):
    """``write(node, {name: value})``: the update tool's answer."""
    monkeypatch.setattr(api, "_bridge_refusal", lambda *a, **k: None)
    monkeypatch.setattr(api, "_run_glsl_receipt", lambda *a: None)
    monkeypatch.setattr(api.td, "OP", Node, raising=False)
    service = api.TouchDesignerApiService()
    monkeypatch.setattr(service, "_ensure_restore_point_tracked", lambda: None)

    def go(node, properties):
        monkeypatch.setattr(api.td, "op", lambda path: node)
        return service.update_node(node.path, properties)

    go.service = service
    return go


FRAME = "absTime.frame"


def driven(**more):
    """A number parameter that follows an expression."""
    return Par("period", val=1.5, expr=FRAME, mode=Mode.EXPRESSION, **more)


def titled(**more):
    """A text parameter that follows one: TouchDesigner takes any object for its value."""
    return Par("text", val="hello", expr="me.name", mode=Mode.EXPRESSION, **more)


# =============================================================================
# What is refused, and what it says
# =============================================================================

@pytest.mark.parametrize("asked, form", [
    ({"mode": "expression", "expression": "me.time.frame"},
     '{"mode": "expression", "expr": "me.time.frame"}'),
    ({"mode": "expression", "value": "me.time.frame"},
     '{"mode": "expression", "expr": "me.time.frame"}'),
    ({"mode": "bind", "bind": "op('a').par.tx"},
     '{"mode": "bind", "bindExpr": "op(\'a\').par.tx"}'),
    ({"mode": "constant", "constant": 4}, '{"mode": "constant", "val": 4}'),
    ({"expr": "me.time.frame"}, '{"mode": "expression", "expr": "me.time.frame"}'),
    ({"expression": "me.time.frame"}, '{"mode": "expression", "expr": "me.time.frame"}'),
    ({"bindExpr": "op('a').par.tx"}, '{"mode": "bind", "bindExpr": "op(\'a\').par.tx"}'),
    ({"value": 4}, '{"mode": "constant", "val": 4}'),
    ({"mode": "expression"}, '{"mode": "expression", "expr": "<text>"}'),
    ({"mode": "bind"}, '{"mode": "bind", "bindExpr": "<text>"}'),
    ({"mode": "constant"}, '{"mode": "constant", "val": <value>}'),
    ({"mode": "expression", "expr": None}, '{"mode": "expression", "expr": "<text>"}'),
    ({"mode": "expression", "expr": 4}, '{"mode": "expression", "expr": "4"}'),
    ({"mode": "constant", "val": None}, '{"mode": "constant", "val": <value>}'),
    ({"mode": "constant", "val": {"a": 1}}, '{"raw": {"a": 1}}'),
    ({"a": 1}, '{"mode": "expression", "expr": "<text>"}'),
    ({}, '{"mode": "expression", "expr": "<text>"}'),
])
@pytest.mark.parametrize("make", [driven, titled])
def test_an_object_that_is_not_understood_changes_nothing_and_shows_the_form(
        write, make, asked, form):
    par = make()
    before = par.state
    answer = write(Node(par), {par.name: asked})
    assert answer["success"] is False and par.state == before
    [refused] = answer["failed"]
    assert refused["name"] == par.name and form in refused["reason"]
    assert "Nothing was changed" in refused["reason"]


@pytest.mark.parametrize("mode, start", [
    ("expression", "an expression is"), ("bind", "a bind is"), ("constant", "a constant is")])
def test_the_reason_begins_with_the_kind_that_was_meant(write, mode, start):
    [refused] = write(Node(driven()), {"period": {"mode": mode}})["failed"]
    assert refused["reason"].startswith(start + " written as {")


def test_the_other_names_of_the_call_are_still_written(write):
    par, amp = driven(), Par("amp", 1.0)
    data = write(Node(par, amp), {"period": {"mode": "expression", "expression": "1"},
                                  "amp": 0.25})["data"]
    assert data["updated"] == ["amp"] and amp.val == 0.25
    assert [f["name"] for f in data["failed"]] == ["period"] and par.expr == FRAME


def test_an_attribute_of_the_node_takes_no_object_either(write):
    node = Node(driven())
    answer = write(node, {"comment": {"mode": "constant", "val": "new"}})
    assert answer["success"] is False and node.comment == "kept"
    assert "is no parameter" in answer["failed"][0]["reason"]


# =============================================================================
# What is written
# =============================================================================

@pytest.mark.parametrize("asked, state", [
    ({"mode": "expression", "expr": "me.digits"}, ("EXPRESSION", "me.digits", "", 1.5)),
    ({"mode": "Expression", "expr": "me.digits", "eval_error": "x"},
     ("EXPRESSION", "me.digits", "", 1.5)),
    ({"mode": "bind", "bindExpr": "op('a').par.tx"}, ("BIND", FRAME, "op('a').par.tx", 1.5)),
    ({"mode": "bind", "expr": "op('a').par.tx"}, ("BIND", FRAME, "op('a').par.tx", 1.5)),
    ({"mode": "constant", "val": 4}, ("CONSTANT", FRAME, "", 4.0)),
    ({"mode": "constant", "value": 4}, ("CONSTANT", FRAME, "", 4.0)),
    ({"mode": "export"}, ("EXPORT", FRAME, "", 1.5)),
])
def test_each_form_is_written_and_read_back(write, asked, state):
    par = driven()
    data = write(Node(par), {"period": asked})["data"]
    assert data["updated"] == ["period"] and data["failed"] == []
    assert data["readBackDiffers"] == {}
    assert par.state == state


def test_an_empty_text_under_its_own_key_removes_the_expression_and_that_is_said(write):
    par = driven()
    data = write(Node(par), {"period": {"mode": "expression", "expr": ""}})["data"]
    assert par.state == ("CONSTANT", "", "", 1.5)
    assert data["readBackDiffers"] == {"period": {"mode": "constant", "expr": ""}}


def test_raw_still_writes_any_value(write):
    par = Par("text", val="hello")
    data = write(Node(par), {"text": {"raw": {"a": 1}}})["data"]
    assert data["updated"] == ["text"] and par.val == "{'a': 1}"


def test_what_the_read_tool_gives_can_be_sent_back_as_it_is(write):
    node = Node(
        driven(error="name 'x' is not defined"),
        Par("tx", expr="me.unused", bind="op('a').par.tx", mode=Mode.BIND),
        Par("ty", mode=Mode.EXPORT, exportOP=types.SimpleNamespace(path="/project1/lfo1"),
            exportSource=types.SimpleNamespace(name="chan1")))
    before = [par.state for par in node.pars()]
    write(node, {"amp": 1})                          # any call: it hands out the node
    given = write.service.get_node_detail(node.path)["data"]["_expressions"]
    assert given["period"] == {"mode": "expression", "expr": FRAME,
                               "eval_error": "name 'x' is not defined"}
    assert given["tx"] == {"mode": "bind", "expr": "me.unused", "bindExpr": "op('a').par.tx"}
    assert given["ty"]["exportOP"] == "/project1/lfo1"
    data = write(node, given)["data"]
    assert data["updated"] == ["period", "tx", "ty"] and data["failed"] == []
    assert data["readBackDiffers"] == {} and [p.state for p in node.pars()] == before


# =============================================================================
# A write TouchDesigner refuses
# =============================================================================

@pytest.mark.parametrize("par, asked, why", [
    (Par("period", 1.5, takes=("val",)), {"mode": "expression", "expr": "1"}, "Cannot set expr"),
    (Par("period", 1.5, takes=("val",)), {"mode": "bind", "bindExpr": "x"}, "Cannot set bindExpr"),
    (driven(), {"mode": "constant", "val": "abc"}, "Cannot cast value to a numeric object."),
])
def test_a_write_that_fails_leaves_the_mode_and_the_text_that_were_there(
        write, par, asked, why):
    before = par.state
    answer = write(Node(par), {"period": asked})
    assert answer["success"] is False and par.state == before
    assert why in answer["failed"][0]["reason"]
    assert "readBackDiffers" not in answer and "updated" not in answer


def test_a_mode_that_cannot_be_put_back_is_said(write):
    class OneWay(Par):
        """Its mode can leave the expression but not come back."""

        @Par.mode.setter
        def mode(self, mode):
            if mode is Mode.EXPRESSION:
                raise RuntimeError("no way back")
            self._mode = mode

    par = OneWay("period", 1.5, expr=FRAME, mode=Mode.EXPRESSION)
    [refused] = write(Node(par), {"period": {"mode": "constant", "val": "abc"}})["failed"]
    assert "Cannot cast value to a numeric object." in refused["reason"]
    assert "its mode is now constant" in refused["reason"] and "no way back" in refused["reason"]
