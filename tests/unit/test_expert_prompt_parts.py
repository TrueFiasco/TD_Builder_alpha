"""get_expert_prompt answers fit the answer budget; big prompts come in parts.

Every expert/phase prompt (phase .md + the curated expertise appended to it)
measured 41-77 KB (14-98 KB since ticket 130); one at 59 KB was spilled to a file by the client in a long
real-world build and never read. Each answer must now be under 24 KB, say how
to get the next part, and the parts together must be the whole prompt — the
curated expertise still reaches the expert (Round-4 #3), just in pieces.

Hermetic: get_expert_prompt needs no KB; called through the real call_tool.
"""
from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

import mcp_server as srv  # noqa: E402

BUDGET = 24 * 1024
_HEADER = re.compile(r"^\[get_expert_prompt (\S+)/(\S+): part (\d+) of (\d+)\b.*\]$")


def _call(args):
    return asyncio.run(srv.call_tool("get_expert_prompt", args))[0].text


def _cases():
    for d in sorted(p for p in srv.EXPERTS_DIR.iterdir() if p.is_dir()):
        for f in sorted(d.glob("*.md")):
            yield d.name, f.stem


@pytest.mark.parametrize("expert,phase", list(_cases()))
def test_every_part_fits_and_parts_rebuild_the_prompt(expert, phase):
    whole = srv.load_expert_prompt(expert, phase)
    first = _call({"expert_name": expert, "phase": phase})
    assert len(first.encode("utf-8")) < BUDGET
    if len(whole.encode("utf-8")) < BUDGET:
        assert first == whole  # small prompts are unchanged
        return
    m = _HEADER.match(first.split("\n", 1)[0])
    assert m, first[:300]
    n = int(m.group(4))
    assert n >= 2
    assert f"part=2" in first.split("\n", 1)[0]
    bodies = []
    for k in range(1, n + 1):
        text = first if k == 1 else _call({"expert_name": expert, "phase": phase, "part": k})
        assert len(text.encode("utf-8")) < BUDGET, (k, len(text))
        head, rest = text.split("\n", 1)
        assert _HEADER.match(head).group(3) == str(k)
        assert _HEADER.match(head).group(4) == str(n), (k, head)  # every header says how many
        bodies.append(rest)
    assert "".join(bodies) == whole


def test_part_one_lists_where_each_expertise_file_starts():
    first = _call({"expert_name": "td_designer", "phase": "build"})
    head = first.split("\n", 1)[0]
    # td_designer's config declares expertise YAMLs; the header names them.
    assert ".yaml" in head


def _parts(expert, phase="build"):
    first = _call({"expert_name": expert, "phase": phase})
    head = _HEADER.match(first.split("\n", 1)[0])
    if head is None:  # under the answer budget: one answer, no header
        return [first]
    n = int(head.group(4))
    return [first.split("\n", 1)[1]] + [
        _call({"expert_name": expert, "phase": phase, "part": k}).split("\n", 1)[1]
        for k in range(2, n + 1)]


GLSL_EXPERTISE = REPO / "Agents" / "expertise"


def test_the_glsl_expert_receives_both_glsl_files_whole():
    """Ticket 118: td_glsl.yaml was cut at 16,000 of its 29,088 characters; it is now
    two files, and every line of both reaches the expert across the parts."""
    joined = "".join(_parts("td_glsl_expert"))
    for name in ("td_glsl.yaml", "td_glsl_templates.yaml"):
        text = (GLSL_EXPERTISE / name).read_text(encoding="utf-8")
        assert f"### {name} - " in joined and text in joined, name


def test_the_glsl_expert_gets_its_templates_last():
    """The prompt is build.md, then the expertise files in config order, cut into parts.
    The GLSL rules and the known problems come before the templates and arrive whole
    before the last part, so a model that stops before it still has them (whether models
    read a last part is unmeasured: ticket 118). If this fails, the parts before the
    last no longer hold them: shorten build.md or the expertise, or move the templates."""
    parts = _parts("td_glsl_expert")
    joined = "".join(parts)
    order = ["td_glsl.yaml", "td_problems.yaml", "td_parameters.yaml", "td_glsl_templates.yaml"]
    assert [joined.find(f"### {n} - ") for n in order] == sorted(
        joined.find(f"### {n} - ") for n in order), "the templates are not last"
    assert len(parts) >= 2
    before = "".join(parts[:-1])
    for name in ("td_glsl.yaml", "td_problems.yaml"):
        assert (GLSL_EXPERTISE / name).read_text(encoding="utf-8") in before, (
            f"{name} no longer arrives whole before the last part")


def _listed(expert):
    yaml = pytest.importorskip("yaml")
    cfg = yaml.safe_load((srv.EXPERTS_DIR / expert / "config.yaml").read_text(encoding="utf-8"))
    return [REPO / item["path"] for item in cfg.get("expertise_inputs") or []]


@pytest.mark.parametrize("expert", sorted(srv.AVAILABLE_EXPERTS))
def test_every_listed_expertise_file_arrives_whole_across_the_parts(expert):
    """Ticket 130: no file is cut at 16,000 characters and none is left out by the
    loader's total limit. The hermetic twin of tests/engine/test_expert_expertise.py."""
    joined = "".join(_parts(expert))
    lost = [p.name for p in _listed(expert)
            if f"### {p.name} - " not in joined or p.read_text(encoding="utf-8") not in joined]
    assert lost == [], f"{expert} does not receive these whole: {lost}"


# The parts of every expert's prompt, per phase, as ticket 130 left them. A change here
# is a change in what an agent must fetch: make it on purpose, in the same diff as the
# file that causes it.
PARTS = {
    "critic": {"plan": 3, "build": 3, "self_improve": 3},
    "network_builder": {"plan": 4, "build": 4, "self_improve": 3},
    "td_designer": {"plan": 4, "build": 5, "self_improve": 3},
    "td_glsl_expert": {"plan": 2, "build": 3, "self_improve": 2},
    "td_python_expert": {"plan": 2, "build": 2, "self_improve": 2},
    "ui_expert": {"plan": 1, "build": 1, "self_improve": 1},
}


def test_the_part_counts_are_the_recorded_ones():
    if srv.ANSWER_MAX_BYTES != BUDGET:
        pytest.skip("TD_ANSWER_MAX_BYTES changes the part size")
    assert set(PARTS) == set(srv.AVAILABLE_EXPERTS)
    got = {e: {ph: len(_parts(e, ph)) for ph in srv.EXPERT_PHASES} for e in PARTS}
    assert got == PARTS


def _block_sizes(expert):
    """(file, characters it takes in the expertise block), as the loader builds it."""
    yaml = pytest.importorskip("yaml")
    cfg = yaml.safe_load((srv.EXPERTS_DIR / expert / "config.yaml").read_text(encoding="utf-8"))
    out = []
    for item in cfg.get("expertise_inputs") or []:
        text = (REPO / item["path"]).read_text(encoding="utf-8")
        out.append((Path(item["path"]).name, len(text),
                    len(f"### {Path(item['path']).name} - {item.get('purpose', '')}\n{text}")))
    return out


@pytest.mark.parametrize("expert", sorted(srv.AVAILABLE_EXPERTS))
def test_the_listed_files_fit_the_loaders_limits(expert):
    """Nothing is cut and nothing is "omitted to fit context": every listed file is under
    the per-file limit, and together they are under the total (ticket 130)."""
    sizes = _block_sizes(expert)
    long = [f"{name} ({chars})" for name, chars, _ in sizes if chars > srv.EXPERTISE_FILE_CAP]
    assert long == [], f"split these by section: {long}"
    total = sum(block for *_, block in sizes)
    assert total <= srv.EXPERTISE_TOTAL_CAP, (
        f"{expert}'s files take {total} characters; the loader sends "
        f"{srv.EXPERTISE_TOTAL_CAP} and leaves the rest out")
    for phase in srv.EXPERT_PHASES:
        text = srv.load_expert_prompt(expert, phase)
        assert "further expertise omitted" not in text and "[truncated to" not in text


def test_part_out_of_range_is_an_error_naming_the_count():
    text = _call({"expert_name": "td_designer", "phase": "build", "part": 99})
    assert text.startswith("ERROR") and "part" in text and "of" in text
