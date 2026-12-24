"""Small contradictions in the guidance stay fixed (TDMCP comparison ticket 28).

Each was confirmed in source on 2026-12-19 before it was fixed:

  1. The critic's pass mark: its prompt says pass at 0.75, conditional pass
     at 0.65 ("UPDATED SCORING"); its config.yaml said overall_threshold 0.65.
  2. A shader's or a DAT's text was named four ways in the design examples
     (`shader`, `textContent`, `content`, `text`). The builder reads all four;
     the guidance teaches what td_build_project's own description teaches: a
     GLSL op's shader in `shader`, any other DAT's text in `content`.
  3. Converter operators were written in mixed case (`toptoChop`,
     `choptotop`, `soptoChop`); TouchDesigner's names end in the family in
     capitals (`toptoCHOP`), as docs/TOE_FORMAT_LEARNINGS.md teaches.
  4. A placement example stepped 200 where the rule steps 150.

Two more, from the code review of 2026-12-23 (ticket 146, finding 54):

  5. layout.md told the reader to start at (0, 0) beside the always-on rule
     "never (0,0)", and did not say how the two fit together.
  6. pops-and-rendering.md sent the reader to `find_similar_networks` "with the
     right keywords"; that tool takes an example's id, no words.

And one that keeps a new line true (ticket 148):

  7. offline.md names two answer fields that say where a new operator starts; both must
     be fields the server's answers really have.

And two for the sentences of ticket 188:

  8. live.md gives the form in which a node tool sets an expression and a bind; the webserver
     component must write the text of both (a text under another key is refused).
  9. live.md says that an extension object at the end of a script can hang an older component;
     python.md may not send the reader to do it with ``comp.extensions``, a list of them.

Hermetic: reads files, and the two servers' own tool lists (no KB, no TouchDesigner).
"""
from __future__ import annotations

import asyncio
import enum
import json
import re
import sys
import types
from pathlib import Path

import pytest
from live_fakes import load_webserver_module

yaml = pytest.importorskip("yaml", reason="pyyaml is in requirements-light")

REPO = Path(__file__).resolve().parents[2]
AGENTS = REPO / "Agents"
SKILL_DIR = AGENTS / "td-builder-howto"
BRIDGE = REPO / "MCP" / "server_core" / "meta_agentic" / "execution" / "toe_builder_bridge.py"
SERVER = REPO / "MCP" / "server_core" / "mcp_server.py"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _guidance_files():
    """Every file an agent can be given: expertise YAML, expert prompts, skills."""
    return sorted(list((AGENTS / "expertise").glob("*.yaml")) + list(AGENTS.rglob("*.md")))


_IDS = lambda p: p.relative_to(REPO).as_posix()  # noqa: E731


# --- 1. the critic's pass mark -----------------------------------------------

def _critic_scoring():
    text = _read(AGENTS / "experts" / "critic" / "build.md")
    block = text.split("## UPDATED SCORING", 1)[1].split("```yaml", 1)[1].split("```", 1)[0]
    return yaml.safe_load(block)["scoring"]


def test_critic_config_uses_the_prompts_pass_marks():
    scoring = _critic_scoring()
    cfg = yaml.safe_load(_read(AGENTS / "experts" / "critic" / "config.yaml"))
    for name, review in cfg["review_types"].items():
        assert review["overall_threshold"] == scoring["pass_threshold"], name
        assert review["conditional_threshold"] == scoring["conditional_pass"], name


def test_critic_prose_uses_the_same_pass_marks():
    scoring = _critic_scoring()
    text = _read(AGENTS / "experts" / "critic" / "build.md")
    for m in re.finditer(r"threshold:\s*([0-9.]+)\s*#\s*pass;\s*([0-9.]+)\s*=\s*conditional", text):
        assert float(m.group(1)) == scoring["pass_threshold"]
        assert float(m.group(2)) == scoring["conditional_pass"]
    for m in re.finditer(r"APPROVE \(if score >= ([0-9.]+)\)", text):
        assert float(m.group(1)) == scoring["pass_threshold"]


def test_critique_patterns_uses_the_configs_pass_marks():
    """The critic's config lists critique_patterns.yaml as its expertise, whose
    approval_thresholds still passed creative and technical reviews at 0.65 where the
    config passes them at 0.75 (ticket 133, item 5), and final approval at 0.95 with
    each criterion at 0.9 where the config says 0.75 and 0.6 (decided for ticket 132:
    the config's numbers, those of ticket 28)."""
    cfg = yaml.safe_load(_read(AGENTS / "experts" / "critic" / "config.yaml"))["review_types"]
    patterns = yaml.safe_load(_read(AGENTS / "expertise" / "critique_patterns.yaml"))
    marks = patterns["approval_thresholds"]
    assert set(marks) == set(cfg), "the two files name different review types"
    for name, review in cfg.items():
        assert marks[name]["overall_threshold"] == review["overall_threshold"], name
        wanted = {c["name"]: c["threshold"] for c in review["criteria"]}
        for item in marks[name]["required_criteria"]:
            for criterion, mark in item.items():
                assert mark == wanted.get(criterion), f"{name}: {criterion}"


# --- 2. one name for shader / DAT text ----------------------------------------

def test_the_taught_names_are_the_builders_own():
    # The fields a text is read from are in core/design_parts.py since ticket 78: the
    # builder asks it, and so does td_validate.
    parts = _read(REPO / "MCP" / "engine" / "core" / "design_parts.py")
    assert re.search(r'"pixel":\s*\[\s*"shader"', parts), "the builder no longer reads `shader`"
    assert re.search(r'SCRIPT_FIELDS = \([^)]*"content"', parts) and re.search(
        r'ROWS_FIELDS = \("content"', parts), "the builder no longer reads a DAT's `content`"
    bridge = _read(BRIDGE)
    for call in ("_PARTS.docked_text(", "_PARTS.dat_script(", "_PARTS.table_places("):
        assert call in bridge, f"the builder no longer reads its text fields through {call}"
    server = re.sub(r'"\s*\n\s*"', "", _read(SERVER))  # join adjacent string literals
    assert "GLSL ops take the shader in `shader`" in server


@pytest.mark.parametrize("path", _guidance_files(), ids=_IDS)
def test_no_other_name_for_dat_text(path):
    hits = [f"line {i}" for i, line in enumerate(_read(path).splitlines(), 1)
            if "textContent" in line]
    assert hits == [], f"teach `content` for a DAT's text, not `textContent`: {hits}"


def test_a_glsl_op_example_takes_its_shader_in_shader():
    text = _read(AGENTS / "experts" / "network_builder" / "build.md")
    section = text.split("### GLSL Shader Integration", 1)[1].split("\n### ", 1)[0]
    assert '"shader":' in section and '"content":' not in section


def test_table_dat_problem_names_content():
    fix = yaml.safe_load(_read(AGENTS / "expertise" / "td_problems.yaml"))["problems"]["PROB-013"]["fix"]
    assert "`content` field" in fix and "`text` field" not in fix


# --- 3. converter names -------------------------------------------------------

_CONVERTER = re.compile(r"\b(top|chop|sop|dat|pop|mat)to(top|chop|sop|dat|pop|mat)\b", re.I)


def converter_misspellings(text: str) -> list[str]:
    bad = []
    for i, line in enumerate(text.splitlines(), 1):
        for m in _CONVERTER.finditer(line):
            src, fam = m.group(1), m.group(2)
            if m.group(0) != f"{src.lower()}to{fam.upper()}":
                bad.append(f"line {i}: {m.group(0)}")
    return bad


def test_the_check_catches_mixed_case():
    assert converter_misspellings("toptoChop choptotop sopToCHOP soptoChop") != []
    assert len(converter_misspellings("toptoChop choptotop sopToCHOP soptoChop")) == 4
    assert converter_misspellings("toptoCHOP choptoTOP dattoCHOP poptoCHOP CHOP:topto") == []


@pytest.mark.parametrize("path", _guidance_files(), ids=_IDS)
def test_converter_names_end_in_the_family_in_capitals(path):
    bad = converter_misspellings(_read(path))
    assert bad == [], f"write converters as TouchDesigner names them (toptoCHOP): {bad}"


# --- 4. placement steps -------------------------------------------------------

_NODE_XY = re.compile(r"\.nodeX,\s*\w+\.nodeY\s*=\s*(-?\d+),\s*(-?\d+)")


@pytest.mark.parametrize("path", sorted(SKILL_DIR.glob("*.md")), ids=_IDS)
def test_skill_placement_examples_step_150(path):
    for m in _NODE_XY.finditer(_read(path)):
        x, y = int(m.group(1)), int(m.group(2))
        assert x % 150 == 0 and y % 150 == 0, f"{m.group(0)}: the rule steps 150"


def test_designer_example_positions_step_150():
    text = _read(AGENTS / "experts" / "td_designer" / "build.md")
    for m in re.finditer(r"position: \[(-?\d+), (-?\d+)\]", text):
        x, y = int(m.group(1)), int(m.group(2))
        assert x % 150 == 0 and y % 150 == 0, f"{m.group(0)}: the rule steps 150"


# --- 5. the origin, and the rule "never (0,0)" ---------------------------------

_TO_ORIGIN = re.compile(r"\b(?:start|place|put|set)\b[^.\n]*\(0, ?0\)", re.I)


def unexplained_origins(text: str) -> list[str]:
    """Lines that send a node to (0, 0) and do not say that this is on purpose."""
    return [f"line {i}: {line.strip()[:80]}" for i, line in enumerate(text.splitlines(), 1)
            if _TO_ORIGIN.search(line) and "never" not in line.split("(0", 1)[0]
            and "on purpose" not in line]


def test_the_origin_check_catches_the_old_line():
    old = "- **First op in an empty container**: start at `(0, 0)`; the next one grows right"
    assert len(unexplained_origins(old)) == 1
    assert unexplained_origins("### Place every node: never leave ops at (0,0)") == []


def test_the_always_on_rule_still_says_never_the_origin():
    """If this goes, the clause in layout.md explains a rule that is no longer there."""
    assert "never (0,0)" in _read(REPO / "docs" / "NON_NEGOTIABLES.md")


@pytest.mark.parametrize("path", sorted(SKILL_DIR.glob("*.md")), ids=_IDS)
def test_a_node_goes_to_the_origin_only_on_purpose(path):
    assert unexplained_origins(_read(path)) == [], (
        "the always-on rule says never (0,0): say that this one is set there on purpose")


def test_layout_says_what_the_rule_means():
    line = next(x for x in _read(SKILL_DIR / "layout.md").splitlines()
                if x.startswith("- **First op in an empty container**"))
    assert "on purpose" in line and "never (0,0)" in line


# --- 6. a tool the skill hands words or arguments to takes them ----------------

@pytest.fixture(scope="module")
def tool_arguments():
    """{tool: the names of its arguments}, from the two servers' own tool lists."""
    for part in ("server_core", "live_client", ""):
        folder = str(REPO / "MCP" / part)
        if folder not in sys.path:
            sys.path.insert(0, folder)
    import mcp_server
    import td_live_client
    tools = list(asyncio.run(mcp_server.list_tools())) + list(td_live_client.TD_LIVE_TOOLS)
    return {t.name: set(t.inputSchema.get("properties", {})) for t in tools}


_WITH_WORDS = re.compile(r"`(\w+)(?:\([^`]*\))?` with (?:the right |your |a few )?(?:key)?words")
_CALL = re.compile(r"\b([a-z]\w*)\(([^()`]*)\)")


def tools_given_words(text: str) -> list[str]:
    return _WITH_WORDS.findall(text)


def test_the_words_check_reads_the_old_sentence(tool_arguments):
    old = "(`find_operator_examples('keyboardinCHOP')`, `find_similar_networks` with the right keywords)"
    assert tools_given_words(old) == ["find_similar_networks"]
    assert "query" not in tool_arguments["find_similar_networks"]
    assert "query" in tool_arguments["hybrid_search"]


def test_a_tool_the_skill_gives_words_to_takes_words(tool_arguments):
    named = {p.name: tools_given_words(_read(p)) for p in SKILL_DIR.glob("*.md")}
    assert named["pops-and-rendering.md"], "the hand-off names no search by words any more"
    wrong = [(f, tool) for f, tools in named.items() for tool in tools
             if "query" not in tool_arguments.get(tool, ())]
    assert wrong == [], f"these tools take no words: {wrong}"


def test_every_argument_the_guidance_passes_is_one_the_tool_has(tool_arguments):
    """The skills and, since ticket 262, the expert prompts and their pattern files."""
    seen, wrong = 0, []
    for p in _guidance_files():
        for m in _CALL.finditer(_read(p)):
            if m.group(1) not in tool_arguments:
                continue
            for arg in re.findall(r"\b([a-z_]+)\s*=(?!=)", m.group(2)):
                seen += 1
                if arg not in tool_arguments[m.group(1)]:
                    wrong.append(f"{p.name}: {m.group(1)}({arg}=...)")
    assert seen >= 40, f"the parser found only {seen} arguments: did the layout change?"
    assert wrong == []


# --- 7. the fields that say where a new operator starts ------------------------

def test_offline_names_the_starting_value_fields_the_server_gives(tool_arguments):
    line = next((x for x in _read(SKILL_DIR / "offline.md").splitlines()
                 if x.startswith("**A parameter a design leaves out**")), "")
    names = set(re.findall(r"`([a-z]+(?:_[a-z]+)+)`", line))
    fields = names - set(tool_arguments)
    assert {"get_operator_info", "get_parameter_detail"} <= names
    assert len(fields) == 2, f"one field for each of the two answers: {sorted(fields)}"
    server = _read(SERVER)
    missing = [f for f in sorted(fields) if f'"{f}"' not in server]
    assert missing == [], f"no answer of the server has these fields: {missing}"


# --- 8. and 9. sentences that keep a user's work safe (ticket 188) --------------

def test_live_gives_the_expression_and_bind_form_the_component_writes():
    api = load_webserver_module(
        str(REPO / "MCP" / "td-webserver" / "modules" / "mcp" / "services" / "api_service.py"),
        "api_service_skill_forms")
    modes = enum.Enum("Modes", "CONSTANT EXPRESSION BIND EXPORT")
    forms = [json.loads(m) for m in
             re.findall(r'`(\{"mode": [^`]*\})`', _read(SKILL_DIR / "live.md"))]
    assert [f["mode"] for f in forms] == ["expression", "bind"], forms
    for form, attribute in zip(forms, ("expr", "bindExpr")):
        par = types.SimpleNamespace(mode=modes.CONSTANT, expr="the old text",
                                    bindExpr="the old text", val=0)
        api.TouchDesignerApiService._apply_property(None, par, form)
        assert par.mode.name.lower() == form["mode"]
        text = [v for k, v in form.items() if k != "mode"]
        assert text and [getattr(par, attribute)] == text, f"{form} wrote {vars(par)}"


def test_no_file_of_the_skill_asks_for_the_extension_objects_themselves():
    bare = [f"{f.name}: {line.strip()}" for f in sorted(SKILL_DIR.glob("*.md"))
            for line in _read(f).splitlines() if re.search(r"`[\w.()'/]*\.extensions`", line)]
    assert bare == [], f"a script that ends with this can hang TouchDesigner: {bare}"
