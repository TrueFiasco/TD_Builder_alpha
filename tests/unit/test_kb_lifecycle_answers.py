"""Operators TouchDesigner no longer creates, hard limits and the new name of a
renamed parameter are visible in the lookups that read KB/operators.json.

The corrections (kb_build/corrections.py) give a kept old operator `lifecycle`
and `successor`, and a parameter with a hard limit `min` / `max`. A field that
the tools drop on the way out would leave Claude building an operator that
cannot be created, so get_operator_info and get_parameter_detail must carry
them. Stand-in graph tests are KB-free; the real-KB test needs a KB built with
the corrections and skips on one built before them.
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_KB = _REPO / "KB"
_SERVER_CORE = _REPO / "MCP" / "server_core"
if str(_SERVER_CORE) not in sys.path:
    sys.path.insert(0, str(_SERVER_CORE))

import mcp_server as srv  # noqa: E402
import unified_graph_query as ugq  # noqa: E402


class _FakeGraph:
    def __init__(self, info):
        self._info = info

    def get_operator_info(self, name):
        return dict(self._info, name=name)


def _call(monkeypatch, graph, tool, args):
    monkeypatch.setattr(srv, "knowledge_graph", graph)
    return asyncio.run(srv._dispatch_tool(tool, args))[0].text


def _detail(monkeypatch, info, op, param):
    return _call(monkeypatch, _FakeGraph(info), "get_parameter_detail",
                 {"operator_name": op, "parameter_name": param})


POINTER = {"summary": "Layer TOP no longer exists in TouchDesigner 2025.33070. Use Layer Mix TOP.",
           "lifecycle": "replaced", "successor": "Layer Mix TOP", "wiki_parameters": {}}
DEPRECATED = {"summary": "Deprecated: Font SOP cannot be created ...",
              "lifecycle": "deprecated", "successor": "Text SOP",
              "wiki_parameters": {"text": {"code": "text", "type": "string"}}}


def test_a_pointer_says_where_its_parameters_went(monkeypatch):
    text = _detail(monkeypatch, POINTER, "Layer TOP", "top")
    assert text.startswith("Parameter 'top' not found on operator 'Layer TOP'")
    assert "Layer TOP no longer exists in TouchDesigner. Use Layer Mix TOP." in text


def test_a_renamed_pointer_says_renamed(monkeypatch):
    info = dict(POINTER, lifecycle="renamed", successor="FreeD In CHOP")
    text = _detail(monkeypatch, info, "FreeD CHOP", "port")
    assert "FreeD CHOP was renamed to FreeD In CHOP" in text


def test_a_deprecated_operators_parameter_carries_the_warning(monkeypatch):
    out = json.loads(_detail(monkeypatch, DEPRECATED, "Font SOP", "text"))
    assert out["code"] == "text"
    assert (out["operator_lifecycle"], out["successor"]) == ("deprecated", "Text SOP")
    assert out["warning"] == ("Font SOP is deprecated: TouchDesigner cannot create it; "
                              "use Text SOP instead.")


def test_a_deprecated_operators_miss_also_warns(monkeypatch):
    text = _detail(monkeypatch, DEPRECATED, "Font SOP", "nothing")
    assert text.startswith("Parameter 'nothing' not found") and "is deprecated" in text


def test_a_current_operator_gets_no_warning(monkeypatch):
    info = {"wiki_parameters": {"level": {"code": "level", "type": "float", "min": 0, "max": 1}}}
    out = json.loads(_detail(monkeypatch, info, "Level TOP", "level"))
    assert "warning" not in out and "operator_lifecycle" not in out
    assert (out["min"], out["max"]) == (0, 1), "a hard limit is shown"


def test_soft_or_absent_limits_add_no_keys(monkeypatch):
    info = {"wiki_parameters": {"gain": {"code": "gain", "type": "float"}}}
    out = json.loads(_detail(monkeypatch, info, "Math CHOP", "gain"))
    assert "min" not in out and "max" not in out


def test_compact_operator_info_carries_the_lifecycle(monkeypatch):
    out = json.loads(_call(monkeypatch, _FakeGraph(POINTER), "get_operator_info",
                           {"operator_name": "Layer TOP"}))
    assert (out["lifecycle"], out["successor"]) == ("replaced", "Layer Mix TOP")
    assert "Use Layer Mix TOP" in out["summary"]


def test_merge_keeps_the_lifecycle_from_operators_json():
    stub = type("Stub", (), {"_docked_dats_lookup": lambda self, fam, name: (None, [])})()
    merged = ugq.UnifiedGraphQuery._merge_operator_info(stub, {
        "example_data": None, "wiki_data": None, "has_wiki_docs": False,
        "has_enriched": True, "has_examples": False,
        "enriched_data": {"parameters": {}, "summary": "s", "lifecycle": "renamed",
                          "successor": "FreeD In CHOP"}})
    assert (merged["lifecycle"], merged["successor"]) == ("renamed", "FreeD In CHOP")


# --- the real knowledge base -------------------------------------------------------
@pytest.fixture(scope="module")
def kg():
    if not (_KB / "operators.json").exists():
        pytest.fail("KB not fetched: KB/operators.json is missing")
    with contextlib.redirect_stdout(io.StringIO()):
        return ugq.UnifiedGraphQuery(
            graphrag_json_path=str(_KB / "graphrag.json"),
            enhanced_graph_path=str(_KB / "knowledge_graph_enhanced.gpickle"),
            enriched_wiki_path=str(_KB / "operators.json"),
        )


@pytest.mark.requires_kb
def test_real_kb_pointer_and_deprecated(kg, monkeypatch):
    with contextlib.redirect_stdout(io.StringIO()):
        fd = kg.get_operator_info("FreeD CHOP")
    if not fd.get("lifecycle"):
        pytest.skip("this KB was built before the 2025.33070 corrections")
    assert fd["successor"] == "FreeD In CHOP"
    with contextlib.redirect_stdout(io.StringIO()):
        text = _call(monkeypatch, kg, "get_parameter_detail",
                     {"operator_name": "FreeD CHOP", "parameter_name": "port"})
        font = json.loads(_call(monkeypatch, kg, "get_parameter_detail",
                                {"operator_name": "Font SOP", "parameter_name": "text"}))
    assert "renamed to FreeD In CHOP" in text
    assert font["operator_lifecycle"] == "deprecated"


def test_a_group_names_the_parameters_a_script_must_use(monkeypatch):
    """`size` on Rectangle POP is a row in the dialog, not a parameter: op.par.size
    fails, sizeu and sizev work. "type": "unknown" told the reader nothing."""
    info = {"wiki_parameters": {
        "size": {"code": "size", "tuple_group": True, "tuple_components": ["sizeu", "sizev"]},
        "sizeu": {"code": "sizeu", "type": "float", "default": 1.0}}}
    out = json.loads(_detail(monkeypatch, info, "Rectangle POP", "size"))
    assert out["type"] == "group" and out["members"] == ["sizeu", "sizev"]
    assert "members" not in json.loads(_detail(monkeypatch, info, "Rectangle POP", "sizeu"))
    for params in (info["wiki_parameters"], list(info["wiki_parameters"].values())):
        compact = json.loads(_call(monkeypatch, _FakeGraph({"wiki_parameters": params}),
                                   "get_operator_info", {"operator_name": "Rectangle POP"}))
        assert compact["parameters"] == {"size": "group", "sizeu": "float"}


# --- parameters TouchDesigner renamed ----------------------------------------------
EXTRUDE = {"wiki_parameters": {
    "taper": {"code": "taper", "display_name": "Taper", "type": "float", "default": 0.0,
              "former_names": ["inset"]},
    "axis": {"code": "axis", "type": "menu"}}}


@pytest.mark.parametrize("as_list", [False, True])
def test_an_old_parameter_name_answers_with_the_current_one(monkeypatch, as_list):
    """TouchDesigner still accepts `inset`, so "not found" with no hint is a dead end."""
    info = EXTRUDE if not as_list else {"wiki_parameters": list(EXTRUDE["wiki_parameters"].values())}
    out = json.loads(_detail(monkeypatch, info, "Extrude POP", "Inset"))
    assert (out["code"], out["requested_parameter"]) == ("taper", "Inset")
    assert "'Inset' is now called 'taper'" in out["_note"]
    now = json.loads(_detail(monkeypatch, info, "Extrude POP", "taper"))
    assert now["former_names"] == ["inset"] and "_note" not in now
    assert "former_names" not in json.loads(_detail(monkeypatch, info, "Extrude POP", "axis"))
    assert _detail(monkeypatch, info, "Extrude POP", "nothing").startswith("Parameter 'nothing' not")


class _UsageGraph(_FakeGraph):
    """Examples that set `used` on the operator, two uses in all."""
    def __init__(self, info, *used):
        super().__init__(info)
        self._used = used

    def resolve_operator(self, name):
        return {"status": "ok", "operators": [{"name": name, "family": "POP",
                                               "tokens": ["extrudePOP"]}]}

    def parameter_usage_summary(self, ref, parameter_name):
        return {"operator": ref["name"], "used_in": {"instances": 2, "examples": 1},
                "parameters": [{"name": u, "set_on": 1} for u in self._used
                               if parameter_name in (None, u)]}


def _usage(monkeypatch, graph, param=None):
    return json.loads(_call(monkeypatch, graph, "find_parameter_usage",
                            {"operator_type": "Extrude POP", "parameter_name": param}))


def test_usage_is_found_under_the_old_and_the_current_name(monkeypatch):
    old, new = _UsageGraph(EXTRUDE, "inset"), _UsageGraph(EXTRUDE, "taper")
    out = _usage(monkeypatch, old, "taper")
    assert out["parameters"] == [{"name": "inset", "set_on": 1, "now_called": "taper"}]
    assert out["message"] == "The examples set 'taper' under its old name 'inset'."
    assert _usage(monkeypatch, old, "inset")["parameters"][0]["now_called"] == "taper"
    out = _usage(monkeypatch, new, "inset")
    assert out["parameters"] == [{"name": "taper", "set_on": 1}]
    assert out["message"] == "'inset' is now called 'taper'."
    assert "now_called" in _usage(monkeypatch, old)["parameters"][0], "in the full list too"


def test_usage_of_a_renamed_parameter_nobody_sets(monkeypatch):
    out = _usage(monkeypatch, _UsageGraph(EXTRUDE, "axis"), "inset")
    assert out["_resolution"] == "renamed-parameter" and out["parameters"] == []
    assert "now called 'taper'" in out["message"]


def test_validate_warns_about_an_old_name_and_still_refuses_a_wrong_one(tmp_path):
    for p in (str(_REPO), str(_REPO / "MCP" / "engine")):
        if p not in sys.path:
            sys.path.insert(0, p)
    from core.operator_registry import OperatorRegistry
    from validation.semantic_validator import SemanticValidator
    kb = tmp_path / "operators.json"
    kb.write_text(json.dumps({"operators": [
        {"type": "operator", "name": "Extrude POP", "family": "POP", "build_token": "POP:extrude",
         "parameters": list(EXTRUDE["wiki_parameters"].values())}]}), encoding="utf-8")
    check = SemanticValidator(OperatorRegistry(kb)).validate

    def design(**params):
        return {"operators": [{"family": "POP", "type": "extrude", "path": "/ex",
                               "parameters": params}]}
    rep = check(design(inset=0.2))
    assert rep.status == "PASS" and not rep.errors
    (w,) = rep.warnings
    assert w.code == "RENAMED_PARAMETER" and "now called 'taper'" in w.message
    assert not check(design(taper=0.2)).warnings
    rep = check(design(nothing=1, inset=1))
    assert rep.status == "FAIL" and [e.code for e in rep.errors] == ["UNKNOWN_PARAMETER"]
    assert len(rep.warnings) == 1
