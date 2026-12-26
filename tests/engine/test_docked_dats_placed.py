"""Ticket 337: where a build puts the docked DATs of an operator.

The ten operators with two or more of them, read in TouchDesigner 2025.33550
(``tests/docked_readings.py``). The rules these tests hold, all of ``core/node_layout.py``:
  * the DAT of the shader that runs stands straight under its operator, the hidden DATs last,
    in the order TouchDesigner's own ``create()`` gives them;
  * the place of a DAT that is not there is not left empty;
  * no docked DAT lies on its operator, on another one or, in a design without positions, on
    the next operator; where the design's own positions make one, the advisory says how far
    apart the two have to stand, and nothing is moved.
The live side is held to the same rule by ``tests/unit/test_docked_dats_one_rule.py``.
"""
import re

import pytest
from design_tools import BOTH, run
from docked_readings import TEN

from core import node_layout as layout

pytestmark = pytest.mark.usefixtures("no_packing")
EACH = pytest.mark.parametrize("token", list(TEN))
STEP = layout.DOCK_STEP


@pytest.fixture(scope="module")
def specs():
    return layout.load_docked_specs()


def _op(token, name, **kw):
    """With every helper DAT it has: a build leaves out those of stages nobody uses."""
    family, kind = token.split(":")
    return {"name": name, "type": kind, "family": family, "keep_helpers": True, **kw}


def _tiles(top) -> dict:
    return {p.stem: layout.tile_from_node_file(p.read_text(encoding="utf-8"))
            for p in top.glob("*.n")}


def _row(tiles, host="h1") -> list:
    """The suffixes of the DATs docked to ``host`` by their place; each stands in one of the
    places from the first on."""
    x, y = tiles[host][:2]
    docked = sorted((t[0], name) for name, t in tiles.items() if t[4] == host)
    assert [at for at, _ in docked] == [x + STEP * i for i in range(len(docked))], tiles
    assert {tiles[name][1] for _, name in docked} <= {y - layout.DOCK_DROP}
    return [name[len(host):] for _, name in docked]


# ---------------------------------------------------------------------------
# The rule
# ---------------------------------------------------------------------------
def test_the_ten_are_all_there_are(specs):
    assert {token for token, helpers in specs.items() if len(helpers) > 1} == set(TEN)
    for token, was in TEN.items():
        assert {s["suffix"]: "showDocked off" not in s["flags"] for s in specs[token]} == \
            {suffix: shown for suffix, _t, shown, _l in was.docked}


@EACH
def test_the_row_is_the_one_touchdesigner_makes(token):
    """The reading's ``create()`` column: two DATs stand to the left of the operator there,
    and take a place in the row here; the others keep the order they have there."""
    was = TEN[token]
    theirs = was.touchdesigner or {s: i for i, s in enumerate(was.row)}
    right = [s for s in was.row if theirs[s] >= 0]
    assert right == sorted(right, key=theirs.get)
    assert [s for s, i in theirs.items() if i < 0] == \
        {"POP:glslcopy": ["_info"], "COMP:engine": ["_callbacks"]}.get(token, [])


@EACH
def test_the_order_of_the_list_does_not_count(token, specs):
    turned = {**specs, token: list(reversed(specs[token]))}
    for table in (specs, turned):
        got = layout.docked_children(_op(token, "h1"), "h1", token, table)
        assert tuple(name[2:] for _slot, name in got) == TEN[token].row


def test_a_dat_is_its_own_height_and_the_gap_below(specs):
    """``y`` is a tile's lower edge. The DATs of a component made in TouchDesigner are
    160 x 130 and stand 160 below it, 190 apart."""
    assert layout.docked_places([10, 20], [(160, 130)] * 2) == [[10, -140], [200, -140]]
    assert [layout.docked_position([10, 20], i) for i in range(2)] == [[10, -100], [170, -100]]
    assert (layout.DOCK_DROP, layout.DOCK_STEP) == (120, 160)


def test_the_place_of_a_dat_that_is_not_there_is_not_kept():
    """``dock_row`` counts the DATs present, whichever is missing: without its hidden
    compute DAT, without its pixel DAT, and with a DAT of the design's own by that name."""
    assert layout.dock_row([(1, "h_pixel"), (2, "h_info"), (0, "h_compute")]) == \
        {1: 0, 2: 1, 0: 2}
    assert layout.dock_row([(1, "h_pixel"), (2, "h_info")]) == {1: 0, 2: 1}
    assert layout.dock_row([(2, "h_info"), (0, "h_compute")]) == {2: 0, 0: 1}
    row = layout.dock_row([(1, "h_pixel"), (2, "h_info"), (0, "h_compute")], {"h", "h_pixel"})
    assert (row[2], row[0]) == (0, 1)


# ---------------------------------------------------------------------------
# What a build writes
# ---------------------------------------------------------------------------
@pytest.mark.requires_kb
@BOTH
def test_every_row_as_built(tmp_path, tox):
    """All ten in one design, each at a place of its own."""
    design = {"operators": [_op(token, f"h{i}", position=[0, -400 * i])
                            for i, token in enumerate(TEN)]}
    top, b = run(tmp_path, design, tox)
    tiles = _tiles(top)
    for i, token in enumerate(TEN):
        assert tuple(_row(tiles, f"h{i}")) == TEN[token].row, token
    assert layout.overlap_groups(tiles) == [] and b.build_warnings == []
    assert layout.design_layout(design, as_tox=tox) == b._placed


@pytest.mark.requires_kb
@BOTH
def test_a_missing_dat_leaves_no_gap_in_a_built_file(tmp_path, tox):
    """The three ways a DAT is not there: its link is written empty, its link names a DAT of
    the design's own, or the design has a DAT of its name. The first of the row, or the last."""
    design = {"operators": [
        _op("TOP:glsl", "a", position=[0, 0], parameters={"computedat": {"value": ""}}),
        _op("TOP:glsl", "b", position=[1000, 0], parameters={"pixeldat": "mine"}),
        _op("TOP:glsl", "c", position=[2000, 0]),
        _op("MAT:glsl", "d", position=[3000, 0], parameters={"vdat": "mine"}),
        _op("POP:glsl", "e", position=[4000, 0], parameters={"computedat": "mine"}),
        _op("DAT:text", "mine", position=[0, 900], text="void main(){}\n"),
        _op("DAT:text", "c_pixel", position=[2000, 900], text="void main(){}\n")]}
    top, b = run(tmp_path, design, tox)
    tiles = _tiles(top)
    assert _row(tiles, "a") == ["_pixel", "_info"]
    assert _row(tiles, "b") == ["_info", "_compute"]
    assert _row(tiles, "c") == ["_info", "_compute"]
    assert _row(tiles, "d") == ["_pixel", "_info"]
    assert _row(tiles, "e") == ["_info"]
    assert tiles["c_pixel"][:2] == (2000, 900)
    assert layout.design_layout(design, as_tox=tox) == b._placed


COMPUTE = "layout (local_size_x = 8, local_size_y = 8) in;\nvoid main(){}\n"


@pytest.mark.requires_kb
@pytest.mark.parametrize("given", [
    {"parameters": {"mode": "compute"}}, {"parameters": {"mode": "Compute Shader"}},
    {"parameters": {"mode": {"value": "compute"}}}, {"compute_shader": COMPUTE}],
    ids=["token", "label", "object", "only a compute shader"])
def test_the_shader_that_runs_stands_under_its_operator(tmp_path, given):
    """In Mode Compute the compute DAT is the one to edit, hidden as TouchDesigner has it."""
    design = {"operators": [_op("TOP:glsl", "h1", **given)]}
    top, b = run(tmp_path, design, False)
    assert _row(_tiles(top)) == ["_compute", "_pixel", "_info"]
    assert layout.design_layout(design) == b._placed


@pytest.mark.requires_kb
def test_without_its_pixel_dat_the_compute_dat_is_followed_by_the_info_dat(tmp_path):
    top, _b = run(tmp_path, {"operators": [_op(
        "TOP:glsl", "h1", parameters={"mode": "compute", "pixeldat": {"value": ""}})]}, True)
    assert _row(_tiles(top)) == ["_compute", "_info"]


@pytest.mark.parametrize("mode", ["vertexpixel", {"expr": "me.digits"}, {"value": ""}],
                         ids=["pixel", "expression", "empty"])
def test_any_other_mode_starts_with_the_pixel_dat(specs, mode):
    op = _op("TOP:glsl", "h1", parameters={"mode": mode})
    got = layout.docked_children(op, "h1", "TOP:glsl", specs)
    assert [name for _slot, name in got] == ["h1_pixel", "h1_info", "h1_compute"]


def test_the_built_in_table_gives_the_same_row():
    """Without the KB the builder knows the GLSL TOP alone."""
    got = layout.docked_children(_op("TOP:glsl", "h1"), "h1", "TOP:glsl",
                                 layout.BUILT_IN_DOCKED_DATS)
    assert tuple(name[2:] for _slot, name in got) == TEN["TOP:glsl"].row
    assert layout.docked_children(_op("POP:glslcreate", "h1"), "h1", "POP:glslcreate", {}) == \
        [(layout.INFO_FALLBACK_SLOT, "h1_info")]
    assert layout.INFO_FALLBACK_SLOT == 0           # the only one, so straight under it


# ---------------------------------------------------------------------------
# The next operator
# ---------------------------------------------------------------------------
@EACH
def test_the_layout_step_leaves_room(token):
    pair = {"operators": [_op(token, "h1"), _op(token, "h2"), _op("TOP:null", "after")]}
    placed = layout.design_layout(pair)
    assert layout.overlap_groups(placed[""]) == []
    assert placed[""]["h2"][0] >= STEP * len(TEN[token].docked)


@EACH
def test_two_150_apart_are_named_with_the_distance_that_clears_them(token):
    """The advisory names the pair, hidden DATs included (a click on the operator shows
    them), and following it leaves nothing to say. The next operator is not moved."""
    def pair(step):
        return {"operators": [_op(token, "h1", position=[0, 0]),
                              _op(token, "h2", position=[step, 0])]}
    (said,) = layout.design_layout_findings(pair(150))
    assert "(docked to h1)" in said and "(docked to h2)" in said
    far = STEP * len(TEN[token].docked)
    assert f"'h2' {far} to the right of 'h1'" in said, said
    assert layout.design_layout_findings(pair(far)) == []
    assert layout.design_layout(pair(150))[""]["h2"][:2] == (150, 0)


def test_the_distance_is_read_from_the_tiles():
    """Not a table: with the compute DAT left out two GLSL TOPs stand 320 apart, and a GLSL
    TOP lying on the DATs of a taller neighbour is told its own distance."""
    def pair(step, **left):
        return {"operators": [_op("TOP:glsl", "h1", position=[0, 0], **left),
                              _op("TOP:glsl", "h2", position=[step, 0])]}
    left = {"parameters": {"computedat": {"value": ""}}}
    assert "'h2' 320 to the right of 'h1'" in layout.design_layout_findings(pair(150, **left))[0]
    assert layout.design_layout_findings(pair(320, **left)) == []
    live = {"a": (0, 0, 160, 130, None), "a_x": (0, -160, 160, 130, "a"),
            "a_y": (190, -160, 160, 130, "a"), "b": (150, 0, 160, 130, None),
            "b_x": (150, -160, 160, 130, "b"), "b_y": (340, -160, 160, 130, "b")}
    assert layout.clearing_steps(live, layout.overlap_groups(live)) == \
        ["'b' 380 to the right of 'a'"]


def test_an_operator_in_the_row_below_is_named_too():
    design = {"operators": [_op("TOP:glsl", "g", position=[0, 0]),
                            _op("TOP:null", "under", position=[150, -150])]}
    (said,) = layout.design_layout_findings(design)
    assert "'under'" in said and "'under' 480 to the right of 'g'" in said


def test_a_long_row_gives_a_few_steps():
    row = {"operators": [_op("TOP:glsl", f"g{i}", position=[150 * i, 0]) for i in range(40)]}
    (said,) = layout.design_layout_findings(row)
    assert len(re.findall(r"480 to the right of", said)) == 5 and len(said) < 700
