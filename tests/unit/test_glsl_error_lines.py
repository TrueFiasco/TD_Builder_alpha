"""Ticket 165: the lines after an ``ERROR:`` line that name what is wrong are kept.

A GLSL MAT whose vertex and pixel shader declare one varying with two types has this
in its Info DAT (measured on TouchDesigner 2025.33550, ticket 135's live run)::

    ERROR: Linking vertex and fragment stages: Types must match:
        vertex stage: " vec2 vTdb"
        fragment stage: " vec4 vTdb"

The component kept only lines with "ERROR:" in them, so an agent read "Types must
match:" and neither the varying nor its two types. Since MCP API 1.19.0 the indented
lines that follow an error stay with it, as one entry. For an older component the
client takes them from the Info DAT text a status carries. A receipt after an edit
carries no such text: it says that the lines are left out and which tool shows them.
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

FIRST = "ERROR: Linking vertex and fragment stages: Types must match:"
WHOLE = FIRST + '\nvertex stage: " vec2 vTdb"\nfragment stage: " vec4 vTdb"'
SHOWN = ["  - " + FIRST, '    vertex stage: " vec2 vTdb"', '    fragment stage: " vec4 vTdb"']
LEFT_OUT = ("This webserver component is older than MCP API 1.19.0 and leaves out the "
            "lines after an error that ends in a colon: get_glsl_status shows them.")


@pytest.fixture(scope="module")
def measured():
    with open(_FIXTURE, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def scan():
    if _MODULES_DIR not in sys.path:
        sys.path.append(_MODULES_DIR)
    spec = importlib.util.spec_from_file_location(
        "td_utils_glsl_error_lines", os.path.join(_MODULES_DIR, "utils", "glsl.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.scan_compiler_log


@pytest.fixture(scope="module")
def answers():
    import live_answer_cases
    import live_answers_harness as harness

    live = harness.load_client(harness.CLIENT_PY, name="td_live_client_glsl_error_lines")
    cases = {c["id"]: c for c in live_answer_cases.cases()}

    def text(case_id):
        outcome = harness.run_case(live, cases[case_id])
        assert "raised" not in outcome, outcome.get("raised")
        return "\n".join(b.get("text", "") for b in outcome["content"])
    return text


# ---- the component's reading of the Info DAT ------------------------------------------

def test_the_component_keeps_the_varying_and_its_types_with_the_error(scan, measured):
    assert scan(measured["mcp_api_1_18_0"]["mat_link_types_differ"]["compiler_log"]) == [WHOLE]


def test_every_other_measured_log_reads_as_before(scan, measured):
    """None of them has an indented line after an error."""
    read = 0
    for version in ("mcp_api_1_15_0", "mcp_api_1_16_0", "mcp_api_1_18_0"):
        for name, reply in measured[version].items():
            if name != "mat_link_types_differ" and "compiler_log" in reply:
                assert scan(reply["compiler_log"]) == reply["compiler_errors"], (version, name)
                read += 1
    assert read > 20


@pytest.mark.parametrize("log, entries", [
    ("ERROR: a:\n    one\n\ttwo\nERROR: b", ["ERROR: a:\none\ntwo", "ERROR: b"]),
    ("ERROR: a:\n    one\nERROR: b:\n    two", ["ERROR: a:\none", "ERROR: b:\ntwo"]),
    ("ERROR: a\n\n    not of it", ["ERROR: a"]),
    ("ERROR: a\nPixel Shader Compile Results:\n    x", ["ERROR: a"]),
    ("    ERROR: a\n    ERROR: b", ["ERROR: a", "ERROR: b"]),
    ("    no error before it\nERROR: a", ["ERROR: a"]),
    ("ERROR: a:\r\n    one\r\n", ["ERROR: a:\none"]),
], ids=["spaces_and_tab", "two_errors", "blank_line_ends_it", "unindented_line_ends_it",
        "indented_errors_stay_apart", "indented_line_before", "windows_line_ends"])
def test_only_the_indented_lines_right_after_an_error_belong_to_it(scan, log, entries):
    assert scan(log) == entries


# ---- what the agent reads -------------------------------------------------------------

def test_the_status_shows_the_varying_and_its_types_under_the_error(answers):
    assert "\n".join(SHOWN) in answers("glsl.error_lines")


def test_the_status_of_an_older_component_reads_the_same(answers):
    """It sends the first line only; the Info DAT text beside it holds the others."""
    assert answers("glsl.older_error_lines") == answers("glsl.error_lines")
    assert "\n".join(SHOWN) in answers("glsl.measured_1_18_mat_link_types_differ")


def test_the_receipt_shows_the_varying_and_its_types_under_the_error(answers):
    text = answers("update.glsl_error_lines")
    assert "\n".join(SHOWN) in text and LEFT_OUT not in text


def test_the_receipt_of_an_older_component_says_where_the_lines_are(answers):
    lines = answers("update.older_glsl_error_lines").splitlines()
    assert lines.count("  - " + FIRST) == 1 and lines.count(LEFT_OUT) == 1
    assert not any("vec2" in ln for ln in lines)


def test_a_receipt_with_whole_errors_says_nothing_about_left_out_lines(answers):
    assert LEFT_OUT not in answers("update.measured_multi_syntax_error")
