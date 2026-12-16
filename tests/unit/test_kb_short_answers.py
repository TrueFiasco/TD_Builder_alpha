"""KB lookups take any operator spelling, answer short, and say why they are empty.

Found on the real KB:

  * find_parameter_usage answered [] for 'Noise TOP' and 'noiseTOP' (only
    'TOP:noise' matched; bare 'noise' silently mixed CHOP and TOP), and
    find_operator_combination answered [] for 'Noise TOP' + 'Level TOP'. An AI
    caller reads [] as "nobody uses this".
  * The parameter matched by substring: 'type' also counted 'inputfiltertype'.
  * An unknown operator came back as `null` / [] from query_graph and
    find_operator_examples.
  * find_parameter_usage and query_graph defaulted to the long form (~20-23 KB
    in parts); find_operator_examples had no short form at all.

Drives the real call_tool over the real knowledge graph (requires_kb).
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.requires_kb

REPO = Path(__file__).resolve().parents[2]
KB = REPO / "KB"
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

import mcp_server as srv  # noqa: E402

BUDGET = 24 * 1024


@pytest.fixture(scope="module")
def kg():
    if not (KB / "operators.json").exists():
        pytest.fail("KB not fetched: KB/operators.json is missing")
    import unified_graph_query as ugq
    with contextlib.redirect_stdout(io.StringIO()):
        return ugq.UnifiedGraphQuery(
            graphrag_json_path=str(KB / "graphrag.json"),
            enhanced_graph_path=str(KB / "knowledge_graph_enhanced.gpickle"),
            enriched_wiki_path=str(KB / "operators.json"),
        )


@pytest.fixture(autouse=True)
def server_on_real_graph(kg, monkeypatch):
    monkeypatch.setattr(srv, "_KB_STATUS", "ready")
    monkeypatch.setattr(srv, "knowledge_graph", kg)


def _call(tool, args):
    with contextlib.redirect_stdout(io.StringIO()):
        text = asyncio.run(srv.call_tool(tool, args))[0].text
    assert len(text.encode("utf-8")) < BUDGET, (tool, args, len(text))
    return text


def _json(tool, args):
    return json.loads(_call(tool, args))


# --- find_parameter_usage -----------------------------------------------------
@pytest.mark.parametrize("spelling", ["Noise TOP", "noiseTOP", "TOP:noise", "noise TOP"])
def test_parameter_usage_accepts_every_spelling(spelling):
    d = _json("find_parameter_usage", {"operator_type": spelling, "parameter_name": "type"})
    assert d["operator"] == "Noise TOP"
    [p] = d["parameters"]
    assert p["name"] == "type" and p["set_on"] > 0
    assert set(p["values"]) <= {"perlin2d", "perlin3d", "perlin4d", "simplex2d", "simplex3d",
                                "simplex4d", "randomgpu", "sparse", "hermite", "harmonic",
                                "random", "alligator"}, p["values"]  # no substring matches
    assert p["examples"] and "example_id=" in d["_note"]


def test_class_style_and_build_token_spellings_resolve():
    a = _json("find_parameter_usage", {"operator_type": "moviefileinTOP",
                                       "parameter_name": "file"})
    assert a["operator"] == "Movie File In TOP" and a["parameters"]
    g = _json("find_parameter_usage", {"operator_type": "Geo COMP",
                                       "parameter_name": "instanceop"})
    assert g["operator"] == "Geometry COMP" and g["parameters"]


def test_python_class_spelling_from_kb_recipes_resolves():
    # KB recipes tell the model to call find_parameter_usage('compositeTOP_Class', ...)
    d = _json("find_parameter_usage", {"operator_type": "compositeTOP_Class",
                                       "parameter_name": "operand"})
    assert d["operator"] == "Composite TOP" and d["parameters"]
    e = _json("find_operator_examples", {"operator": "feedbackTOP_Class"})
    assert e["operator"] == "Feedback TOP" and e["examples"]


def test_bare_name_says_which_operators_it_covered():
    d = _json("find_parameter_usage", {"operator_type": "noise", "parameter_name": "type"})
    assert d["_resolution"] == "multi-family"
    assert set(d["_families"]) >= {"CHOP", "TOP"}
    assert "Noise TOP" in d["message"] and "Noise CHOP" in d["message"]
    assert {s["operator"] for s in d["by_operator"]} >= {"Noise TOP", "Noise CHOP"}


def test_unknown_operator_is_said_to_be_unknown():
    d = _json("find_parameter_usage", {"operator_type": "Noize TOP", "parameter_name": "type"})
    assert d["_resolution"] == "unknown-operator"
    assert "Noise TOP" in d["suggestions"] and "not an operator" in d["message"]


def test_unknown_parameter_is_said_to_be_unknown():
    d = _json("find_parameter_usage", {"operator_type": "Noise TOP",
                                       "parameter_name": "bogusparam"})
    assert d["parameters"] == [] and d["_resolution"] == "unknown-parameter"
    assert "has no parameter 'bogusparam'" in d["message"]


def test_known_parameter_never_set_and_operator_in_no_example_say_so():
    d = _json("find_parameter_usage", {"operator_type": "Point Generator POP",
                                       "parameter_name": "numpoints"})
    assert d["_resolution"] == "no-examples" and "gap in the examples" in d["message"]
    # a real parameter on an operator used in examples, but never changed there
    srv_d = _json("find_parameter_usage", {"operator_type": "Noise TOP"})
    set_names = {p["name"] for p in srv_d["parameters"]}
    info = srv.knowledge_graph.get_operator_info("Noise TOP")
    unset = sorted(set(info["wiki_parameters"]) - set_names)
    assert unset, "fixture premise: some Noise TOP parameter is never changed"
    d = _json("find_parameter_usage", {"operator_type": "Noise TOP",
                                       "parameter_name": unset[0]})
    assert d["_resolution"] == "parameter-not-set" and "default" in d["message"]


def test_default_is_short_and_long_form_is_opt_in():
    short = _call("find_parameter_usage", {"operator_type": "Noise TOP", "parameter_name": "type"})
    assert len(short) < 2048
    long_ = _json("find_parameter_usage", {"operator_type": "Noise TOP",
                                           "parameter_name": "type", "compact": False})
    hits = long_["results"] if "_part" in long_ else long_
    assert hits and all(h["operator_type"] == "TOP:noise" for h in hits)
    assert all(h["parameter_name"] == "type" for h in hits)


# --- find_operator_combination ------------------------------------------------
@pytest.mark.parametrize("ops", [["Noise TOP", "Level TOP"], ["noiseTOP", "levelTOP"],
                                 ["TOP:noise", "TOP:level"]])
def test_combination_accepts_every_spelling(ops):
    d = _json("find_operator_combination", {"operator_types": ops})
    exs = d["results"] if isinstance(d, dict) and "_part" in d else d
    assert isinstance(exs, list) and exs


def test_combination_bridges_display_name_and_create_token():
    # Composite TOP is recorded as 'TOP:comp'; Geometry COMP as 'COMP:geo'.
    d = _json("find_operator_combination",
              {"operator_types": ["Geometry COMP", "Camera COMP", "Render TOP"],
               "require_connection": False})
    exs = d["results"] if isinstance(d, dict) and "_part" in d else d
    assert isinstance(exs, list) and exs


def test_combination_names_unknown_and_ambiguous_entries():
    d = _json("find_operator_combination", {"operator_types": ["Noize TOP", "noise"]})
    assert d["unknown"][0]["name"] == "Noize TOP"
    assert "Noise TOP" in d["unknown"][0]["suggestions"]
    assert d["ambiguous"][0]["name"] == "noise"
    assert "Noise CHOP" in d["ambiguous"][0]["operators"]


def test_combination_without_a_match_says_why():
    d = _json("find_operator_combination",
              {"operator_types": ["Point Generator POP", "Null POP"]})
    assert d["_resolution"] == "no-match" and d["examples"] == []
    assert "Point Generator POP" in d["message"]


# --- find_operator_examples ------------------------------------------------------
def test_examples_default_is_a_brief_and_example_id_gives_the_full_one():
    d = _json("find_operator_examples", {"operator": "Noise TOP"})
    assert d["operator"] == "Noise TOP" and d["examples"]
    ex = d["examples"][0]
    assert set(ex) >= {"example_id", "operators", "connections"}
    assert all(isinstance(t, str) for t in ex["operators"].values())
    # only the queried operator's own settings, never every operator's
    assert all(ex["operators"][name] == "TOP:noise" for name in ex.get("parameters", {}))
    full = _json("find_operator_examples", {"operator": "Noise TOP",
                                            "example_id": ex["example_id"]})
    assert full["example_id"] == ex["example_id"]
    assert all("parameters" in o for o in full["operators"])
    assert len(full["operators"]) == len(ex["operators"])


def test_examples_compact_false_is_the_old_full_list():
    d = _json("find_operator_examples", {"operator": "Null CHOP", "compact": False})
    assert isinstance(d, list) and "text_explanation" in d[0]


def test_unknown_example_id_and_operator_say_so():
    d = _json("find_operator_examples", {"operator": "Noise TOP", "example_id": "TOP/nope"})
    assert d["_resolution"] == "unknown-example"
    u = _json("find_operator_examples", {"operator": "Noize TOP"})
    assert u["_resolution"] == "unknown-operator" and "Noise TOP" in u["suggestions"]


# --- query_graph ---------------------------------------------------------------
def test_family_default_lists_every_documented_name():
    d = _json("query_graph", {"command": "family", "family": "TOP"})
    assert "Noise TOP" in d["operators"] and d["count"] == len(d["operators"])
    # the old default listed only operators that appear in examples (93 TOPs)
    assert d["count"] > 140


def test_family_unknown_is_an_error_naming_the_families():
    text = _call("query_graph", {"command": "family", "family": "XYZ"})
    assert text.startswith("Error") and "CHOP, TOP" in text


def test_params_default_has_types_defaults_and_menu_tokens():
    d = _json("query_graph", {"command": "params", "operator": "Noise TOP"})
    assert d["parameters"]["type"]["menu"] and "default" in d["parameters"]["type"]
    assert "description" not in d["parameters"]["type"]


@pytest.mark.parametrize("command", ["params", "related"])
def test_unknown_operator_in_query_graph_says_so(command):
    d = _json("query_graph", {"command": command, "operator": "Noize TOP"})
    assert d["_resolution"] == "unknown-operator"


def test_parameter_detail_unknown_operator_suggests_names():
    text = _call("get_parameter_detail", {"operator_name": "Noize TOP",
                                          "parameter_name": "type"})
    assert "not found" in text and "Noise TOP" in text


def test_similar_networks_unknown_id_says_so():
    d = _json("find_similar_networks", {"example_id": "nope/nope"})
    assert d["_resolution"] == "unknown-example"
