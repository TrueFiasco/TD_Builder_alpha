"""Ticket 59, stage 2: td_validate and its checks read a design through ``core/design.py``.

Each test here is one place where a check read a design its own way and so could disagree
with the build (the walker disagreements found in the review of pull request 128, and
the nodes td_validate did not look at), now read through the one reader.

KB-free unless marked.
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
from core import custom_pars, glsl_uniforms, input_limits, item_lists, node_layout, wires  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402


def _builder(tmp_path=None):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    b = ToeBuilderBridge(Path(tmp_path or "."), verbose=False)
    b._collapse = lambda name: None
    return b


def _validate_limits(node, scope=None):
    """td_validate's answer for the shared wire rules (it needs no registry)."""
    return FormatConverter._wire_input_limits(None, node, scope)


# ---------------------------------------------------------------------------
# Input limits: one token, one table of conversion operators
# ---------------------------------------------------------------------------
LIMIT_NODES = [
    ({"name": "m", "type": "math", "family": "CHOP"}, None),
    ({"name": "m", "type": "mathCHOP"}, None),
    ({"name": "m", "type": "CHOP:math"}, None),
    ({"name": "m", "type": "math"}, "audio_in"),        # the family the builder guesses
    ({"name": "l", "type": "level"}, "visual_fx"),
    ({"name": "l", "type": "Level", "family": "top"}, None),
    ({"name": "c", "type": "sopto", "family": "CHOP"}, None),
    ({"name": "g", "type": "glsl_top"}, None),
    ({"name": "x", "type": "nosuchtype", "family": "TOP"}, None),
]


@pytest.mark.parametrize("node,scope", LIMIT_NODES, ids=[f"{n['type']}@{s}" for n, s in LIMIT_NODES])
def test_td_validate_and_the_builder_ask_the_input_limits_with_one_token(node, scope):
    assert _validate_limits(node, scope) == _builder()._input_limits(node, scope)


def test_a_type_with_no_family_is_judged_by_the_family_the_builder_writes():
    # td_validate read the family the node states, found none, and did not judge the node;
    # the builder wrote a Math CHOP and judged that.
    got = _validate_limits({"name": "m", "type": "math"}, "audio_in")
    assert got is not None and got[0] == "mathCHOP"


def test_a_conversion_operator_s_first_wire_without_the_expertise_file(monkeypatch, tmp_path):
    """The builder fell back to a built-in table when the expertise file could not be read;
    td_validate had no fallback and refused the wire the build accepts."""
    import paths
    monkeypatch.setattr(paths, "REPO_ROOT", tmp_path)          # no Agents/expertise there
    monkeypatch.setattr(input_limits, "_conversions", None)
    monkeypatch.setattr(input_limits, "_refs", None)
    assert input_limits.conversion_params() == input_limits.CONVERSION_DEFAULTS
    assert input_limits.reference_param("soptoCHOP") == "sop"
    node = {"name": "c", "type": "sopto", "family": "CHOP"}
    assert _validate_limits(node)[3] == "sop"
    design = {"operators": [{"name": "s", "type": "sphere", "family": "SOP"}, node],
              "connections": [{"from": "s", "to": "c"}]}
    assert wires.design_wire_problems(design, None, _validate_limits) == []


# ---------------------------------------------------------------------------
# Wires: the merged parameters, the connectors the builder finds
# ---------------------------------------------------------------------------
def _render(**geo_ref):
    """A Render TOP (no inputs) wired from the geometry it also names by parameter."""
    return {"operators": [
        {"name": "geo1", "type": "geo", "family": "COMP"},
        dict({"name": "render1", "type": "render", "family": "TOP"}, **geo_ref)],
        "connections": [{"from": "geo1", "to": "render1"}]}


REFERENCES = {
    "parameters": {"parameters": {"geometry": "geo1"}},
    "params": {"params": {"geometry": "geo1"}},
    "an expression": {"expressions": {"geometry": "op('geo1')"}},
    "an expression beside a constant": {"parameters": {"geometry": ""},
                                        "expressions": {"geometry": "op('geo1')"}},
}


@pytest.mark.parametrize("spelling", list(REFERENCES))
def test_a_wire_that_repeats_a_reference_is_not_refused_in_any_spelling(spelling):
    # parameter_names read "parameters" or "params" and no expression, so the same
    # reference written as an expression saw its wire refused.
    design = _render(**REFERENCES[spelling])
    assert wires.design_wire_problems(design, None, _validate_limits) == []
    assert "geo1" in wires.parameter_names(design["operators"][1])


def test_a_reference_set_by_a_listed_expression_counts_too():
    design = _render()
    assert len(wires.design_wire_problems(design, None, _validate_limits)) == 1
    design["expressions"] = [{"operator": "render1", "param": "geometry",
                              "expression": "op('geo1')"}]
    assert wires.design_wire_problems(design, None, _validate_limits) == []


def _numbered(order):
    """A wire to input 0 of a component whose In ops are `a` and `b`; `b` has the lower
    connectorder, given under ``order``'s spelling."""
    return {"operators": [
        {"name": "src", "type": "noise", "family": "TOP"},
        {"name": "other", "type": "noise", "family": "TOP"},
        {"name": "fx", "type": "base", "family": "COMP", "operators": [
            {"name": "a", "type": "in", "family": "TOP"},
            dict({"name": "b", "type": "in", "family": "TOP"}, **order)]}],
        "connections": [{"from": "src", "to": "fx", "to_input": 0},
                        {"from": "other", "to": "fx/b"}]}


@pytest.mark.parametrize("order", [{"parameters": {"connectorder": -1}},
                                   {"params": {"connectorder": -1}},
                                   {"params": {"connectorder": -1}, "parameters": {"cropx": 0}}],
                         ids=["parameters", "params", "params beside parameters"])
def test_input_numbers_follow_connectorder_in_every_spelling(tmp_path, order):
    """Input 0 is In op `b` (connectorder -1), which the second wire also takes: refused,
    by td_validate and by the build, in the same words. With ``params`` beside a
    ``parameters`` that does not set it, connectorder was read as not set."""
    design = _numbered(order)
    found = wires.design_wire_problems(design, None, _validate_limits)
    assert len(found) == 1 and "In op 'b'" in found[0]
    with pytest.raises(ValueError) as refused:
        _builder(tmp_path).build_from_design(copy.deepcopy(design), "p")
    assert found[0] in str(refused.value)


def test_td_validate_lists_a_component_s_connectors_in_connector_order():
    # td_validate sorted In and Out ops by name alone; the builder by connectorder first.
    comp = {"name": "fx", "type": "base", "family": "COMP", "operators": [
        {"name": "in1", "type": "in", "family": "TOP"},
        {"name": "in2", "type": "inCHOP", "parameters": {"connectorder": -1}},
        {"name": "out1", "type": "out", "family": "TOP", "params": {"connectorder": 2}},
        {"name": "out2", "type": "out", "family": "TOP"}]}
    face = FormatConverter._component_interface(None, comp, {"kind": "comp"}, {})
    assert [c["name"] for c in face["inputs"]] == ["in2", "in1"]
    assert [c["family"] for c in face["inputs"]] == ["CHOP", "TOP"]
    assert [c["name"] for c in face["outputs"]] == ["out2", "out1"]


# ---------------------------------------------------------------------------
# The layout planner: the merged parameters decide a docked helper
# ---------------------------------------------------------------------------
def _shader(node=None, **level):
    """A GLSL TOP `g` (the builder docks g_pixel, g_info and g_compute beside it unless the
    design points it at its own DAT), a second one after it, and a DAT to point at."""
    return dict({"operators": [
        dict({"name": "g", "type": "glsl", "family": "TOP"}, **(node or {})),
        {"name": "g2", "type": "glsl", "family": "TOP"},
        {"name": "mine", "type": "text", "family": "DAT"}],
        "connections": [{"from": "g", "to": "g2"}]}, **level)


_LISTED_PIXEL = [{"operator": "g", "param": "pixeldat", "expression": "op('mine')"}]
DOCKS = {
    # case: (the design, is g_pixel docked)
    "nothing set": (_shader(), True),
    "params": (_shader({"params": {"pixeldat": "mine"}}), False),
    "parameters": (_shader({"parameters": {"pixeldat": "mine"}}), False),
    "an expression on the node": (_shader({"expressions": {"pixeldat": "op('mine')"}}), False),
    "an expression listed apart": (_shader(expressions=_LISTED_PIXEL), False),
    "params, emptied by parameters": (_shader({"params": {"pixeldat": "mine"},
                                               "parameters": {"pixeldat": ""}}), True),
}


@pytest.mark.requires_kb          # the builds write a parameter: they read its name in the KB
@pytest.mark.parametrize("case", list(DOCKS))
def test_the_planner_leaves_room_for_the_helpers_the_builder_docks(tmp_path, case):
    """The planner asked its own three keys whether a design sets the parameter a docked
    DAT stands for; the builder asks its merged parameters. They disagreed on an
    expression listed apart and on a value ``parameters`` empties."""
    design, docked = DOCKS[case]
    b = _builder(tmp_path)
    b.build_from_design(copy.deepcopy(design), "p")
    assert ("g_pixel" in b._placed[""]) is docked
    predicted = node_layout.design_layout(design)
    assert {s: list(t.items()) for s, t in predicted.items()} == \
        {s: list(t.items()) for s, t in b._placed.items()}
    assert node_layout.design_layout_findings(design) == \
        [w for w in b.build_warnings if w.startswith("Advisory")]


def test_a_component_operator_without_a_name_is_planned_as_it_is_written(tmp_path):
    design = {"operators": [{"name": "a", "type": "null", "family": "TOP"},
                            {"type": "base", "family": "COMP", "operators": [
                                {"name": "in1", "type": "in", "family": "TOP"}]}]}
    b = _builder(tmp_path)
    b.build_from_design(copy.deepcopy(design), "p")
    assert node_layout.design_layout(design) == b._placed
    assert list(b._placed["container"]) == ["in1"]


def test_the_builder_s_conversion_table_is_the_one_td_validate_reads():
    from meta_agentic.execution import toe_builder_bridge as tbb
    assert tbb.CONVERSION_OP_REQUIRED_PARAMS == input_limits.conversion_params()
    assert tbb.CONVERSION_OP_REQUIRED_PARAMS["CHOP:sopto"]["required"] == "sop"


# ---------------------------------------------------------------------------
# The item-list, custom-parameter and uniform checks: the nodes the builder writes, with
# the parameters it merges and the token it writes
# ---------------------------------------------------------------------------
def _line(**kw):
    """A Line POP with a line break on its first point: one warning, unless the design
    switches ``multiplelinestrips`` on."""
    return dict({"name": "l1", "type": "line", "family": "POP",
                 "parameters": {"pt0linebreak": True}}, **kw)


def _comp(**kids):
    return dict({"name": "c", "type": "base", "family": "COMP"}, **kids)


def _build_warnings(tmp_path, design):
    b = _builder(tmp_path)
    b.build_from_design(copy.deepcopy(design), "p")
    return b.build_warnings


def _refusal(tmp_path, design):
    with pytest.raises(ValueError) as refused:
        _builder(tmp_path).build_from_design(copy.deepcopy(design), "p")
    return str(refused.value)


def _warned(findings):
    return [text for severity, text in findings if severity == "warning"]


def test_an_item_list_is_checked_on_the_nodes_the_builder_writes(tmp_path):
    # Of two child lists the reader takes the first; the check walked "operators" and
    # "children" both, and warned about an operator that is never written. (The build
    # wrote the first list and left the other out without a word; since ticket 78 it
    # refuses the design and names the operator.)
    both = {"operators": [_comp(operators=[_line()], children=[_line(name="never_written")])]}
    found = item_lists.design_item_list_findings(both)
    assert len(found) == 1 and "never_written" not in found[0][1]
    assert "'never_written' would not be built" in _refusal(tmp_path / "both", both)
    # The children of an operator that is not a component are not read at all, and the
    # build refuses them the same way.
    loose = {"operators": [{"name": "n", "type": "null", "family": "TOP", "children": [_line()]}]}
    assert item_lists.design_item_list_findings(loose) == []
    assert "not a component" in _refusal(tmp_path / "loose", loose)


@pytest.mark.parametrize("spelled", ["operators", "network.operators", "children"])
@pytest.mark.parametrize("holder", ["a component operator", "a container"])
def test_an_item_list_inside_a_component_is_checked_in_every_spelling(tmp_path, holder, spelled):
    kids = {"network": {"operators": [_line()]}} if "." in spelled else {spelled: [_line()]}
    design = ({"operators": [_comp(**kids)]} if holder == "a component operator"
              else {"containers": [dict({"name": "c"}, **kids)]})
    found = item_lists.design_item_list_findings(design)
    assert len(found) == 1
    assert _warned(found) == _build_warnings(tmp_path, design)


@pytest.mark.requires_kb          # the build writes the merged expression as a parameter
def test_an_item_list_reads_the_parameters_the_builder_merges(tmp_path):
    # The setting is switched on by an expression listed apart from the operator: the
    # builder merges it in and writes the field; the check did not see it and warned.
    design = {"operators": [_line()], "expressions": [
        {"operator": "l1", "param": "multiplelinestrips", "expression": "1"}]}
    assert item_lists.design_item_list_findings(design) == []
    assert _build_warnings(tmp_path, design) == []


_CTL = {"name": "ctl", "type": "base", "family": "COMP",
        "customPars": [{"name": "Mode", "type": "menu", "menuNames": ["narrow", "wide"]}]}


@pytest.mark.parametrize("spelled", ["parameters", "params"])
def test_a_custom_parameter_value_is_checked_in_every_spelling(tmp_path, spelled):
    # The check read the values under "parameters" only; the build refuses the same bad
    # value under "params".
    design = {"operators": [dict(_CTL, **{spelled: {"Mode": "medium"}})]}
    found = custom_pars.design_custom_par_findings(design)
    assert [s for s, _ in found] == ["error"] and "not one of the menu's names" in found[0][1]
    assert found[0][1] in _refusal(tmp_path, design)


def test_custom_parameters_inside_a_component_under_network_are_checked(tmp_path):
    design = {"operators": [_comp(network={"operators": [
        dict(_CTL, parameters={"Mode": "medium"})]})]}
    found = custom_pars.design_custom_par_findings(design)
    assert [s for s, _ in found] == ["error"]
    assert found[0][1] in _refusal(tmp_path, design)


def test_custom_parameters_have_no_effect_by_the_family_the_builder_writes(tmp_path):
    # No "family" key: the builder writes a Noise TOP all the same, and warns.
    design = {"operators": [{"name": "n1", "type": "noiseTOP", "customPars": [{"name": "Gain"}]}]}
    found = custom_pars.design_custom_par_findings(design)
    assert [s for s, _ in found] == ["warning"] and "no effect" in found[0][1]
    assert any("operator 'n1'" in w and "no effect" in w
               for w in _build_warnings(tmp_path, design))


def test_uniforms_are_judged_by_the_token_the_builder_writes(tmp_path):
    # "glsl_top" with no family is a GLSL TOP to the builder, which refuses a uniform it
    # cannot read; td_validate gives the same refusal.
    design = {"operators": [{"name": "px", "type": "glsl_top", "uniforms": ["uScale"]}]}
    found = glsl_uniforms.design_uniform_findings(design)
    assert [s for s, _ in found] == ["error"]
    assert found[0][1] in _refusal(tmp_path, design)


# ---------------------------------------------------------------------------
# td_validate: the nodes the builder writes, at every depth
# ---------------------------------------------------------------------------
def _written_paths(builder):
    return {"/project1/" + "/".join(p for p in (scope, name) if p)
            for scope, tiles in builder._placed.items() for name, tile in tiles.items()
            if not tile[4]}


def test_the_paths_td_validate_knows_are_the_nodes_the_builder_writes(tmp_path):
    """A wire end is looked up among these paths. They came from a walk of td_validate's
    own, which took the children of an operator that is not a component (`n/loose`
    here): a path the build never makes."""
    from core.format_converter import declared_paths
    design = {"operators": [
        _comp(operators=[_top("a")], children=[_top("never_written")]),
        {"name": "n", "type": "null", "family": "TOP", "children": [_top("loose")]}],
        "containers": [{"name": "box", "network": {
            "operators": [_top("b")],
            "containers": [{"name": "inner", "children": [_top("d")]}]}}]}
    assert declared_paths(design) == {
        "/project1/c", "/project1/c/a", "/project1/n", "/project1/box", "/project1/box/b",
        "/project1/box/inner", "/project1/box/inner/d"}
    # Ticket 78: the build no longer leaves the two unread lists out in silence, it
    # refuses the design and names both operators.
    refusal = _refusal(tmp_path / "refused", design)
    assert "'never_written'" in refusal and "'loose'" in refusal
    # Without them the paths td_validate knows are the nodes written.
    read = copy.deepcopy(design)
    del read["operators"][0]["children"], read["operators"][1]["children"]
    assert declared_paths(read) == declared_paths(design)
    b = _builder(tmp_path / "built")
    b.build_from_design(copy.deepcopy(read), "p")
    assert declared_paths(read) == _written_paths(b)


_NO_SUCH = {"name": "x", "type": "nosuchoperator", "family": "TOP"}
MADE_UP_TYPES = {
    # where the made-up type is: (the design, where the error points)
    "at the top level": ({"operators": [_NO_SUCH]}, "operators[0].type"),
    "in a container": ({"containers": [{"name": "box", "operators": [_NO_SUCH]}]},
                       "/project1/box/x.type"),
    "in a component operator": (
        {"operators": [{"name": "c", "type": "base", "family": "COMP",
                        "network": {"operators": [_NO_SUCH]}}]}, "/project1/c/x.type"),
    "two levels down": (
        {"containers": [{"name": "box", "containers": [
            {"name": "inner", "children": [_NO_SUCH]}]}]}, "/project1/box/inner/x.type"),
    "a container's own type": (
        {"containers": [{"name": "box", "type": "nosuchcomp", "operators": []}]},
        "/project1/box.type"),
}


@pytest.mark.requires_kb
@pytest.mark.parametrize("where", list(MADE_UP_TYPES))
def test_an_operator_type_that_does_not_exist_is_an_error_at_every_depth(where):
    # td_validate looked up the type of a top-level operator only.
    from api.validate import build_validation_stack
    design, location = MADE_UP_TYPES[where]
    _registry, converter, pipeline = build_validation_stack()
    report = pipeline.validate(converter.from_builder(copy.deepcopy(design)), "t")
    found = [e for stage in report.stages for e in stage.errors
             if e.code == "UNKNOWN_OPERATOR_TYPE"]
    assert [e.location for e in found] == [location], [str(e) for e in found]
    assert not report.valid


@pytest.mark.requires_kb
def test_a_real_type_inside_a_component_is_no_finding():
    from api.validate import build_validation_stack
    design = {"operators": [{"name": "c", "type": "base", "family": "COMP", "operators": [
        {"name": "n1", "type": "noise", "family": "TOP"},
        {"name": "g", "type": "glsl_top"},                 # the builder's alias, no family
        {"name": "deep", "type": "container", "children": [
            {"name": "m", "type": "mathCHOP"}]}]}],
        "containers": [{"name": "box", "operators": [{"name": "l", "type": "POP:line"}]}]}
    _registry, converter, pipeline = build_validation_stack()
    report = pipeline.validate(converter.from_builder(copy.deepcopy(design)), "t")
    assert report.valid, [str(e) for stage in report.stages for e in stage.errors]


# ---------------------------------------------------------------------------
# The property: what td_validate checked is what the builder wrote
# ---------------------------------------------------------------------------
def _top(name, **kw):
    return {"name": name, "type": "null", "family": "TOP", **kw}


_FIXTURES = _REPO_ROOT / "tests" / "fixtures"
DESIGNS = {
    "fixture container_wires/comp_to_comp": _FIXTURES / "container_wires" / "containers_wire_comp_to_comp.json",
    "fixture container_wires/inner_ops": _FIXTURES / "container_wires" / "containers_wire_inner_ops.json",
    "fixture design_container_wiring_probe": _FIXTURES / "design_container_wiring_probe.json",
    "children under operators": {"containers": [{"name": "box", "operators": [_top("a")]}]},
    "children under network.operators": {
        "containers": [{"name": "box", "network": {"operators": [_top("a")]}}]},
    "children under children": {"containers": [{"name": "box", "children": [_top("a")]}]},
    "a component operator, each spelling": {"operators": [
        {"name": "c1", "type": "base", "family": "COMP", "operators": [_top("a")]},
        {"name": "c2", "type": "container", "family": "COMP",
         "network": {"operators": [_top("a")]}},
        {"name": "c3", "type": "COMP:geo", "children": [
            {"name": "s", "type": "sphere", "family": "SOP"}]}]},
    # ticket 74: the type spellings whose children the build dropped and td_validate
    # did not look at (the lower-case form is refused at the top level for giving no
    # family, so it is nested here)
    "a component operator, the family as a suffix": {"operators": [
        {"name": "c1", "type": "baseCOMP", "operators": [_top("a")]},
        {"name": "c2", "type": "containerCOMP", "network": {"operators": [_top("a")]}},
        {"name": "c3", "type": "geometryCOMP", "children": [
            {"name": "s", "type": "sphere", "family": "SOP"}]},
        {"name": "c4", "type": "geoCOMP", "operators": [
            {"name": "deep", "type": "baseCOMP", "children": [_top("d")]},
            {"name": "low", "type": "basecomp", "operators": [_top("e")]},
            {"name": "mixed", "type": "containerComp", "network": {"operators": [_top("f")]}}]}]},
    "three levels": {"operators": [_top("a"), {"name": "c", "type": "base", "family": "COMP",
                                               "operators": [_top("b"), _top("b2"), {
                                                   "name": "deep", "type": "container",
                                                   "children": [_top("d")]}],
                                               "connections": [{"from": "b", "to": "b2"}]}],
                     "containers": [{"name": "box", "operators": [_top("e")], "containers": [
                         {"name": "inner", "operators": [_top("f")]}]}]},
    "a helper is docked, not checked": {"operators": [
        {"name": "g", "type": "glsl", "family": "TOP"},
        {"name": "c", "type": "base", "family": "COMP", "operators": [
            {"name": "g", "type": "glsl", "family": "TOP"}]}]},
    "the parent form": {"operators": [
        {"name": "geo1", "type": "geo", "family": "COMP"},
        {"name": "s", "type": "sphere", "family": "SOP", "parent": "geo1"},
        {"name": "n", "type": "noise", "family": "SOP", "parent": "made_up"},
        _top("a")]},
    "the parent form, built as a .toe": {"meta": {"mode": "toe"}, "operators": [
        {"name": "geo1", "type": "geo", "family": "COMP"},
        {"name": "s", "type": "sphere", "family": "SOP", "parent": "geo1"}, _top("a")]},
}


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", list(DESIGNS))
def test_the_operators_td_validate_checked_are_the_operators_the_builder_wrote(tmp_path, case):
    """For each design fixture of the engine tests and each way a design can hold a node:
    the operators the semantic stage checks (the converted top-level ones and
    ``nested_operators``) are the nodes of the built file, helpers the builder docks left
    out. td_validate reads the ``"parent"`` form as the .tox builder does unless the design
    says it is a .toe, so that is the build compared with."""
    import json
    from api.validate import build_validation_stack
    from meta_agentic.execution.tox_builder import ToxBuilder
    design = DESIGNS[case]
    if isinstance(design, Path):
        design = json.loads(design.read_text(encoding="utf-8"))
    as_tox = reader.uses_parent_form(design) and (design.get("meta") or {}).get("mode") != "toe"

    _registry, converter, pipeline = build_validation_stack()
    network = converter.from_builder(copy.deepcopy(design))
    # below the root: a converted top-level operator's path is "/name", a nested
    # operator's "/project1/outer/name"
    root = "/project1/"
    assert all(n["path"].startswith(root) for n in network.nested_operators)
    checked = [op.path.lstrip("/") for op in network.operators] + \
        [n["path"][len(root):] for n in network.nested_operators]
    assert len(checked) == len(set(checked))

    if as_tox:
        b = ToxBuilder(str(tmp_path), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(copy.deepcopy(design), "p")
    else:
        b = _builder(tmp_path)
        b.build_from_design(copy.deepcopy(design), "p")
    written = ["/".join(p for p in (scope, name) if p)
               for scope, tiles in b._placed.items() for name, tile in tiles.items()
               if not tile[4]]                       # tile[4]: the operator it is docked to
    if as_tox:
        # A converted operator keeps the path "/name" also when the .tox builder writes it
        # inside the parent it names: the same operators, compared by name.
        checked, written = ([p.rpartition("/")[2] for p in paths] for paths in (checked, written))
    assert sorted(checked) == sorted(written)
    report = pipeline.validate(network, "t")
    assert report.valid, [str(e) for stage in report.stages for e in stage.errors]
