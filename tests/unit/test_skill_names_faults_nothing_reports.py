"""The how-to skill names five faults that TouchDesigner reports nowhere (TDMCP comparison
ticket 353).

Each was built in a test project and raised no error and no warning, and the skill said
nothing about it:

  1. an array on a GLSL TOP's Arrays page from a CHOP with many channels and one sample
  2. a click read from a Mouse In CHOP as a place in the picture
  3. a slider on the `speed` parameter of a Speed CHOP that has an input
  4. a feedback loop whose starting picture is a white Constant TOP
  5. counters kept in cells of the picture that holds a simulation

1 to 4 are facts, each read in TouchDesigner 2025.33550 for this change; 5 is advice. No
test here can show that TouchDesigner does what the lines say. The tests pin the sentences
that carry each fact, in the file the skill's map sends that work to, and that the symptom
table leads to them. The last test compares every parameter name, menu word and starting
value the lines use with the knowledge base, so a line cannot name what does not exist.

All but the last read files only. The last needs KB/operators.json and is skipped without it.
"""
from __future__ import annotations

import functools
import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SKILL = REPO / "Agents" / "td-builder-howto"

ARRAY = "**An array from a CHOP"
CLICK = "**A click in a picture is read from a panel"
SPEED = "**A speed control goes through a Speed CHOP.**"
START = "**The picture wired into a Feedback TOP is what the loop starts from**"
COUNTERS = "**Keep counters and clocks out of the picture that holds a simulation.**"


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
    said = _paragraph("glsl.md", ARRAY)
    assert "one element for each sample, not for each channel" in said
    assert "`array0type` says how many are sent: `float` sends one, `vec4` four, which is the most" in said
    # the case that was built, and what the shader then reads
    assert "eight channels and one sample, sent as `float`, is an array of one value" in said
    assert "the other seven never arrive" in said and "no error says so" in said
    # both ways out
    assert "one channel with a sample for each" in said
    assert "a Shuffle CHOP with `method` `swap` turns channels into samples" in said
    assert "`uniform float uVals[8];`" in said
    assert "Vectors page" in said


def test_a_click_is_read_from_a_panel():
    said = _paragraph("ui.md", CLICK)
    assert "A Mouse In CHOP gives the pointer's place on the whole screen" in said
    # why its numbers are no 0 to 1 across the picture
    assert "`output` starts at `aspect`; with `normal` the main monitor is -1 to 1" in said
    assert "are 1 for a press outside the picture too" in said
    assert "Show the picture in a Container COMP (its `top` parameter)" in said
    assert "`u` and `v`, the pointer's place across the panel from 0 to 1" in said
    assert "`v` is 0 at the bottom" in said
    assert "set while the left button is down on it" in said
    assert "`lselect`, 1 while the left button is down on it" in said
    assert "a Panel CHOP (`component` names the panel, `select` the values)" in said
    assert "`op('view').panel.u`" in said
    assert "a click" in _map_row("ui.md").split("|")[1]      # the map sends a click here


def test_a_speed_control_goes_into_the_input():
    said = _paragraph("ui.md", SPEED)
    assert "The control goes into the CHOP's **input**" in said
    assert "its `speed` parameter stops working once an input is wired" in said
    assert "a slider on it then changes nothing" in said


def test_the_starting_picture_of_a_feedback_loop():
    said = _paragraph("pops-and-rendering.md", START)
    assert "and what `reset` puts back" in said
    assert "A new Constant TOP is white" in said and "starts at 1 everywhere" in said
    assert "Set its colour to 0 (`colorr`, `colorg`, `colorb`; `alpha` too" in said
    assert "its `format` to a float one: `rgba32float`, `rg32float` for two values, `mono32float` for one" in said
    assert "follow while their own `format` is `useinput`" in said
    assert "an 8-bit picture keeps only 0 to 1" in said
    assert "a feedback loop" in _map_row("pops-and-rendering.md").split("|")[1]


def test_counters_stay_out_of_the_picture_that_holds_a_simulation():
    said = _paragraph("pops-and-rendering.md", COUNTERS)
    assert "reads those cells as data" in said
    assert "a small picture of their own" in said


@pytest.mark.parametrize("symptom, sends_to", [
    ("only the first of several values from a CHOP arrives in an array", "glsl.md"),
    ("A slider on a Speed CHOP changes nothing", "ui.md"),
    ("A click lands in the wrong place, or counts outside the picture", "ui.md"),
    ("A simulation starts at 1 everywhere, sloshes after a reset, or a wave comes out of one corner",
     "pops-and-rendering.md"),
])
def test_the_symptom_table_leads_to_the_line(symptom, sends_to):
    rows = [line for line in _read("errors-and-symptoms.md").splitlines()
            if line.startswith("|") and symptom in line.split("|")[1]]
    assert len(rows) == 1, f"{len(rows)} rows for {symptom!r}"
    assert f"[{sends_to}]({sends_to})" in rows[0].split("|")[2]


def test_no_guidance_file_puts_the_control_on_the_speed_parameter():
    """Two older files said otherwise: an expert file wired the control to the `speed`
    parameter, and a pattern file gave a Mouse In CHOP a range of 0 to 1."""
    plan = (REPO / "Agents" / "experts" / "td_glsl_expert" / "plan.md").read_text(encoding="utf-8")
    assert "Speed CHOP (speed param)" not in plan
    assert "control → Speed CHOP input" in plan
    patterns = (REPO / "Agents" / "expertise" / "td_network_patterns.yaml").read_text(encoding="utf-8")
    assert "0-1 to -1,1 range" not in patterns


# operator, file, paragraph, parameter, its starting value (None: not compared), menu words used
NAMED = [
    ("GLSL TOP", "glsl.md", ARRAY, "array0type", None, ["float", "vec4"]),
    ("Shuffle CHOP", "glsl.md", ARRAY, "method", None, ["swap"]),
    ("Mouse In CHOP", "ui.md", CLICK, "output", "aspect", ["aspect", "normal"]),
    ("Mouse In CHOP", "ui.md", CLICK, "lbuttonname", "", []),
    ("Container COMP", "ui.md", CLICK, "top", None, []),
    ("Container COMP", "ui.md", CLICK, "uvbuttonsmiddle", False, []),
    ("Container COMP", "ui.md", CLICK, "uvbuttonsright", False, []),
    ("Panel CHOP", "ui.md", CLICK, "component", None, []),
    ("Panel CHOP", "ui.md", CLICK, "select", None, []),
    ("Speed CHOP", "ui.md", SPEED, "speed", None, []),
    ("Feedback TOP", "pops-and-rendering.md", START, "reset", None, []),
    ("Feedback TOP", "pops-and-rendering.md", START, "format", "useinput", ["useinput"]),
    ("Constant TOP", "pops-and-rendering.md", START, "colorr", 1.0, []),
    ("Constant TOP", "pops-and-rendering.md", START, "colorg", 1.0, []),
    ("Constant TOP", "pops-and-rendering.md", START, "colorb", 1.0, []),
    ("Constant TOP", "pops-and-rendering.md", START, "alpha", 1.0, []),
    ("Constant TOP", "pops-and-rendering.md", START, "format", None,
     ["rgba32float", "rg32float", "mono32float"]),
]


@functools.lru_cache(maxsize=1)
def _kb_operators() -> dict:
    """KB/operators.json is gitignored: read it lazily, never at module scope."""
    path = REPO / "KB" / "operators.json"
    if not path.exists():
        pytest.skip("KB/operators.json is not in this checkout")
    ops = json.loads(path.read_text(encoding="utf-8"))["operators"]
    return {o["name"]: o for o in ops if o.get("name")}


@pytest.mark.requires_kb
def test_every_name_word_and_starting_value_the_lines_use_is_in_the_kb():
    kb = _kb_operators()
    bad = []
    for operator, file_name, start, name, default, words in NAMED:
        said = _paragraph(file_name, start)
        for token in [name, *words]:
            if f"`{token}`" not in said:
                bad.append(f"{file_name}: the paragraph no longer names `{token}`")
        entry = kb.get(operator)
        if entry is None:
            bad.append(f"{operator}: not in the KB")
            continue
        par = {p["code"]: p for p in entry["parameters"]}.get(name)
        if par is None:
            bad.append(f"{operator} {name}: no such parameter")
            continue
        if default is not None and par.get("default") != default:
            bad.append(f"{operator} {name}: starts at {par.get('default')!r}, not {default!r}")
        for word in words:
            if word not in (par.get("menuNames") or []):
                bad.append(f"{operator} {name}: {word!r} is not a menu word")
    assert bad == [], "\n  ".join(["the skill's lines disagree with the KB:", *bad])
