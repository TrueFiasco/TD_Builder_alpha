"""The node tools cannot change the webserver component they talk through (ticket 11).

Deleting or editing the bridge's own component (``td.parent()`` in a request: the
component holding the webserver DAT), or anything inside it, cut the connection and
looked like TouchDesigner hanging. Since MCP API 1.10.0 the node tools refuse:
``delete_td_node`` on the component, inside it or on a component that contains it;
``update_td_node_parameters`` on it or inside it; ``create_td_node`` inside it;
``exec_node_method`` ``destroy``/``changeType`` on those. The refusal says why, that
nothing changed, and that a script could still do it but should not. Reads still work.

Seams: ``TouchDesignerApiService`` with a faked ``td.op`` / ``td.parent`` (the
stand-in component), and the client handler with a faked HTTP client.
"""
from __future__ import annotations

import importlib.util
import os
import sys
import types
from unittest import mock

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
    spec = importlib.util.spec_from_file_location("td_webserver_api_service_protect", _API_SERVICE_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


api = _load_api_service()

BRIDGE = "/project1/mcp_webserver_base"


class _Op:
    valid = True

    def __init__(self, path, op_type="baseCOMP"):
        self.path = path
        self.name = path.rsplit("/", 1)[-1] or "/"
        self.OPType = op_type
        self.destroyed = False
        self.changed = []
        self.children = []
        self.docked = []
        self.par = types.SimpleNamespace(port=types.SimpleNamespace(val=9981))

    def destroy(self):
        self.destroyed, self.valid = True, False

    def changeType(self, t):
        self.changed.append(t)

    def findChildren(self, **kw):
        return []

    def create(self, node_type, name=None):
        self.created = (node_type, name)
        return _Op(f"{self.path}/{name or 'x'}", node_type)


@pytest.fixture
def world(monkeypatch):
    ops = {p: _Op(p) for p in ("/project1", BRIDGE, BRIDGE + "/webserver1",
                               "/project1/noise1", "/project1/mcp_webserver_base2")}
    monkeypatch.setattr(api.td, "op", lambda p: ops.get(p))
    monkeypatch.setattr(api.td, "parent", lambda *a: ops[BRIDGE])
    svc = api.TouchDesignerApiService()
    monkeypatch.setattr(svc, "_ensure_restore_point_tracked", lambda: None)
    monkeypatch.setattr(svc, "_get_node_summary", lambda n, *paging: {"path": n.path})
    monkeypatch.setattr(svc, "_write_properties", lambda node, props, *menus: (list(props), [], {}))
    return svc, ops


def _refused(r, path):
    assert r["success"] is False
    err = r["error"]
    assert path in err and "webserver component" in err
    assert "Nothing was changed" in err
    assert "script" in err  # a script could still do it, and should not
    assert r.get("protected") == BRIDGE


@pytest.mark.parametrize("path", [BRIDGE, BRIDGE + "/webserver1", "/project1"])
def test_delete_of_the_component_inside_it_or_around_it_is_refused(world, path):
    svc, ops = world
    r = svc.delete_node(path)
    _refused(r, path)
    assert not ops[path].destroyed


@pytest.mark.parametrize("path", [BRIDGE, BRIDGE + "/webserver1"])
def test_parameter_edits_on_it_or_inside_it_are_refused(world, path, monkeypatch):
    svc, _ = world
    spy = mock.Mock(return_value=([], [], {}))
    monkeypatch.setattr(svc, "_write_properties", spy)
    r = svc.update_node(path, {"port": 9999})
    _refused(r, path)
    spy.assert_not_called()


def test_create_inside_it_is_refused(world):
    svc, ops = world
    r = svc.create_node(BRIDGE, "noiseTOP", "zz")
    _refused(r, BRIDGE)
    assert not hasattr(ops[BRIDGE], "created")


@pytest.mark.parametrize("method", ["destroy", "changeType"])
def test_exec_node_method_destroy_or_change_type_is_refused(world, method):
    svc, ops = world
    r = svc.exec_node_method(BRIDGE, method, ["nullCOMP"] if method == "changeType" else [], {})
    _refused(r, BRIDGE)
    assert not ops[BRIDGE].destroyed and ops[BRIDGE].changed == []


@pytest.mark.parametrize("method", [
    "clear", "write", "load", "copy", "setSize", "appendRow", "appendRows", "appendCol",
    "appendCols", "insertRow", "insertCol", "replaceRow", "replaceCol", "deleteRow",
    "deleteRows", "deleteCol", "deleteCols",                       # what a DAT holds
    "create", "copyOPs", "loadTox", "loadByteArray", "reload", "collapseSelected",
    "destroyCustomPars", "copyParameters", "resetPars", "setInputs", "unload",
    "progressiveUnload"])
def test_a_method_that_changes_one_of_its_nodes_is_refused(world, method):
    """``clear`` on the bridge's own callbacks DAT went through (ticket 201, F12)."""
    svc, ops = world
    called = []
    for path in (BRIDGE + "/webserver1", "/project1/noise1"):
        setattr(ops[path], method, lambda *a, _path=path, **k: called.append(_path))
    _refused(svc.exec_node_method(BRIDGE + "/webserver1", method, [], {}), BRIDGE + "/webserver1")
    assert called == []
    assert svc.exec_node_method("/project1/noise1", method, [], {})["success"] is True
    assert called == ["/project1/noise1"], "any other node is free"


def test_reads_still_work(world, monkeypatch):
    svc, _ = world
    monkeypatch.setattr(svc, "_get_node_properties", lambda n: ({"port": 9981}, {}))
    assert svc.get_node_detail(BRIDGE)["success"] is True
    r = svc.exec_node_method(BRIDGE, "findChildren", [], {})
    assert r["success"] is True


def test_other_nodes_are_not_affected(world):
    svc, ops = world
    assert svc.update_node("/project1/noise1", {"seed": 2})["success"] is True
    # A name that only starts like the component's is not inside it.
    assert "protected" not in svc.delete_node("/project1/mcp_webserver_base2")
    assert ops["/project1/mcp_webserver_base2"].destroyed


def test_no_component_found_means_no_refusal(world, monkeypatch):
    svc, ops = world
    monkeypatch.setattr(api.td, "parent", lambda *a: None)
    svc.delete_node(BRIDGE + "/webserver1")
    assert ops[BRIDGE + "/webserver1"].destroyed


# ---- ticket 79: cooking stays on above the component -------------------------------
#
# Owner ruling of 23 December 2026 (ticket 68's question). Measured on TouchDesigner
# 2025.33550 on a second component on port 9982: ``update_td_node_parameters`` can
# write ``allowCooking``; switched off on the component that held the webserver
# component, the edit was answered, the port closed and the next call said that
# nothing listens. No tool can switch cooking on again from there, and when a person
# did, the component came back as a fresh start: its count of edits at 0, its restore
# point record "not_run", its kept script results gone.

COOKING_REFUSAL = (
    "Refused: {target} contains the TD Builder webserver component " + BRIDGE + ", which "
    "this tool talks through. Switching allowCooking off there stops the webserver: its "
    "port closes and no tool can switch cooking on again. When a person does, the "
    "component starts fresh: its record of this session's edits, its restore point "
    "record and the kept script results are gone. Nothing was changed: no parameter of "
    "this call was written. Send the call again without allowCooking. A script "
    "(execute_python_script) could still do it; do not: ask the user."
)


@pytest.fixture
def world_with_root(world):
    svc, ops = world
    ops["/"] = _Op("/")
    return svc, ops


@pytest.mark.parametrize("path", ["/project1", "/"])
@pytest.mark.parametrize("off", [False, 0, 0.0, "0", "off", "False", None,
                                 {"mode": "constant", "val": False}])
def test_cooking_is_not_switched_off_on_a_component_that_holds_it(
        world_with_root, monkeypatch, path, off):
    svc, _ = world_with_root
    spy = mock.Mock(return_value=([], [], {}))
    monkeypatch.setattr(svc, "_write_properties", spy)
    r = svc.update_node(path, {"nodeX": 5, "allowCooking": off})
    assert r["success"] is False
    spy.assert_not_called()          # nothing of the call was written, nodeX included
    assert r["error"] == COOKING_REFUSAL.format(target=path)
    assert r.get("protected") == BRIDGE


@pytest.mark.parametrize("on", [True, 1, "1", "on"])
def test_switching_cooking_on_there_is_not_refused(world_with_root, on):
    svc, _ = world_with_root
    for path in ("/project1", "/"):
        assert svc.update_node(path, {"allowCooking": on})["success"] is True


def test_another_parameter_of_a_component_that_holds_it_is_not_refused(world_with_root):
    svc, _ = world_with_root
    assert svc.update_node("/project1", {"nodeX": 5})["success"] is True
    assert svc.update_node("/", {"nodeX": 5})["success"] is True


def test_cooking_off_on_a_component_that_does_not_hold_it_is_not_refused(world_with_root):
    svc, _ = world_with_root
    assert svc.update_node("/project1/noise1", {"allowCooking": False})["success"] is True
    # A name that only starts like the component's does not hold it.
    assert svc.update_node("/project1/mcp_webserver_base2", {"allowCooking": False})["success"] is True


def test_on_the_component_itself_the_older_refusal_still_answers(world_with_root):
    svc, _ = world_with_root
    _refused(svc.update_node(BRIDGE, {"allowCooking": False}), BRIDGE)


def test_cooking_off_is_not_refused_when_no_component_is_found(world_with_root, monkeypatch):
    svc, _ = world_with_root
    monkeypatch.setattr(api.td, "parent", lambda *a: None)
    assert svc.update_node("/project1", {"allowCooking": False})["success"] is True


def test_client_tool_descriptions_say_so():
    spec = importlib.util.spec_from_file_location("td_live_client_protect", _LIVE_PY)
    live = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = live
    spec.loader.exec_module(live)
    for name in ("delete_td_node", "update_td_node_parameters"):
        tool = next(t for t in live.TD_LIVE_TOOLS if t.name == name)
        assert "webserver component" in tool.description, name


def test_client_update_refusal_has_no_check_the_names_hint(monkeypatch):
    import asyncio
    import httpx
    spec = importlib.util.spec_from_file_location("td_live_client_protect2", _LIVE_PY)
    live = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = live
    spec.loader.exec_module(live)

    class _C:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return None

        async def patch(self, endpoint, json=None):
            return httpx.Response(200, json={"success": False, "data": None, "protected": BRIDGE,
                                             "error": "Refused: ... Nothing was changed."})

    monkeypatch.setattr(live, "TDClient", lambda **kw: _C())
    out = asyncio.run(live.update_td_node_parameters({"node_path": BRIDGE, "properties": {"Port": 1}}))
    assert isinstance(out, live.LiveFailure)
    assert "Refused" in out[0].text and "Check the names" not in out[0].text


def test_the_controller_passes_refusal_details_to_the_client():
    """A failed result is re-wrapped by the controller; ``existing`` (ticket 10) and
    ``protected`` (ticket 11) must survive it, or the client cannot tell a refusal
    from a failed write (seen live on port 9982)."""
    import ast
    path = os.path.join(_MODULES_DIR, "mcp", "controllers", "api_controller.py")
    tree = ast.parse(open(path, encoding="utf-8").read())
    keys = next(n.value for n in tree.body if isinstance(n, ast.Assign)
                and getattr(n.targets[0], "id", "") == "_ERROR_DETAIL_KEYS")
    assert {"existing", "protected", "legalName"} <= set(ast.literal_eval(keys))
    src = open(path, encoding="utf-8").read()
    assert "for k in _ERROR_DETAIL_KEYS if k in result" in src


def test_every_detail_of_a_failed_result_reaches_the_client():
    """Ticket 58: every key a webserver module puts beside the error text of a
    failed result (``error_result(text, {...})``) must pass the controller, or
    the client never sees it. The wire refusals' families, inputs and undo report
    and update_node's ``failed`` list were dropped."""
    import ast
    ctl = os.path.join(_MODULES_DIR, "mcp", "controllers", "api_controller.py")
    tree = ast.parse(open(ctl, encoding="utf-8").read())
    keys = next(n.value for n in tree.body if isinstance(n, ast.Assign)
                and getattr(n.targets[0], "id", "") == "_ERROR_DETAIL_KEYS")
    passed = set(ast.literal_eval(keys))
    given = {}
    for root, _dirs, names in os.walk(_MODULES_DIR):
        for name in names:
            if not name.endswith(".py"):
                continue
            path = os.path.join(root, name)
            for n in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
                if (isinstance(n, ast.Call) and len(n.args) > 1
                        and getattr(n.func, "id", getattr(n.func, "attr", "")) == "error_result"
                        and isinstance(n.args[1], ast.Dict)):
                    for k in n.args[1].keys:
                        given.setdefault(k.value, f"{name}:{n.lineno}")
    # errorCategory has its own line in the controller's answer.
    given.pop("errorCategory", None)
    assert {"sourceFamily", "targetFamily", "inputs", "undo", "failed"} <= set(given)
    missing = {k: where for k, where in given.items() if k not in passed}
    assert missing == {}, f"dropped before the client sees them: {missing}"
