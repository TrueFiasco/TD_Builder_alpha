"""Ticket 325: a menu TouchDesigner fills from the computer it runs on (its network addresses,
fonts, devices, ports). No list of such a menu is in the knowledge base, so a value is written
as given, right or wrong, and neither td_validate nor the build said a word.

Both now say it in one warning for the whole design: which parameters, that the values were not
checked, how to read the list from a running TouchDesigner, and that the parameter can be left
out. Nothing is refused, and a parameter left out gets no line in the file. Silent where the
value is no computer's: nothing in it, the parameter's own default, an address that is the same
everywhere, an expression, one the design marks {"raw": ...}.

Every value here is made up.
"""
import asyncio
import copy
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402

bootstrap.setup()

needs_kb = pytest.mark.requires_kb
BOTH_MODES = pytest.mark.parametrize("mode", ["toe", "tox"])
ADDRESS, FONT, DEVICE = "192.0.2.7", "Made Up Sans", "Made Up Device"    # RFC 5737: nobody's
THREE = {("osc1", "oscin", "CHOP"): ("localaddress", ADDRESS),
         ("text1", "text", "TOP"): ("font", FONT),
         ("audio1", "audiodevicein", "CHOP"): ("device", DEVICE)}


def _op(name, kind, family, **params):
    return {"name": name, "type": kind, "family": family,
            **({"parameters": params} if params else {})}


def _design(given=True):
    return {"operators": [_op(*node, **({code: value} if given else {}))
                          for node, (code, value) in THREE.items()]}


def _through_the_tools(server, monkeypatch, folder, design, mode="toe"):
    """(td_validate's answer, the build's answer, {name of an operator: its .parm lines})"""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def packed(ending):
        def write(self, name):
            path = Path(self.output_dir) / f"{name}.{ending}"
            path.write_bytes(b"packed " * 60)
            return path
        return write

    monkeypatch.setattr(ToeBuilderBridge, "_collapse", packed("toe"))
    monkeypatch.setattr(ToxBuilder, "_collapse_tox", packed("tox"))
    ask = lambda tool, **arguments: json.loads(asyncio.run(  # noqa: E731
        server.call_tool(tool, copy.deepcopy(arguments)))[0].text)
    return (ask("td_validate", network=design),
            ask("td_build_project", design=design, project_name="p", output_dir=str(folder),
                mode=mode),
            {p.stem: p.read_text(encoding="utf-8").splitlines()
             for p in Path(folder).rglob("*.parm")})


def _said(answer):
    texts = [w["message"] if isinstance(w, dict) else w for w in answer.get("warnings") or []]
    return [t for t in texts if "the computer TouchDesigner runs on" in t]


def _finding(design):
    from core import design_parts, machine_filled
    return machine_filled.finding(design_parts.settle(copy.deepcopy(design)))


@pytest.fixture
def made_up_kb(monkeypatch):
    """The kinds of record, the marked one too, which not every knowledge base has. How a
    name is read still comes from the installed one."""
    from core import menu_index, param_names
    registry = {"operators": [
        {"name": "OSC In CHOP", "family": "CHOP", "build_token": "CHOP:oscin", "parameters": [
            {"code": "localaddress", "type": "string", "default": ""},
            {"code": "port", "type": "int", "default": 7000}]},
        {"name": "Screen Grab TOP", "family": "TOP", "build_token": "TOP:screengrab",
         "parameters": [{"code": "source", "type": "menu", "machine_menu": True}]},
        {"name": "Audio Device In CHOP", "family": "CHOP", "build_token": "CHOP:audiodevicein",
         "parameters": [{"code": "device", "type": "string", "default": "default"}]}]}
    index = menu_index.MenuIndex(registry)
    monkeypatch.setattr(menu_index, "installed", lambda: index)
    monkeypatch.setattr(param_names, "records_of", lambda token: next(
        ([(p["code"], p) for p in op["parameters"]] for op in registry["operators"]
         if op["build_token"] == token), []))
    return index


# ---------------------------------------------------------------------------
# The two tools
# ---------------------------------------------------------------------------
@needs_kb
@BOTH_MODES
def test_both_tools_say_it_once_for_the_whole_design(server, tmp_path, monkeypatch, mode):
    verdict, answer, parms = _through_the_tools(
        server, monkeypatch, tmp_path / "out", _design(), mode)
    said, = _said(verdict)
    assert _said(answer) == [said]
    assert said.startswith("'osc1'.localaddress, 'text1'.font and 'audio1'.device "), said
    assert "not checked" in said and "written as given" in said     # what happened
    assert "op('<path>').par.localaddress.menuNames" in said        # the first way out
    assert "leave the parameters out" in said                       # the second
    assert not any(value in said for _code, value in THREE.values()), "a value is quoted"
    assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
    for (name, _kind, _family), (code, value) in THREE.items():
        line, = [x for x in parms[name] if x.split()[0] == code]
        assert value in line, line


@needs_kb
@BOTH_MODES
def test_left_out_there_is_no_word_and_no_line(server, tmp_path, monkeypatch, mode):
    verdict, answer, parms = _through_the_tools(
        server, monkeypatch, tmp_path / "out", _design(given=False), mode)
    assert _said(verdict) == _said(answer) == []
    assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
    for (name, _kind, _family), (code, _value) in THREE.items():
        assert not [x for x in parms.get(name, []) if x.split()[:1] == [code]]


@needs_kb
def test_inside_a_component_the_place_is_named(server, tmp_path, monkeypatch):
    design = {"operators": [{"name": "c", "type": "base", "family": "COMP",
                             "operators": [_op("text1", "text", "TOP", font=FONT)]}]}
    verdict, answer, _parms = _through_the_tools(server, monkeypatch, tmp_path / "out", design)
    said, = _said(verdict)
    assert _said(answer) == [said] and said.startswith("'c/text1'.font takes "), said


# ---------------------------------------------------------------------------
# What counts
# ---------------------------------------------------------------------------
@needs_kb
@pytest.mark.parametrize("node, said", [
    (_op("a", "oscin", "CHOP", localaddress=ADDRESS), "'a'.localaddress"),
    (_op("a", "oscin", "CHOP", Localaddress={"value": ADDRESS}), "'a'.Localaddress"),
    (_op("a", "screengrab", "TOP", source="made up window"), "'a'.source"),
], ids=["by its name", "the object form", "by the mark"])
def test_a_value_of_one_computer_is_named(made_up_kb, node, said):
    assert _finding({"operators": [node]}).startswith(said + " takes ")


@needs_kb
@pytest.mark.parametrize("node", [
    _op("a", "oscin", "CHOP", localaddress=""),
    _op("a", "oscin", "CHOP", localaddress="127.0.0.1"),
    _op("a", "oscin", "CHOP", localaddress="0.0.0.0"),
    _op("a", "oscin", "CHOP", localaddress="localhost"),
    _op("a", "oscin", "CHOP", localaddress={"expr": "parent().par.Address"}),
    _op("a", "oscin", "CHOP", localaddress={"raw": ADDRESS}),
    _op("a", "audiodevicein", "CHOP", device="default"),
    _op("a", "oscin", "CHOP", port=9000),
    _op("a", "nosuchtype", "CHOP", localaddress=ADDRESS),
], ids=["nothing in it", "loopback", "every address", "localhost", "an expression",
        "asked for unchecked", "its default", "a number", "a type nobody knows"])
def test_a_value_that_is_no_computers_is_not(made_up_kb, node):
    assert _finding({"operators": [node]}) is None


def test_without_a_knowledge_base_nothing_is_said_and_nothing_breaks(monkeypatch):
    """No name can be read then. td_validate ended in a FileNotFoundError."""
    from core import menu_index, param_names

    def missing(path=None):
        raise FileNotFoundError("KB/operators.json")
    monkeypatch.setattr(param_names, "load_kb", missing)
    monkeypatch.setattr(menu_index, "installed", lambda: menu_index.MenuIndex({}))
    assert _finding(_design()) is None


@needs_kb
def test_the_default_is_not_named():
    assert _finding({"operators": [_op("a", "audiodevicein", "CHOP", device="default")]}) is None


@needs_kb
def test_many_are_counted_and_one_script_line_is_given():
    said = _finding({"operators": [_op(f"t{i}", "text", "TOP", font=FONT) for i in range(9)]})
    assert "'t5'.font and 3 more take " in said and "'t6'" not in said
    assert said.count("menuNames") == 1


# ---------------------------------------------------------------------------
# One rule for the tools that build and the tools that look a parameter up
# ---------------------------------------------------------------------------
def test_the_names_that_only_read_alike():
    from core.machine_filled import is_one
    text = {"type": "string"}
    assert is_one("Serial CHOP", "port", text) and is_one("ZED TOP", "camera", text)
    for operator, code in (("Leap Motion TOP", "camera"), ("SICK TOP", "port"),
                           ("Syphon Spout Out TOP", "sendername")):
        assert not is_one(operator, code, text)
    assert not is_one("TOP:leapmotion", "camera", text) and is_one("TOP:zed", "camera", text)
    assert not is_one("OSC In CHOP", "port", {"type": "int"})
    assert not is_one("Render TOP", "camera", {"type": "op"})
    assert is_one("Screen Grab TOP", "source", {"type": "menu", "machine_menu": True})
    assert not is_one("Movie File In TOP", "source", {"type": "menu"})


def test_a_look_up_says_the_same_way_out(monkeypatch):
    """The knowledge base holds ``localaddress`` as a plain text, without a mark: the look-up
    said nothing of the list either."""
    import mcp_server

    class Graph:
        PARAMETERS = {
            "localaddress": {"code": "localaddress", "type": "string", "default": ""},
            "port": {"code": "port", "type": "int", "default": 7000}}

        def get_operator_info(self, name):
            return {"name": "OSC In CHOP", "wiki_parameters": self.PARAMETERS}

        def get_operator_parameters(self, name):
            return self.PARAMETERS

    monkeypatch.setattr(mcp_server, "knowledge_graph", Graph())
    ask = lambda tool, **arguments: json.loads(asyncio.run(  # noqa: E731
        mcp_server._dispatch_tool(tool, arguments))[0].text)
    detail = ask("get_parameter_detail", operator_name="OSC In CHOP",
                 parameter_name="localaddress")
    assert detail["machine_menu"] is True
    assert "op('<path>').par.localaddress.menuNames" in detail["options_note"]
    assert "leave the parameter out" in detail["options_note"]
    assert "machine_menu" not in ask("get_parameter_detail", operator_name="OSC In CHOP",
                                     parameter_name="port")
    short = ask("query_graph", command="params", operator="OSC In CHOP")["parameters"]
    assert short["localaddress"]["machine_menu"] is True and "machine_menu" not in short["port"]
