"""``create_td_node`` places the node it creates (build-review ticket 12, part B).

The server's standing instruction says "Set nodeX/nodeY in the creating call", and
``create_td_node`` had no way to do it. It now takes optional whole-number ``nodeX``
and ``nodeY``, set at creation; docked helper DATs move with their host through the
same ``place()`` the script tool gives scripts. Without a position the answer says
where the node landed and how to place it. An older webserver that ignores the
arguments must not make the client claim the node was placed.

Seams: ``TouchDesignerApiService.create_node`` with a faked ``td.op``; the HTTP
handler with a stubbed service; the client handler with a faked HTTP client.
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
from live_fakes import neighbours_of_the_handlers

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES_DIR = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_API_SERVICE_PY = os.path.join(_MODULES_DIR, "mcp", "services", "api_service.py")
_HANDLERS_PY = os.path.join(_MODULES_DIR, "mcp", "controllers", "generated_handlers.py")
_LIVE_PY = os.path.join(_REPO_ROOT, "MCP", "live_client", "td_live_client.py")


def _load_api_service():
    if str(_MODULES_DIR) not in sys.path:
        sys.path.append(str(_MODULES_DIR))
    sys.modules.setdefault("td", mock.MagicMock(name="td"))
    sys.modules.setdefault("tdu", mock.MagicMock(name="tdu"))
    spec = importlib.util.spec_from_file_location(
        "td_webserver_api_service_create_position", _API_SERVICE_PY
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


api = _load_api_service()


# ---- fakes -------------------------------------------------------------------

class _Op:
    valid = True
    OPType = "noiseTOP"

    def __init__(self, name, x=0, y=0, docked=()):
        self.name = name
        self.path = "/project1/" + name
        self.nodeX, self.nodeY = x, y
        self.docked = list(docked)
        self.par = types.SimpleNamespace()


class _Parent:
    valid = True

    def __init__(self, made):
        self.made = made
        self.calls = 0

    def create(self, node_type, name=None):
        self.calls += 1
        return self.made


@pytest.fixture
def service(monkeypatch):
    svc = api.TouchDesignerApiService()
    monkeypatch.setattr(svc, "_ensure_restore_point_tracked", lambda: None)
    monkeypatch.setattr(svc, "_get_node_summary", lambda n: {"name": n.name})
    return svc


def _with_parent(monkeypatch, made):
    parent = _Parent(made)
    monkeypatch.setattr(api.td, "op", lambda path: parent)
    return parent


# ---- server: create_node --------------------------------------------------------

def test_position_is_set_at_creation_and_reported(service, monkeypatch):
    node = _Op("noise1")
    _with_parent(monkeypatch, node)
    r = service.create_node("/project1", "noiseTOP", "noise1", node_x=300, node_y=-150)
    assert r["success"] is True, r.get("error")
    assert (node.nodeX, node.nodeY) == (300, -150)
    assert r["data"]["nodeX"] == 300 and r["data"]["nodeY"] == -150
    assert r["data"]["placed"] is True


def test_docked_helpers_move_with_their_host(service, monkeypatch):
    info = _Op("glsl1_info", 5, 5)
    pixel = _Op("glsl1_pixel", 5, 5)
    info.OPType, pixel.OPType = "infoDAT", "textDAT"
    node = _Op("glsl1", docked=[info, pixel])           # the order of a built file
    _with_parent(monkeypatch, node)
    service.create_node("/project1", "glslTOP", "glsl1", node_x=400, node_y=200)
    assert (pixel.nodeX, pixel.nodeY) == (400, 80)
    assert (info.nodeX, info.nodeY) == (560, 80)


def test_create_and_script_share_one_place(service, monkeypatch):
    seen = []

    def spy(host, x, y):
        seen.append((host.name, x, y))
        return host

    monkeypatch.setattr(api, "place", spy)
    _with_parent(monkeypatch, _Op("noise1"))
    service.create_node("/project1", "noiseTOP", "noise1", node_x=1, node_y=2)
    r = service.exec_python_script("result = place is not None and place.__name__ == 'spy'")
    assert seen == [("noise1", 1, 2)]
    assert r["data"]["result"] is True


def test_without_position_the_node_stays_and_its_position_is_reported(service, monkeypatch):
    node = _Op("noise1", 150, 0)
    _with_parent(monkeypatch, node)
    r = service.create_node("/project1", "noiseTOP", "noise1")
    assert (node.nodeX, node.nodeY) == (150, 0)
    assert r["data"]["nodeX"] == 150 and r["data"]["nodeY"] == 0
    assert r["data"]["placed"] is False


def test_one_coordinate_keeps_the_other(service, monkeypatch):
    node = _Op("noise1", 150, 70)
    _with_parent(monkeypatch, node)
    r = service.create_node("/project1", "noiseTOP", "noise1", node_x=-200)
    assert (node.nodeX, node.nodeY) == (-200, 70)
    assert r["data"]["placed"] is True


@pytest.mark.parametrize("bad", [1.5, "12", True, [1]])
def test_a_position_that_is_not_a_whole_number_is_refused_before_creating(service, monkeypatch, bad):
    parent = _with_parent(monkeypatch, _Op("noise1"))
    r = service.create_node("/project1", "noiseTOP", "noise1", node_x=bad, node_y=0)
    assert r["success"] is False
    assert "nodeX" in r["error"] and "whole number" in r["error"]
    assert parent.calls == 0


@pytest.mark.parametrize("far", [3000000000, -2147483649, 1e12])
def test_a_position_touchdesigner_cannot_hold_is_refused_before_creating(service, monkeypatch, far):
    """``nodeX = 3000000000`` raises OverflowError in TouchDesigner 2025.33550 (ticket 194)."""
    parent = _with_parent(monkeypatch, _Op("noise1"))
    r = service.create_node("/project1", "noiseTOP", "noise1", node_x=0, node_y=far)
    assert r["success"] is False and parent.calls == 0
    assert "nodeY" in r["error"] and "2147483647" in r["error"] and "Nothing was created" in r["error"]


# ---- something fails after the node was made (ticket 194) ------------------------

class _Stuck(_Op):
    """Its position cannot be set."""
    def __setattr__(self, name, value):
        if name == "nodeX" and "docked" in vars(self):
            raise OverflowError("int too big to convert")
        super().__setattr__(name, value)


def _recorded(service):
    status = service.get_mutation_status()["data"]
    return status["api_dirty_since_snapshot"], status["last_mutation"]


def test_a_node_whose_position_fails_is_named_and_recorded(service, monkeypatch):
    """The answer was "Internal server error" without the node's path, and nothing said that
    the project had changed."""
    parent = _with_parent(monkeypatch, _Stuck("noise1", 150, 70))
    r = service.create_node("/project1", "noiseTOP", "noise1", node_x=300, node_y=0)
    assert r["success"] is False and parent.calls == 1
    assert "/project1/noise1 (noiseTOP) was created" in r["error"]
    assert "OverflowError: int too big to convert" in r["error"]
    assert "Do not create it again" in r["error"] and "(150, 70)" in r["error"]
    dirty, last = _recorded(service)
    assert dirty is True
    assert (last["tool"], last["target"], last["outcome"]) == (
        "create_td_node", "/project1/noise1", "error")


def test_the_parameters_written_before_the_failure_are_named(service, monkeypatch):
    _with_parent(monkeypatch, _Stuck("noise1"))
    monkeypatch.setattr(service, "_write_properties", lambda node, properties, menus: (
        ["amp", "period"], [{"name": "ampp", "reason": "no such parameter"}], {}))
    monkeypatch.setattr(api, "_run_glsl_receipt", lambda *a: None)
    r = service.create_node("/project1", "noiseTOP", "noise1", {"amp": 1}, node_x=300, node_y=0)
    assert "Parameters set: amp, period. Not set: ampp (no such parameter)." in r["error"]


def test_a_node_that_cannot_be_read_back_is_named_and_recorded(service, monkeypatch):
    _with_parent(monkeypatch, _Op("noise1"))
    monkeypatch.setattr(service, "_get_node_summary", mock.Mock(side_effect=RuntimeError("gone")))
    r = service.create_node("/project1", "noiseTOP", "noise1", node_x=300, node_y=0)
    assert r["success"] is False and "/project1/noise1 (noiseTOP) was created" in r["error"]
    assert "RuntimeError: gone" in r["error"] and "(300, 0)" in r["error"]
    assert _recorded(service)[1]["target"] == "/project1/noise1"


def test_a_node_that_went_away_again_is_not_said_to_be_there(service, monkeypatch):
    node = _Op("noise1")
    _with_parent(monkeypatch, node)

    def gone(_):
        node.valid = False
        raise RuntimeError("gone")
    monkeypatch.setattr(service, "_get_node_summary", gone)
    r = service.create_node("/project1", "noiseTOP", "noise1")
    assert "It is not there any more" in r["error"] and "in the project" not in r["error"]
    assert _recorded(service)[0] is True


def test_a_node_that_was_not_made_is_not_recorded(service, monkeypatch):
    parent = _with_parent(monkeypatch, None)
    r = service.create_node("/project1", "noiseTOP", "noise1")
    assert r["success"] is False and parent.calls == 1
    assert _recorded(service) == (False, None)


def test_a_whole_float_is_accepted(service, monkeypatch):
    node = _Op("noise1")
    _with_parent(monkeypatch, node)
    r = service.create_node("/project1", "noiseTOP", "noise1", node_x=200.0, node_y=0)
    assert r["success"] is True
    assert node.nodeX == 200 and isinstance(node.nodeX, int)


# ---- HTTP handler ---------------------------------------------------------------

def _load_handlers(monkeypatch, seen):
    if str(_MODULES_DIR) not in sys.path:
        sys.path.append(str(_MODULES_DIR))
    import mcp  # noqa: F401 — the real package; only its .services children are stubbed

    class _Svc:
        def create_node(self, **kw):
            seen.append(kw)
            return {"success": True}

    for name, attrs in (("mcp.services", {}),
                        ("mcp.services.api_service", {"api_service": _Svc()})):
        m = types.ModuleType(name)
        for k, v in attrs.items():
            setattr(m, k, v)
        monkeypatch.setitem(sys.modules, name, m)
    neighbours_of_the_handlers()
    spec = importlib.util.spec_from_file_location("td_generated_handlers_undertest", _HANDLERS_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_handler_passes_the_position_through(monkeypatch):
    seen = []
    h = _load_handlers(monkeypatch, seen)
    h.create_node(body={"parentPath": "/p", "nodeType": "noiseTOP", "nodeX": 0, "nodeY": -300})
    h.create_node(body={"parentPath": "/p", "nodeType": "noiseTOP"})
    assert (seen[0]["node_x"], seen[0]["node_y"]) == (0, -300)
    assert (seen[1]["node_x"], seen[1]["node_y"]) == (None, None)


def test_openapi_schema_lists_the_position():
    import json
    schema = json.loads(open(os.path.join(
        _MODULES_DIR, "td_server", "openapi_server", "openapi", "openapi.yaml"),
        encoding="utf-8").read())
    props = (schema["paths"]["/api/nodes"]["post"]["requestBody"]["content"]
             ["application/json"]["schema"]["properties"])
    assert props["nodeX"]["type"] == "integer" and props["nodeY"]["type"] == "integer"


# ---- client ---------------------------------------------------------------------

def _load_live():
    spec = importlib.util.spec_from_file_location("td_live_client_create_position", _LIVE_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


live = _load_live()


class _Client:
    def __init__(self, data, sent):
        self.data, self.sent = data, sent

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def post(self, endpoint, json=None):
        self.sent.append(json)
        return httpx.Response(200, json={"success": True, "data": self.data})


def _create(monkeypatch, args, data):
    sent = []
    monkeypatch.setattr(live, "TDClient", lambda **kw: _Client(data, sent))
    text = asyncio.run(live.create_td_node({"parent_path": "/project1", "node_type": "noiseTOP", **args}))[0].text
    return text, sent


_BASE = {"name": "noise1", "type": "noiseTOP", "path": "/project1/noise1"}


def test_client_sends_the_position_and_reports_it(monkeypatch):
    text, sent = _create(monkeypatch, {"nodeX": 300, "nodeY": -150},
                         {**_BASE, "nodeX": 300, "nodeY": -150, "placed": True})
    assert sent[0]["nodeX"] == 300 and sent[0]["nodeY"] == -150
    assert "(300, -150)" in text and "placed" in text.lower()


def test_client_without_position_says_where_it_landed_and_how_to_place_it(monkeypatch):
    text, sent = _create(monkeypatch, {}, {**_BASE, "nodeX": 0, "nodeY": 0, "placed": False})
    assert "nodeX" not in sent[0] and "nodeY" not in sent[0]
    assert "(0, 0)" in text
    assert "nodeX" in text and "nodeY" in text


def test_client_never_claims_placement_an_older_webserver_ignored(monkeypatch):
    # An older webserver ignores nodeX/nodeY and returns no position at all.
    text, _ = _create(monkeypatch, {"nodeX": 300, "nodeY": -150}, dict(_BASE))
    assert "(300, -150)" not in text
    assert "not placed" in text.lower() or "did not report" in text.lower()
    assert "place(" in text


def test_client_reports_the_position_the_server_returned(monkeypatch):
    # If the server answers with a different position, that is what is reported.
    text, _ = _create(monkeypatch, {"nodeX": 300, "nodeY": -150},
                      {**_BASE, "nodeX": 0, "nodeY": 0, "placed": False})
    assert "(0, 0)" in text
    assert "(300, -150)" not in text or "not" in text.lower()


# ---- ticket 79: parameters are not a position ---------------------------------------
#
# Found by ticket 60: "a position was asked for" was read from nodeX, nodeY AND
# parameters, so a create with parameters and no position was told that its position
# was not applied: by a current component ("did not apply nodeX/nodeY") and by an
# older one ("ignores nodeX/nodeY").

_PARAMETERS_SET = {"set": ["seed"], "failed": [], "readBackChecked": True, "readBackDiffers": {}}


def test_parameters_alone_are_not_a_position_asked_for(monkeypatch):
    text, sent = _create(monkeypatch, {"parameters": {"seed": 3}},
                         {**_BASE, "nodeX": 0, "nodeY": 0, "placed": False,
                          "parameters": _PARAMETERS_SET})
    assert "nodeX" not in sent[0] and "nodeY" not in sent[0]
    assert "did not apply nodeX/nodeY" not in text
    assert "Landed at (0, 0), not placed. Pass nodeX/nodeY in the creating call" in text


def test_an_older_webserver_is_not_told_it_ignored_a_position_nobody_asked_for(monkeypatch):
    text, _ = _create(monkeypatch, {"parameters": {"seed": 3}},
                      {**_BASE, "parameters": _PARAMETERS_SET})
    assert "Not placed" not in text and "ignores nodeX/nodeY" not in text
    assert "Position not reported by this webserver." in text


@pytest.mark.parametrize("asked", [{"nodeX": 300}, {"nodeY": -150},
                                   {"nodeX": 300, "parameters": {"seed": 3}}])
def test_one_coordinate_is_a_position_asked_for(monkeypatch, asked):
    text, _ = _create(monkeypatch, asked, {**_BASE, "nodeX": 0, "nodeY": 0, "placed": False})
    assert "did not apply nodeX/nodeY" in text


@pytest.mark.parametrize("bad", [1.5, "12", True])
def test_client_refuses_a_position_that_is_not_a_whole_number(monkeypatch, bad):
    text, sent = _create(monkeypatch, {"nodeX": bad}, dict(_BASE))
    assert sent == []
    assert "nodeX" in text and "whole number" in text


def test_client_schema_lists_integer_position():
    tool = next(t for t in live.TD_LIVE_TOOLS if t.name == "create_td_node")
    props = tool.inputSchema["properties"]
    assert props["nodeX"]["type"] == "integer" and props["nodeY"]["type"] == "integer"
    assert "nodeX" not in tool.inputSchema["required"]
