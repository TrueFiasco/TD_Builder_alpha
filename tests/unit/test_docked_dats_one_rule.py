"""Ticket 337: the live side places docked DATs as the offline build does.

``place()`` in the webserver component (``create_td_node`` with a position, and the helper in
scripts) has the rule in a copy of its own, ``MCP/td-webserver/modules/utils/docked.py``: the
engine cannot be imported inside TouchDesigner. These tests hold the copy to
``MCP/engine/core/node_layout.py`` for every operator that docks a DAT, with stand-ins that
have the sizes, the order and the switches read in TouchDesigner 2025.33550
(``tests/docked_readings.py``). They also hold what the client says about it.
"""
import importlib.util
import inspect
import itertools
import os
import sys
import types

import pytest
from docked_readings import ROWS, TEN, follow, host, moved, tiles

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


if _MODULES not in sys.path:
    sys.path.append(_MODULES)
docked = _load(os.path.join(_MODULES, "utils", "docked.py"), "td_webserver_docked_undertest")
layout = _load(os.path.join(_REPO_ROOT, "MCP", "engine", "core", "node_layout.py"),
               "node_layout_beside_the_component")
live = _load(os.path.join(_REPO_ROOT, "MCP", "live_client", "td_live_client.py"),
             "td_live_client_docked")
EACH = pytest.mark.parametrize("token", list(TEN))


def _row(one) -> tuple:
    """The suffixes of the DATs by their place."""
    return tuple(d.name[len(one.name):] for d in sorted(one.docked, key=lambda d: d.nodeX))


def test_the_numbers_and_the_words_are_the_engines():
    for name in ("TILE_W", "TILE_H", "DOCK_GAP", "DOCK_KINDS", "DOCK_STAGES"):
        assert getattr(docked, name) == getattr(layout, name), name
    kinds = ["DAT:text", "DAT:table", "DAT:info", "CHOP:info", "DAT:dmxmap", ""]
    links = [*layout.DOCK_STAGES, "callbacks", None]
    for case in itertools.product(kinds, links, (True, False), (True, False), ("_a", "_b")):
        assert docked.dock_rank(*case) == layout.dock_rank(*case), case
    sizes = [(130, 90), (160, 130), (400, 300)]
    assert docked.docked_places((5, -7), sizes) == layout.docked_places([5, -7], sizes)
    assert list(inspect.signature(docked.dock_rank).parameters) == \
        list(inspect.signature(layout.dock_rank).parameters)


@EACH
def test_made_live_and_built_end_with_the_same_dat_in_the_same_place(token):
    """``op.docked`` comes in another order from a built file: every order gives one row."""
    was = TEN[token]
    for order in itertools.permutations(range(len(was.docked))):
        one = docked.place(host(token, order=order), 300, 40)
        assert (one.nodeX, one.nodeY) == (300, 40) and _row(one) == was.row
        w, h = was.made
        assert [(d.nodeX, d.nodeY) for d in sorted(one.docked, key=lambda d: d.nodeX)] == \
            [(300 + (w + 30) * i, 40 - h - 30) for i in range(len(was.row))]
        assert layout.overlap_groups(tiles(one)) == []


@EACH
def test_place_on_a_built_operator_moves_nothing_within_the_group(token):
    """A built file has 130 x 90 tiles: ``place()`` where the build put the operator leaves
    every DAT where it is: with all its DATs, and without those a build leaves out."""
    suffixes = {s[0] for s in TEN[token].docked}
    if {s["suffix"] for s in layout.load_docked_specs().get(token, ())} != suffixes:
        pytest.skip("KB/docked_dats.json is not there")
    left_out = {"TOP:glsl": {"_compute"}, "TOP:glslmulti": {"_compute"},
                "POP:glslcopy": {"_primCompute", "_vertCompute"}}.get(token, set())
    for keep, without in ((True, set()), (False, left_out)):
        built = layout.design_layout({"operators": [
            {"name": "h1", "type": token.split(":")[1], "family": token.split(":")[0],
             "position": [300, 40], "keep_helpers": keep}]})[""]
        assert set(built) == {"h1", *(f"h1{s}" for s in suffixes - without)}
        assert tiles(docked.place(host(token, size=(130, 90), without=without), 300, 40)) == built


@EACH
def test_a_dat_that_is_not_there_leaves_no_gap(token):
    was = TEN[token]
    for suffix, *_ in was.docked:
        one = docked.place(host(token, without=(suffix,)), 0, 0)
        assert _row(one) == tuple(s for s in was.row if s != suffix)
        assert min(d.nodeX for d in one.docked) == 0


@pytest.mark.parametrize("token", ["TOP:glsl", "TOP:glslmulti"])
def test_in_mode_compute_the_compute_dat_is_first(token):
    assert _row(docked.place(host(token, mode="compute"), 0, 0)) == \
        ("_compute", "_pixel", "_info")
    assert _row(docked.place(host(token, mode="compute", without=("_pixel",)), 0, 0)) == \
        ("_compute", "_info")


def test_a_dat_made_larger_pushes_the_next_one_on():
    one = host("TOP:glsl")
    one.docked[1].nodeWidth, one.docked[1].nodeHeight = 400, 300          # the pixel DAT
    docked.place(one, 0, 0)
    assert [(d.name, d.nodeX, d.nodeY) for d in docked.in_order(one)] == [
        ("h1_pixel", 0, -330), ("h1_info", 430, -120), ("h1_compute", 590, -120)]
    assert layout.overlap_groups(tiles(one)) == []


def test_an_operator_that_says_little_is_placed_all_the_same():
    """No docked DAT, or DATs whose size, kind and switch cannot be read."""
    class Bare:
        nodeX = nodeY = 0

    one = Bare()
    assert docked.place(one, 5, 6) is one and (one.nodeX, one.nodeY) == (5, 6)
    assert docked.places(one) == []
    one.docked = [Bare(), Bare()]
    docked.place(one, 0, 0)
    assert [(d.nodeX, d.nodeY) for d in one.docked] == [(0, -120), (160, -120)]


# ---------------------------------------------------------------------------
# What the client says
# ---------------------------------------------------------------------------
def _created(token, x=0, y=0, **more):
    one = docked.place(host(token), x, y)
    return {"name": "h1", "path": "/project1/h1", "type": TEN[token].optype, "nodeX": x,
            "nodeY": y, "placed": True, "dockedPlaces": docked.places(one), **more}


@EACH
def test_the_answer_of_create_names_the_places_and_the_next_free_one(token):
    text = live._docked_places_note(_created(token, 100, 0))
    w, h = TEN[token].made
    places = [f"h1{s} ({100 + (w + 30) * i}, {-h - 30}" for i, s in enumerate(TEN[token].row)]
    assert [text.index(p) for p in places] == sorted(text.index(p) for p in places)
    hidden = [s for s, _t, shown, _l in TEN[token].docked if not shown]
    assert text.count(", hidden)") == len(hidden)
    free = (w + 30) * len(places)
    assert text.endswith(f"from nodeX {100 + free} on.")
    second = docked.place(host(token, "h2"), 100 + free, 0)
    assert layout.overlap_groups(tiles(docked.place(host(token), 100, 0), second)) == []


def test_one_docked_dat_needs_no_word_about_the_next_operator():
    node = _created("POP:glsl")
    node["dockedPlaces"] = node["dockedPlaces"][:1]
    assert live._docked_places_note(node) == "\nDocked DATs: h1_compute (0, -120)."
    assert live._docked_places_note({**node, "dockedPlaces": []}) == ""


def _older_places(one, x, y):
    """``place()`` of a component before 1.28.0."""
    one.nodeX, one.nodeY = x, y
    for i, child in enumerate(one.docked):
        child.nodeX, child.nodeY = x + i * 160, y - 120
    return one


@EACH
def test_an_older_component_is_named_where_it_places_them_otherwise(token):
    older = {**_created(token)}
    del older["dockedPlaces"]
    note = live._docked_places_note(older)
    differs = tiles(_older_places(host(token), 0, 0)) != tiles(docked.place(host(token), 0, 0))
    assert differs == (TEN[token].optype in live._DOCKED_OTHERWISE)
    assert ("before 1.28.0" in note) == differs
    assert live._docked_places_note({**older, "placed": False}) == ""


def _capture(token, *hosts, scope="/p") -> list:
    """The nodes ``capture_network_layout`` sends for these operators."""
    return [{"name": n, "path": f"{scope}/{n}", "parent": scope, "x": t[0], "y": t[1], "w": t[2],
             "h": t[3], "docked_to": t[4], "type": "textDAT" if t[4] else TEN[token].optype}
            for n, t in tiles(*hosts).items()]


def _said(nodes) -> str:
    return "\n".join(live._overlap_lines(nodes))


@EACH
def test_the_layout_answer_names_two_150_apart_and_what_clears_them(token):
    def said(step):
        return _said(_capture(token, docked.place(host(token, "h1"), 0, 0),
                              docked.place(host(token, "h2"), step, 0)))
    far = (TEN[token].made[0] + 30) * len(TEN[token].docked)
    assert "(docked to h1)" in said(150) and f"'h2' {far} to the right of 'h1'" in said(150)
    assert "place(op(" in said(150)
    assert said(far) == ""


def test_a_dat_on_its_own_operator_is_answered_with_place():
    """What an older component left behind at a GLSL COMP."""
    text = _said(_capture("COMP:glsl", _older_places(host("COMP:glsl"), 0, 0)))
    assert "'h1_pixel' (docked to h1)" in text and "place(op(" in text
    assert "What clears them" not in text


@EACH
def test_place_is_no_promise_where_an_older_component_does_not_keep_it(token):
    """The layout reply does not say which component sent it, so the sentence names the version.
    Read live with 1.27.0: at these two ``place()`` puts the first DAT on its own operator."""
    text = _said(_capture(token, docked.place(host(token, "h1"), 0, 0),
                          docked.place(host(token, "h2"), 150, 0)))
    older = tiles(_older_places(host(token, "h1"), 0, 0))
    on_its_own = any("h1" in group for group in layout.overlap_groups(older))
    assert on_its_own == (token in ("COMP:glsl", "COMP:engine"))
    assert ("before 1.28.0" in text) == on_its_own
    if on_its_own:
        assert "first one lies on the operator" in text and "mcp_webserver_base.tox" in text
        assert "get_td_info" in text


def test_other_overlaps_beside_such_an_operator_say_nothing_about_it():
    """Two GLSL TOPs overlap; a GLSL COMP stands clear of them."""
    nodes = _capture("TOP:glsl", docked.place(host("TOP:glsl", "h1"), 0, 0),
                     docked.place(host("TOP:glsl", "h2"), 150, 0))
    nodes += _capture("COMP:glsl", docked.place(host("COMP:glsl", "c1"), 0, 5000))
    text = _said(nodes)
    assert "What clears them" in text and "before 1.28.0" not in text


def test_the_layout_answer_clears_a_row_of_eight_in_one_step():
    text = _said(_capture("TOP:glsl", *(docked.place(host("TOP:glsl", f"h{i}"), 150 * i, 0)
                                        for i in range(1, 9))))
    row = ", ".join(f"'h{i}'" for i in range(1, 9))
    assert (f"What clears them: the row ({row}) each 480 to the right of the one before; or "
            "another row.") in text


@pytest.mark.parametrize("case", list(ROWS))
def test_the_rows_on_which_the_live_advice_failed(case):
    """Followed word by word: the operators moved with ``place()``, their DATs with them."""
    row = [docked.place(host("TOP:glsl", name, without=("_compute",) * (kind == "p")), x, 0)
           if kind != "n" else
           types.SimpleNamespace(name=name, nodeX=x, nodeY=0, nodeWidth=130, nodeHeight=90,
                                 docked=[]) for kind, name, x in ROWS[case]]
    at = follow({one.name: one.nodeX for one in row}, _said(_capture("TOP:glsl", *row)))
    for one in row:
        docked.place(one, at[one.name], 0)
    after = tiles(*row)
    assert layout.overlap_groups(after) == [] == live._overlap_lines(_capture("TOP:glsl", *row))
    assert [one.name for one in sorted(row, key=lambda one: one.nodeX)] == \
        [name for _k, name, _x in ROWS[case]]
    assert after == moved(after, at)


@pytest.mark.parametrize("role, menu", [("_primCompute", "primcomputemethod"),
                                        ("_vertCompute", "vertcomputemethod")])
def test_place_keeps_the_row_of_a_built_glsl_copy_pop(role, menu):
    """A build shows the DAT of a method on Custom Shader (ticket 337) and puts it before the
    Info DAT. ``place()`` goes by what is shown, so it leaves that row as it is. One made live
    hides the DAT, and has it last."""
    design = {"operators": [{"name": "h1", "type": "glslcopy", "family": "POP",
                             "parameters": {menu: "custom"}, "position": [0, 0]}]}
    built = {n: t[:2] for n, t in layout.design_layout(design)[""].items()}
    other = "_vertCompute" if role == "_primCompute" else "_primCompute"
    one = host("POP:glslcopy", without=(other,))
    (dat,) = [d for d in one.docked if d.name.endswith(role)]
    dat.showDocked = True
    docked.place(one, 0, 0)
    assert {n: t[:2] for n, t in tiles(one).items()} == built
    assert built["h1" + role][0] < built["h1_info"][0]
    dat.showDocked = False
    docked.place(one, 0, 0)
    assert dat.nodeX == max(d.nodeX for d in one.docked) != built[dat.name][0]


def test_steps_in_two_components_say_where():
    pair = [docked.place(host("TOP:glsl", f"h{i}"), 150 * i, 0) for i in (1, 2)]
    text = _said(_capture("TOP:glsl", *pair) + _capture("TOP:glsl", *pair, scope="/p/c"))
    assert ("What clears them in `/p`: 'h2' 480 to the right of 'h1'; or another row. What clears "
            "them in `/p/c`: 'h2' 480 to the right of 'h1'; or another row.") in text


def test_the_layout_answer_says_that_hidden_dats_count():
    text = _said(_capture("TOP:glsl", *(docked.place(host("TOP:glsl", f"h{i}"), 150 * i, 0)
                                        for i in (1, 2))))
    assert "Docked DATs, hidden ones too, lie in a row under their operator." in text
