"""Every guidance file under Agents/ can reach an agent (TDMCP comparison tickets 24 and 25).

Two kinds of file sat there that no agent could ever receive:

  * expertise YAMLs that no expert's config.yaml lists under `expertise_inputs`
    (get_expert_prompt sends an expert only the files its config lists). Eight
    were read by nothing at all and were quarantined on 2026-12-18;
  * phase files in an expert folder whose name is not a phase get_expert_prompt
    offers (`question.md` and `three_step.md` in two experts, quarantined the
    same day).

Both are in quarantine/README.md (guidance_2026_12). These tests fail when a
file of either kind appears again, so it is either wired in or not added.

Hermetic: reads the expert configs and the tool's own schema. No KB.
"""
from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="pyyaml is in requirements-light")

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

import mcp_server as srv  # noqa: E402

EXPERTISE = REPO / "Agents" / "expertise"

# Expertise files that no expert lists but that code reads, with the files
# that read them. Every other expertise file must be listed by an expert.
READ_BY_CODE = {
    "palette_semantic_catalog.yaml": [
        "kb_build/ingest_palette.py",
        "kb_build/harvest_palette_components.py",
    ],
}


def _offered():
    """The expert names and phases get_expert_prompt's schema offers."""
    tools = {t.name: t for t in asyncio.run(srv.list_tools())}
    props = tools["get_expert_prompt"].inputSchema["properties"]
    return set(props["expert_name"]["enum"]), list(props["phase"]["enum"])


def _listed_by():
    """{expertise file name: [experts whose config.yaml lists it]}"""
    listed: dict[str, list[str]] = {}
    for cfg in sorted(srv.EXPERTS_DIR.glob("*/config.yaml")):
        data = yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
        for item in data.get("expertise_inputs") or []:
            listed.setdefault(Path(item["path"]).name, []).append(cfg.parent.name)
    return listed


def test_every_expertise_file_reaches_an_expert_or_named_code():
    listed = _listed_by()
    unused = [p.name for p in sorted(EXPERTISE.glob("*.yaml"))
              if p.name not in listed and p.name not in READ_BY_CODE]
    assert unused == [], (
        "no expert's config.yaml lists these, so no agent receives them: "
        f"{unused}. List each under an expert's `expertise_inputs`, or name "
        "the code that reads it in READ_BY_CODE, or quarantine it "
        "(quarantine/README.md).")


def test_the_code_named_as_a_reader_really_reads_the_file():
    listed = _listed_by()
    for name, readers in READ_BY_CODE.items():
        assert (EXPERTISE / name).exists(), f"{name} is gone: drop it from READ_BY_CODE"
        assert name not in listed, f"{name} is listed by {listed[name]}: drop it from READ_BY_CODE"
        for rel in readers:
            assert name in (REPO / rel).read_text(encoding="utf-8"), (
                f"{rel} no longer names {name}")


def test_every_listed_expertise_file_exists():
    missing = [f"{expert}: {name}" for name, experts in _listed_by().items()
               for expert in experts if not (EXPERTISE / name).exists()]
    assert missing == []


def test_the_schema_offers_the_roster_and_the_phase_list():
    experts, phases = _offered()
    assert experts == set(srv.AVAILABLE_EXPERTS)
    assert phases == list(srv.EXPERT_PHASES)


def test_every_phase_file_can_be_fetched():
    """Ticket 24: a phase file the tool cannot return is guidance no agent gets."""
    experts, phases = _offered()
    stray = []
    for folder in sorted(p for p in srv.EXPERTS_DIR.iterdir() if p.is_dir()):
        for f in sorted(folder.glob("*.md")):
            if folder.name not in experts or f.stem not in phases:
                stray.append(f"{folder.name}/{f.name}")
    assert stray == [], (
        f"get_expert_prompt offers the experts {sorted(experts)} and the phases "
        f"{phases}, so it can never return {stray}. Add the phase to "
        "EXPERT_PHASES in mcp_server.py, or rename or quarantine the file.")


def test_every_offered_phase_exists_for_every_expert():
    experts, phases = _offered()
    missing = [f"{e}/{p}.md" for e in sorted(experts) for p in phases
               if not (srv.EXPERTS_DIR / e / f"{p}.md").exists()]
    assert missing == [], f"the tool offers phases these experts do not have: {missing}"


@pytest.mark.parametrize("phase", ["question", "three_step", "../td_designer/build"])
def test_the_tool_refuses_a_phase_it_does_not_offer(phase):
    text = asyncio.run(srv.call_tool(
        "get_expert_prompt", {"expert_name": "network_builder", "phase": phase}))[0].text
    assert text.startswith("ERROR"), text[:200]
    for offered in srv.EXPERT_PHASES:
        assert offered in text, text[:200]


def test_no_expert_prompt_or_skill_names_the_operator_index():
    """Ticket 62 (code review finding 6): the "Operator Index" lived in
    td_operators_v2.yaml, quarantined on 2026-12-18; no agent can receive it. An
    expert prompt, an expertise file an expert receives, or a skill that still
    points at it sends the agent looking for something it does not have."""
    agents = REPO / "Agents"
    files = [p for p in agents.rglob("*")
             if p.is_file() and p.suffix in (".md", ".yaml", ".yml")
             and (p.relative_to(agents).parts[0] in ("experts", "expertise")
                  or (p.parent / "SKILL.md").exists()
                  or any((q / "SKILL.md").exists() for q in p.parents if agents in q.parents))]
    assert any(p.name == "SKILL.md" for p in files) and any(p.name == "build.md" for p in files)
    named = [f"{p.relative_to(REPO)}:{i}"
             for p in files
             for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
             if "operator index" in line.lower() or "td_operators_v2" in line]
    assert named == [], "guidance names the quarantined operator index: " + ", ".join(named)


def test_the_agents_readme_counts_the_files_a_prompt_gets():
    """Agents/README.md says how many expertise files reach a prompt ("N of the M"). The
    count went stale after two splits (review finding 53); this holds it to the configs."""
    text = (REPO / "Agents" / "README.md").read_text(encoding="utf-8")
    m = re.search(r"under `expertise_inputs` to its prompt: (\d+) of the (\d+)\b", text)
    assert m, "the README's sentence changed: change this test with it"
    files = sorted(p.name for p in EXPERTISE.glob("*.yaml"))
    listed = [f for f in files if f in _listed_by()]
    said = (int(m.group(1)), int(m.group(2)))
    assert said == (len(listed), len(files)), (
        f"Agents/README.md says {said[0]} of the {said[1]}; the configs list "
        f"{len(listed)} of the {len(files)}")
