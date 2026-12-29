"""The how-to skill names five faults that TouchDesigner reports nowhere (TDMCP comparison
ticket 353).

Each was built in a test project and raised no error and no warning, and the skill said
nothing about it:

  1. an array on a GLSL TOP's Arrays page from a CHOP with many channels and one sample
  2. a click read from a Mouse In CHOP as a place in the picture
  3. a slider on the `speed` parameter of a Speed CHOP that has an input
  4. a feedback loop whose starting picture is a white Constant TOP
  5. counters kept in cells of the picture that holds a simulation

The facts behind 1 to 4 are in TouchDesigner's own help (GLSL TOP, Mouse In CHOP, Speed
CHOP, Feedback TOP, Panel Value) and in the knowledge base (the defaults of a Constant
TOP's colour and of the Mouse In CHOP's `output`); 5 is advice. No test here can show that
TouchDesigner does what the lines say: these pin that the lines are there, in the file the
skill's map sends that work to, and that the symptom table leads to them.

Hermetic: reads files. No KB, no TouchDesigner.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SKILL = REPO / "Agents" / "td-builder-howto"


def _read(name: str) -> str:
    return (SKILL / name).read_text(encoding="utf-8")


def _paragraph(name: str, start: str) -> str:
    """The one paragraph, or list item, of the file that starts with `start`."""
    found = [block for block in re.split(r"\n(?=\s*\n|- )", _read(name))
             if block.strip().lstrip("- ").startswith(start)]
    assert len(found) == 1, f"{name}: {len(found)} paragraphs start with {start!r}"
    return found[0]


def _map_row(file_name: str) -> str:
    rows = [line for line in _read("SKILL.md").splitlines()
            if line.startswith("|") and f"]({file_name})" in line]
    assert len(rows) == 1, f"SKILL.md has {len(rows)} map rows for {file_name}"
    return rows[0]


def test_an_array_from_a_chop_has_an_element_for_each_sample():
    said = _paragraph("glsl.md", "**An array from a CHOP")
    assert "one element for each sample, not for each channel" in said
    assert "`array0type`" in said and "`float` sends one" in said and "`vec4` four" in said
    # the case that was built, and both ways out
    assert "eight channels and one sample" in said and "no error says so" in said
    assert "one channel with a sample for each" in said and "`swap`" in said
    assert "Vectors page" in said


def test_a_click_is_read_from_a_panel():
    said = _paragraph("ui.md", "**A click in a picture is read from a panel")
    assert "Mouse In CHOP" in said and "whole screen" in said
    assert "`aspect`" in said and "-1 to 1" in said          # why its numbers are no 0 to 1
    assert "anywhere on the desktop" in said
    for value in ("`u`", "`v`", "`lselect`"):
        assert value in said
    assert "Container COMP" in said and "Panel CHOP" in said
    assert "a click" in _map_row("ui.md").split("|")[1]      # the map sends a click here


def test_a_speed_control_goes_into_the_input():
    said = _paragraph("ui.md", "**A speed control goes through a Speed CHOP.**")
    assert "**input**" in said
    assert "`speed` parameter is switched off as soon as an input is wired" in said
    assert "changes nothing" in said


def test_the_starting_picture_of_a_feedback_loop():
    said = _paragraph("pops-and-rendering.md",
                      "**The picture wired into a Feedback TOP is what the loop starts from**")
    assert "`reset`" in said and "Constant TOP is white" in said
    assert "colour to 0" in said
    assert "`rgba32float`" in said and "`mono32float`" in said
    assert "8-bit picture keeps only 0 to 1" in said
    assert "a feedback loop" in _map_row("pops-and-rendering.md").split("|")[1]


def test_counters_stay_out_of_the_picture_that_holds_a_simulation():
    said = _paragraph("pops-and-rendering.md",
                      "**Keep counters and clocks out of the picture that holds a simulation.**")
    assert "reads those cells as data" in said
    assert "a small picture of their own" in said


@pytest.mark.parametrize("symptom, sends_to", [
    ("only the first of several values from a CHOP arrives in an array", "glsl.md"),
    ("A slider on a Speed CHOP changes nothing", "ui.md"),
    ("A click lands in the wrong place, or counts outside the picture", "ui.md"),
])
def test_the_symptom_table_leads_to_the_line(symptom, sends_to):
    rows = [line for line in _read("errors-and-symptoms.md").splitlines()
            if line.startswith("|") and symptom in line.split("|")[1]]
    assert len(rows) == 1, f"{len(rows)} rows for {symptom!r}"
    assert f"[{sends_to}]({sends_to})" in rows[0].split("|")[2]
