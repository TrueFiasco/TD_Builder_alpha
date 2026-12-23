"""Ticket 79: "GLSL COMPILE OK" only when the Info DAT says the shader compiled.

Found by ticket 80's live test on TouchDesigner 2025.33550
(``reports/ticket80-eval-follow-ups.md``, section 5): a GLSL POP whose Compute Shader
DAT is not there has no error and no compile error, only a warning about the path, and
its Info DAT holds no compile result. ``get_glsl_status`` said "GLSL COMPILE OK" for
it, with the warning below, on three stored builds.

The component's half is in ``test_glsl_status.py``. This is the client's half, through
the recorded-answers harness: what the agent reads, for a current component and for
one older than MCP API 1.16.0 (whose reply still says ``ok`` for such an operator).
"""
from __future__ import annotations

import pytest

OK = "✅ GLSL COMPILE OK"
NOT_A_PASS = ("  Nothing shows that a shader was compiled: the Info DAT holds no "
              "\"Compiled Successfully\". This is not a pass.")
WARNING = "Warning: Invalid path for node glsl1_compute (/project1/glsl1)"


@pytest.fixture(scope="module")
def answers():
    import live_answer_cases
    import live_answers_harness as harness

    live = harness.load_client(harness.CLIENT_PY, name="td_live_client_glsl_no_shader")
    cases = {c["id"]: c for c in live_answer_cases.cases()}

    def text(case_id):
        outcome = harness.run_case(live, cases[case_id])
        assert "raised" not in outcome, outcome.get("raised")
        return "\n".join(b.get("text", "") for b in outcome["content"])
    return text


# ---- get_glsl_status, one operator ---------------------------------------------------

def test_a_shader_dat_that_is_not_there_is_its_own_answer(answers):
    assert answers("glsl.no_shader_dat_missing") == "\n".join([
        "⚠️ MISSING SHADER: `/project1/glsl1` (glslPOP)",
        "  `computedat` names `glsl1_compute`, and no such DAT exists.",
        NOT_A_PASS,
        "**Warnings:**",
        "  - " + WARNING,
    ])


def test_an_empty_shader_dat_is_named_with_the_file_it_syncs_to(answers):
    assert answers("glsl.no_shader_dat_empty") == "\n".join([
        "⚠️ MISSING SHADER: `/project1/glsl1` (glslTOP)",
        "  `/project1/glsl1_pixel` (named by `pixeldat`) is empty; it is synced to "
        "shaders/pixel.glsl.",
        "  `/project1/glsl1_compute` (named by `computedat`) is empty.",
        NOT_A_PASS,
    ])


def test_no_shader_parameter_set_is_said(answers):
    assert answers("glsl.no_shader_none_set") == "\n".join([
        "⚠️ MISSING SHADER: `/project1/glsl1` (glslPOP)",
        "  Its shader DAT parameter `computedat` names no DAT.",
        NOT_A_PASS,
    ])
    assert answers("glsl.no_shader_none_of_several_set") == "\n".join([
        "⚠️ MISSING SHADER: `/project1/glsl1` (glslTOP)",
        "  None of its shader DAT parameters (`pixeldat`, `vertexdat`, `computedat`) "
        "names a DAT.",
        NOT_A_PASS,
    ])


def test_an_operator_without_a_shader_dat_parameter_is_neither_a_pass_nor_a_fault(answers):
    """A GLSL Select POP has no shader of its own. The answer says what was read."""
    assert answers("glsl.no_shader_to_check") == "\n".join([
        "ℹ️ NO SHADER TO CHECK: `/project1/glslselect1` (glslselectPOP)",
        "  It has none of the shader DAT parameters this check reads, and its Info DAT "
        "holds no \"Compiled Successfully\". Nothing was compiled here that this check "
        "can see.",
    ])
    receipt = answers("update.glsl_no_shader_to_check")
    assert "GLSL" not in receipt and "SHADER" not in receipt


def test_no_compile_result_is_not_a_pass_and_shows_the_info_dat(answers):
    assert answers("glsl.no_compile_result") == "\n".join([
        "⚠️ NO COMPILE RESULT: `/project1/glsl1` (glslTOP)",
        "  The Info DAT says neither \"Compiled Successfully\" nor an error, so nothing "
        "shows that the shader was compiled. This is not a pass.",
        "  Info DAT:",
        "    Vertex Shader Compile Results:",
        "    Pixel Shader Compile Results:",
        "  source: /project1/glsl1_pixel ← shaders/pixel.glsl",
    ])


def test_a_long_info_dat_is_cut_and_an_empty_one_is_said(answers):
    text = answers("glsl.no_compile_result_long_log")
    assert "    line 7\n  … and 4 more lines" in text and "line 8" not in text
    assert "  Info DAT: (empty)" in answers("glsl.older_no_compile_result_said_ok")


def test_a_missing_dat_is_named_even_when_another_stage_compiled(answers):
    assert answers("glsl.compiled_but_a_dat_missing") == "\n".join([
        "⚠️ MISSING SHADER: `/project1/glsl1` (glslMAT)",
        "  `pdat` names `glsl1_pixel`, and no such DAT exists.",
        "  The Info DAT does say \"Compiled Successfully\" for what it compiled.",
        "**Op errors:**",
        "  - Invalid path for node glsl1_pixel",
        "  source: /project1/glsl1_vertex",
    ])


@pytest.mark.parametrize("case_id", [
    "glsl.no_shader_dat_missing", "glsl.no_shader_dat_empty", "glsl.no_shader_none_set",
    "glsl.no_shader_none_of_several_set", "glsl.no_shader_to_check",
    "glsl.no_compile_result", "glsl.compiled_but_a_dat_missing",
    "glsl.older_no_shader_said_ok", "glsl.older_no_compile_result_said_ok",
    "glsl.older_no_source_said_ok",
    "glsl.file_not_compiled", "glsl.file_older_no_shader_said_ok",
])
def test_none_of_them_says_ok_for_the_operator(answers, case_id):
    text = answers(case_id)
    said_ok = [line for line in text.splitlines() if OK in line or "ALL SHADERS COMPILE OK" in line]
    # The file form may hold one operator that did compile.
    assert all("/project1/glsl1`" in line and case_id == "glsl.file_not_compiled"
               for line in said_ok), said_ok


def test_a_shader_that_compiled_still_reads_ok(answers):
    assert answers("glsl.ok") == "✅ GLSL COMPILE OK: `/project1/glsl1` (glslTOP)"


# ---- an older component ---------------------------------------------------------------

def test_an_older_component_s_ok_is_read_from_the_info_dat_it_sends(answers):
    """No "compiled" in the reply: the client reads the same text. The answer is the
    one a current component gets."""
    assert answers("glsl.older_ok_read_from_the_log") == answers("glsl.ok")


def test_an_older_component_s_ok_for_a_missing_shader_is_not_repeated(answers):
    """What MCP API 1.15.0 sends for the measured case says ``ok``. The client's
    answer is the same as for a current component."""
    assert answers("glsl.older_no_shader_said_ok") == answers("glsl.no_shader_dat_missing")


def test_an_older_component_without_a_source_is_not_told_that_no_parameter_names_one(answers):
    """It read five parameter names; the operator may have others (a GLSL Copy POP)."""
    assert answers("glsl.older_no_source_said_ok") == "\n".join([
        "⚠️ NO COMPILE RESULT: `/project1/glsl1` (glslPOP)",
        "  The Info DAT says neither \"Compiled Successfully\" nor an error, so nothing "
        "shows that the shader was compiled. This is not a pass.",
        "  Info DAT: (empty)",
    ])


# ---- get_glsl_status, the file form ----------------------------------------------------

def test_the_file_form_does_not_say_all_ok_when_one_operator_did_not_compile(answers):
    text = answers("glsl.file_not_compiled")
    assert text.splitlines()[0] == (
        "⚠️ NOT EVERY SHADER WAS COMPILED — shader file shaders/pixel.glsl")
    assert "✅ GLSL COMPILE OK: `/project1/glsl1` (glslTOP)" in text
    assert "⚠️ MISSING SHADER: `/project1/glsl2` (glslTOP)" in text
    assert "`/project1/glsl1_pixel` (named by `pixeldat`) is empty" in text


def test_the_file_form_reads_an_older_component_s_statuses_itself(answers):
    text = answers("glsl.file_older_no_shader_said_ok")
    assert text.splitlines()[0].startswith("⚠️ NOT EVERY SHADER WAS COMPILED")
    assert "ALL SHADERS COMPILE OK" not in text


def test_the_file_form_still_says_all_ok_and_failed(answers):
    assert answers("glsl.file_all_ok").startswith("✅ ALL SHADERS COMPILE OK")
    assert answers("glsl.file_failed").startswith("❌ GLSL COMPILE FAILED")
    assert answers("glsl.file_op_errors").startswith("⚠️ SHADERS COMPILE, BUT AN OP HAS ERRORS")


# ---- the receipt after an edit ---------------------------------------------------------

def test_the_receipt_names_a_missing_shader(answers):
    text = answers("update.glsl_no_shader")
    assert ("\n\n⚠️ MISSING SHADER on `/project1/glsl1` after this edit: `computedat` names "
            "`glsl1_compute`, and no such DAT exists. Nothing shows that a shader was "
            "compiled: this is not a pass.") in text
    assert "GLSL compile OK" not in text
    assert "MISSING SHADER on `/project1/glsl1` after this edit" in answers("create.glsl_no_shader")
    assert "GLSL compile OK" not in answers("create.glsl_no_shader")


def test_the_receipt_names_an_empty_dat_and_keeps_the_attribute_note(answers):
    text = answers("update.glsl_no_shader_empty_dat")
    assert ("⚠️ MISSING SHADER on `/project1/glsl1` after this edit: `/project1/glsl1_pixel` "
            "(named by `pixeldat`) is empty; it is synced to shaders/pixel.glsl. Nothing "
            "shows that a shader was compiled: this is not a pass.") in text
    assert "outputattrs names `Colour`" in text


def test_the_receipt_says_when_no_shader_parameter_is_set(answers):
    assert ("⚠️ MISSING SHADER on `/project1/glsl1` after this edit: its shader DAT "
            "parameter `computedat` names no DAT. Nothing shows that a shader was "
            "compiled: this is not a pass.") in answers("update.glsl_no_shader_none_set")
    assert ("after this edit: none of its shader DAT parameters (`pixeldat`, `vertexdat`, "
            "`computedat`) names a DAT. Nothing shows"
            ) in answers("update.glsl_no_shader_none_of_several_set")


def test_the_receipt_says_when_there_is_no_compile_result(answers):
    text = answers("update.glsl_no_compile_result")
    assert ("\n\n⚠️ No compile result on `/project1/glsl1` after this edit: the Info DAT "
            "says neither \"Compiled Successfully\" nor an error, so nothing shows that "
            "the shader was compiled. This is not a pass; read it with "
            "get_glsl_status.") in text
    assert "GLSL compile OK" not in text


def test_the_receipt_is_about_the_compile_not_the_op_s_other_errors(answers):
    """As before: the edit tools report new errors in their own check."""
    assert "✅ GLSL compile OK on `/project1/glsl1`." in answers(
        "update.glsl_compiled_op_has_errors")
    assert "✅ GLSL compile OK on `/project1/glsl1`." in answers("update.glsl_ok")


def test_an_older_component_s_receipt_does_not_claim_a_compile(answers):
    text = answers("update.older_glsl_compile_not_said")
    assert ("\n\nNo GLSL compile error on `/project1/glsl1`. This webserver component is "
            "older than MCP API 1.16.0 and does not say whether the shader was compiled: "
            "check with get_glsl_status.") in text
    assert "GLSL compile OK" not in text


def test_an_older_component_s_receipt_still_names_a_missing_shader(answers):
    text = answers("update.older_glsl_no_shader_said_ok")
    assert "⚠️ MISSING SHADER on `/project1/glsl1` after this edit" in text
    assert "GLSL compile OK" not in text and "older than MCP API" not in text
