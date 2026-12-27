"""Unit tests never run the real stall check (ticket 09).

A live tool that fails runs ``td_stall_probe.diagnose``, which on Windows samples a
TouchDesigner's processor use for a second. Unit tests must not depend on a
TouchDesigner on the machine, nor spend that second: the Windows seam answers
"not Windows" unless a test passes its own fake. The real calls have their own
smoke test in test_td_stall_probe.py.

Nor do they ask who is on the port before a call goes out with the token (ticket 321): the
component counts as known, so a test sees the requests of the call it is about, with a token
on the machine and without one. test_who_is_on_the_port.py is about that question.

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


def _beside_the_client(name):
    mod = sys.modules.get(name)
    if mod is None:
        spec = importlib.util.spec_from_file_location(
            name, os.path.join(os.path.dirname(_PROBE), name + ".py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
    return mod


def _probe_module():
    return _beside_the_client("td_stall_probe")


def _port_check_module():
    _probe_module()         # which it uses
    return _beside_the_client("port_check")


@pytest.fixture(autouse=True)
def _no_real_stall_check(monkeypatch):
    monkeypatch.setattr(_probe_module(), "_system", lambda: None)
    yield


class _KnownEverywhere(dict):
    """``port_check``'s record of the addresses where the component has answered: all of them."""

    def __contains__(self, url):
        return True

    def __getitem__(self, url):
        return None


@pytest.fixture(autouse=True)
def _the_component_is_known_on_the_port(monkeypatch):
    monkeypatch.setattr(_port_check_module(), "_ANSWERED", _KnownEverywhere())
    yield


@pytest.fixture(autouse=True)
def _no_menu_hints_from_the_installed_kb(monkeypatch):
    monkeypatch.setattr(_menu_index_module(), "live_hints", lambda path=None: {})
    yield
