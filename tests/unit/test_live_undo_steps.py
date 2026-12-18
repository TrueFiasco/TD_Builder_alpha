"""One undo step per live edit (MCP API 1.9.0, ``MCP/td-webserver/modules/utils/undo.py``).

A script that reaches TouchDesigner through the Web Server DAT runs with
``ui.undo.state`` off, so before 1.9.0 nothing an agent did could be undone with
Ctrl+Z. Measured on TouchDesigner 2025.33070 (2026-12-18): inside
``ui.undo.startBlock(name)`` ... ``ui.undo.endBlock()`` a node the script created
became one entry on ``ui.undo.undoStack`` under that name, and ``ui.undo.undo()``
removed it.

No TouchDesigner needed. Three seams:
- the policy module, loaded by file path, with a stand-in ``ui.undo``;
- ``TouchDesignerApiService`` with a faked ``td.op`` and the stand-in ``td.ui``:
  each mutating request runs inside one block, read-only requests and refused
  requests open none;
- the live client, with a faked HTTP client: it says when an edit is not undoable,
  above all when the component is older than 1.9.0.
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
UNDO_PY = MODULES / "utils" / "undo.py"
API_SERVICE_PY = MODULES / "mcp" / "services" / "api_service.py"
LIVE_PY = REPO / "MCP" / "live_client" / "td_live_client.py"
VERSION_PY = MODULES / "utils" / "version.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


undo = _load("td_undo_policy_under_test", UNDO_PY)


@pytest.fixture(autouse=True)
def undo_setting_unset(monkeypatch):
    """Every test starts with the setting unset, whatever the machine has."""
    monkeypatch.delenv(undo.UNDO_ENV, raising=False)


class FakeUndo:
    """Stand-in for ``ui.undo``, as measured on 2025.33070: the stack lists the
    newest entry first; a change made while a block is open makes the block one
    entry; a block with no change leaves no entry; a full stack drops its oldest
    entry. ``rename`` stands for TouchDesigner naming the entry itself (a block
    whose only change is one ``destroy()`` shows as "Delete Node")."""

    def __init__(self, global_state=True, stack=None, max_len=None):
        self.globalState = global_state
        self.state = False
        self.undoStack = list(stack or [])
        self.max_len = max_len
        self.events = []
        self._open = None
        self._changed = False
        self.rename = None

    def startBlock(self, name):
        self.events.append(("start", name))
        self._open, self._changed, self.state = name, False, True

    def endBlock(self):
        self.events.append(("end", self._open))
        if self._open is not None and self._changed:
            self.undoStack.insert(0, self.rename or self._open)
            if self.max_len and len(self.undoStack) > self.max_len:
                self.undoStack.pop()
        self._open, self.state = None, False

    def change(self, what):
        self.events.append(("change", what, self._open))
        if self._open is not None:
            self._changed = True

    @property
    def open_block(self):
        return self._open


def _ui(**kw):
    return types.SimpleNamespace(undo=FakeUndo(**kw))


# --------------------------------------------------------------------------
# The setting
# --------------------------------------------------------------------------

def test_the_setting_name_is_the_documented_one():
    assert undo.UNDO_ENV == "TD_BUILDER_LIVE_UNDO"


def test_unset_means_on():
    assert undo.undo_enabled() is True


@pytest.mark.parametrize("value,expected", [
    ("0", False), ("false", False), ("No", False), (" OFF ", False),
    ("1", True), ("true", True), ("on", True), ("", True), ("anything", True),
])
def test_the_setting_is_read_on_every_call(monkeypatch, value, expected):
    monkeypatch.setenv(undo.UNDO_ENV, value)
    assert undo.undo_enabled() is expected


# --------------------------------------------------------------------------
# Step names, as the artist reads them in Edit > Undo
# --------------------------------------------------------------------------

def test_step_name_is_the_tool_and_its_target():
    assert undo.step_name("create_td_node", "/project1/noise1") == (
        "TD Builder: create_td_node /project1/noise1")


def test_step_name_is_one_line_and_cut():
    name = undo.step_name("execute_python_script", "a\nb\t c" + "x" * 300)
    assert "\n" not in name and "\t" not in name
    assert name.startswith("TD Builder: execute_python_script a b c")
    assert len(name) == undo.NAME_MAX and name.endswith("...")


def test_step_name_without_target():
    assert undo.step_name("execute_python_script", "") == "TD Builder: execute_python_script"


def test_script_excerpt_is_the_first_line_of_code():
    script = "\n# make the noise\n   n = op('/project1').create(noiseTOP)\nn.par.amp = 2\n"
    assert undo.script_excerpt(script) == "(n = op('/project1').create(noiseTOP))"


def test_script_excerpt_skips_imports():
    script = "import time\nfrom math import pi\ns = op('/project1')\n"
    assert undo.script_excerpt(script) == "(s = op('/project1'))"
    assert undo.script_excerpt("import time\n") == "(import time)"


def test_script_excerpt_is_cut():
    text = undo.script_excerpt("x = '" + "y" * 200 + "'")
    assert len(text) == undo.SCRIPT_EXCERPT_MAX + 2 and text.endswith("...)")


@pytest.mark.parametrize("script", ["", "\n\n# only a comment\n", None])
def test_script_excerpt_of_nothing_is_empty(script):
    assert undo.script_excerpt(script) == ""


# --------------------------------------------------------------------------
# The block
# --------------------------------------------------------------------------

def test_an_edit_is_one_named_step():
    ui = _ui()
    with undo.step(ui, "create_td_node", "/project1/noise1") as report:
        assert ui.undo.open_block == "TD Builder: create_td_node /project1/noise1"
        ui.undo.change("create")
        ui.undo.change("place")
    assert ui.undo.open_block is None
    assert ui.undo.undoStack == ["TD Builder: create_td_node /project1/noise1"]
    assert report == {"step": "TD Builder: create_td_node /project1/noise1", "recorded": True}


def test_a_failing_edit_closes_the_block_and_what_ran_is_the_step():
    ui = _ui()
    with pytest.raises(ZeroDivisionError):
        with undo.step(ui, "execute_python_script", "(boom)") as report:
            ui.undo.change("create")
            1 / 0
    assert ui.undo.open_block is None
    assert [e[0] for e in ui.undo.events] == ["start", "change", "end"]
    assert report["recorded"] is True
    assert "Ctrl+Z" in undo.failure_note(report) and report["step"] in undo.failure_note(report)


def test_an_edit_that_changed_nothing_undoable_says_so():
    ui = _ui(stack=["the artist's own edit"])
    with undo.step(ui, "execute_python_script", "(print(1))") as report:
        pass
    assert report["recorded"] is False and report["why"] == undo.WHY_NOTHING
    assert ui.undo.undoStack == ["the artist's own edit"]
    assert undo.failure_note(report) == ""


def test_a_full_stack_still_shows_the_new_step():
    ui = _ui(stack=["c", "b", "a"], max_len=3)
    with undo.step(ui, "update_td_node_parameters", "/project1/noise1") as report:
        ui.undo.change("par")
    assert ui.undo.undoStack == ["TD Builder: update_td_node_parameters /project1/noise1", "c", "b"]
    assert report["recorded"] is True


def test_the_step_is_the_name_touchdesigner_gives_the_entry():
    ui = _ui(stack=["the artist's own edit"])
    ui.undo.rename = "Delete Node"
    with undo.step(ui, "delete_td_node", "/project1/noise1") as report:
        ui.undo.change("destroy")
    assert report == {"step": "Delete Node", "recorded": True}
    assert "'Delete Node'" in undo.failure_note(report)


def test_a_script_that_undoes_adds_no_step():
    ui = _ui(stack=["mine", "the artist's own edit"])
    with undo.step(ui, "execute_python_script", "(ui.undo.undo())") as report:
        ui.undo.undoStack.pop(0)
    assert report["recorded"] is False and report["why"] == undo.WHY_NOTHING


def test_the_same_name_twice_is_two_steps():
    ui = _ui()
    for _ in range(2):
        with undo.step(ui, "update_td_node_parameters", "/project1/noise1") as report:
            ui.undo.change("par")
        assert report["recorded"] is True
    assert len(ui.undo.undoStack) == 2


def test_switched_off_opens_no_block(monkeypatch):
    monkeypatch.setenv(undo.UNDO_ENV, "0")
    ui = _ui()
    with undo.step(ui, "create_td_node", "/project1/noise1") as report:
        ui.undo.change("create")
    assert ui.undo.events == [("change", "create", None)]
    assert report == {"step": None, "recorded": False, "why": undo.WHY_OFF}


def test_touchdesigner_undo_off_opens_no_block():
    ui = _ui(global_state=False)
    with undo.step(ui, "create_td_node", "/project1/noise1") as report:
        pass
    assert ui.undo.events == []
    assert report["recorded"] is False and report["why"] == undo.WHY_TD_OFF


def test_a_ui_without_undo_runs_the_edit_without_a_step():
    ran = []
    with undo.step(types.SimpleNamespace(), "create_td_node", "/p/n") as report:
        ran.append(1)
    assert ran == [1]
    assert report["recorded"] is False and report["why"] == undo.WHY_NO_UNDO


def test_start_block_failing_still_runs_the_edit():
    ui = _ui()

    def broken(name):
        raise RuntimeError("no")

    ui.undo.startBlock = broken
    ran = []
    with undo.step(ui, "create_td_node", "/p/n") as report:
        ran.append(1)
    assert ran == [1]
    assert report["recorded"] is False and report["why"] == undo.WHY_ERROR
    assert "startBlock" in report["error"]


def test_end_block_failing_never_hides_the_edits_outcome():
    ui = _ui()

    def broken():
        raise RuntimeError("no block open")

    ui.undo.endBlock = broken
    with undo.step(ui, "create_td_node", "/p/n") as report:
        pass
    assert report["why"] == undo.WHY_ERROR and "endBlock" in report["error"]
    with pytest.raises(KeyError):
        with undo.step(ui, "create_td_node", "/p/n"):
            raise KeyError("the edit's own error")


def test_an_exception_in_the_body_is_never_swallowed_on_any_path(monkeypatch):
    for ui in (_ui(), _ui(global_state=False), types.SimpleNamespace()):
        with pytest.raises(KeyError):
            with undo.step(ui, "t", "x"):
                raise KeyError("x")
    monkeypatch.setenv(undo.UNDO_ENV, "off")
    with pytest.raises(KeyError):
        with undo.step(_ui(), "t", "x"):
            raise KeyError("x")


def test_an_unreadable_stack_reports_unknown():
    ui = _ui()
    ui.undo.undoStack = mock.MagicMock()
    with undo.step(ui, "create_td_node", "/p/n") as report:
        pass
    assert report["recorded"] is None and "why" not in report


# --------------------------------------------------------------------------
# The service: each mutating request is one block
# --------------------------------------------------------------------------

def _load_api_service():
    if str(MODULES) not in sys.path:
        sys.path.append(str(MODULES))
    sys.modules.setdefault("td", mock.MagicMock(name="td"))
    sys.modules.setdefault("tdu", mock.MagicMock(name="tdu"))
    return _load("td_webserver_api_service_undo_steps", API_SERVICE_PY)


api = _load_api_service()


class _Par:
    def __init__(self, ui, name, val=0):
        self._ui, self.name, self._val = ui, name, val

    @property
    def val(self):
        return self._val

    @val.setter
    def val(self, value):
        self._ui.undo.change(("par", self.name))
        self._val = value

    def eval(self):
        return self._val


class _Op:
    valid = True
    OPType = "noiseTOP"

    def __init__(self, ui, path):
        self._ui = ui
        self.path = path
        self.name = path.rsplit("/", 1)[-1]
        self._x = self._y = 0
        self.docked = []
        self.par = types.SimpleNamespace(amp=_Par(ui, "amp", 1.0))
        self.destroyed = False

    @property
    def nodeX(self):
        return self._x

    @nodeX.setter
    def nodeX(self, v):
        self._ui.undo.change("nodeX")
        self._x = v

    @property
    def nodeY(self):
        return self._y

    @nodeY.setter
    def nodeY(self, v):
        self._ui.undo.change("nodeY")
        self._y = v

    def create(self, node_type, name=None):
        self._ui.undo.change(("create", node_type, name))
        return _Op(self._ui, f"{self.path}/{name or 'noise1'}")

    def destroy(self):
        self._ui.undo.change("destroy")
        self.destroyed = True

    def cook(self, force=False):
        return None

    def fail(self):
        self._ui.undo.change("half")
        raise RuntimeError("method failed half way")


@pytest.fixture
def ui(monkeypatch):
    fake = _ui(stack=["the artist's own edit"])
    monkeypatch.setattr(api.td, "ui", fake, raising=False)
    return fake


@pytest.fixture
def svc(monkeypatch, ui):
    service = api.TouchDesignerApiService()
    monkeypatch.setattr(service, "_ensure_restore_point_tracked", lambda: None)
    monkeypatch.setattr(service, "_get_node_summary", lambda n: {"name": n.name})
    monkeypatch.setattr(api, "_run_glsl_receipt", lambda node, props: None)
    return service


@pytest.fixture
def ops(monkeypatch, ui):
    table = {"/project1": _Op(ui, "/project1"), "/project1/noise1": _Op(ui, "/project1/noise1")}
    deleted = set()

    def find(path):
        if path in deleted:
            return None
        return table.get(path)

    monkeypatch.setattr(api.td, "op", find)
    table["_deleted"] = deleted
    return table


def _changes_inside_blocks(fake):
    """Every change made, with the block it was made in (None: outside any block)."""
    return [e for e in fake.undo.events if e[0] == "change"]


def test_create_is_one_step_with_its_parameters_and_position(svc, ui, ops):
    r = svc.create_node("/project1", "noiseTOP", "noise2", parameters={"amp": 3}, node_x=100, node_y=0)
    assert r["success"] is True, r.get("error")
    name = "TD Builder: create_td_node /project1/noise2"
    assert [e for e in ui.undo.events if e[0] != "change"] == [("start", name), ("end", name)]
    assert all(block == name for _, _, block in _changes_inside_blocks(ui))
    assert ui.undo.undoStack[0] == name
    assert r["data"]["undo"] == {"step": name, "recorded": True}


def test_create_without_a_name_names_the_type_and_parent(svc, ui, ops):
    r = svc.create_node("/project1", "noiseTOP")
    assert r["data"]["undo"]["step"] == "TD Builder: create_td_node noiseTOP in /project1"


def test_update_is_one_step(svc, ui, ops):
    r = svc.update_node("/project1/noise1", {"amp": 2.5})
    assert r["success"] is True, r.get("error")
    name = "TD Builder: update_td_node_parameters /project1/noise1"
    assert ui.undo.undoStack[0] == name
    assert r["data"]["undo"] == {"step": name, "recorded": True}


def test_update_runs_the_glsl_receipt_inside_the_step(svc, ui, ops, monkeypatch):
    seen = []
    monkeypatch.setattr(api, "_run_glsl_receipt",
                        lambda node, props: seen.append(ui.undo.open_block))
    svc.update_node("/project1/noise1", {"amp": 2.5})
    assert seen == ["TD Builder: update_td_node_parameters /project1/noise1"]


def test_delete_is_one_step(svc, ui, ops, monkeypatch):
    node = ops["/project1/noise1"]

    def destroy():
        ui.undo.change("destroy")
        ops["_deleted"].add(node.path)

    node.destroy = destroy
    r = svc.delete_node("/project1/noise1")
    assert r["success"] is True, r.get("error")
    assert ui.undo.undoStack[0] == "TD Builder: delete_td_node /project1/noise1"
    assert r["data"]["undo"]["recorded"] is True


def test_a_lone_delete_reports_the_name_touchdesigner_shows(svc, ui, ops):
    ui.undo.rename = "Delete Node"  # measured: a block whose only change is destroy()
    r = svc.exec_node_method("/project1/noise1", "destroy", [], {})
    assert r["data"]["undo"] == {"step": "Delete Node", "recorded": True}


def test_exec_node_method_is_one_step(svc, ui, ops):
    r = svc.exec_node_method("/project1/noise1", "destroy", [], {})
    assert r["success"] is True, r.get("error")
    assert ui.undo.undoStack[0] == "TD Builder: exec_node_method /project1/noise1.destroy()"
    assert r["data"]["undo"]["recorded"] is True


def test_exec_node_method_that_raises_closes_its_block(svc, ui, ops):
    with pytest.raises(RuntimeError):
        svc.exec_node_method("/project1/noise1", "fail", [], {})
    assert ui.undo.open_block is None
    assert ui.undo.undoStack[0] == "TD Builder: exec_node_method /project1/noise1.fail()"
    assert svc._last_mutation["outcome"] == "error"


def test_a_method_that_changes_nothing_leaves_no_step(svc, ui, ops):
    r = svc.exec_node_method("/project1/noise1", "cook", [], {"force": True})
    assert ui.undo.undoStack == ["the artist's own edit"]
    assert r["data"]["undo"]["recorded"] is False


def test_a_script_is_one_step(svc, ui, ops):
    r = svc.exec_python_script(
        "# build\nn = op('/project1').create('noiseTOP', 'noise5')\nn.nodeX = 200\nn.par.amp.val = 4\n")
    assert r["success"] is True, r.get("error")
    name = "TD Builder: execute_python_script (n = op('/project1').create('noiseTOP', 'noise5'))"
    assert ui.undo.undoStack[0] == name
    assert all(block == name for _, _, block in _changes_inside_blocks(ui))
    assert r["data"]["undo"] == {"step": name, "recorded": True}


def test_a_failing_script_closes_its_block_and_says_ctrl_z_takes_back_what_ran(svc, ui, ops):
    r = svc.exec_python_script("op('/project1').create('noiseTOP', 'half')\nprint('made it')\n1 / 0\n")
    assert r["success"] is False
    assert ui.undo.open_block is None
    first_line = r["error"].splitlines()[0]
    assert first_line.startswith("Script execution failed:")
    assert "one undo step" in r["error"] and "Ctrl+Z" in r["error"]
    assert "made it" in r["error"]
    assert ui.undo.undoStack[0].startswith("TD Builder: execute_python_script")


def test_a_failing_script_that_changed_nothing_promises_no_undo(svc, ui, ops):
    r = svc.exec_python_script("x = 1\n1 / 0\n")
    assert r["success"] is False and "Ctrl+Z" not in r["error"]


def test_a_script_that_only_reads_leaves_no_step(svc, ui, ops):
    r = svc.exec_python_script("op('/project1/noise1').par.amp.eval()")
    assert r["success"] is True
    assert ui.undo.undoStack == ["the artist's own edit"]
    assert r["data"]["undo"]["recorded"] is False
    assert r["data"]["undo"]["why"] == undo.WHY_NOTHING


@pytest.mark.parametrize("script", ["def broken(:\n", "import time\ntime.sleep(1)\n"])
def test_a_script_refused_before_it_runs_opens_no_block(svc, ui, ops, script):
    r = svc.exec_python_script(script)
    assert r["success"] is False
    assert ui.undo.events == []


def test_refused_requests_open_no_block(svc, ui, ops):
    assert svc.update_node("/nowhere", {"amp": 1})["success"] is False
    assert svc.delete_node("/nowhere")["success"] is False
    assert svc.exec_node_method("/nowhere", "cook", [], {})["success"] is False
    assert svc.exec_node_method("/project1/noise1", "noSuchMethod", [], {})["success"] is False
    assert svc.create_node("/nowhere", "noiseTOP", "n")["success"] is False
    assert svc.create_node("/project1", "noiseTOP", "n", node_x=1.5)["success"] is False
    assert ui.undo.events == []


def test_read_only_requests_open_no_block(svc, ui, ops, monkeypatch):
    monkeypatch.setattr(api.td, "app", types.SimpleNamespace(
        version="2025", build="33070", osName="Windows", osVersion="11"), raising=False)
    svc.get_td_info()
    svc.get_mutation_status()
    assert ui.undo.events == []


def test_switched_off_the_edit_runs_and_says_so(svc, ui, ops, monkeypatch):
    monkeypatch.setenv(undo.UNDO_ENV, "0")
    r = svc.create_node("/project1", "noiseTOP", "noise2")
    assert r["success"] is True
    assert ui.undo.events and all(e[0] == "change" and e[2] is None for e in ui.undo.events)
    assert r["data"]["undo"] == {"step": None, "recorded": False, "why": undo.WHY_OFF}


def test_the_version_says_the_component_makes_undo_steps():
    version = _load("td_webserver_version_undo_steps", VERSION_PY).MCP_API_VERSION
    assert tuple(int(p) for p in version.split(".")) >= (1, 9, 0)


# --------------------------------------------------------------------------
# The live client: says when an edit is not undoable
# --------------------------------------------------------------------------

live = _load("td_live_client_undo_steps", LIVE_PY)


class _Client:
    def __init__(self, data):
        self.data = data

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def _answer(self, *a, **kw):
        return httpx.Response(200, json={"success": True, "data": self.data})

    post = patch = delete = _answer


_STEP = {"step": "TD Builder: create_td_node /project1/noise1", "recorded": True}


def _run(monkeypatch, tool, arguments, data):
    monkeypatch.setattr(live, "TDClient", lambda **kw: _Client(data))
    return asyncio.run(getattr(live, tool)(arguments))[0].text


_TOOLS = [
    ("create_td_node", {"parent_path": "/project1", "node_type": "noiseTOP"},
     {"name": "noise1", "type": "noiseTOP", "path": "/project1/noise1", "nodeX": 0, "nodeY": 0,
      "placed": False}),
    ("update_td_node_parameters", {"node_path": "/project1/noise1", "properties": {"amp": 2}},
     {"updated": ["amp"], "failed": [], "readBackChecked": 1, "readBackDiffers": {}}),
    ("delete_td_node", {"node_path": "/project1/noise1"}, {"deleted": True}),
    ("execute_python_script", {"script": "x = 1"}, {"result": 1, "stdout": "", "stderr": ""}),
    ("exec_node_method", {"node_path": "/project1/noise1", "method": "cook"}, {"result": None}),
]


@pytest.mark.parametrize("tool,arguments,data", _TOOLS, ids=[t[0] for t in _TOOLS])
def test_client_says_an_older_component_makes_edits_not_undoable(monkeypatch, tool, arguments, data):
    text = _run(monkeypatch, tool, arguments, dict(data))
    assert "Not undoable" in text and "older than this client" in text and "1.9.0" in text


@pytest.mark.parametrize("tool,arguments,data", _TOOLS, ids=[t[0] for t in _TOOLS])
def test_client_adds_nothing_when_the_edit_is_a_step(monkeypatch, tool, arguments, data):
    text = _run(monkeypatch, tool, arguments, {**data, "undo": dict(_STEP)})
    assert "undo" not in text.lower() or tool == "exec_node_method"
    assert "Not undoable" not in text and "Not an undo step" not in text


@pytest.mark.parametrize("why,expect", [
    ("off", "TD_BUILDER_LIVE_UNDO"),
    ("touchdesigner_off", "globalState"),
    ("no_undo", "no undo"),
    ("error", "endBlock: no block open"),
])
def test_client_says_why_an_edit_is_not_a_step(monkeypatch, why, expect):
    tool, arguments, data = _TOOLS[0]
    report = {"step": None, "recorded": False, "why": why, "error": "endBlock: no block open"}
    text = _run(monkeypatch, tool, arguments, {**data, "undo": report})
    assert "Not an undo step" in text and expect in text


def test_client_is_quiet_when_nothing_undoable_changed(monkeypatch):
    tool, arguments, data = _TOOLS[3]
    report = {"step": "TD Builder: execute_python_script (x = 1)", "recorded": False,
              "why": "nothing_to_undo"}
    text = _run(monkeypatch, tool, arguments, {**data, "undo": report})
    assert "undo" not in text.lower()
