"""The build's answer says where it wrote something else than the design asked for,
and where a node sits never breaks a build.

A design with "position": {"x": 0, "y": 0} used to crash the build with the message "0".
Parameter names and menu values are translated on the way into the file; the answer did
not mention it, so a wrong translation could not be noticed.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402

bootstrap.setup()

from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

pytestmark = pytest.mark.requires_kb


def _build(tmp_path, *ops):
    b = ToxBuilder(str(tmp_path), verbose=False)
    b._collapse_tox = lambda name: None     # only the unpacked folder is read
    b.build_tox({"operators": list(ops)}, "p")
    return b


def _tile(tmp_path, name):
    for line in (tmp_path / "p.tox.dir" / "p" / f"{name}.n").read_text(encoding="utf-8").splitlines():
        if line.startswith("tile "):
            return [float(v) for v in line.split()[1:3]]


@pytest.mark.parametrize("position, tile", [
    ([300, -150], [300, -150]), ({"x": 300, "y": -150}, [300, -150]),
    ({"tile": [300, -150, 130, 90], "viewport": None}, [300, -150]),
    (["300", "-150"], [300, -150]),
    ({"tile": None, "viewport": [0, 0, 1]}, [0, 0]), (None, [0, 0])])
def test_every_usual_form_of_a_position_is_read(tmp_path, position, tile):
    b = _build(tmp_path, {"name": "n1", "type": "noise", "family": "TOP", "position": position})
    assert _tile(tmp_path, "n1") == tile and b.build_warnings == []


@pytest.mark.parametrize("position", ["left", {"left": 3}, [1], ["a", "b"], 7, {"x": 1},
                                      [float("nan"), 0]])
def test_an_unreadable_position_takes_the_default_and_says_so(tmp_path, position):
    b = _build(tmp_path, {"name": "n1", "type": "noise", "family": "TOP", "position": position})
    assert _tile(tmp_path, "n1") == [0, 0]
    assert len(b.build_warnings) == 1 and "'n1'" in b.build_warnings[0]


def test_a_container_position_is_read_the_same_way(tmp_path):
    _build(tmp_path, {"name": "c1", "type": "container", "family": "COMP",
                      "position": {"x": 50, "y": 60},
                      "operators": [{"name": "n1", "type": "noise", "family": "TOP"}]})
    assert _tile(tmp_path, "c1") == [50, 60]


def test_a_changed_name_or_value_is_listed(tmp_path):
    """A value is written as another word only where the menu rule repairs it, and the line
    says why (tickets 106 and 107; the word table that wrote "mult" is gone, and "times",
    which this test gave before, is no word of the menu and is refused)."""
    b = _build(tmp_path, {"name": "c1", "type": "composite", "family": "TOP",
                          "parameters": {"Operation": "Hard Light", "resmult": True}})
    assert b.adjusted() == [
        "c1: Operation value 'Hard Light' written as 'hardlight' (the label of that word)",
        "c1: Operation written as operand"]
    assert "operand 0 hardlight\n" in (tmp_path / "p.tox.dir" / "p" / "c1.parm").read_text(
        encoding="utf-8")


def test_a_design_written_as_asked_lists_nothing(tmp_path):
    b = _build(tmp_path, {"name": "n1", "type": "noise", "family": "TOP",
                          "parameters": {"type": "sparse", "period": 2.5, "mono": True, "t": [1, 2, 3],
                                         "amp": {"expr": "absTime.seconds"}}})
    assert b.adjusted() == []


def test_a_long_list_is_cut_with_a_count():
    b = ToxBuilder(".", verbose=False)
    b._adjusted = {f"n{i}: a written as b": True for i in range(25)}
    assert len(b.adjusted()) == 21 and b.adjusted()[-1] == "... and 5 more"


def test_the_answer_carries_it(can_pack, tmp_path):
    import mcp_server as srv
    design = {"operators": [{"name": "c1", "type": "composite", "family": "TOP",
                             "parameters": {"operand": "Hard Light"}}]}
    for mode in ("tox", "toe"):
        out = asyncio.run(srv._run_build(None, design, None, f"r_{mode}", str(tmp_path), mode))
        assert out["status"] == "SUCCESS", out
        assert out["adjusted"] == ["c1: operand value 'Hard Light' written as 'hardlight' "
                                   "(the label of that word)"], mode
