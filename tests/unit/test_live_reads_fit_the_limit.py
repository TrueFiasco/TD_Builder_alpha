"""Four reads keep the answer limit too: node errors, Python exceptions, a layout, help.

They answered with everything TouchDesigner sent: 500 errors came as about 100 KB, where a
session reads 24 KB whole. Now the middle is cut as in every other live answer
(``TD_ANSWER_MAX_BYTES``), and the note says how much there is and which argument of that
tool gives less. An answer that fits is what it was (the recorded answers hold that).

The class name of ``get_td_class_details`` stands in the address, so it is quoted there.

The client runs end to end: its real TDClient talks to a stand-in TouchDesigner through
httpx's MockTransport. Reading the live server's own rows needs no TouchDesigner.
"""
from __future__ import annotations

import asyncio
import functools
import importlib.util
import sys
from pathlib import Path

import httpx
import pytest

_CLIENT_PY = Path(__file__).resolve().parents[2] / "MCP" / "live_client" / "td_live_client.py"
_spec = importlib.util.spec_from_file_location("td_live_client_reads_fit", _CLIENT_PY)
live = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = live
_spec.loader.exec_module(live)
_REAL_ASYNC_CLIENT = httpx.AsyncClient

NOTE = "✂️ This answer was "


@pytest.fixture()
def answer(monkeypatch):
    """``answer(tool, arguments, data)``: the tool's text for a component that sends
    ``data``, and the addresses that were asked."""
    def ask(tool, arguments, data):
        asked = []

        def handle(request):
            asked.append(request.url.raw_path.decode("ascii"))
            return httpx.Response(200, json={"success": True, "data": data, "error": None})

        monkeypatch.setattr(live.httpx, "AsyncClient", functools.partial(
            _REAL_ASYNC_CLIENT, transport=httpx.MockTransport(handle)))
        content = asyncio.run(live.call_live_tool(tool, arguments))
        return "\n".join(block.text for block in content), asked
    return ask


def _size(text):
    return len(text.encode("utf-8"))


def _errors(errors=500, warnings=3, **more):
    def entry(kind, n):
        return {"nodePath": f"/project1/{kind}{n}", "nodeName": f"{kind}{n}", "opType": "mathCHOP",
                "message": f"{kind} number {n}: 'NoneType' object is not subscriptable"}
    return {"nodePath": "/project1", "errorCount": errors, "hasErrors": bool(errors),
            "errors": [entry("error", n) for n in range(errors)], "warningCount": warnings,
            "hasWarnings": bool(warnings), "warnings": [entry("warning", n) for n in range(warnings)],
            **more}


def _exceptions(n=60):
    return {"exceptions": [{"type": "TypeError", "source": f"/project1/script{i}_callbacks",
                            "frame": 100 + i, "severity": "error",
                            "message": "Traceback (most recent call last):\n" + "  line\n" * 100}
                           for i in range(n)],
            "total_count": 75, "interface_left_out": 2}


def _layout(n=600):
    nodes = [{"name": f"noise{i}", "family": "TOP", "type": "noiseTOP", "x": 200 * i, "y": 0,
              "w": 130, "h": 90, "path": f"/project1/noise{i}", "parent": "/project1",
              "docked_to": None} for i in range(n)]
    nodes[-1].update(x=nodes[-2]["x"])                      # the last two overlap
    wires = [{"from_path": f"/project1/noise{i}", "from_output": 0,
              "to_path": f"/project1/noise{i + 1}", "to_input": 0} for i in range(n - 1)]
    return {"comp_path": "/project1", "node_count": n, "connection_count": n - 1,
            "nodes": nodes, "connections": wires}


HELP = {"moduleName": "td.OP", "mode": "full", "helpText": "Help on class OP\n" + "  a line\n" * 9000}

READS = {
    "get_td_node_errors": ({"node_path": "/project1"}, _errors()),
    "get_python_exceptions": ({}, _exceptions()),
    "capture_network_layout": ({"comp_path": "/project1"}, _layout()),
    "get_td_module_help": ({"target": "td.OP", "mode": "full"}, HELP),
}


@pytest.mark.parametrize("tool", READS)
def test_a_long_answer_is_cut_at_the_limit_and_says_so(answer, tool):
    arguments, data = READS[tool]
    text, _ = answer(tool, arguments, data)
    assert _size(text) <= live.ANSWER_MAX_BYTES
    assert NOTE in text and "bytes were cut from the middle" in text
    assert _size(text) > live.ANSWER_MAX_BYTES - 200, "no more is cut than has to be"


def _advice(text):
    """What the note says after the numbers, on one line."""
    assert NOTE in text, "the answer was not cut"
    return text.split("the start and the end are shown. ", 1)[1]


def test_cut_node_errors_say_how_many_there_are_and_what_to_ask(answer):
    """errorCount stands in front of the list and warningCount behind it, so the second
    can fall into the cut."""
    text, _ = answer("get_td_node_errors", {"node_path": "/project1"}, _errors())
    assert _advice(text) == (
        "The JSON above is cut in the middle, so it does not parse: read it as text. "
        "It holds 500 errors, then 3 warnings. Ask for less: a node_path further down, or "
        "recurse=false for this node alone.")


def test_glsl_comps_that_were_not_checked_are_counted_too(answer):
    """They are no errors, and not clean either: a cut must not hide them."""
    data = _errors(1, 400, glslNotChecked=[{"path": "/project1/g", "why": "cooking is switched off"}])
    text, _ = answer("get_td_node_errors", {"node_path": "/project1"}, data)
    assert "It holds 1 error, then 400 warnings, then 1 GLSL COMP that was not checked." in _advice(text)


def test_one_node_alone_is_not_told_to_ask_for_one_node(answer):
    text, _ = answer("get_td_node_errors", {"node_path": "/project1/math1", "recurse": False}, _errors())
    advice = _advice(text)
    assert "recurse=false" not in advice and "node_path further down" not in advice
    assert "op('/project1/math1').errors()" in advice and "execute_python_script" in advice


def test_cut_python_exceptions_say_what_to_ask(answer):
    text, _ = answer("get_python_exceptions", {}, _exceptions())
    assert text.startswith("## Python Exceptions (75 total)")
    assert _advice(text) == (
        "60 of 75 exceptions were in it. Ask for less: a smaller limit, or "
        "get_td_node_errors(node_path=...) for one component.")
    assert "TouchDesigner's own interface" in text.split("bytes cut here")[1], "the end is kept"


@pytest.mark.parametrize("arguments,deep", [
    ({"comp_path": "/project1"}, ""),
    ({"comp_path": "/project1", "depth": 1}, ""),
    ({"comp_path": "/project1", "depth": 4}, "depth=1 (this one went 4 deep), "),
])
def test_a_cut_layout_says_what_to_ask(answer, arguments, deep):
    text, _ = answer("capture_network_layout", arguments, _layout())
    assert "**Operators**: 600 | **Connections**: 599" in text.split("bytes cut here")[0]
    assert "### Overlapping nodes" in text.split("bytes cut here")[1], "the report at the end is kept"
    assert _advice(text) == (
        "It lists the operators, then the connections, then any nodes that overlap. Ask for less: "
        f"{deep}a component inside as comp_path, or get_td_nodes(parent_path='/project1') with "
        "op_type, family, pattern or limit: it gives each operator with its wired inputs.")


def test_cut_help_says_what_to_ask(answer):
    text, _ = answer("get_td_module_help", {"target": "td.OP", "mode": "full"}, HELP)
    assert text.startswith("Help on class OP\n")
    assert _advice(text) == (
        "Ask for less: mode='summary', a narrower target (one class, 'td.OP', or one member of "
        "it, 'td.OP.cook'), or get_td_class_details, which lists one class's own members.")


def test_the_help_tool_no_longer_promises_the_whole_text():
    tool = next(t for t in live.TD_LIVE_TOOLS if t.name == "get_td_module_help")
    said = tool.description + tool.inputSchema["properties"]["mode"]["description"]
    assert "no cap" not in said.lower()
    assert said.count("cut at the answer limit") == 2


# ---- the class name in the address ------------------------------------------

@pytest.mark.parametrize("name,in_address", [
    ("noiseTOP", "noiseTOP"),
    ("td.OP", "td.OP"),
    ("OP?mode=full", "OP%3Fmode%3Dfull"),
    ("OP#x", "OP%23x"),
    ("../server/td", "..%2Fserver%2Ftd"),
    ("OP%2F", "OP%252F"),
    ("Größe", "Gr%C3%B6%C3%9Fe"),
])
def test_a_class_name_is_one_part_of_the_address(answer, name, in_address):
    """As it is, a ``?`` starts the arguments and a ``/`` another address: the answer was
    about something nobody asked for."""
    _, asked = answer("get_td_class_details", {"class_name": name},
                      {"name": name, "type": "class", "mode": "own", "methods": [], "properties": []})
    assert asked == [f"/api/td/classes/{in_address}?mode=own"]
