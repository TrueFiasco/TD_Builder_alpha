"""Ticket 78: the builds of the skills A/B rounds that left a part out and answered SUCCESS.

The second A/B round (ticket 31, 23 December 2026) ran 48 model trials. 11 of its 12
failed trials, in every arm, and one of round 1's, had one cause: the design named the
right part, ``td_build_project`` left it out and answered SUCCESS, and ``td_validate``
answered valid.

  a component described twice
      ``geo1`` is listed among the operators as a Geometry COMP with its instancing
      parameters, and again among the ``containers`` (no type) for what goes inside it.
      The ``.tox`` build wrote a plain Container over the Geometry COMP.
  shader text beside a link parameter
      A GLSL operator carries its shader inline and also sets ``pixeldat`` /
      ``computedat`` to a DAT the design does not define. No DAT was made and the text
      was thrown away.
  table rows beside ``network_design`` (found while reading the tool's route)
      ``table_data`` passed as its own argument beside ``network_design`` never reached
      the builder: the Table DAT was built empty.

``tests/fixtures/ab_rounds_lost_parts.json`` holds the twelve tool calls as the models
sent them. Each goes through the build tool's own route (``_run_build``) and is then
scored by its scenario's own artifact check (``eval/agent_eval/scenarios``,
``eval/agent_eval/score.py``). No model runs; the collapse step, which needs
TouchDesigner's file tool, is replaced by a placeholder file.
"""
import asyncio
import copy
import json
import struct
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_EVAL = _REPO_ROOT / "eval" / "agent_eval"
if str(_EVAL) not in sys.path:
    sys.path.insert(0, str(_EVAL))

BUILDS = json.loads((_REPO_ROOT / "tests" / "fixtures" / "ab_rounds_lost_parts.json")
                    .read_text(encoding="utf-8"))["builds"]


def test_the_fixture_holds_the_twelve_failed_builds():
    assert len(BUILDS) == 12
    assert sum(b["round"] == 2 for b in BUILDS) == 11
    assert {b["scenario"] for b in BUILDS} == {"s04_instancing", "s06_glsl_top", "s07_glsl_pop"}
    assert sum(b["lost"].startswith("component described twice") for b in BUILDS) == 8
    assert sum(b["lost"].startswith("shader text beside a link") for b in BUILDS) == 4
    # the stored answer of every one of them was SUCCESS
    assert {b["tool_answer"] for b in BUILDS} == {"SUCCESS"}


@pytest.fixture
def no_collapse(monkeypatch):
    """The builders stop before TouchDesigner's toecollapse and leave a placeholder file
    beside the expanded working folder, which is what the scorer reads."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def placeholder(ext):
        def collapse(self, name):
            path = self.output_dir / f"{name}.{ext}"
            path.write_bytes(b"placeholder for a collapsed file " * 4)
            return path
        return collapse
    monkeypatch.setattr(ToxBuilder, "_collapse_tox", placeholder("tox"))
    monkeypatch.setattr(ToeBuilderBridge, "_collapse", placeholder("toe"))


def _run(server, out: Path, build: dict, mode=None) -> dict:
    args = copy.deepcopy(build["arguments"])
    return asyncio.run(server._run_build(
        args.get("network_design"), args.get("design", {}), args.get("table_data", {}),
        args["project_name"], str(out), mode or args["mode"]))


def _scenario_failures(build: dict, work: Path) -> list:
    import score
    spec = json.loads((_EVAL / "scenarios" / f"{build['scenario']}.json")
                      .read_text(encoding="utf-8"))["expect"]["artifact"]
    res = score.ScoreResult(scenario_id=build["scenario"], lane="replay", verdict="PASS")
    score._score_artifact(spec, None, work, res)
    return res.failures


@pytest.mark.parametrize("build", BUILDS, ids=[b["id"] for b in BUILDS])
def test_a_stored_build_passes_its_scenario_s_check(server, no_collapse, tmp_path, build):
    """The design as the model wrote it, unchanged: the built file holds what the
    scenario asks for."""
    answer = _run(server, tmp_path, build)
    assert answer["status"] == "SUCCESS", answer
    assert _scenario_failures(build, tmp_path) == []


def _table_rows(path: Path) -> list:
    raw = path.read_bytes()
    assert raw[:3] == b"1\n*", raw[:8]
    _, rows, cols, _ = struct.unpack("<4I", raw[6:22])
    pos, out = 22, []
    for _r in range(rows):
        row = []
        for _c in range(cols):
            length = raw[pos + 4]
            row.append(raw[pos + 5:pos + 5 + length].decode("utf-8"))
            pos += 5 + length + 3
        out.append(row)
    return out


_WITH_ROWS = [b for b in BUILDS if b["arguments"].get("table_data")]


@pytest.mark.parametrize("mode", ["tox", "toe"])
@pytest.mark.parametrize("build", _WITH_ROWS, ids=[b["id"] for b in _WITH_ROWS])
def test_the_rows_passed_as_table_data_are_in_the_table(server, no_collapse, tmp_path,
                                                        build, mode):
    """``table_data`` is its own argument of the tool. Beside ``design`` it was folded
    in; beside ``network_design`` it was dropped and the Table DAT was built empty."""
    answer = _run(server, tmp_path, build, mode)
    assert answer["status"] == "SUCCESS", answer
    work = tmp_path / f"{build['arguments']['project_name']}.{mode}.dir"
    for name, rows in build["arguments"]["table_data"].items():
        tables = list(work.rglob(f"{name}.table"))
        assert len(tables) == 1, (name, [p.name for p in work.rglob("*") if name in p.name])
        assert _table_rows(tables[0]) == [[str(c) for c in row] for row in rows]


def test_both_kinds_of_route_are_among_the_stored_builds():
    """Two of the eight builds with rows passed ``network_design``, the route that
    dropped them."""
    assert sum("network_design" in b["arguments"] for b in _WITH_ROWS) == 2
    assert len(_WITH_ROWS) == 8
