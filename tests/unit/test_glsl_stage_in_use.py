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


# ---- ticket 183: the shader asked about is the one that does not run ----------------------
# A GLSL TOP compiles only the stage its Mode names. Asked about the file of the other
# stage, get_glsl_status said ALL SHADERS COMPILE OK, and so did the receipt of an edit.

_COMPUTE_DAT = "/project1/glsl1_compute"


def _current(node="/project1/glsl1", mode="vertexpixel", log=None, **over):
    """A status of a component since MCP API 1.18.0 for a GLSL TOP with both DATs."""
    used, unused = (["pixeldat"], ["computedat"]) if mode == "vertexpixel" else (
        ["computedat"], ["pixeldat", "vertexdat"])
    log = log or (PIXEL_LOG if mode == "vertexpixel" else COMPUTE_LOG)
    failed = "ERROR" in log
    return {"node_path": node, "op_type": "glslTOP", "is_glsl": True, "ok": not failed,
            "compiled": not failed, "compile_failed": failed, "errors": [], "warnings": [],
            "compiler_log": log,
            "compiler_errors": [ln for ln in log.splitlines() if ln.startswith("ERROR")],
            "shader_sources": [_there(used[0])], "shader_pars": used,
            "unused_shader_pars": unused, **over}


def _file_answer(client, *statuses, dats=(_COMPUTE_DAT,)):
    data = {"file_path": "shaders/c.glsl", "matched_dats": list(dats),
            "checked_ops": [s["node_path"] for s in statuses],
            "ok": all(s["ok"] for s in statuses),
            "compiled": all(s["compiled"] for s in statuses),
            "compile_failed": any(s["compile_failed"] for s in statuses),
            "statuses": list(statuses)}
    return client._answer_get_glsl_status({"data": data}, {"file_path": "shaders/c.glsl"},
                                          {})[0].text


IDLE_LINE = (f"⚠️ NOT COMPILED: {WHERE} does not run this shader. Set its `mode` to "
             "`compute` to run it.")


def test_a_file_that_one_top_runs_and_another_does_not_is_said_for_each(client):
    text = _file_answer(client, _current(), _current("/project1/glsl2", "compute"))
    assert text.startswith("⚠️ NOT EVERY SHADER WAS COMPILED — shader file shaders/c.glsl")
    assert IDLE_LINE in text
    assert "\n✅ GLSL COMPILE OK: `/project1/glsl2` (glslTOP)" in text


def test_a_failure_where_the_shader_runs_is_the_headline(client):
    failed = COMPUTE_LOG.replace("Compiled Successfully", "ERROR: x:3: 'a' : undeclared")
    text = _file_answer(client, _current(), _current("/project1/glsl2", "compute", failed))
    assert text.startswith("❌ GLSL COMPILE FAILED — shader file shaders/c.glsl")
    assert IDLE_LINE in text


def test_a_failure_of_the_other_shader_is_not_this_file_s(client):
    """The TOP's pixel shader is broken, and the file asked about is its compute shader."""
    text = _file_answer(client, _current(log=PIXEL_FAILED_LOG))
    lines = text.splitlines()
    assert lines[0] == "⚠️ THIS SHADER WAS NOT COMPILED — shader file shaders/c.glsl"
    assert lines[lines.index(IDLE_LINE) + 1:][:2] == [
        "  What it does run:", f"  ❌ GLSL COMPILE FAILED: {WHERE}"]


def test_a_dat_that_both_stages_name_runs(client):
    status = _current(shader_sources=[dict(_there("pixeldat"), dat=_COMPUTE_DAT)])
    assert _file_answer(client, status).startswith("✅ ALL SHADERS COMPILE OK")


def test_an_older_component_s_file_answer_is_read_from_the_info_dat_text(client):
    both = [_there("pixeldat"), _there("computedat")]
    text = _file_answer(client, _older(both, PIXEL_LOG))
    assert text.startswith("⚠️ THIS SHADER WAS NOT COMPILED") and IDLE_LINE in text
    pixel = _file_answer(client, _older(both, COMPUTE_LOG), dats=["/project1/glsl1_pixel"])
    assert "Set its `mode` to `vertexpixel` to run it." in pixel


@pytest.mark.parametrize("log", ["", "Compiled Successfully", PIXEL_LOG + COMPUTE_LOG])
def test_an_older_component_s_text_that_names_no_stage_says_nothing_new(client, log):
    text = _file_answer(client, _older([_there("pixeldat"), _there("computedat")], log))
    assert "NOT COMPILED: " not in text and "THIS SHADER" not in text


def _receipt(status):
    return dict({k: v for k, v in status.items() if k not in ("node_path", "compiler_log",
                                                              "errors")},
                checked_node=status["node_path"])


def test_the_receipt_says_what_the_running_shader_reports_beside_it(client):
    note = client._glsl_status_note(_receipt(_current(log=PIXEL_FAILED_LOG)), _COMPUTE_DAT)
    assert note.index("⚠️ NOT COMPILED: ") < note.index("❌ GLSL COMPILE FAILED on ")


@pytest.mark.parametrize("edited", [
    "/project1/glsl1_pixel", "/project1/glsl1_pixel/", "/project1//glsl1_pixel",
    "/project1/glsl1",                  # the operator itself
    "glsl1_pixel", None])               # nothing that can be compared
def test_a_receipt_for_anything_else_is_as_before(client, edited):
    assert client._glsl_status_note(_receipt(_current()), edited) == (
        "\n\n✅ GLSL compile OK on `/project1/glsl1`.")


def test_an_older_component_s_receipt_says_nothing_new(client):
    status = _older([_there("pixeldat"), _there("computedat")], PIXEL_LOG)
    assert client._glsl_status_note(_receipt(status), _COMPUTE_DAT) == (
        "\n\n✅ GLSL compile OK on `/project1/glsl1`.")


def test_the_receipt_goes_by_the_path_the_component_gives_back(client):
    """Since MCP API 1.20.0 an edit answers with the node's own path. TouchDesigner finds the
    DAT under other spellings too, and those are no path to compare with."""
    reply = {"data": {"path": _COMPUTE_DAT, "updated": ["text"], "failed": [],
                      "glslStatus": _receipt(_current())}}
    asked = {"node_path": "/project1/./glsl1_compute", "properties": {"text": "void main(){}"}}
    text = client._answer_update_td_node_parameters(reply, asked, dict(asked))[0].text
    assert f"does not run the shader in `{_COMPUTE_DAT}`" in text
    assert "GLSL compile OK" not in text
