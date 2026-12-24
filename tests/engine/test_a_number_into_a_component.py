"""Ticket 277: which In op of a component a wire's number reaches is said.

TouchDesigner counts a component's In ops by their ``connectorder``, then by name, so number
0 is not always the one listed first. The file is right as it is and stays so; both tools
say which In op was reached where the caller's list has another one in that place.

Everything but the last tests runs without a knowledge base.
"""
import asyncio
import copy
import json
import logging
import re
import sys
import types
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "MCP" / "server_core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bootstrap  # noqa: E402
bootstrap.setup()

from core import wires  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")
BOTH = pytest.mark.parametrize("mode", ["toe", "tox"])

REGISTRY = {"components": {"mixer": {
    "source": "project", "tox_path": "tox/a.tox", "wrapper": False, "inner_type": "COMP:base",
    "inputs": [{"index": i, "in_op": name, "family": "TOP"} for i, name in enumerate("zma")],
    "outputs": [], "harvest": {"method": "live"}}}, "skipped": []}


@pytest.fixture(autouse=True)
def _registry(monkeypatch):
    monkeypatch.setattr(bridge, "_load_palette_components", lambda: REGISTRY)
    if not (_REPO_ROOT / "KB" / "operators.json").exists():
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, name: name)
    logging.disable(logging.CRITICAL)
    yield
    logging.disable(logging.NOTSET)


def _top(name, **kw):
    return {"name": name, "type": "constant", "family": "TOP", **kw}


def _in(name, order=None, family="TOP"):
    return {"name": name, "type": "in", "family": family,
            **({} if order is None else {"parameters": {"connectorder": order}})}


def _comp(name, *ops, conns=(), **kw):
    return {"name": name, "type": "base", "family": "COMP", "operators": list(ops),
            "connections": list(conns), **kw}


def _wire(source, target, n=None):
    return {"from": source, "to": target, **({} if n is None else {"to_input": n})}


def _monitor(*ins, **kw):
    return _comp("monitor", *(ins or (_in("program_in"), _in("preview_in"))), **kw)


SOURCES = _top("program"), _top("preview")
NUMBERED = [_wire("program", "monitor", 0), _wire("preview", "monitor", 1)]


def _said(design):
    """What td_validate says: [(the sentence, where)], from its own reading of the design."""
    converter = FormatConverter(registry=types.SimpleNamespace(),
                                component_registry=lambda: REGISTRY)
    network = converter.from_builder(copy.deepcopy(design))
    return [(f["sentence"], f["place"]) for f in network.counted_findings]


def _write(folder, design, mode):
    """(the folder of the files the build writes, its warnings about numbers)."""
    if mode == "tox":
        b = ToxBuilder(str(folder), verbose=False)
        b.build_tox(copy.deepcopy(design), "p")
    else:
        b = bridge.ToeBuilderBridge(folder, verbose=False)
        b.build_from_design(copy.deepcopy(design), "p")
    return (b.project_dir / ("p" if mode == "tox" else "project1"),
            [w for w in b.build_warnings if "connectorder" in w])


def _rows(network_file):
    """{input number: (source, In op)} of a component's ``compinputs``."""
    text = network_file.read_text(encoding="utf-8")
    return {int(n): (source, in_op) for n, source, in_op in
            re.findall(r"^(\d+) \t(\S+)\n\t(\S+)\n", text, re.M)}


def _k(*ops, conns=()):
    return {"operators": [_comp("k", *ops, conns=conns)]}


# where the wires stand: (the path of the component, the wires as the sentence names them,
# the place of the first, the design)
FORMS = {
    "connections": ("monitor", "", "connections[0].to", {
        "operators": [*SOURCES, _monitor()], "connections": NUMBERED}),
    "an inputs list": ("monitor", "", "operators[2].inputs[0]", {
        "operators": [*SOURCES, _monitor(inputs=["program", "preview"])]}),
    "an inputs list with numbers": ("monitor", "", "operators[2].inputs[0]", {
        "operators": [*SOURCES, _monitor(inputs=[{"src": "program", "index": 0},
                                                 {"src": "preview", "index": 1}])]}),
    "a containers entry": ("monitor", "", "connections[0].to", {
        "operators": list(SOURCES), "containers": [_monitor()], "connections": NUMBERED}),
    "a containers entry with inputs": ("monitor", "", "containers[0].inputs[0]", {
        "operators": list(SOURCES), "containers": [_monitor(inputs=["program", "preview"])]}),
    "one level down": ("k/monitor", "", "/project1/k.connections[0].to", _k(
        *SOURCES, _monitor(), conns=NUMBERED)),
    "one level down, an inputs list": (
        "k/monitor", "", "/project1/k/monitor.inputs[0]", _k(
            *SOURCES, _monitor(inputs=["program", "preview"]))),
    "one level down, written above": ("k/monitor", "k/", "connections[0].to", dict(
        _k(*SOURCES, _monitor()),
        connections=[_wire("k/program", "k/monitor", 0), _wire("k/preview", "k/monitor", 1)])),
}


@BOTH
@pytest.mark.parametrize("form", list(FORMS))
def test_both_tools_say_which_in_op_a_number_reached(tmp_path, mode, form):
    path, up, place, design = FORMS[form]
    (said, where), = _said(design)
    assert said == (
        f"Component '{path}': input 0 is In op 'preview_in' ('{up}program' -> '{up}monitor'), "
        f"input 1 is In op 'program_in' ('{up}preview' -> '{up}monitor'). TouchDesigner counts "
        f"a component's In ops by their \"connectorder\" parameter, then by name, not as they "
        f"are listed. To be sure of one, name it: write {{\"from\": \"{up}program\", \"to\": "
        f"\"{up}monitor/preview_in\"}} in \"connections\" instead. To go by the list, not by the "
        f"names, set \"connectorder\" to 0 on 'program_in', 1 on 'preview_in'.")
    assert where == place
    root, warned = _write(tmp_path, design, mode)
    assert warned == [said]
    assert _rows(root / f"{path}.network") == {0: ("program", "preview_in"),
                                               1: ("preview", "program_in")}


QUIET = {
    "the In op is named": (
        [_in("program_in"), _in("preview_in")],
        [_wire("program", "monitor/program_in"), _wire("preview", "monitor/preview_in")]),
    "the In op and its number": (
        [_in("program_in"), _in("preview_in")],
        [_wire("program", "monitor/program_in", 1), _wire("preview", "monitor/preview_in", 0)]),
    "in1 and in2": ([_in("in1"), _in("in2")], NUMBERED),
    "in2 listed before in1": ([_in("in2"), _in("in1")], NUMBERED),
    "in2 before in10": ([_in("in2"), _in("in10")], NUMBERED),
    "listed in the order of the names": ([_in("preview_in"), _in("program_in")], NUMBERED),
    "connectorder says what the list says": (
        [_in("program_in", 0), _in("preview_in", 1)], NUMBERED),
    "connectorder says another order than the list": (
        [_in("program_in", 1), _in("preview_in", 0)], NUMBERED),
    "one In op": ([_in("program_in")], [_wire("program", "monitor", 0)]),
    "the one in the middle": (
        [_in("z"), _in("m"), _in("a")], [_wire("program", "monitor", 1)]),
}


@BOTH
@pytest.mark.parametrize("case", list(QUIET))
def test_no_word_where_the_number_reaches_what_the_list_says(tmp_path, mode, case):
    ins, conns = QUIET[case]
    design = {"operators": [*SOURCES, _monitor(*ins)], "connections": conns}
    assert _said(design) == []
    assert _write(tmp_path, design, mode)[1] == []


def test_no_word_for_a_loaded_component_or_an_ordinary_operator():
    """The In ops of a palette component are listed by nobody here."""
    for into in ({"name": "monitor", "palette": "mixer"}, _top("monitor", type="composite")):
        assert _said({"operators": [*SOURCES, into], "connections": NUMBERED}) == []


def test_only_the_numbers_that_reach_another_one_are_named():
    ins = [_in("deck2"), _in("deck1"), _in("z"), _in("camera")]     # camera, deck1, deck2, z
    design = {"operators": [*SOURCES, _top("more"), _monitor(*ins)], "connections": [
        _wire("more", "monitor", 3), _wire("preview", "monitor", 1), _wire("program", "monitor", 0)]}
    (said, where), = _said(design)
    assert "input 0 is In op 'camera' ('program' -> 'monitor'), input 3 is In op 'z' (" in said
    assert "input 1" not in said     # deck1, where the list has deck2: the names count
    assert "to 0 on 'deck2', 1 on 'deck1', 2 on 'z', 3 on 'camera'" in said
    assert where == "connections[2].to"


@BOTH
def test_a_connectorder_that_leaves_two_alike_leaves_them_to_their_names(tmp_path, mode):
    ins = [_in("late", 5), _in("side", 2), _in("main", 2)]      # main, side, late
    design = {"operators": [*SOURCES, _monitor(*ins)], "connections": NUMBERED + [
        _wire("program", "monitor", 2)]}
    (said, _where), = _said(design)
    assert "input 0 is In op 'main'" in said and "input 1 is In op 'side'" in said
    assert "input 2" not in said and "to 0 on 'side', 1 on 'main', 2 on 'late'" in said
    assert _write(tmp_path, design, mode)[1] == [said]


@BOTH
@pytest.mark.parametrize("form", list(FORMS))
def test_each_advice_followed_does_what_it_says(tmp_path, mode, form):
    path, _up, _place, design = FORMS[form]
    said = _said(design)[0][0]

    def monitor(design):
        node = next((c for c in design.get("operators", []) + design.get("containers", [])
                     if c["name"] in ("k", "monitor")))
        return node if node["name"] == "monitor" else node["operators"][-1]

    # "connectorder" as it is given: the numbers count the list, and nobody says a word
    ordered = copy.deepcopy(design)
    given = dict((name, int(n)) for n, name in re.findall(r"(\d+) on '(\w+)'", said))
    for op in monitor(ordered)["operators"]:
        op["parameters"] = {"connectorder": given[op["name"]]}
    assert _said(ordered) == []
    root, warned = _write(tmp_path / "a", ordered, mode)
    assert warned == []
    assert _rows(root / f"{path}.network") == {0: ("program", "program_in"),
                                               1: ("preview", "preview_in")}
    # the first wire named: the same file as before, and one number less to speak of
    named = copy.deepcopy(design)
    wire = json.loads(re.search(r"write (\{.*?\}) in ", said).group(1))
    if isinstance(monitor(named).get("inputs"), list):
        monitor(named)["inputs"][0] = None
        if "index" in str(monitor(named)["inputs"][1]):
            del monitor(named)["inputs"][0]
        (named["operators"][0] if path.startswith("k/") else named).setdefault(
            "connections", []).append(wire)
    elif "connections" in named:
        named["connections"][0] = wire
    else:
        named["operators"][0]["connections"][0] = wire
    (left, _), = _said(named)
    assert "input 0" not in left and "input 1 is In op 'program_in'" in left
    root, _ = _write(tmp_path / "b", named, mode)
    assert _rows(root / f"{path}.network") == {0: ("program", "preview_in"),
                                               1: ("preview", "program_in")}


def test_a_component_with_many_in_ops_gets_a_short_sentence():
    names = [f"{letter}_in" for letter in "zyxwvutsrqponm"]
    design = {"operators": [*(_top(f"s{i}") for i in range(14)), _monitor(*map(_in, names))],
              "connections": [_wire(f"s{i}", "monitor", i) for i in range(14)]}
    (said, _), = _said(design)
    assert "input 7 is" in said and "input 8 is" not in said and ", and 6 more" in said
    assert "7 on 's_in' and so on" in said and "8 on" not in said
    assert len(said) < 1100


def test_a_build_that_stops_on_the_wire_names_the_in_op_itself(tmp_path):
    """A picture on what turns out to be the sound's In op. td_validate, which reports all it
    finds, has the refusal and the reason."""
    design = {"operators": [*SOURCES, _monitor(_in("pic"), _in("level", family="CHOP"))],
              "connections": [_wire("program", "monitor", 0)]}
    with pytest.raises(ValueError, match="In op 'level' is CHOP") as stopped:
        _write(tmp_path, design, "toe")
    assert "connectorder" not in str(stopped.value)
    assert "input 0 is In op 'level' ('program' -> 'monitor')" in _said(design)[0][0]


# ---------------------------------------------------------------------------
# Through the tools
# ---------------------------------------------------------------------------

@pytest.mark.requires_kb
def test_td_validate_warns_and_the_design_stays_valid(server):
    *_, design = FORMS["connections"]
    got = json.loads(asyncio.run(server.call_tool("td_validate", {"network": design}))[0].text)
    assert got["valid"] is True
    said, = [w for w in got["warnings"] if "connectorder" in w["message"]]
    assert said["message"] == _said(design)[0][0] and said["location"] == "connections[0].to"


@pytest.mark.requires_kb
def test_the_tool_says_how_a_components_inputs_are_counted(server):
    tools = {t.name: t.description for t in asyncio.run(server.list_tools())}
    assert "connectorder" in tools["td_build_project"]
