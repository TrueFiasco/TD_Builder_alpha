"""Ticket 135, finding 47, the client's half: a shader DAT of a stage that is not in use.

A GLSL TOP and a GLSL Multi TOP have a pixel DAT and a compute DAT and use one of the
two by their Mode parameter. A webserver component since MCP API 1.18.0 lists only the
DATs of the stage in use and says which parameters it left out
(``unused_shader_pars``). An older one lists every parameter that names a DAT, and
since 1.16.0 the client reads a DAT that is gone or empty as a missing shader: a TOP
in pixel mode whose compute DAT was deleted read MISSING SHADER, though its shader
compiled.

For an older component the client reads the stage from the Info DAT text a status
carries. TouchDesigner heads each stage it compiled (measured on 2025.33550, the
replies in ``tests/fixtures/glsl_status_measured/``): "Vertex Shader Compile Results:"
and "Pixel Shader Compile Results:", or "Compute Shader Compile Results:". A receipt
after an edit carries no such text, so there nothing changes.
"""
import json
from pathlib import Path

import pytest

MEASURED = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "glsl_status_measured"
     / "replies_2025_33550.json").read_text(encoding="utf-8"))["mcp_api_1_16_0"]

# The Info DAT texts as TouchDesigner 2025.33550 wrote them (the measured replies).
PIXEL_LOG = ("Vertex Shader Compile Results:\n\nCompiled Successfully\n\n=============\n"
             "Pixel Shader Compile Results:\n\nCompiled Successfully\n")
COMPUTE_LOG = "\n=============\nCompute Shader Compile Results:\n\nCompiled Successfully\n"
PIXEL_FAILED_LOG = (
    "Vertex Shader Compile Results:\n\nCompiled Successfully\n\n=============\n"
    "Pixel Shader Compile Results:\nERROR: /project1/glsl1_pixel:11: '' :  syntax error, "
    "unexpected IDENTIFIER, expecting COMMA or SEMICOLON\n"
    "ERROR: 1 compilation errors.  No code generated.\n")
_TOP_PARS = ["pixeldat", "vertexdat", "computedat", "pdat", "vdat"]
WHERE = "`/project1/glsl1` (glslTOP)"


def _there(par):
    name = "glsl1_" + par[:-3]
    return {"par": par, "dat": f"/project1/{name}", "dat_name": name, "file": ""}


def _gone(par):
    return {"par": par, "dat": None, "dat_name": "glsl1_" + par[:-3], "file": ""}


def _empty(par):
    return dict(_there(par), empty=True)


def _older(sources, log, **over):
    """A status as a 1.16.0 or 1.17.0 component sends it for a GLSL TOP: every
    parameter that names a DAT is a source, and a DAT that is gone or empty makes
    ``ok`` false."""
    gap = any(s["dat"] is None or s.get("empty") for s in sources)
    status = {
        "node_path": "/project1/glsl1", "op_type": "glslTOP", "is_glsl": True,
        "ok": not gap, "compiled": "Compiled Successfully" in log and "ERROR" not in log,
        "compile_failed": "ERROR" in log, "errors": [], "warnings": [],
        "compiler_log": log,
        "compiler_errors": [ln for ln in log.splitlines() if ln.startswith("ERROR")],
        "shader_sources": sources, "shader_pars": _TOP_PARS,
    }
    status.update(over)
    return status


@pytest.fixture
def client(live_server):
    return live_server.td_live_client


def test_the_measured_texts_are_the_ones_these_tests_use():
    assert MEASURED["top_compiled"]["compiler_log"] == PIXEL_LOG
    assert MEASURED["top_compute_mode"]["compiler_log"] == COMPUTE_LOG
    assert "Pixel Shader Compile Results:\nERROR:" in MEASURED["multi_syntax_error"]["compiler_log"]


@pytest.mark.parametrize("compute", [_gone, _empty])
def test_an_older_component_s_compute_dat_of_a_top_in_pixel_mode_is_not_a_missing_shader(
        client, compute):
    status = _older([_there("pixeldat"), compute("computedat")], PIXEL_LOG)
    assert status["ok"] is False        # what such a component says
    assert client._glsl_status_lines(status) == [f"✅ GLSL COMPILE OK: {WHERE}"]


@pytest.mark.parametrize("pixel", [_gone, _empty])
def test_an_older_component_s_pixel_dat_of_a_top_in_compute_mode_is_not_a_missing_shader(
        client, pixel):
    status = _older([pixel("pixeldat"), _there("computedat")], COMPUTE_LOG)
    assert client._glsl_status_lines(status) == [f"✅ GLSL COMPILE OK: {WHERE}"]


def test_a_compile_error_reads_as_one_and_not_as_a_missing_shader(client):
    """The second half of the finding: a syntax error in the pixel shader, the compute
    DAT gone. The source to edit is the pixel DAT."""
    status = _older([_there("pixeldat"), _gone("computedat")], PIXEL_FAILED_LOG)
    lines = client._glsl_status_lines(status)
    assert lines[0] == f"❌ GLSL COMPILE FAILED: {WHERE}"
    assert "  source: /project1/glsl1_pixel" in lines
    assert not any("glsl1_compute" in line for line in lines)


def test_a_dat_of_the_other_stage_that_is_there_is_not_a_source_to_edit(client):
    status = _older([_there("pixeldat"), _there("computedat")], PIXEL_FAILED_LOG)
    lines = client._glsl_status_lines(status)
    assert "  source: /project1/glsl1_pixel" in lines
    assert not any("glsl1_compute" in line for line in lines)


def test_the_op_s_own_errors_still_show_beside_a_compiled_shader(client):
    status = _older([_there("pixeldat"), _gone("computedat")], PIXEL_LOG,
                    errors=["Error: something else (/project1/glsl1)"])
    lines = client._glsl_status_lines(status)
    assert lines[0] == f"⚠️ GLSL compiled, but the op has errors: {WHERE}"


@pytest.mark.parametrize("sources, log", [
    # the DAT of the stage in use: the measured reply of a pixel DAT that is gone
    ([_gone("pixeldat"), _there("computedat")],
     "Vertex Shader Compile Results:\n\nCompiled Successfully\n\n"
     "ERROR: At least both a Vertex and a Pixel shader must be provided."),
    ([_empty("pixeldat"), _there("computedat")], PIXEL_LOG),
    ([_there("pixeldat"), _gone("computedat")], COMPUTE_LOG),
    # an Info DAT that names no stage says nothing about which one is in use
    ([_there("pixeldat"), _gone("computedat")], ""),
    ([_there("pixeldat"), _gone("computedat")], "Shader Compiling..."),
    # one that names both does not either
    ([_there("pixeldat"), _gone("computedat")], PIXEL_LOG + COMPUTE_LOG),
])
def test_what_stays_a_missing_shader_with_an_older_component(client, sources, log):
    lines = client._glsl_status_lines(_older(sources, log))
    assert lines[0] == f"⚠️ MISSING SHADER: {WHERE}"


def test_the_measured_reply_of_a_missing_pixel_dat_reads_as_before(client):
    lines = client._glsl_status_lines(MEASURED["top_dat_missing"])
    assert lines[0].startswith("⚠️ MISSING SHADER: ")
    assert "`pixeldat` names" in lines[1]


def test_an_operator_with_one_kind_of_stage_is_read_as_before(client):
    """A GLSL MAT has a vertex and a pixel DAT and no compute DAT: its pixel DAT is
    never the stage not in use."""
    status = _older([dict(_there("vdat")), _gone("pdat")], PIXEL_LOG, op_type="glslMAT")
    assert client._glsl_status_lines(status)[0] == "⚠️ MISSING SHADER: `/project1/glsl1` (glslMAT)"
    status = _older([_gone("computedat")], "", op_type="glslPOP", shader_pars=["computedat"])
    assert client._glsl_status_lines(status)[0] == "⚠️ MISSING SHADER: `/project1/glsl1` (glslPOP)"


def test_a_component_older_than_1_16_0_is_read_the_same_way(client):
    """It has no "compiled" and says ok whenever nothing failed; the client reads the
    Info DAT text for both."""
    status = _older([_there("pixeldat"), _gone("computedat")], PIXEL_LOG)
    for key in ("compiled", "shader_pars"):
        del status[key]
    status["ok"] = True
    assert client._glsl_status_lines(status) == [f"✅ GLSL COMPILE OK: {WHERE}"]


def test_a_current_component_s_sources_are_taken_as_they_come(client):
    """It has judged the stage itself (``unused_shader_pars``). The client does not
    read the Info DAT text a second time."""
    status = _older([_there("pixeldat")], PIXEL_LOG, ok=True,
                    shader_pars=["pixeldat", "vertexdat"], unused_shader_pars=["computedat"])
    assert client._glsl_status_lines(status) == [f"✅ GLSL COMPILE OK: {WHERE}"]
    said = _older([_there("pixeldat"), _gone("computedat")], PIXEL_LOG,
                  unused_shader_pars=[])
    assert client._glsl_status_lines(said)[0] == f"⚠️ MISSING SHADER: {WHERE}"


def test_a_receipt_from_an_older_component_cannot_be_read_that_way(client):
    """A receipt after an edit carries no Info DAT text: the DAT of a stage not in use
    still reads as a missing shader there, and the README says so."""
    receipt = {"checked_node": "/project1/glsl1", "op_type": "glslTOP", "is_glsl": True,
               "ok": False, "compiled": True, "compile_failed": False,
               "compiler_errors": [], "warnings": [],
               "shader_sources": [_there("pixeldat"), _gone("computedat")],
               "shader_pars": _TOP_PARS}
    note = client._glsl_status_note(receipt)
    assert "MISSING SHADER on `/project1/glsl1` after this edit" in note
    current = dict(receipt, ok=True, shader_sources=[_there("pixeldat")],
                   shader_pars=["pixeldat", "vertexdat"], unused_shader_pars=["computedat"])
    assert client._glsl_status_note(current) == "\n\n✅ GLSL compile OK on `/project1/glsl1`."
