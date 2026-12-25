"""The webserver component and its client tell the caller more.

* Network layout: each wire carries the output it leaves from, and a wire that
  crosses a COMP boundary is flagged instead of dropped.
* get_td_info: which project file is open, its save number, unsaved changes;
  never to a caller without the token. get_server_info on the live server
  points at get_td_info.
* Parameter writes are read back; a value TouchDesigner holds differently is
  named. When nothing could be set, each reason is kept. create_node reports
  parameters it could not set instead of only logging them.
* get_cook_errors answers for the project by default, counts what it left out
  from TouchDesigner's own interface, and keeps the lines of one error together.
* Engine COMPs: the error channels of the docked Info CHOP are read, and the
  answer says that errors inside the loaded component are not visible.
* ``success: true`` with no data says so instead of a bare failure.

Both directions of a mismatch are covered: a newer client with an older
component (old answer shapes) and an older client with the newer component
(new answers keep every old key and the old defaults).

Seams: the webserver services with stand-ins for ``td``; the live server's own
``tools/call`` handler with a fake HTTP client.
"""
from __future__ import annotations

import asyncio
import os
import types

import httpx
import pytest
from live_fakes import load_webserver_module as _load
from mcp import types as mcp_types

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES_DIR = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_SERVICES = os.path.join(_MODULES_DIR, "mcp", "services")


# =============================================================================
# Stand-ins for TouchDesigner operators and connectors
# =============================================================================

class _Conn:
    def __init__(self, owner, index, is_input):
        self.owner, self.index = owner, index
        self.isInput, self.isOutput = is_input, not is_input
        self.connections = []
        self.inOP = self.outOP = None


def _wire(src, out_index, dst, in_index):
    a, b = src.outputConnectors[out_index], dst.inputConnectors[in_index]
    a.connections.append(b)
    b.connections.append(a)


class _Op:
    valid = True
    family = "TOP"

    def __init__(self, path, optype="nullTOP", n_in=1, n_out=1, parent=None):
        self.path = path
        self.name = path.rsplit("/", 1)[-1]
        self.OPType = optype
        self.nodeX = self.nodeY = 0
        self._parent = parent
        self.inputConnectors = [_Conn(self, i, True) for i in range(n_in)]
        self.outputConnectors = [_Conn(self, i, False) for i in range(n_out)]
        self.children = []
        if parent is not None:
            parent.children.append(self)

    def parent(self):
        return self._parent

    def findChildren(self, maxDepth=1, **kw):
        out = []
        for c in self.children:
            out.append(c)
            if maxDepth > 1:
                out.extend(c.findChildren(maxDepth=maxDepth - 1))
        return out


def _layout_network():
    """/project1 holds a multi-output source, a Base COMP fed from outside, and the
    Base's own In/Out operators; /project1 itself has an input and an output wired
    to its siblings at /."""
    root = _Op("/", "rootCOMP", 0, 0)
    outside = _Op("/feed", "noiseTOP", 0, 1, parent=root)
    project = _Op("/project1", "containerCOMP", 1, 1, parent=root)
    sink = _Op("/out_sink", "nullTOP", 1, 0, parent=root)
    in1 = _Op("/project1/in1", "inTOP", 1, 1, parent=project)
    split = _Op("/project1/split", "rgbkeyTOP", 1, 2, parent=project)   # two outputs
    comp = _Op("/project1/base1", "baseCOMP", 1, 1, parent=project)
    inner = _Op("/project1/base1/level1", "levelTOP", 1, 1, parent=comp)
    out1 = _Op("/project1/out1", "outTOP", 1, 1, parent=project)
    _wire(outside, 0, project, 0)
    project.inputConnectors[0].inOP = in1
    project.outputConnectors[0].outOP = out1
    _wire(project, 0, sink, 0)
    _wire(in1, 0, split, 0)
    _wire(split, 1, comp, 0)          # second output into the COMP
    _wire(split, 0, out1, 0)
    # A wire whose ends have different parents (as a nested In op may report it).
    _wire(split, 1, inner, 0)
    return {o.path: o for o in (root, outside, project, sink, in1, split, comp, inner, out1)}


@pytest.fixture
def capture(monkeypatch):
    ops = _layout_network()
    td_stub = types.ModuleType("td")
    td_stub.op = ops.get
    mod = _load(os.path.join(_SERVICES, "capture_service.py"), "capture_tells_more",
                monkeypatch, td_stub)
    return mod.CaptureService()


def test_layout_names_the_output_index(capture):
    conns = capture.capture_network_layout("/project1")["data"]["connections"]
    into_comp = [c for c in conns if c["to_path"] == "/project1/base1"]
    assert into_comp == [{"from_path": "/project1/split", "from_output": 1,
                          "to_path": "/project1/base1", "to_input": 0}]


def test_layout_keeps_and_flags_wires_across_a_comp(capture):
    data = capture.capture_network_layout("/project1")["data"]
    conns = data["connections"]
    into = [c for c in conns if c.get("cross_comp") == "into"]
    out_of = [c for c in conns if c.get("cross_comp") == "out_of"]
    assert into == [{"from_path": "/feed", "from_output": 0, "to_path": "/project1",
                     "to_input": 0, "cross_comp": "into", "via": "/project1/in1"}]
    assert out_of == [{"from_path": "/project1", "from_output": 0, "to_path": "/out_sink",
                       "to_input": 0, "cross_comp": "out_of", "via": "/project1/out1"}]
    assert data["connection_count"] == len(conns)


def test_layout_depth_two_keeps_wires_inside_a_nested_comp(capture):
    conns = capture.capture_network_layout("/project1", depth=2)["data"]["connections"]
    nested = [c for c in conns if c["to_path"] == "/project1/base1/level1"]
    assert nested and nested[0]["cross_comp"] is True


def test_layout_answer_keeps_every_key_an_older_client_reads(capture):
    for conn in capture.capture_network_layout("/project1", depth=2)["data"]["connections"]:
        assert isinstance(conn["from_path"], str) and isinstance(conn["to_path"], str)
        assert isinstance(conn["to_input"], int)


# =============================================================================
# Error text and Engine COMP helpers
# =============================================================================

def _td_errors():
    return _load(os.path.join(_MODULES_DIR, "utils", "td_errors.py"), "td_errors_tells_more")


def test_lines_of_one_error_stay_together():
    text = (
        "Traceback (most recent call last):\n"
        "NameError: name 'gone' is not defined\n"
        "Context:(Parameter: Opacity) (/project1/level1)\n"
        "Not enough sources specified. (/project1/comp1)\n"
    )
    assert _td_errors().split_messages(text) == [
        ("Traceback (most recent call last):\nNameError: name 'gone' is not defined\n"
         "Context:(Parameter: Opacity)", "/project1/level1"),
        ("Not enough sources specified.", "/project1/comp1"),
    ]


def test_lines_with_no_path_after_the_last_error_stay_one_each():
    assert _td_errors().split_messages("first\nsecond") == [("first", None), ("second", None)]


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


class _Engine:
    OPType = "engineCOMP"
    valid = True

    def __init__(self, path, docked=()):
        self.path, self.name, self.docked = path, path.rsplit("/", 1)[-1], list(docked)

    def errors(self, recurse=True):
        return ""

    def warnings(self, recurse=True):
        return ""

    def findChildren(self, **kw):
        return []


def test_engine_status_reads_the_docked_info_chop():
    te = _td_errors()
    broken = _Engine("/p/engine1", [_InfoChop(initialize_fail=0, engine_error=0, component_error=1)])
    assert te.engine_status(broken) == {"path": "/p/engine1", "status_read": True,
                                        "raised": ["component_error"]}
    assert te.engine_status(_Engine("/p/engine2")) == {"path": "/p/engine2",
                                                       "status_read": False, "raised": []}


# =============================================================================
# get_cook_errors / get_error_summary (error_monitor)
# =============================================================================

PROJECT_ERRORS = (
    "Traceback (most recent call last):\n"
    "NameError: name 'gone' is not defined\n"
    "Context:(Parameter: Opacity) (/project1/level1)\n"
    "Not enough sources specified. (/project1/comp1)\n"
    "File not found: missing.jpg (/project1/moviefilein1)\n"
)
INTERFACE_ERRORS = "".join(
    f"Invalid OP reference: dialog element {i} has no source panel. (/ui/dialogs/panel{i}/lister)\n"
    if i % 2 else
    f"Script error in panel callbacks, line {i}. (/sys/quiet/helper{i})\n"
    for i in range(90)
)


class _Root:
    path = "/"
    valid = True
    OPType = "rootCOMP"

    def __init__(self, errors="", warnings="", comps=()):
        self._errors, self._warnings, self._comps = errors, warnings, list(comps)

    def errors(self, recurse=True):
        return self._errors

    def warnings(self, recurse=True):
        return self._warnings

    def findChildren(self, type=None, **kw):
        return list(self._comps) if type == "COMP" else []


def _monitor(monkeypatch, root):
    td_stub = types.ModuleType("td")
    td_stub.root = root
    td_stub.COMP = "COMP"
    td_stub.op = lambda path: root if path in ("/", None) else None
    return _load(os.path.join(_SERVICES, "error_monitor.py"), "error_monitor_tells_more",
                 monkeypatch, td_stub).ErrorMonitorService()


def test_cook_errors_for_the_project_count_what_was_left_out(monkeypatch):
    svc = _monitor(monkeypatch, _Root(errors=INTERFACE_ERRORS + PROJECT_ERRORS))
    d = svc.get_cook_errors(include_interface=False)["data"]
    assert [e["source"] for e in d["errors"]] == [
        "/project1/level1", "/project1/comp1", "/project1/moviefilein1"]
    assert d["interface_left_out"] == 90
    assert d["errors"][0]["message"].endswith("Context:(Parameter: Opacity)")
    assert "NameError" in d["errors"][0]["message"]


def test_cook_errors_default_keeps_every_entry_for_an_older_client(monkeypatch):
    svc = _monitor(monkeypatch, _Root(errors=INTERFACE_ERRORS + PROJECT_ERRORS))
    d = svc.get_cook_errors()["data"]
    assert d["total_count"] == 93 and d["interface_left_out"] == 0
    assert {"errors", "total_count", "notes"} <= set(d)


def test_engine_with_a_raised_channel_is_an_error_and_the_blind_spot_is_said(monkeypatch):
    engines = [
        _Engine("/project1/engine1", [_InfoChop(component_error=1, engine_error=0)]),
        _Engine("/project1/engine2"),
    ]
    svc = _monitor(monkeypatch, _Root(comps=engines))
    d = svc.get_error_summary()["data"]
    assert d["summary"]["error"]["count"] == 1
    assert d["notes"]["engine_comps"] == ["/project1/engine1", "/project1/engine2"]
    assert "not visible" in d["notes"]["engine_note"]
    assert d["notes"]["engine_status_unread"] == ["/project1/engine2"]


# =============================================================================
# api_service: get_td_info, parameter writes, get_node_errors
# =============================================================================

@pytest.fixture(scope="module")
def api():
    return _load(os.path.join(_SERVICES, "api_service.py"), "api_service_tells_more")


@pytest.fixture
def service(api):
    return api.TouchDesignerApiService()


def test_td_info_says_which_project_is_open(api, service, monkeypatch):
    monkeypatch.setattr(api.td, "project", types.SimpleNamespace(
        name="show.12.toe", folder="D:/work/show", saveVersion="2025",
        saveBuild="33070", saveTime="2026-12-16 10:00", modified=True))
    project = service.get_td_info()["data"]["project"]
    assert project["name"] == "show.12.toe" and project["saveNumber"] == 12
    assert project["modified"] is True and project["saveBuild"] == "33070"
    assert project["api_dirty_since_snapshot"] is False


def test_td_info_project_without_a_modified_flag_says_unknown(api, service, monkeypatch):
    monkeypatch.setattr(api.td, "project", types.SimpleNamespace(name="show.toe", folder="D:/w"))
    project = service.get_td_info()["data"]["project"]
    assert project["modified"] is None and project["saveNumber"] is None


# The public route's withholding is tested end to end, through the real
# controller, in test_webserver_standalone_boot.py.


class _MenuPar:
    """A menu parameter: a label is stored as its token."""

    def __init__(self, tokens):
        self._tokens = tokens
        self._val = tokens[0]

    @property
    def val(self):
        return self._val

    @val.setter
    def val(self, v):
        self._val = self._tokens[[t.lower() for t in self._tokens].index(str(v).lower())]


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
    OPType = "noiseTOP"
    nodeX = nodeY = 0

    def __init__(self, path="/project1/noise1"):
        self.path, self.name = path, path.rsplit("/", 1)[-1]
        self.par = types.SimpleNamespace(type=_MenuPar(["random", "harmonic"]),
                                         amp=_FloatPar(), gain=_FloatPar(hi=1.0))
        self.docked = []


def _no_restore(service, monkeypatch):
    monkeypatch.setattr(service, "_ensure_restore_point_tracked", lambda: None)


def test_update_reads_back_and_names_what_differs(api, service, monkeypatch):
    node = _Node()
    monkeypatch.setattr(api.td, "op", lambda p: node)
    _no_restore(service, monkeypatch)
    monkeypatch.setattr(api, "_run_glsl_receipt", lambda *a: None)
    d = service.update_node(node.path, {"type": "Harmonic", "amp": 0.5, "gain": 4})["data"]
    assert d["readBackChecked"] == 3
    assert d["readBackDiffers"] == {"type": "harmonic", "gain": 1.0}


def test_a_toggle_written_as_a_word_reads_back_as_asked(api):
    assert api._same_value("on", True) and api._same_value("Off", False)
    assert not api._same_value("on", False)
    assert api._same_value(1, True) and api._same_value("over", "over")


def test_nothing_set_keeps_each_reason(api, service, monkeypatch):
    node = _Node()
    monkeypatch.setattr(api.td, "op", lambda p: node)
    _no_restore(service, monkeypatch)
    r = service.update_node(node.path, {"nosuch": 1, "type": "nomenu"})
    assert r["success"] is False
    assert "nosuch: Property not found on node" in r["error"]
    assert "type:" in r["error"]


class _Parent:
    valid = True
    path = "/project1"

    def __init__(self, made):
        self.made = made

    def create(self, node_type, name=None):
        return self.made


def test_create_reports_parameters_it_could_not_set(api, service, monkeypatch):
    node = _Node()
    monkeypatch.setattr(api.td, "op", lambda p: _Parent(node))
    _no_restore(service, monkeypatch)
    d = service.create_node("/project1", "noiseTOP", "noise1",
                            parameters={"amp": 2, "bogus": 1, "type": "Harmonic"})["data"]
    assert d["parameters"]["set"] == ["amp", "type"]
    assert d["parameters"]["failed"] == [{"name": "bogus", "reason": "Property not found on node"}]
    assert d["parameters"]["readBackDiffers"] == {"type": "harmonic"}


def test_create_with_parameters_that_are_not_an_object_says_so(api, service, monkeypatch):
    monkeypatch.setattr(api.td, "op", lambda p: _Parent(_Node()))
    _no_restore(service, monkeypatch)
    d = service.create_node("/project1", "noiseTOP", "noise1", parameters=["amp", 1])["data"]
    assert "must be an object" in d["parameters"]["failed"][0]["reason"]


def test_node_errors_of_an_engine_comp(api, service, monkeypatch):
    eng = _Engine("/project1/engine1", [_InfoChop(initialize_fail=1)])
    monkeypatch.setattr(api.td, "op", lambda p: eng)
    d = service.get_node_errors(eng.path, recurse=False)["data"]
    assert d["hasErrors"] and "initialize_fail=1" in d["errors"][0]["message"]
    assert "not visible" in d["engineNote"]


def test_node_errors_keep_the_lines_of_one_error_together(api, service, monkeypatch):
    node = _Engine("/project1/level1")
    node.OPType = "levelTOP"
    node.errors = lambda recurse=True: PROJECT_ERRORS.split("Not enough")[0]
    monkeypatch.setattr(api.td, "op", lambda p: node if p == node.path else None)
    d = service.get_node_errors(node.path, recurse=False)["data"]
    assert d["errorCount"] == 1 and "NameError" in d["errors"][0]["message"]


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

    async def _go(self, endpoint, **kw):
        self.sent.append((endpoint, kw))
        return httpx.Response(200, json=self.data)

    async def get(self, endpoint, params=None):
        return await self._go(endpoint, params=params)

    async def post(self, endpoint, json=None):
        return await self._go(endpoint, json=json)

    async def patch(self, endpoint, json=None):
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


def _old_cook_payload():
    """What a component from before this change answers: every entry, one per line."""
    errors = []
    for line in (INTERFACE_ERRORS + PROJECT_ERRORS).strip().split("\n"):
        msg, _, path = line.rpartition(" (")
        src = path[:-1] if path.startswith("/") else "/"
        errors.append({"source": src, "message": msg if src != "/" else line,
                       "frame": 0, "severity": "error"})
    return {"success": True, "data": {"errors": errors, "total_count": len(errors), "notes": {}}}


def test_cook_errors_new_client_new_component(live, monkeypatch):
    svc = _monitor(monkeypatch, _Root(errors=INTERFACE_ERRORS + PROJECT_ERRORS))
    payload = svc.get_cook_errors(include_interface=False)
    is_error, text, sent = live("get_cook_errors", {}, payload)
    assert not is_error
    assert sent[0][1]["params"]["include_interface"] == "false"
    assert "3 shown" in text and "/ui/" not in text
    assert "90 more from TouchDesigner's own interface" in text
    assert "include_interface=true" in text
    assert "   Context:(Parameter: Opacity)" in text and "NameError" in text


def test_cook_errors_new_client_old_component_still_leaves_the_interface_out(live):
    is_error, text, _ = live("get_cook_errors", {}, _old_cook_payload())
    assert not is_error
    assert "/ui/" not in text and "/sys/" not in text
    assert "90 more from TouchDesigner's own interface" in text


def test_cook_errors_include_interface_lists_everything(live, monkeypatch):
    svc = _monitor(monkeypatch, _Root(errors=INTERFACE_ERRORS + PROJECT_ERRORS))
    is_error, text, sent = live("get_cook_errors", {"include_interface": True},
                                svc.get_cook_errors(include_interface=True))
    assert sent[0][1]["params"]["include_interface"] == "true"
    assert "93 shown" in text and "left out" not in text


def test_cook_errors_answer_size_before_and_after(live, monkeypatch, capsys):
    """Recorded for the change note: the old answer against the new default."""
    svc = _monitor(monkeypatch, _Root(errors=INTERFACE_ERRORS + PROJECT_ERRORS))
    _, after, _ = live("get_cook_errors", {}, svc.get_cook_errors(include_interface=False))
    _, everything, _ = live("get_cook_errors", {"include_interface": True},
                            svc.get_cook_errors(include_interface=True))
    a, b = len(after.encode("utf-8")), len(everything.encode("utf-8"))
    with capsys.disabled():
        print(f"\nget_cook_errors bytes: project only {a}, with interface {b}")
    assert a * 10 < b


def test_engine_note_reaches_the_caller(live, monkeypatch):
    svc = _monitor(monkeypatch, _Root(comps=[_Engine("/project1/engine1")]))
    _, text, _ = live("get_error_summary", {}, svc.get_error_summary())
    assert "Engine COMP(s) here: /project1/engine1" in text and "not visible" in text


def test_td_info_shows_the_project(live, api, service, monkeypatch):
    monkeypatch.setattr(api.td, "project", types.SimpleNamespace(
        name="show.12.toe", folder="D:/work/show", saveVersion="2025",
        saveBuild="33070", saveTime="today", modified=False))
    monkeypatch.setattr(api.td, "app", types.SimpleNamespace(
        version="099", build="2025.33070", osName="Windows", osVersion="10"))
    _, text, _ = live("get_td_info", {}, service.get_td_info())
    assert "| Project file | D:/work/show/show.12.toe |" in text
    assert "| Save number | 12 |" in text
    # A callback's change shows neither here nor in TouchDesigner (read in 2025.33550).
    assert "| Unsaved changes | no (a change the project makes by itself does not show here) |" in text


def test_td_info_from_an_older_component_says_it_is_older(live):
    old = {"success": True, "data": {"server": "TouchDesigner 099.1", "version": "099.1",
                                     "mcpApiVersion": "1.5.0"}}
    _, text, _ = live("get_td_info", {}, old)
    assert "| Project | not reported" in text and "swap" in text


def test_td_info_withheld_project(live):
    data = {"success": True, "data": {"version": "1", "project": {"withheld": "send the token"}}}
    _, text, _ = live("get_td_info", {}, data)
    assert "| Project | withheld (send the token) |" in text


def test_get_server_info_on_the_live_server_points_at_get_td_info(live_server):
    content = asyncio.run(live_server.td_live_client.call_live_tool("get_server_info", {}))
    assert "get_td_info" in content[0].text and "offline td-builder" in content[0].text


def test_update_names_values_read_back_differently(live, api, service, monkeypatch):
    node = _Node()
    monkeypatch.setattr(api.td, "op", lambda p: node)
    _no_restore(service, monkeypatch)
    monkeypatch.setattr(api, "_run_glsl_receipt", lambda *a: None)
    props = {"type": "Harmonic", "amp": 0.5}
    is_error, text, _ = live("update_td_node_parameters",
                             {"node_path": node.path, "properties": props},
                             service.update_node(node.path, props))
    assert not is_error
    assert "type: TouchDesigner holds 'harmonic' (asked 'Harmonic')" in text
    assert "amp" not in text.split("Read back")[1]


def test_update_all_as_asked_is_a_short_confirmation(live, live_server):
    data = {"success": True, "data": {"updated": ["amp"], "failed": [],
                                      "readBackChecked": 1, "readBackDiffers": {},
                                      # MCP API 1.17.0: no menu was involved
                                      "menuRule": live_server.td_live_client._menu_rule(),
                                      "menuChecked": 0, "menuRepaired": {},
                                      "undo": {"step": "TD Builder: update_td_node_parameters /p/n",
                                               "recorded": True}}}
    _, text, _ = live("update_td_node_parameters",
                      {"node_path": "/p/n", "properties": {"amp": 1}}, data)
    assert text == "Updated 1 parameters on /p/n, read back as asked."


def test_an_update_names_the_node(live, api, service, monkeypatch):
    """"Updated 1 parameters, read back as asked." did not say of what (ticket 201, F20)."""
    node = _Node()
    monkeypatch.setattr(api.td, "op", lambda p: node)
    _no_restore(service, monkeypatch)
    monkeypatch.setattr(api, "_run_glsl_receipt", lambda *a: None)
    props = {"amp": 0.5}
    _, text, _ = live("update_td_node_parameters", {"node_path": node.path, "properties": props},
                      service.update_node(node.path, props))
    assert text.startswith(f"Updated 1 parameters on {node.path}, read back as asked.")


@pytest.fixture
def open_project(live, live_server, api, service, monkeypatch):
    """``open_project(file)``: the answer to one edit while that file is open."""
    client = live_server.td_live_client
    monkeypatch.setattr(client, "_last_project", None, raising=False)
    node = _Node()
    monkeypatch.setattr(api.td, "op", lambda p: node)
    _no_restore(service, monkeypatch)
    monkeypatch.setattr(api, "_run_glsl_receipt", lambda *a: None)

    def edit(file, tool="update_td_node_parameters"):
        folder, _, name = file.rpartition("/")
        monkeypatch.setattr(api.td, "project", types.SimpleNamespace(folder=folder, name=name))
        props = {"amp": 0.5}
        if tool == "exec_node_method":
            node.reset = lambda: 1
            return live(tool, {"node_path": node.path, "method": "reset"},
                        service.exec_node_method(node.path, "reset", [], {}))[1]
        return live(tool, {"node_path": node.path, "properties": props},
                    service.update_node(node.path, props))[1]
    return edit


def test_an_edit_says_so_when_another_project_is_open(open_project):
    """If another project had opened behind the port, nothing said so (ticket 201, F20)."""
    assert "Another project" not in open_project("D:/work/show.3.toe"), "the first call"
    assert "Another project" not in open_project("D:/work/show.3.toe")
    text = open_project("D:/work/other.toe")
    assert "Another project is open than at the last call: `D:/work/other.toe`" in text
    assert "`D:/work/show.3.toe`" in text and "This edit went into the open one" in text
    assert "Another project" not in open_project("D:/work/other.toe"), "said once"


@pytest.mark.parametrize("then,now", [
    ("D:/work/show.3.toe", "D:/work/show.4.toe"), ("D:/work/show.toe", "D:/work/show.1.toe"),
    ("D:/Work/show.3.toe", "d:/work/Show.3.toe")])
def test_the_next_numbered_file_is_the_same_project(open_project, then, now):
    open_project(then)
    assert "Another project" not in open_project(now)


@pytest.mark.parametrize("then,now", [
    ("D:/work/show.3.toe", "D:/copy/show.3.toe"), ("D:/work/show.toe", "D:/work/show2.toe")])
def test_a_copy_in_another_folder_is_another_project(open_project, then, now):
    open_project(then)
    assert "Another project" in open_project(now)


def test_the_answers_that_name_the_project_count_as_calls(live, open_project):
    live("get_td_info", {}, {"success": True, "data": {"project": {"folder": "D:/a", "name": "x.toe"}}})
    assert "Another project is open" in open_project("D:/b/y.toe")
    live("save_td_project", {"mode": "increment"}, {"success": True, "data": {
        "mode": "increment", "path": "D:\\b\\z.1.toe", "previous_path": "D:/b/y.toe"}})
    assert "Another project" not in open_project("D:/b/z.1.toe")


def test_a_method_s_answer_has_the_note_and_not_the_field(open_project):
    open_project("D:/work/show.3.toe")
    text = open_project("D:/work/other.toe", "exec_node_method")
    assert "Another project is open" in text and "openProject" not in text


def test_a_project_without_a_name_is_no_other_project(live, open_project):
    open_project("D:/work/show.3.toe")
    text = live("update_td_node_parameters", {"node_path": "/p/n", "properties": {"amp": 1}},
                {"success": True, "data": {"updated": ["amp"], "failed": [], "openProject": None}})[1]
    assert "Another project" not in text


# ---- what a method is called with (ticket 201, F22) --------------------------------

@pytest.mark.parametrize("more,words", [
    ({"args": "abc"}, "`args` must be a list"), ({"args": {"a": 1}}, "`args` must be a list"),
    ({"args": 5}, "`args` must be a list"), ({"kwargs": [1]}, "`kwargs` must be an object"),
    ({"kwargs": "name=1"}, "`kwargs` must be an object")])
def test_arguments_of_the_wrong_kind_are_refused(api, service, monkeypatch, more, words):
    """A text was taken letter by letter: "abc" called the method with three arguments."""
    node, calls = _Node(), []
    node.reset = lambda *a, **k: calls.append((a, k))
    monkeypatch.setattr(api.td, "op", lambda p: node)
    _no_restore(service, monkeypatch)
    r = service.exec_node_method(node.path, "reset", **{"args": [], "kwargs": {}, **more})
    assert r["success"] is False and words in r["error"] and "was not called" in r["error"]
    assert calls == []


def test_no_arguments_at_all_are_none(api, service, monkeypatch):
    node, calls = _Node(), []
    node.reset = lambda *a, **k: calls.append((a, k))
    monkeypatch.setattr(api.td, "op", lambda p: node)
    _no_restore(service, monkeypatch)
    assert service.exec_node_method(node.path, "reset", None, None)["success"] is True
    assert calls == [((), {})]


def test_update_against_an_older_component_says_nothing_was_read_back(live):
    data = {"success": True, "data": {"updated": ["amp"], "failed": []}}
    _, text, _ = live("update_td_node_parameters",
                      {"node_path": "/p/n", "properties": {"amp": 1}}, data)
    assert "not read back" in text and "older" in text


def test_nothing_set_shows_each_reason(live, api, service, monkeypatch):
    node = _Node()
    monkeypatch.setattr(api.td, "op", lambda p: node)
    _no_restore(service, monkeypatch)
    props = {"nosuch": 1}
    is_error, text, _ = live("update_td_node_parameters",
                             {"node_path": node.path, "properties": props},
                             service.update_node(node.path, props))
    assert is_error and "nosuch: Property not found on node" in text


def test_success_with_no_data_is_explained_not_none(live):
    is_error, text, _ = live("get_td_node_parameters", {"node_path": "/p/n"},
                             {"success": True, "data": None, "error": None})
    assert is_error and "None" not in text
    assert "sent no result back" in text and "get_td_info" in text


def test_layout_rendering_new_and_old_component(live, capture):
    _, text, _ = live("capture_network_layout", {"comp_path": "/project1"},
                      capture.capture_network_layout("/project1"))
    assert "/project1/split (output 1) → /project1/base1 (input 0)" in text
    assert "[into this COMP, inside: /project1/in1]" in text
    old = {"success": True, "data": {"comp_path": "/p", "nodes": [], "node_count": 0,
                                     "connection_count": 1, "connections": [
                                         {"from_path": "/p/a", "to_path": "/p/b", "to_input": 0}]}}
    _, text, _ = live("capture_network_layout", {"comp_path": "/p"}, old)
    assert "- /p/a → /p/b (input 0)" in text and "swap it" in text
