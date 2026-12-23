"""A parameter name spelled exactly wins; case is ignored only when nothing is (ticket 141).

Annotate COMP has a built-in parameter `opviewer` and a custom one `Opviewer`.
get_parameter_detail ignored case and answered with the first of the two, so a question
about one was answered with the other. The same rule holds for the old names a parameter
had (`former_names`), and a name that fits several is said to fit them, never guessed.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_SERVER_CORE = _REPO / "MCP" / "server_core"
if str(_SERVER_CORE) not in sys.path:
    sys.path.insert(0, str(_SERVER_CORE))

import mcp_server as srv  # noqa: E402

# `Colorr` / `colorr` end in a letter that also marks one part of a row (`color`).
PARAMS = {c: {"code": c, "type": "string", "default": d, **more} for c, d, more in [
    ("Mode", "custom", {}), ("mode", "built in", {}), ("speed", "1", {}),
    ("Colorr", "big", {}), ("colorr", "small", {}), ("color", "row", {}),
    ("taper", "0", {"former_names": ["inset"]}),
    ("Style", "s", {}), ("look", "l", {"former_names": ["style"]}),
    ("first", "a", {"former_names": ["shared"]}), ("second", "b", {"former_names": ["shared"]}),
]}


@pytest.fixture(params=["dict", "list"])
def ask(request, monkeypatch):
    params = PARAMS if request.param == "dict" else list(PARAMS.values())

    class Graph:
        def get_operator_info(self, name):
            return {"name": name, "wiki_parameters": params}

    monkeypatch.setattr(srv, "knowledge_graph", Graph())

    def _ask(name):
        return asyncio.run(srv._dispatch_tool("get_parameter_detail", {
            "operator_name": "Lamp COMP", "parameter_name": name}))[0].text
    return _ask


@pytest.mark.parametrize("name", ["Mode", "mode", "Colorr", "colorr"])
def test_each_of_the_two_names_gets_its_own_record(ask, name):
    d = json.loads(ask(name))
    assert (d["code"], d["default"]) == (name, PARAMS[name]["default"])
    assert "_note" not in d


@pytest.mark.parametrize("name", ["speed", "Speed", "SPEED"])
def test_case_still_does_not_matter_where_one_name_fits(ask, name):
    assert json.loads(ask(name))["code"] == "speed"


@pytest.mark.parametrize("name, both", [("MODE", "'Mode', 'mode'"),
                                        ("COLORR", "'Colorr', 'colorr'")])
def test_a_name_that_fits_two_names_both_and_answers_neither(ask, name, both):
    assert ask(name) == (f"'{name}' fits 2 parameters of 'Lamp COMP' whose names differ only by "
                         f"case: {both}. Ask again with the exact spelling of one.")


@pytest.mark.parametrize("name", ["inset", "Inset"])
def test_an_old_name_still_leads_to_the_current_one(ask, name):
    d = json.loads(ask(name))
    assert (d["code"], d["requested_parameter"]) == ("taper", name)


def test_an_old_name_spelled_exactly_wins_over_a_current_one_that_is_not(ask):
    assert json.loads(ask("style"))["code"] == "look"
    assert json.loads(ask("Style"))["code"] == "Style"


@pytest.mark.parametrize("name", ["shared", "Shared"])
def test_an_old_name_of_two_parameters_names_both(ask, name):
    assert ask(name) == (f"'{name}' is an old name of 2 parameters of 'Lamp COMP': 'first', "
                         f"'second'. Ask again with one of these names.")


def test_the_usage_lookup_knows_a_name_that_fits_two():
    """find_parameter_usage must not call a documented name unknown."""
    assert srv._param_known_on(PARAMS, "MODE") and srv._param_known_on(PARAMS, "mode")
    assert not srv._param_known_on(PARAMS, "nothing")
    assert srv._current_param_code(PARAMS, "inset") == "taper"
    assert srv._current_param_code(PARAMS, "shared") is None
