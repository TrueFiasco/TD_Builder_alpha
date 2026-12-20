"""The network editor follows the agent: a switch, off by default (ticket 50,
MCP API 1.13.0).

The switch is the ``Follow Agent`` toggle (``Followagent``) on the webserver
component, read on every edit, so it changes without a restart. With it off
nothing about the editor is read or changed: no pane, no view, no selection, no
colour. With it on, after an edit the network editor that is already open shows
the node created or changed (its owner set to the node's network, then its x/y set
to the node's centre; the zoom is kept and the centre is set again next frame): once
per request, after the agent's undo step has closed, never opening a pane, never
selecting anything, never colouring a node.

Three seams: the policy module (``utils/follow.py``, standard library only) with
stand-ins; ``TouchDesignerApiService`` with a faked ``td``; the live client with a
fake HTTP client.
"""
from __future__ import annotations

import asyncio
import importlib.util
import sys
import types
from pathlib import Path
from unittest import mock

import httpx
import pytest

REPO = Path(__file__).resolve().parents[2]
MODULES = REPO / "MCP" / "td-webserver" / "modules"
FOLLOW_PY = MODULES / "utils" / "follow.py"
API_SERVICE_PY = MODULES / "mcp" / "services" / "api_service.py"
LIVE_PY = REPO / "MCP" / "live_client" / "td_live_client.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


follow = _load("td_follow_policy_under_test", FOLLOW_PY)


# --------------------------------------------------------------------------
# Stand-ins
# --------------------------------------------------------------------------

class _Touch(Exception):
    pass


class _UntouchableUI:
    """A ``ui`` that fails the test on any read: with the switch off the editor,
    the panes and the undo stack are never looked at."""

    def __init__(self):
        self.reads = []

    def __getattr__(self, name):
        self.reads.append(name)
        raise _Touch(f"ui.{name} was read with the switch off")


class _PaneType:
    def __init__(self, name):
        self.name = name

    def __str__(self):
        return f"PaneType.{self.name}"


class _Pane:
    def __init__(self, name, kind="NETWORKEDITOR", owner=None, x=10.0, y=20.0, zoom=0.5):
        self.name, self.type = name, _PaneType(kind)
        self.owner, self.x, self.y, self.zoom = owner, x, y, zoom
        self.xy_writes = []

    def home(self, zoom=True, op=None):  # measured: halves the zoom; must not be used
        raise AssertionError("home() changes the zoom")

    def __setattr__(self, name, value):
        if name in ("x", "y") and hasattr(self, "xy_writes") and value is not None:
            self.xy_writes.append((name, value))
        object.__setattr__(self, name, value)

    @property
    def moved_to(self):
        xs = [v for k, v in self.xy_writes if k == "x"]
        ys = [v for k, v in self.xy_writes if k == "y"]
        return (xs[-1], ys[-1]) if xs else None

    @property
    def moves(self):
        return sum(1 for k, _ in self.xy_writes if k == "x")


class _Panes(list):
    current = None


class _Undo:
    def __init__(self):
        self.undoStack = ["the artist's own edit"]
        self.events = []

    def startBlock(self, name):
        self.events.append(("start", name))

    def endBlock(self):
        self.events.append(("end",))


class _UI:
    def __init__(self, panes, current=None):
        self.panes = _Panes(panes)
        self.panes.current = current
        self.undo = _Undo()


class _Node:
    valid = True

    def __init__(self, path, parent=None, node_id=1, x=0, y=0, dock=None):
        self.path, self.name = path, path.rsplit("/", 1)[-1]
        self._parent, self.id, self.nodeX, self.nodeY = parent, node_id, x, y
        self.nodeWidth, self.nodeHeight = 130, 90
        self.dock = dock
        self.color = (0.55, 0.55, 0.55)
        self.selected = self.current = False
        self.children = []
        if parent is not None:
            parent.children.append(self)

    def parent(self):
        return self._parent

    def findChildren(self, **kw):
        out = []
        for c in self.children:
            out.append(c)
            out.extend(c.findChildren())
        return out


def _host(state):
    if state == "absent":
        return types.SimpleNamespace(path="/mcp_webserver_base", par=types.SimpleNamespace())
    par = types.SimpleNamespace(eval=lambda: state == "on", name="Followagent")
    return types.SimpleNamespace(path="/mcp_webserver_base",
                                 par=types.SimpleNamespace(Followagent=par))


# --------------------------------------------------------------------------
# The policy
# --------------------------------------------------------------------------

def test_the_switch_is_the_documented_toggle():
    assert follow.FOLLOW_PAR == "Followagent"


@pytest.mark.parametrize("state", ["on", "off", "absent"])
def test_switch_state(state):
    assert follow.switch_state(_host(state)) == state


def test_no_host_counts_as_absent():
    assert follow.switch_state(None) == "absent"


def test_only_a_real_on_is_on():
    """A stand-in (a MagicMock component in other tests) or an odd value is off."""
    host = mock.MagicMock(name="host")
    assert follow.switch_state(host) == "off"
    par = types.SimpleNamespace(eval=lambda: "yes")
    assert follow.switch_state(types.SimpleNamespace(par=types.SimpleNamespace(Followagent=par))) == "off"


@pytest.mark.parametrize("state", ["off", "absent"])
def test_off_touches_nothing_about_the_editor(state):
    ui = _UntouchableUI()
    node = _Node("/project1/noise1", _Node("/project1"))
    before = (node.color, node.selected, node.current)
    assert follow.follow(_host(state), ui, node) is None
    assert follow.follow(_host(state), ui, lambda: node) is None
    assert ui.reads == []
    assert (node.color, node.selected, node.current) == before


def test_off_does_not_even_work_out_the_target():
    called = []
    assert follow.follow(_host("off"), _UntouchableUI(), lambda: called.append(1)) is None
    assert called == []


def test_on_moves_the_open_editor_to_the_node_and_keeps_the_zoom():
    proj = _Node("/project1")
    other = _Node("/other")
    node = _Node("/project1/noise1", proj, x=300, y=-150)
    pane = _Pane("pane1", owner=other, zoom=0.22)
    ui = _UI([pane], current=pane)
    runs = []
    report = follow.follow(_host("on"), ui, node, lambda script, delayFrames=0: runs.append(
        (script, delayFrames)))
    assert report == {"moved": True, "node": "/project1/noise1", "pane": "pane1",
                      "network": "/project1", "centred_next_frame": True}
    # Measured: entering a network, TouchDesigner puts back that network's stored view
    # on the next frame, so the centre is set again then.
    assert len(runs) == 1 and runs[0][1] == 1
    assert "ui.panes['pane1']" in runs[0][0] and "365.0, -105.0" in runs[0][0]
    assert pane.owner is proj and pane.moved_to == (365.0, -105.0)  # the tile's centre
    assert pane.zoom == 0.22 and pane.moves == 1
    assert (node.color, node.selected, node.current) == ((0.55, 0.55, 0.55), False, False)
    assert ui.undo.events == []  # outside any undo block; no block of its own


def test_on_uses_the_current_pane_when_it_is_a_network_editor():
    proj = _Node("/project1")
    node = _Node("/project1/noise1", proj)
    first, second = _Pane("pane1", owner=proj), _Pane("pane2", owner=proj)
    ui = _UI([first, second], current=second)
    assert follow.follow(_host("on"), ui, node)["pane"] == "pane2"
    assert first.moves == 0


def test_on_falls_back_to_the_first_network_editor():
    proj = _Node("/project1")
    node = _Node("/project1/noise1", proj)
    viewer, editor = _Pane("pane1", kind="TOPVIEWER"), _Pane("pane2", owner=proj)
    ui = _UI([viewer, editor], current=viewer)
    assert follow.follow(_host("on"), ui, node)["pane"] == "pane2"
    assert viewer.moves == 0 and viewer.owner is None


def test_on_never_opens_a_pane():
    node = _Node("/project1/noise1", _Node("/project1"))
    ui = _UI([_Pane("pane1", kind="TOPVIEWER")])
    report = follow.follow(_host("on"), ui, node)
    assert report == {"moved": False, "why": "no_network_editor"}
    assert len(ui.panes) == 1


def test_on_with_nothing_to_show():
    ui = _UI([_Pane("pane1")])
    assert follow.follow(_host("on"), ui, None) == {"moved": False, "why": "nothing_to_show"}


def test_a_failure_is_reported_never_raised():
    proj = _Node("/project1")
    node = _Node("/project1/noise1", proj)

    class _Broken(_Pane):
        def __setattr__(self, name, value):
            if name == "x" and hasattr(self, "xy_writes"):
                raise RuntimeError("pane gone")
            object.__setattr__(self, name, value)

    pane = _Broken("pane1", owner=proj)
    report = follow.follow(_host("on"), _UI([pane], current=pane), node)
    assert report["moved"] is False and report["why"] == "error" and "pane gone" in report["error"]


def test_newest_created_picks_the_last_new_operator_not_a_docked_helper():
    proj = _Node("/project1", node_id=1)
    _Node("/project1/old", proj, node_id=5)
    glsl = _Node("/project1/glsl1", proj, node_id=10)
    _Node("/project1/glsl1_info", proj, node_id=11, dock=glsl)
    roots = [proj]
    assert follow.max_id(roots) == 11
    assert follow.newest_created(roots, before_id=5).path == "/project1/glsl1"
    assert follow.newest_created(roots, before_id=11) is None


# --------------------------------------------------------------------------
# The service: one move per request, after the undo step, never with it off
# --------------------------------------------------------------------------

def _load_api_service():
    if str(MODULES) not in sys.path:
        sys.path.append(str(MODULES))
    sys.modules.setdefault("td", mock.MagicMock(name="td"))
    sys.modules.setdefault("tdu", mock.MagicMock(name="tdu"))
    return _load("td_webserver_api_service_follow", API_SERVICE_PY)


api = _load_api_service()


class _Op(_Node):
    OPType = "noiseTOP"
    family = "TOP"
    _next_id = [100]

    def __init__(self, ui, path, parent=None):
        _Op._next_id[0] += 1
        super().__init__(path, parent, node_id=_Op._next_id[0])
        self._ui = ui
        self.docked = []
        self.par = types.SimpleNamespace()

    def create(self, node_type, name=None):
        child = _Op(self._ui, f"{self.path}/{name or 'noise1'}", parent=self)
        _OPS[child.path] = child
        return child

    def cook(self, force=False):
        return None


_OPS: dict = {}


@pytest.fixture
def world(monkeypatch):
    def make(state="off", ui=None):
        _OPS.clear()
        ui = ui if ui is not None else _UI([])
        root = _Op(ui, "/")
        proj = _Op(ui, "/project1", parent=root)
        _OPS.update({"/": root, "/project1": proj})
        _OPS["/project1/noise1"] = _Op(ui, "/project1/noise1", parent=proj)
        host = _host(state)
        monkeypatch.setattr(api.td, "ui", ui, raising=False)
        monkeypatch.setattr(api.td, "op", lambda p: _OPS.get(p), raising=False)
        monkeypatch.setattr(api.td, "parent", lambda *a: host, raising=False)
        monkeypatch.setattr(api.undo_steps, "step", _no_step)
        svc = api.TouchDesignerApiService()
        monkeypatch.setattr(svc, "_ensure_restore_point_tracked", lambda: None)
        monkeypatch.setattr(svc, "_get_node_summary", lambda n: {"name": n.name, "path": n.path})
        monkeypatch.setattr(api, "_run_glsl_receipt", lambda node, props: None)
        return svc, ui
    return make


from contextlib import contextmanager  # noqa: E402


@contextmanager
def _no_step(ui, tool, target=""):
    yield {"step": None, "recorded": True}


def test_service_off_never_reads_the_editor(world):
    ui = _UntouchableUI()
    svc, _ = world("off", ui=ui)
    r = svc.create_node("/project1", "noiseTOP", "noise2", node_x=0, node_y=0)
    assert r["success"] is True, r.get("error")
    r = svc.exec_python_script("n = op('/project1').create('noiseTOP', 'noise3')\n_ = place(n, 150, 0)")
    assert r["success"] is True, r.get("error")
    assert ui.reads == [] and "follow" not in r["data"]


def test_service_on_after_create(world):
    pane = _Pane("pane1")
    svc, ui = world("on", ui=_UI([pane], current=pane))
    r = svc.create_node("/project1", "noiseTOP", "noise2", node_x=300, node_y=0)
    assert r["data"]["follow"]["node"] == "/project1/noise2"
    assert pane.moves == 1 and pane.owner is _OPS["/project1"]


def test_service_on_after_a_script_moves_once_to_the_last_new_node(world):
    pane = _Pane("pane1")
    svc, ui = world("on", ui=_UI([pane], current=pane))
    script = ("p = op('/project1')\n"
              "for i in range(5):\n"
              "    n = p.create('noiseTOP', 'n%d' % i)\n"
              "    _ = place(n, i * 150, 0)\n")
    r = svc.exec_python_script(script)
    assert r["success"] is True, r.get("error")
    assert pane.moves == 1 and r["data"]["follow"]["node"] == "/project1/n4"
    assert r["data"]["follow"]["moved"] is True


def test_service_on_after_a_script_that_only_moves_a_node_follows_place(world):
    pane = _Pane("pane1")
    svc, ui = world("on", ui=_UI([pane], current=pane))
    r = svc.exec_python_script("_ = place(op('/project1/noise1'), 450, 0)")
    assert r["success"] is True, r.get("error")
    assert r["data"]["follow"]["node"] == "/project1/noise1" and pane.moves == 1


def test_service_on_after_a_read_only_script_does_not_move(world):
    pane = _Pane("pane1")
    svc, ui = world("on", ui=_UI([pane], current=pane))
    r = svc.exec_python_script("x = len(op('/project1').children)")
    assert pane.moves == 0
    assert r["data"]["follow"] == {"moved": False, "why": "nothing_to_show"}


def test_service_info_says_the_switch_state(world):
    svc, _ = world("on")
    assert svc.get_td_info()["data"]["followAgent"] == "on"
    svc, _ = world("absent")
    assert svc.get_td_info()["data"]["followAgent"] == "absent"


def test_service_follow_adds_no_edit_count(world):
    pane = _Pane("pane1")
    svc, ui = world("on", ui=_UI([pane], current=pane))
    r = svc.create_node("/project1", "noiseTOP", "noise2", node_x=300, node_y=0)
    assert r["data"]["mutation_seq"] == 1  # the create only


# --------------------------------------------------------------------------
# The client
# --------------------------------------------------------------------------

live = None


def _live():
    global live
    if live is None:
        if str(MODULES) not in sys.path:
            sys.path.append(str(MODULES))
        live = _load("td_live_client_follow", LIVE_PY)
    return live


class _Client:
    def __init__(self, payload):
        self.payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def get(self, endpoint, params=None):
        return httpx.Response(200, json=self.payload)

    async def post(self, endpoint, json=None):
        return httpx.Response(200, json=self.payload)


_INFO = {"server": "TouchDesigner 099.2025.33550", "version": "099.2025.33550",
         "osName": "Windows", "osVersion": "10", "mcpApiVersion": "1.13.0"}


def _info_text(monkeypatch, data):
    lv = _live()
    monkeypatch.setattr(lv, "TDClient", lambda **kw: _Client({"success": True, "data": data}))
    return asyncio.run(lv.get_td_info({}))[0].text


def test_client_info_row_off(monkeypatch):
    text = _info_text(monkeypatch, {**_INFO, "followAgent": "off"})
    assert "| Follow agent | off" in text and "Follow Agent" in text


def test_client_info_row_on(monkeypatch):
    assert "| Follow agent | on" in _info_text(monkeypatch, {**_INFO, "followAgent": "on"})


def test_client_info_row_component_without_the_toggle(monkeypatch):
    text = _info_text(monkeypatch, {**_INFO, "followAgent": "absent"})
    assert "no Follow Agent toggle" in text


def test_client_info_row_older_component(monkeypatch):
    text = _info_text(monkeypatch, {**_INFO, "mcpApiVersion": "1.12.0"})
    assert "older than 1.13.0" in text and "cannot follow" in text


def test_client_edit_answer_names_the_move(monkeypatch):
    lv = _live()
    note = lv._follow_note({"follow": {"moved": True, "node": "/project1/noise2",
                                       "pane": "pane1", "network": "/project1"}})
    assert "/project1/noise2" in note and "pane1" in note
    assert lv._follow_note({"undo": {"recorded": True}}) == ""
    assert "no network editor" in lv._follow_note(
        {"follow": {"moved": False, "why": "no_network_editor"}})


# --------------------------------------------------------------------------
# The toggle on the component
# --------------------------------------------------------------------------

def test_the_built_component_has_the_toggle_off():
    build = _load("td_webserver_build_for_follow", REPO / "MCP" / "td-webserver" / "build_standalone_tox.py")
    lines = [ln for ln in build._ROOT_CPARM.splitlines() if " Followagent " in ln]
    assert len(lines) == 1
    fields = lines[0].split()
    assert fields[0] == "772804867"  # the toggle word, as the Active toggle beside it
    assert '"Follow Agent"' in lines[0]
    assert fields[-1] == "3" and fields[-2] == "params"
    # the value slot: "2 <number> ..." with 0 = off
    assert ' 2 0 "" "" params 3' in lines[0]
    assert "Followagent" not in build._ROOT_PARM  # no value written: the default, off


def test_same_network_needs_no_second_setting():
    proj = _Node("/project1")
    node = _Node("/project1/noise1", proj, x=0, y=0)
    pane = _Pane("pane1", owner=proj)
    runs = []
    report = follow.follow(_host("on"), _UI([pane], current=pane), node,
                           lambda *a, **k: runs.append(a))
    assert report["moved"] is True and "centred_next_frame" not in report and runs == []
    assert pane.moved_to == (65.0, 45.0)
