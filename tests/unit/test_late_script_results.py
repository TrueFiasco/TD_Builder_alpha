"""A script that finished after the client stopped waiting keeps its result.

``execute_python_script`` waits 120 s and the host may give up sooner, but
TouchDesigner finishes the script either way. The webserver keeps the result and
printed output of the last few scripts under the id the client sent, and
``get_mutation_status(script_id=...)`` hands it over, so a timed-out script is
collected, never run a second time.

Three seams: the service (``api_service.py`` loaded by path with ``td`` stubs, as
``test_exec_python_script_scope.py`` does), the two HTTP handlers, and the live
client driven with a faked HTTP client.
"""
from __future__ import annotations

import asyncio
import builtins
import importlib.util
import json
import os
import re
import sys
import types
from unittest import mock

import httpx
import pytest
from live_fakes import neighbours_of_the_handlers

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES_DIR = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_API_SERVICE_PY = os.path.join(_MODULES_DIR, "mcp", "services", "api_service.py")
_CONTROLLERS = os.path.join(_MODULES_DIR, "mcp", "controllers")
_CLIENT_PY = os.path.join(_REPO_ROOT, "MCP", "live_client", "td_live_client.py")


# ---- the webserver service -------------------------------------------------

def _load_api_service_module():
    if str(_MODULES_DIR) not in sys.path:
        sys.path.append(str(_MODULES_DIR))
    sys.modules.setdefault("td", mock.MagicMock(name="td"))
    sys.modules.setdefault("tdu", mock.MagicMock(name="tdu"))
    spec = importlib.util.spec_from_file_location("td_webserver_api_service_late_scripts",
                                                  _API_SERVICE_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def api_mod():
    return _load_api_service_module()


@pytest.fixture()
def svc(api_mod):
    return api_mod.TouchDesignerApiService()


def _status(svc, **kw):
    r = svc.get_mutation_status(**kw)
    assert r["success"] is True, r.get("error")
    return r["data"]


def test_a_result_is_kept_under_the_id_the_client_sent(svc):
    r = svc.exec_python_script("print('hello')\nresult = 41 + 1", script_id="abc12345")
    assert r["success"] is True, r.get("error")
    kept = _status(svc, script_id="abc12345")["script"]
    assert kept["id"] == "abc12345"
    assert kept["outcome"] == "ok"
    assert kept["result"] == 42
    assert kept["stdout"] == "hello\n"
    assert kept["script_head"].startswith("print('hello')")
    assert kept["started"] and kept["finished"] and kept["seconds"] >= 0
    assert "cut" not in kept


def test_collecting_does_not_run_the_script_again(svc):
    builtins._late_script_runs = 0
    try:
        svc.exec_python_script(
            "import builtins\nbuiltins._late_script_runs += 1\nresult = 'done'",
            script_id="once0001",
        )
        for _ in range(3):
            assert _status(svc, script_id="once0001")["script"]["result"] == "done"
        assert builtins._late_script_runs == 1
    finally:
        del builtins._late_script_runs


def test_plain_status_names_the_last_script_but_leaves_its_output_out(svc):
    svc.exec_python_script("print('x' * 500)\nresult = list(range(50))", script_id="quiet001")
    st = _status(svc)
    assert "script" not in st
    last = st["last_script"]
    assert last["id"] == "quiet001" and last["outcome"] == "ok"
    for payload in ("result", "stdout", "stderr", "error"):
        assert payload not in last
    assert last["stdout_chars"] == 501
    assert last["result_chars"] > 0
    assert st["kept_script_ids"] == ["quiet001"]
    # what the tool answered before this existed is all still there
    for key in ("last_committed_seq", "last_mutation", "api_dirty_since_snapshot",
                "last_snapshot", "restore_point"):
        assert key in st


def test_last_gives_the_newest_script(svc):
    svc.exec_python_script("result = 1", script_id="first001")
    svc.exec_python_script("result = 2", script_id="second01")
    st = _status(svc, script_id="last")
    assert st["script"]["id"] == "second01" and st["script"]["result"] == 2
    assert st["kept_script_ids"] == ["second01", "first001"]


def test_an_unknown_id_says_which_ids_are_kept(svc):
    svc.exec_python_script("result = 1", script_id="first001")
    st = _status(svc, script_id="nope0000")
    assert st["script"] is None
    assert "nope0000" in st["script_note"] and "first001" in st["script_note"]


def test_before_any_script_ran_there_is_nothing_to_collect(svc):
    st = _status(svc)
    assert st["last_script"] is None and st["kept_script_ids"] == []
    st = _status(svc, script_id="last")
    assert st["script"] is None
    assert "No script has run" in st["script_note"]


@pytest.mark.parametrize("bad", [None, "", 123, "x" * 200, "last", "has space", ["a"]])
def test_without_a_usable_id_the_server_makes_one(svc, bad):
    svc.exec_python_script("result = 'kept'", script_id=bad)
    ids = _status(svc)["kept_script_ids"]
    assert len(ids) == 1 and isinstance(ids[0], str) and ids[0] and ids[0] != "last"
    assert ids[0] != bad
    assert _status(svc, script_id=ids[0])["script"]["result"] == "kept"
    assert _status(svc, script_id="last")["script"]["id"] == ids[0]


def test_an_older_client_that_sends_no_id_still_works(svc):
    r = svc.exec_python_script("result = 7")
    assert r["success"] is True and r["data"]["result"] == 7
    assert _status(svc, script_id="last")["script"]["result"] == 7


def test_only_the_last_few_scripts_are_kept(api_mod, svc):
    kept = api_mod.SCRIPT_RESULTS_KEPT
    for i in range(kept + 1):
        svc.exec_python_script(f"result = {i}", script_id=f"run{i:05d}")
    st = _status(svc)
    assert len(st["kept_script_ids"]) == kept
    assert st["kept_script_ids"][0] == f"run{kept:05d}"
    assert "run00000" not in st["kept_script_ids"]
    gone = _status(svc, script_id="run00000")
    assert gone["script"] is None and "run00000" in gone["script_note"]


def test_printed_output_over_the_cap_is_cut_and_says_so(api_mod, svc):
    cap = api_mod.SCRIPT_FIELD_CAPS["stdout"]
    svc.exec_python_script("print('HEAD' + 'x' * 100000 + 'TAIL')", script_id="big00001")
    kept = _status(svc, script_id="big00001")["script"]
    assert kept["cut"]["stdout"]["of"] == 100009
    assert kept["cut"]["stdout"]["kept"] <= cap
    assert kept["stdout"].startswith("HEAD") and kept["stdout"].rstrip().endswith("TAIL")
    assert "left out" in kept["stdout"]
    assert len(kept["stdout"]) < cap + 200
    assert list(_status(svc)["last_script"]["cut"]) == ["stdout"]


def test_a_result_over_the_cap_is_cut_too(api_mod, svc):
    svc.exec_python_script("result = list(range(20000))", script_id="big00002")
    kept = _status(svc, script_id="big00002")["script"]
    assert isinstance(kept["result"], str) and "left out" in kept["result"]
    assert kept["result"].startswith("[0, 1, 2")
    assert kept["cut"]["result"]["of"] > api_mod.SCRIPT_FIELD_CAPS["result"]


def test_a_script_that_raised_is_kept_with_its_error_and_output(svc):
    r = svc.exec_python_script("print('before')\nraise ValueError('boom')", script_id="err00001")
    assert r["success"] is False
    kept = _status(svc, script_id="err00001")["script"]
    assert kept["outcome"] == "error"
    assert "boom" in kept["error"]
    assert kept["stdout"] == "before\n"
    assert kept["result"] is None


@pytest.mark.parametrize("script", ["def broken(:\n  pass", "import time\ntime.sleep(1)"])
def test_a_script_refused_before_it_ran_is_not_kept(svc, script):
    r = svc.exec_python_script(script, script_id="refused1")
    assert r["success"] is False
    assert _status(svc)["kept_script_ids"] == []


def test_the_same_id_twice_keeps_the_later_run(svc):
    svc.exec_python_script("result = 1", script_id="same0001")
    svc.exec_python_script("result = 2", script_id="same0001")
    st = _status(svc, script_id="same0001")
    assert st["script"]["result"] == 2 and st["kept_script_ids"] == ["same0001"]


def test_the_kept_record_carries_the_receipt_number(svc):
    r = svc.exec_python_script("result = 1", script_id="seq00001")
    assert _status(svc, script_id="seq00001")["script"]["mutation_seq"] == r["data"]["mutation_seq"]


# ---- the two HTTP handlers --------------------------------------------------

def _load_handlers(file_name):
    if str(_MODULES_DIR) not in sys.path:
        sys.path.append(str(_MODULES_DIR))
    sys.modules.setdefault("td", mock.MagicMock(name="td"))
    sys.modules.setdefault("tdu", mock.MagicMock(name="tdu"))
    if "mcp.services" not in sys.modules:
        sys.modules["mcp.services"] = types.ModuleType("mcp.services")
    if "mcp.services.api_service" not in sys.modules:
        stub = types.ModuleType("mcp.services.api_service")
        stub.api_service = mock.MagicMock(name="api_service")
        sys.modules["mcp.services.api_service"] = stub
    neighbours_of_the_handlers()
    spec = importlib.util.spec_from_file_location(
        "td_webserver_late_scripts_" + file_name[:-3], os.path.join(_CONTROLLERS, file_name))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_script_handler_passes_the_id_from_the_body():
    handlers = _load_handlers("generated_handlers.py")
    with mock.patch.object(handlers, "api_service") as fake:
        fake.exec_python_script.return_value = {"success": True, "data": {}}
        handlers.exec_python_script(body=json.dumps({"script": "result = 1", "script_id": "abc12345"}))
        fake.exec_python_script.assert_called_once_with(
            "result = 1", script_id="abc12345", unsaved_work_is_lost=None)
        fake.exec_python_script.reset_mock()
        handlers.exec_python_script(body=json.dumps({"script": "result = 1"}))
        fake.exec_python_script.assert_called_once_with(
            "result = 1", script_id=None, unsaved_work_is_lost=None)


def test_the_status_handler_passes_the_id_from_the_query():
    handlers = _load_handlers("session_handlers.py")
    with mock.patch.object(handlers, "api_service") as fake:
        fake.get_mutation_status.return_value = {"success": True, "data": {}}
        handlers.getMutationStatus(script_id="abc12345")
        fake.get_mutation_status.assert_called_once_with(script_id="abc12345")
        fake.get_mutation_status.reset_mock()
        handlers.getMutationStatus()
        fake.get_mutation_status.assert_called_once_with(script_id=None)


# ---- the live client --------------------------------------------------------

def _load_client():
    spec = importlib.util.spec_from_file_location("td_live_client_late_scripts", _CLIENT_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


live = _load_client()


class _Client:
    """A faked HTTP client that records what was sent and answers as told."""

    def __init__(self, behaviour, log):
        self.behaviour, self.log = behaviour, log

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def get(self, endpoint, params=None):
        self.log.append(("GET", endpoint, params))
        return self._go()

    async def post(self, endpoint, json=None):
        self.log.append(("POST", endpoint, json))
        return self._go()

    def _go(self):
        if isinstance(self.behaviour, Exception):
            raise self.behaviour
        return self.behaviour


def _fake(monkeypatch, behaviour, made=None):
    log = []

    def make(**kw):
        if made is not None:
            made.append(kw)
        return _Client(behaviour, log)

    monkeypatch.setattr(live, "TDClient", make)
    return log


def _ok(data):
    return httpx.Response(200, json={"success": True, "data": data, "error": None})


def _run(coro):
    return asyncio.run(coro)


_TODAY = {
    "last_committed_seq": 4,
    "last_mutation": {"seq": 4, "tool": "exec_python_script", "target": "<script>",
                      "timestamp": "2026-12-18T10:00:00", "outcome": "ok"},
    "api_dirty_since_snapshot": True,
    "last_snapshot": None,
    "restore_point": {"status": "ok"},
}

_KEPT = {
    "id": "abc12345", "script_head": "result = heavy_read()", "started": "2026-12-18T10:00:00",
    "finished": "2026-12-18T10:02:33", "seconds": 153.2, "outcome": "ok", "mutation_seq": 4,
    "result": {"rows": 12000}, "stdout": "reading...\ndone\n", "stderr": "", "error": None,
}


def test_the_script_tool_sends_a_fresh_id_with_each_script(monkeypatch):
    log = _fake(monkeypatch, _ok({"result": 1, "stdout": "", "stderr": ""}))
    _run(live.execute_python_script({"script": "result = 1"}))
    _run(live.execute_python_script({"script": "result = 1"}))
    sent = [body for _m, _e, body in log]
    assert all(body["script"] == "result = 1" for body in sent)
    ids = [body["script_id"] for body in sent]
    assert all(re.fullmatch(r"[0-9a-f]{8}", i) for i in ids)
    assert ids[0] != ids[1]


def test_a_script_timeout_names_the_id_and_says_not_to_run_it_again(monkeypatch):
    log = _fake(monkeypatch, httpx.ReadTimeout(""))
    out = _run(live.execute_python_script({"script": "result = 1"}))[0].text
    script_id = log[0][2]["script_id"]
    assert "may still be running" in out
    assert "Do not run it again" in out
    assert f'get_mutation_status(script_id="{script_id}")' in out


def test_a_method_call_timeout_keeps_the_sentence_it_had():
    msg = live._exception_message(httpx.ReadTimeout(""), read_timeout=20.0, script=True)
    assert msg.endswith(" The script may still be running or may have finished. Call "
                        "`get_mutation_status` before running it again.")
    assert "script_id" not in msg


@pytest.mark.parametrize("verdict", ["closed", "gone"])
def test_no_collect_advice_after_touchdesigner_closed(verdict):
    d = live.td_stall_probe.Diagnosis(verdict=verdict, sentence="Gone.", signals={})
    msg = live._exception_message(httpx.ReadTimeout(""), read_timeout=120.0, script=True,
                                  diagnosis=d, script_id="abc12345")
    assert "get_mutation_status" not in msg and "abc12345" not in msg


def test_status_without_an_id_is_the_plain_answer_it_always_was(monkeypatch):
    log = _fake(monkeypatch, _ok(_TODAY))
    out = _run(live.get_mutation_status({}))[0].text
    assert out == json.dumps(_TODAY, indent=2)
    assert log == [("GET", "/api/td/server/mutation_status", None)]


def test_status_with_an_id_asks_for_it_and_shows_the_kept_script(monkeypatch):
    log = _fake(monkeypatch, _ok(dict(_TODAY, script=_KEPT, kept_script_ids=["abc12345"])))
    out = _run(live.get_mutation_status({"script_id": "abc12345"}))[0].text
    assert log == [("GET", "/api/td/server/mutation_status", {"script_id": "abc12345"})]
    assert out.startswith("## Kept script result")
    assert "abc12345" in out and "result = heavy_read()" in out
    assert "153.2 s" in out and "outcome ok" in out
    assert "{'rows': 12000}" in out or '{"rows": 12000}' in out
    assert "reading...\ndone" in out
    assert '"last_committed_seq": 4' in out          # the status still follows
    assert '"stdout"' not in out                      # ...without the script a second time


def test_collecting_waits_as_long_as_the_script_tool_does(monkeypatch):
    # The collect request stands in line behind a script that is still running.
    made = []
    _fake(monkeypatch, httpx.ReadTimeout(""), made)
    out = _run(live.get_mutation_status({"script_id": "abc12345"}))[0].text
    assert made == [{"read_timeout": 120.0}]
    assert "did not answer in 120 s" in out
    made.clear()
    out = _run(live.get_mutation_status({}))[0].text
    assert made == [{"read_timeout": 20.0}]
    assert "did not answer in 20 s" in out


def test_a_kept_script_that_failed_shows_its_error(monkeypatch):
    failed = dict(_KEPT, outcome="error", result=None, stdout="before\n",
                  error="Script execution failed: boom")
    _fake(monkeypatch, _ok(dict(_TODAY, script=failed)))
    out = _run(live.get_mutation_status({"script_id": "last"}))[0].text
    assert "outcome error" in out and "Script execution failed: boom" in out and "before" in out


def test_a_cut_kept_script_says_what_was_cut(monkeypatch):
    cut = dict(_KEPT, cut={"stdout": {"kept": 32000, "of": 100009}})
    _fake(monkeypatch, _ok(dict(_TODAY, script=cut)))
    out = _run(live.get_mutation_status({"script_id": "last"}))[0].text
    assert "stdout" in out and "32000 of 100009" in out


def test_an_unknown_id_shows_the_servers_note(monkeypatch):
    note = "No result is kept under id 'nope0000'. Kept ids, newest first: first001."
    _fake(monkeypatch, _ok(dict(_TODAY, script=None, script_note=note)))
    out = _run(live.get_mutation_status({"script_id": "nope0000"}))[0].text
    assert out.startswith(note)
    assert '"last_committed_seq": 4' in out and "script_note" not in out


def test_an_older_component_says_it_keeps_no_results_then_answers_as_before(monkeypatch):
    _fake(monkeypatch, _ok(_TODAY))
    out = _run(live.get_mutation_status({"script_id": "abc12345"}))[0].text
    first, rest = out.split("\n\n", 1)
    assert "keeps no script results" in first and "1.14.0" in first
    assert rest == json.dumps(_TODAY, indent=2)


def test_a_long_kept_result_stays_inside_the_answer_budget(monkeypatch):
    big = dict(_KEPT, stdout="y" * 60000)
    _fake(monkeypatch, _ok(dict(_TODAY, script=big)))
    out = _run(live.get_mutation_status({"script_id": "last"}))[0].text
    assert len(out.encode("utf-8")) <= live._answer_budget("TD_ANSWER_MAX_BYTES", 24576) + 600
    assert out.startswith("## Kept script result")


def _tool(name):
    return live._TOOLS_BY_NAME[name]


def test_the_status_tool_takes_a_script_id():
    tool = _tool("get_mutation_status")
    assert tool.inputSchema["properties"]["script_id"]["type"] == "string"
    assert "script_id" not in tool.inputSchema.get("required", [])
    assert "last" in tool.description and "not run" in tool.description
    assert live.check_arguments("get_mutation_status", {"script_id": "abc12345"}) == (
        {"script_id": "abc12345"}, None, None)


def test_the_script_tool_says_what_to_do_when_the_call_is_cut_off():
    # The host may give up before our own 120 s message, so the description itself
    # has to carry the advice.
    desc = _tool("execute_python_script").description
    assert 'get_mutation_status(script_id="last")' in desc
    assert "do not run it again" in desc.lower()
