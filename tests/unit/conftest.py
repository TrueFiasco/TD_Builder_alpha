"""Unit tests never run the real stall check (ticket 09).

A live tool that fails runs ``td_stall_probe.diagnose``, which on Windows samples a
TouchDesigner's processor use for a second. Unit tests must not depend on a
TouchDesigner on the machine, nor spend that second: the Windows seam answers
"not Windows" unless a test passes its own fake. The real calls have their own
smoke test in test_td_stall_probe.py.
"""
from __future__ import annotations

import importlib.util
import os
import sys

import pytest

_PROBE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                      "MCP", "live_client", "td_stall_probe.py")


def _probe_module():
    mod = sys.modules.get("td_stall_probe")
    if mod is None:
        spec = importlib.util.spec_from_file_location("td_stall_probe", _PROBE)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _no_real_stall_check(monkeypatch):
    monkeypatch.setattr(_probe_module(), "_system", lambda: None)
    yield
