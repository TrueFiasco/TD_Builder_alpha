"""The td-network-analysis skill names only real tools, arguments and fields (ticket 22).

The skill was rewritten on 2026-12-19 as a short skill for one job: reading a
.toe/.tox the agent did not build, with the offline tools. A skill that names a
tool, argument or answer field that does not exist sends the agent after
something it cannot find, and nothing else notices. These tests fail when:

  * a tool the skill names is renamed or removed (offline td-builder server or
    live td-builder-live server);
  * an argument the skill passes in call form (``tool(arg=...)``) is not in that
    tool's input schema;
  * any other snake_case name the skill puts in backticks (answer fields such as
    ``foreign_refs`` or ``build_number``) no longer occurs in the server code;
  * the skill's steps, run on a tracked fixture, no longer return the fields the
    skill tells the agent to read;
  * the installer stops installing both skills by default, or Agents/README.md
    goes back to advising the main skill only.

Hermetic: no KB, no TouchDesigner, no toeexpand (the fixture is already
expanded).
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))
sys.path.insert(0, str(REPO / "MCP" / "live_client"))
sys.path.insert(0, str(REPO / "MCP"))
sys.path.insert(0, str(REPO / "scripts"))

import install_skills as I  # noqa: E402
import mcp_server as srv  # noqa: E402
import td_live_client as live  # noqa: E402

SKILL_DIR = REPO / "Agents" / "td-network-analysis"
SKILL = SKILL_DIR / "SKILL.md"
FIXTURE = REPO / "eval" / "agent_eval" / "fixtures" / "knotgen.tox.dir"

OFFLINE = {t.name: t for t in asyncio.run(srv.list_tools())}
LIVE = {t.name: t for t in live.TD_LIVE_TOOLS}
TOOLS = {**OFFLINE, **LIVE}

_SPAN = re.compile(r"`([^`\n]+)`")
_NAME = re.compile(r"^([a-z][a-z0-9]*(?:_[a-z0-9]+)+)")
_CALL = re.compile(r"\b([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\(([^)]*)\)")


def _text() -> str:
    return SKILL.read_text(encoding="utf-8")


def _names() -> set[str]:
    """Every snake_case name a backtick span of the skill starts with."""
    out = set()
    for span in _SPAN.findall(_text()):
        m = _NAME.match(span.strip())
        if m:
            out.add(m.group(1))
    return out


def _server_source() -> str:
    parts = [p.read_text(encoding="utf-8", errors="replace")
             for p in sorted((REPO / "MCP").rglob("*.py"))
             if "td-webserver" not in p.parts]
    return "\n".join(parts)


def test_the_folder_and_the_name_match():
    assert SKILL.is_file()
    assert not (REPO / "Agents" / "td_network_analysis").exists()
    assert I.frontmatter_name(_text()) == SKILL_DIR.name == "td-network-analysis"


def test_every_tool_the_skill_names_exists():
    names = _names()
    tools = {n for n in names if n in TOOLS}
    # The skill is built around these; a rename makes them vanish from `tools`.
    must = {"expand_toe_file", "get_operator_info", "get_parameter_detail",
            "get_td_node_errors", "get_cook_errors", "get_glsl_status", "get_td_info"}
    assert must <= tools, f"named in the skill but not a tool any more: {sorted(must - tools)}"
    # A tool-shaped name that is no tool (an old name after a rename) fails here
    # rather than passing as a "field" in the next test.
    verbs = ("get_", "capture_", "find_", "td_", "expand_", "save_", "create_",
             "delete_", "update_", "exec_", "execute_", "register_", "list_",
             "query_", "hybrid_")
    stale = sorted(n for n in names if n.startswith(verbs) and n not in TOOLS)
    assert stale == [], f"tool-shaped names that are no tool: {stale}"
    # Every call written as tool(...) names a real tool.
    called = {m.group(1) for m in _CALL.finditer(_text())}
    assert called and called <= set(TOOLS), sorted(called - set(TOOLS))


def test_every_argument_the_skill_passes_is_in_the_tools_schema():
    seen = 0
    for m in _CALL.finditer(_text()):
        props = TOOLS[m.group(1)].inputSchema.get("properties", {})
        for arg in re.findall(r"\b([a-z_]+)\s*=", m.group(2)):
            seen += 1
            assert arg in props, f"{m.group(1)} has no argument {arg!r}"
    assert seen >= 4


def test_every_other_name_the_skill_puts_in_backticks_is_in_the_server_code():
    """Answer fields and parameters: a name gone from the server code is a
    field the agent will look for and not find."""
    source = _server_source()
    rest = sorted(n for n in _names() if n not in TOOLS)
    assert rest, "the parser found no field names: did the skill's layout change?"
    missing = [n for n in rest if not re.search(r"\b%s\b" % re.escape(n), source)]
    assert missing == [], f"named in the skill, found nowhere in MCP/: {missing}"


def _call(args: dict) -> dict:
    return json.loads(asyncio.run(srv.call_tool("expand_toe_file", args))[0].text)


def test_step_1_summary_has_the_fields_the_skill_reads():
    out = _call({"toe_path": str(FIXTURE)})
    assert out["ok"] is True
    d = out["data"]
    for key in ("node_count", "connection_count", "by_family", "operators",
                "connections", "foreign_refs", "manifest"):
        assert key in d, key
    op = next(o for o in d["operators"] if o["op_type"] == "POP:glsl")
    assert {"path", "op_type", "params"} <= set(op)
    assert {"name", "value", "mode"} <= set(op["params"][0])
    assert {p["mode"] for o in d["operators"] for p in o["params"]} <= {
        "constant", "expression", "reference", "bind"}
    # The GLSL op names its shader DAT in a *dat parameter (checklist).
    assert any(p["name"] == "computedat" for p in op["params"])
    c = d["connections"][0]
    assert {"from", "to", "source_output", "target_input"} <= set(c)
    assert {"inputs", "outputs", "interface_path", "summary"} <= set(d["manifest"])


def test_step_3_full_mode_has_the_fields_the_skill_reads():
    out = _call({"toe_path": str(FIXTURE), "mode": "full", "component": "/knotgen"})
    assert out["ok"] is True
    d = out["data"]
    flags = d["operators"][0]["flags"]
    assert {"bypass", "lock", "display", "render"} <= set(flags)
    assert "custom_data" in d["operators"][0]
    assert "metadata" in d
    text = d["lossless_data"]["raw_files"]["knotgen/knot_glsl_compute.text"]
    assert "is_binary" in text
    assert "void main()" in text["content"]


def test_step_2_scoped_call_and_error_envelope():
    out = _call({"toe_path": str(FIXTURE), "component": "/knotgen/nothing_here"})
    assert out["ok"] is False
    assert {"message", "hint"} <= set(out["error"])


def test_the_skill_stays_inside_its_budget():
    rules = json.loads((REPO / "scripts" / "skill_lint_rules.json").read_text(encoding="utf-8"))
    budget = rules["size_budget"]["per_skill"]["Agents/td-network-analysis"]
    # Ticket 22: a fraction of the old 16 KB, aimed at 4,000-6,000 characters.
    assert budget["max_chars"] <= 6000
    size = len(_text().replace("\r\n", "\n"))
    assert size <= budget["max_chars"]


def test_the_installer_installs_both_skills_by_default(tmp_path):
    skills, problems = I.discover_skills(REPO)
    assert problems == []
    assert {s.name for s in skills} == {"td-builder-howto", "td-network-analysis"}
    target = tmp_path / "skills"
    target.mkdir()
    assert I.main(["install", "--target", str(target)]) == 0
    assert (target / "td-builder-howto" / "SKILL.md").is_file()
    assert (target / "td-network-analysis" / "SKILL.md").is_file()


def test_agents_readme_says_both_skills_install():
    text = (REPO / "Agents" / "README.md").read_text(encoding="utf-8")
    section = text.split("## Installing the skills", 1)[1]
    assert "td-builder-howto" in section and "td-network-analysis" in section
    assert "--skill td-builder-howto" not in section
    assert "td_network_analysis" not in text
