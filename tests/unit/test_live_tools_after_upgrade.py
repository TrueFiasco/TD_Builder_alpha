"""The live tools after the TouchDesigner 2025.33070 upgrade (MCP API 1.7.0).

* Failed Python callbacks: errors()/warnings() stay empty; the traceback is only
  in scriptErrors() of the callbacks DAT, once as "Error:" and once as
  "Warning:". The error tools report each once, with the DAT and the operator it
  is docked to; asked for the Script CHOP itself, its docked DAT is read.
* get_error_summary leaves TouchDesigner's own interface out and counts it.
* get_td_info: the timeline; ``project.modified`` as a bool, a list or missing.
* get_td_nodes: each node's wired inputs, short.
* Engine COMP Info CHOP channels as 2025.33070 names them.
* get_glsl_status: the compile verdict apart from the op's other errors.

Seams: the webserver modules with stand-ins for ``td``; the live server's own
``tools/call`` handler with a fake HTTP client (as test_webserver_tells_more.py).
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
import re
import sys
import types
from unittest import mock

import httpx
import pytest
from mcp import types as mcp_types

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES_DIR = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_SERVICES = os.path.join(_MODULES_DIR, "mcp", "services")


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


def _td_errors():
    return _load(os.path.join(_MODULES_DIR, "utils", "td_errors.py"), "td_errors_after_upgrade")


# =============================================================================
# Failed Python callbacks
# =============================================================================

# scriptErrors(recurse=True) exactly as TouchDesigner 2025.33070 gave it: the path
# on its own line, and the same traceback a second time as "Warning:".
BAD_CALLBACK = (
    "  Error: Traceback (most recent call last):\n"
    '  File "/project1/t/bad_script_callbacks", line 3, in onCook\n'
    "AttributeError: 'NoneType' object has no attribute 'par'\n"
    " (/project1/t/bad_script_callbacks)\n"
    "Warning: Traceback (most recent call last):\n"
    '  File "/project1/t/bad_script_callbacks", line 3, in onCook\n'
    "AttributeError: 'NoneType' object has no attribute 'par'\n"
    " (/project1/t/bad_script_callbacks)\n"
)
FREE_EXECUTE = (
    "  Error: Traceback (most recent call last):\n"
    '  File "/project1/execute1", line 9, in onFrameStart\n'
    "NameError: name 'gone' is not defined\n"
    " (/project1/execute1)\n"
    "Warning: Traceback (most recent call last):\n"
    '  File "/project1/execute1", line 9, in onFrameStart\n'
    "NameError: name 'gone' is not defined\n"
    " (/project1/execute1)\n"
)
INTERFACE_CALLBACK = (
    "  Error: Traceback (most recent call last):\n"
    "ValueError: panel\n"
    " (/ui/dialogs/x/callbacks)\n"
)
EXCEPTION_LINE = "AttributeError: 'NoneType' object has no attribute 'par'"


class _Op:
    valid = True

    def __init__(self, path, optype, script_errors="", dock=None, docked=()):
        self.path, self.name, self.OPType = path, path.rsplit("/", 1)[-1], optype
        self.id = abs(hash(path)) % 10000
        self._script = script_errors
        self.dock, self.docked = dock, list(docked)

    def errors(self, recurse=True):
        return ""

    def warnings(self, recurse=True):
        return ""

    def scriptErrors(self, recurse=False):
        return self._script

    def findChildren(self, **kw):
        return []


class _ErrorDat(_Op):
    """An Error DAT: header row, then source / message / absframe / frame / severity / type."""

    def __init__(self, path, rows):
        super().__init__(path, "errorDAT")
        self.rows = [["source", "message", "absframe", "frame", "severity", "type"]] + rows
        self.numRows = len(self.rows)

    def __getitem__(self, key):
        row, col = key
        names = self.rows[0]
        return self.rows[row][names.index(col) if isinstance(col, str) else col]


def _callback_network():
    chop = _Op("/project1/t/bad_script", "scriptCHOP")
    dat = _Op("/project1/t/bad_script_callbacks", "textDAT", BAD_CALLBACK, dock=chop)
    chop.docked = [dat]
    execute = _Op("/project1/execute1", "executeDAT", FREE_EXECUTE)
    ui = _Op("/ui/dialogs/x/callbacks", "textDAT", INTERFACE_CALLBACK)
    return {o.path: o for o in (chop, dat, execute, ui)}


class _Root(_Op):
    def __init__(self, ops, error_dats=()):
        super().__init__("/", "rootCOMP", BAD_CALLBACK + FREE_EXECUTE + INTERFACE_CALLBACK)
        self.ops, self.error_dats = ops, list(error_dats)

    def findChildren(self, type=None, **kw):
        return list(self.error_dats) if type == "DAT" else []


def _td_stub(root):
    td_stub = types.ModuleType("td")
    td_stub.root, td_stub.COMP, td_stub.DAT = root, "COMP", "DAT"
    td_stub.op = lambda path: root if path in ("/", None) else root.ops.get(path)
    return td_stub


def _monitor(monkeypatch, root):
    return _load(os.path.join(_SERVICES, "error_monitor.py"), "error_monitor_after_upgrade",
                 monkeypatch, _td_stub(root)).ErrorMonitorService()


def test_script_errors_text_gives_each_traceback_once():
    found = _td_errors().split_script_errors(BAD_CALLBACK)
    assert len(found) == 1
    message, path = found[0]
    assert path == "/project1/t/bad_script_callbacks"
    assert message.startswith("Traceback (most recent call last):")
    assert 'File "/project1/t/bad_script_callbacks", line 3, in onCook' in message
    assert message.endswith(EXCEPTION_LINE)
    assert "Warning" not in message and "Error: Traceback" not in message


def test_cook_errors_list_each_failed_callback_once_with_its_dock(monkeypatch):
    svc = _monitor(monkeypatch, _Root(_callback_network()))
    d = svc.get_cook_errors(include_interface=False)["data"]
    scripts = [e for e in d["errors"] if e["kind"] == "script_error"]
    assert [e["source"] for e in scripts] == ["/project1/t/bad_script_callbacks",
                                              "/project1/execute1"]
    first = scripts[0]
    assert first["docked_to"] == "/project1/t/bad_script" and first["severity"] == "error"
    assert "callback of /project1/t/bad_script" in first["message"]
    assert "Traceback" in first["message"] and EXCEPTION_LINE in first["message"]
    assert first["message"].count(EXCEPTION_LINE) == 1
    assert scripts[1]["docked_to"] is None
    assert d["interface_left_out"] == 1


def test_an_error_dat_row_saying_the_same_is_not_a_second_copy(monkeypatch):
    ops = _callback_network()
    row = ["/project1/t/bad_script_callbacks", EXCEPTION_LINE, "100", "100", "2", "textDAT"]
    other = ["/project1/noise1", "Not enough sources", "100", "100", "2", "noiseTOP"]
    svc = _monitor(monkeypatch, _Root(ops, [_ErrorDat("/project1/errors1", [row, other])]))
    d = svc.get_cook_errors(include_interface=False)["data"]
    about_callback = [e for e in d["errors"] if EXCEPTION_LINE in e["message"]]
    assert len(about_callback) == 1 and about_callback[0]["kind"] == "script_error"
    assert any(e["source"] == "/project1/noise1" for e in d["errors"])


def test_python_exceptions_put_failed_callbacks_first(monkeypatch):
    svc = _monitor(monkeypatch, _Root(_callback_network()))
    d = svc.get_python_exceptions(include_interface=False)["data"]
    assert [e["kind"] for e in d["exceptions"]] == ["script_error", "script_error"]
    assert d["interface_left_out"] == 1


def test_error_summary_leaves_the_interface_out_and_counts_it(monkeypatch):
    svc = _monitor(monkeypatch, _Root(_callback_network()))
    d = svc.get_error_summary(include_interface=False)["data"]
    assert d["summary"]["error"]["count"] == 2 and d["total_count"] == 2
    assert d["interface_left_out"] == 1
    everything = svc.get_error_summary()["data"]
    assert everything["total_count"] == 3 and everything["interface_left_out"] == 0


@pytest.fixture(scope="module")
def api():
    return _load(os.path.join(_SERVICES, "api_service.py"), "api_service_after_upgrade")


@pytest.fixture
def service(api):
    return api.TouchDesignerApiService()


def test_node_errors_of_the_script_chop_read_its_callbacks_dat(api, service, monkeypatch):
    ops = _callback_network()
    monkeypatch.setattr(api.td, "op", ops.get)
    for asked in ("/project1/t/bad_script", "/project1/t/bad_script_callbacks"):
        d = service.get_node_errors(asked, recurse=False)["data"]
        assert d["errorCount"] == 1, asked
        err = d["errors"][0]
        assert err["isCallbackError"] and err["nodePath"] == "/project1/t/bad_script_callbacks"
        assert err["dockedTo"] == "/project1/t/bad_script"
        assert EXCEPTION_LINE in err["message"] and "Traceback" in err["message"]


def test_node_errors_of_a_quiet_node_stay_empty(api, service, monkeypatch):
    quiet = _Op("/project1/noise1", "noiseTOP")
    monkeypatch.setattr(api.td, "op", lambda p: quiet)
    assert service.get_node_errors(quiet.path)["data"]["errorCount"] == 0


# =============================================================================
# Engine COMP channels as 2025.33070 names them
# =============================================================================

class _Chan:
    def __init__(self, v):
        self.v = v

    def eval(self):
        return self.v


class _InfoChop:
    OPType = "infoCHOP"

    def __init__(self, **channels):
        self.channels = channels

    def chan(self, name):
        return _Chan(self.channels[name]) if name in self.channels else None


def test_engine_info_chop_without_initialize_fail_is_read():
    names = ("engine_launching", "engine_running", "engine_none", "engine_error",
             "component_loading", "component_loaded", "component_unloading",
             "component_none", "component_error", "crash_reload_count")
    channels = dict.fromkeys(names, 0)
    channels["engine_error"] = 1
    engine = types.SimpleNamespace(path="/p/engine1", docked=[_InfoChop(**channels)])
    assert _td_errors().engine_status(engine) == {
        "path": "/p/engine1", "status_read": True, "raised": ["engine_error"]}


# =============================================================================
# get_td_info: project.modified and the timeline
# =============================================================================

@pytest.mark.parametrize("value, expected", [
    (True, True), (False, False),
    (["/", "/local", "/project1"], True), ([], False),
])
def test_modified_bool_or_list(api, service, monkeypatch, value, expected):
    monkeypatch.setattr(api.td, "project", types.SimpleNamespace(name="a.toe", modified=value))
    assert service.get_td_info()["data"]["project"]["modified"] is expected


def test_modified_missing_is_unknown(api, service, monkeypatch):
    monkeypatch.setattr(api.td, "project", types.SimpleNamespace(name="a.toe"))
    assert service.get_td_info()["data"]["project"]["modified"] is None


def test_td_info_has_the_timeline(api, service, monkeypatch):
    monkeypatch.setattr(api.td, "project", types.SimpleNamespace(name="a.toe", cookRate=60.0))
    monkeypatch.setattr(api.td, "root", types.SimpleNamespace(
        time=types.SimpleNamespace(frame=1234.0, rate=60.0, play=False)))
    assert service.get_td_info()["data"]["timeline"] == {
        "frame": 1234.0, "rate": 60.0, "playing": False, "cookRate": 60.0}


def test_td_info_timeline_without_a_time_comp(api, service, monkeypatch):
    monkeypatch.setattr(api.td, "project", types.SimpleNamespace(name="a.toe"))
    monkeypatch.setattr(api.td, "root", types.SimpleNamespace())
    assert service.get_td_info()["data"]["timeline"] == {
        "frame": None, "rate": None, "playing": None, "cookRate": None}


# =============================================================================
# get_td_nodes: wired inputs
# =============================================================================

class _Conn:
    def __init__(self, owner, index):
        self.owner, self.index, self.connections = owner, index, []


class _Node:
    valid = True

    def __init__(self, path, optype, parent, n_in=2, n_out=2):
        self.path, self.name, self.OPType = path, path.rsplit("/", 1)[-1], optype
        self.id = len(parent.children) if parent is not None else 0
        self._parent = parent
        self.inputConnectors = [_Conn(self, i) for i in range(n_in)]
        self.outputConnectors = [_Conn(self, i) for i in range(n_out)]
        self.children = []
        if parent is not None:
            parent.children.append(self)

    def parent(self):
        return self._parent

    def findChildren(self, depth=1, **kw):
        return list(self.children)


def _wire(src, out_index, dst, in_index):
    a, b = src.outputConnectors[out_index], dst.inputConnectors[in_index]
    a.connections.append(b)
    b.connections.append(a)


def test_nodes_carry_their_wired_inputs(api, service, monkeypatch):
    project = _Node("/project1", "containerCOMP", None)
    ramp = _Node("/project1/ramp1", "rampTOP", project)
    noise = _Node("/project1/noise1", "noiseTOP", project)
    comp = _Node("/project1/comp1", "compositeTOP", project)
    _wire(ramp, 0, comp, 0)
    _wire(noise, 1, comp, 1)
    monkeypatch.setattr(api.td, "op", lambda p: project)
    nodes = {n["name"]: n for n in service.get_nodes("/project1")["data"]["nodes"]}
    assert "inputs" not in nodes["ramp1"]
    assert nodes["comp1"]["inputs"] == [{"from": "/project1/ramp1", "input": 0},
                                        {"from": "/project1/noise1", "input": 1, "output": 1}]


# =============================================================================
# The client, through the live server's tools/call handler
# =============================================================================

class _FakeClient:
    def __init__(self, data, sent):
        self.data, self.sent = data, sent

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def get(self, endpoint, params=None):
        self.sent.append((endpoint, {"params": params}))
        return httpx.Response(200, json=self.data)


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


def test_cook_errors_show_the_whole_traceback_and_the_dock(live, monkeypatch):
    svc = _monitor(monkeypatch, _Root(_callback_network()))
    is_error, text, _ = live("get_cook_errors", {}, svc.get_cook_errors(include_interface=False))
    assert not is_error
    assert "**/project1/t/bad_script_callbacks**" in text
    assert "Python callback failed (callback of /project1/t/bad_script)" in text
    assert "in onCook" in text and text.count(EXCEPTION_LINE) == 1
    assert "1 more from TouchDesigner's own interface" in text


def test_error_summary_asks_for_the_project_and_says_what_it_left_out(live, monkeypatch):
    svc = _monitor(monkeypatch, _Root(_callback_network()))
    is_error, text, sent = live("get_error_summary", {},
                                svc.get_error_summary(include_interface=False))
    assert not is_error and sent[0][1]["params"]["include_interface"] == "false"
    assert "(2 total)" in text and "1 more from TouchDesigner's own interface" in text
    old = {"success": True, "data": {"summary": {"error": {"count": 94, "latest": None}},
                                     "total_count": 94}}
    is_error, text, _ = live("get_error_summary", {}, old)
    assert not is_error and "(94 total)" in text and "left out" not in text


def test_python_exceptions_render_callbacks(live, monkeypatch):
    svc = _monitor(monkeypatch, _Root(_callback_network()))
    _, text, sent = live("get_python_exceptions", {},
                         svc.get_python_exceptions(include_interface=False))
    assert sent[0][1]["params"]["include_interface"] == "false"
    assert "textDAT in `/project1/t/bad_script_callbacks`" in text
    assert "NameError" in text and "1 more from TouchDesigner's own interface" in text


def _info(**extra):
    data = {"server": "TouchDesigner 099.2025.33070", "version": "099.2025.33070",
            "mcpApiVersion": "1.7.0", "project": {"name": "a.toe", "folder": "D:/w",
                                                  "modified": ["/", "/project1"]}}
    data.update(extra)
    return {"success": True, "data": data}


def test_td_info_renders_the_timeline_and_a_list_modified(live):
    _, text, _ = live("get_td_info", {}, _info(timeline={
        "frame": 1234.0, "rate": 60.0, "playing": True, "cookRate": 60.0}))
    assert "| Timeline | frame 1234, 60 fps, playing |" in text
    assert "| Cook rate | 60 |" in text and "| Unsaved changes | yes |" in text


def test_td_info_without_a_timeline_leaves_it_out(live):
    _, text, _ = live("get_td_info", {}, _info())
    assert "Timeline" not in text and "Cook rate" not in text


def _listing(n=200, wired=True):
    """``n`` nodes as /api/nodes sends them: a chain, every node fed by the one
    before it, every fourth one with a second input from another output."""
    nodes = []
    for i in range(n):
        node = {"id": i, "name": f"level{i}", "path": f"/project1/level{i}",
                "opType": "levelTOP", "properties": {}}
        if wired and i:
            node["inputs"] = [{"from": f"/project1/level{i - 1}", "input": 0}]
            if i % 4 == 0:
                node["inputs"].append({"from": f"/project1/level{i - 2}", "input": 1, "output": 1})
        nodes.append(node)
    return {"success": True, "data": {"nodes": nodes, "totalCount": n,
                                      "returnedCount": n, "truncated": False}}


def test_nodes_render_inputs_short(live):
    data = {"success": True, "data": {"nodes": [
        {"name": "comp1", "path": "/project1/comp1", "opType": "compositeTOP",
         "inputs": [{"from": "/project1/ramp1", "input": 0},
                    {"from": "/project1/noise1", "input": 1, "output": 1},
                    {"from": "/elsewhere/feed", "input": 2}]},
        {"name": "ramp1", "path": "/project1/ramp1", "opType": "rampTOP"},
    ], "totalCount": 2, "returnedCount": 2}}
    _, text, _ = live("get_td_nodes", {"parent_path": "/project1"}, data)
    assert ("- `comp1` (compositeTOP) - /project1/comp1\n  in: 0←ramp1, "
            "1←noise1(out 1), 2←/elsewhere/feed\n") in text
    assert "- `ramp1` (rampTOP) - /project1/ramp1\n" in text
    # The node line still ends with the path, as the eval scorer reads it.
    node_line = re.compile(r"^- `[^`]*` \([^)]*\) - (\S+)$", re.MULTILINE)
    assert node_line.findall(text) == ["/project1/comp1", "/project1/ramp1"]


def test_nodes_answer_size_before_and_after(live, capsys):
    """Recorded for the change note: a 200-node listing without and with wiring."""
    _, before, _ = live("get_td_nodes", {"parent_path": "/project1"}, _listing(wired=False))
    _, after, _ = live("get_td_nodes", {"parent_path": "/project1"}, _listing())
    a, b = len(before.encode("utf-8")), len(after.encode("utf-8"))
    with capsys.disabled():
        print(f"\nget_td_nodes bytes, 200 nodes: without wiring {a}, with wiring {b}")
    assert b < a * 2


def test_glsl_compiled_but_op_errors_is_not_a_compile_failure(live):
    d = {"node_path": "/g", "op_type": "glslTOP", "is_glsl": True, "ok": False,
         "compile_failed": False, "errors": ["Not enough sources"], "warnings": [],
         "compiler_errors": [], "shader_sources": []}
    _, text, _ = live("get_glsl_status", {"node_path": "/g"}, {"success": True, "data": d})
    assert "compiled, but the op has errors" in text and "COMPILE FAILED" not in text


def test_glsl_failure_names_what_to_edit_in_both_forms(live):
    status = {"node_path": "/g", "op_type": "glslTOP", "is_glsl": True, "ok": False,
              "compile_failed": True, "errors": [], "warnings": [],
              "compiler_errors": ["ERROR: 0:3: syntax error"],
              "shader_sources": [{"dat": "/g_pixel", "file": "shaders/a.glsl"}]}
    _, one, _ = live("get_glsl_status", {"node_path": "/g"}, {"success": True, "data": status})
    many = {"file_path": "shaders/a.glsl", "matched_dats": ["/g_pixel"], "checked_ops": ["/g"],
            "ok": False, "compile_failed": True, "statuses": [status]}
    _, by_file, _ = live("get_glsl_status", {"file_path": "shaders/a.glsl"},
                         {"success": True, "data": many})
    for text in (one, by_file):
        assert "❌ GLSL COMPILE FAILED: `/g` (glslTOP)" in text
        assert "ERROR: 0:3: syntax error" in text and "source: /g_pixel ← shaders/a.glsl" in text
