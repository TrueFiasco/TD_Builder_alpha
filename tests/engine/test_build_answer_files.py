"""Ticket 72: the td_build_project answer says what must travel with the built file.

A .toe and a .tox built with no `standalone` key hold their shader text and are linked to its
files by relative path (ticket 336); `"standalone": true` makes one file. In the owner's head-to-head run (21 December
2026) a linked clock.toe needed a `shaders/` folder beside it and the answer did not say
so -- it carried no `warnings` at all, because only a linked .tox said where its files go.

These drive `_run_build` (what the sync and async tool calls both use) and read the
answer and the output folder. A stand-in packs the file (``can_pack``), so they run without
TouchDesigner too.
"""
import asyncio
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("can_pack")

SHADER = "// T72_MARKER\nout vec4 fragColor;\nvoid main() { fragColor = vec4(1.0); }\n"
DESIGN = {"operators": [
    {"name": "noise1", "type": "noise", "family": "TOP"},
    {"name": "glsl1", "type": "glsl", "family": "TOP", "shader": SHADER}],
    "connections": [{"from": "noise1", "to": "glsl1"}]}


def _build(server, out: Path, mode: str, **extra):
    if not getattr(server, "EXPERT_WORKFLOW_ENABLED", False):
        pytest.skip("EXPERT_WORKFLOW_ENABLED is False")
    design = {**DESIGN, **extra}
    result = asyncio.run(server._run_build(design, None, {}, "clock", str(out), mode))
    assert result.get("status") == "SUCCESS", result
    return result


OPENS_ALONE = (" opens without them too, on the text inside it, and such a DAT then shows the "
               "warning \"File not found for sync\"; a file that is there before it is "
               "opened or loaded is followed, and wins over the text inside, also when it is older "
               "or empty; one that comes later is followed for certain only after the project is "
               "saved and opened again")


def test_standalone_toe_answer_says_self_contained(server, tmp_path):
    r = _build(server, tmp_path, "toe", standalone=True)
    assert r["files_needed"] == ("none: clock.toe is self-contained as far as its plain values "
                                 "say (shader, script and table text embedded, no file "
                                 "linked)"), r
    assert "warnings" not in r, r
    assert Path(r["output_file"]).name == "clock.toe"
    assert not (tmp_path / "shaders").exists()


@pytest.mark.parametrize("given", [{}, {"standalone": False}], ids=["default", "linked"])
def test_linked_toe_answer_lists_the_files(server, tmp_path, given):
    r = _build(server, tmp_path, "toe", **given)
    assert r["files_needed"] == (
        "'shaders/' beside clock.toe, holding the 1 file(s) it links by relative path: "
        "shaders/glsl1_pixel.glsl; clock.toe" + OPENS_ALONE), r
    assert (tmp_path / "shaders" / "glsl1_pixel.glsl").read_text(encoding="utf-8") == SHADER


def test_standalone_rebuild_over_a_linked_build_warns_and_keeps_the_folder(server, tmp_path):
    _build(server, tmp_path, "toe", standalone=False)
    r = _build(server, tmp_path, "toe", standalone=True)
    ws = [w for w in r.get("warnings", []) if "no longer used" in w]
    assert len(ws) == 1, r
    assert ws[0].startswith("'shaders/' in the output folder is no longer used: clock.toe"), ws
    assert (tmp_path / "shaders" / "glsl1_pixel.glsl").is_file()
    assert r["files_needed"].startswith("none: clock.toe is self-contained"), r


@pytest.mark.parametrize("network", [True, False])
def test_tox_answers_carry_it_too(server, tmp_path, network):
    if not getattr(server, "EXPERT_WORKFLOW_ENABLED", False):
        pytest.skip("EXPERT_WORKFLOW_ENABLED is False")
    # network=True: the advanced route; False: the simple td_build_project() route.
    args = (dict(DESIGN), None) if network else (None, dict(DESIGN))
    r = asyncio.run(server._run_build(*args, {}, "clock", str(tmp_path), "tox"))
    assert r.get("status") == "SUCCESS", r
    assert r["files_needed"] == (
        "'shaders/' beside the .toe that loads clock.tox, holding the 1 file(s) it links by "
        "relative path: shaders/clock/glsl1_pixel.glsl (copy that "
        "there from the output folder before you load it); clock.tox" + OPENS_ALONE), r
