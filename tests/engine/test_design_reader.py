"""Ticket 59: one reader of a design (``core/design.py``).

td_validate, the checks it shares with the builder, the ``.toe`` builder, the ``.tox``
builder and the layout planner each read a design's keys themselves, and read them a
little differently: one walked both ``operators`` and ``children``, one read ``params``
only, one saw no expression listed at design level. ``core/design.py`` reads a design
once; these tests hold its reading against the builder's, spelling by spelling:

  * the children of a node: ``operators``, ``network.operators``, ``children``, and which
    one counts when a node gives two;
  * the ``"parent"`` form, as the ``.tox`` builder groups it and as the ``.toe`` builder
    (which does not read it) writes it;
  * the parameters of a node: ``params``, ``parameters``, ``expressions``, and the
    expressions listed apart from their operator in each way they can be written;
  * the operator's token;
  * the order the nodes are written in;
  * the design is not changed by reading it;
  * the module loads as ``core.design`` and through the builder's by-file fallback.

KB-free unless marked (a build that writes a parameter reads its name in the KB).
"""
import copy
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import design as reader  # noqa: E402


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


def _written(builder):
    """{scope: [node names in the order written]} of a build, docked helpers left out."""
    return {scope: [n for n, t in tiles.items() if not t[4]]
            for scope, tiles in builder._placed.items()}


def _read(design, tox=False):
    """{scope: [node names in the order written]} as the reader gives them."""
    out = {}
    for node in reader.read(design, as_tox=tox).walk():
        out.setdefault("/".join(node.scope), []).append(node.name)
    return out


def _null(name, **kw):
    return {"name": name, "type": "null", "family": "TOP", **kw}


def _same_nodes(tmp_path, design, tox=False):
    got = _read(design, tox)
    assert got == _written(_build(tmp_path, design, tox))
    return got


# ---------------------------------------------------------------------------
# The children of a node
# ---------------------------------------------------------------------------
CHILD_SPELLINGS = {
    "operators": lambda kids: {"operators": kids},
    "network.operators": lambda kids: {"network": {"operators": kids}},
    "children": lambda kids: {"children": kids},
}


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("spelling", list(CHILD_SPELLINGS))
def test_children_of_a_container_in_each_spelling(tmp_path, spelling, tox):
    design = {"containers": [{"name": "c1", **CHILD_SPELLINGS[spelling]([_null("a"), _null("b")])}]}
    got = _same_nodes(tmp_path, design, tox)
    assert got == {"": ["c1"], "c1": ["a", "b"]}


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("spelling", list(CHILD_SPELLINGS))
def test_children_of_a_component_operator_in_each_spelling(tmp_path, spelling, tox):
    design = {"operators": [{"name": "c1", "type": "base", "family": "COMP",
                             **CHILD_SPELLINGS[spelling]([_null("a"), _null("b")])},
                            _null("z")]}
    got = _same_nodes(tmp_path, design, tox)
    assert got == {"": ["c1", "z"], "c1": ["a", "b"]}


@pytest.mark.parametrize("first,second,read", [
    ("operators", "network.operators", "operators"),
    ("operators", "children", "operators"),
    ("network.operators", "children", "network.operators"),
])
def test_a_node_with_two_child_lists_has_the_children_of_the_first(tmp_path, first, second, read):
    """The reader takes the first list. A build wrote that one and left the other out
    without a word; since ticket 78 it refuses the design and names what it would not
    write."""
    lists = {"operators": [_null("from_operators")],
             "network.operators": [_null("from_network")],
             "children": [_null("from_children")]}
    node = {"name": "c1", "type": "base", "family": "COMP"}
    for spelling in (first, second):
        node.update(CHILD_SPELLINGS[spelling](lists[spelling]))
    design = {"operators": [node]}
    assert _read(design)["c1"] == [lists[read][0]["name"]]
    left_out = lists[second][0]["name"]
    for tox in (False, True):
        with pytest.raises(ValueError, match=f"'{left_out}' would not be built"):
            _build(tmp_path / ("tox" if tox else "toe"), design, tox)


def test_an_empty_first_list_gives_way_to_the_next(tmp_path):
    node = {"name": "c1", "operators": [], "network": {"operators": []},
            "children": [_null("kid")]}
    assert _same_nodes(tmp_path, {"containers": [node]}) == {"": ["c1"], "c1": ["kid"]}


def test_nested_containers_on_the_node_or_under_network(tmp_path):
    design = {"containers": [
        {"name": "outer", "operators": [_null("a")],
         "containers": [{"name": "inner", "network": {
             "operators": [_null("b")],
             "containers": [{"name": "deep", "children": [_null("c")]}]}}]}]}
    got = _same_nodes(tmp_path, design)
    assert got == {"": ["outer"], "outer": ["a", "inner"], "outer/inner": ["b", "deep"],
                   "outer/inner/deep": ["c"]}
    nodes = {n.rel_path: n for n in reader.read(design).walk()}
    assert nodes["outer/inner/deep/c"].path == "project1/outer/inner/deep/c"
    assert nodes["outer/inner/deep/c"].container_path == "project1/outer/inner/deep"


def test_what_is_and_is_not_a_component_with_children(tmp_path):
    kids = [_null("k")]
    design = {"operators": [
        {"name": "by_type", "type": "geo", "operators": kids},
        {"name": "by_family", "type": "anything", "family": "comp", "operators": kids},
        {"name": "by_colon", "type": "COMP:base", "operators": kids},
        {"name": "not_a_comp", "type": "null", "family": "TOP", "operators": kids},
        {"name": "no_children", "type": "base", "family": "COMP"},
        {"name": "placeholder", "type": "base", "family": "COMP", "external_tox": "x.tox",
         "operators": kids},
    ]}
    holds = {n.name: n.holds for n in reader.read(design).top}
    assert holds == {"by_type": True, "by_family": True, "by_colon": True,
                     "not_a_comp": False, "no_children": False, "placeholder": False}
    assert _read(design) == {"": list(holds), "by_type": ["k"], "by_family": ["k"],
                             "by_colon": ["k"]}


def test_a_palette_component_has_no_children_read(tmp_path):
    design = {"containers": [{"name": "pal", "palette": "noSuchThing", "operators": [_null("k")]}],
              "operators": [{"name": "pal2", "type": "base", "family": "COMP",
                             "palette": "noSuchThing", "operators": [_null("k")]}]}
    assert _read(design) == {"": ["pal", "pal2"]}
    assert all(n.is_palette and not n.holds for n in reader.read(design).top)


def test_what_is_not_an_object_is_left_out():
    design = {"operators": [_null("a"), "text", None, 3, [_null("x")]],
              "containers": [None, {"name": "c", "operators": [None, _null("b")]}]}
    assert _read(design) == {"": ["c", "a"], "c": ["b"]}
    assert _read("not a design") == {} == _read({"operators": "nope", "containers": 3})


@pytest.mark.parametrize("operators, said", [
    (["noise1"], r"operators\[0\] is not an object"),
    ([_null("n"), 7], r"operators\[1\] is not an object"),
    ({"name": "a"}, "must be a list of objects")])
def test_a_tox_build_stops_on_an_operator_that_is_not_an_object(tmp_path, operators, said):
    """The reader skips it; the build stops with td_validate's sentence (ticket 213). What
    is no list at all stops where the .tox build groups its operators."""
    with pytest.raises(ValueError, match=said):
        _build(tmp_path, {"operators": operators}, tox=True)


def test_a_design_inside_the_network_design_wrapper():
    design = {"network_design": {"operators": [_null("a")]}}
    assert _read(design) == {"": ["a"]}


def test_names_a_node_does_not_give():
    design = {"operators": [{"type": "null", "family": "TOP"}, _null("b"),
                            {"type": "null", "family": "TOP"}],
              "containers": [{"operators": [{"type": "null", "family": "TOP"}]}]}
    assert _read(design) == {"": ["container", "op0", "b", "op2"], "container": ["op0"]}


def test_a_containers_entry_without_a_name_is_named_as_the_container_writer_names_it(tmp_path):
    design = {"operators": [_null("a")], "containers": [{"type": "base", "family": "COMP",
                                                         "operators": [_null("inside")]}]}
    assert _same_nodes(tmp_path, design) == {"": ["container", "a"], "container": ["inside"]}


# ---------------------------------------------------------------------------
# The "parent" form
# ---------------------------------------------------------------------------
PARENTS = {"operators": [
    _null("a"),
    {"name": "geo1", "type": "geo", "family": "COMP"},
    _null("in1", parent="geo1"), _null("in2", parent="/project1/geo1"),
    _null("k", parent="made_up"),
    _null("z")],
    "containers": [{"name": "c1", "operators": [_null("n")]}]}


def test_the_tox_reading_puts_an_operator_inside_the_parent_it_names(tmp_path):
    got = _same_nodes(tmp_path, PARENTS, tox=True)
    assert got == {"": ["geo1", "made_up", "a", "z", "c1"], "geo1": ["in1", "in2"],
                   "made_up": ["k"], "c1": ["n"]}
    top = {n.name: n for n in reader.read(PARENTS, as_tox=True).top}
    assert top["geo1"].kind == "operator" and top["geo1"].holds
    assert top["made_up"].kind == "parent" and top["made_up"].raw == {}
    assert [c.name for c in top["geo1"].operators] == ["in1", "in2"]


def test_the_toe_reading_does_not_read_parent(tmp_path):
    got = _same_nodes(tmp_path, PARENTS, tox=False)
    assert got == {"": ["c1", "a", "geo1", "in1", "in2", "k", "z"], "c1": ["n"]}


def test_uses_parent_form():
    assert reader.uses_parent_form(PARENTS)
    assert reader.uses_parent_form({"network_design": PARENTS})
    assert not reader.uses_parent_form({"operators": [_null("a")]})
    # only the top level: the .tox builder groups its flat list, nothing deeper
    assert not reader.uses_parent_form(
        {"containers": [{"name": "c", "operators": [_null("a", parent="x")]}]})


def test_a_parent_s_own_child_list_is_not_read_in_the_parent_form(tmp_path):
    """The .tox builder writes a parent of the "parent" form with the operators that name
    it, and no more. It left the parent's own list out without a word; since ticket 78
    it refuses the design and names the operator."""
    design = {"operators": [
        {"name": "geo1", "type": "geo", "family": "COMP", "operators": [_null("own")]},
        _null("named", parent="geo1")]}
    assert _read(design, tox=True) == {"": ["geo1"], "geo1": ["named"]}
    with pytest.raises(ValueError, match="'own'"):
        _build(tmp_path, design, tox=True)


# ---------------------------------------------------------------------------
# The parameters of a node
# ---------------------------------------------------------------------------
def _builder_params(design, name, tox=False):
    """What the builder merges for the node called ``name``."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    b = ToeBuilderBridge(Path("."), verbose=False)
    b._artifact = "p.toe"
    b._sort_expressions(design)
    node = [n for n in reader.read(design, as_tox=tox).walk() if n.name == name][0]
    return b._parameters(node.raw)


PARAM_CASES = {
    "params": ({"params": {"period": 2}}, {"period": 2}),
    "parameters": ({"parameters": {"period": 2}}, {"period": 2}),
    "both, parameters over params": (
        {"params": {"period": 1, "amp": 3}, "parameters": {"period": 2}},
        {"period": 2, "amp": 3}),
    "expressions": ({"expressions": {"tx": "absTime.seconds"}},
                    {"tx": {"expr": "absTime.seconds", "value": 0}}),
    "an expression beside a constant": (
        {"parameters": {"tx": 5}, "expressions": {"tx": "absTime.seconds"}},
        {"tx": {"expr": "absTime.seconds", "value": 5}}),
    "an expression over a value object": (
        {"params": {"tx": {"value": 5, "mode": "constant"}}, "expressions": {"tx": "me.digits"}},
        {"tx": {"value": 5, "mode": "constant", "expr": "me.digits"}}),
    "none": ({}, {}),
    "empty objects": ({"params": {}, "parameters": None, "expressions": {}}, {}),
    "a list of expressions is read as listed, not as the node's own": (
        {"parameters": {"a": 1}, "expressions": []}, {"a": 1}),
}


@pytest.mark.parametrize("case", list(PARAM_CASES))
def test_parameters_in_each_spelling(case):
    given, want = PARAM_CASES[case]
    design = {"operators": [dict(_null("n1"), **copy.deepcopy(given))]}
    node = reader.read(design).top[0]
    assert node.params == want
    assert node.params == _builder_params(design, "n1")
    assert reader.merged_params(design["operators"][0]) == want


LISTED = {
    "operator and param": [{"operator": "viz/level1", "param": "opacity", "expression": "1+1"}],
    "op and parameter": [{"op": "viz/level1", "parameter": "opacity", "expr": "1+1"}],
    "one parameter path": [{"parameter": "viz/level1/opacity", "expression": "1+1"}],
    "with the root in front": [{"operator": "project1/viz/level1", "param": "opacity",
                                "expression": "1+1"}],
    "an object at design level": {"viz/level1/opacity": "1+1"},
}


def _viz(**level):
    return {"containers": [{"name": "viz", "operators": [
        dict({"name": "level1", "type": "level", "family": "TOP"}, **level)]}]}


@pytest.mark.parametrize("case", list(LISTED))
def test_an_expression_listed_at_design_level_reaches_its_operator(case):
    design = dict(_viz(parameters={"opacity": 0.5}), expressions=copy.deepcopy(LISTED[case]))
    got = reader.read(design)
    node = got.node_of(design["containers"][0]["operators"][0])
    assert node.listed == {"opacity": "1+1"}
    assert node.params == {"opacity": {"expr": "1+1", "value": 0.5}}
    assert node.params == _builder_params(design, "level1")
    assert got.problems == []


def test_an_expression_listed_on_a_container_speaks_of_that_container():
    design = _viz()
    design["containers"][0]["expressions"] = [
        {"operator": "level1", "param": "opacity", "expression": "1+1"},
        {"param": "w", "expression": "me.digits"}]
    got = reader.read(design)
    viz = got.top[0]
    assert viz.operators[0].params == {"opacity": {"expr": "1+1", "value": 0}}
    assert viz.params == {"w": {"expr": "me.digits", "value": 0}}
    assert viz.params == _builder_params(design, "viz")
    assert got.problems == []


def test_a_listed_expression_for_an_operator_in_the_parent_form():
    design = {"operators": [{"name": "geo1", "type": "geo", "family": "COMP"},
                            _null("in1", parent="geo1")],
              "expressions": [{"operator": "geo1/in1", "param": "opacity", "expression": "1"},
                              {"operator": "in1", "param": "gamma", "expression": "2"}]}
    node = reader.read(design, as_tox=True).node_of(design["operators"][1])
    assert node.listed == {"opacity": "1", "gamma": "2"}
    assert node.params == _builder_params(design, "in1", tox=True)


def test_a_listed_expression_that_reaches_nothing_is_a_problem_not_an_error():
    design = dict(_viz(), expressions=[
        {"operator": "viz/nobody", "param": "opacity", "expression": "1"},
        {"operator": "viz/level1"}, "text"])
    got = reader.read(design)
    assert len(got.problems) == 3
    assert "no operator of the design has that path" in got.problems[0]
    assert "it cannot be read" in got.problems[1] and "it cannot be read" in got.problems[2]
    assert got.top[0].operators[0].params == {}


def test_parameters_that_are_not_an_object_raise_the_builds_sentence():
    bad = {"operators": [dict(_null("n1"), parameters=[1, 2])]}
    node = reader.read(bad).top[0]
    with pytest.raises(ValueError, match="\"parameters\" must be an object of parameter names"):
        node.params
    assert node.params_or_none() is None
    with pytest.raises(ValueError, match="'n1'"):
        _builder_params(bad, "n1")


def test_a_parameter_set_is_a_copy():
    design = {"operators": [dict(_null("n1"), parameters={"a": 1})]}
    node = reader.read(design).top[0]
    got = node.params
    got["a"] = 99
    got["new"] = 1
    assert design["operators"][0]["parameters"] == {"a": 1} and node.params == {"a": 1}


# ---------------------------------------------------------------------------
# The operator's token
# ---------------------------------------------------------------------------
TOKENS = [
    ({"type": "noise", "family": "CHOP"}, "CHOP:noise"),
    ({"type": "CHOP:noise"}, "CHOP:noise"),
    ({"type": "noiseCHOP"}, "CHOP:noise"),
    ({"type": "glsl_top"}, "TOP:glsl"),
    ({"type": "glsl", "family": "top"}, "TOP:glsl"),
    ({"type": "pointgenerator", "family": "POP"}, "POP:pointgen"),
    ({}, "CHOP:null"),          # no type at all: "null", and the first family that has one
]


@pytest.mark.parametrize("spelled,want", TOKENS, ids=[str(s) for s, _ in TOKENS])
def test_the_token_is_the_one_the_builder_writes(tmp_path, spelled, want):
    design = {"operators": [dict({"name": "n1", "position": [0, 0]}, **spelled)]}
    node = reader.read(design).top[0]
    assert node.token == want
    _build(tmp_path, design)
    first = (tmp_path / "p.toe.dir/project1/n1.n").read_text(encoding="utf-8").splitlines()[0]
    assert first == want


def test_a_word_one_family_has_and_a_container_s_own_token(tmp_path, monkeypatch):
    """``timer`` is the Timer CHOP because the KB has it in one family (ticket 257; it was
    a CHOP by the name "audio_in", which decides nothing now). A KB of that one operator."""
    from core import op_types
    monkeypatch.setattr(op_types, "_BUILD_TOKEN_INDEX", {("CHOP", "timer"): "CHOP:timer"})
    design = {"containers": [
        {"name": "audio_in", "operators": [{"name": "t1", "type": "timer"}]},
        {"name": "g", "type": "geometry", "family": "COMP", "operators": [_null("k")]}]}
    nodes = {n.rel_path: n for n in reader.read(design).walk()}
    assert nodes["audio_in/t1"].token == "CHOP:timer"
    assert nodes["audio_in"].token == "COMP:container"       # no type: a plain container
    assert nodes["g"].token == "COMP:geo"
    _build(tmp_path, design)
    for rel, node in nodes.items():
        first = (tmp_path / f"p.toe.dir/project1/{rel}.n").read_text(encoding="utf-8")
        assert first.splitlines()[0] == node.token, rel


def test_a_type_that_is_not_text_gives_no_token_and_does_not_raise():
    assert reader.read({"operators": [{"name": "n", "type": 5}]}).top[0].token == ""


# ---------------------------------------------------------------------------
# Order, lookup, and the design is left as it was
# ---------------------------------------------------------------------------
BIG = {
    "operators": [
        _null("a", parameters={"opacity": 1}),
        {"name": "comp1", "type": "base", "family": "COMP",
         "children": [_null("c1a"), _null("c1b"),
                      {"name": "deep", "type": "container",
                       "network": {"operators": [_null("d1")]}}],
         "connections": [{"from": "c1a", "to": "c1b"}]},
        _null("p1", parent="comp2"),
        {"name": "g1", "type": "glsl_top", "expressions": {"resolutionw": "me.digits"}},
    ],
    "containers": [{"name": "box", "params": {"w": 10}, "operators": [_null("b1")],
                    "containers": [{"name": "inner", "operators": [_null("i1")]}],
                    "expressions": [{"operator": "b1", "param": "opacity", "expression": "1"}]}],
    "connections": [{"from": "a", "to": "g1"}],
    "expressions": [{"operator": "a", "param": "gamma", "expression": "2"}],
}


@pytest.mark.requires_kb          # the build writes parameters: it reads their names in the KB
@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_the_nodes_come_in_the_order_the_builder_writes_them(tmp_path, tox):
    got = _same_nodes(tmp_path, BIG, tox)
    if tox:
        assert got[""] == ["comp2", "a", "comp1", "g1", "box"] and got["comp2"] == ["p1"]
    else:
        assert got[""] == ["box", "a", "comp1", "p1", "g1"]
    assert got["comp1"] == ["c1a", "c1b", "deep"] and got["comp1/deep"] == ["d1"]
    assert got["box"] == ["b1", "inner"] and got["box/inner"] == ["i1"]


def test_design_order_puts_the_top_level_operators_first():
    got = [n.rel_path for n in reader.read(BIG).in_design_order()]
    assert got == ["a", "comp1", "comp1/c1a", "comp1/c1b", "comp1/deep", "comp1/deep/d1",
                   "p1", "g1", "box", "box/b1", "box/inner", "box/inner/i1"]
    tox = reader.read(BIG, as_tox=True)
    assert list(tox.in_design_order()) == list(tox.walk())


CONNECTORS = {"name": "fx", "type": "base", "family": "COMP", "operators": [
    {"name": "in10", "type": "in", "family": "TOP"},
    {"name": "in2", "type": "inTOP"},
    {"name": "late", "type": "TOP:in", "parameters": {"connectorder": 5}},
    {"name": "early", "type": "in", "family": "CHOP", "params": {"connectorder": -1}},
    {"name": "by_expr", "type": "in", "family": "TOP", "parameters": {"connectorder": 9},
     "expressions": {"connectorder": "me.digits"}},
    {"name": "out1", "type": "out", "family": "TOP"},
    {"name": "null1", "type": "null", "family": "TOP"},
    {"name": "inner", "type": "base", "family": "COMP",
     "operators": [{"name": "in1", "type": "in", "family": "TOP"}]},
    {"name": "pal", "type": "in", "family": "TOP", "palette": "x"},
]}


def test_the_connectors_of_a_component_in_connector_order():
    ins, outs = reader.connectors(CONNECTORS)
    # the constant connectorder first (0 when not set or set by an expression), then the
    # name in natural order
    assert [e["name"] for e in ins] == ["early", "by_expr", "in2", "in10", "late"]
    assert [e["family"] for e in ins] == ["CHOP", "TOP", "TOP", "TOP", "TOP"]
    assert [e["name"] for e in outs] == ["out1"]


@pytest.mark.requires_kb          # the build writes connectorder
def test_the_builder_orders_a_component_s_connectors_the_same(tmp_path):
    design = copy.deepcopy(CONNECTORS)
    del design["operators"][-1]                      # no palette placeholder in a build
    b = _build(tmp_path, {"operators": [design]})
    entry = b.design_comp_by_rel["fx"]
    assert entry["in_names"] == [e["name"] for e in reader.connectors(design)[0]]
    assert entry["out_names"] == ["out1"]


def test_a_listed_expression_on_connectorder_counts_as_not_set():
    comp = {"name": "fx", "operators": [
        {"name": "b", "type": "in", "family": "TOP", "parameters": {"connectorder": 3}},
        {"name": "a", "type": "in", "family": "TOP", "parameters": {"connectorder": 7}}]}
    design = {"containers": [comp], "expressions": [
        {"operator": "fx/a", "param": "connectorder", "expression": "1"}]}
    listed = reader.listed_expressions(design)[0]
    assert [e["name"] for e in reader.connectors(comp)[0]] == ["b", "a"]
    assert [e["name"] for e in reader.connectors(comp, listed)[0]] == ["a", "b"]


def test_wires_stay_with_the_node_that_lists_them():
    got = reader.read(BIG)
    assert got.connections == [{"from": "a", "to": "g1"}]
    assert got.node_of(BIG["operators"][1]).connections == [{"from": "c1a", "to": "c1b"}]


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_reading_a_design_does_not_change_it(tox):
    design = copy.deepcopy(BIG)
    got = reader.read(design, as_tox=tox)
    for node in got.walk():
        node.params, node.token, node.listed, node.path, node.is_container
    reader.listed_expressions(design)
    assert design == BIG


@pytest.mark.requires_kb          # the build writes parameters
@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
def test_building_a_design_does_not_change_it(tmp_path, tox):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    design = copy.deepcopy(BIG)
    if tox:
        b = ToxBuilder(str(tmp_path), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(design, "p")
    else:
        b = ToeBuilderBridge(Path(tmp_path), verbose=False)
        b._collapse = lambda name: None
        b.build_from_design(design, "p")
    assert design == BIG


def test_every_node_is_found_by_the_object_it_was_read_from():
    got = reader.read(BIG)
    for node in got.walk():
        if node.kind != "parent":
            assert got.node_of(node.raw) is node
    assert got.node_of({"name": "a"}) is None
    scopes = got.scopes()
    assert [n.name for n in scopes[("box",)]] == ["b1", "inner"]


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------
def test_the_rules_other_modules_offer_are_this_module_s():
    from core import node_layout, wires
    assert wires.scope_parts is reader.children
    assert wires.is_comp_with_children is reader.is_comp_with_children
    assert wires.COMP_TYPES is reader.COMP_TYPES
    assert wires.natural_key is reader.natural_key
    assert node_layout.parent_groups(PARENTS) == reader.parent_groups(PARENTS)
    assert node_layout.uses_parent_form(PARENTS) is True
    assert node_layout.uses_parent_form({"operators": [_null("a")]}) is False


def test_the_module_loads_through_the_builders_by_file_fallback(monkeypatch):
    from meta_agentic.execution import toe_builder_bridge as tbb
    saved = {k: sys.modules.pop(k) for k in list(sys.modules) if k.startswith("td_builder_")}
    try:
        real = tbb.importlib.import_module

        def no_core(name, package=None):      # another package called "core" is in the way
            if name.startswith("core."):
                raise ImportError(name)
            return real(name, package)
        monkeypatch.setattr(tbb.importlib, "import_module", no_core)
        by_file = tbb._import_engine_core("design", "read")
        assert by_file.__name__ == "td_builder_core.design" and by_file is not reader
        assert {"/".join(n.scope + (n.name,)): n.token for n in by_file.read(BIG).walk()} == \
            {n.rel_path: n.token for n in reader.read(BIG).walk()}
        layout = tbb._import_engine_core("node_layout", "auto_positions")
        assert layout._sibling("design") is by_file
    finally:
        for k in [k for k in sys.modules if k.startswith("td_builder_")]:
            del sys.modules[k]
        sys.modules.update(saved)
