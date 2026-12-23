"""A script that fails on an unbound name says to import it (ticket 70).

In the owner's head-to-head runs of 21 and 22 December 2026 a script failed with
``name 'np' is not defined``: TouchDesigner's Python has numpy, but each script
runs in a fresh namespace and this one had no ``import numpy as np``. The live
client now adds one line under the error saying so. Any other failure keeps its
text. Client side, so it needs no rebuilt webserver component.

Seam: the real ``execute_python_script`` handler with a faked HTTP client.
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
import sys

import httpx

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_PY = os.path.join(_REPO_ROOT, "MCP", "live_client", "td_live_client.py")


def _load(name="td_live_client_unbound_name_hint"):
    spec = importlib.util.spec_from_file_location(name, _PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


live = _load()


class _Client:
    def __init__(self, body):
        self.body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def post(self, *a, **k):
        return httpx.Response(200, json=self.body)


def _failed_script(monkeypatch, error):
    body = {"success": False, "data": None, "error": error}
    monkeypatch.setattr(live, "TDClient", lambda **kw: _Client(body))
    answer = asyncio.run(live.execute_python_script({"script": "pass"}))
    assert isinstance(answer, live.LiveFailure)
    return answer[0].text


# The webserver's error text as the p1 run of the two-cords job received it.
NP_ERROR = ("Script execution failed: name 'np' is not defined\n"
            "--- stdout captured before failure ---\n"
            "(111, 128, 4) (111, 128, 4)")


def test_unbound_name_says_to_import_it_under_the_error_line(monkeypatch):
    lines = _failed_script(monkeypatch, NP_ERROR).splitlines()
    assert lines[0] == "Failed: Script execution failed: name 'np' is not defined"
    assert lines[1].startswith("`np` is not bound in this script.")
    assert "keeps nothing from an earlier call" in lines[1]
    assert "import numpy as np" in lines[1]
    # what the script printed before it failed follows, unchanged
    assert lines[2:] == ["--- stdout captured before failure ---", "(111, 128, 4) (111, 128, 4)"]


def test_the_hint_names_the_unbound_name(monkeypatch):
    text = _failed_script(monkeypatch, "Script execution failed: name 'cords_tmp' is not defined")
    assert "`cords_tmp` is not bound in this script" in text
    assert "check the spelling" in text


def test_the_undo_note_stays_with_the_answer(monkeypatch):
    error = ("Script execution failed: name 'np' is not defined\n"
             "What ran before the error is one undo step in TouchDesigner, "
             "'TD Builder: execute_python_script x': Ctrl+Z there takes it back.")
    lines = _failed_script(monkeypatch, error).splitlines()
    assert lines[1].startswith("`np` is not bound")
    assert lines[2].startswith("What ran before the error is one undo step")


def test_other_failures_keep_their_text(monkeypatch):
    for error in ("Script execution failed: Cannot cast value to a numeric object.",
                  "Script execution failed: 'NoneType' object has no attribute 'par'",
                  "time.sleep() is not allowed in execute_python_script"):
        assert _failed_script(monkeypatch, error) == f"Failed: {error}"
