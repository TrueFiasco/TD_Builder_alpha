"""Live tools tell the caller when a call failed or an argument was ignored.

Two defects, both client side (the webserver component is unchanged):

* Every live answer was an MCP success, also when the script raised inside
  TouchDesigner, when TouchDesigner did not answer, or when the request was
  refused. A failure is now an MCP error result (``isError: true``) with the same
  text. The flag is carried as a value (``LiveFailure``) from where the failure is
  known, never read from the words of the answer.
* ``create_td_node(name=...)`` made an auto-named node with no word, because an
  argument a live tool does not know was dropped silently. ``name`` is now taken
  for ``node_name``, and every live tool refuses (or, when read-only, reports) an
  unknown argument name with the nearest real one.

Seam: the MCP library's own ``tools/call`` handler of the live server, with a fake
HTTP client in place of TouchDesigner.
"""
from __future__ import annotations

import asyncio

import httpx
import pytest
from mcp import types


class _FakeClient:
    """Stands in for TDClient: records each request, answers with ``reply``."""

    def __init__(self, reply, sent):
        self.reply = reply
        self.sent = sent

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def _go(self, endpoint, **kw):
        self.sent.append((endpoint, kw))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    async def get(self, endpoint, params=None):
        return await self._go(endpoint, params=params)

    async def post(self, endpoint, json=None):
        return await self._go(endpoint, json=json)

    async def patch(self, endpoint, json=None):
        return await self._go(endpoint, json=json)

    async def delete(self, endpoint, params=None):
        return await self._go(endpoint, params=params)


def _created(sent):
    """The body of the create request. The error check after an edit also reads the
    component before it (a GET), so the create is not always the first request."""
    return next(kw["json"] for endpoint, kw in sent
                if endpoint == "/api/nodes" and kw.get("json") is not None)


@pytest.fixture
def live(live_server, monkeypatch):
    """Call a live tool through the MCP library's tools/call handler.

    ``live(tool, args, reply)`` returns (isError, text, requests sent to TD).
    """
    client = live_server.td_live_client
    # The stall check would look at the real port; it is not under test here.
    monkeypatch.setattr(client.td_stall_probe, "diagnose", lambda *a, **k: None)
    handler = live_server.app.request_handlers[types.CallToolRequest]

    def call(tool, args, reply=None):
        sent = []
        monkeypatch.setattr(client, "TDClient", lambda **kw: _FakeClient(reply, sent))
        req = types.CallToolRequest(
            method="tools/call",
            params=types.CallToolRequestParams(name=tool, arguments=args),
        )
        result = asyncio.run(handler(req)).root
        text = "\n".join(c.text for c in result.content if c.type == "text")
        return result.isError, text, sent

    return call


def _ok(data):
    return httpx.Response(200, json={"success": True, "data": data, "error": None})


def _refused(error):
    return httpx.Response(200, json={"success": False, "data": None, "error": error,
                                     "errorCategory": "validation"})


# ---- BRD15: failures are MCP errors, text unchanged --------------------------

RAISED = ("Script execution failed: Cannot cast value to a numeric object.\n"
          "--- stdout captured before failure ---\nstep 1 done\n")


def test_script_that_raised_is_an_error_and_keeps_its_text(live):
    is_error, text, _ = live("execute_python_script", {"script": "x"}, _refused(RAISED))
    assert is_error is True
    assert text == f"Failed: {RAISED}"


def test_script_refused_before_running_is_an_error(live):
    is_error, text, _ = live("execute_python_script", {"script": "import time"},
                             _refused("time.sleep() is not allowed in execute_python_script"))
    assert is_error is True
    assert "time.sleep() is not allowed" in text


def test_script_that_printed_error_words_but_ran_is_not_an_error(live):
    printed = "Error: none\nTraceback (most recent call last): only printed\nFailed: no"
    is_error, text, _ = live("execute_python_script", {"script": "print()"},
                             _ok({"result": None, "stdout": printed, "stderr": ""}))
    assert is_error is False
    assert printed in text


@pytest.mark.parametrize("reply, words", [
    (httpx.ConnectError("refused"), "TouchDesigner not running"),
    (httpx.ReadTimeout(""), "did not answer"),
    (httpx.Response(401), "TD Error (401)"),
    (httpx.Response(500, text="boom"), "TD Error (500): boom"),
    (httpx.Response(403, text="read-only"), "TD Error (403)"),
])
def test_unanswered_or_refused_requests_are_errors(live, reply, words):
    is_error, text, _ = live("get_td_info", {}, reply)
    assert is_error is True
    assert words in text


def test_unknown_node_is_an_error(live):
    is_error, text, _ = live("get_td_node_parameters", {"node_path": "/nope"},
                             _refused("Node not found at path: /nope"))
    assert is_error is True
    assert text == "Failed: Node not found at path: /nope"


def test_capture_failure_is_an_error(live):
    is_error, text, _ = live("capture_top_output", {"operator_path": "/x"},
                             _refused("Operator not found"))
    assert is_error is True
    assert text == "Capture failed: Operator not found"


def test_a_report_of_errors_in_the_project_is_not_an_error(live):
    errors = {"errors": [{"severity": "error", "source": "/a", "frame": 1,
                          "message": "bad"}], "total_count": 1}
    is_error, text, _ = live("get_cook_errors", {}, _ok(errors))
    assert is_error is False and "bad" in text
    glsl = {"node_path": "/g", "op_type": "glslTOP", "is_glsl": True, "ok": False,
            "compiler_errors": ["ERROR: 0:3: syntax error"]}
    is_error, text, _ = live("get_glsl_status", {"node_path": "/g"}, _ok(glsl))
    assert is_error is False and "GLSL COMPILE FAILED" in text
    node_errors = {"nodePath": "/g", "errors": [{"message": "x"}], "errorCount": 1}
    is_error, _, _ = live("get_td_node_errors", {"node_path": "/g"}, _ok(node_errors))
    assert is_error is False


def test_an_empty_list_is_not_an_error(live):
    nodes = {"nodes": [], "returnedCount": 0, "totalCount": 0, "truncated": False}
    is_error, text, _ = live("get_td_nodes", {"parent_path": "/x"}, _ok(nodes))
    assert is_error is False
    assert "_0 of 0 node(s) shown._" in text


def test_partly_done_update_is_an_error_that_says_what_landed(live):
    data = {"path": "/n", "updated": ["amp"],
            "failed": [{"name": "ampp", "reason": "Property not found on node"}]}
    is_error, text, _ = live("update_td_node_parameters",
                             {"node_path": "/n", "properties": {"amp": 1, "ampp": 2}},
                             _ok(data))
    assert is_error is True
    assert "PARTLY DONE on /n: 1 of 2 parameters set (amp)" in text
    assert "ampp: Property not found on node" in text


def test_full_update_is_not_an_error(live):
    is_error, text, _ = live("update_td_node_parameters",
                             {"node_path": "/n", "properties": {"amp": 1}},
                             _ok({"path": "/n", "updated": ["amp"], "failed": []}))
    assert is_error is False
    assert text.startswith("Updated 1 parameters")


def test_update_that_set_nothing_names_what_was_asked(live):
    is_error, text, _ = live("update_td_node_parameters",
                             {"node_path": "/n", "properties": {"ampp": 1}},
                             _refused("Failed to update any properties"))
    assert is_error is True
    assert "Nothing was set on /n (asked: ampp)" in text


def test_failure_text_is_the_handlers_text_byte_for_byte(live_server, live):
    """The MCP error carries exactly what the handler wrote (no wrapping, no cut)."""
    long_error = "Script execution failed: " + "y" * 30000
    _, text, _ = live("execute_python_script", {"script": "x"}, _refused(long_error))
    direct = asyncio.run(live_server.td_live_client.execute_python_script({"script": "x"}))
    assert isinstance(direct, live_server.td_live_client.LiveFailure)
    assert text == direct[0].text


def test_unknown_tool_is_an_error(live):
    is_error, text, _ = live("no_such_tool", {})
    assert is_error is True
    assert "Unknown live tool: no_such_tool" in text


# ---- BRD13: argument names ---------------------------------------------------

_CREATED = {"name": "shipstate_apply", "type": "chopexecuteDAT",
            "path": "/p/shipstate_apply", "nodeX": 0, "nodeY": 0, "placed": False}


def test_create_takes_name_as_node_name(live):
    is_error, text, sent = live("create_td_node", {
        "parent_path": "/p", "node_type": "chopexecuteDAT", "name": "shipstate_apply"},
        _ok(_CREATED))
    assert is_error is False
    assert _created(sent)["nodeName"] == "shipstate_apply"
    assert "Created node: shipstate_apply" in text


def test_create_with_two_different_names_is_refused_and_sends_nothing(live):
    is_error, text, sent = live("create_td_node", {
        "parent_path": "/p", "node_type": "chopexecuteDAT",
        "name": "a", "node_name": "b"}, _ok(_CREATED))
    assert is_error is True and sent == []
    assert "name='a'" in text and "node_name='b'" in text and "Pass only node_name" in text


def test_create_with_the_same_name_twice_is_fine(live):
    is_error, _, sent = live("create_td_node", {
        "parent_path": "/p", "node_type": "chopexecuteDAT",
        "name": "shipstate_apply", "node_name": "shipstate_apply"}, _ok(_CREATED))
    assert is_error is False
    assert _created(sent)["nodeName"] == "shipstate_apply"


def test_create_says_when_the_name_was_not_given(live):
    made = dict(_CREATED, name="shipstate_apply1", path="/p/shipstate_apply1")
    _, text, _ = live("create_td_node", {
        "parent_path": "/p", "node_type": "chopexecuteDAT",
        "node_name": "shipstate_apply"}, _ok(made))
    assert "Asked for the name `shipstate_apply`; TouchDesigner named it " \
           "`shipstate_apply1`" in text


def test_unknown_argument_on_a_changing_tool_is_refused_with_the_near_name(live):
    is_error, text, sent = live("create_td_node", {
        "parent_path": "/p", "node_type": "noiseTOP", "nodename": "n"}, _ok(_CREATED))
    assert is_error is True and sent == []
    assert "unknown argument `nodename` (did you mean `node_name`?)" in text
    assert "Nothing was sent to TouchDesigner" in text


def test_offline_design_keys_get_a_hint(live):
    is_error, text, sent = live("create_td_node", {
        "parent_path": "/p", "node_type": "noiseTOP", "position": [0, 0],
        "parameters": {"amp": 1}}, _ok(_CREATED))
    assert is_error is True and sent == []
    assert "`position` (use nodeX and nodeY)" in text
    # Since ticket 09 create_td_node takes parameters: only `position` is unknown.
    assert "`parameters`" not in text.split("It takes:")[0]


def test_unknown_argument_on_a_read_only_tool_runs_and_says_so(live):
    nodes = {"nodes": [], "returnedCount": 0, "totalCount": 0, "truncated": False}
    is_error, text, sent = live("get_td_nodes", {"parent_path": "/", "patern": "x*"},
                                _ok(nodes))
    assert is_error is False
    assert "patern" not in sent[0][1]["params"]
    assert "`patern` (did you mean `pattern`?) was ignored" in text


def test_missing_required_argument_is_refused_before_sending(live_server):
    """Older mcp releases do not check the schema; the client does."""
    client = live_server.td_live_client
    args, refusal, note = client.check_arguments(
        "update_td_node_parameters", {"node_path": "/n", "parameters": {"a": 1}})
    assert note is None
    assert "missing `properties`" in refusal
    assert "the argument is `properties`" in refusal


def test_every_live_tool_checks_its_argument_names(live_server):
    client = live_server.td_live_client
    for tool in client.TD_LIVE_TOOLS:
        args = {k: "x" for k in tool.inputSchema.get("required") or []}
        args["zz_not_an_argument"] = 1
        _, refusal, note = client.check_arguments(tool.name, args)
        assert (refusal or note) and "zz_not_an_argument" in (refusal or note), tool.name
        if not tool.annotations.readOnlyHint:
            assert refusal, f"{tool.name} changes the project and must refuse"
