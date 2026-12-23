"""Unit tests never run the real stall check (ticket 09).

A live tool that fails runs ``td_stall_probe.diagnose``, which on Windows samples a
TouchDesigner's processor use for a second. Unit tests must not depend on a
TouchDesigner on the machine, nor spend that second: the Windows seam answers
"not Windows" unless a test passes its own fake. The real calls have their own
smoke test in test_td_stall_probe.py.

Nor do they read the installed KB for menu hints (ticket 108). A write through the
live client asks the engine's ``menu_index.live_hints`` for what the KB knows about
menus, which reads ``KB/operators.json`` (36 MB) once per process. The request a
test sees must not depend on the KB of the machine: the read answers "nothing"
unless a test brings its own file (``test_live_menu_client.py``) or its own table.
"""
from __future__ import annotations

import importlib.util
import os
import sys

import pytest

_PROBE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                      "MCP", "live_client", "td_stall_probe.py")


_MENU_INDEX = os.path.join(os.path.dirname(_PROBE), os.pardir, "engine", "core", "menu_index.py")
_MENU_INDEX_KEY = "td_builder_live_menu_index"      # td_live_client.ENGINE_MODULE + its name


def _menu_index_module():
    mod = sys.modules.get(_MENU_INDEX_KEY)
    if mod is None:
        spec = importlib.util.spec_from_file_location(_MENU_INDEX_KEY, _MENU_INDEX)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
    return mod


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


@pytest.fixture(autouse=True)
def _no_menu_hints_from_the_installed_kb(monkeypatch):
    monkeypatch.setattr(_menu_index_module(), "live_hints", lambda path=None: {})
    yield
