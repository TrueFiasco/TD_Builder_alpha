"""Ticket 79, measured: what an agent reads for the replies TouchDesigner really sent.

The stand-ins of ``test_glsl_no_shader.py`` were written before the live run. These
are the replies of that run (TouchDesigner 2025.33550, 23 December 2026), kept in
``tests/fixtures/glsl_status_measured/replies_2025_33550.json``: a GLSL TOP, GLSL
Multi TOP, GLSL POP and GLSL MAT, each compiled, with a shader DAT destroyed, with its
text emptied and with the parameter cleared, and a few more.

What the run showed and the stand-ins had not:

* A GLSL TOP or Multi TOP whose pixel DAT is missing or emptied first holds
  "Shader Compiling..." in its Info DAT and, after a later cook, a compile error
  ("At least both a Vertex and a Pixel shader must be provided."). A GLSL POP whose
  compute DAT is emptied holds a compile error at once. So a missing shader and a
  compile error come together, and the answer must still name the missing shader.
* A GLSL MAT in that state holds an empty Info DAT and never a compile error.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys

import pytest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES_DIR = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_FIXTURE = os.path.join(_REPO_ROOT, "tests", "fixtures", "glsl_status_measured",
                        "replies_2025_33550.json")

OK = "✅ GLSL COMPILE OK"
FAILED = "❌ GLSL COMPILE FAILED"
MISSING = "⚠️ MISSING SHADER"
NO_RESULT = "⚠️ NO COMPILE RESULT"
NOT_A_PASS = ("  Nothing shows that a shader was compiled: the Info DAT holds no "
              "\"Compiled Successfully\". This is not a pass.")
COMPILE_ERROR = "  TouchDesigner also reports a compile error (below). This is not a pass."
NO_PIXEL = "ERROR: At least both a Vertex and a Pixel shader must be provided."
G = "/tdb79/glsl/"


@pytest.fixture(scope="module")
def measured():
    with open(_FIXTURE, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def answers():
    import live_answer_cases
    import live_answers_harness as harness

    live = harness.load_client(harness.CLIENT_PY, name="td_live_client_glsl_measured")
    cases = {c["id"]: c for c in live_answer_cases.cases()}

    def text(case_id):
        outcome = harness.run_case(live, cases[case_id])
        assert "raised" not in outcome, outcome.get("raised")
        return "\n".join(b.get("text", "") for b in outcome["content"])
    return text


# ---- the component's reading of the measured Info DAT texts --------------------------

@pytest.fixture(scope="module")
def glsl_util():
    if _MODULES_DIR not in sys.path:
        sys.path.append(_MODULES_DIR)
    spec = importlib.util.spec_from_file_location(
        "td_utils_glsl_measured", os.path.join(_MODULES_DIR, "utils", "glsl.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_info_dat_texts_read_as_the_live_component_read_them(glsl_util, measured):
    """Every measured Info DAT text, through the two pure readers, gives the
    ``compiled`` and ``compile_failed`` the live component sent with it."""
    for name, reply in {**measured["mcp_api_1_16_0"], **measured["mcp_api_1_18_0"]}.items():
        log = reply["compiler_log"]
        assert glsl_util.says_compiled(log) is reply["compiled"], name
        assert bool(glsl_util.scan_compiler_log(log)) is reply["compile_failed"], name


def test_shader_compiling_is_not_compiled(glsl_util):
    """What a GLSL TOP holds between losing its pixel shader and its next cook."""
    assert glsl_util.says_compiled("Shader Compiling...") is False
    assert glsl_util.scan_compiler_log("Shader Compiling...") == []


# ---- a compiled operator of every family reads OK, and only that ---------------------

@pytest.mark.parametrize("name, op", [
    ("top_compiled", "top_ok` (glslTOP)"),
    ("top_compute_mode", "top_compute` (glslTOP)"),
    ("top_fed_by_a_file", "top_file` (glslTOP)"),
    ("pop_compiled", "pop_ok` (glslPOP)"),
    ("advanced_pop_compiled", "adv_ok` (glsladvancedPOP)"),
    ("copy_pop_compiled", "copy_ok` (glslcopyPOP)"),
    ("mat_compiled", "mat_ok` (glslMAT)"),
    ("top_no_info_dat", "top_noinfo` (glslTOP)"),
    ("pop_no_info_dat", "pop_noinfo` (glslPOP)"),
    ("mat_no_info_dat", "mat_noinfo` (glslMAT)"),
])
def test_a_compiled_operator_reads_ok(answers, name, op):
    assert answers(f"glsl.measured_{name}") == f"{OK}: `{G}{op}"


# ---- a shader DAT that is not there or is empty is named, compile error or not -------

def test_a_top_whose_pixel_dat_is_gone_names_it_and_keeps_the_compile_error(answers):
    """The compute DAT is there and is not named as a source to edit: the Info DAT text
    says the pixel stage was compiled, so the compute stage is not in use (ticket 135)."""
    assert answers("glsl.measured_top_dat_missing") == "\n".join([
        f"{MISSING}: `{G}top_missing` (glslTOP)",
        "  `pixeldat` names `top_missing_pixel`, and no such DAT exists.",
        COMPILE_ERROR,
        "**Compiler errors:**",
        "  - " + NO_PIXEL,
        "**Op errors:**",
        f"  - Error: A pixel shader must be specified. ({G}top_missing)",
        "**Warnings:**",
        "  - Warning: Invalid path for node \"top_missing_pixel\" referenced by parameter "
        f"\"Pixel Shader\" ({G}top_missing)",
    ])


def test_a_top_whose_pixel_dat_is_empty_names_it_and_keeps_the_compile_error(answers):
    assert answers("glsl.measured_top_dat_emptied") == "\n".join([
        f"{MISSING}: `{G}top_empty` (glslTOP)",
        f"  `{G}top_empty_pixel` (named by `pixeldat`) is empty.",
        COMPILE_ERROR,
        "**Compiler errors:**",
        "  - " + NO_PIXEL,
        "**Op errors:**",
        f"  - Error: A pixel shader must be specified. ({G}top_empty)",
    ])


@pytest.mark.parametrize("name, gap", [
    ("multi_dat_missing", "  `pixeldat` names `multi_missing_pixel`, and no such DAT exists."),
    ("multi_dat_emptied", f"  `{G}multi_empty_pixel` (named by `pixeldat`) is empty."),
    ("pop_dat_emptied", f"  `{G}pop_empty_compute` (named by `computedat`) is empty."),
    ("top_fed_by_an_empty_file",
     f"  `{G}fileempty_src` (named by `pixeldat`) is empty; it is synced to "
     "C:/shaders/empty_pixel.glsl."),
])
def test_a_missing_shader_with_a_compile_error_is_still_a_missing_shader(answers, name, gap):
    lines = answers(f"glsl.measured_{name}").splitlines()
    assert lines[0].startswith(MISSING + ": ")
    assert lines[1:3] == [gap, COMPILE_ERROR]
    assert "**Compiler errors:**" in lines


def test_a_pop_whose_compute_dat_is_empty_keeps_its_compile_error(answers):
    text = answers("glsl.measured_pop_dat_emptied")
    assert ("  - ERROR: Linking compute stage: Missing entry point: Each stage requires "
            "one entry point") in text
    assert f"  - Error: Compile failed ({G}pop_empty)" in text


@pytest.mark.parametrize("name, lines", [
    ("pop_dat_missing", [
        f"{MISSING}: `{G}pop_missing` (glslPOP)",
        "  `computedat` names `pop_missing_compute`, and no such DAT exists.",
        NOT_A_PASS]),
    ("mat_dat_missing", [
        f"{MISSING}: `{G}mat_missing` (glslMAT)",
        "  `pdat` names `mat_missing_pixel`, and no such DAT exists.",
        NOT_A_PASS]),
    ("mat_dat_emptied", [
        f"{MISSING}: `{G}mat_empty` (glslMAT)",
        f"  `{G}mat_empty_pixel` (named by `pdat`) is empty.",
        NOT_A_PASS]),
    ("pop_parameter_cleared", [
        f"{MISSING}: `{G}pop_unset` (glslPOP)",
        "  Its shader DAT parameter `computedat` names no DAT.",
        NOT_A_PASS]),
])
def test_a_missing_shader_without_a_compile_error_reads_as_before(answers, name, lines):
    assert answers(f"glsl.measured_{name}").splitlines()[:3] == lines


# ---- a compile error with every DAT in place is still a failed compile ---------------

@pytest.mark.parametrize("name, error", [
    ("multi_syntax_error", "syntax error, unexpected IDENTIFIER"),
    ("top_comment_only", "ERROR: Linking fragment stage: Missing entry point"),
])
def test_a_compile_error_with_every_dat_in_place_is_a_failed_compile(answers, name, error):
    text = answers(f"glsl.measured_{name}")
    assert text.startswith(FAILED + ": ")
    assert error in text
    assert MISSING not in text


# ---- no compile result: not a pass, and what the Info DAT holds is shown -------------

@pytest.mark.parametrize("name, held, error", [
    ("top_parameter_cleared", ["  Info DAT:", "    Shader Compiling..."],
     "A pixel shader must be specified."),
    ("mat_parameter_cleared", ["  Info DAT: (empty)"],
     "Both a vertex and a pixel shader must be specified."),
    ("pop_no_input", ["  Info DAT:", "    =========="], "No input POP"),
])
def test_no_compile_result_shows_the_info_dat_and_the_op_s_error(answers, name, held, error):
    lines = answers(f"glsl.measured_{name}").splitlines()
    assert lines[0].startswith(NO_RESULT + ": ")
    assert lines[2:2 + len(held)] == held
    assert any(error in ln for ln in lines)


def test_a_glsl_select_pop_has_no_shader_to_check(answers):
    assert answers("glsl.measured_select_pop").startswith(
        f"ℹ️ NO SHADER TO CHECK: `{G}select_ok` (glslselectPOP)")


@pytest.mark.parametrize("name", [
    "top_dat_missing", "top_dat_emptied", "multi_dat_missing", "multi_dat_emptied",
    "pop_dat_missing", "pop_dat_emptied", "mat_dat_missing", "mat_dat_emptied",
    "select_pop", "top_fed_by_an_empty_file", "pop_dat_missing_no_input", "pop_no_input",
    "top_comment_only", "top_parameter_cleared", "pop_parameter_cleared",
    "mat_parameter_cleared", "multi_syntax_error",
])
def test_none_of_the_others_says_ok(answers, name):
    assert "COMPILE OK" not in answers(f"glsl.measured_{name}")


# ---- the file form -------------------------------------------------------------------

def test_the_file_form_of_an_empty_file_names_the_empty_dat(answers):
    lines = answers("glsl.measured_file_empty_file").splitlines()
    assert lines[0] == ("⚠️ NOT EVERY SHADER WAS COMPILED — shader file "
                        "C:/shaders/empty_pixel.glsl")
    assert lines[3] == f"{MISSING}: `{G}top_fileempty` (glslTOP)"
    assert lines[4] == (f"  `{G}fileempty_src` (named by `pixeldat`) is empty; it is synced "
                        "to C:/shaders/empty_pixel.glsl.")
    assert lines[5] == COMPILE_ERROR


def test_the_file_form_of_a_shader_that_compiles_says_all_ok(answers):
    assert answers("glsl.measured_file_good_file").splitlines()[0] == (
        "✅ ALL SHADERS COMPILE OK — shader file C:/shaders/probe_pixel.glsl")


# ---- the receipt after an edit -------------------------------------------------------

# These replies came from MCP API 1.16.0. A receipt carries no Info DAT text, so for a
# component older than 1.18.0 the client cannot tell which stage runs, and says so
# (ticket 135).
OLDER_STAGE = (
    "This webserver component is older than MCP API 1.18.0 and reads the shader DAT of every "
    "stage. A GLSL TOP runs its pixel stage or its compute stage (parameter Mode) and does "
    "not use the DAT of the other: if the DAT named here is of the stage that does not run, "
    "it is not what is wrong. get_glsl_status tells which stage was compiled.")


def test_the_receipt_names_a_missing_shader_that_came_with_a_compile_error(answers):
    assert answers("update.measured_top_dat_emptied") == "\n".join([
        f"Updated 1 parameters on {G}top_empty, read back as asked.",
        "",
        f"{MISSING} on `{G}top_empty` after this edit: `{G}top_empty_pixel` (named by "
        "`pixeldat`) is empty. TouchDesigner also reports a compile error, so this is not a "
        "pass:",
        "  - " + NO_PIXEL,
        OLDER_STAGE,
    ])
    assert answers("update.measured_top_dat_missing").splitlines()[2:] == [
        f"{MISSING} on `{G}top_missing` after this edit: `pixeldat` names "
        "`top_missing_pixel`, and no such DAT exists. TouchDesigner also reports a compile "
        "error, so this is not a pass:",
        "  - " + NO_PIXEL,
        OLDER_STAGE,
    ]
    text = answers("update.measured_pop_dat_emptied")
    assert f"{MISSING} on `{G}pop_empty` after this edit: `{G}pop_empty_compute`" in text
    assert "  - ERROR: Linking compute stage: Missing entry point" in text


def test_the_receipt_of_a_mat_with_an_empty_dat_is_a_missing_shader(answers):
    assert answers("update.measured_mat_dat_emptied").splitlines()[2] == (
        f"{MISSING} on `{G}mat_empty` after this edit: `{G}mat_empty_pixel` (named by "
        "`pdat`) is empty. Nothing shows that a shader was compiled: this is not a pass.")


def test_the_receipt_of_a_syntax_error_is_a_failed_compile(answers):
    text = answers("update.measured_multi_syntax_error")
    assert f"{FAILED} on `{G}multi_ok` after this edit:" in text
    assert "Fix the shader before continuing" in text
    assert MISSING not in text


def test_the_receipt_of_a_compiled_shader_says_ok(answers):
    assert answers("update.measured_top_compiled").splitlines()[2] == (
        f"✅ GLSL compile OK on `{G}top_ok`.")


# ---- ticket 135's live run on the same build, MCP API 1.18.0 -------------------------

T = "/tdb135/glsl/"


@pytest.mark.parametrize("name, op, unused", [
    ("top_compute_dat_missing", "top_gone` (glslTOP)", ["computedat"]),
    ("top_compute_dat_emptied", "top_empty` (glslTOP)", ["computedat"]),
    ("top_compute_mode_pixel_dat_missing", "top_compute` (glslTOP)",
     ["pixeldat", "vertexdat", "pdat", "vdat"]),
    ("multi_compute_dat_missing", "multi_gone` (glslmultiTOP)", ["computedat"]),
    ("comp_compiled", "comp_ok` (glslCOMP)", []),
    ("mat_compiled", "mat_ok` (glslMAT)", []),
])
def test_the_dat_of_the_stage_that_does_not_run_leaves_a_compiled_operator_ok(
        answers, measured, name, op, unused):
    """Finding 47 on real operators, and a healthy GLSL COMP."""
    assert measured["mcp_api_1_18_0"][name]["unused_shader_pars"] == unused
    assert answers(f"glsl.measured_1_18_{name}") == f"{OK}: `{T}{op}"


def test_a_syntax_error_names_the_pixel_dat_and_not_the_deleted_compute_dat(answers):
    lines = answers("glsl.measured_1_18_top_syntax_error_compute_dat_missing").splitlines()
    assert lines[0] == f"{FAILED}: `{T}top_error` (glslTOP)"
    assert [ln for ln in lines if "source:" in ln] == [f"  source: {T}top_error_pixel"]


def test_a_glsl_comp_with_a_syntax_error_is_a_failed_compile_though_it_reports_nothing(
        answers, measured):
    """TouchDesigner gives a GLSL COMP neither an error nor a warning for it: only the
    Info DAT says so."""
    reply = measured["mcp_api_1_18_0"]["comp_syntax_error"]
    assert reply["errors"] == [] and reply["warnings"] == []
    text = answers("glsl.measured_1_18_comp_syntax_error")
    assert text.startswith(f"{FAILED}: `{T}comp_ok` (glslCOMP)")
    assert "'tdbNotDeclared' : undeclared identifier" in text


@pytest.mark.parametrize("name, error", [
    ("mat_link_types_differ", "ERROR: Linking vertex and fragment stages: Types must match:"),
    ("mat_link_input_nobody_writes",
     "ERROR: Linking vertex and fragment stages: Input 'vTdbNobody' in fragment shader has "
     "no corresponding output in vertex shader."),
])
def test_a_mat_whose_stages_compile_and_whose_link_fails_is_a_failed_compile(
        answers, measured, name, error):
    """Its Info DAT says "Compiled Successfully" for both stages, then names the link."""
    log = measured["mcp_api_1_18_0"][name]["compiler_log"]
    assert log.count("Compiled Successfully") == 2 and "Shader Link Results:\n" + error in log
    text = answers(f"glsl.measured_1_18_{name}")
    assert text.startswith(FAILED + ": ") and "  - " + error in text


@pytest.mark.parametrize("name", [
    "top_compute_dat_missing", "top_syntax_error_compute_dat_missing",
    "top_compute_mode_pixel_dat_missing"])
def test_the_client_answers_the_same_for_the_older_component_s_reply(answers, measured, name):
    """1.15.0 sends the DAT of the other stage as well; the client leaves it out."""
    older = measured["mcp_api_1_15_0"][name]
    assert [s["dat"] for s in older["shader_sources"]].count(None) == 1
    assert answers(f"glsl.measured_older_{name}") == answers(f"glsl.measured_1_18_{name}")


# ---- the same operators, as the installed MCP API 1.15.0 answered about them ---------

def test_an_older_component_s_ok_for_the_pop_without_a_shader_is_not_repeated(answers, measured):
    """The fault of ticket 80, on the reply that carried it: ``ok`` is true."""
    assert measured["mcp_api_1_15_0"]["pop_dat_missing"]["ok"] is True
    assert answers("glsl.measured_older_pop_dat_missing").splitlines()[:3] == [
        f"{MISSING}: `{G}pop_missing` (glslPOP)",
        "  `computedat` names `pop_missing_compute`, and no such DAT exists.",
        NOT_A_PASS]


def test_an_older_component_s_compiled_pop_still_reads_ok(answers):
    assert answers("glsl.measured_older_pop_compiled") == f"{OK}: `{G}pop_ok` (glslPOP)"


def test_an_older_component_s_missing_shader_with_a_compile_error_is_named(answers):
    assert answers("glsl.measured_older_top_dat_missing").splitlines()[:3] == [
        f"{MISSING}: `{G}top_missing` (glslTOP)",
        "  `pixeldat` names `top_missing_pixel`, and no such DAT exists.",
        COMPILE_ERROR]


def test_an_older_component_does_not_say_which_dat_is_empty(answers):
    """It sends no ``empty``: the MAT reads as no compile result, the POP as the
    compile error TouchDesigner reports. Neither is called OK."""
    assert answers("glsl.measured_older_mat_dat_emptied").startswith(NO_RESULT + ": ")
    assert answers("glsl.measured_older_pop_dat_emptied").startswith(FAILED + ": ")
    assert answers("glsl.measured_older_select_pop").startswith(NO_RESULT + ": ")


def test_what_an_older_component_leaves_out_has_its_contract_row(answers, measured):
    """A component older than MCP API 1.16.0 marks no shader DAT as empty and does
    not list the shader DAT parameters an operator has. No sentence says so in an
    answer, so it is a row of its own and a clause of the README's paragraph."""
    contract = sys.modules["bridge_contract"]
    row = contract.CAPABILITIES["glsl_empty_dat"]
    assert (row.kind, row.since) == ("leaves_out", "1.16.0")
    assert "get_glsl_status" in row.tools
    for name, reply in measured["mcp_api_1_16_0"].items():
        assert contract.has("glsl_empty_dat", reply), name
    for name, reply in measured["mcp_api_1_15_0"].items():
        assert not contract.has("glsl_empty_dat", reply), name
    readme = " ".join(open(os.path.join(
        _REPO_ROOT, "MCP", "td-webserver", "README.md"), encoding="utf-8").read().split())
    assert row.readme and " ".join(row.readme.split()) in readme
