"""The checked TouchDesigner facts of ticket 05 reach what an agent reads.

HERMETIC: the notes and recipes are read from kb_build/, the names they use are
checked against the tracked measurement of the build the KB follows
(corrections_data/measured_names_*.txt), and the answers come from the MCP tools
over a small registry made here. No KB, no ML deps, nothing from the main tree.

WHY. The build matches a note to its operator by exact name and says nothing when
none matches, so a note with a mistyped operator or parameter never reaches the KB
and no build log shows it.
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import re
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO / "kb_build"), str(REPO / "MCP" / "server_core")):
    if p not in sys.path:
        sys.path.insert(0, p)

import common as C  # noqa: E402
import corrections  # noqa: E402
import ingest_concepts  # noqa: E402
import ingest_recipes  # noqa: E402

CENSUS = REPO / "eval" / "ground_truth" / "td_census.json"


@pytest.fixture(scope="module")
def measured():
    """{operator name: its parameter names} on the TouchDesigner build of the census."""
    return corrections.load(C.source_td_build(CENSUS))[1]


# --- every note names something real ---------------------------------------------
QUOTED = re.compile(r"\b([A-Za-z][A-Za-z0-9]*)='")      # cyclic='no' -> cyclic


def unknown_names(summary_notes: dict, param_rules: dict, measured: dict) -> list[str]:
    """The notes the build would drop, or that name a parameter their operator lacks."""
    bad = []
    for (fam, name), text in summary_notes.items():
        if name not in measured or not name.endswith(f" {fam}"):
            bad.append(f"note on {fam} {name!r}: no such operator")
        else:
            bad += [f"note on {name}: no parameter {c}"
                    for c in QUOTED.findall(text) if c not in measured[name]]
    for (fam, name, code), text in param_rules.items():
        if name not in measured or not name.endswith(f" {fam}"):
            bad.append(f"rule on {fam} {name!r}: no such operator")
        else:
            bad += [f"rule on {name}.{code}: no parameter {c}"
                    for c in [code, *QUOTED.findall(text)] if c not in measured[name]]
    return bad


def test_every_note_names_a_real_operator_and_parameter(measured):
    assert unknown_names(C.OP_SUMMARY_NOTES, C.PARAM_RULES, measured) == []


@pytest.mark.parametrize("notes, rules", [
    ({("CHOP", "Look Up CHOP"): "NOTE: x"}, {}),
    ({("TOP", "Lookup CHOP"): "NOTE: x"}, {}),
    ({("CHOP", "Lookup CHOP"): "NOTE: set cycle='no'"}, {}),
    ({}, {("CHOP", "Null CHOP", "cooktypes"): "x"}),
    ({}, {("CHOP", "Null Chop", "cooktype"): "x"}),
])
def test_a_note_the_build_would_drop_is_caught(notes, rules, measured):
    assert len(unknown_names(notes, rules, measured)) == 1


def test_every_recipe_names_real_operators_and_parameters(measured):
    bad = []
    for r in ingest_recipes.RECIPES:
        bad += [f"{r['id']}: no operator {o}" for o in r["ops"] if o not in measured]
        codes = set().union(*(measured.get(o, set()) for o in r["ops"]))
        bad += [f"{r['id']}: no parameter {c}" for c in QUOTED.findall(r["text"]) if c not in codes]
    assert bad == []


# --- the notes reach get_operator_info and get_parameter_detail --------------------
@pytest.fixture(scope="module")
def ask(tmp_path_factory):
    """Call an MCP lookup over a registry the build's own function wrote its notes to."""
    import mcp_server as srv
    import unified_graph_query as ugq

    params: dict[tuple[str, str], set[str]] = {k: set() for k in C.OP_SUMMARY_NOTES}
    for fam, name, code in C.PARAM_RULES:
        params.setdefault((fam, name), set()).add(code)
    ops = [{"name": name, "family": fam, "summary": f"What the {name} does.",
            "parameters": [{"code": c, "type": "string", "description": "Its help text."}
                           for c in sorted(codes)]}
           for (fam, name), codes in params.items()]
    C.enrich_param_rules(ops)
    folder = tmp_path_factory.mktemp("registry")
    (folder / "operators.json").write_text(json.dumps({"operators": ops}), encoding="utf-8")
    # A graph file without a receipt loads as an empty graph: only the documentation
    # lookup is under test.
    (folder / "graph.gpickle").write_bytes(b"no receipt")
    with contextlib.redirect_stdout(io.StringIO()):
        kg = ugq.UnifiedGraphQuery(graphrag_json_path=str(folder / "none.json"),
                                   enhanced_graph_path=str(folder / "graph.gpickle"),
                                   enriched_wiki_path=str(folder / "operators.json"))

    def call(tool, **args):
        with pytest.MonkeyPatch.context() as mp, contextlib.redirect_stdout(io.StringIO()):
            mp.setattr(srv, "knowledge_graph", kg)
            return json.loads(asyncio.run(srv._dispatch_tool(tool, args))[0].text)
    return call


@pytest.mark.parametrize("fam, name", C.OP_SUMMARY_NOTES)
def test_a_note_is_in_the_operators_answer(ask, fam, name):
    summary = ask("get_operator_info", operator_name=name)["summary"]
    assert summary == f"What the {name} does. {C.OP_SUMMARY_NOTES[(fam, name)]}"


@pytest.mark.parametrize("fam, name, code", C.PARAM_RULES)
def test_a_rule_is_in_the_parameters_answer(ask, fam, name, code):
    detail = ask("get_parameter_detail", operator_name=name, parameter_name=code)
    assert detail["description"] == f"Its help text. {C.PARAM_RULES[(fam, name, code)]}"


# --- which facts, so none is lost in a later edit ----------------------------------
@pytest.mark.parametrize("name, parts", [
    ("Lookup CHOP", ["index1 and index2", "cyclic='no'"]),
    ("Math CHOP", ["(input + preoff) * gain + postoff", "chanop='len'"]),
    ("Function CHOP", ["Input 0 is the y value (atan2) or the base (pow)"]),
    ("Expression CHOP", ["every sample in Python"]),
    ("Timer CHOP", ["segdat", "deferpars", "ondone", "onInitialize", "pulsing the next one's start"]),
    ("Feedback CHOP", ["no channels", "seed the loop"]),
    ("GLSL TOP", ["sTD3DInputs", "not by wire number", "TDImageStoreOutput()"]),
    ("GLSL Multi TOP", ["sTD3DInputs", "not by wire number", "TDImageStoreOutput()"]),
    ("GLSL MAT", ["need no declaration", "uTDMats[]", "TDEnvLightingPBR()"]),
    ("PBR MAT", ["Never pulse outputshader from a script"]),
    ("Phong MAT", ["Never pulse outputshader from a script"]),
    ("Script TOP", ["copyNumpyArray()", "locked", "modoutsidecook"]),
    ("Annotate COMP", ["nodeWidth", "findChildren(includeUtility=True)"]),
    ("Geometry COMP", ["torus1", "render and display off"]),
])
def test_the_operator_facts(ask, name, parts):
    summary = ask("get_operator_info", operator_name=name)["summary"]
    assert [p for p in parts if p not in summary] == []


@pytest.mark.parametrize("name, code, part", [
    ("Shuffle CHOP", "method", "even and odd samples"),
    ("POP to CHOP", "downloadtype", "The POP itself (points(), bounds(), numPoints()) is never behind"),
    ("Null CHOP", "cooktype", "The chain above it still cooks"),
    ("Feedback TOP", "format", "clamps without a warning"),
    ("GLSL Multi TOP", "npasses", "previous output as input 0"),
    ("GLSL POP", "npasses", "with prevpassoutput on and also off"),
    ("PBR MAT", "outputshader", "Never pulse"),
    ("Phong MAT", "outputshader", "Never pulse"),
    *((m, c, "only with blending on") for m, c in [
        ("Constant MAT", "alpha"), ("Point Sprite MAT", "alpha"), ("Wireframe MAT", "alpha"),
        ("PBR MAT", "alphafront"), ("Phong MAT", "alphafront")]),
    ("Text DAT", "language", "starts at language='text'"),
    ("CHOP Execute DAT", "fromop", "that is chop. fromop and executeloc affect Tscript only"),
    ("DAT Execute DAT", "fromop", "that is dat. fromop and executeloc affect Tscript only"),
    ("OP Execute DAT", "fromop", "that is op. fromop and executeloc affect Tscript only"),
    ("Parameter Execute DAT", "fromop", "that is op. fromop and executeloc affect Tscript only"),
    ("Panel Execute DAT", "fromop", "that is panels. fromop and executeloc affect Tscript only"),
    ("Execute DAT", "fromop", "fromop and executeloc affect Tscript only"),
])
def test_the_parameter_facts(ask, name, code, part):
    assert part in ask("get_parameter_detail", operator_name=name, parameter_name=code)["description"]


def test_the_delete_pop_is_not_blamed_for_stale_reads():
    """Ticket 43 F9: its counts are right in the same script; the POP to CHOP lags."""
    assert "stale" not in C.OP_SUMMARY_NOTES.get(("POP", "Delete POP"), "")


# --- recipes and concepts: the row's text is what search embeds and indexes --------
@pytest.mark.parametrize("rid, job, parts", [
    ("render_pop_in_geometry", "Render a POP in a Geometry COMP",
     ["render flag", "render and display off", "material='./mat'"]),
    ("instance_from_pop", "Instance geometry straight from a POP",
     ["instanceop at the Null POP", "'P(0)'", "'P(1)'", "'P(2)'"]),
    ("component_inputs", "Give a component inputs",
     ["no input connectors until an In operator", "connectorder", "nothing is wired from outside"]),
    ("feedback_loop_3d", "Feedback loop on a 3D texture",
     ["outputs 2D", "Wire the 3D source into the Feedback TOP"]),
    ("glsl_mat_one_dat", "Write a GLSL Material in one DAT",
     ["TD_VERTEX_SHADER", "TD_PIXEL_SHADER", "both vdat and pdat"]),
    ("pop_motion_math_combine", "Move POP points without a shader",
     ["'abs'", "'sign'", "'ifelse'", "_StepSeconds"]),
])
def test_a_recipe_becomes_a_searchable_row(rid, job, parts):
    row = {r["id"]: r for r in ingest_recipes.build(None)}[f"recipe:{rid}"]
    assert (row["chunk_type"], row["meta"]["__source_store"]) == ("recipe", C.STORE_RECIPE)
    assert row["text"].startswith(f"RECIPE — {job}")
    assert [p for p in parts if p not in row["text"]] == []


def _concept_rows(monkeypatch, tmp_path, terms):
    (tmp_path / "concept_semantic_descriptions.yaml").write_text(
        "".join(f"{t}: What it means.\n" for t in terms), encoding="utf-8")
    monkeypatch.setattr(C, "HAIKU", tmp_path)
    return {r["meta"]["term"]: r["text"]
            for r in ingest_concepts.build(types.SimpleNamespace(operators=[]))}


def test_concept_notes_are_in_the_concepts_row(monkeypatch, tmp_path):
    rows = _concept_rows(monkeypatch, tmp_path, [*ingest_concepts.CONCEPT_NOTES, "Bloom"])
    end = " [hydrate: operators.json#concepts]"
    for term, note in ingest_concepts.CONCEPT_NOTES.items():
        assert rows[term] == f"CONCEPT: {term} — What it means. {note}{end}"
    assert rows["Bloom"] == f"CONCEPT: Bloom — What it means.{end}"
    assert "nothing pulls does not cook" in rows["Cook"]
    assert "about 2x in an Expression CHOP" in rows["Optimized Python Expressions"]
    assert "~ to exclude" in rows["Pattern Matching"]


def test_a_concept_note_without_its_concept_stops_the_build(monkeypatch, tmp_path):
    with pytest.raises(ValueError, match="Pattern Matching"):
        _concept_rows(monkeypatch, tmp_path, ["Cook", "Optimized Python Expressions"])
