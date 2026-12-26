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
import random
import time

import pytest
from design_tools import BOTH, run
from docked_readings import ROWS, TEN, follow, moved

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
    """In Mode Compute the compute DAT is the one to edit."""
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


def _step(token, first, *rest, near=()) -> int:
    """From one operator to the next in the places the layout step gives."""
    design = {"operators": [_op(token, "h1", **first), _op(token, "h2", **first), *rest]}
    placed = layout.design_layout(design)[""]
    assert layout.overlap_groups(placed) == [] and layout.design_layout_findings(design) == []
    return placed["h2"][0] - placed["h1"][0]


def test_the_layout_step_counts_the_dats_that_are_there():
    """Ticket 337: it left a place free for a DAT the build leaves out (read live: 480 between
    two GLSL TOPs with a pixel shader, 190 of it empty). The distance is the one the overlap
    advice names."""
    without = {"keep_helpers": False}
    for token in ("TOP:glsl", "TOP:glslmulti"):
        assert _step(token, {}) == 3 * STEP
        assert _step(token, without) == 2 * STEP
        assert _step(token, {**without, "compute_shader": "void main() {}"}) == 2 * STEP
        assert _step(token, {**without, "pixel_shader": "a", "compute_shader": "b",
                             "parameters": {"mode": "compute"}}) == 3 * STEP
    assert _step("POP:glslcopy", {}) == 4 * STEP
    assert _step("POP:glslcopy", without) == 2 * STEP
    assert _step("POP:glslcopy", {**without, "parameters": {"vertcomputemethod": "custom"}}) == \
        3 * STEP
    # a name in a script keeps the DAT of that operator, and its room
    said = {"name": "t1", "type": "text", "family": "DAT", "content": "op('h1_compute').text = ''"}
    assert _step("TOP:glsl", without, said) == 3 * STEP


def test_the_layout_step_counts_none_for_a_dat_of_the_designs_own():
    """The design points the operator at its own shader DAT, or has a DAT of the helper's name:
    that one is a node of its own with a place of its own."""
    own = {"name": "mine", "type": "text", "family": "DAT", "content": "void main() {}"}
    assert _step("TOP:glsl", {"parameters": {"pixeldat": "mine"}}, own) == 2 * STEP
    h1 = {"name": "h1_pixel", "type": "text", "family": "DAT", "content": "void main() {}"}
    assert _step("TOP:glsl", {}, h1) == 2 * STEP


@BOTH
def test_a_build_stands_as_close_as_the_advice_says(tmp_path, tox):
    design = {"operators": [_op("TOP:glsl", n, keep_helpers=False, pixel_shader="out vec4 c;")
                            for n in ("h1", "h2")]}
    top, b = run(tmp_path, design, tox)
    tiles = _tiles(top)
    assert tiles["h2"][0] - tiles["h1"][0] == 2 * STEP
    assert _row(tiles) == ["_pixel", "_info"] == _row(tiles, "h2")
    assert layout.design_layout(design, as_tox=tox) == b._placed and b.build_warnings == []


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


# ---------------------------------------------------------------------------
# The advice, followed word by word (read live: a row of eight took five rounds and
# ended in another order)
# ---------------------------------------------------------------------------
def _clears(ops, in_order=None) -> str:
    """The advice for ``ops``, which clears them in one round; those in ``in_order`` (all, when
    left out) keep the order they stood in."""
    design = {"operators": ops}
    tiles = layout.design_layout(design)[""]
    (said,) = layout.design_layout_findings(design)
    before = {n: t[0] for n, t in tiles.items() if not t[4]}
    at = follow(before, said)
    assert layout.overlap_groups(moved(tiles, at)) == [], said
    row = sorted(in_order or before, key=before.get)
    assert row == sorted(row, key=at.get) and len({at[n] for n in row}) == len(row), said
    return said.split("What clears them", 1)[1].split(": ", 1)[1].removesuffix("; or another row.")


def _glsl_row(n, step=150, start=0, name="g", token="TOP:glsl") -> list:
    return [_op(token, f"{name}{i}", position=[start + step * i, 0]) for i in range(n)]


@pytest.mark.parametrize("case", list(ROWS))
def test_the_rows_on_which_the_advice_failed(case):
    kinds = {"g": "TOP:glsl", "p": "TOP:glsl", "n": "TOP:null"}
    steps = _clears([_op(kinds[k], name, position=[x, 0], keep_helpers=k == "g")
                     for k, name, x in ROWS[case]])
    assert steps == {
        "one between each two": "every operator to the right of 'g3' 360 further right, "
                                "'g2' 480 to the right of 'g1', 'n2' 160 to the right of 'g2', "
                                "'g3' 480 to the right of 'g2'",
        "one where the second goes": "every operator to the right of 'g2' 330 further right, "
                                     "'g2' 480 to the right of 'g1'",
        "eight": "the row ('g1', 'g2', 'g3', 'g4', 'g5', 'g6', 'g7', 'g8') each 480 to the right "
                 "of the one before",
        "pixel shaders only": "every operator to the right of 'p2' 170 further right, "
                              "'p2' 320 to the right of 'p1'",
        "a compute DAT here and there": "'g1' 320 to the right of 'p1', 'p2' 480 to the right of "
                                        "'g1'",
        "eight pixel shaders": "the row ('p1', 'p2', 'p3', 'p4', 'p5', 'p6', 'p7', 'p8') each 320 "
                               "to the right of the one before"}[case]


@pytest.mark.parametrize("n", (2, 3, 6, 7, 12, 13, 40))
def test_one_round_clears_a_row_of_any_length(n):
    steps = _clears(_glsl_row(n))
    if n <= 6:
        assert steps == ", ".join(f"'g{i + 1}' 480 to the right of 'g{i}'" for i in range(n - 1))
    else:
        row = ", ".join(f"'g{i}'" for i in range(n)) if n <= 12 else \
            f"'g0', 'g1', 'g2', ... 'g{n - 1}': {n} operators in the order they stand"
        assert steps == f"the row ({row}) each 480 to the right of the one before"


@EACH
def test_one_round_clears_a_row_of_eight_of_each_kind(token):
    _clears(_glsl_row(8, token=token))


def test_the_long_row_in_the_words_of_the_tools():
    (said,) = layout.design_layout_findings({"operators": _glsl_row(40)})
    assert ("What clears them: the row ('g0', 'g1', 'g2', ... 'g39': 40 operators in the order "
            "they stand) each 480 to the right of the one before; or another row.") in said
    assert "Docked DATs, hidden ones too, sit 120 below" in said
    assert len(said) < 700


@pytest.mark.parametrize("n", (2, 3, 8))
def test_what_stands_further_right_moves_on(n):
    """Two operators moved apart would else land on the next one of the row. It goes first:
    after that nothing is in the way."""
    after = _op("TOP:glsl", "after", position=[150 * n + 480, 0])
    steps = _clears(_glsl_row(n) + [after])
    assert steps.startswith(
        f"every operator to the right of 'g{n - 1}' {330 * (n - 1)} further right, ")


def test_far_enough_to_the_right_or_in_another_row_nothing_need_move():
    for place in ([5000, 0], [700, 600]):
        assert _clears(_glsl_row(3) + [_op("TOP:glsl", "after", position=place)],
                       ["g0", "g1", "g2"]) == \
            "'g1' 480 to the right of 'g0', 'g2' 480 to the right of 'g1'"


def test_two_groups_in_one_row_are_cleared_together():
    _clears(_glsl_row(3) + _glsl_row(3, start=900, name="k"))
    _clears(_glsl_row(8) + _glsl_row(8, start=1700, name="k"))


def test_rows_of_all_kinds_of_operators_are_cleared_in_one_round():
    """Made up, always the same 300: one or two lines, 2 to 14 operators, uneven steps."""
    pick, kinds = random.Random(337), [*TEN, "TOP:null", "TOP:null", "COMP:base", "DAT:text"]
    seen = 0
    for _ in range(300):
        ops, x, lines = [], 0, pick.choice((1, 1, 2))
        for i in range(pick.randint(2, 14)):
            x += pick.choice((40, 150, 150, 200, 300, 500))
            ops.append(_op(pick.choice(kinds), f"o{i}", position=[x, -300 * pick.randrange(lines)]))
        said = "".join(layout.design_layout_findings({"operators": ops}))
        if "What clears them" in said and "more place" not in said:
            for y in (0, -300):
                _clears(ops, [op["name"] for op in ops if op["position"][1] == y])
            seen += 1
    assert seen > 150


def test_a_small_operator_between_two_wide_ones():
    """The wide one lies on both that follow: the second of them goes on too."""
    ops = [_op("TOP:glsl", "g", position=[0, 0]), _op("TOP:null", "n", position=[150, -150]),
           _op("TOP:glsl", "h", position=[300, 0])]
    _clears(ops)


def test_all_on_one_spot():
    tiles = layout.design_layout({"operators": _glsl_row(8, step=0)})[""]
    (step,) = layout.clearing_steps(tiles, layout.overlap_groups(tiles))
    assert step.startswith("the row ('g0', ") and "each 480 to the right" in step


def test_more_groups_than_the_advice_names_are_counted():
    ops = [op for i in range(9) for op in _glsl_row(2, start=5000 * i, name=f"r{i}_")]
    (said,) = layout.design_layout_findings({"operators": ops})
    assert said.count("480 to the right of") == 5
    assert "and the same at 4 more places; or another row." in said


def test_the_steps_of_a_large_row_are_found_at_once():
    tiles = layout.design_layout({"operators": _glsl_row(3000)})[""]
    groups = layout.overlap_groups(tiles)
    start = time.perf_counter()
    assert len(layout.clearing_steps(tiles, groups)) == 1
    assert time.perf_counter() - start < 2
