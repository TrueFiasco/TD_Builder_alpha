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

Hermetic: reads files only.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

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
    config passes them at 0.75 (ticket 133, item 5)."""
    cfg = yaml.safe_load(_read(AGENTS / "experts" / "critic" / "config.yaml"))["review_types"]
    patterns = yaml.safe_load(_read(AGENTS / "expertise" / "critique_patterns.yaml"))
    marks = patterns["approval_thresholds"]
    # final_approval is not held here: 0.95 there ("high bar for rigorous testing"),
    # 0.75 in the config; which is meant is not decided (pull request of ticket 133).
    for name in ("creative_review", "technical_review"):
        assert marks[name]["overall_threshold"] == cfg[name]["overall_threshold"], name


# --- 2. one name for shader / DAT text ----------------------------------------

def test_the_taught_names_are_the_builders_own():
    # The fields a text is read from are in core/design_parts.py since ticket 78: the
    # builder asks it, and so does td_validate.
    parts = _read(REPO / "MCP" / "engine" / "core" / "design_parts.py")
    assert re.search(r'"pixel":\s*\[\s*"shader"', parts), "the builder no longer reads `shader`"
    assert re.search(r'SCRIPT_FIELDS = \([^)]*"content"', parts) and re.search(
        r'ROWS_FIELDS = \("content"', parts), "the builder no longer reads a DAT's `content`"
    bridge = _read(BRIDGE)
    for call in ("_PARTS.docked_text(", "_PARTS.dat_script(", "_PARTS.dat_rows("):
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
