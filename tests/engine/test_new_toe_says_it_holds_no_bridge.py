"""Ticket 228: the answer for a new .toe says that it holds no live bridge, and what to do.

A project the builder writes holds what the design lists and nothing else, so the
td-builder-live tools cannot reach it until the bridge component is in it. The answer did
not say so.
"""
import asyncio
import copy
from pathlib import Path

import pytest

import stand_in_tools

REPO = Path(__file__).resolve().parents[2]
BRIDGE = REPO / "MCP" / "td-webserver" / "mcp_webserver_base.tox"
DESIGN = {"operators": [{"name": "n1", "type": "null", "family": "TOP"}]}


@pytest.fixture(autouse=True)
def _programs(monkeypatch):
    stand_in_tools.install(monkeypatch)


def _build(server, out, design, mode, *, simple=False):
    if not getattr(server, "EXPERT_WORKFLOW_ENABLED", False):
        pytest.skip("EXPERT_WORKFLOW_ENABLED is False")
    given = copy.deepcopy(design)
    answer = asyncio.run(server._run_build(None if simple else given, given if simple else None,
                                           {}, "show", str(out), mode))
    assert answer["status"] == "SUCCESS", answer
    return answer


@pytest.mark.parametrize("simple", [False, True])
def test_a_new_toe_says_it_and_names_the_component(server, tmp_path, simple):
    said = _build(server, tmp_path, DESIGN, "toe", simple=simple)["live_bridge"]
    assert said.startswith("none: "), said
    assert "show.toe" in said and "td-builder-live" in said and "TouchDesigner" in said
    assert str(BRIDGE) in said and BRIDGE.is_file(), "the file to drag in is there"


@pytest.mark.parametrize("simple", [False, True])
def test_a_tox_does_not(server, tmp_path, simple):
    """It goes into a project; whether that one holds the bridge is not the build's to say."""
    assert "live_bridge" not in _build(server, tmp_path, DESIGN, "tox", simple=simple)


@pytest.mark.parametrize("inside", [False, True])
def test_a_design_that_loads_the_bridge_itself_is_left_alone(server, tmp_path, inside):
    bridge = {"name": "mcp", "external_tox": str(BRIDGE)}
    design = {"operators": [{"name": "box", "type": "base", "family": "COMP",
                             "operators": [bridge]} if inside else bridge]}
    assert "live_bridge" not in _build(server, tmp_path, design, "toe")


def test_a_project_that_failed_says_nothing_about_it(server, tmp_path):
    answer = asyncio.run(server._run_build({"operators": [None]}, None, {}, "show",
                                           str(tmp_path), "toe"))
    assert answer["status"] == "ERROR" and "live_bridge" not in answer
