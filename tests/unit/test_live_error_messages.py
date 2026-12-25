"""Live tools must say WHY TouchDesigner did not answer (never an empty ``Error:``),
and ``capture_top_output`` must take a whole number like ``capture_op_viewer``.

Seams: the two helpers (``_exception_message`` / ``_status_message``), a real
handler driven with a faked HTTP client, and the tool schema.
"""
from __future__ import annotations

import ast
import asyncio
import importlib.util
import os
import sys

import httpx
import pytest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_PY = os.path.join(_REPO_ROOT, "MCP", "live_client", "td_live_client.py")


def _load():
    spec = importlib.util.spec_from_file_location("td_live_client_errs", _PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


live = _load()


def _resp(status, text="", json_body=None):
    if json_body is not None:
        return httpx.Response(status, json=json_body)
    return httpx.Response(status, text=text)


# ---- exceptions ------------------------------------------------------------

def test_read_timeout_names_the_state_and_class_and_never_is_empty():
    msg = live._exception_message(httpx.ReadTimeout(""), read_timeout=20.0)
    assert "ReadTimeout" in msg
    assert "accepted the connection but did not answer in 20 s" in msg
    assert "dialog" in msg and "minimized" in msg and "cooking" in msg
    assert "Do not retry in a loop" in msg
    assert "get_mutation_status" not in msg


def test_script_timeout_points_at_get_mutation_status():
    msg = live._exception_message(httpx.ReadTimeout(""), read_timeout=60.0, script=True)
    assert "did not answer in 60 s" in msg
    assert "may still be running" in msg
    assert "get_mutation_status" in msg


def test_connect_error_keeps_the_not_running_text():
    msg = live._exception_message(httpx.ConnectError("refused"))
    assert msg == live._connection_error_message()


def test_unknown_exception_with_empty_message_still_has_class_name():
    msg = live._exception_message(RuntimeError(""))
    assert "RuntimeError" in msg
    assert msg.strip() != "Error:"


# ---- statuses --------------------------------------------------------------

def test_401_names_both_causes():
    """The token first: cooking was the reason in 2025.32820 only."""
    msg = live._status_message(_resp(401))
    assert "401" in msg and "token" in msg.lower() and "cooking" in msg.lower()
    assert msg.index("token") < msg.index("2025.32820") < msg.index("cooking")


def test_404_without_a_json_body_means_modules_not_found():
    msg = live._status_message(_resp(404))
    assert "404" in msg
    assert "modules" in msg and ".tox" in msg


def test_404_with_a_real_error_body_is_passed_through():
    msg = live._status_message(_resp(404, json_body={"success": False, "error": "Operator not found: /x"}))
    assert "404" in msg and "Operator not found: /x" in msg
    assert "modules" not in msg


def test_500_has_status_and_body():
    msg = live._status_message(_resp(500, text="boom"))
    assert "500" in msg and "boom" in msg


def test_non_200_with_empty_body_is_not_empty():
    msg = live._status_message(_resp(503))
    assert "503" in msg


# ---- through a real handler ------------------------------------------------

class _FakeClient:
    def __init__(self, behaviour):
        self.behaviour = behaviour

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def get(self, *a, **k):
        return self._go()

    post = patch = delete = get

    def _go(self):
        if isinstance(self.behaviour, Exception):
            raise self.behaviour
        return self.behaviour


def _run(coro):
    return asyncio.run(coro)


def test_get_td_info_read_timeout_is_a_sentence(monkeypatch):
    monkeypatch.setattr(live, "TDClient", lambda **kw: _FakeClient(httpx.ReadTimeout("")))
    out = _run(live.get_td_info({}))[0].text
    assert "ReadTimeout" in out and "did not answer in 5 s" in out


def test_execute_python_script_timeout_mentions_mutation_status(monkeypatch):
    monkeypatch.setattr(live, "TDClient", lambda **kw: _FakeClient(httpx.ReadTimeout("")))
    out = _run(live.execute_python_script({"script": "pass"}))[0].text
    assert "get_mutation_status" in out


def test_handler_non_200_includes_status_code(monkeypatch):
    monkeypatch.setattr(live, "TDClient", lambda **kw: _FakeClient(_resp(401)))
    out = _run(live.get_td_info({}))[0].text
    assert "401" in out


def test_no_handler_formats_a_bare_str_of_the_exception():
    tree = ast.parse(open(_PY, encoding="utf-8").read())
    offenders = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.name:
            for sub in ast.walk(node):
                if (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name)
                        and sub.func.id == "str" and sub.args
                        and isinstance(sub.args[0], ast.Name) and sub.args[0].id == node.name):
                    offenders.append(sub.lineno)
    assert not offenders, f"bare str(exception) at lines {offenders}"


# ---- capture_top_output size ----------------------------------------------

def _tool(name):
    return next(t for t in live.TD_LIVE_TOOLS if t.name == name)


@pytest.mark.parametrize("value,sent", [
    (640, "640"), ("original", "original"), ("256", "256"), ("512", "512"), ("1024", "1024"),
    (1024, "1024"),
])
def test_capture_top_output_accepts_number_and_old_strings(monkeypatch, value, sent):
    captured = {}

    class C(_FakeClient):
        async def post(self, endpoint, json=None):
            captured.update(json)
            return _resp(200, json_body={"success": False, "error": "x"})

    monkeypatch.setattr(live, "TDClient", lambda **kw: C(None))
    _run(live.capture_top_output({"operator_path": "/a", "resolution": value}))
    assert captured["resolution"] == sent


def test_capture_top_output_rejects_nonsense_in_words(monkeypatch):
    monkeypatch.setattr(live, "TDClient", lambda **kw: _FakeClient(None))
    for bad in ("640x400", 0, -5, True, 2.5, "huge"):
        out = _run(live.capture_top_output({"operator_path": "/a", "resolution": bad}))[0].text
        assert "resolution" in out and "original" in out, bad


def test_capture_top_output_schema_admits_integer_and_original():
    schema = _tool("capture_top_output").inputSchema["properties"]["resolution"]
    kinds = {b.get("type") for b in schema["anyOf"]}
    assert "integer" in kinds
    assert any("original" in b.get("enum", []) for b in schema["anyOf"])


# ---- ticket 09: the stall check names the reason ----------------------------

probe = live.td_stall_probe
_TODAY_TIMEOUT = (
    "Error (ReadTimeout): TouchDesigner accepted the connection but did not answer "
    "in 20 s. Its main thread is busy, a dialog is open, the window is minimized, or "
    "cooking is switched off. Do not retry in a loop."
)


def _diag(verdict, sentence):
    return probe.Diagnosis(verdict=verdict, sentence=sentence, signals={})


class _Recorder:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls, self.threads = result, error, [], []

    def __call__(self, url, stage="timeout", **kw):
        import threading
        self.calls.append((url, stage))
        self.threads.append(threading.current_thread() is threading.main_thread())
        if self.error:
            raise self.error
        return self.result


def test_no_diagnosis_keeps_todays_timeout_text_exactly():
    assert live._exception_message(httpx.ReadTimeout(""), read_timeout=20.0) == _TODAY_TIMEOUT


def test_timeout_with_a_verdict_replaces_the_four_guesses():
    d = _diag("minimized", "The TouchDesigner window is minimized.")
    msg = live._exception_message(httpx.ReadTimeout(""), read_timeout=20.0, diagnosis=d)
    assert msg.startswith("Error (ReadTimeout): TouchDesigner accepted the connection but did "
                          "not answer in 20 s. The TouchDesigner window is minimized.")
    assert "a dialog is open" not in msg
    assert msg.endswith("Do not retry in a loop.")


def test_script_timeout_with_a_verdict_keeps_the_mutation_status_line():
    d = _diag("busy", "Busy.")
    msg = live._exception_message(httpx.ReadTimeout(""), read_timeout=120.0, script=True,
                                  diagnosis=d)
    assert "Busy. Do not retry in a loop. The script may still be running" in msg
    assert "get_mutation_status" in msg


def test_cannot_look_keeps_the_four_guesses_and_adds_the_reason():
    d = _diag("cannot_look", "(Could not look at TouchDesigner from here: not Windows.)")
    msg = live._exception_message(httpx.ReadTimeout(""), read_timeout=20.0, diagnosis=d)
    assert "a dialog is open, the window is minimized, or cooking is switched off. " \
           "(Could not look at TouchDesigner from here: not Windows.) Do not retry in a loop." in msg


def test_refused_keeps_todays_text_byte_for_byte_at_the_start():
    d = _diag("not_running", "No TouchDesigner process is running.")
    msg = live._exception_message(httpx.ConnectError("refused"), diagnosis=d)
    assert msg.startswith(live._connection_error_message())
    assert msg.endswith("No TouchDesigner process is running.")


def test_lost_connection_with_the_process_gone_says_so():
    d = _diag("closed", "TouchDesigner closed or crashed during the call, so unsaved work "
                        "may be lost. Ask the user to reopen the project.")
    msg = live._exception_message(httpx.RemoteProtocolError("Server disconnected"), diagnosis=d)
    assert "RemoteProtocolError" in msg and "lost during the call" in msg
    assert "closed or crashed during the call" in msg and msg.endswith("Do not retry in a loop.")


def test_lost_connection_without_a_diagnosis_keeps_todays_text():
    exc = httpx.ReadError("connection reset")
    assert live._exception_message(exc) == "Error (ReadError): connection reset"


def test_healthy_answer_runs_no_check(monkeypatch):
    rec = _Recorder(result=_diag("busy", "x"))
    monkeypatch.setattr(probe, "diagnose", rec)
    ok = _resp(200, json_body={"success": True, "data": {"server": "TD", "version": "1"}})
    monkeypatch.setattr(live, "TDClient", lambda **kw: _FakeClient(ok))
    out = _run(live.get_td_info({}))[0].text
    assert "TouchDesigner Info" in out
    assert rec.calls == []


def test_a_failing_check_still_gives_todays_message(monkeypatch):
    monkeypatch.setattr(probe, "diagnose", _Recorder(error=RuntimeError("probe broke")))
    monkeypatch.setattr(live, "TDClient", lambda **kw: _FakeClient(httpx.ReadTimeout("")))
    out = _run(live.get_td_info({}))[0].text
    assert out == live._exception_message(httpx.ReadTimeout(""), read_timeout=5.0)
    monkeypatch.setattr(live, "TDClient", lambda **kw: _FakeClient(httpx.ConnectError("x")))
    assert _run(live.get_td_info({}))[0].text == live._connection_error_message()


def test_timeout_runs_the_check_off_the_event_loop_with_the_right_stage(monkeypatch):
    rec = _Recorder(result=_diag("minimized", "The TouchDesigner window is minimized."))
    monkeypatch.setattr(probe, "diagnose", rec)
    monkeypatch.setattr(live, "TDClient", lambda **kw: _FakeClient(httpx.ReadTimeout("")))
    out = _run(live.get_td_nodes({"parent_path": "/"}))[0].text
    assert "The TouchDesigner window is minimized." in out
    assert rec.calls == [(live.TD_API_URL, "timeout")]
    assert rec.threads == [False]


@pytest.mark.parametrize("exc,stage", [
    (httpx.ConnectError("refused"), "refused"),
    (httpx.ConnectTimeout(""), "connect"),
    (httpx.RemoteProtocolError("gone"), "lost"),
    (httpx.ReadError("reset"), "lost"),
])
def test_each_failure_runs_the_check_once_with_its_stage(monkeypatch, exc, stage):
    rec = _Recorder(result=_diag("unknown", "Unknown."))
    monkeypatch.setattr(probe, "diagnose", rec)
    monkeypatch.setattr(live, "TDClient", lambda **kw: _FakeClient(exc))
    _run(live.get_td_info({}))
    assert rec.calls == [(live.TD_API_URL, stage)]


def test_an_ordinary_error_runs_no_check(monkeypatch):
    rec = _Recorder(result=_diag("unknown", "Unknown."))
    monkeypatch.setattr(probe, "diagnose", rec)
    monkeypatch.setattr(live, "TDClient", lambda **kw: _FakeClient(ValueError("bad json")))
    _run(live.get_td_info({}))
    assert rec.calls == []


def test_get_td_info_waits_only_5_s(monkeypatch):
    seen = {}

    def make(**kw):
        seen.update(kw)
        return _FakeClient(httpx.ReadTimeout(""))

    monkeypatch.setattr(live, "TDClient", make)
    _run(live.get_td_info({}))
    assert seen.get("read_timeout") == 5.0


def test_every_handler_goes_through_the_one_awaiting_helper():
    tree = ast.parse(open(_PY, encoding="utf-8").read())
    offenders = []
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.AsyncFunctionDef) or fn.name == "_failure_message":
            continue
        for node in ast.walk(fn):
            if isinstance(node, ast.ExceptHandler):
                for sub in ast.walk(node):
                    if (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name)
                            and sub.func.id in ("_exception_message", "_connection_error_message")):
                        offenders.append(f"{fn.name}:{sub.lineno}")
    assert not offenders, offenders


def test_get_td_info_description_says_to_call_it_once_after_a_timeout():
    desc = _tool("get_td_info").description
    assert "timeout" in desc and "once" in desc


@pytest.mark.parametrize("verdict", ["closed", "gone"])
def test_script_line_is_not_added_after_a_crash(verdict):
    d = _diag(verdict, "Gone.")
    for exc in (httpx.ReadTimeout(""), httpx.RemoteProtocolError("x")):
        msg = live._exception_message(exc, read_timeout=120.0, script=True, diagnosis=d)
        assert "get_mutation_status" not in msg and "may still be running" not in msg
        assert msg.endswith("Gone. Do not retry in a loop.")


def test_script_line_stays_for_a_lost_connection_that_is_not_a_crash():
    d = _diag("dropped", "Dropped.")
    msg = live._exception_message(httpx.RemoteProtocolError("x"), read_timeout=120.0, script=True,
                                  diagnosis=d)
    assert "get_mutation_status" in msg


def test_connect_timeout_with_a_verdict_is_not_during_the_call():
    d = _diag("not_listening", "Nothing listens.")
    msg = live._exception_message(httpx.ConnectTimeout(""), diagnosis=d)
    assert "could not open a connection" in msg and "during the call" not in msg
    assert msg.endswith("Nothing listens. Do not retry in a loop.")


# ---- ticket 194: an edit without an answer may still be carried out ---------

_EDIT_CALLS = {
    "create_td_node": {"parent_path": "/project1", "node_type": "noiseTOP"},
    "update_td_node_parameters": {"node_path": "/project1/n", "properties": {"seed": 2}},
    "delete_td_node": {"node_path": "/project1/n"},
    "wire_td_node": {"node_path": "/project1/n", "source_path": "m"},
    "save_td_project": {},
}
_SCRIPT_CALLS = {
    "execute_python_script": {"script": "result = 1"},
    "exec_node_method": {"node_path": "/project1/n", "method": "cook"},
}


def _without_an_answer(monkeypatch, tool, arguments, exc, diagnosis=None):
    async def fails(self, *args, **kwargs):
        raise exc
    for method in ("get", "post", "patch", "delete"):
        monkeypatch.setattr(live.TDClient, method, fails)
    monkeypatch.setattr(live.td_stall_probe, "diagnose", lambda *a, **k: diagnosis)
    return _run(live.TD_LIVE_HANDLERS[tool](arguments))[0].text


@pytest.mark.parametrize("tool", sorted(_EDIT_CALLS))
def test_a_time_out_of_an_edit_says_it_may_still_be_carried_out(monkeypatch, tool):
    text = _without_an_answer(monkeypatch, tool, _EDIT_CALLS[tool], httpx.ReadTimeout(""))
    assert "may still be carried out" in text
    assert "`get_mutation_status` tells whether it was" in text
    assert "script" not in text
    # what get_mutation_status has on a save stands under another name than an edit
    field = "last_snapshot" if tool == "save_td_project" else "last_mutation"
    assert f"`{field}`" in text


def test_every_tool_that_writes_has_one_of_the_two_sentences(monkeypatch):
    writes = {row.name for row in live.LIVE_TOOLS if row.risk != "READ_ONLY"}
    assert writes == set(_EDIT_CALLS) | set(_SCRIPT_CALLS)


@pytest.mark.parametrize("tool", sorted(_SCRIPT_CALLS))
def test_the_sentence_for_scripts_is_the_one_it_was(monkeypatch, tool):
    monkeypatch.setattr(live.secrets, "token_hex", lambda n=4: "5c1d0a7e")
    text = _without_an_answer(monkeypatch, tool, _SCRIPT_CALLS[tool], httpx.ReadTimeout(""))
    assert text.endswith({
        "execute_python_script":
            " The script may still be running or may have finished. Do not run it again: once "
            "TouchDesigner answers, `get_mutation_status(script_id=\"5c1d0a7e\")` returns its "
            "result and printed output.",
        "exec_node_method":
            " The script may still be running or may have finished. Call `get_mutation_status` "
            "before running it again."}[tool])
    assert "carried out" not in text


def test_a_read_that_timed_out_says_nothing_about_an_edit(monkeypatch):
    text = _without_an_answer(monkeypatch, "get_td_nodes", {"parent_path": "/project1"},
                              httpx.ReadTimeout(""))
    assert "carried out" not in text and "get_mutation_status" not in text


@pytest.mark.parametrize("exc", [httpx.ConnectTimeout(""), httpx.ConnectError("refused")])
def test_an_edit_that_never_went_out_is_not_said_to_be_on_its_way(monkeypatch, exc):
    text = _without_an_answer(monkeypatch, "create_td_node", _EDIT_CALLS["create_td_node"], exc)
    assert "carried out" not in text


@pytest.mark.parametrize("verdict,said", [("busy", True), ("closed", False), ("gone", False)])
def test_nothing_is_carried_out_by_a_touchdesigner_that_is_gone(monkeypatch, verdict, said):
    for exc in (httpx.ReadTimeout(""), httpx.RemoteProtocolError("dropped")):
        text = _without_an_answer(monkeypatch, "delete_td_node", _EDIT_CALLS["delete_td_node"],
                                  exc, diagnosis=_diag(verdict, "Said."))
        assert ("may still be carried out" in text) is said, type(exc).__name__
