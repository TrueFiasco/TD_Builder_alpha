"""The skill names the experts, and the list stays true (TDMCP comparison ticket 20).

The skill ``Agents/td-builder-howto/SKILL.md`` has a short table under
"## Expert prompts": each expert ``get_expert_prompt`` can return, what it is
for and when to fetch it. Four places name the experts, and they must agree:

  * the expert folders, ``Agents/experts/<name>/`` (a folder with a config.yaml);
  * the tool's own schema, ``get_expert_prompt``'s ``expert_name`` enum;
  * the tool's description ("Available experts: ...") and the server's
    ``AVAILABLE_EXPERTS`` roster;
  * the table in the skill.

Quarantined experts live outside ``Agents/experts`` (quarantine/README.md), so
they are in none of these lists and must not be in the table.

Hermetic: reads files and the tool schema. No KB, no TouchDesigner.
"""
from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SKILL = REPO / "Agents" / "td-builder-howto" / "SKILL.md"
EXPERTS = REPO / "Agents" / "experts"
HEADING = "## Expert prompts"

sys.path.insert(0, str(REPO / "MCP" / "server_core"))
srv = pytest.importorskip("mcp_server", reason="the offline server's imports are missing")


def table_rows(text: str) -> list[list[str]]:
    """The rows of the first table under HEADING, each a list of cell texts."""
    lines = text.replace("\r\n", "\n").split("\n")
    try:
        start = lines.index(HEADING)
    except ValueError:
        return []
    rows: list[list[str]] = []
    in_table = False
    for line in lines[start + 1:]:
        if line.startswith("## "):
            break
        if line.startswith("|"):
            in_table = True
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
        elif in_table:
            break
    return rows[2:]  # header and the |---| line


def table_experts(text: str) -> list[str]:
    names = []
    for row in table_rows(text):
        m = re.fullmatch(r"`([a-z0-9_]+)`", row[0])
        assert m, f"first cell of an experts row is not one `name`: {row[0]!r}"
        names.append(m.group(1))
    return names


def _tool():
    return {t.name: t for t in asyncio.run(srv.list_tools())}["get_expert_prompt"]


def folder_experts() -> set[str]:
    return {p.parent.name for p in EXPERTS.glob("*/config.yaml")}


def schema_experts() -> set[str]:
    return set(_tool().inputSchema["properties"]["expert_name"]["enum"])


def description_experts() -> set[str]:
    m = re.search(r"Available experts:\s*(.+?)\.?$", _tool().description)
    assert m, "get_expert_prompt's description no longer lists 'Available experts:'"
    return set(re.findall(r"([a-z0-9_]+) \(", m.group(1)))


def test_the_skill_has_an_experts_table():
    rows = table_rows(SKILL.read_text(encoding="utf-8"))
    assert rows, f"no table under {HEADING!r} in {SKILL.relative_to(REPO)}"
    for row in rows:
        assert len(row) == 3 and all(row), f"each row needs expert, purpose, when: {row}"


def test_no_expert_is_listed_twice():
    names = table_experts(SKILL.read_text(encoding="utf-8"))
    assert len(names) == len(set(names)), names


def test_folders_tool_and_table_agree():
    table = set(table_experts(SKILL.read_text(encoding="utf-8")))
    folders = folder_experts()
    lists = {
        "expert folders (Agents/experts/*/config.yaml)": folders,
        "get_expert_prompt expert_name enum": schema_experts(),
        "get_expert_prompt description": description_experts(),
        "mcp_server.AVAILABLE_EXPERTS": set(srv.AVAILABLE_EXPERTS),
        f"the table under {HEADING!r} in the skill": table,
    }
    wrong = {k: sorted(v ^ folders) for k, v in lists.items() if v != folders}
    assert not wrong, f"these disagree with the expert folders {sorted(folders)}: {wrong}"


def test_quarantined_experts_are_not_listed():
    quarantined = {p.name for p in (REPO / "quarantine").rglob("*")
                   if p.is_dir() and (p / "config.yaml").is_file()} - folder_experts()
    table = set(table_experts(SKILL.read_text(encoding="utf-8")))
    assert not (table & quarantined), sorted(table & quarantined)


# --- the check itself --------------------------------------------------------

SAMPLE = f"""# Skill

{HEADING}

Some words.

| Expert | Purpose | Fetch it |
|---|---|---|
| `alpha` | Does a | Before a |
| `beta` | Does b | Before b |

## Next
| `gamma` | not the table | - |
"""


def test_the_reader_takes_only_the_experts_table():
    assert table_experts(SAMPLE) == ["alpha", "beta"]


def test_a_missing_or_extra_row_is_seen():
    assert set(table_experts(SAMPLE.replace("| `beta` | Does b | Before b |\n", ""))) == {"alpha"}
    extra = SAMPLE.replace("| `beta`", "| `zeta` | z | z |\n| `beta`")
    assert set(table_experts(extra)) == {"alpha", "beta", "zeta"}
