"""A loaded expert prompt sends the model to another expert only where the skill does (ticket 152).

The experts table in ``Agents/td-builder-howto/SKILL.md`` says when an expert is
worth fetching. Two of its rows were narrowed after a measurement (ticket 148,
from ticket 123's run): ``network_builder`` from a number of operators up, and
``td_glsl_expert`` for a new GLSL POP or compute shader or a question the skill's
``glsl.md`` leaves open, not for a small pixel shader.

A prompt that is already loaded wins over the table. Three places in the expert
prompts said "every design" and "any shader"; so each place that sends the model
to one of these two experts is held to its row here.

The number and the words of the GLSL condition are read from ``SKILL.md``, never
typed in this file. When a row changes, these tests fail until each place says
the new thing, or until the row's reader below is taught the row's new shape.

Nothing here says the narrower rows are cheaper or better: no model run has
compared the two wordings.

Hermetic: reads files only. No KB, no TouchDesigner, no server import.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
AGENTS = REPO / "Agents"
SKILL = AGENTS / "td-builder-howto" / "SKILL.md"
EXPERTS = AGENTS / "experts"
RULES = REPO / "docs" / "NON_NEGOTIABLES.md"
HEADING = "## Expert prompts"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


# --- reading the two rows ----------------------------------------------------

def fetch_cell(skill_text: str, expert: str) -> str:
    """The "Fetch it" cell of one expert's row in the table under HEADING."""
    lines = skill_text.split("\n")
    assert HEADING in lines, f"no {HEADING!r} heading in the skill"
    for line in lines[lines.index(HEADING) + 1:]:
        if line.startswith("## "):
            break
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and cells[0] == f"`{expert}`":
            assert len(cells) == 3, f"the {expert} row is not expert, purpose, when: {line}"
            return cells[2]
    raise AssertionError(f"no row for `{expert}` under {HEADING!r}")


NUMBER_WORDS = {w: n for n, w in enumerate(
    "two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen twenty".split(), start=2)}


def builder_number(cell: str) -> tuple[str, int]:
    """The one number the network_builder row names, as (the word it uses, its value)."""
    found = [(w, n) for w, n in NUMBER_WORDS.items() if re.search(rf"\b{w}\b", cell, re.I)]
    found += [(d, int(d)) for d in re.findall(r"\b\d+\b", cell)]
    assert len(found) == 1, (
        f"the network_builder row should name one number of operators, found {found} in "
        f"{cell!r}: teach builder_number the row's new shape, then read every place again")
    return found[0]


_GLSL_ROW = re.compile(
    r"^Before a new (?P<first>.+?) or (?P<second>.+?), or if `(?P<file>[^`]+)` does not "
    r"answer; not for a (?P<not_for>.+)$")


def glsl_condition(cell: str) -> dict:
    """The td_glsl_expert row in parts: what it is fetched for, the skill file whose
    silence also sends there, and what it is not fetched for."""
    m = _GLSL_ROW.match(cell)
    assert m, (
        f"the td_glsl_expert row has a new shape: {cell!r}. Teach glsl_condition the new "
        "shape, then read every place in GLSL_PLACES against the new row")
    return {"fetch_for": [m["first"], m["second"]], "file": m["file"], "not_for": m["not_for"]}


def glsl_terms(cell: str) -> list[str]:
    c = glsl_condition(cell)
    return c["fetch_for"] + [c["file"], c["not_for"]]


def threshold(cell: str) -> re.Pattern:
    """"<the row's number> or more operators", as a word or in digits."""
    word, n = builder_number(cell)
    return re.compile(rf"\b(?:{re.escape(word)}|{n}) or more (?:operators|ops)\b", re.I)


# --- finding a place in a prompt ---------------------------------------------

def _headings(text: str) -> list[tuple[int, int, str]]:
    """(line index, level, heading line) for every heading outside fenced code."""
    out, fenced = [], False
    for i, line in enumerate(text.split("\n")):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and (m := re.match(r"(#{1,6}) ", line)):
            out.append((i, len(m.group(1)), line))
    return out


def section(text: str, heading_start: str) -> str:
    """The text from the one heading that starts with ``heading_start`` up to the next
    heading of its level or higher: sub-sections belong to it."""
    heads = _headings(text)
    hits = [h for h in heads if h[2].startswith(heading_start)]
    assert len(hits) == 1, f"{len(hits)} headings start with {heading_start!r}"
    start, level, _ = hits[0]
    end = next((i for i, lv, _ in heads if i > start and lv <= level), None)
    return "\n".join(text.split("\n")[start:end])


# Each place where a prompt tells the model when a design goes to network_builder:
# (prompt file under Agents/experts, the start of the heading it is under).
BUILDER_PLACES = [
    ("td_designer/build.md", "## MANDATORY: EVERY DESIGN ENDS IN A BUILT FILE"),
    ("td_designer/build.md", "## Handoff to network_builder"),
    ("td_designer/plan.md", "## Required Initialization"),
    ("ui_expert/build.md", "## Handoff to network_builder"),
]

# Each place where a prompt tells the model when to load, or to ask for, the GLSL expert.
GLSL_PLACES = [
    ("td_designer/build.md", "### GLSL Shaders"),
    ("network_builder/build.md", "### GLSL Validation"),
]


@pytest.fixture(scope="module")
def rows() -> dict:
    skill = _read(SKILL)
    return {"builder": fetch_cell(skill, "network_builder"),
            "glsl": fetch_cell(skill, "td_glsl_expert")}


def test_the_two_rows_can_be_read(rows):
    word, n = builder_number(rows["builder"])
    assert n >= 2 and word
    assert all(glsl_terms(rows["glsl"])) and len(set(glsl_terms(rows["glsl"]))) == 4


@pytest.mark.parametrize("path,heading", BUILDER_PLACES)
def test_a_place_that_hands_a_design_to_the_builder_names_the_rows_number(rows, path, heading):
    text = section(_read(EXPERTS / path), heading)
    assert threshold(rows["builder"]).search(text), (
        f"{path}, {heading!r}: does not say the skill's row, {rows['builder']!r}")


@pytest.mark.parametrize("path,heading", GLSL_PLACES)
def test_a_place_that_sends_to_the_glsl_expert_says_the_rows_condition(rows, path, heading):
    text = section(_read(EXPERTS / path), heading).lower()
    missing = [t for t in glsl_terms(rows["glsl"]) if t.lower() not in text]
    assert not missing, (
        f"{path}, {heading!r}: does not name {missing} of the skill's row, {rows['glsl']!r}")


# --- no line sends everything ------------------------------------------------

_EVERYTHING = re.compile(
    r"\b(all|any|every|always|never|must|mandatory|hard rule|single-operator|1-operator)\b",
    re.I)


def sends_everything(line: str, names: re.Pattern, qualified_by) -> bool:
    """True for a line that names the expert in a rule for everything ("ALL designs",
    "any shader code", "MUST reach") and does not carry the row's condition itself."""
    return bool(names.search(line) and _EVERYTHING.search(line) and not qualified_by(line))


def _prompt_lines(own_folder: str):
    """Every line of every phase prompt, except the named expert's own prompts."""
    for path in sorted(EXPERTS.glob("*/*.md")):
        if path.parent.name != own_folder:
            for no, line in enumerate(_read(path).split("\n"), start=1):
                yield f"{path.relative_to(AGENTS).as_posix()}:{no}", line


_BUILDER = re.compile(r"network_builder", re.I)
_GLSL_EXPERT = re.compile(r"td_glsl_expert|glsl expert", re.I)


def test_no_prompt_sends_every_design_to_the_builder(rows):
    fits = threshold(rows["builder"]).search
    wrong = [f"{where}: {line.strip()}" for where, line in _prompt_lines("network_builder")
             if sends_everything(line, _BUILDER, fits)]
    assert not wrong, "\n".join(wrong)


def test_no_prompt_sends_every_shader_to_the_glsl_expert(rows):
    terms = [t.lower() for t in glsl_terms(rows["glsl"])]

    def fits(line):
        return any(t in line.lower() for t in terms)

    wrong = [f"{where}: {line.strip()}" for where, line in _prompt_lines("td_glsl_expert")
             if sends_everything(line, _GLSL_EXPERT, fits)]
    assert not wrong, "\n".join(wrong)


# The sentences ticket 152 found, as they stood on 2026-12-23, kept so that the line
# checks above are proven to see them. They are in no prompt any more.
OLD_BUILDER = [
    "## MANDATORY: ALL OUTPUTS TO NETWORK_BUILDER",
    "**HARD RULE: every design spec MUST reach network_builder and end in a td_build_project "
    "tool call** (a TD Builder non-negotiable; canonical: docs/NON_NEGOTIABLES.md).",
    "The **build pipeline (td_designer -> network_builder -> td_build_project) is never "
    "skipped or collapsed** (a TD Builder non-negotiable; canonical: docs/NON_NEGOTIABLES.md).",
    "**REMINDER: network_builder always invokes the td_build_project tool. Design specs that "
    "don't result in tool calls are failures.**",
]
OLD_GLSL = [
    "**TRIGGER KEYWORDS** - If the request contains ANY of these, load the GLSL expert "
    "guidance BEFORE writing any shader code:",
]
# Old lines a check of one line cannot see, because the "never" or the "reject" was in a
# heading or a neighbouring line. The places' own tests held them; here they only may
# not come back word for word.
OLD_OTHER = [
    "- Skip the network_builder step",
    "**Skipping the GLSL expert guidance causes build failures. These bugs were found in "
    "production testing.**",
    "- [ ] Verify shader code came from `td_glsl_expert` (not ad-hoc)",
    "- [ ] If GLSL appears without td_glsl_expert call, **reject and request expert review**",
]


def test_the_line_checks_see_the_old_sentences(rows):
    fits_builder = threshold(rows["builder"]).search
    for line in OLD_BUILDER:
        assert sends_everything(line, _BUILDER, fits_builder), line
    terms = [t.lower() for t in glsl_terms(rows["glsl"])]
    for line in OLD_GLSL:
        assert sends_everything(line, _GLSL_EXPERT, lambda s: any(t in s.lower() for t in terms)), line


def test_the_old_sentences_are_in_no_prompt():
    back = [(path.relative_to(AGENTS).as_posix(), s)
            for s in OLD_BUILDER + OLD_GLSL + OLD_OTHER
            for path in sorted(EXPERTS.glob("*/*.md")) if s in _read(path)]
    assert not back, back


def test_a_line_with_the_rows_condition_passes(rows):
    word, n = builder_number(rows["builder"])
    for number in (word, str(n)):
        line = f"Every design of {number} or more operators goes to network_builder."
        assert not sends_everything(line, _BUILDER, threshold(rows["builder"]).search), line
    other = "nine" if word != "nine" else "eight"
    line = f"Every design of {other} or more operators goes to network_builder."
    assert sends_everything(line, _BUILDER, threshold(rows["builder"]).search), line


# --- the always-on rules name no expert --------------------------------------

def _always_on_rules() -> str:
    text = _read(RULES)
    m = re.search(r"<!-- INSTRUCTIONS:BEGIN -->(.*?)<!-- INSTRUCTIONS:END -->", text, re.S)
    assert m, "docs/NON_NEGOTIABLES.md no longer marks its instructions block"
    return m.group(1)


def _expert_names() -> list[str]:
    return sorted(p.parent.name for p in EXPERTS.glob("*/config.yaml"))


def test_the_always_on_rules_name_no_expert():
    """The premise of the next test, read from the file: the build rule there is about
    td_validate and td_build_project."""
    rules = _always_on_rules()
    assert "td_build_project" in rules and "td_validate" in rules
    named = [e for e in _expert_names() if re.search(rf"\b{e}\b", rules)]
    assert not named, f"the always-on rules now name {named}: read the prompts' citations again"


def test_no_prompt_cites_the_always_on_rules_for_a_hand_off_to_an_expert():
    """A line that gives docs/NON_NEGOTIABLES.md as its source may not name an expert:
    that file says which tools a build goes through, not who calls them."""
    experts = _expert_names()
    wrong = []
    for path in sorted(EXPERTS.glob("*/*.md")):
        for no, line in enumerate(_read(path).split("\n"), start=1):
            if "NON_NEGOTIABLES" in line or re.search(r"non-negotiable", line, re.I):
                named = [e for e in experts if re.search(rf"\b{e}\b", line)]
                if named:
                    wrong.append(f"{path.relative_to(AGENTS).as_posix()}:{no} names {named}")
    assert not wrong, "\n".join(wrong)


# --- the templates the designer's rule points to ------------------------------

@pytest.mark.parametrize("expert", ["td_designer"])
def test_the_templates_a_small_pixel_shader_starts_from_reach_the_expert(expert):
    """The designer's GLSL rule sends a small pixel shader to `glsl_templates` in its own
    curated expertise. That holds while a file its config lists has that block; if the
    block moves or goes, reword the rule in the same change."""
    yaml = pytest.importorskip("yaml", reason="pyyaml is in requirements-light")
    cfg = yaml.safe_load(_read(EXPERTS / expert / "config.yaml"))
    rule = section(_read(EXPERTS / expert / "build.md"), "### GLSL Shaders")
    assert "`glsl_templates`" in rule
    holders = [item["path"] for item in cfg.get("expertise_inputs") or []
               if re.search(r"^\s*glsl_templates:", _read(REPO / item["path"]), re.M)]
    assert holders, f"no expertise file {expert} receives has a glsl_templates block"


# --- the readers themselves --------------------------------------------------

def test_the_number_reader_takes_a_word_or_digits_and_refuses_two_numbers():
    assert builder_number("Before building ten or more ops") == ("ten", 10)
    assert builder_number("Before building 12 or more ops") == ("12", 12)
    with pytest.raises(AssertionError):
        builder_number("Before building a design of more than a few ops")
    with pytest.raises(AssertionError):
        builder_number("Before building ten or more ops, or three containers")


def test_the_glsl_reader_splits_the_row_and_refuses_another_shape():
    got = glsl_condition("Before a new A thing or B thing, or if `f.md` does not answer; "
                         "not for a small C")
    assert got == {"fetch_for": ["A thing", "B thing"], "file": "f.md", "not_for": "small C"}
    with pytest.raises(AssertionError):
        glsl_condition("Before writing or fixing a shader")


def test_a_section_ends_at_the_next_heading_of_its_level_and_skips_code():
    text = "# T\n## A\none\n### A1\ntwo\n```\n## not a heading\n```\n## B\nthree\n"
    assert section(text, "## A") == "## A\none\n### A1\ntwo\n```\n## not a heading\n```"
    assert section(text, "### A1").endswith("```")
    with pytest.raises(AssertionError):
        section(text, "## C")
