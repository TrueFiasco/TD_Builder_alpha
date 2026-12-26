"""Ticket 17 (offline half): td_validate and td_build_project name nodes that overlap.

Measured on TouchDesigner 2025.33070 (ticket 18): a tile is 130 x 90; the builder puts docked
helper DATs 120 below their operator and 160 apart. So two GLSL TOPs a design puts 150 apart
get helper DATs that overlap by 120 x 90. (Since ticket 19 a node with no position is placed
for you without overlap -- tests/engine/test_auto_layout.py -- so the overlaps here come from
positions the design gives.)

The rules these tests hold:
  * the advisory names every overlapping pair, docked helpers included, at the positions
    the builder really writes (the build-side record is read back from its .n files, and
    td_validate's prediction must say the same thing);
  * many nodes on one spot give one short line, not one line per pair;
  * it is a warning, never an error, and never stops a build;
  * with no overlap nothing is said at all.

KB-free: the designs carry no parameters (parameter names need KB/operators.json), and
the final collapse step is stubbed, so no TouchDesigner program runs.
"""
import copy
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
from core.models import FormatLayer, Metadata, TDNetwork  # noqa: E402
from validation.td_rules_validator import TDRulesValidator  # noqa: E402


def _advice(design):
    return node_layout.design_layout_findings(design, node_layout.type_key,
                                              node_layout.load_docked_specs())


def _glsl(name, **kw):
    """With all three of its docked DATs (ticket 337 leaves the unused compute DAT out)."""
    return {"name": name, "type": "glsl", "family": "TOP", "keep_helpers": True,
            "shader": "out vec4 fragColor;\nvoid main(){ fragColor = vec4(1.0); }\n", **kw}


def _null(name, family="TOP", **kw):
    return {"name": name, "type": "null", "family": family, **kw}


def _chain(*names):
    return [{"from": a, "to": b} for a, b in zip(names, names[1:])]


# Ticket 18's design A (no positions) and B (positions 150 apart); its noise TOP's one
# parameter is left out so the test needs no KB.
DESIGN_A = {"operators": [{"name": "noise1", "type": "noise", "family": "TOP"},
                          _glsl("glsl1"), _glsl("glsl2"), _null("null1")],
            "connections": _chain("noise1", "glsl1", "glsl2", "null1")}
DESIGN_B = copy.deepcopy(DESIGN_A)
for _i, _op in enumerate(DESIGN_B["operators"]):
    _op["position"] = [_i * 150, 0]
# Ticket 18's extra: one ordinary operator between the two GLSL TOPs.
DESIGN_C = {"operators": [{"name": "noise1", "type": "noise", "family": "TOP"},
                          _glsl("glsl1"), _null("null_mid"), _glsl("glsl2"), _null("null1")],
            "connections": _chain("noise1", "glsl1", "null_mid", "glsl2", "null1")}
DESIGN_C_150 = copy.deepcopy(DESIGN_C)
for _i, _op in enumerate(DESIGN_C_150["operators"]):
    _op["position"] = [_i * 150, 0]


def _build(tmp_path, design, tox=False):
    """Build offline with the collapse stubbed; return the builder."""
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


def _advisories(builder):
    return [w for w in builder.build_warnings if w.startswith("Advisory")]


# ---------------------------------------------------------------------------
# What the advisory says
# ---------------------------------------------------------------------------
def test_two_nodes_at_the_same_position_are_named():
    got = _advice({"operators": [_null("a", position=[300, 0]), _null("b", position=[300, 0])]})
    assert len(got) == 1, got
    assert "'a' and 'b'" in got[0] and "at the top level" in got[0]
    assert "give each its own \"position\", or leave \"position\" out" in got[0]


def test_two_glsl_tops_150_apart_name_the_helper_dats_that_collide():
    assert _advice(DESIGN_A) == []          # no positions: placed for you, no advice
    got = _advice(DESIGN_B)
    assert got == [
        "Advisory, the build goes ahead: nodes would sit on top of each other at the "
        "top level (2 overlaps): 'glsl1_compute' (docked to glsl1) and 'glsl2_info' (docked "
        "to glsl2); 'glsl1_info' (docked to glsl1) and 'glsl2_pixel' (docked to glsl2). "
        "Docked DATs, hidden ones too, sit 120 below their operator, 160 apart. What clears "
        "them, in this order: every operator to the right of 'glsl2' 330 further right, 'glsl2' "
        "480 to the right of 'glsl1'; or another row."], got


def test_one_operator_between_still_leaves_one_pair():
    assert _advice(DESIGN_C) == []          # no positions: placed for you, no advice
    got = _advice(DESIGN_C_150)
    assert len(got) == 1 and "(1 overlap)" in got[0]
    assert "'glsl1_compute' (docked to glsl1) and 'glsl2_pixel' (docked to glsl2)" in got[0]


def test_many_nodes_on_one_spot_give_one_short_line():
    design = {"containers": [{"name": f"c{i}", "position": [0, 0], "operators": [_null("n")]}
                             for i in range(12)]}
    got = _advice(design)
    assert len(got) == 1, got
    assert "12 nodes around (0, 0): 'c0', 'c1', 'c2' and 9 more" in got[0]
    assert len(got[0]) < 400


def test_a_container_placed_on_the_first_operator_covers_two():
    got = _advice({"containers": [{"name": "geo1", "position": [0, 0], "operators": [_null("n")]}],
                   "operators": [_null("a", position=[0, 0]), _null("b", position=[150, 0])]})
    # The container's tile is 200 wide, so it also covers 'b' at 150.
    assert len(got) == 1 and "3 nodes around (0, 0): 'geo1', 'a', 'b'" in got[0], got


def test_nested_container_names_its_path():
    design = {"containers": [{"name": "outer", "position": [0, 0], "operators": [_null("x")],
                              "containers": [{"name": "inner", "position": [0, 300],
                                              "operators": [_glsl("g1", position=[0, 0]),
                                                            _glsl("g2", position=[150, 0])]}]}]}
    got = _advice(design)
    assert len(got) == 1, got
    assert got[0].startswith("Advisory, the build goes ahead: nodes would sit on top of "
                             "each other in 'outer/inner' (2 overlaps)")
    assert "'g1_info' (docked to g1) and 'g2_pixel' (docked to g2)" in got[0]


def test_a_comp_with_children_in_operators_is_a_container_tile():
    design = {"operators": [_null("a", position=[0, 0]),
                            {"name": "base1", "type": "base", "family": "COMP",
                             "position": [100, 0], "operators": [_null("in1")]}]}
    got = _advice(design)
    assert len(got) == 1 and "'a' and 'base1'" in got[0], got


def test_a_design_that_points_the_glsl_elsewhere_docks_no_helper_there():
    # glsl1 carries no shader: its pixel shader is the design's own DAT 'mine'.
    g1 = {"name": "glsl1", "type": "glsl", "family": "TOP", "position": [0, 0],
          "keep_helpers": True, "parameters": {"pixeldat": "mine"}}
    mine = {"name": "mine", "type": "text", "family": "DAT", "position": [0, 900],
            "content": "out vec4 fragColor;\nvoid main(){ fragColor = vec4(1.0); }\n"}
    got = _advice({"operators": [g1, mine, _glsl("glsl2", position=[150, 0])]})
    # glsl1 docks no _pixel and leaves no place for it: only its _compute meets a DAT.
    assert len(got) == 1 and "(1 overlap)" in got[0], got
    assert "'glsl1_compute' (docked to glsl1) and 'glsl2_pixel' (docked to glsl2)" in got[0]


def test_a_shader_beside_a_link_docks_its_helper_under_the_linked_name():
    # Ticket 78: glsl1 carries the shader and names the DAT it goes in. The builder docks
    # that DAT (it used to dock none and drop the text), so the planner counts it.
    g1 = _glsl("glsl1", parameters={"pixeldat": "mine"}, position=[0, 0])
    got = _advice({"operators": [g1, _glsl("glsl2", position=[-150, 0])]})
    assert len(got) == 1 and "(2 overlaps)" in got[0], got
    assert "'mine' (docked to glsl1)" in got[0]


def test_touching_edges_are_not_an_overlap():
    assert _advice({"operators": [_null("a", position=[0, 0]), _null("b", position=[130, 0]),
                                  _null("c", position=[0, 90])]}) == []


def test_a_design_it_cannot_read_gives_no_advice_and_no_error():
    assert _advice({"operators": "not a list"}) == []
    assert _advice({"operators": [{"name": "a", "position": "left"}, 7]}) == []


# ---------------------------------------------------------------------------
# No overlap: nothing at all
# ---------------------------------------------------------------------------
TIDY = {"operators": [{"name": "noise1", "type": "noise", "family": "TOP", "position": [0, 0]},
                      _glsl("glsl1", position=[150, 0]), _glsl("glsl2", position=[630, 0]),
                      _null("null1", position=[1110, 0])],
        "connections": _chain("noise1", "glsl1", "glsl2", "null1")}


def test_no_overlap_says_nothing(tmp_path):
    assert _advice(TIDY) == []
    assert _advice({"operators": [_null("a"), _null("b"), _null("c")]}) == []
    b = _build(tmp_path, TIDY)
    assert b.build_warnings == []


def test_td_rules_stage_adds_nothing_without_overlap():
    net = TDNetwork("2.0.0", FormatLayer.EXTENDED, Metadata("t", "toe"), [])
    net.layout_findings = []
    report = TDRulesValidator(registry=object()).validate(net)
    assert not [w for w in report.warnings if w.code == "NODES_OVERLAP"]


# ---------------------------------------------------------------------------
# Advisory only: a warning, never an error, never a stopped build
# ---------------------------------------------------------------------------
def test_td_rules_stage_reports_overlap_as_a_warning_only():
    net = TDNetwork("2.0.0", FormatLayer.EXTENDED, Metadata("t", "toe"), [])
    net.layout_findings = _advice(DESIGN_A)
    report = TDRulesValidator(registry=object()).validate(net)
    overlaps = [w for w in report.warnings if w.code == "NODES_OVERLAP"]
    assert [w.message for w in overlaps] == net.layout_findings
    assert all(w.severity == "warning" for w in overlaps)
    assert report.status == "PASS" and report.errors == []


def test_the_build_goes_ahead_and_its_answer_names_the_overlap(tmp_path):
    b = _build(tmp_path, DESIGN_B)
    assert (tmp_path / "p.toe.dir" / "project1" / "glsl2_compute.n").is_file()
    assert (tmp_path / "p.toe.toc").is_file()                 # the build ran to the end
    assert _advisories(b) == _advice(DESIGN_B) != []


# ---------------------------------------------------------------------------
# The prediction is what the builder really writes
# ---------------------------------------------------------------------------
NESTED = {"containers": [{"name": "outer", "operators": [_null("x"), _glsl("g0")],
                          "containers": [{"name": "inner", "operators": [_glsl("g1"), _glsl("g2")]},
                                         {"name": "inner2", "operators": [_null("y")]}]}],
          "operators": [_null("a"), _glsl("b", position=[100, 40])]}


# A and C carry no positions: the prediction must also match where the build places
# nodes on its own, tile for tile and in order.
@pytest.mark.parametrize("design", [DESIGN_A, DESIGN_B, DESIGN_C, DESIGN_C_150, NESTED, TIDY],
                         ids=["A", "B", "C", "C150", "nested", "tidy"])
def test_validate_predicts_exactly_what_the_build_writes(tmp_path, design):
    b = _build(tmp_path, design)
    predicted = node_layout.design_layout(design, node_layout.type_key, node_layout.load_docked_specs())
    # the same tiles, in the same order (the order decides how the advisory reads)
    assert {s: list(t.items()) for s, t in predicted.items()} == \
        {s: list(t.items()) for s, t in b._placed.items()}
    assert _advisories(b) == _advice(design)


def test_ticket_18_tiles_read_back_from_the_built_files(tmp_path):
    _build(tmp_path, DESIGN_A)
    root = tmp_path / "p.toe.dir" / "project1"
    tiles = {p.stem: node_layout.tile_from_node_file(p.read_text(encoding="utf-8"))[:2]
             for p in root.glob("*.n")}
    # Placed for you (ticket 19): each GLSL TOP leaves 160 per docked DAT before the next.
    assert tiles == {"noise1": (0, 0), "glsl1": (150, 0), "glsl2": (630, 0), "null1": (1110, 0),
                     "glsl1_pixel": (150, -120), "glsl1_info": (310, -120),
                     "glsl1_compute": (470, -120), "glsl2_pixel": (630, -120),
                     "glsl2_info": (790, -120), "glsl2_compute": (950, -120)}


def test_tox_build_names_the_overlap_too(tmp_path):
    b = _build(tmp_path, DESIGN_B, tox=True)
    assert _advisories(b) == _advice(DESIGN_B) != []


def test_builder_placement_numbers_come_from_node_layout():
    """No second copy of the numbers: the builder source writes none of them itself."""
    src = (_REPO_ROOT / "MCP/server_core/meta_agentic/execution/toe_builder_bridge.py"
           ).read_text(encoding="utf-8")
    for literal in ("130 90", "200 150", "idx * 150", "-120", "(160, "):
        assert literal not in src, literal


# ---------------------------------------------------------------------------
# A few hundred nodes: quick
# ---------------------------------------------------------------------------
def test_a_few_hundred_nodes_is_quick():
    row = [_glsl(f"g{i}", position=[i * 150, 0]) for i in range(300)]   # 598 docked pairs
    stacked = [{"name": f"c{i}", "position": [0, 0], "operators": [_null("n")]}
               for i in range(300)]                                                # one pile
    design = {"operators": row, "containers": stacked}
    t0 = time.perf_counter()
    got = _advice(design)
    took = time.perf_counter() - t0
    assert len(got) == 1, got                       # one line for the top level
    assert "nodes around (0, 0)" in got[0]
    assert len(got[0]) < 1200
    assert took < 1.0, took


# ---------------------------------------------------------------------------
# The whole td_validate stack (KB): the advisory is in the answer's warnings
# ---------------------------------------------------------------------------
def _validate(design):
    from api.validate import build_validation_stack
    _reg, conv, pipeline = build_validation_stack()
    report = pipeline.validate(conv.from_builder(copy.deepcopy(design)), "t")
    return report


@pytest.mark.requires_kb
def test_td_validate_carries_the_advisory_and_stays_valid():
    report = _validate(DESIGN_B)
    assert report.valid
    msgs = [w.message for w in report.get_warnings()]
    assert _advice(DESIGN_B)[0] in msgs, msgs
    assert not report.get_errors()


@pytest.mark.requires_kb
def test_td_validate_says_nothing_new_without_overlap():
    report = _validate(TIDY)
    assert not [w for w in report.get_warnings() if w.code == "NODES_OVERLAP"]
    assert not [w for w in report.get_warnings() if "on top of each other" in w.message]
