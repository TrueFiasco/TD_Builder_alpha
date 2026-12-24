"""The smaller live-bridge faults of the December code review (ticket 68).

Each item of the ticket has its test here, on unusual inputs:

* finding 9: a retry of ``create_td_node`` after a timeout, with a name
  TouchDesigner cleans (``noise 1`` -> ``noise_1``), would make a second node.
  NOT REAL: measured on TouchDesigner 2025.33550 (2026-12-23), ``create()`` cleans
  nothing, it refuses such a name (``Illegal node name specified``) and makes no
  node. The tool now refuses the name itself and gives the legal form;
* finding 21: one parameter too large for a page made ``get_td_node_parameters``
  answer an empty page whose "call again with offset=N" never moved;
* a script raising ``SystemExit`` left the bridge's handler and got no answer;
* a JSON answer cut at the answer limit did not say that the JSON was cut;
* a failed result (``success: false``) is a tool error for EVERY live tool;
* an Increment Filename preference that reads as nothing or as a word is left
  alone, never written back;
* ticket 50: an older component and the Follow Agent switch (pinned as intended,
  see the test's docstring).

The assertions the simplify pass weakened (finding 16) are back in their own files:
test_create_node_taken_name.py, test_live_network_tools.py,
tests/engine/test_expert_expertise.py and tests/engine/test_node_overlap.py.

Seams: the webserver's service with stand-ins for ``td``; the client's handlers and
the live server's ``tools/call`` handler with a fake HTTP client.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import types

import httpx
import pytest
from live_fakes import load_webserver_module as _load
from mcp import types as mcp_types

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES_DIR = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_API_SERVICE_PY = os.path.join(_MODULES_DIR, "mcp", "services", "api_service.py")

api = _load(_API_SERVICE_PY, "td_webserver_api_service_small_faults")


@pytest.fixture(autouse=True)
def _restore_points_in_tmp(monkeypatch, tmp_path):
    monkeypatch.setenv("TD_RESTORE_DIR", str(tmp_path / "restore_points"))


@pytest.fixture
def service(monkeypatch):
    svc = api.TouchDesignerApiService()
    monkeypatch.setattr(svc, "_ensure_restore_point_tracked", lambda: None)
    return svc


# =============================================================================
# Finding 9: create_td_node with a name a node cannot have
#
# Measured on TouchDesigner 2025.33550 (2026-12-23, in a scratch container):
#   name asked   tdu.legalName   create(noiseTOP, name)
#   "noise 1"    "noise_1"       tdError: Illegal node name specified
#   "noise-1"    "noise_1"       tdError (same)
#   "noise.1"    "noise_1"       tdError
#   "noise#1"    "noise_1"       tdError
#   "noise1 "    "noise1_"       tdError
#   " noise1"    "_noise1"       tdError
#   "nöise"      "n_ise"         tdError
#   "noise/1"    "noise/1"       tdError (legalName leaves it; create() decides)
#   "1noise", "Noise1", "noise_1": unchanged, created under that name
# So a name is never cleaned on the way in, and a retry cannot make a second node.
# =============================================================================

def _legal_name(name):
    """What ``tdu.legalName`` does to a node name: every character a name cannot
    hold becomes an underscore."""
    return re.sub(r"[^A-Za-z0-9_]", "_", str(name))


class _IllegalName(Exception):
    """Stands in for TouchDesigner's ``tdError``."""


class _Op:
    valid = True

    def __init__(self, name, op_type="noiseTOP", parent="/project1"):
        self.name, self.OPType, self.path = name, op_type, f"{parent}/{name}"
        self.nodeX = self.nodeY = 0
        self.docked = []
        self.par = types.SimpleNamespace()


class _Parent:
    """A component whose ``create`` names a node as TouchDesigner does: a name a
    node cannot have is refused, and a number is added when the name is taken."""

    valid = True
    path = "/project1"

    def __init__(self):
        self.children = []
        self.create_calls = []

    def create(self, node_type, name=None):
        self.create_calls.append(name)
        if name and _legal_name(name) != name:
            raise _IllegalName(f"Illegal node name specified Value:({node_type!r}, {name!r})")
        name = name or "noise1"
        taken = {c.name for c in self.children}
        final, n = name, 1
        while final in taken:
            n += 1
            final = f"{name.rstrip('0123456789')}{n}"
        made = _Op(final, node_type)
        self.children.append(made)
        return made


@pytest.fixture
def creating(service, monkeypatch):
    parent = _Parent()
    monkeypatch.setattr(api.td, "op", lambda path: parent)
    monkeypatch.setattr(api.tdu, "legalName", _legal_name, raising=False)
    monkeypatch.setattr(service, "_get_node_summary", lambda n: {"name": n.name})
    return types.SimpleNamespace(svc=service, parent=parent)


@pytest.mark.parametrize("asked, legal", [
    ("noise 1", "noise_1"), ("noise-1", "noise_1"), ("noise.1", "noise_1"),
    ("noise1 ", "noise1_"), (" noise1", "_noise1"), ("n\u00f6ise", "n_ise"),
])
def test_a_name_a_node_cannot_have_is_refused_with_its_legal_form(creating, asked, legal):
    r = creating.svc.create_node("/project1", "noiseTOP", asked)
    assert r["success"] is False
    assert creating.parent.create_calls == [], "TouchDesigner was asked, and would have raised"
    assert creating.parent.children == []
    assert r["error"] == (
        f"`{asked}` is not a name a node can have, and TouchDesigner refuses it. Nothing "
        f"was created. With each character a node name cannot hold replaced by `_` it is "
        f"`{legal}`. Call create_td_node again with `{legal}` or another legal name."
    )
    assert r["legalName"] == legal and "existing" not in r


def test_the_refusal_names_the_node_that_carries_the_legal_form(creating):
    """The case the review had in mind: ``noise_1`` is there and ``noise 1`` is asked
    again. Nothing is made (on 33550 nothing could be), and the answer points at the
    node there."""
    assert creating.svc.create_node("/project1", "noiseTOP", "noise_1")["success"] is True
    again = creating.svc.create_node("/project1", "noiseTOP", "noise 1")
    assert [c.name for c in creating.parent.children] == ["noise_1"]
    assert creating.parent.create_calls == ["noise_1"]
    assert again["success"] is False
    assert again["error"].endswith(
        "it is `noise_1`. A node named `noise_1` already exists at /project1/noise_1 "
        "(noiseTOP): use it, or call create_td_node again with another legal name."
    )
    assert again["existing"] == {"name": "noise_1", "type": "noiseTOP", "path": "/project1/noise_1"}


def test_a_legal_name_that_is_taken_reads_as_before(creating):
    creating.svc.create_node("/project1", "noiseTOP", "noise1")
    again = creating.svc.create_node("/project1", "noiseTOP", "noise1")
    assert again["error"].startswith("A node named `noise1` already exists at /project1/noise1")
    assert "timed out" in again["error"] and "legalName" not in again


@pytest.mark.parametrize("name", ["1noise", "Noise1", "noise_1"])
def test_a_legal_name_is_created_under_that_name(creating, name):
    made = creating.svc.create_node("/project1", "noiseTOP", name)
    assert made["success"] is True and made["data"]["name"] == name


def test_without_the_legal_name_helper_touchdesigner_decides(service, monkeypatch):
    """An interpreter without ``tdu.legalName`` (or one that raises): a legal name
    is created and then found taken as before, and a name a node cannot have goes
    to ``create()``, whose refusal is passed on."""
    parent = _Parent()
    monkeypatch.setattr(api.td, "op", lambda path: parent)
    monkeypatch.setattr(service, "_get_node_summary", lambda n: {"name": n.name})

    def boom(name):
        raise RuntimeError("no such helper")

    monkeypatch.setattr(api.tdu, "legalName", boom, raising=False)
    assert service.create_node("/project1", "noiseTOP", "noise1")["success"] is True
    assert service.create_node("/project1", "noiseTOP", "noise1")["success"] is False
    with pytest.raises(_IllegalName):
        service.create_node("/project1", "noiseTOP", "noise 1")
    assert [c.name for c in parent.children] == ["noise1"]


# =============================================================================
# A script that raises SystemExit
# =============================================================================

@pytest.mark.parametrize("script, shown", [
    ("print('before')\nraise SystemExit(3)", "SystemExit(3)"),
    # In TouchDesigner 2025.33550 sys.exit() raises nothing (TouchDesigner replaces
    # it: it prints "System exit requested with arguments: ..." and the script goes
    # on, measured 2026-12-23). Here, in plain Python, it raises like the line above.
    ("import sys\nsys.exit()", "SystemExit()"),
    ("raise KeyboardInterrupt", "KeyboardInterrupt()"),
])
def test_a_script_that_exits_gets_an_error_answer(service, monkeypatch, script, shown):
    monkeypatch.setattr(api.td, "ui", types.SimpleNamespace(), raising=False)
    try:
        r = service.exec_python_script(script, script_id="exit1")
    except BaseException as escaped:  # noqa: BLE001 - it would stop the whole test run
        pytest.fail(f"{escaped!r} left the handler: the request gets no answer")
    assert r["success"] is False
    assert r["error"].startswith(
        f"Script execution failed: the script raised {shown}. That only stopped the "
        "script: TouchDesigner was not closed and the connection still works."
    )
    # Like any failed script: the session is marked dirty and the result is kept.
    assert service._dirty_since_snapshot is True
    kept = service.get_mutation_status(script_id="exit1")["data"]["script"]
    assert kept["outcome"] == "error" and shown in kept["error"]


def test_output_printed_before_the_exit_is_kept(service, monkeypatch):
    monkeypatch.setattr(api.td, "ui", types.SimpleNamespace(), raising=False)
    r = service.exec_python_script("print('step 1 done')\nraise SystemExit('stop')")
    assert "step 1 done" in r["error"] and "SystemExit('stop')" in r["error"]


def test_an_ordinary_exception_reads_as_before(service, monkeypatch):
    monkeypatch.setattr(api.td, "ui", types.SimpleNamespace(), raising=False)
    r = service.exec_python_script("1 / 0")
    assert r["error"].startswith("Script execution failed: division by zero")


# =============================================================================
# The Increment Filename preference reads as nothing, or as a word
# =============================================================================

class _Prefs(dict):
    def __init__(self, value):
        super().__init__({"general.inc": value})
        self.writes = []

    def __setitem__(self, key, value):
        self.writes.append(value)
        super().__setitem__(key, value)


@pytest.mark.parametrize("odd", [None, "", "on", [2]])
def test_a_preference_that_is_not_a_number_is_never_written(monkeypatch, odd):
    """It was switched to 0 and the odd value written back afterwards: a preference
    this code does not understand must not be set at all."""
    prefs = _Prefs(odd)
    monkeypatch.setattr(api.td, "ui", types.SimpleNamespace(preferences=prefs), raising=False)
    report = {}
    with api._increment_preference_off(report):
        assert prefs["general.inc"] == odd       # as it was, during the save
    assert prefs.writes == []
    assert report["switched_off"] is False and report["restored"] is None
    assert "not a number" in report["read_error"]


@pytest.mark.parametrize("value", [1, 2, 2.0, True])
def test_a_number_is_switched_off_and_put_back(monkeypatch, value):
    prefs = _Prefs(value)
    monkeypatch.setattr(api.td, "ui", types.SimpleNamespace(preferences=prefs), raising=False)
    report = {}
    with api._increment_preference_off(report):
        assert prefs["general.inc"] == 0
    assert prefs.writes == [0, value] and report["restored"] is True


# =============================================================================
# The client
# =============================================================================

@pytest.fixture
def client(live_server, monkeypatch):
    mod = live_server.td_live_client
    monkeypatch.setattr(mod.td_stall_probe, "diagnose", lambda *a, **k: None)
    return mod


class _FakeClient:
    """Stands in for TDClient: answers every request with ``reply``."""

    def __init__(self, reply, sent=None):
        self.reply, self.sent = reply, sent if sent is not None else []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def _go(self, endpoint, **kw):
        self.sent.append((endpoint, kw))
        if isinstance(self.reply, Exception):
            raise self.reply
        return httpx.Response(200, json=self.reply)

    async def get(self, endpoint, params=None):
        return await self._go(endpoint, params=params)

    async def post(self, endpoint, json=None):
        return await self._go(endpoint, json=json)

    async def patch(self, endpoint, json=None):
        return await self._go(endpoint, json=json)

    async def delete(self, endpoint, params=None):
        return await self._go(endpoint, params=params)


def _ok(data):
    return {"success": True, "data": data, "error": None}


# ---- finding 21: one parameter too large for a page --------------------------

def _parameters(client, monkeypatch, data, **args):
    monkeypatch.setattr(client, "TDClient", lambda **kw: _FakeClient(_ok(data)))
    out = asyncio.run(client.get_td_node_parameters({"node_path": "/project1/big", **args}))
    return json.loads(out[0].text), (out[-1].text if len(out) > 1 else "")


def _node(properties, expressions=None, offset=0, total=None):
    node = {"id": 1, "name": "big", "path": "/project1/big", "opType": "textDAT",
            "properties": properties, "parameterCount": total or len(properties),
            "returnedCount": len(properties), "offset": offset, "truncated": False}
    if expressions:
        node["_expressions"] = expressions
    return node


def test_a_huge_expression_does_not_stall_the_paging(client, monkeypatch):
    """The first parameter's expression text alone is over the page budget. The page
    was empty and said "call again with offset=0": the same call, forever."""
    props = {"huge": 1.0, "after1": 2.0, "after2": 3.0}
    body, note = _parameters(client, monkeypatch, _node(
        props, {"huge": {"mode": "expression", "expr": "x" * 30_000}}))
    assert "huge" in body["properties"], "the page came back empty"
    assert body["returnedCount"] >= 1
    assert len(body["_expressions"]["huge"]["expr"]) < 3000
    assert "30000 characters" in body["_expressions"]["huge"]["expr"]
    assert "offset=0" not in note


def test_an_entry_no_page_can_hold_is_shown_short_and_the_page_goes_on(client, monkeypatch):
    """Whatever an entry holds, a page never comes back empty: an entry that does
    not fit even after its long texts were shortened is replaced by a short stand-in
    that says so, and the entries after it follow on the same page."""
    monkeypatch.setattr(client, "ANSWER_MAX_BYTES", 2048)
    monkeypatch.setattr(client, "_PAR_NOTE_RESERVE", 512)
    props = {"wide": ["v"] * 2000, "after1": 2.0}
    exprs = {"wide": {"mode": "expression", "expr": "e" * 1900, "bindExpr": "b" * 1900}}
    body, _note = _parameters(client, monkeypatch, _node(props, exprs, offset=4, total=6))
    assert "too large" in body["properties"]["wide"] and "read it with a script" in body["properties"]["wide"]
    assert "too large" in body["_expressions"]["wide"]["note"]
    assert body["properties"]["after1"] == 2.0 and body["returnedCount"] == 2


def test_after_a_stand_in_the_list_is_still_cut_between_whole_entries(client, monkeypatch):
    monkeypatch.setattr(client, "ANSWER_MAX_BYTES", 2048)
    monkeypatch.setattr(client, "_PAR_NOTE_RESERVE", 512)
    props = {"wide": ["v"] * 2000, **{f"p{i}": "w" * 300 for i in range(10)}}
    body, note = _parameters(client, monkeypatch, _node(props, offset=4, total=15))
    assert "too large" in body["properties"]["wide"]
    assert 1 <= body["returnedCount"] < 11 and body["truncated"] is True
    assert list(body["properties"]) == list(props)[:body["returnedCount"]]
    assert body["nextOffset"] == 4 + body["returnedCount"]
    assert f"offset={body['nextOffset']}" in note


def test_every_page_moves_forward_until_the_end(client, monkeypatch):
    """Paging by the answer's own nextOffset always reaches the last parameter."""
    monkeypatch.setattr(client, "ANSWER_MAX_BYTES", 4096)
    monkeypatch.setattr(client, "_PAR_NOTE_RESERVE", 512)
    names = [f"p{i:02d}" for i in range(12)]
    values = {n: ("w" * 1500 if i % 3 == 0 else i) for i, n in enumerate(names)}
    exprs = {"p04": {"mode": "expression", "expr": "e" * 9000}}
    seen, offset = [], 0
    for _ in range(40):
        page = {n: values[n] for n in names[offset:]}
        body, _note = _parameters(client, monkeypatch, _node(
            page, {k: v for k, v in exprs.items() if k in page}, offset=offset, total=len(names)))
        assert body["properties"], f"empty page at offset {offset}"
        seen += list(body["properties"])
        if not body.get("truncated"):
            break
        assert body["nextOffset"] > offset
        offset = body["nextOffset"]
    assert seen == names


# ---- a JSON answer cut at the answer limit ------------------------------------

def test_a_cut_method_result_says_the_json_is_cut_and_what_to_do(client, monkeypatch):
    big = {"result": [{"name": f"chan{i}", "vals": list(range(40))} for i in range(400)],
           "undo": {"recorded": True}}
    monkeypatch.setattr(client, "TDClient", lambda **kw: _FakeClient(_ok(big)))
    out = asyncio.run(client.exec_node_method({"node_path": "/project1/n", "method": "chans"}))
    text = out[0].text
    assert len(text.encode("utf-8")) <= client.ANSWER_MAX_BYTES
    with pytest.raises(ValueError):
        json.loads(text)                      # cut in the middle: it cannot parse
    footer = text.split("✂️")[1]
    assert "JSON" in footer and "does not parse" in footer
    # A method call cannot "print less": the script tool's advice does not fit it.
    assert "Print less" not in footer and "execute_python_script" in footer


def test_a_cut_class_answer_says_the_json_is_cut(client, monkeypatch):
    members = [{"name": f"method{i}", "description": "d" * 300} for i in range(300)]
    details = {"name": "containerCOMP", "type": "class", "mode": "full", "description": "",
               "methods": members, "properties": []}
    monkeypatch.setattr(client, "TDClient", lambda **kw: _FakeClient(_ok(details)))
    out = asyncio.run(client.get_td_class_details({"class_name": "containerCOMP", "mode": "full"}))
    footer = out[0].text.split("✂️")[1]
    assert "JSON" in footer and "does not parse" in footer
    assert "mode='chain'" in footer            # its own advice is kept


def test_an_answer_that_fits_is_still_plain_json(client, monkeypatch):
    monkeypatch.setattr(client, "TDClient", lambda **kw: _FakeClient(
        _ok({"result": [1, 2, 3], "undo": {"recorded": True}})))
    out = asyncio.run(client.exec_node_method({"node_path": "/project1/n", "method": "x"}))
    assert json.loads(out[0].text) == {"result": [1, 2, 3]}


def test_a_cut_script_answer_keeps_the_script_advice(client, monkeypatch):
    monkeypatch.setattr(client, "TDClient", lambda **kw: _FakeClient(
        _ok({"result": None, "stdout": "y" * 60_000, "stderr": "", "undo": {"recorded": True}})))
    out = asyncio.run(client.execute_python_script({"script": "print()"}))
    footer = out[0].text.split("✂️")[1]
    assert "Print less" in footer and "JSON" not in footer


# ---- a failed result is a tool error, for every live tool ----------------------

# The arguments each tool needs to reach TouchDesigner. A tool added to the client
# must be added here: the test below fails on a tool it has no arguments for.
_ARGS = {
    "capture_top_output": {"operator_path": "/project1/null1"},
    "get_top_info": {"operator_path": "/project1/null1"},
    "get_cook_performance": {},
    "get_cook_errors": {},
    "get_error_summary": {},
    "capture_network_layout": {"comp_path": "/project1"},
    "get_python_exceptions": {},
    "capture_op_viewer": {"operator_path": "/project1/null1"},
    "get_glsl_status": {"node_path": "/project1/glsl1"},
    "get_td_info": {},
    "get_td_nodes": {"parent_path": "/project1"},
    "get_td_node_parameters": {"node_path": "/project1/n"},
    "create_td_node": {"parent_path": "/project1", "node_type": "noiseTOP"},
    "update_td_node_parameters": {"node_path": "/project1/n", "properties": {"amp": 1}},
    "delete_td_node": {"node_path": "/project1/n"},
    "wire_td_node": {"node_path": "/project1/n", "source_path": "/project1/m"},
    "execute_python_script": {"script": "x = 1"},
    "exec_node_method": {"node_path": "/project1/n", "method": "cook"},
    "get_td_node_errors": {"node_path": "/project1/n"},
    "get_td_classes": {},
    "get_td_class_details": {"class_name": "noiseTOP"},
    "get_td_module_help": {"target": "td"},
    "save_td_project": {},
    "get_mutation_status": {},
}
_REASON = "TouchDesigner said no: reason 4711"


def test_the_arguments_table_names_every_live_tool(client):
    assert sorted(_ARGS) == sorted(t.name for t in client.TD_LIVE_TOOLS)
    assert sorted(_ARGS) == sorted(client.TD_LIVE_HANDLERS)


@pytest.mark.parametrize("tool", sorted(_ARGS))
def test_a_failed_result_is_a_tool_error_for_every_live_tool(live_server, client, monkeypatch, tool):
    sent = []
    reply = {"success": False, "data": None, "error": _REASON, "errorCategory": "validation"}
    monkeypatch.setattr(client, "TDClient", lambda **kw: _FakeClient(reply, sent))
    handler = live_server.app.request_handlers[mcp_types.CallToolRequest]
    req = mcp_types.CallToolRequest(
        method="tools/call", params=mcp_types.CallToolRequestParams(name=tool, arguments=_ARGS[tool]))
    result = asyncio.run(handler(req)).root
    text = "\n".join(c.text for c in result.content if c.type == "text")
    assert sent, f"{tool} never reached TouchDesigner: the arguments table is wrong"
    assert result.isError is True, f"{tool} reported a failed result as a success"
    assert _REASON in text


# ---- ticket 50: an older component and the Follow Agent switch -----------------

def test_an_older_component_says_it_cannot_follow_in_get_td_info_only(client, monkeypatch):
    """The switch is a parameter on the webserver component. A component older than
    1.13.0 has no such parameter, so nobody can have switched following on there and
    no edit is "ignored": get_td_info says the component cannot follow, and an edit
    answer adds nothing (a sentence on every edit, for a switch that is off by
    default and cannot be on, would be noise). An edit answer from such a component
    reads the same as one from a current component with the switch off. (The value is
    a fraction: where such a component writes a text or a whole number, the client
    says since ticket 108 that it does not check menu values.)"""
    older = {"path": "/project1/n", "updated": ["amp"], "failed": [],
             "readBackChecked": 1, "readBackDiffers": {}, "undo": {"recorded": True}}
    monkeypatch.setattr(client, "TDClient", lambda **kw: _FakeClient(_ok(older)))
    out = asyncio.run(client.update_td_node_parameters(
        {"node_path": "/project1/n", "properties": {"amp": 0.5}}))
    assert out[0].text == "Updated 1 parameters on /project1/n, read back as asked."

    info = {"server": "TouchDesigner", "version": "099.2025.33550", "mcpApiVersion": "1.12.0"}
    monkeypatch.setattr(client, "TDClient", lambda **kw: _FakeClient(_ok(info)))
    text = asyncio.run(client.get_td_info({}))[0].text
    assert "| Follow agent | not available" in text and "older than 1.13.0" in text
