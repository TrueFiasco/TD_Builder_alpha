"""Shared stand-ins for the live-tool unit tests: load a TouchDesigner webserver
module (or the live client) by path with MagicMock ``td``/``tdu`` modules, and a
fake ``TDClient`` that answers every GET with one payload.

Not a test module (no ``test_`` prefix); the tests here import it by name, as
pytest puts this folder on ``sys.path``.
"""
from __future__ import annotations

import importlib.util
import os
import sys
import types
from unittest import mock

import httpx

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODULES_DIR = os.path.join(REPO_ROOT, "MCP", "td-webserver", "modules")


def load_webserver_module(path, name, monkeypatch=None, td_stub=None):
    """Load ``path`` as module ``name`` with the webserver modules folder on
    ``sys.path``. ``td_stub`` (with ``monkeypatch``) stands in for ``td``; else a
    MagicMock does, unless a ``td`` is already loaded."""
    if MODULES_DIR not in sys.path:
        sys.path.append(MODULES_DIR)
    if td_stub is not None:
        monkeypatch.setitem(sys.modules, "td", td_stub)
    else:
        sys.modules.setdefault("td", mock.MagicMock(name="td"))
    sys.modules.setdefault("tdu", mock.MagicMock(name="tdu"))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def neighbours_of_the_handlers():
    """``generated_handlers.py`` imports ``mcp.controllers.tier_policy`` beside it. In the
    tests the name ``mcp`` belongs to the MCP SDK, so the file is put there by path."""
    name = "mcp.controllers.tier_policy"
    if name not in sys.modules:
        module = load_webserver_module(
            os.path.join(MODULES_DIR, "mcp", "controllers", "tier_policy.py"), name)
        sys.modules.setdefault("mcp.controllers", types.ModuleType("mcp.controllers"))
        sys.modules[name] = module


class GetClient:
    """A ``TDClient`` whose every GET answers ``payload``; ``calls`` records
    ``(endpoint, params)``."""

    def __init__(self, payload):
        self.payload, self.calls = payload, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def get(self, endpoint, params=None):
        self.calls.append((endpoint, params))
        return httpx.Response(200, json=self.payload)
