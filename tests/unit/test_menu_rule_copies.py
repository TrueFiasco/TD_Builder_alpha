"""The rule for menu values exists three times (ticket 108; the menu-value specification,
section 5.2): the engine's file, the webserver component's source copy, and the copy
embedded in ``mcp_webserver_base.tox``. The component runs inside TouchDesigner from its own
files and cannot import the engine.

This file guards the first pair: the source copy is the engine's file. The second pair is
guarded by ``mcp_webserver_base.hashes.json`` (``test_webserver_standalone_boot.py``).

HERMETIC: no KB, no TouchDesigner.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ENGINE_RULE = REPO / "MCP" / "engine" / "core" / "menu_rule.py"
COMPONENT_RULE = REPO / "MCP" / "td-webserver" / "modules" / "utils" / "menu_rule.py"


def _text(path: Path) -> bytes:
    """The file as git stores it: a checkout may write CRLF (the hashes file folds it too)."""
    return path.read_bytes().replace(b"\r\n", b"\n")


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_components_copy_of_the_rule_is_the_engines_file():
    assert COMPONENT_RULE.is_file(), (
        "the webserver component has no copy of the rule: copy "
        "MCP/engine/core/menu_rule.py to MCP/td-webserver/modules/utils/menu_rule.py")
    assert _text(COMPONENT_RULE) == _text(ENGINE_RULE), (
        "MCP/td-webserver/modules/utils/menu_rule.py differs from MCP/engine/core/menu_rule.py. "
        "Change the engine's file, raise RULE_VERSION, copy it over, and rebuild the component "
        "(py -3.11 MCP/td-webserver/build_standalone_tox.py)")


def test_the_rule_names_the_menus_touchdesigner_fills_from_the_machine():
    """Live there is no KB mark, so the component knows these menus by name. The names are
    the KB build's (``kb_build/machine_menus.NAMES``); the rule's file imports nothing of
    the repository, so it holds a copy."""
    kb_build = str(REPO / "kb_build")
    if kb_build not in sys.path:
        sys.path.insert(0, kb_build)
    import machine_menus

    rule = _load(ENGINE_RULE, "menu_rule_for_the_copies_test")
    assert isinstance(rule.MACHINE_NAMES, frozenset)
    assert rule.MACHINE_NAMES == machine_menus.NAMES


def test_the_component_says_which_rule_it_has():
    """A component already installed in a project is reached by neither guard, so the reply
    carries the rule's number; it is a whole number above zero."""
    rule = _load(COMPONENT_RULE, "menu_rule_of_the_component_for_the_copies_test")
    assert isinstance(rule.RULE_VERSION, int) and not isinstance(rule.RULE_VERSION, bool)
    assert rule.RULE_VERSION >= 1
