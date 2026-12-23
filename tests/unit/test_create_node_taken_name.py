"""``create_td_node`` with a name that is taken creates nothing and says what is there
(ticket 10; owner's answer 2026-12-18: "refuse and tell").

Before MCP API 1.10.0, TouchDesigner's ``create()`` added a number (``noise1`` ->
``noise2``) and the answer warned. A retry after a client timeout therefore made a
second node. Now the webserver looks for a child with exactly that name first, of
any type, and refuses: the answer names the node, its type and its path, and says to
use it or choose another name. Scripts are not affected (``create()`` in a script
still numbers). An older component still adds the number; the client then says so.

Seams: ``TouchDesignerApiService.create_node`` with a faked ``td.op``; the client
handler with a faked HTTP client.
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

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES_DIR = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_API_SERVICE_PY = os.path.join(_MODULES_DIR, "mcp", "services", "api_service.py")
_LIVE_PY = os.path.join(_REPO_ROOT, "MCP", "live_client", "td_live_client.py")


def _load_api_service():
    if str(_MODULES_DIR) not in sys.path:
        sys.path.append(str(_MODULES_DIR))
    sys.modules.setdefault("td", mock.MagicMock(name="td"))
    sys.modules.setdefault("tdu", mock.MagicMock(name="tdu"))
    spec = importlib.util.spec_from_file_location("td_webserver_api_service_taken", _API_SERVICE_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


api = _load_api_service()


class _Op:
    valid = True

    def __init__(self, name, op_type="noiseTOP", parent="/project1", docked=()):
        self.name = name
        self.OPType = op_type
        self.path = f"{parent}/{name}"
        self.nodeX = self.nodeY = 0
        self.docked = list(docked)
        self.par = types.SimpleNamespace()


class _Parent:
    valid = True
    path = "/project1"

    def __init__(self, children, made=None):
        self.children = list(children)
        self.made = made
        self.calls = []

    def create(self, node_type, name=None):
        self.calls.append((node_type, name))
        return self.made


@pytest.fixture
def service(monkeypatch):
    svc = api.TouchDesignerApiService()
    monkeypatch.setattr(svc, "_ensure_restore_point_tracked", lambda: None)
    monkeypatch.setattr(svc, "_get_node_summary", lambda n: {"name": n.name})
    return svc


def _parent(monkeypatch, children, made=None):
    parent = _Parent(children, made)
    monkeypatch.setattr(api.td, "op", lambda path: parent)
    return parent


def _refused(r, name, op_type, path):
    assert r["success"] is False
    err = r["error"]
    assert f"`{name}`" in err and op_type in err and path in err
    assert "Nothing was created" in err
    assert "choose another name" in err
    assert r["existing"] == {"name": name, "type": op_type, "path": path,
                             "docked": r["existing"]["docked"]}


def test_same_type_is_refused_and_named(service, monkeypatch):
    parent = _parent(monkeypatch, [_Op("noise1")])
    r = service.create_node("/project1", "noiseTOP", "noise1")
    _refused(r, "noise1", "noiseTOP", "/project1/noise1")
    assert parent.calls == []
    assert "timed out" in r["error"]  # a retry is told the first attempt made it


def test_different_type_is_refused_too(service, monkeypatch):
    parent = _parent(monkeypatch, [_Op("thing", "nullCHOP")])
    r = service.create_node("/project1", "noiseTOP", "thing")
    _refused(r, "thing", "nullCHOP", "/project1/thing")
    assert parent.calls == []


def test_an_op_with_docked_helpers_is_named_with_them(service, monkeypatch):
    helpers = [_Op("glsl1_compute", "textDAT"), _Op("glsl1_info", "infoDAT")]
    host = _Op("glsl1", "glslPOP", docked=helpers)
    parent = _parent(monkeypatch, [host, *helpers])
    r = service.create_node("/project1", "glslPOP", "glsl1")
    _refused(r, "glsl1", "glslPOP", "/project1/glsl1")
    assert r["existing"]["docked"] == ["glsl1_compute", "glsl1_info"]
    assert "glsl1_compute" in r["error"] and "glsl1_info" in r["error"]
    assert parent.calls == []


def test_a_docked_helper_name_is_taken_like_any_other(service, monkeypatch):
    helpers = [_Op("glsl1_info", "infoDAT")]
    parent = _parent(monkeypatch, [_Op("glsl1", "glslPOP", docked=helpers), *helpers])
    r = service.create_node("/project1", "textDAT", "glsl1_info")
    _refused(r, "glsl1_info", "infoDAT", "/project1/glsl1_info")
    assert parent.calls == []


def test_a_free_name_is_created_and_the_check_is_reported(service, monkeypatch):
    made = _Op("noise2")
    parent = _parent(monkeypatch, [_Op("noise1")], made=made)
    r = service.create_node("/project1", "noiseTOP", "noise2")
    assert r["success"] is True, r.get("error")
    assert parent.calls == [("noiseTOP", "noise2")]
    assert r["data"]["nameChecked"] is True


def test_no_name_lets_touchdesigner_number_it(service, monkeypatch):
    made = _Op("noise2")
    parent = _parent(monkeypatch, [_Op("noise1")], made=made)
    r = service.create_node("/project1", "noiseTOP")
    assert r["success"] is True
    assert parent.calls == [("noiseTOP", None)]


def test_scripts_are_not_affected(service, monkeypatch):
    made = _Op("noise2")
    parent = _parent(monkeypatch, [_Op("noise1")], made=made)
    r = service.exec_python_script("result = op('/project1').create('noiseTOP', 'noise1').name")
    assert r["success"] is True, r.get("error")
    assert parent.calls == [("noiseTOP", "noise1")]


# ---- client -----------------------------------------------------------------------

def _load_live():
    spec = importlib.util.spec_from_file_location("td_live_client_taken", _LIVE_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


live = _load_live()


class _Client:
    def __init__(self, answers, sent):
        self.answers, self.sent = answers, sent

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def post(self, endpoint, json=None):
        self.sent.append(json)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(200, json=answer)


def _create(monkeypatch, answers, **args):
    sent = []
    monkeypatch.setattr(live, "TDClient", lambda **kw: _Client(answers, sent))
    out = asyncio.run(live.create_td_node(
        {"parent_path": "/project1", "node_type": "noiseTOP", "node_name": "noise1", **args}))
    return out, sent


_REFUSAL = {
    "success": False, "data": None,
    "error": ("A node named `noise1` already exists at /project1/noise1 (noiseTOP). Nothing "
              "was created. Use it, or choose another name."),
    "existing": {"name": "noise1", "type": "noiseTOP", "path": "/project1/noise1", "docked": []},
}


def test_client_refusal_is_a_failure_that_names_the_node(monkeypatch):
    out, _ = _create(monkeypatch, [_REFUSAL])
    assert isinstance(out, live.LiveFailure)
    text = out[0].text
    assert "/project1/noise1" in text and "noiseTOP" in text and "another name" in text
    assert "already exists" in text


def test_retry_after_a_timeout_is_told_the_node_exists(monkeypatch):
    """The two calls of a retry, in order: the first times out, the second is told
    of the node the first one made."""
    out1, _ = _create(monkeypatch, [httpx.ReadTimeout("timed out")])
    assert isinstance(out1, live.LiveFailure)
    out2, _ = _create(monkeypatch, [_REFUSAL])
    assert isinstance(out2, live.LiveFailure)
    assert "already exists" in out2[0].text and "/project1/noise1" in out2[0].text


def test_client_says_an_older_component_added_a_number(monkeypatch):
    old = {"success": True, "data": {"name": "noise2", "type": "noiseTOP",
                                      "path": "/project1/noise2", "nodeX": 0, "nodeY": 0}}
    out, _ = _create(monkeypatch, [old])
    text = out[0].text
    assert "noise2" in text and "noise1" in text
    assert "older" in text.lower() and "1.10.0" in text


def test_client_new_component_renamed_for_characters_only(monkeypatch):
    new = {"success": True, "data": {"name": "my_node", "type": "noiseTOP", "nameChecked": True,
                                      "path": "/project1/my_node", "nodeX": 0, "nodeY": 0,
                                      "undo": {"recorded": True}}}
    out, _ = _create(monkeypatch, [new], node_name="my node")
    text = out[0].text
    assert "my_node" in text and "characters" in text
    assert "older" not in text.lower()


def test_client_tool_description_no_longer_promises_a_suffix():
    tool = next(t for t in live.TD_LIVE_TOOLS if t.name == "create_td_node")
    desc = tool.description.lower()
    assert "suffix" not in desc
    assert "already exists" in desc or "taken" in desc
