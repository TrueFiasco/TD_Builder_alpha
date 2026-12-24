"""The live client's half of the menu check (ticket 108, MCP API 1.17.0).

The webserver component judges a menu value before it writes it, with TouchDesigner's
own list. The client's part:

  * what it sends with a write: ``{"raw": value}`` goes out as the plain value with its
    name in ``menuRaw``, and ``menuHints`` carries what the KB knows about the menus
    being written that TouchDesigner's list cannot say (old words, machine-filled,
    keeps any word);
  * what it says: a line for each value written as another word; that an older
    component does not check menu values, or that the component judges by another rule
    than this client has. Nothing when no menu was involved.

Run through ``call_live_tool`` against scripted replies (``live_answers_harness``), so
the request as sent and the whole answer are seen. Nothing here needs TouchDesigner or
the knowledge base: the table of hints is a made-up one, or a small file in a temporary
folder.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import live_answers_harness as harness  # noqa: E402

REPO = harness.REPO
ENGINE_CORE = REPO / "MCP" / "engine" / "core"

live = harness.load_client()
contract = live.bridge_contract


def _engine(name: str):
    spec = importlib.util.spec_from_file_location(f"t108_{name}", ENGINE_CORE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RULE = _engine("menu_rule").RULE_VERSION

EDIT = {"restorePoint": {"status": "ok"}, "undo": {"recorded": True, "step": "TD Builder edit"}}
MENU = {"menuRule": RULE, "menuChecked": 0, "menuRepaired": {}}
NODE = "/project1/render1"

# A made-up table, in the shape menu_index.live_hints() gives.
HINTS = {
    "rendertop": {"old": {"antialias": {"aa16mid": "aa8"}}},
    "tcpipdat": {"machine": ["localaddress"]},
    "lookuptop": {"any": ["channel"], "machine": ["screen"]},
    "otherrendertop": {"old": {"antialias": {"aa2x": "aa2"}}, "any": ["mode"]},
}

OLDER = contract.CAPABILITIES["menu_check"].sentence if "menu_check" in contract.CAPABILITIES else None


def updated(*names, **more) -> dict:
    return {"data": {**EDIT, "updated": list(names), "failed": [], "readBackChecked": True,
                     "readBackDiffers": {}, **MENU, **more}}


def created(report) -> dict:
    node = {**EDIT, "name": "render1", "type": "renderTOP", "path": NODE, "nodeX": 0,
            "nodeY": 0, "placed": True, "nameChecked": True}
    if report is not None:
        node["parameters"] = report
    return {"data": node}


def report(*names, **more) -> dict:
    return {"set": list(names), "failed": [], "readBackChecked": True, "readBackDiffers": {},
            **MENU, **more}


def run(tool, arguments, reply, **settings) -> dict:
    case = {"id": "ticket108", "tool": tool, "arguments": arguments, "replies": [reply]}
    if settings:
        case["set"] = settings
    outcome = harness.run_case(live, case)
    assert "raised" not in outcome, outcome.get("raised")
    return outcome


def update(properties, reply=None, **settings) -> dict:
    reply = reply if reply is not None else updated(*properties)
    return run("update_td_node_parameters", {"node_path": NODE, "properties": properties},
               reply, **settings)


def create(parameters, reply=None, **settings) -> dict:
    reply = reply if reply is not None else created(report(*parameters))
    return run("create_td_node", {"parent_path": "/project1", "node_type": "renderTOP",
                                  "node_name": "render1", "nodeX": 0, "nodeY": 0,
                                  "parameters": parameters}, reply, **settings)


def body(outcome) -> dict:
    return json.loads(next(e for e in outcome["events"] if "method" in e)["body"])


def text(outcome) -> str:
    return "\n".join(block["text"] for block in outcome["content"])


# =============================================================================
# What goes out with a write
# =============================================================================

def test_a_write_that_knows_nothing_about_menus_sends_what_it_sent_before():
    assert body(update({"seed": 2, "period": 4.5})) == {
        "nodePath": NODE, "properties": {"seed": 2, "period": 4.5}}
    assert body(create({"seed": 2})) == {
        "parentPath": "/project1", "nodeType": "renderTOP", "nodeName": "render1",
        "nodeX": 0, "nodeY": 0, "parameters": {"seed": 2}}


def test_a_raw_value_goes_out_plain_with_its_name_listed():
    """An older component writes a plain value as before; it would write the object."""
    sent = body(update({"antialias": {"raw": "aa16mid"}, "seed": 2, "note": {"raw": 7}}))
    assert sent["properties"] == {"antialias": "aa16mid", "seed": 2, "note": 7}
    assert sent["menuRaw"] == ["antialias", "note"]
    sent = body(create({"antialias": {"raw": "aa16mid"}, "seed": 2}))
    assert sent["parameters"] == {"antialias": "aa16mid", "seed": 2}
    assert sent["menuRaw"] == ["antialias"]


def test_only_an_object_with_raw_alone_is_a_raw_value():
    properties = {"a": {"raw": 1, "mode": "constant", "val": 2},
                  "b": {"mode": "expression", "expr": "1"}, "d": ["raw"]}
    sent = body(update(properties))
    assert sent["properties"] == properties and "menuRaw" not in sent


def test_the_hints_sent_are_the_rows_that_name_a_parameter_being_written():
    """The client does not know the operator's type on an update, so it sends every
    row that names one of the parameters, cut down to those; the component takes its
    own row."""
    sent = body(update({"antialias": "aa16mid", "seed": 2}, menu_hints=HINTS))
    assert sent["menuHints"] == {"rendertop": {"old": {"antialias": {"aa16mid": "aa8"}}},
                                 "otherrendertop": {"old": {"antialias": {"aa2x": "aa2"}}}}
    sent = body(update({"channel": "red", "localaddress": "x", "screen": 1.0}, menu_hints=HINTS))
    assert sent["menuHints"] == {"tcpipdat": {"machine": ["localaddress"]},
                                 "lookuptop": {"any": ["channel"], "machine": ["screen"]}}
    sent = body(create({"mode": {"mode": "constant", "val": "soft"}}, menu_hints=HINTS))
    assert sent["menuHints"] == {"otherrendertop": {"any": ["mode"]}}


def test_a_write_no_row_names_sends_no_hints():
    assert "menuHints" not in body(update({"seed": 2, "type": "sparse"}, menu_hints=HINTS))
    assert "menuHints" not in body(update({"antialias": "aa8"}, menu_hints={}))


@pytest.mark.parametrize("value", [
    {"mode": "expression", "expr": "'aa8'"}, {"mode": "bind", "bindExpr": "op('a').par.x"},
    {"raw": "aa16mid"}, True, None, ["aa8"]])
def test_no_hint_for_a_value_the_component_does_not_judge(value):
    assert "menuHints" not in body(update({"antialias": value}, menu_hints=HINTS))


@pytest.mark.parametrize("value", ["aa16mid", 3, 3.0, {"mode": "CONSTANT", "value": "aa16mid"},
                                   {"mode": "constant", "val": 3}])
def test_a_hint_for_every_value_the_component_judges(value):
    assert "rendertop" in body(update({"antialias": value}, menu_hints=HINTS))["menuHints"]


def test_the_table_is_read_only_for_a_write_that_has_something_to_judge(monkeypatch):
    """The first read costs 2 to 3 s and a peak of some 340 MB: a write of expressions
    or switches does not start it."""
    reads = []
    monkeypatch.setattr(live, "_menu_hints", lambda: reads.append(1) or HINTS)
    row = next(r for r in live.LIVE_TOOLS if r.name == "update_td_node_parameters")
    for properties in ({"active": True}, {"tx": {"mode": "expression", "expr": "1"}},
                       {"antialias": {"raw": "aa16mid"}}, {}, "not an object"):
        contract.build_request(row, {"node_path": NODE, "properties": properties})
    assert reads == []
    _route, sent = contract.build_request(row, {"node_path": NODE,
                                                "properties": {"antialias": "aa16mid"}})
    assert reads == [1] and "menuHints" in sent


def test_a_table_that_is_not_one_is_ignored(monkeypatch):
    row = next(r for r in live.LIVE_TOOLS if r.name == "update_td_node_parameters")
    for table in (None, [], {"rendertop": "old"}, {"rendertop": {"old": [], "machine": "x"}}):
        monkeypatch.setattr(live, "_menu_hints", lambda table=table: table)
        _route, sent = contract.build_request(
            row, {"node_path": NODE, "properties": {"antialias": "aa16mid"}})
        assert "menuHints" not in sent


def test_the_arguments_handed_in_are_not_changed():
    properties = {"antialias": {"raw": "aa16mid"}, "seed": 2}
    arguments = {"node_path": NODE, "properties": properties}
    row = next(r for r in live.LIVE_TOOLS if r.name == "update_td_node_parameters")
    contract.build_request(row, arguments)
    assert arguments == {"node_path": NODE, "properties": {"antialias": {"raw": "aa16mid"},
                                                           "seed": 2}}


# =============================================================================
# The table: the installed KB, read through the engine's menu index
# =============================================================================

KB = {"operators": [
    {"name": "Render TOP", "family": "TOP", "parameters": [
        {"code": "antialias", "type": "menu", "menuNames": ["aa1", "aa8"],
         "menuLabels": ["1x", "8x"], "former_words": {"aa16mid": "aa8"}},
        {"code": "device", "type": "menu", "machine_menu": True}]}]}


@pytest.fixture
def kb(tmp_path, monkeypatch):
    """A KB file in a temporary folder, and the engine's menu index as the live server
    has it: loaded by path, with no ``paths`` to import."""
    path = tmp_path / "operators.json"
    monkeypatch.setattr(live, "_kb_operators_file", lambda: path)
    monkeypatch.delitem(sys.modules, live.ENGINE_MODULE + "menu_index", raising=False)
    monkeypatch.setitem(sys.modules, "paths", None)      # importing it raises
    return path


def test_the_table_is_the_engines_reading_of_the_installed_kb(kb):
    kb.write_text(json.dumps(KB), encoding="utf-8")
    assert live._menu_hints() == {"rendertop": {"old": {"antialias": {"aa16mid": "aa8"}},
                                                "machine": ["device"]}}
    assert live._menu_hints() is live._menu_hints()         # read once


def test_without_a_kb_there_are_no_hints_and_the_write_goes_out(kb):
    assert live._menu_hints() == {}
    row = next(r for r in live.LIVE_TOOLS if r.name == "update_td_node_parameters")
    _route, sent = contract.build_request(row, {"node_path": NODE,
                                                "properties": {"antialias": "aa16mid"}})
    assert sent == {"nodePath": NODE, "properties": {"antialias": "aa16mid"}}


def test_an_engine_file_that_cannot_be_loaded_stops_no_write(kb, monkeypatch):
    monkeypatch.setattr(live, "_engine_core", lambda name: None)
    assert live._menu_hints() == {}
    assert live._menu_rule() is None
    said = text(update({"antialias": "aa8"}, updated("antialias", menuRule=RULE + 5)))
    assert said == f"Updated 1 parameters on {NODE}, read back as asked."


def test_the_kb_file_is_the_one_paths_names():
    paths_spec = importlib.util.spec_from_file_location("t108_paths", REPO / "paths.py")
    paths = importlib.util.module_from_spec(paths_spec)
    paths_spec.loader.exec_module(paths)
    assert Path(live._kb_operators_file()) == paths.KB_OPERATORS


def test_the_clients_rule_number_is_the_engines():
    assert live._menu_rule() == RULE


def test_the_engine_modules_the_live_server_loads_need_only_the_standard_library():
    """The live server has neither the engine nor the repository root on its path."""
    import ast
    for name in ("menu_rule", "menu_index"):
        tree = ast.parse((ENGINE_CORE / f"{name}.py").read_text(encoding="utf-8"))
        at_import = set()
        for node in tree.body:                       # module level only
            if isinstance(node, ast.ImportFrom):
                assert not node.level, f"{name}: a relative import"
                at_import.add(node.module.split(".")[0])
            elif isinstance(node, ast.Import):
                at_import |= {a.name.split(".")[0] for a in node.names}
        assert at_import <= set(sys.stdlib_module_names), (name, at_import)


# =============================================================================
# What the answer says
# =============================================================================

def test_nothing_is_added_when_no_menu_was_involved():
    assert text(update({"seed": 2, "name": "x"})) == f"Updated 2 parameters on {NODE}, read back as asked."
    assert text(update({"type": "sparse"}, updated("type", menuChecked=1))) == (
        f"Updated 1 parameters on {NODE}, read back as asked.")


def test_a_value_written_as_another_word_has_its_line():
    repaired = {"wavetype": {"asked": "Sine", "written": "sin", "by": "the label of that word"},
                "antialias": {"asked": 3, "written": "aa4",
                              "by": "position 3 of the menu; write the word"}}
    said = text(update({"wavetype": "Sine", "antialias": 3, "seed": 2},
                       updated("wavetype", "antialias", "seed", menuChecked=2,
                               menuRepaired=repaired)))
    assert said == (f"Updated 3 parameters on {NODE}, read back as asked.\n"
                    "wavetype: 'Sine' written as 'sin' (the label of that word).\n"
                    "antialias: 3 written as 'aa4' (position 3 of the menu; write the word).")


def test_a_repair_beside_a_parameter_not_set():
    reply = updated("wavetype", menuChecked=1, failed=[{"name": "nope", "reason": "Property not found on node"}],
                    menuRepaired={"wavetype": {"asked": "SIN", "written": "sin", "by": "case"}})
    outcome = update({"wavetype": "SIN", "nope": 1}, reply)
    assert outcome["failure"]
    assert text(outcome).endswith("The ones set read back as asked.\n"
                                  "wavetype: 'SIN' written as 'sin' (case).")


def test_create_says_the_same_about_its_parameters():
    repaired = {"antialias": {"asked": "8x", "written": "aa8", "by": "the label of that word"}}
    said = text(create({"antialias": "8x"},
                       created(report("antialias", menuChecked=1, menuRepaired=repaired))))
    assert said == ("Created node: render1 (renderTOP) at /project1/render1\n"
                    "1 parameter set, read back as asked.\n"
                    "antialias: '8x' written as 'aa8' (the label of that word).\n"
                    "Placed at (0, 0); docked helpers moved with it.")


def test_a_report_of_repairs_that_is_not_one_adds_nothing():
    for odd in (None, [], "x", {"wavetype": "sin"}):
        assert text(update({"seed": 2}, updated("seed", menuRepaired=odd))) == (
            f"Updated 1 parameters on {NODE}, read back as asked.")


# --- an older component --------------------------------------------------------------
def _older(reply: dict) -> dict:
    data = {k: v for k, v in reply["data"].items() if k not in MENU}
    if isinstance(data.get("parameters"), dict):
        data["parameters"] = {k: v for k, v in data["parameters"].items() if k not in MENU}
    return {"data": data}


@pytest.mark.parametrize("properties", [
    {"wavetype": "Sine"}, {"antialias": 3}, {"seed": 2.5, "wavetype": {"mode": "constant", "val": "x"}}])
def test_an_older_component_is_said_not_to_check_a_word_or_a_whole_number(properties):
    said = text(update(properties, _older(updated(*properties))))
    assert said == f"Updated {len(properties)} parameters on {NODE}, read back as asked.\n{OLDER}"
    said = text(create(properties, _older(created(report(*properties)))))
    assert f"read back as asked.\n{OLDER}\nPlaced at" in said


@pytest.mark.parametrize("properties", [
    {"seed": 2.5}, {"active": True}, {"tx": {"mode": "expression", "expr": "1"}},
    {"wavetype": {"raw": "Sine"}}, {"seed": 0.5, "on": False}])
def test_an_older_component_is_not_mentioned_where_no_menu_value_can_be(properties):
    said = text(update(properties, _older(updated(*properties))))
    assert said == f"Updated {len(properties)} parameters on {NODE}, read back as asked."
    assert OLDER not in text(create(properties, _older(created(report(*properties)))))


def test_only_what_was_written_counts():
    """A word that was not set (the name is unknown) was not written unchecked."""
    reply = _older(updated("seed", failed=[{"name": "nope", "reason": "Property not found on node"}]))
    assert OLDER not in text(update({"seed": 0.5, "nope": "word"}, reply))
    reply = _older(created(report(failed=[{"name": "nope", "reason": "Property not found on node"}],
                                  readBackChecked=False)))
    assert OLDER not in text(create({"nope": "word"}, reply))


def test_the_sentence_about_an_unlisted_word_says_what_was_measured():
    """Ticket 93, TouchDesigner 2025.33550, set by script: a word a menu does not list
    becomes the menu's first entry (1,833 of 1,833 menus where it can be seen), and 78
    menus keep any word. Nothing beyond that report is said."""
    assert OLDER == (
        "This webserver component is older than this client (MCP API before 1.17.0) and "
        "does not check menu values: a word a menu does not list becomes the menu's first "
        "entry without an error (measured on TouchDesigner 2025.33550; 78 menus keep any "
        "word).")


# --- another rule ----------------------------------------------------------------------
def _other_rule(theirs, older) -> str:
    return (f"This webserver component judges menu values by rule {theirs} and this client "
            f"has rule {RULE}: update {older}, which has the older one.")


def test_a_component_with_an_older_rule_is_named():
    said = text(update({"wavetype": "sin"}, updated("wavetype", menuChecked=1, menuRule=RULE - 1)))
    assert said == (f"Updated 1 parameters on {NODE}, read back as asked.\n"
                    + _other_rule(RULE - 1, "the component"))


def test_a_component_with_a_newer_rule_names_the_client():
    said = text(create({"wavetype": "sin"},
                       created(report("wavetype", menuChecked=1, menuRule=RULE + 1))))
    assert "read back as asked.\n" + _other_rule(RULE + 1, "this client") + "\nPlaced" in said


def test_another_rule_is_not_mentioned_where_no_menu_value_can_be():
    said = text(update({"seed": 0.5}, updated("seed", menuRule=RULE + 1)))
    assert said == f"Updated 1 parameters on {NODE}, read back as asked."


def test_a_write_refused_whole_names_another_rule_too():
    refusal = ("lfo1 (LFO CHOP): 'wavetype' has no word 'cpr' in TouchDesigner 2025.33550. "
               "Its words: sin (Sine), tri (Triangle).")
    reply = {"error": f"Failed to update any properties (wavetype: {refusal})",
             "extra": {"failed": [{"name": "wavetype", "reason": refusal}], "menuRule": RULE - 1}}
    outcome = update({"wavetype": "cpr"}, reply)
    assert outcome["failure"]
    assert text(outcome) == (
        f"Failed: Failed to update any properties (wavetype: {refusal})\n"
        f"Nothing was set on {NODE} (asked: wavetype). Check the names with "
        f"get_td_node_parameters.\n" + _other_rule(RULE - 1, "the component"))
    reply["extra"]["menuRule"] = RULE
    assert text(update({"wavetype": "cpr"}, reply)).endswith("get_td_node_parameters.")
    del reply["extra"]["menuRule"]          # an older component refuses for another reason
    assert text(update({"wavetype": "cpr"}, reply)).endswith("get_td_node_parameters.")


def test_a_refused_menu_value_reads_as_the_rule_wrote_it():
    """A refusal needs no words of the client's: its reason is the rule's message."""
    reason = ("level1 (Level TOP): 'clamp' has no word 'cpr' in TouchDesigner 2025.33550. "
              "Its words: none (None), low (Low).")
    reply = updated("seed", failed=[{"name": "clamp", "reason": reason}])
    outcome = update({"seed": 2, "clamp": "cpr"}, reply)
    assert outcome["failure"] and f"  - clamp: {reason}\n" in text(outcome)


# =============================================================================
# A name the client makes itself is one line in the tool's row
# =============================================================================

def test_the_write_tools_make_the_two_names_and_no_other_tool_makes_any():
    making = {row.name: tuple(row.makes) for row in live.LIVE_TOOLS if row.makes}
    assert making == {"create_td_node": ("menuRaw", "menuHints"),
                      "update_td_node_parameters": ("menuRaw", "menuHints")}
    for name in making:
        row = next(r for r in live.LIVE_TOOLS if r.name == name)
        assert {"menuRaw", "menuHints"} <= set(contract.wire_names(row))
        assert not {"menuRaw", "menuHints"} & set(contract.input_schema(row)["properties"])


def test_a_made_name_is_sent_only_when_there_is_something_to_send():
    tool = contract.LiveTool(
        name="t", description="", risk="READ_ONLY", operation="t", method="POST", route="/t",
        args=(contract.Arg("a", {"type": "integer"}, send="always"),),
        makes={"twice": lambda arguments, sent: sent["a"] * 2,
               "never": lambda arguments, sent: contract.SKIP},
        answer=lambda reply, arguments, sent: [])
    assert contract.build_request(tool, {"a": 2}) == ("/t", {"a": 2, "twice": 4})
    assert contract.wire_names(tool) == ("a", "twice", "never")
