"""``create_td_node`` sets starting parameters in the creating call (ticket 09).

The webserver's create step has taken a ``parameters`` object since before
MCP API 1.6.0 and reports each one (set, not set with the reason, read back
differently) since 1.6.0. The tool now offers it, with the same read-back as
``update_td_node_parameters``; ``properties`` is taken as another spelling.
Unknown ARGUMENT names are still refused before anything is sent. A parameter
name the node does not have creates the node and names what was not set, and the
call is marked failed (what was asked did not all happen). An older component
that does not report on the parameters is said to be older.

Seams: ``TouchDesignerApiService.create_node`` with a faked ``td.op``; the live
server's ``tools/call`` handler with a fake HTTP client.
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
import sys
import types
from unittest import mock

import httpx
import pytest
from mcp import types as mcp_types

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES_DIR = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_API_SERVICE_PY = os.path.join(_MODULES_DIR, "mcp", "services", "api_service.py")


def _load_api_service():
    if _MODULES_DIR not in sys.path:
        sys.path.append(_MODULES_DIR)
    sys.modules.setdefault("td", mock.MagicMock(name="td"))
    sys.modules.setdefault("tdu", mock.MagicMock(name="tdu"))
    spec = importlib.util.spec_from_file_location("td_webserver_api_service_create_pars",
                                                  _API_SERVICE_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


api = _load_api_service()


# ---- the component -------------------------------------------------------------

class _FloatPar:
    def __init__(self, hi=None):
        self._val, self._hi = 0.0, hi

    @property
    def val(self):
        return self._val

    @val.setter
    def val(self, v):
        v = float(v)
        self._val = min(v, self._hi) if self._hi is not None else v


class _Node:
    valid = True
    OPType = "glslTOP"
    nodeX = nodeY = 0

    def __init__(self):
        self.path, self.name = "/project1/glsl1", "glsl1"
        self.par = types.SimpleNamespace(amp=_FloatPar(), gain=_FloatPar(hi=1.0))
        self.docked = []


class _Parent:
    valid = True
    path = "/project1"

    def __init__(self, made):
        self.made = made

    def create(self, node_type, name=None):
        return self.made

    @property
    def children(self):
        return []


@pytest.fixture
def made(monkeypatch):
    node = _Node()
    monkeypatch.setattr(api.td, "op", lambda p: _Parent(node))
    monkeypatch.setattr(api, "_child_named", lambda parent, name: None)
    monkeypatch.setattr(api, "_bridge_refusal", lambda *a, **k: None)
    svc = api.TouchDesignerApiService()
    monkeypatch.setattr(svc, "_ensure_restore_point_tracked", lambda: None)
    return svc, node


def test_create_counts_what_it_read_back(made, monkeypatch):
    svc, node = made
    monkeypatch.setattr(api, "_run_glsl_receipt", lambda *a: None)
    d = svc.create_node("/project1", "glslTOP", "glsl1",
                        parameters={"amp": 0.5, "gain": 4})["data"]
    assert d["parameters"]["set"] == ["amp", "gain"]
    assert d["parameters"]["readBackChecked"] == 2
    assert d["parameters"]["readBackDiffers"] == {"gain": 1.0}
    assert node.par.amp.val == 0.5


def test_create_with_parameters_on_a_glsl_op_carries_the_compile_receipt(made, monkeypatch):
    svc, _ = made
    seen = []
    monkeypatch.setattr(api, "_run_glsl_receipt",
                        lambda node, props: seen.append(props) or {"ok": True, "compile_failed": False})
    d = svc.create_node("/project1", "glslTOP", "glsl1", parameters={"amp": 1})["data"]
    assert seen == [{"amp": 1}]
    assert d["glslStatus"] == {"ok": True, "compile_failed": False}


def test_create_without_parameters_runs_no_receipt(made, monkeypatch):
    svc, _ = made
    monkeypatch.setattr(api, "_run_glsl_receipt", mock.Mock(side_effect=AssertionError))
    d = svc.create_node("/project1", "glslTOP", "glsl1")["data"]
    assert "parameters" not in d and "glslStatus" not in d


# ---- the client ---------------------------------------------------------------

class _FakeClient:
    def __init__(self, data, sent):
        self.data, self.sent = data, sent

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def post(self, endpoint, json=None):
        self.sent.append((endpoint, json))
        return httpx.Response(200, json=self.data)


@pytest.fixture
def live(live_server, monkeypatch):
    client = live_server.td_live_client
    monkeypatch.setattr(client.td_stall_probe, "diagnose", lambda *a, **k: None)
    handler = live_server.app.request_handlers[mcp_types.CallToolRequest]

    def call(args, data):
        sent = []
        monkeypatch.setattr(client, "TDClient", lambda **kw: _FakeClient(data, sent))
        req = mcp_types.CallToolRequest(
            method="tools/call",
            params=mcp_types.CallToolRequestParams(
                name="create_td_node",
                arguments={"parent_path": "/project1", "node_type": "noiseTOP", **args}))
        result = asyncio.run(handler(req)).root
        return result.isError, "\n".join(c.text for c in result.content if c.type == "text"), sent

    return call


def _ok(data):
    return {"success": True, "data": data}


_NODE = {"name": "noise1", "type": "noiseTOP", "path": "/project1/noise1",
         "nodeX": 0, "nodeY": 0, "placed": True, "nameChecked": True}


def test_the_tool_offers_parameters():
    tool = next(t for t in _tools() if t.name == "create_td_node")
    props = tool.inputSchema["properties"]
    assert props["parameters"]["type"] == "object"
    assert "parameters" not in tool.inputSchema["required"]
    assert "parameters" in tool.description


def _client_module():
    spec = importlib.util.spec_from_file_location(
        "td_live_client_create_pars", os.path.join(_REPO_ROOT, "MCP", "live_client", "td_live_client.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tools():
    return _client_module().TD_LIVE_TOOLS


def test_parameters_are_sent_and_all_read_back_as_asked(live):
    report = {"set": ["amp", "period"], "failed": [], "readBackDiffers": {}, "readBackChecked": 2}
    is_error, text, sent = live({"node_name": "noise1", "parameters": {"amp": 2, "period": 4}},
                                _ok({**_NODE, "parameters": report}))
    assert is_error is False
    assert sent[0][1]["parameters"] == {"amp": 2, "period": 4}
    assert "2 parameters set, read back as asked" in text


def test_properties_is_taken_as_another_spelling(live):
    report = {"set": ["amp"], "failed": [], "readBackDiffers": {}, "readBackChecked": 1}
    is_error, _, sent = live({"properties": {"amp": 2}}, _ok({**_NODE, "parameters": report}))
    assert is_error is False
    assert sent[0][1]["parameters"] == {"amp": 2}


def test_a_value_read_back_differently_is_named(live):
    report = {"set": ["type"], "failed": [], "readBackDiffers": {"type": "harmonic"},
              "readBackChecked": 1}
    is_error, text, _ = live({"parameters": {"type": "Harmonic"}},
                             _ok({**_NODE, "parameters": report}))
    assert is_error is False
    assert "type: TouchDesigner holds 'harmonic' (asked 'Harmonic')" in text


def test_a_parameter_name_the_node_lacks_is_named_and_the_call_marked_failed(live):
    report = {"set": ["amp"], "failed": [{"name": "ampp", "reason": "Property not found on node"}],
              "readBackDiffers": {}, "readBackChecked": 1}
    is_error, text, _ = live({"parameters": {"amp": 2, "ampp": 3}},
                             _ok({**_NODE, "parameters": report}))
    assert is_error is True
    assert "Created node: noise1" in text  # the node is there
    assert "ampp: Property not found on node" in text
    assert "update_td_node_parameters" in text and "/project1/noise1" in text


def test_parameters_that_are_not_an_object_are_refused_before_sending(live):
    is_error, text, sent = live({"parameters": ["amp", 1]}, _ok(_NODE))
    assert is_error is True and sent == []  # the MCP schema check, where there is one
    assert "object" in text


def test_the_handler_itself_refuses_parameters_that_are_not_an_object(monkeypatch):
    client = _client_module()
    sent = []
    monkeypatch.setattr(client, "TDClient", lambda **kw: _FakeClient(_ok(_NODE), sent))
    out = asyncio.run(client.create_td_node(
        {"parent_path": "/p", "node_type": "noiseTOP", "parameters": "amp=1"}))
    assert isinstance(out, client.LiveFailure) and sent == []
    assert "parameters must be an object" in out[0].text and "Nothing was created" in out[0].text


def test_unknown_argument_names_are_still_refused(live):
    is_error, text, sent = live({"params": {"amp": 1}}, _ok(_NODE))
    assert is_error is True and sent == []
    assert "Nothing was sent to TouchDesigner" in text


def test_two_different_spellings_are_refused(live):
    is_error, text, sent = live({"parameters": {"amp": 1}, "properties": {"amp": 2}}, _ok(_NODE))
    assert is_error is True and sent == []


def test_an_older_component_that_does_not_report_is_said_to_be_older(live):
    is_error, text, _ = live({"parameters": {"amp": 2}}, _ok(dict(_NODE)))
    assert is_error is False
    assert "did not report" in text and "older" in text
    assert "get_td_node_parameters" in text


def test_without_parameters_nothing_about_them_is_sent_or_said(live):
    is_error, text, sent = live({}, _ok(_NODE))
    assert "parameters" not in sent[0][1]
    assert "parameters" not in text.lower()


def test_a_glsl_receipt_on_create_reaches_the_caller(live):
    report = {"set": ["pixeldat"], "failed": [], "readBackDiffers": {}, "readBackChecked": 1}
    gs = {"ok": False, "compile_failed": True, "compiler_errors": ["ERROR: 0:3: 'x' : undeclared"]}
    is_error, text, _ = live({"parameters": {"pixeldat": "p"}},
                             _ok({**_NODE, "parameters": report, "glslStatus": gs}))
    assert "undeclared" in text
