"""Tickets 17 (live half), 39 and 48: the layout capture names overlapping nodes,
one tool wires or unwires one input, and the node list filters by type or family.

Bridge halves run against stand-ins for TouchDesigner operators (no TouchDesigner
needed); client halves run through the live server's tool handler with a fake
HTTP client, so the answer text is what an agent reads.
"""
from __future__ import annotations

import asyncio
import os
import sys
import types
from unittest import mock

import httpx
import pytest
from live_fakes import load_webserver_module as _load
from mcp import types as mcp_types

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES_DIR = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_SERVICES = os.path.join(_MODULES_DIR, "mcp", "services")
_NODE_LAYOUT = os.path.join(_REPO_ROOT, "MCP", "engine", "core", "node_layout.py")


def node_layout():
    return _load(_NODE_LAYOUT, "node_layout_for_live_tests")


# =============================================================================
# Stand-ins for TouchDesigner operators and connectors
# =============================================================================

class _Conn:
    def __init__(self, owner, index, is_input):
        self.owner, self.index = owner, index
        self.isInput, self.isOutput = is_input, not is_input
        self.connections = []
        self.inOP = self.outOP = None

    def connect(self, other):
        """TouchDesigner: an input connector takes one wire (a new one replaces it);
        families must match unless a COMP is at either end."""
        src, dst = (other, self) if self.isInput else (self, other)
        if isinstance(other, _Op):          # connect(op) = its first output connector
            src = other.outputConnectors[0] if self.isInput else other.inputConnectors[0]
            src, dst = (src, self) if self.isInput else (self, src)
        fams = {src.owner.family, dst.owner.family}
        if len(fams) > 1 and "COMP" not in fams:
            raise RuntimeError("Cannot connect operators of different families.")
        for old in list(dst.connections):
            old.connections.remove(dst)
        dst.connections = [src]
        src.connections.append(dst)

    def disconnect(self):
        for other in list(self.connections):
            other.connections.remove(self)
        self.connections = []


class _Op:
    valid = True

    def __init__(self, path, optype="nullTOP", n_in=1, n_out=1, parent=None,
                 x=0, y=0, w=130, h=90, dock=None):
        self.path = path
        self.name = path.rsplit("/", 1)[-1]
        self.OPType = optype
        self.family = "TOP"
        for fam in ("CHOP", "COMP", "TOP", "SOP", "DAT", "MAT", "POP"):
            if optype.endswith(fam):
                self.family = fam
        self.nodeX, self.nodeY, self.nodeWidth, self.nodeHeight = x, y, w, h
        self.dock = dock
        self._parent = parent
        self.inputConnectors = [_Conn(self, i, True) for i in range(n_in)]
        self.outputConnectors = [_Conn(self, i, False) for i in range(n_out)]
        self.children = []
        if parent is not None:
            parent.children.append(self)

    def parent(self):
        return self._parent

    def op(self, name):
        return next((c for c in self.children if c.name == name), None)

    @property
    def inputs(self):
        return [c.connections[0].owner if c.connections else None for c in self.inputConnectors]

    def findChildren(self, maxDepth=None, depth=None, name=None, **kw):
        out = []
        for c in self.children:
            out.append(c)
            more = maxDepth if maxDepth is not None else (None if depth is None else 1)
            if more is None or more > 1:
                out.extend(c.findChildren(maxDepth=None if more is None else more - 1))
        if depth == 1:
            out = list(self.children)
        if name:
            import fnmatch
            out = [o for o in out if fnmatch.fnmatchcase(o.name, name)]
        return out


# =============================================================================
# The live server, with a fake HTTP client
# =============================================================================

class _FakeClient:
    def __init__(self, data, sent):
        self.data, self.sent = data, sent

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def _go(self, endpoint, **kw):
        self.sent.append((endpoint, kw))
        return httpx.Response(200, json=self.data)

    async def get(self, endpoint, params=None):
        return await self._go(endpoint, params=params)

    async def post(self, endpoint, json=None):
        return await self._go(endpoint, json=json)


@pytest.fixture
def live(live_server, monkeypatch):
    client = live_server.td_live_client
    monkeypatch.setattr(client.td_stall_probe, "diagnose", lambda *a, **k: None)
    handler = live_server.app.request_handlers[mcp_types.CallToolRequest]

    def call(tool, args, data):
        sent = []
        monkeypatch.setattr(client, "TDClient", lambda **kw: _FakeClient(data, sent))
        req = mcp_types.CallToolRequest(
            method="tools/call",
            params=mcp_types.CallToolRequestParams(name=tool, arguments=args))
        result = asyncio.run(handler(req)).root
        return result.isError, "\n".join(c.text for c in result.content if c.type == "text"), sent

    return call


# =============================================================================
# Ticket 17: the layout capture names overlapping nodes
# =============================================================================

def _glsl_pair(gap):
    """Two GLSL TOPs ``gap`` apart, each with two helper DATs docked the way the
    engine's numbers say (DOCK_DROP below, DOCK_STEP apart)."""
    nl = node_layout()
    root = _Op("/", "rootCOMP", 0, 0)
    scratch = _Op("/project1", "containerCOMP", 0, 0, parent=root, w=200, h=150)
    ops = {}
    for i, x in enumerate((0, gap), start=1):
        host = _Op(f"/project1/glsl{i}", "glslTOP", 1, 1, parent=scratch, x=x, y=0)
        ops[host.name] = host
        for slot, suffix in enumerate(("_pixel", "_info")):
            d = _Op(f"/project1/glsl{i}{suffix}", "textDAT" if slot == 0 else "infoDAT",
                    0, 1, parent=scratch, x=x + nl.DOCK_STEP * slot, y=-nl.DOCK_DROP, dock=host)
            ops[d.name] = d
    return root, scratch, ops


def _capture_for(monkeypatch, root):
    by_path = {}

    def walk(o):
        by_path[o.path] = o
        for c in o.children:
            walk(c)

    walk(root)
    td_stub = types.ModuleType("td")
    td_stub.op = by_path.get
    mod = _load(os.path.join(_SERVICES, "capture_service.py"), "capture_live_net",
                monkeypatch, td_stub)
    return mod.CaptureService()


def test_the_bridges_place_puts_docked_dats_where_the_engine_says():
    """The bridge's place() (create_td_node's nodeX/nodeY and the script helper)
    holds its own numbers, since it cannot import the engine: they must stay the
    engine's DOCK_DROP / DOCK_STEP (node_layout.docked_position). Measured on
    2025.33550: a GLSL TOP's three docked DATs at (0, -120), (160, -120),
    (320, -120) from it, every tile 130 x 90 (TILE_W x TILE_H)."""
    nl = node_layout()
    api = _load(os.path.join(_SERVICES, "api_service.py"), "api_service_place")
    host = types.SimpleNamespace(nodeX=0, nodeY=0, docked=[
        types.SimpleNamespace(nodeX=0, nodeY=0) for _ in range(3)])
    api.place(host, 70, 40)
    got = [[d.nodeX, d.nodeY] for d in host.docked]
    assert got == [nl.docked_position([70, 40], slot) for slot in range(3)]
    assert (nl.TILE_W, nl.TILE_H, nl.DOCK_DROP, nl.DOCK_STEP) == (130, 90, 120, 160)


def test_layout_sends_each_nodes_size_parent_and_dock(monkeypatch):
    root, _, _ = _glsl_pair(150)
    data = _capture_for(monkeypatch, root).capture_network_layout("/project1")["data"]
    by_name = {n["name"]: n for n in data["nodes"]}
    assert by_name["glsl1"]["w"] == 130 and by_name["glsl1"]["h"] == 90
    assert by_name["glsl1"]["docked_to"] is None
    assert by_name["glsl2_info"]["docked_to"] == "glsl2"
    assert by_name["glsl2_info"]["parent"] == "/project1"


def _layout_answer(nodes, connections=()):
    return {"success": True, "data": {
        "comp_path": "/project1", "nodes": list(nodes), "connections": list(connections),
        "node_count": len(nodes), "connection_count": len(connections)}}


def test_layout_lists_docked_dats_that_overlap(live, monkeypatch):
    root, _, _ = _glsl_pair(150)        # 150 apart: glsl1_info sits under glsl2_pixel
    payload = _capture_for(monkeypatch, root).capture_network_layout("/project1")
    is_error, text, _ = live("capture_network_layout", {"comp_path": "/project1"}, payload)
    assert not is_error
    assert "### Overlapping nodes" in text
    assert "'glsl1_info' (docked to glsl1) and 'glsl2_pixel' (docked to glsl2)" in text
    # two DATs each: the step that clears them, once, and the call that moves a group
    assert text.count("'glsl2' 320 to the right of 'glsl1'") == 1
    assert "place(op('<path>'), x, y)" in text


def test_layout_groups_are_the_engines_own(live, monkeypatch):
    """The client answers with node_layout.overlap_groups itself: the same groups
    for the same tiles, so there is one set of numbers and one algorithm."""
    root, _, _ = _glsl_pair(150)
    data = _capture_for(monkeypatch, root).capture_network_layout("/project1")["data"]
    tiles = {n["name"]: (n["x"], n["y"], n["w"], n["h"], n["docked_to"]) for n in data["nodes"]}
    groups = node_layout().overlap_groups(tiles)
    assert groups == [["glsl1_info", "glsl2_pixel"]]
    client = __import__("td_live_client")
    assert client._overlap_groups_by_scope(data["nodes"]) == {"/project1": groups}


def test_tidy_layout_adds_no_text(live, monkeypatch):
    root, _, _ = _glsl_pair(400)
    payload = _capture_for(monkeypatch, root).capture_network_layout("/project1")
    _, text, _ = live("capture_network_layout", {"comp_path": "/project1"}, payload)
    assert "overlap" not in text.lower() and "node sizes" not in text
    assert text.startswith("## Network Layout: /project1")
    assert text.rstrip().endswith("at (560, -120)")   # the last operator line, nothing after


def test_layout_from_an_older_component_says_overlaps_are_not_checked(live):
    nodes = [{"name": "a", "path": "/project1/a", "type": "nullTOP", "family": "TOP",
              "x": 0, "y": 0},
             {"name": "b", "path": "/project1/b", "type": "nullTOP", "family": "TOP",
              "x": 0, "y": 0}]
    is_error, text, _ = live("capture_network_layout", {"comp_path": "/project1"},
                             _layout_answer(nodes))
    assert not is_error
    assert "does not send node sizes" in text and "not checked" in text


def test_overlaps_are_counted_per_container(live):
    nodes = [
        {"name": "a", "path": "/p/a", "parent": "/p", "type": "nullTOP", "family": "TOP",
         "x": 0, "y": 0, "w": 130, "h": 90, "docked_to": None},
        {"name": "b", "path": "/p/c/b", "parent": "/p/c", "type": "nullTOP", "family": "TOP",
         "x": 0, "y": 0, "w": 130, "h": 90, "docked_to": None},
    ]
    _, text, _ = live("capture_network_layout", {"comp_path": "/p", "depth": 2},
                      _layout_answer(nodes))
    assert "Overlapping" not in text   # same place, different containers: no overlap


# =============================================================================
# Ticket 39: wire and unwire one input (wire_td_node)
# =============================================================================

class _FakeUndo:
    """Stand-in for ``ui.undo`` (as test_live_undo_steps measures it): newest entry
    first; a block with a change in it becomes one entry."""

    def __init__(self):
        self.globalState, self.state = True, False
        self.undoStack, self.events, self._open, self._changed = [], [], None, False

    def startBlock(self, name):
        self.events.append(("start", name))
        self._open, self._changed = name, False

    def endBlock(self):
        self.events.append(("end", self._open))
        if self._open is not None and self._changed:
            self.undoStack.insert(0, self._open)
        self._open = None


def _wiring_net(undo):
    """/project1 with a noise TOP, a two-output TOP, a level TOP, a CHOP, a base COMP
    (one input, one output) and a TOP after it. Every connect/disconnect is a change
    the fake undo sees."""
    root = _Op("/", "rootCOMP", 0, 0)
    p = _Op("/project1", "containerCOMP", 0, 0, parent=root)
    ops = {o.name: o for o in (
        _Op("/project1/noise1", "noiseTOP", 0, 1, parent=p),
        _Op("/project1/split1", "rgbkeyTOP", 1, 2, parent=p),
        _Op("/project1/level1", "levelTOP", 1, 1, parent=p),
        _Op("/project1/lfo1", "lfoCHOP", 0, 1, parent=p),
        _Op("/project1/base1", "baseCOMP", 1, 1, parent=p),
        _Op("/project1/null1", "nullTOP", 1, 1, parent=p),
    )}
    ops["project1"], ops["/"] = p, root
    for o in ops.values():
        for c in o.inputConnectors:
            real_connect, real_disconnect = c.connect, c.disconnect

            def connect(other, _f=real_connect):
                _f(other)
                undo._changed = undo._changed or undo._open is not None

            def disconnect(_f=real_disconnect):
                _f()
                undo._changed = undo._changed or undo._open is not None

            c.connect, c.disconnect = connect, disconnect
    return ops


@pytest.fixture
def wiring(monkeypatch):
    undo = _FakeUndo()
    api = _load(os.path.join(_SERVICES, "api_service.py"), "api_service_wiring")
    ops = _wiring_net(undo)
    by_path = {o.path: o for o in ops.values()}
    monkeypatch.setattr(api.td, "op", lambda p: by_path.get(p), raising=False)
    monkeypatch.setattr(api.td, "ui", types.SimpleNamespace(undo=undo), raising=False)
    monkeypatch.setattr(api.td, "parent", lambda: None, raising=False)
    monkeypatch.delenv("TD_BUILDER_LIVE_UNDO", raising=False)
    svc = api.TouchDesignerApiService()
    monkeypatch.setattr(svc, "_ensure_restore_point_tracked", lambda: None)
    return types.SimpleNamespace(svc=svc, ops=ops, undo=undo)


def test_connect_by_output_and_input_index_is_one_undo_step(wiring):
    r = wiring.svc.wire_node("/project1/level1", 0, "/project1/split1", 1)
    assert r["success"] is True, r.get("error")
    d = r["data"]
    assert d["inputs"] == [{"from": "/project1/split1", "input": 0, "output": 1}]
    assert wiring.ops["level1"].inputConnectors[0].connections[0].owner is wiring.ops["split1"]
    assert wiring.undo.undoStack == [d["undo"]["step"]]
    assert d["undo"]["recorded"] is True
    assert d["undo"]["step"].startswith("TD Builder: wire_td_node ")
    assert "/project1/split1" in d["undo"]["step"] and "/project1/level1" in d["undo"]["step"]


def test_a_source_beside_the_node_can_be_named_alone(wiring):
    r = wiring.svc.wire_node("/project1/level1", 0, "noise1")
    assert r["success"] is True, r.get("error")
    assert r["data"]["inputs"] == [{"from": "/project1/noise1", "input": 0}]


def test_connecting_over_a_wire_says_what_it_replaced(wiring):
    wiring.svc.wire_node("/project1/level1", 0, "/project1/noise1")
    r = wiring.svc.wire_node("/project1/level1", 0, "/project1/split1", 0)
    assert r["data"]["replaced"] == [{"from": "/project1/noise1", "output": 0}]
    assert len(wiring.undo.undoStack) == 2


def test_a_component_as_the_source_works(wiring):
    r = wiring.svc.wire_node("/project1/null1", 0, "/project1/base1")
    assert r["success"] is True, r.get("error")
    assert r["data"]["inputs"] == [{"from": "/project1/base1", "input": 0}]


def test_wiring_into_a_components_input_works(wiring):
    r = wiring.svc.wire_node("/project1/base1", 0, "/project1/noise1")
    assert r["success"] is True, r.get("error")
    assert r["data"]["inputs"] == [{"from": "/project1/noise1", "input": 0}]


def test_disconnect_lists_the_connections_read_back(wiring):
    wiring.svc.wire_node("/project1/level1", 0, "/project1/noise1")
    r = wiring.svc.wire_node("/project1/level1", 0, action="disconnect")
    assert r["success"] is True, r.get("error")
    assert r["data"]["inputs"] == []
    assert r["data"]["replaced"] == [{"from": "/project1/noise1", "output": 0}]
    assert wiring.ops["level1"].inputConnectors[0].connections == []
    assert len(wiring.undo.undoStack) == 2 and r["data"]["undo"]["recorded"] is True


def test_disconnecting_an_empty_input_changes_nothing_and_makes_no_step(wiring):
    r = wiring.svc.wire_node("/project1/level1", 0, action="disconnect")
    assert r["success"] is True
    assert r["data"]["changed"] is False and wiring.undo.undoStack == []


@pytest.mark.parametrize("args, words", [
    (("/project1/nope", 0, "/project1/noise1"), ["/project1/nope", "not found", "Nothing was wired"]),
    (("/project1/level1", 0, "/project1/nope"), ["/project1/nope", "not found"]),
    (("/project1/level1", 3, "/project1/noise1"), ["input 3", "1 input", "0"]),
    (("/project1/level1", 0, "/project1/split1", 2), ["output 2", "2 outputs", "0 to 1"]),
    (("/project1/noise1", 0, "/project1/level1"), ["no inputs"]),
    # A CHOP into a TOP: here for the sweep below (no wire on ANY input afterwards).
    (("/project1/level1", 0, "/project1/lfo1"), ["CHOP", "TOP", "Cannot"]),
    (("/project1/level1", 0, "/project1/level1"), ["itself"]),
    (("/project1/level1", 0, None), ["source_path"]),
])
def test_refused_with_a_reason_and_nothing_changed(wiring, args, words):
    r = wiring.svc.wire_node(*args)
    assert r["success"] is False
    for w in words:
        assert w in r["error"], (w, r["error"])
    assert wiring.undo.undoStack == []
    assert all(c.connections == [] for o in wiring.ops.values() for c in o.inputConnectors)


def test_a_family_mismatch_is_refused_before_touchdesigner_is_asked(wiring, monkeypatch):
    """Measured on 2025.33550: a CHOP into a component whose In operator is a TOP
    raised in TouchDesigner but still left an (empty) undo entry. The families are
    compared first, so TouchDesigner is never asked."""
    asked = []
    target = wiring.ops["level1"].inputConnectors[0]
    monkeypatch.setattr(target, "connect", lambda other: asked.append(other))
    r = wiring.svc.wire_node("/project1/level1", 0, "/project1/lfo1")
    assert r["success"] is False and asked == [] and wiring.undo.undoStack == []
    assert "CHOP" in r["error"] and "TOP" in r["error"] and "Cannot" in r["error"]
    assert r["sourceFamily"] == "CHOP" and r["targetFamily"] == "TOP"


def test_a_component_input_carries_its_in_operators_family(wiring, monkeypatch):
    base = wiring.ops["base1"]
    base.inputConnectors[0].inOP = types.SimpleNamespace(family="TOP")
    asked = []
    monkeypatch.setattr(base.inputConnectors[0], "connect", lambda other: asked.append(other))
    r = wiring.svc.wire_node("/project1/base1", 0, "/project1/lfo1")
    assert r["success"] is False and asked == [] and "CHOP" in r["error"]


def test_touchdesigner_refusing_reads_the_input_back(wiring, monkeypatch):
    """Families that look fine but TouchDesigner still raises: the answer says what
    the input holds afterwards and carries the undo report."""
    def boom(other):
        wiring.undo._changed = True          # TouchDesigner recorded something
        raise RuntimeError("Invalid number or type of arguments. See help for details.")
    monkeypatch.setattr(wiring.ops["level1"].inputConnectors[0], "connect", boom)
    r = wiring.svc.wire_node("/project1/level1", 0, "/project1/noise1")
    assert r["success"] is False
    assert "Invalid number or type of arguments" in r["error"]
    assert "See help" not in r["error"]
    assert "Nothing was wired: input 0 holds nothing" in r["error"]
    assert "undo" in r["error"].lower()


def test_the_edit_record_and_the_undo_step_use_the_tools_name(wiring):
    """Ticket 58: one edit, one name. The undo step was ``wire_td_node`` and the
    edit record (get_mutation_status's ``last_mutation.tool``) ``wire_node``."""
    r = wiring.svc.wire_node("/project1/level1", 0, "/project1/noise1")
    assert r["data"]["undo"]["step"].startswith("TD Builder: wire_td_node ")
    assert wiring.svc._last_mutation["tool"] == "wire_td_node"
    wiring.svc.wire_node("/project1/level1", 0, action="disconnect")
    assert wiring.svc._last_mutation["tool"] == "wire_td_node"


def test_a_wire_not_made_without_an_error_carries_the_inputs_and_undo(wiring, monkeypatch):
    """The branch the code review named (finding 7): TouchDesigner neither makes
    the wire nor raises. The details are what the client needs to say that an
    empty undo step may now be on the stack."""
    def quietly(other):
        wiring.undo._changed = True          # TouchDesigner recorded something
    monkeypatch.setattr(wiring.ops["level1"].inputConnectors[0], "connect", quietly)
    r = wiring.svc.wire_node("/project1/level1", 0, "/project1/noise1")
    assert r["success"] is False and "raised no error" in r["error"]
    assert r["inputs"] == [] and r["undo"]["recorded"] is True


def _recorded(wiring):
    status = wiring.svc.get_mutation_status()["data"]
    last = status["last_mutation"]
    return status["api_dirty_since_snapshot"], last and (last["tool"], last["target"], last["outcome"])


_WIRE_RECORDED = (True, ("wire_td_node", "/project1/level1", "error"))


def _through_the_client(live, r, **more):
    return live("wire_td_node", {"node_path": "/project1/level1", **more}, r)[1]


def test_a_wire_that_was_made_and_then_refused_is_recorded(wiring, live, monkeypatch):
    """The answer said "The input CHANGED", and get_mutation_status knew of no edit
    (ticket 194; the connector is the review's)."""
    connector = wiring.ops["level1"].inputConnectors[0]
    real = connector.connect

    def makes_and_raises(other):
        real(other)
        raise RuntimeError("Unable to connect. See help for details.")
    monkeypatch.setattr(connector, "connect", makes_and_raises)
    r = wiring.svc.wire_node("/project1/level1", 0, "/project1/noise1")
    assert r["success"] is False
    assert "The input CHANGED: input 0 holds /project1/noise1 (output 0)" in r["error"]
    assert _recorded(wiring) == _WIRE_RECORDED
    text = _through_the_client(live, r, source_path="/project1/noise1")
    assert "Ctrl+Z there takes it back" in text and "changes nothing" not in text


def test_a_refused_wire_that_changed_nothing_is_not_recorded(wiring, monkeypatch):
    monkeypatch.setattr(wiring.ops["level1"].inputConnectors[0], "connect",
                        mock.Mock(side_effect=RuntimeError("Unable to connect.")))
    assert "Nothing was wired" in wiring.svc.wire_node(
        "/project1/level1", 0, "/project1/noise1")["error"]
    assert _recorded(wiring) == (False, None)


def test_an_old_wire_that_is_gone_without_an_error_is_recorded(wiring, live, monkeypatch):
    wiring.svc.wire_node("/project1/level1", 0, "/project1/split1", 1)
    wiring.svc._last_mutation, wiring.svc._dirty_since_snapshot = None, False
    connector = wiring.ops["level1"].inputConnectors[0]
    monkeypatch.setattr(connector, "connect", lambda other: connector.disconnect())
    r = wiring.svc.wire_node("/project1/level1", 0, "/project1/noise1")
    assert r["success"] is False and "raised no error" in r["error"]
    assert "The input CHANGED: input 0 holds nothing, before /project1/split1 (output 1)" in r["error"]
    assert _recorded(wiring) == _WIRE_RECORDED
    assert "changes nothing" not in _through_the_client(live, r, source_path="/project1/noise1")


@pytest.mark.parametrize("gone", [True, False])
def test_a_disconnect_that_raises_says_what_the_input_holds(wiring, live, monkeypatch, gone):
    wiring.svc.wire_node("/project1/level1", 0, "/project1/noise1")
    wiring.svc._last_mutation, wiring.svc._dirty_since_snapshot = None, False
    connector = wiring.ops["level1"].inputConnectors[0]
    real = connector.disconnect

    def raises():
        if gone:
            real()
        raise RuntimeError("busy")
    monkeypatch.setattr(connector, "disconnect", raises)
    r = wiring.svc.wire_node("/project1/level1", 0, action="disconnect")
    assert r["success"] is False and "RuntimeError: busy" in r["error"]
    holds = "nothing" if gone else "/project1/noise1 (output 0)"
    assert f"input 0 holds {holds}" in r["error"]
    assert ("The input CHANGED" if gone else "Nothing changed") in r["error"]
    assert _recorded(wiring) == (_WIRE_RECORDED if gone else (False, None))
    assert "changes nothing" not in _through_the_client(live, r, action="disconnect")


def test_an_unknown_action_is_refused(wiring):
    r = wiring.svc.wire_node("/project1/level1", 0, "/project1/noise1", action="swap")
    assert r["success"] is False and "connect" in r["error"] and "disconnect" in r["error"]


def test_wiring_inside_the_bridge_component_is_refused(wiring, monkeypatch):
    api = sys.modules["td"]
    monkeypatch.setattr(api, "parent", lambda: wiring.ops["project1"], raising=False)
    r = wiring.svc.wire_node("/project1/level1", 0, "/project1/noise1")
    assert r["success"] is False and "Refused" in r["error"]


def _wire_answer(**over):
    data = {"action": "connect", "node": "/project1/level1", "input": 0,
            "source": "/project1/split1", "output": 1, "changed": True, "replaced": [],
            "inputs": [{"from": "/project1/split1", "input": 0, "output": 1}],
            "inputConnectorCount": 1,
            "undo": {"step": "TD Builder: wire_td_node /project1/split1[1] -> /project1/level1[0]",
                     "recorded": True}}
    data.update(over)
    return {"success": True, "data": data}


def test_tool_answer_names_the_wire_and_the_inputs_read_back(live):
    is_error, text, sent = live("wire_td_node", {"node_path": "/project1/level1",
                                                 "source_path": "/project1/split1",
                                                 "output_index": 1}, _wire_answer())
    assert not is_error
    # The error check after an edit reads the component first; the wire is the one POST.
    wires = [kw for endpoint, kw in sent if endpoint == "/api/nodes/wire"]
    assert len(wires) == 1
    assert wires[0]["json"] == {"nodePath": "/project1/level1", "inputIndex": 0,
                                "sourcePath": "/project1/split1", "outputIndex": 1,
                                "action": "connect"}
    assert "Connected /project1/split1 (output 1) → /project1/level1 (input 0)" in text
    assert "0←split1(out 1)" in text
    assert "Not undoable" not in text


def test_tool_answer_for_a_disconnect(live):
    is_error, text, _ = live("wire_td_node", {"node_path": "/project1/level1",
                                              "action": "disconnect"},
                             _wire_answer(action="disconnect", source=None, output=None,
                                          inputs=[], replaced=[{"from": "/project1/noise1",
                                                                "output": 0}]))
    assert not is_error
    assert "Disconnected input 0 of /project1/level1 (was /project1/noise1" in text
    assert "no wired inputs" in text


def test_tool_refusal_is_an_error(live):
    is_error, text, _ = live("wire_td_node", {"node_path": "/project1/level1",
                                              "source_path": "/project1/lfo1"},
                             {"success": False, "error": "TouchDesigner cannot connect a CHOP output into a TOP input."})
    assert is_error and "CHOP" in text


def test_a_wire_not_made_says_the_undo_step_may_be_empty(live):
    """Ticket 58: TouchDesigner made no wire and raised no error, but recorded an
    undo step. The agent is told the input read back and that Ctrl+Z on that step
    changes nothing, so it does not tell the artist to undo it."""
    is_error, text, _ = live("wire_td_node", {"node_path": "/project1/base1",
                                              "source_path": "/project1/lfo1"},
                             {"success": False, "error": (
                                 "TouchDesigner did not make the wire from output 0 of "
                                 "/project1/lfo1 (CHOP) into input 0 of /project1/base1 "
                                 "(COMP); it raised no error. The families may not connect."),
                              "inputs": [{"from": "/project1/noise1", "input": 0}],
                              "undo": {"step": "TD Builder: wire_td_node /project1/lfo1[0] -> "
                                               "/project1/base1[0]", "recorded": True}})
    assert is_error
    assert "Inputs of /project1/base1 read back: 0←noise1" in text
    assert "empty undo step" in text
    assert "TD Builder: wire_td_node /project1/lfo1[0] -> /project1/base1[0]" in text
    assert "changes nothing" in text


def test_a_refusal_that_already_names_the_undo_step_is_not_repeated(live):
    """TouchDesigner raised: the bridge's text already says the step was recorded
    and what the input holds; the client adds nothing twice."""
    err = ("TouchDesigner refused to connect output 0 of /project1/lfo1 (CHOP) into "
           "input 0 of /project1/base1 (TOP): bad. Nothing was wired: input 0 holds "
           "nothing. TouchDesigner still recorded an undo step (TD Builder: wire_td_node "
           "x); Ctrl+Z on it changes nothing here.")
    is_error, text, _ = live("wire_td_node", {"node_path": "/project1/base1",
                                              "source_path": "/project1/lfo1"},
                             {"success": False, "error": err, "inputs": [],
                              "sourceFamily": "CHOP", "targetFamily": "TOP",
                              "undo": {"step": "TD Builder: wire_td_node x", "recorded": True}})
    assert is_error and text.count("undo step") == 1
    assert "read back" not in text


def test_a_refused_wire_from_an_older_component_reads_as_before(live):
    """A component before this change sends no details: the text is the bridge's."""
    is_error, text, _ = live("wire_td_node", {"node_path": "/project1/level1",
                                              "source_path": "/project1/lfo1"},
                             {"success": False, "error": "Cannot wire. Nothing was wired."})
    assert is_error and text == "Not wired: Cannot wire. Nothing was wired."


def test_wire_notes_come_in_the_order_of_the_other_edit_tools(live):
    """Ticket 58: restore point first, then undo, then where the editor moved (as
    _edit_notes gives them for create, update, delete)."""
    is_error, text, _ = live("wire_td_node", {"node_path": "/project1/level1",
                                              "source_path": "/project1/split1",
                                              "output_index": 1},
                             _wire_answer(restorePoint={"status": "skipped"},
                                          undo={"step": None, "recorded": False, "why": "off"},
                                          follow={"moved": True, "pane": "pane1",
                                                  "node": "/project1/level1"}))
    assert not is_error
    restore, undo, follow = (text.index("Restore point unavailable"),
                             text.index("Not an undo step"), text.index("Follow agent"))
    assert restore < undo < follow


def test_an_older_component_says_it_has_no_wiring_route(live, monkeypatch):
    client = __import__("td_live_client")

    class _Old(_FakeClient):
        async def _go(self, endpoint, **kw):
            self.sent.append((endpoint, kw))
            # What a component before 1.12.0 answers (openapi_router.route_request).
            return httpx.Response(200, json={
                "success": False, "data": None, "errorCategory": "not_found",
                "error": "[NOT_FOUND] No route matched for POST /api/nodes/wire"})

    monkeypatch.setattr(client, "TDClient", lambda **kw: _Old({}, []))
    out = asyncio.run(client.call_live_tool("wire_td_node", {
        "node_path": "/project1/level1", "source_path": "/project1/noise1"}))
    text = out[0].text
    assert isinstance(out, client.LiveFailure)
    assert "older than 1.12.0" in text and "execute_python_script" in text



# =============================================================================
# Ticket 48: list nodes by type or family (get_td_nodes op_type / family)
# =============================================================================

def _families():
    """Stand-in for TouchDesigner's ``families``: family -> operator classes."""
    def cls(name):
        return type(name, (), {})
    return {
        "TOP": [cls("glslTOP"), cls("noiseTOP"), cls("nullTOP"), cls("levelTOP")],
        "CHOP": [cls("lfoCHOP"), cls("nullCHOP")],
        "COMP": [cls("baseCOMP"), cls("containerCOMP")],
        "DAT": [cls("textDAT"), cls("infoDAT")],
        "SOP": [], "MAT": [], "POP": [],
    }


@pytest.fixture
def listing(monkeypatch):
    api = _load(os.path.join(_SERVICES, "api_service.py"), "api_service_listing")
    root = _Op("/", "rootCOMP", 0, 0)
    p = _Op("/project1", "containerCOMP", 0, 0, parent=root)
    for i in range(1, 6):
        _Op(f"/project1/glsl{i}", "glslTOP", 1, 1, parent=p)
    _Op("/project1/noise1", "noiseTOP", 0, 1, parent=p)
    _Op("/project1/lfo1", "lfoCHOP", 0, 1, parent=p)
    _Op("/project1/lfo2", "lfoCHOP", 0, 1, parent=p)
    inner = _Op("/project1/base1", "baseCOMP", 1, 1, parent=p)
    _Op("/project1/base1/glsl9", "glslTOP", 1, 1, parent=inner)
    by_path = {}

    def walk(o):
        by_path[o.path] = o
        for c in o.children:
            walk(c)

    walk(root)
    monkeypatch.setattr(api.td, "op", lambda path: by_path.get(path), raising=False)
    monkeypatch.setattr(api.td, "families", _families(), raising=False)
    svc = api.TouchDesignerApiService()
    monkeypatch.setattr(svc, "_get_node_summary_light",
                        lambda n: {"name": n.name, "path": n.path, "opType": n.OPType})
    return svc


def test_type_filter_alone(listing):
    r = listing.get_nodes("/project1", op_type="glslTOP")
    d = r["data"]
    assert [n["name"] for n in d["nodes"]] == [f"glsl{i}" for i in range(1, 6)]
    assert d["totalCount"] == 5 and d["filter"] == {"type": "glslTOP", "family": None}


def test_type_filter_ignores_case(listing):
    d = listing.get_nodes("/project1", op_type="GLSLtop")["data"]
    assert d["totalCount"] == 5 and d["filter"]["type"] == "glslTOP"


def test_family_filter_alone(listing):
    d = listing.get_nodes("/project1", family="chop")["data"]
    assert [n["name"] for n in d["nodes"]] == ["lfo1", "lfo2"]
    assert d["filter"] == {"type": None, "family": "CHOP"}


def test_filter_with_the_name_pattern_searches_below_like_the_pattern(listing):
    d = listing.get_nodes("/project1", pattern="glsl*", op_type="glslTOP")["data"]
    assert sorted(n["name"] for n in d["nodes"]) == sorted(
        [f"glsl{i}" for i in range(1, 6)] + ["glsl9"])


def test_limit_says_how_many_matched_and_how_many_were_left_out(listing):
    d = listing.get_nodes("/project1", op_type="glslTOP", limit=2)["data"]
    assert d["returnedCount"] == 2 and d["totalCount"] == 5 and d["truncated"] is True
    assert d["leftOut"] == 3


def test_unknown_family_is_refused_with_the_valid_ones(listing):
    r = listing.get_nodes("/project1", family="TOPS")
    assert r["success"] is False
    for fam in ("CHOP", "COMP", "DAT", "MAT", "POP", "SOP", "TOP"):
        assert fam in r["error"]


def test_unknown_type_is_refused_with_near_and_present_types(listing):
    r = listing.get_nodes("/project1", op_type="glsl")
    assert r["success"] is False
    assert "glslTOP" in r["error"]                    # near
    assert "lfoCHOP" in r["error"]                    # present under /project1


def test_no_filter_answers_exactly_as_before(listing):
    d = listing.get_nodes("/project1")["data"]
    assert set(d) == {"nodes", "totalCount", "returnedCount", "truncated"}


def _nodes_answer(names, total=None, **extra):
    nodes = [{"name": n, "path": f"/project1/{n}", "opType": "glslTOP"} for n in names]
    data = {"nodes": nodes, "totalCount": total or len(nodes), "returnedCount": len(nodes),
            "truncated": (total or len(nodes)) > len(nodes)}
    data.update(extra)
    return {"success": True, "data": data}


def test_tool_sends_the_filters_and_says_what_matched(live):
    is_error, text, sent = live(
        "get_td_nodes", {"parent_path": "/project1", "op_type": "glslTOP", "limit": 2},
        _nodes_answer(["glsl1", "glsl2"], total=5, leftOut=3,
                      filter={"type": "glslTOP", "family": None}))
    assert not is_error
    assert sent[0][1]["params"] == {"parentPath": "/project1", "limit": 2, "opType": "glslTOP"}
    assert "5 matched type glslTOP" in text and "3 left out by the limit" in text


def test_tool_without_a_filter_sends_and_says_what_it_did_before(live):
    answer = _nodes_answer(["a", "b"])
    _, text, sent = live("get_td_nodes", {"parent_path": "/project1"}, answer)
    assert sent[0][1]["params"] == {"parentPath": "/project1"}
    assert text == ("## Nodes under /project1\n\n"
                    "- `a` (glslTOP) - /project1/a\n- `b` (glslTOP) - /project1/b\n\n"
                    "_2 of 2 node(s) shown._")


def test_an_older_component_is_reported_as_unable_to_filter(live):
    # An older component ignores opType/family and lists everything.
    is_error, text, _ = live("get_td_nodes", {"parent_path": "/project1", "family": "TOP"},
                             _nodes_answer(["glsl1", "lfo1"]))
    assert is_error
    assert "cannot filter" in text and "1.12.0" in text
    assert "lfo1" not in text
