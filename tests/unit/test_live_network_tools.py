"""Tickets 17 (live half), 39 and 48: the layout capture names overlapping nodes,
one tool wires or unwires one input, and the node list filters by type or family.

Bridge halves run against stand-ins for TouchDesigner operators (no TouchDesigner
needed); client halves run through the live server's tool handler with a fake
HTTP client, so the answer text is what an agent reads.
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
_SERVICES = os.path.join(_MODULES_DIR, "mcp", "services")
_NODE_LAYOUT = os.path.join(_REPO_ROOT, "MCP", "engine", "core", "node_layout.py")


def _load(path, name, monkeypatch=None, td_stub=None):
    if _MODULES_DIR not in sys.path:
        sys.path.append(_MODULES_DIR)
    if td_stub is not None:
        monkeypatch.setitem(sys.modules, "td", td_stub)
    else:
        sys.modules.setdefault("td", mock.MagicMock(name="td"))
    sys.modules.setdefault("tdu", mock.MagicMock(name="tdu"))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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


def _wire(src, out_index, dst, in_index):
    dst.inputConnectors[in_index].connect(src.outputConnectors[out_index])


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
    nl = node_layout()
    assert f"{nl.DOCK_DROP} below" in text and f"{nl.DOCK_STEP} apart" in text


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
