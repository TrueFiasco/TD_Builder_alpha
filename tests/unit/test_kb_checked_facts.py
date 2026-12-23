"""The checked TouchDesigner facts of tickets 05 and 42 to 47 reach what an agent reads.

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
import ingest_python  # noqa: E402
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
    ("Geometry COMP", ["torus1", "a Torus POP on 2025.33550", "render and display off"]),
    # tickets 42 to 47
    ("Timer CHOP", ["already ready before any pulse", "second input", "lastCycle() is a method",
                    "goTo(fraction=0.5) acts inside the same script"]),
    ("GLSL MAT", ["TDTexCoord(0) gives no texture coordinates", "TDTexAttrib_Tex(0)", "<name>_vertex"]),
    ("PBR MAT", ["almost black", "Set metallic to 0 for a non-metal", "a third as bright as a Phong MAT"]),
    ("Delete POP", ["attr0func='lt'", "x below 0"]),
    ("Particle POP", ["PartVel and PartForce (float3)", "stands still and reports nothing"]),
    ("Feedback POP", ["stands still and reports nothing", "one removed stays"]),
    ("GLSL POP", ["a stub that writes nothing", "no attribute appears and the writes are lost"]),
    ("Point Sprite MAT", ["point primitives of a POP", "PointScale"]),
    ("Depth MAT", ["hides only what is drawn after it", "larger draws earlier"]),
    ("Render TOP", ["no tone mapping or exposure parameter"]),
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
    # ticket 42
    ("Geometry COMP", "instanceop", "Correction: not only a CHOP or DAT."),
    ("Geometry COMP", "instanceop", "one copy is drawn and nothing is reported"),
    ("Geometry COMP", "instancetx", "sits at the origin, with no warning"),
    ("Geometry COMP", "instancefirstrow", "the header row counts as data"),
    ("Geometry COMP", "instancecountmode", "must have the same length"),
    ("Geometry COMP", "numinstances", "Above it the COMP errors and draws nothing"),
    ("Geometry COMP", "instancecolormode", "with 'replace' too (seen with a Constant MAT)"),
    ("LFO CHOP", "timeslice", "it gives one sample"),
    ("Noise CHOP", "channelname", "10 seconds long (600 samples at 60 fps)"),
    # ticket 43
    ("GLSL POP", "outputattrs", "Create Attributes page can be written without being listed here"),
    ("GLSL POP", "initoutputattrs", "keeps what its buffer held"),
    ("GLSL POP", "const0value", "recompiles the shader"),
    ("GLSL Copy POP", "ptcomputedat", "TDCopyIndex() still counts"),
    ("Sphere POP", "texture", "puts Tex on the vertices"),
    ("Point Generator POP", "createpointprim", "its own point primitive"),
    ("Particle POP", "birthrate", "where particles start, not how many are born"),
    ("Particle POP", "maxparticles", "A hard limit without a warning"),
    ("Particle POP", "initializepulse", "holds 0 points and waits for startpulse"),
    ("Feedback POP", "initializepulse", "its output is its input"),
    ("Force Radial POP", "radial", "already pushes particles away"),
    ("Force Radial POP", "globforcemult", "0 by default"),
    ("Force Radial POP", "windspeedmult", "0 by default"),
    ("Attribute POP", "notificationifexists", "warns every frame"),
    ("Math Mix POP", "comb0oper", "the order of setting them does not matter"),
    ("Math Combine POP", "comb0oper", "the order of setting them does not matter"),
    ("Rectangle POP", "sizeu", "old name sizex still sets it from a script on 2025.33550"),
    # ticket 44
    ("PBR MAT", "normalmap", "the Render TOP, not this MAT, shows a warning"),
    ("Environment Light COMP", "envlightmap", "adds nothing at all (seen with a PBR MAT)"),
    ("Light COMP", "attenuated", "turning it on was not tried"),
    ("GLSL MAT", "vec0name", "an undefined value, not 0"),
    ("GLSL MAT", "sampler0name", "Declare it in the shader too"),
    # ticket 45
    ("Timer CHOP", "initialize", "called again that many frames later"),
    ("Timer CHOP", "start", "on the frame onInitialize returns 0 the order is"),
    ("Timer CHOP", "start", "From ready it does not call onInitialize, so a reset placed there"),
    ("Timer CHOP", "callbacks", "once per elapsed frame"),
    ("Timer CHOP", "delay", "whileTimerActive is not called"),
    ("Timer CHOP", "outtimerpulse", "not at the end of the length"),
    ("Timer CHOP", "outcycle", "leaves cycles at 0"),
    ("Timer CHOP", "gotodone", "On a timer that does not cycle"),
    ("Timer CHOP", "cycle", "onCycleStart is never called for the first cycle"),
    ("Timer CHOP", "cycleendalert", "alertDone is True only"),
    ("Timer CHOP", "ondone", "loops every 11 frames"),
    ("Timer CHOP", "deferpars", "calls onInitialize although the run goes on"),
    ("Timer CHOP", "play", "only the running count"),
    ("Timer CHOP", "channelcolumns", "segment.custom gives 0.0"),
    ("Timer CHOP", "segmethod", "ends in the segment's index"),
    ("Timer CHOP", "lengthtype", "Only gotodone ends the timer"),
    # ticket 46
    *((comp, code, part) for comp in ("Base COMP", "Container COMP", "Geometry COMP", "Widget COMP")
      for code, part in [("ext0object", "Keep this parameter in constant mode"),
                         ("reinitextensions", "everything kept on self is lost"),
                         ("iop0op", "write './name' for an operator inside")]),
])
def test_the_parameter_facts(ask, name, code, part):
    assert part in ask("get_parameter_detail", operator_name=name, parameter_name=code)["description"]


def test_the_delete_pop_is_not_blamed_for_stale_reads():
    """Ticket 43 F9: its counts are right in the same script; the POP to CHOP lags."""
    assert "stale" not in C.OP_SUMMARY_NOTES.get(("POP", "Delete POP"), "")


@pytest.mark.parametrize("fam, name, wiki, right", [  # ticket 44 F7, F8
    ("SOP", "Material SOP",
     "Note: The Material parameter in Object Components will override material attributes "
     "assigned to geometry using the Material SOP .", "the Material SOP wins"),
    ("TOP", "Render TOP", "The Geometry object needs to have a Material assigned to it.",
     "drawn with a built-in lit white one"),
    ("COMP", "Geometry COMP",
     "Every Geometry component needs a Material ( MAT ) operator to apply to the surface.",
     "with none it is drawn with a built-in lit white one"),
])
def test_a_wrong_sentence_about_materials_is_replaced(fam, name, wiki, right):
    ops = [{"family": fam, "name": name, "summary": wiki}]
    C.enrich_param_rules(ops)
    assert right in ops[0]["summary"]
    assert not re.search(r"\bneeds\b|will override", ops[0]["summary"])


def test_the_corpus_callback_that_never_fires_is_corrected():
    """Ticket 46 F25: TouchDesigner does not call an extension's onParValueChange."""
    corpus = {"onParValueChange": {"description": "Fires when Extension parameter changes.",
                                   "signature": "onParValueChange(par, prev)"},
              "onPulse": {"description": "Fires on a pulse."}}
    rows = {r["meta"]["callback"]: r["text"] for r in ingest_python.callback_rows(corpus)}
    assert "Fires when" not in rows["onParValueChange"]
    assert "Parameter Execute DAT inside the component" in rows["onParValueChange"]
    assert rows["onPulse"] == "Callback onPulse: Fires on a pulse."
    with pytest.raises(ValueError, match="onParValueChange"):
        ingest_python.callback_rows({"onPulse": {}})


def test_an_empty_callback_corpus(monkeypatch):
    """It gives no rows, as before; while a correction waits for its callback it stops the
    build, or the correction would be dropped without a word."""
    with pytest.raises(ValueError, match="onParValueChange"):
        ingest_python.callback_rows({})
    monkeypatch.setattr(ingest_python, "CALLBACK_FIXES", {})
    assert ingest_python.callback_rows({}) == []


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
    # tickets 42 to 47
    ("instance_sources", "What can drive instancing",
     ["header words", "r g b a", "'P(0)'", "all sources must then have the same length"]),
    ("instance_from_top", "Drive instances from a TOP", ["format='rgba32float'", "clamps to 0 to 1"]),
    ("instance_textures", "Give each instance its own texture", ["instancetexs", "instancetexindex"]),
    ("instance_custom_data_glsl", "Send custom per-instance data",
     ["instance0customx", "TDInstanceCustomAttrib0()", "TDInstanceID()"]),
    ("particle_pop_system", "Particle system with a Particle POP",
     ["targetpop", "notificationifexists='ignore'", "only while something cooks the Null"]),
    ("feedback_pop_loop", "Move points step by step", ["targetpop", "0.01 per frame"]),
    ("render_pop_points", "Render the points of a POP",
     ["points without any draw nothing", "surftype='points'", "PointScale"]),
    ("lit_pbr_scene", "Light a scene with PBR materials", ["envlightmap", "Even at metallic 0", "dimmer"]),
    ("black_render_causes", "Black or empty render", ["No light", "Render flag off", "no primitives"]),
    ("texture_a_pop", "Put a texture on a POP",
     ["Tex need not move to the vertices", "tang='alwayscompute'", "TDTexAttrib_Tex(0)"]),
    ("additive_blending", "Additive blending on a material", ["turn blending on", "destblend='one'"]),
    ("cast_shadows", "Cast shadows in a Render TOP", ["shadowtype='hard2d'", "shadowcasters"]),
    ("glsl_material_pbr", "Write a GLSL Material (GLSL MAT) with PBR lighting",
     ["TD_NUM_LIGHTS", "TD_NUM_ENV_LIGHTS", "camInverse[3].xyz"]),
    ("render_pop_in_geometry", "Render a POP in a Geometry COMP", ["There is no Material POP"]),
    ("timed_sequence_table", "A timed sequence from a table",
     ["segmethod='serial'", "channelcolumns", "onTimerPulse at the end of that delay"]),
    ("extension_component", "A component driven by an extension",
     ["op('./MyExt').module.MyExt(me)", "Parameter Execute DAT", "scriptErrors()"]),
    ("list_ui_which_component", "List or table UI", ["loadTox(app.paletteFolder", "loadTox gives a Base COMP", "no extension"]),
    ("lister_data", "Feed rows to a Lister",
     ["inside the loaded Base COMP", "Rawdata", "onGetRawData(info)", "case counts", "justify CENTERLEFT or CENTER"]),
    ("lister_sort_filter_select", "Sort, filter and select in a Lister",
     ["inside the loaded Base COMP", "column numbers from 0", "A column name does nothing",
      "float not tried"]),
    ("lister_callbacks_and_edits", "Lister callbacks", ["inside the loaded Base COMP", "Advancedcallbacks", "Autosyncinputtable"]),
    ("tree_lister", "Show a table as a tree", ["lowercase path column", "on the inner treeLister Container COMP", "OpenToPath(path)"]),
    ("tree_lister_json", "Show JSON as a tree",
     ["set Inputmode to JSON", "Callbacks_Only", "a tuple with one key per level", "ExpandAll() raised KeyError"]),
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
    end = ""          # a term that is no page points nowhere (ticket 56)
    for term, note in ingest_concepts.CONCEPT_NOTES.items():
        assert rows[term] == f"CONCEPT: {term} — What it means. {note}{end}"
    assert rows["Bloom"] == f"CONCEPT: Bloom — What it means.{end}"
    assert "nothing pulls does not cook" in rows["Cook"]
    assert "about 2x in an Expression CHOP" in rows["Optimized Python Expressions"]
    assert "~ to exclude" in rows["Pattern Matching"]
    assert "raises no error and picks the first entry" in rows["Parameter"]
    assert "more than four extensions" in rows["Extensions"]
    assert "./internalCallbacks" in rows["lister COMP"] and "Sizablecols" in rows["lister COMP"]
    assert "treeListerConfig" in rows["Palette:treeLister"] and "Alphabetizetree" in rows["Palette:treeLister"]


def test_a_concept_note_without_its_concept_stops_the_build(monkeypatch, tmp_path):
    with pytest.raises(ValueError, match="Pattern Matching"):
        _concept_rows(monkeypatch, tmp_path, ["Cook", "Optimized Python Expressions"])
