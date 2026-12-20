"""A script answer must fit the answer budget (build-review ticket 11, item 4).

In a long real-world build one ``execute_python_script`` answer was 211,018
characters of printed output: spent and unreadable. The whole answer of
``execute_python_script`` and ``exec_node_method`` now stays under the same budget
the offline server uses (``TD_ANSWER_MAX_BYTES``, 24 KB, UTF-8 bytes). Over it, the
start and a short end are kept and the answer says how much was cut and what to do.

The cut is in the live client, so it also covers an older webserver. Seam: the real
handlers driven with a faked HTTP client.
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
import sys

import httpx
import pytest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_PY = os.path.join(_REPO_ROOT, "MCP", "live_client", "td_live_client.py")


def _load(name="td_live_client_answer_limit"):
    spec = importlib.util.spec_from_file_location(name, _PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


live = _load()
BUDGET = 24 * 1024


class _Client:
    def __init__(self, body):
        self.body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def post(self, *a, **k):
        return httpx.Response(200, json=self.body)


def _script(monkeypatch, data=None, error=None):
    body = {"success": error is None, "data": data, "error": error}
    monkeypatch.setattr(live, "TDClient", lambda **kw: _Client(body))
    return asyncio.run(live.execute_python_script({"script": "pass"}))[0].text


def _method(monkeypatch, data=None, error=None):
    body = {"success": error is None, "data": data, "error": error}
    monkeypatch.setattr(live, "TDClient", lambda **kw: _Client(body))
    return asyncio.run(live.exec_node_method({"node_path": "/a", "method": "m"}))[0].text


def _size(text):
    return len(text.encode("utf-8"))


def test_the_budget_is_the_offline_servers_24_kb():
    assert live.ANSWER_MAX_BYTES == BUDGET


def test_budget_follows_the_same_environment_variable(monkeypatch):
    monkeypatch.setenv("TD_ANSWER_MAX_BYTES", "5000")
    assert _load("td_live_client_answer_limit_env").ANSWER_MAX_BYTES == 5000


def test_211k_of_printed_output_is_cut_under_budget_keeping_start_and_end(monkeypatch):
    stdout = "START-OF-OUTPUT\n" + ("x" * 99 + "\n") * 2110 + "END-OF-OUTPUT\n"
    assert len(stdout) > 211_000
    out = _script(monkeypatch, {"result": None, "stdout": stdout, "stderr": ""})
    assert _size(out) <= BUDGET
    assert "START-OF-OUTPUT" in out
    assert "END-OF-OUTPUT" in out
    # says how much was cut, and what to do instead
    assert "cut" in out and "bytes" in out
    assert "print less" in out.lower()
    assert "file" in out.lower()


def test_cut_is_measured_in_utf8_bytes(monkeypatch):
    stdout = "é" * 20_000  # 20,000 characters, 40,000 bytes
    out = _script(monkeypatch, {"result": None, "stdout": stdout, "stderr": ""})
    assert _size(out) <= BUDGET
    assert "cut" in out


def test_an_error_at_the_end_of_stderr_survives(monkeypatch):
    stderr = "noise\n" * 20_000 + "ZeroDivisionError: division by zero\n"
    out = _script(monkeypatch, {"result": None, "stdout": "", "stderr": stderr})
    assert _size(out) <= BUDGET
    assert "ZeroDivisionError: division by zero" in out


def test_an_oversized_result_is_cut(monkeypatch):
    out = _script(monkeypatch, {"result": list(range(40_000)), "stdout": "", "stderr": ""})
    assert _size(out) <= BUDGET
    assert "**Result**: [0, 1, 2" in out
    assert "cut" in out


def test_a_failed_script_with_long_output_is_cut(monkeypatch):
    error = ("Script execution failed: boom\n--- stdout captured before failure ---\n"
             + "y" * 300_000)
    out = _script(monkeypatch, error=error)
    assert _size(out) <= BUDGET
    assert "Script execution failed: boom" in out
    assert "cut" in out


def test_a_small_answer_is_unchanged(monkeypatch):
    out = _script(monkeypatch, {"result": 3, "stdout": "hello\n", "stderr": "",
                                "undo": {"step": "TD Builder: execute_python_script", "recorded": True}})
    assert out == "## Script Execution Result\n\n**Result**: 3\n\n**Stdout**:\n```\nhello\n\n```\n"


def test_exec_node_method_answer_is_cut_under_budget(monkeypatch):
    out = _method(monkeypatch, {"result": ["row %d" % i for i in range(20_000)]})
    assert _size(out) <= BUDGET
    assert '"row 0"' in out
    assert '"row 19999"' in out
    assert "cut" in out


def test_exec_node_method_small_answer_is_unchanged(monkeypatch):
    out = _method(monkeypatch, {"result": [1, 2],
                                "undo": {"step": "TD Builder: exec_node_method", "recorded": True}})
    assert out == '{\n  "result": [\n    1,\n    2\n  ]\n}'


@pytest.mark.parametrize("budget", [600, 2000, 10_000])
def test_cut_helper_never_exceeds_the_budget(budget):
    for text in ("a" * 50_000, "日本" * 20_000, "line\n" * 30_000):
        cut = live._cut_answer(text, budget)
        assert _size(cut) <= budget
        assert cut.startswith(text[:10])
