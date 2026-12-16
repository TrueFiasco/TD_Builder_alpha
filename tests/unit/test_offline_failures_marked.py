"""A failed call to the offline server is marked as failed, in words that help.

Before, every failure came back as an ordinary answer (`isError` false), and a crash as a
raw Python traceback: pages of local folder names ending in, for one real design, just "0".
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO),):
    if p not in sys.path:
        sys.path.insert(0, p)

import bootstrap  # noqa: E402

bootstrap.setup()

import mcp_server as srv  # noqa: E402
import feedback_classify  # noqa: E402  (on the path once the server is imported)
from mcp.types import CallToolRequest, CallToolRequestParams  # noqa: E402


def _call(monkeypatch, answer, name="td_validate", arguments=None):
    """One call through the MCP library's own handler -> (isError, text)."""
    async def dispatch(_name, _arguments):
        if isinstance(answer, BaseException):
            raise answer
        return [srv.TextContent(type="text", text=t) for t in
                (answer if isinstance(answer, list) else [answer])]

    monkeypatch.setattr(srv, "_dispatch_tool", dispatch)
    req = CallToolRequest(method="tools/call", params=CallToolRequestParams(
        name=name, arguments=arguments or {"network": {}}))
    res = asyncio.run(srv.app.request_handlers[CallToolRequest](req)).root
    return bool(res.isError), "\n\n".join(c.text for c in res.content)


@pytest.mark.parametrize("answer", [
    "Error: 'network' is required",
    "ERROR: Knowledge graph not available",
    json.dumps({"status": "ERROR", "message": "no output file"}),
    json.dumps({"status": "NOT_IMPLEMENTED", "error": "format layer 'x' is not implemented"}),
    json.dumps({"ok": False, "error": {"status": "kb_failed"}}),
    json.dumps({"error": "Conversion error: bad"}),
    json.dumps({"status": "done", "result": {"status": "ERROR", "message": "boom"}}),
])
def test_a_failed_call_is_marked_and_keeps_its_text(monkeypatch, answer):
    assert _call(monkeypatch, answer) == (True, answer)


@pytest.mark.parametrize("answer", [
    json.dumps({"valid": False, "errors": [{"message": "unknown operator"}]}),
    json.dumps({"found": False, "operator_name": "Nosie TOP", "suggestions": ["Noise TOP"]}),
    json.dumps({"status": "SUCCESS", "warnings": ["x"]}),
    json.dumps({"status": "running", "elapsed": 2.0}),
    json.dumps({"status": "done", "result": {"status": "SUCCESS"}}),
    json.dumps({"ok": True, "data": {"error": "quoted inside the data"}}),
    json.dumps([]),
    "How errors work in TouchDesigner: ERROR means ...",
    "{not json",
])
def test_a_result_is_never_marked(monkeypatch, answer):
    assert _call(monkeypatch, answer) == (False, answer)


def test_the_extra_health_notice_survives(monkeypatch):
    failed, text = _call(monkeypatch, ["Error: no", '{"kb_health": 1}'])
    assert failed and text == 'Error: no\n\n{"kb_health": 1}'


def test_in_process_callers_still_get_the_answer(monkeypatch):
    async def dispatch(_name, _arguments):
        return [srv.TextContent(type="text", text="Error: no")]
    monkeypatch.setattr(srv, "_dispatch_tool", dispatch)
    assert asyncio.run(srv.call_tool("td_validate", {}))[0].text == "Error: no"


def _crash():
    return {}[0]


def test_a_slip_in_our_code_is_named_and_the_traceback_stays_in_the_log(capsys):
    try:
        _crash()
    except KeyError as exc:
        said = srv._what_failed("td_build_project", exc)
    assert "KeyError: 0" in said and "test_offline_failures_marked.py:" in said
    assert "Traceback" not in said and str(REPO) not in said and "\n" not in said
    assert "Traceback (most recent call last)" in capsys.readouterr().err


def test_a_refusal_speaks_for_itself():
    assert srv._what_failed("td_convert", ValueError("operator 'a' has no type")) == \
        "operator 'a' has no type"


@pytest.mark.requires_kb
def test_a_build_that_crashes_answers_in_words(tmp_path, monkeypatch):
    from meta_agentic.execution.tox_builder import ToxBuilder
    monkeypatch.setattr(ToxBuilder, "build_tox", lambda *a, **k: [][0])
    out = asyncio.run(srv.td_build_project(
        {"operators": [{"name": "n1", "type": "noiseTOP"}]}, "x", str(tmp_path)))
    assert out["status"] == "ERROR" and "traceback" not in out
    assert "internal error in td_build_project" in out["message"]


def test_the_feedback_log_still_recognises_a_crash():
    try:
        _crash()
    except KeyError as exc:
        text = f"Error: {srv._what_failed('query_graph', exc)}"
    got = feedback_classify.classify("query_graph", [srv.TextContent(type="text", text=text)])
    assert got["outcome"] == "error" and got["exception"]["type"] == "KeyError"
