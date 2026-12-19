"""A POP's attributes, point count, bounds and sample values through get_top_info
(ticket 41, MCP API 1.13.0). No new tool (owner's answer to ticket 14).

Why ``get_top_info``: it is the read-only tool that says what an operator's output
holds without an image, and it already gives the cook age (ticket 13).
``capture_op_viewer`` renders a viewer in two requests and sends an image;
``get_td_node_parameters`` is about parameters.

Measured on TouchDesigner 2025.33550 (ticket 43 evidence): ``points(name, 5, 3)``
with positional start and count ignores them and returns every point; only the
keywords ``startIndex=`` and ``count=`` work. ``computeBounds()`` answers zeros on a
POP; ``bounds()`` is right. Reading the POP itself is never behind a change (a POP
to CHOP probe is one cook behind). So the bridge reads with keywords only, never
asks for every point, and uses ``bounds()``.

Seams: the capture service with a stand-in ``td``; the client with a fake HTTP
client.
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
_CAPTURE_PY = os.path.join(_MODULES_DIR, "mcp", "services", "capture_service.py")
_LIVE_PY = os.path.join(_REPO_ROOT, "MCP", "live_client", "td_live_client.py")


def _load(name, path):
    if _MODULES_DIR not in sys.path:
        sys.path.append(_MODULES_DIR)
    sys.modules.setdefault("td", mock.MagicMock(name="td"))
    sys.modules.setdefault("tdu", mock.MagicMock(name="tdu"))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cap = _load("td_capture_service_pop_values", _CAPTURE_PY)
live = _load("td_live_client_pop_values", _LIVE_PY)


class _Attr:
    def __init__(self, name, type_="AttribDataType.FLOAT32", size=1, is_array=False):
        self.name, self.type, self.size, self.isArray = name, type_, size, is_array


class _Vec(tuple):
    """Like TouchDesigner's vector values: iterable, not a list."""


class _V3:
    def __init__(self, x, y, z):
        self.x, self.y, self.z = x, y, z


class _Pop:
    family = "POP"
    OPType = "glslPOP"
    path = "/project1/glsl1"
    valid = True

    def __init__(self, n=10_000, now=1000, last=1000):
        self.n = n
        self.cookAbsFrame, self.cookTime = last, 0.2
        self._now = now
        self.pointAttributes = [_Attr("P", size=3), _Attr("N", size=3),
                                _Attr("Heat"), _Attr("PartId", "AttribDataType.UINT32"),
                                _Attr("Nebr", "AttribDataType.UINT32", size=40, is_array=True)]
        self.vertAttributes = [_Attr("Tex", size=3)]
        self.primAttributes = []
        self.calls = []

    def _cook(self):
        self.cookAbsFrame = self._now

    def numPoints(self, delayed=False, max=False):
        self._cook()
        return self.n

    def numPrims(self, delayed=False, max=False, primType=None):
        return 9_801

    def numVerts(self, delayed=False, max=False, lineStrips=False):
        return 39_204

    def bounds(self, delayed=False):
        self._cook()
        return types.SimpleNamespace(min=_V3(-1, -2, 0), max=_V3(1, 2, 0),
                                     center=_V3(0, 0, 0), size=_V3(2, 4, 0))

    def computeBounds(self):  # zeros on a POP (measured): must not be used
        raise AssertionError("computeBounds() answers zeros on a POP")

    def _values(self, kind, name, *pos, startIndex=0, count=-1, delayed=False):
        self.calls.append((kind, name, pos, startIndex, count))
        if pos:  # TouchDesigner ignores positional start/count: every point from 0
            startIndex, count = 0, -1
        end = self.n if count == -1 else min(self.n, startIndex + count)
        attr = {a.name: a for a in self.pointAttributes + self.vertAttributes}[name]
        out = []
        for i in range(startIndex, end):
            if attr.isArray:
                out.append(_Vec([i] * attr.size))
            elif attr.size == 3:
                out.append(_Vec((i * 0.5, 1.0, 0.0)))
            else:
                out.append(float(i) * 7.0 if name == "Heat" else i)
        return out

    def points(self, name, *pos, **kw):
        return self._values("points", name, *pos, **kw)

    def verts(self, name, *pos, **kw):
        return self._values("verts", name, *pos, **kw)

    def prims(self, name, *pos, **kw):
        return self._values("prims", name, *pos, **kw)


@pytest.fixture
def info(monkeypatch):
    def run(node, now=1000, **kw):
        monkeypatch.setattr(cap.td, "op", lambda p: node)
        monkeypatch.setattr(cap.td, "absTime", types.SimpleNamespace(frame=now), raising=False)
        monkeypatch.setattr(cap.td, "project", types.SimpleNamespace(cookRate=60), raising=False)
        return cap.CaptureService().get_top_info(node.path, **kw)
    return run


def _ok(r):
    assert r["success"] is True, r
    return r["data"]


def test_a_pop_gives_counts_bounds_and_attributes_with_types(info):
    d = _ok(info(_Pop()))
    assert d["family"] == "POP" and d["type"] == "glslPOP"
    assert (d["num_points"], d["num_prims"], d["num_verts"]) == (10_000, 9_801, 39_204)
    assert d["bounds"]["min"] == [-1, -2, 0] and d["bounds"]["size"] == [2, 4, 0]
    attrs = {a["name"]: a for a in d["point_attributes"]}
    assert attrs["P"] == {"name": "P", "type": "FLOAT32", "size": 3, "is_array": False}
    assert attrs["PartId"]["type"] == "UINT32" and attrs["Nebr"]["is_array"] is True
    assert d["vert_attributes"][0]["name"] == "Tex" and d["prim_attributes"] == []


def test_samples_are_read_with_keywords_and_capped(info):
    node = _Pop()
    d = _ok(info(node))
    assert d["sample"]["start"] == 0 and d["sample"]["count"] == cap.POP_SAMPLE_DEFAULT
    assert d["sample"]["points"]["P"][1] == [0.5, 1.0, 0.0]
    assert d["sample"]["points"]["Heat"] == [0.0, 7.0, 14.0, 21.0, 28.0]  # a custom attribute
    assert all(not c[2] and c[4] != -1 for c in node.calls), node.calls  # never positional, never all
    assert sum(len(v) for v in d["sample"]["points"].values()) < 100


def test_a_large_pop_never_returns_every_point(info):
    d = _ok(info(_Pop(n=1_000_000), sample_count=10_000))
    assert d["sample"]["count"] == cap.POP_SAMPLE_MAX
    assert all(len(v) <= cap.POP_SAMPLE_MAX for v in d["sample"]["points"].values())
    assert d["sample"]["capped"] is True


def test_a_long_array_value_is_cut_and_says_so(info):
    d = _ok(info(_Pop()))
    nebr = d["sample"]["points"]["Nebr"][0]
    assert len(nebr) == cap.POP_VALUE_MAX_COMPONENTS
    assert "Nebr" in d["sample"]["cut_values"]


def test_a_start_past_the_end_samples_nothing(info):
    d = _ok(info(_Pop(n=4), sample_start=10))
    assert d["sample"]["points"] == {} and d["num_points"] == 4


def test_sample_start_pages(info):
    d = _ok(info(_Pop(), sample_start=100, sample_count=2))
    assert d["sample"]["points"]["Heat"] == [700.0, 707.0]


def test_vertex_samples(info):
    d = _ok(info(_Pop(), sample_count=2))
    assert d["sample"]["verts"]["Tex"] == [[0.0, 1.0, 0.0], [0.5, 1.0, 0.0]]


def test_the_age_is_taken_before_the_read_that_cooks_it(info):
    d = _ok(info(_Pop(last=376), now=1000))
    assert d["frames_since_cook"] == 624 and d["cooked_by_this_call"] is True


def test_a_top_answer_is_unchanged(info, monkeypatch):
    top = types.SimpleNamespace(path="/project1/noise1", width=256, height=256, aspect=1.0,
                                pixelFormat="rgba8fixed", gpuMemory=1, cookTime=0.1,
                                cookAbsFrame=1000, family="TOP")
    d = _ok(info(top))
    assert d["width"] == 256 and "point_attributes" not in d


def test_another_family_is_still_refused(info):
    chop = types.SimpleNamespace(path="/project1/lfo1", family="CHOP", cookAbsFrame=1)
    r = info(chop)
    assert r["success"] is False and "POP" in r["error"]


# ---- the client -----------------------------------------------------------------

class _Client:
    def __init__(self, payload):
        self.payload, self.calls = payload, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def get(self, endpoint, params=None):
        self.calls.append((endpoint, params))
        return httpx.Response(200, json=self.payload)


def _text(monkeypatch, payload, **args):
    client = _Client(payload)
    monkeypatch.setattr(live, "TDClient", lambda **kw: client)
    out = asyncio.run(live.call_live_tool(
        "get_top_info", {"operator_path": "/project1/glsl1", **args}))
    return "\n".join(c.text for c in out), client


def test_client_renders_a_pop(monkeypatch, info):
    d = _ok(info(_Pop(), sample_count=3))
    text, client = _text(monkeypatch, {"success": True, "data": d}, sample_count=3)
    assert client.calls[0][1]["sample_count"] == 3
    assert "POP Info: /project1/glsl1" in text and "10000" in text.replace(",", "")
    assert "| P | FLOAT32 | 3 |" in text and "Heat" in text and "UINT32" in text
    assert "min (-1, -2, 0)" in text
    assert "points 0 to 2" in text and "[0.5, 1.0, 0.0]" in text
    assert "Nebr" in text and "cut" in text


def test_client_sends_no_sample_arguments_when_not_asked(monkeypatch, info):
    d = _ok(info(_Pop()))
    _, client = _text(monkeypatch, {"success": True, "data": d})
    assert client.calls[0][1] == {"operator_path": "/project1/glsl1"}


def test_client_on_an_older_component_says_how_to_read_a_pop(monkeypatch):
    text, _ = _text(monkeypatch, {"success": False,
                                  "error": "Operator is not a TOP: /project1/glsl1"})
    assert "older than 1.13.0" in text and "startIndex=" in text and "bounds()" in text
