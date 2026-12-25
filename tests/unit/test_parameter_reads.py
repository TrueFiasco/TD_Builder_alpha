"""Parameter reads: bind and export sources, a name filter, a cap (ticket 12).

``get_td_node_parameters`` since MCP API 1.11.0:

* ``_expressions`` gives a bound parameter's ``bindExpr`` and an exported one's
  ``exportOP`` and ``exportSource`` (measured on 2025.33550: a CHOP export shows
  as a Channel, a Par bind as ``bindExpr`` + ``bindMaster``);
* ``pattern`` narrows the answer to matching names (TouchDesigner's own pattern
  match, case-sensitive; several patterns separated by spaces or commas);
* ``offset``/``limit`` page it, and the client cuts an answer over the answer
  budget in whole entries, never in the middle of one, and says how to get the
  rest.

Every existing key keeps its shape. An older component sends every parameter:
the client filters and pages it itself and says the bind and export sources are
missing.

Seams: ``TouchDesignerApiService`` with stand-in operators; the HTTP handler with
a stubbed service; the client with a fake HTTP client.
"""
from __future__ import annotations

import asyncio
import fnmatch
import importlib.util
import json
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


def _load(name, path):
    if _MODULES_DIR not in sys.path:
        sys.path.append(_MODULES_DIR)
    sys.modules.setdefault("td", mock.MagicMock(name="td"))
    sys.modules.setdefault("tdu", mock.MagicMock(name="tdu"))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


api = _load("td_webserver_api_service_par_reads", _API_SERVICE_PY)
live = _load("td_live_client_par_reads", _LIVE_PY)


# ---- stand-ins (shapes measured on TouchDesigner 2025.33550) --------------------

class _Mode:
    def __init__(self, name):
        self.name = name


class Channel:
    def __init__(self, name, owner):
        self.name, self.owner = name, owner


class Cell:
    def __init__(self, row, col):
        self.row, self.col = row, col


class _SrcOp:
    def __init__(self, path):
        self.path = path


class _Par:
    def __init__(self, name, val, mode="CONSTANT", expr=None, bindExpr=None,
                 exportOP=None, exportSource=None):
        self.name, self._val = name, val
        self.mode = _Mode(mode)
        self.expr, self.bindExpr = expr, bindExpr
        self.exportOP, self.exportSource = exportOP, exportSource

    def eval(self):
        return self._val


class _Node:
    valid = True
    OPType = "noiseTOP"

    def __init__(self, pars):
        self.id, self.name, self.path = 7, "tgt", "/project1/tgt"
        self._pars = pars

    def pars(self, *patterns):
        if not patterns:
            return list(self._pars)
        return [p for p in self._pars if any(fnmatch.fnmatchcase(p.name, pat) for pat in patterns)]


def _node():
    src = _SrcOp("/project1/src")
    return _Node([
        _Par("amp", 0.3, "BIND", bindExpr="op('src').par.value0"),
        _Par("offset", 12.5, "EXPRESSION", expr="absTime.seconds"),
        _Par("rough", 0.3, "EXPORT", exportOP=src,
             exportSource=Channel("/project1/tgt:rough", src)),
        _Par("period", 1.0),
        _Par("rx", 0.0),
        _Par("ry", 0.0),
        _Par("cellpar", 2.0, "EXPORT", exportOP=_SrcOp("/project1/table1"),
             exportSource=Cell(1, 2)),
    ])


@pytest.fixture
def svc(monkeypatch):
    node = _node()
    monkeypatch.setattr(api.td, "op", lambda p: node if p == node.path else None)
    monkeypatch.setattr(api, "_wired_inputs", lambda n: [])
    monkeypatch.setattr(api.td, "OP", type("OP", (), {}), raising=False)
    return api.TouchDesignerApiService()


def test_openapi_lists_the_new_query_parameters():
    schema = json.loads(open(os.path.join(
        _MODULES_DIR, "td_server", "openapi_server", "openapi", "openapi.yaml"),
        encoding="utf-8").read())
    names = [q["name"] for q in schema["paths"]["/api/nodes/detail"]["get"]["parameters"]]
    assert names == ["nodePath", "pattern", "limit", "offset"]


# ---- the component -------------------------------------------------------------

def test_a_password_is_not_shown(monkeypatch):
    """Ticket 197. A custom text parameter can be a password field (``par.password``, read
    live): TouchDesigner shows dots for it, and the answer held its text."""
    secret = _Par("Key", "hunter2")
    secret.password = True
    follows = _Par("Token", "hunter3", "EXPRESSION", expr="op('login')['key', 1]")
    follows.password = True
    plain = _Par("Label", "stage left")
    plain.password = False
    node = _Node([secret, follows, plain, _Par("amp", 0.3)])
    monkeypatch.setattr(api.td, "op", lambda p: node)
    monkeypatch.setattr(api, "_wired_inputs", lambda n: [])
    monkeypatch.setattr(api.td, "OP", type("OP", (), {}), raising=False)
    d = api.TouchDesignerApiService().get_node_detail(node.path)["data"]
    assert d["properties"] == {"Key": "<a password, not shown>", "Token": "<a password, not shown>",
                               "Label": "stage left", "amp": 0.3}
    assert d["_expressions"] == {"Token": {"mode": "expression", "expr": "op('login')['key', 1]"}}


@pytest.mark.parametrize("value", ["<a password, not shown>",
                                   {"mode": "constant", "val": "<a password, not shown>"}])
def test_the_words_shown_for_a_password_are_never_written_as_one(monkeypatch, value):
    """Reading the parameters of a node and sending them back must not lose the password."""
    secret = _Par("Key", "hunter2")
    secret.password, secret.val = True, "hunter2"
    node = _Node([secret])
    node.par = types.SimpleNamespace(Key=secret)
    monkeypatch.setattr(api.td, "op", lambda p: node)
    service = api.TouchDesignerApiService()
    monkeypatch.setattr(service, "_ensure_restore_point_tracked", lambda: None)
    answer = service.update_node(node.path, {"Key": value})
    assert answer["success"] is False and secret.val == "hunter2"
    assert "stands for a password" in answer["failed"][0]["reason"]


def test_a_password_that_reads_back_otherwise_is_not_shown(monkeypatch):
    class Locked(_Par):
        val = property(lambda self: "hunter2", lambda self, value: None)

    secret = Locked("Key", "hunter2")
    secret.password = True
    node = _Node([secret])
    node.par = types.SimpleNamespace(Key=secret)
    monkeypatch.setattr(api.td, "op", lambda p: node)
    monkeypatch.setattr(api, "_run_glsl_receipt", lambda *a: None)
    service = api.TouchDesignerApiService()
    monkeypatch.setattr(service, "_ensure_restore_point_tracked", lambda: None)
    data = service.update_node(node.path, {"Key": "new"})["data"]
    assert data["readBackDiffers"] == {"Key": "<a password, not shown>"}
    assert "hunter2" not in json.dumps(data, default=str)


def test_a_bound_parameter_shows_its_bind_expression(svc):
    d = svc.get_node_detail("/project1/tgt")["data"]
    assert d["_expressions"]["amp"] == {"mode": "bind", "bindExpr": "op('src').par.value0"}


def test_an_exported_parameter_shows_the_operator_and_channel(svc):
    d = svc.get_node_detail("/project1/tgt")["data"]
    assert d["_expressions"]["rough"] == {
        "mode": "export", "exportOP": "/project1/src",
        "exportSource": {"type": "Channel", "name": "/project1/tgt:rough"}}
    assert d["_expressions"]["cellpar"]["exportSource"] == {"type": "Cell", "row": 1, "col": 2}


def test_an_expression_keeps_its_old_shape(svc):
    d = svc.get_node_detail("/project1/tgt")["data"]
    assert d["_expressions"]["offset"] == {"mode": "expression", "expr": "absTime.seconds"}


def test_what_expressions_gives_is_accepted_when_it_is_sent_back(svc, monkeypatch):
    """A session puts a parameter back with the entry it read. The client checks such an
    object before it sends it (ticket 190): none of these may be stopped."""
    class Broken(_Par):
        def eval(self):
            raise ValueError("NoneType has no attribute 'chan1'")

    node = _node()
    node._pars += [Broken("tx", 0, "EXPRESSION", expr="op('gone')['chan1']"),
                   _Par("ty", 1.0, "BIND", expr="an unused expression",
                        bindExpr="op('src').par.value1")]
    monkeypatch.setattr(api.td, "op", lambda p: node)
    entries = svc.get_node_detail(node.path)["data"]["_expressions"]
    assert set(entries) == {"amp", "offset", "rough", "cellpar", "tx", "ty"}
    assert "eval_error" in entries["tx"] and set(entries["ty"]) == {"mode", "expr", "bindExpr"}
    rows = {row.name: row for row in live.LIVE_TOOLS}
    assert rows["update_td_node_parameters"].refuse(
        {"node_path": node.path, "properties": entries}) is None
    assert rows["create_td_node"].refuse(
        {"parent_path": "/project1", "node_type": "noiseTOP", "parameters": entries}) is None


def test_without_arguments_every_parameter_and_every_old_key(svc):
    d = svc.get_node_detail("/project1/tgt")["data"]
    for key in ("id", "name", "path", "opType", "properties"):
        assert key in d
    assert list(d["properties"]) == ["amp", "offset", "rough", "period", "rx", "ry", "cellpar"]
    assert d["parameterCount"] == 7 and d["returnedCount"] == 7
    assert d["truncated"] is False and d["offset"] == 0


def test_a_pattern_narrows_the_answer(svc):
    d = svc.get_node_detail("/project1/tgt", pattern="r*")["data"]
    assert list(d["properties"]) == ["rough", "rx", "ry"]
    assert set(d["_expressions"]) == {"rough"}
    assert d["parameterCount"] == 3 and d["pattern"] == "r*"


def test_several_patterns_by_space_or_comma(svc):
    d = svc.get_node_detail("/project1/tgt", pattern="amp, period rx")["data"]
    assert list(d["properties"]) == ["amp", "period", "rx"]


def test_a_pattern_that_matches_nothing_says_so(svc):
    d = svc.get_node_detail("/project1/tgt", pattern="nosuch*")["data"]
    assert d["properties"] == {} and d["parameterCount"] == 0


def test_limit_and_offset_page_in_whole_entries(svc):
    d = svc.get_node_detail("/project1/tgt", limit=2, offset=2)["data"]
    assert list(d["properties"]) == ["rough", "period"]
    assert set(d["_expressions"]) == {"rough"}
    assert d["parameterCount"] == 7 and d["returnedCount"] == 2
    assert d["offset"] == 2 and d["truncated"] is True and d["nextOffset"] == 4


def test_the_last_page_is_not_truncated(svc):
    d = svc.get_node_detail("/project1/tgt", limit=5, offset=5)["data"]
    assert list(d["properties"]) == ["ry", "cellpar"]
    assert d["truncated"] is False and "nextOffset" not in d


def test_a_parameter_matched_by_two_patterns_is_listed_once(svc, monkeypatch):
    """Ticket 58: if ``pars()`` ever returns a parameter once per pattern it
    matches, the answer still lists it once and counts it once. (Checked live on
    2025.33550, 2026-12-20: ``pars('res*', 'resolution*')`` returns no
    duplicates; this guards the count either way.)"""
    node = api.td.op("/project1/tgt")
    real = node.pars

    def twice(*patterns):
        found = real(*patterns)
        return found + found if patterns else found
    monkeypatch.setattr(node, "pars", twice)
    d = svc.get_node_detail("/project1/tgt", pattern="r* rx")["data"]
    assert list(d["properties"]) == ["rough", "rx", "ry"]
    assert d["parameterCount"] == 3 and d["returnedCount"] == 3


def _load_handlers(monkeypatch, seen):
    if _MODULES_DIR not in sys.path:
        sys.path.append(_MODULES_DIR)
    import mcp  # noqa: F401 - the real package; only its .services children are stubbed

    class _Svc:
        def get_node_detail(self, path, **kw):
            seen.update(path=path, **kw)
            return {"success": True}

    for name, attrs in (("mcp.services", {}),
                        ("mcp.services.api_service", {"api_service": _Svc()})):
        m = types.ModuleType(name)
        for k, v in attrs.items():
            setattr(m, k, v)
        monkeypatch.setitem(sys.modules, name, m)
    neighbours_of_the_handlers()
    spec = importlib.util.spec_from_file_location("td_handlers_par_reads", _HANDLERS_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_handler_passes_pattern_and_coerces_paging(monkeypatch):
    seen = {}
    handlers = _load_handlers(monkeypatch, seen)
    handlers.get_node_detail(nodePath="/p/n", pattern="t*", limit="50", offset="10")
    assert seen == {"path": "/p/n", "pattern": "t*", "limit": 50, "offset": 10}
    seen.clear()
    handlers.get_node_detail(nodePath="/p/n", limit="-3", offset="x")
    assert seen == {"path": "/p/n", "pattern": None, "limit": None, "offset": 0}


# ---- the client ---------------------------------------------------------------

class _Client:
    def __init__(self, data, sent):
        self.data, self.sent = data, sent

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def get(self, endpoint, params=None):
        self.sent.append(params)
        return httpx.Response(200, json={"success": True, "data": self.data})


def _read(monkeypatch, args, data):
    sent = []
    monkeypatch.setattr(live, "TDClient", lambda **kw: _Client(data, sent))
    out = asyncio.run(live.get_td_node_parameters({"node_path": "/project1/tgt", **args}))
    return out, sent


def _new_answer(svc, **kw):
    return svc.get_node_detail("/project1/tgt", **kw)["data"]


def test_client_sends_the_filter_and_paging(monkeypatch, svc):
    out, sent = _read(monkeypatch, {"pattern": "r*", "limit": 2, "offset": 1},
                      _new_answer(svc, pattern="r*", limit=2, offset=1))
    assert sent == [{"nodePath": "/project1/tgt", "pattern": "r*", "limit": 2, "offset": 1}]
    body = json.loads(out[0].text)  # the first block stays plain JSON
    assert list(body["properties"]) == ["rx", "ry"]


def test_client_without_arguments_sends_only_the_path(monkeypatch, svc):
    out, sent = _read(monkeypatch, {}, _new_answer(svc))
    assert sent == [{"nodePath": "/project1/tgt"}]
    assert len(out) == 1  # nothing to add: everything shown


def test_client_says_how_to_get_the_next_page(monkeypatch, svc):
    out, _ = _read(monkeypatch, {"limit": 2}, _new_answer(svc, limit=2))
    note = out[-1].text
    assert "2 of 7" in note and "offset=2" in note


def test_client_cuts_a_large_answer_in_whole_entries(monkeypatch):
    props = {f"par{i:03d}": "x" * 200 for i in range(300)}
    data = {"id": 1, "name": "big", "path": "/project1/big", "opType": "glslTOP",
            "properties": props, "parameterCount": 300, "returnedCount": 300,
            "offset": 0, "truncated": False}
    monkeypatch.setattr(live, "ANSWER_MAX_BYTES", 24 * 1024)
    out, _ = _read(monkeypatch, {}, data)
    body = json.loads(out[0].text)  # still valid JSON: no entry was cut in half
    kept = body["properties"]
    assert 0 < len(kept) < 300
    assert all(v == "x" * 200 for v in kept.values())
    assert list(kept) == [f"par{i:03d}" for i in range(len(kept))]
    assert body["truncated"] is True and body["returnedCount"] == len(kept)
    assert sum(len(b.text.encode()) for b in out) <= 24 * 1024
    note = out[-1].text
    assert f"{len(kept)} of 300" in note and f"offset={len(kept)}" in note and "pattern" in note


def test_client_shortens_one_huge_value_and_says_so(monkeypatch):
    data = {"id": 1, "name": "t", "path": "/project1/t", "opType": "textDAT",
            "properties": {"text": "y" * 100_000, "file": "a.txt"},
            "parameterCount": 2, "returnedCount": 2, "offset": 0, "truncated": False}
    out, _ = _read(monkeypatch, {}, data)
    body = json.loads(out[0].text)
    assert body["properties"]["file"] == "a.txt"
    assert len(body["properties"]["text"]) < 3000 and "100000 characters" in body["properties"]["text"]


def test_client_with_an_older_component_filters_pages_and_says_what_is_missing(monkeypatch):
    old = {"id": 1, "name": "tgt", "path": "/project1/tgt", "opType": "noiseTOP",
           "properties": {"amp": 0.3, "rough": 0.3, "rx": 0.0, "ry": 0.0, "period": 1.0},
           "_expressions": {"amp": {"mode": "bind"}, "rough": {"mode": "export"}}}
    out, _ = _read(monkeypatch, {"pattern": "r*", "limit": 2}, old)
    body = json.loads(out[0].text)
    assert list(body["properties"]) == ["rough", "rx"]
    assert body["_expressions"] == {"rough": {"mode": "export"}}
    note = out[-1].text
    assert "older" in note and "bind" in note and "export" in note
    assert "2 of 3" in note and "offset=2" in note


def test_client_schema_offers_pattern_limit_offset():
    tool = next(t for t in live.TD_LIVE_TOOLS if t.name == "get_td_node_parameters")
    props = tool.inputSchema["properties"]
    assert props["pattern"]["type"] == "string"
    assert props["limit"]["type"] == "integer" and props["offset"]["type"] == "integer"
    assert tool.inputSchema["required"] == ["node_path"]
    assert "bind" in tool.description and "export" in tool.description
