"""Ticket 19: a design that gives no positions comes out readable.

``core/node_layout.auto_positions`` places every node that has no position: columns by the
longest wiring path from the sources (data left to right), a row per branch, room for the
helper DATs the builder docks under an operator, unwired nodes in one row below, the same
rules inside every container. A position the design gives is never changed. The builder
reads the very same places, so td_validate's prediction and the built file agree.

The rules these tests hold:
  * ticket 18's three designs: no overlap where no position is given, and given positions
    are left exactly where they were (design B keeps its two overlaps);
  * a chain lays out left to right in wiring order whatever the list order; a branch gets
    its own row; a merge sits one column after its longest input;
  * an operator with docked helpers leaves 160 per helper slot before the next one;
  * containers without positions do not stack, inside or out; feedback loops terminate;
  * a mix of given and missing positions keeps every given one and overlaps none;
  * a design that gives every position builds byte for byte as before (the plan unused);
  * the same design always gives the same places; a few hundred nodes are quick.

KB-free except the last test, which rebuilds the replay traces' designs (they carry
parameters, so the builder needs KB/operators.json).
"""
import copy
import json
import random
import sys
import time
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import node_layout  # noqa: E402

SPECS = node_layout.load_docked_specs()


def _layout(design):
    return node_layout.design_layout(design, node_layout.type_key, SPECS)


def _xy(design, scope=""):
    """{name: (x, y)} of the nodes (docked helpers left out) of one scope."""
    return {n: (t[0], t[1]) for n, t in _layout(design).get(scope, {}).items() if not t[4]}


def _overlaps(design):
    return {s: node_layout.overlap_groups(t) for s, t in _layout(design).items()
            if node_layout.overlap_groups(t)}


def _glsl(name, **kw):
    return {"name": name, "type": "glsl", "family": "TOP", "keep_helpers": True,    # ticket 337
            "shader": "out vec4 fragColor;\nvoid main(){ fragColor = vec4(1.0); }\n", **kw}


def _null(name, family="TOP", **kw):
    return {"name": name, "type": "null", "family": family, **kw}


def _chain(*names):
    return [{"from": a, "to": b} for a, b in zip(names, names[1:])]


def _positioned(design):
    d = copy.deepcopy(design)
    for i, op in enumerate(d["operators"]):
        op["position"] = [i * 150, 0]
    return d


# Three small designs: a GLSL chain with no positions, the same 150 apart, and one with
# an operator between the GLSL TOPs; the noise TOP's parameter is left out so no KB is needed.
DESIGN_A = {"operators": [{"name": "noise1", "type": "noise", "family": "TOP"},
                          _glsl("glsl1"), _glsl("glsl2"), _null("null1")],
            "connections": _chain("noise1", "glsl1", "glsl2", "null1")}
DESIGN_B = _positioned(DESIGN_A)
DESIGN_C = {"operators": [{"name": "noise1", "type": "noise", "family": "TOP"},
                          _glsl("glsl1"), _null("null_mid"), _glsl("glsl2"), _null("null1")],
            "connections": _chain("noise1", "glsl1", "null_mid", "glsl2", "null1")}


# ---------------------------------------------------------------------------
# Ticket 18's designs
# ---------------------------------------------------------------------------
def test_ticket_18_designs_without_positions_have_no_overlap():
    assert _overlaps(DESIGN_A) == {}
    assert _overlaps(DESIGN_C) == {}


def test_ticket_18_design_b_keeps_its_given_positions_and_its_overlaps():
    assert _xy(DESIGN_B) == {"noise1": (0, 0), "glsl1": (150, 0), "glsl2": (300, 0),
                             "null1": (450, 0)}
    assert len(_overlaps(DESIGN_B)[""]) == 2


def test_ticket_18_design_a_places():
    assert _xy(DESIGN_A) == {"noise1": (0, 0), "glsl1": (150, 0), "glsl2": (630, 0),
                             "null1": (1110, 0)}


# ---------------------------------------------------------------------------
# Signal flow
# ---------------------------------------------------------------------------
def test_a_chain_goes_left_to_right_in_wiring_order_whatever_the_list_order():
    names = ["a", "b", "c", "d", "e"]
    for seed in range(5):
        listed = names[:]
        random.Random(seed).shuffle(listed)
        design = {"operators": [_null(n) for n in listed], "connections": _chain(*names)}
        xy = _xy(design)
        assert [xy[n][0] for n in names] == [0, 150, 300, 450, 600], (listed, xy)
        assert {xy[n][1] for n in names} == {0}


def test_wires_written_as_inputs_count_too():
    design = {"operators": [_null("c", inputs=["b"]), _null("b", inputs=[{"src": "a"}]),
                            _null("a")]}
    xy = _xy(design)
    assert xy["a"][0] < xy["b"][0] < xy["c"][0]


def test_a_branch_gets_its_own_row():
    design = {"operators": [_null("src"), _null("left"), _null("right"), _null("out")],
              "connections": _chain("src", "left", "out") + [{"from": "src", "to": "right"}]}
    xy = _xy(design)
    assert xy["left"][0] == xy["right"][0] == 150            # same column
    assert xy["src"][1] == xy["left"][1] == xy["out"][1] == 0
    assert xy["right"][1] == -150                             # the row below
    assert _overlaps(design) == {}


def test_a_merge_sits_after_its_longest_input():
    design = {"operators": [_null("m"), _null("a"), _null("b"), _null("c"), _null("d")],
              "connections": _chain("a", "b", "c", "m") + [{"from": "d", "to": "m"}]}
    xy = _xy(design)
    assert xy["m"][0] == xy["c"][0] + 150 == 450
    assert xy["d"][0] == 0 and xy["d"][1] != xy["a"][1]       # its own row, first column


def test_unwired_nodes_share_one_row_below_the_wired_ones():
    design = {"operators": [_null("a"), _null("b"), _null("lone1", family="CHOP"),
                            _null("lone2", family="CHOP")],
              "connections": _chain("a", "b")}
    xy = _xy(design)
    assert xy["lone1"] == (0, -150) and xy["lone2"] == (150, -150)


def test_a_design_with_no_wires_is_one_row_as_before():
    design = {"operators": [_null(n) for n in "abcd"]}
    assert _xy(design) == {"a": (0, 0), "b": (150, 0), "c": (300, 0), "d": (450, 0)}


# ---------------------------------------------------------------------------
# Room for docked helpers
# ---------------------------------------------------------------------------
def test_an_operator_with_docked_helpers_leaves_room_for_them():
    design = {"operators": [_glsl("g1"), _glsl("g2"), _null("out")],
              "connections": _chain("g1", "g2", "out")}
    xy = _xy(design)
    assert xy["g2"][0] - xy["g1"][0] == 3 * 160               # three helper slots
    assert xy["out"][0] - xy["g2"][0] == 3 * 160
    assert _overlaps(design) == {}


def test_a_row_below_docked_helpers_clears_them():
    design = {"operators": [_glsl("g1"), _glsl("g2"), _glsl("g3")],
              "connections": [{"from": "g1", "to": "g2"}, {"from": "g1", "to": "g3"}]}
    assert _overlaps(design) == {}
    xy = _xy(design)
    assert xy["g3"][1] == -(120 + 60 + 90)                    # helpers, a gap, a tile


# ---------------------------------------------------------------------------
# Containers
# ---------------------------------------------------------------------------
def test_containers_without_positions_do_not_stack_and_are_laid_out_inside():
    inner = {"operators": [_null("c"), _null("a"), _null("b")], "connections": _chain("a", "b", "c")}
    design = {"containers": [dict(copy.deepcopy(inner), name=f"geo{i}") for i in range(4)],
              "operators": [_null("x"), _glsl("g")]}
    assert _overlaps(design) == {}
    top = _xy(design)
    assert len({top[f"geo{i}"] for i in range(4)}) == 4
    for i in range(4):
        xy = _xy(design, f"geo{i}")
        assert xy["a"][0] < xy["b"][0] < xy["c"][0], xy


def test_a_comp_with_children_and_nested_containers():
    design = {"operators": [_null("a"), {"name": "base1", "type": "base", "family": "COMP",
                                         "operators": [_glsl("g1"), _glsl("g2")],
                                         "connections": _chain("g1", "g2")},
                            _null("b")],
              "connections": _chain("a", "base1", "b"),
              "containers": [{"name": "outer", "operators": [_null("o")],
                              "containers": [{"name": "inner", "operators": [_glsl("h1"),
                                                                            _glsl("h2")]}]}]}
    assert _overlaps(design) == {}
    xy = _xy(design)
    assert xy["a"][0] < xy["base1"][0] < xy["b"][0]
    assert xy["b"][0] - xy["base1"][0] == 200 + 20            # a container tile and a gap


def test_a_wire_into_a_container_orders_the_container():
    design = {"operators": [_null("src")],
              "containers": [{"name": "geo1", "operators": [_null("in1")]}],
              "connections": [{"from": "src", "to": "geo1/in1"}]}
    xy = _xy(design)
    assert xy["src"][0] < xy["geo1"][0] and xy["src"][1] == xy["geo1"][1]


# ---------------------------------------------------------------------------
# Feedback loops
# ---------------------------------------------------------------------------
def test_a_feedback_loop_terminates_and_lays_out_from_its_entry():
    design = {"operators": [_null("comp1"), _null("fb1"), _null("noise1"), _null("out")],
              "connections": [{"from": "noise1", "to": "comp1"}, {"from": "comp1", "to": "fb1"},
                              {"from": "fb1", "to": "comp1"}, {"from": "comp1", "to": "out"}]}
    xy = _xy(design)
    assert xy["noise1"][0] < xy["comp1"][0] < xy["fb1"][0]
    assert _overlaps(design) == {}


def test_a_closed_loop_with_no_entry_still_lays_out():
    design = {"operators": [_null(n) for n in "abc"],
              "connections": _chain("a", "b", "c", "a") + [{"from": "b", "to": "b"}]}
    xy = _xy(design)
    assert [xy[n][0] for n in "abc"] == [0, 150, 300]


# ---------------------------------------------------------------------------
# Given and missing positions together
# ---------------------------------------------------------------------------
def test_given_positions_are_kept_and_the_rest_placed_around_them():
    design = {"operators": [_glsl("g1", position=[0, 0]), _null("a"), _glsl("g2"),
                            _null("b", position=[1000, -40]), _null("c"),
                            _null("d", position=[30.5, "200"])],
              "connections": _chain("g1", "a", "g2", "b") + _chain("c", "a")}
    xy = _xy(design)
    assert xy["g1"] == (0, 0) and xy["b"] == (1000, -40) and xy["d"] == (30.5, 200)
    assert _overlaps(design) == {}
    lowest_given = min(0 - 120, -40, 200)
    assert all(xy[n][1] + 90 <= lowest_given for n in ("a", "g2", "c"))


def test_an_unreadable_position_is_placed_for_you():
    design = {"operators": [_null("a"), _null("b", position="left")],
              "connections": _chain("a", "b")}
    assert _xy(design) == {"a": (0, 0), "b": (150, 0)}


# ---------------------------------------------------------------------------
# The builder writes the plan; a fully placed design builds as before
# ---------------------------------------------------------------------------
def _build(tmp_path, design, tox=False):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    if tox:
        b = ToxBuilder(str(tmp_path), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(copy.deepcopy(design), "p")
    else:
        b = ToeBuilderBridge(Path(tmp_path), verbose=False)
        b._collapse = lambda name: None
        b.build_from_design(copy.deepcopy(design), "p")
    return b


def _tree(root: Path) -> dict:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file()}


def _build_both_ways(tmp_path, design, tox, monkeypatch):
    """(files with the plan, files with the plan switched off = the builder before ticket 19)."""
    _build(tmp_path / "with", design, tox)
    with monkeypatch.context() as m:
        from meta_agentic.execution import toe_builder_bridge as tbb
        m.setattr(tbb._LAYOUT, "auto_positions", lambda *a, **k: {})
        _build(tmp_path / "without", design, tox)
    return _tree(tmp_path / "with"), _tree(tmp_path / "without")


BRANCHY = {"operators": [_null("m"), _glsl("g1"), _null("a"), _glsl("g2"), _null("lone"),
                         _null("m2")],
           "connections": _chain("a", "g1", "m") + _chain("a", "g2", "m2"),
           "containers": [{"name": "geo1", "operators": [_null("y"), _null("x")],
                           "connections": _chain("x", "y")},
                          {"name": "geo2", "operators": [_glsl("h")]}]}


@pytest.mark.parametrize("design", [DESIGN_A, DESIGN_C, BRANCHY], ids=["A", "C", "branchy"])
def test_the_built_tiles_are_the_predicted_places(tmp_path, design):
    b = _build(tmp_path, design)
    assert {s: list(t.items()) for s, t in _layout(design).items()} == \
        {s: list(t.items()) for s, t in b._placed.items()}
    assert not [w for w in b.build_warnings if w.startswith("Advisory")]


def test_a_tox_build_uses_the_plan_too_with_the_parent_form(tmp_path):
    design = {"operators": [_null("a"), _null("b"), {"name": "geo1", "type": "geo",
                                                     "family": "COMP"},
                            _null("in1", parent="geo1"), _null("in2", parent="geo1"),
                            _null("k", parent="implicit1")],
              "connections": _chain("a", "b") + _chain("in2", "in1")}
    b = _build(tmp_path, design, tox=True)
    assert all(not node_layout.overlap_groups(t) for t in b._placed.values()), b._placed
    top = b._placed[""]
    assert top["a"][0] < top["b"][0]
    assert top["geo1"][:2] != top["implicit1"][:2]
    assert b._placed["geo1"]["in2"][0] < b._placed["geo1"]["in1"][0]


FULLY_PLACED = {
    "B": DESIGN_B,
    "nested": {"containers": [{"name": "outer", "position": [0, 0],
                               "operators": [_null("x", position=[0, 0]),
                                             _glsl("g0", position=[300, 0])],
                               "containers": [{"name": "inner", "position": [0, 300],
                                               "operators": [_glsl("g1", position=[0, 0]),
                                                             _glsl("g2", position=[150, 0])]}]}],
               "operators": [_null("a", position=[-200, 50]),
                             _glsl("b", position=[100, 40])],
               "connections": _chain("a", "b")},
    "comp": {"operators": [_null("a", position=[0, 0]),
                           {"name": "base1", "type": "base", "family": "COMP",
                            "position": [300, 0], "operators": [_null("i", position=[7, 7])]}]},
}


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("name", list(FULLY_PLACED))
def test_a_design_that_gives_every_position_builds_byte_for_byte_as_before(
        tmp_path, monkeypatch, name, tox):
    got, before = _build_both_ways(tmp_path, FULLY_PLACED[name], tox, monkeypatch)
    assert got == before


def test_the_plan_switched_off_is_the_old_row(tmp_path, monkeypatch):
    """The check above can only prove anything if switching the plan off changes a design
    that gives no positions back to the old row."""
    got, before = _build_both_ways(tmp_path, DESIGN_A, False, monkeypatch)
    assert got != before
    old = [v for k, v in before.items() if Path(k).name == "glsl2.n"]
    assert len(old) == 1 and b"tile 300 0 130 90" in old[0]


# ---------------------------------------------------------------------------
# Stable and quick
# ---------------------------------------------------------------------------
def _big(n_ops=300):
    rnd = random.Random(19)
    ops, conns = [], []
    for i in range(n_ops):
        ops.append(_glsl(f"n{i}") if i % 7 == 0 else _null(f"n{i}"))
        if i and rnd.random() < 0.9:
            conns.append({"from": f"n{rnd.randrange(max(0, i - 6), i)}", "to": f"n{i}"})
        if i > 10 and rnd.random() < 0.05:
            conns.append({"from": f"n{i}", "to": f"n{rnd.randrange(i - 10, i)}"})  # feedback
    rnd.shuffle(ops)
    containers = [{"name": f"c{k}", "operators": [_null("p"), _glsl("q")],
                   "connections": _chain("p", "q")} for k in range(20)]
    return {"operators": ops, "connections": conns, "containers": containers}


def test_the_same_design_always_gives_the_same_places():
    design = _big()
    first = node_layout.auto_positions(design, SPECS)
    assert node_layout.auto_positions(copy.deepcopy(design), SPECS) == first
    assert json.dumps(first, sort_keys=True) == json.dumps(
        node_layout.auto_positions(json.loads(json.dumps(design)), SPECS), sort_keys=True)


def test_a_few_hundred_nodes_lay_out_quickly_and_without_overlap():
    design = _big()
    t0 = time.perf_counter()
    placed = _layout(design)
    took = time.perf_counter() - t0
    assert took < 1.0, took
    assert {s: g for s, t in placed.items() if (g := node_layout.overlap_groups(t))} == {}
    assert len(placed[""]) > 300


# ---------------------------------------------------------------------------
# The replay traces' designs (KB: they carry parameters)
# ---------------------------------------------------------------------------
def _trace_designs():
    out = []
    for f in sorted((_REPO_ROOT / "eval" / "agent_eval" / "traces").glob("*.jsonl")):
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines()):
            row = json.loads(line)
            if row.get("tool") == "td_build_project":
                a = row["args"]
                out.append(pytest.param(a["design"], a.get("mode") == "tox",
                                        id=f"{f.stem}-{i}"))
    return out


def test_every_replay_trace_design_gives_every_position():
    """So replay builds cannot change: auto_positions has nothing to place in them."""
    params = _trace_designs()
    assert params
    for p in params:
        assert node_layout.auto_positions(p.values[0], SPECS) == {}, p.id


@pytest.mark.requires_kb
@pytest.mark.parametrize("design,tox", _trace_designs())
def test_replay_trace_designs_build_byte_for_byte_as_before(tmp_path, monkeypatch, design, tox):
    got, before = _build_both_ways(tmp_path, design, tox, monkeypatch)
    assert got == before
