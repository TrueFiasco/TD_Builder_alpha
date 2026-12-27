"""Ticket 219: an operator named in a parameter that is not there is said, by both tools.

``"material": "../mat1"`` on a Geometry COMP beside ``mat1`` finds nothing in TouchDesigner,
and the object renders in the default grey: td_validate said valid, the build said SUCCESS,
TouchDesigner had no error and no warning. Read on TouchDesigner 2025.33550 (24 December
2026, 25 cases, the network below): a name is looked up in the network the operator stands
in, ``../`` goes one network up from there, ``./`` is the operator itself; the same for a
component and for an operator without an inside.

``core/op_paths.py`` holds that rule (``finds``) and the warning. ``design_parts.settle``
works the warnings out for td_validate and both builders, so the three say one sentence:
a warning, never a refusal. Nothing is said where the design cannot tell: an expression, a
pattern, a path above a ``.tox``, the inside of a palette component, an ``external_tox``,
a clone or a component that lists no children, a parameter that takes a file or a name as
well, a parameter the KB does not give as an operator, or no KB at all.
"""
import asyncio
import contextlib
import copy
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import design_parts  # noqa: E402
from core import menu_index  # noqa: E402
from core import op_paths  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402

# ---------------------------------------------------------------------------
# The rule, row by row as it was read in TouchDesigner
# ---------------------------------------------------------------------------
# /tdb219 holds mat1, noise1, sel1, geo1 and inner; inner holds n_in and sel2.
NETWORK = {("tdb219",), ("tdb219", "mat1"), ("tdb219", "noise1"), ("tdb219", "sel1"),
           ("tdb219", "geo1"), ("tdb219", "inner"), ("tdb219", "inner", "n_in"),
           ("tdb219", "inner", "sel2")}
GEO1, SEL1, SEL2 = ("tdb219", "geo1"), ("tdb219", "sel1"), ("tdb219", "inner", "sel2")
MAT1, NOISE1, N_IN = ("tdb219", "mat1"), ("tdb219", "noise1"), ("tdb219", "inner", "n_in")

# (operator, text, what TouchDesigner found: an operator, or None for nothing)
READ_IN_TOUCHDESIGNER = [
    (GEO1, "mat1", MAT1),
    (GEO1, "./mat1", None),
    (GEO1, "../mat1", None),
    (GEO1, "./../mat1", MAT1),
    (GEO1, "../tdb219/mat1", MAT1),
    (GEO1, "/tdb219/mat1", MAT1),
    (SEL1, "noise1", NOISE1),
    (SEL1, "./noise1", None),
    (SEL1, "../noise1", None),
    (SEL1, "./inner/n_in", None),
    (SEL1, "./../noise1", NOISE1),
    (SEL1, "inner/n_in", N_IN),
    (SEL2, "noise1", None),
    (SEL2, "./../noise1", None),
    (SEL2, "../noise1", NOISE1),
    (SEL2, "./../../noise1", NOISE1),
    (SEL2, "n_in", N_IN),
    (SEL2, "../inner/n_in", N_IN),
]


@pytest.mark.parametrize("at,text,found", READ_IN_TOUCHDESIGNER,
                         ids=[f"{'/'.join(a[1:])}:{t}" for a, t, _ in READ_IN_TOUCHDESIGNER])
def test_a_text_finds_what_touchdesigner_found(at, text, found):
    target = op_paths.finds(at, text)
    assert (target if target in NETWORK else None) == found


@pytest.mark.parametrize("at", [GEO1, SEL1, SEL2])
@pytest.mark.parametrize("target", [MAT1, NOISE1, N_IN, GEO1, ("tdb219", "inner")])
def test_the_text_given_back_finds_the_operator(at, target):
    assert op_paths.finds(at, op_paths.text_for(at, target)) == target


def test_the_text_given_back_is_the_short_one():
    assert op_paths.text_for(GEO1, MAT1) == "mat1"
    assert op_paths.text_for(SEL2, NOISE1) == "../noise1"
    assert op_paths.text_for(SEL1, N_IN) == "inner/n_in"
    # a component's own child, as Derivative's example files write it (Button COMP top ./bg)
    assert op_paths.text_for(GEO1, GEO1 + ("instdata",)) == "./instdata"


def test_a_text_above_the_root_finds_nothing():
    assert op_paths.finds(("project1", "geo1"), "../../mat1") is None


# ---------------------------------------------------------------------------
# The warning, from a design (no KB: a stand-in index says which parameters take an operator)
# ---------------------------------------------------------------------------
TAKE_AN_OPERATOR = {
    "COMP:geo": ["material", "instanceop"],
    "COMP:base": ["opviewer"],
    "TOP:select": ["top"],
    "TOP:glsl": ["pixeldat", "computedat"],
    "TOP:render": ["geometry", "camera", "lights"],
    "SOP:lsystem": ["colormap"],
}
STAND_IN = {"operators": [
    {"name": token, "family": token.split(":")[0], "build_token": token,
     "parameters": [{"code": code, "type": "op"} for code in codes]}
    for token, codes in TAKE_AN_OPERATOR.items()]
    + [{"name": "Noise TOP", "family": "TOP", "build_token": "TOP:noise",
        "parameters": [{"code": "type", "type": "menu", "menuNames": ["sparse"]}]}]}


@pytest.fixture(autouse=True)
def stand_in_kb(monkeypatch):
    index = menu_index.MenuIndex(STAND_IN)
    monkeypatch.setattr(op_paths, "kb_index", lambda: index)
    return index


def _op(name, kind, family, **params):
    return {"name": name, "type": kind, "family": family, **({"params": params} if params else {})}


def geo(name="geo1", **params):
    return _op(name, "geo", "COMP", **params)


def mat(name="mat1"):
    return _op(name, "constant", "MAT")


def warnings(design, toe=True):
    parts = design_parts.settle(copy.deepcopy(design), toe=toe)
    assert parts.problems == []
    return parts.warnings


def test_the_ticket_case_is_said_with_the_text_that_works():
    said, = warnings({"operators": [geo(material="../mat1"), mat()]})
    assert said == op_paths.not_found("geo1", "material", "../mat1", fix="mat1")
    for word in ("'geo1'", '"material"', "'../mat1'", "'mat1'"):
        assert word in said


def test_the_text_that_works_is_quiet():
    assert warnings({"operators": [geo(material="mat1"), mat()]}) == []
    assert warnings({"operators": [geo(material="./../mat1"), mat()]}) == []
    assert warnings({"operators": [geo(material="/project1/mat1"), mat()]}) == []


def test_a_components_own_child_is_found_with_dot_slash():
    inside = {"operators": [{**geo(instanceop="./instdata"),
                             "operators": [_op("instdata", "null", "CHOP")]}]}
    assert warnings(inside) == []
    inside["operators"][0]["params"]["instanceop"] = "instdata"
    said, = warnings(inside)
    assert said == op_paths.not_found("geo1", "instanceop", "instdata", fix="./instdata")


def test_inside_a_container_the_network_it_stands_in_counts():
    box = {"name": "box", "type": "container", "family": "COMP",
           "operators": [geo(material="../mat1"), mat()]}
    said, = warnings({"operators": [box]})
    assert said == op_paths.not_found("box/geo1", "material", "../mat1", fix="mat1")
    box["operators"] = [geo(material="../mat1")]
    assert warnings({"operators": [box, mat()]}) == []          # one network up: found


def test_a_name_nothing_in_the_design_has_is_said_without_a_text():
    said, = warnings({"operators": [geo(material="mat2"), mat()]})
    assert said == op_paths.not_found("geo1", "material", "mat2")


def test_two_operators_of_the_name_give_no_text():
    boxes = [{"name": b, "type": "container", "family": "COMP", "operators": [mat()]}
             for b in ("a", "b")]
    said, = warnings({"operators": [geo(material="../mat1"), *boxes]})
    assert said == op_paths.not_found("geo1", "material", "../mat1", same_name=2)


def test_one_warning_per_parameter():
    design = {"operators": [geo(material="../mat1", instanceop="pts"), mat(),
                            _op("sel1", "select", "TOP", top="../noise1"),
                            _op("noise1", "noise", "TOP")]}
    assert len(warnings(design)) == 3


def test_a_parameter_given_twice_is_judged_by_the_value_the_build_writes():
    # in two letter cases: the build writes the last one (ticket 156, design.value_of)
    design = {"operators": [_op("a1", "base", "COMP", Opviewer="b", opviewer="a"),
                            _op("a", "noise", "TOP")]}
    assert warnings(design) == []
    design["operators"][0]["params"] = {"opviewer": "a", "Opviewer": "b"}
    said, = warnings(design)
    assert said == op_paths.not_found("a1", "Opviewer", "b")


def test_two_spellings_one_an_expression_the_last_one_counts():
    # ticket 211: the value of one spelling is never written beside the expression of the
    # other; the build writes the last one whole
    design = {"operators": [geo(Material={"expr": "op('mat1')"}), mat()]}
    design["operators"][0]["params"]["material"] = "../mat1"
    said, = warnings(design)
    assert said == op_paths.not_found("geo1", "material", "../mat1", fix="mat1")
    design["operators"][0]["params"] = {"material": "../mat1", "Material": {"expr": "op('mat1')"}}
    assert warnings(design) == []


def test_a_constant_given_as_raw_is_judged_like_any_text():
    said, = warnings({"operators": [geo(material={"raw": "../mat1"}), mat()]})
    assert "'../mat1'" in said


def test_a_text_that_leaves_the_design_with_the_name_beside_is_said_in_any_file():
    # ticket 234: in a .toe it finds nothing; in a .tox (the build's default) and in
    # td_validate with no meta.mode it leaves the component, and the bare name finds the
    # design's own operator beside it
    design = {"operators": [geo(material="../mat1"), mat()]}
    assert warnings(design, toe=True) == [
        op_paths.not_found("geo1", "material", "../mat1", fix="mat1")]
    leaves = op_paths.leaves("geo1", "material", "../mat1", fix="mat1")
    assert warnings(design, toe=False) == [leaves]
    assert warnings(design, toe=None) == [leaves]
    assert "'../mat1'" in leaves and "'mat1'" in leaves and "leaves" in leaves


def test_from_deeper_down_the_name_beside_counts_too():
    design = {"operators": [{"name": "box", "type": "container", "family": "COMP",
                             "children": [geo(material="../../mat1"), mat()]}]}
    assert warnings(design, toe=False) == [
        op_paths.leaves("box/geo1", "material", "../../mat1", fix="mat1")]


@pytest.mark.parametrize("toe", [False, None])
def test_a_text_that_leaves_the_design_without_the_name_beside_is_quiet(toe):
    # what is above a .tox is the user's project: nobody can tell from the design
    elsewhere = {"operators": [geo(material="../mat1"),
                               {"name": "box", "type": "container", "family": "COMP",
                                "children": [mat()]}]}
    assert warnings(elsewhere, toe=toe) == []
    assert warnings({"operators": [geo(material="../src")]}, toe=toe) == []
    # the parent itself, a default of several parameters (Parameter COMP 'op' is '..')
    assert warnings({"operators": [_op("b1", "base", "COMP", opviewer=".."),
                                   mat()]}, toe=toe) == []
    # the operator's own name is not one beside it
    assert warnings({"operators": [geo(instanceop="../geo1")]}, toe=toe) == []


def test_what_touchdesigner_itself_holds_at_the_root_is_not_judged():
    design = {"operators": [_op("sel1", "select", "TOP", top="/local/x"),
                            _op("sel2", "select", "TOP", top="../perform"),
                            _op("sel3", "select", "TOP", top="/sys/x")]}
    assert warnings(design) == []


QUIET = {
    "an expression": geo(material={"expr": "op('../mat1')"}),
    "a text the build writes as an expression": geo(material="op('../mat1')"),
    "a pattern": _op("render1", "render", "TOP", geometry="geo*"),
    "every operator": _op("render2", "render", "TOP", lights="*"),
    "several names": _op("render3", "render", "TOP", camera="cam1 cam2"),
    "a name left out": _op("render4", "render", "TOP", geometry="* ^geo7"),
    "an empty text": geo("geo2", material=""),
    "two quotes": geo("geo3", material='""'),
    "a parameter that takes an image file as well": _op("ls1", "lsystem", "SOP",
                                                        colormap="map.jpg"),
    "a parameter that takes no operator": _op("n1", "noise", "TOP", type="sparse"),
    "an absolute path in a .toe that finds the operator": geo("geo4", material="/project1/mat1"),
}


@pytest.mark.parametrize("label", list(QUIET))
def test_nothing_is_said_where_the_design_cannot_tell(label):
    assert warnings({"operators": [QUIET[label], mat()]}) == []


def test_the_inside_of_what_the_design_does_not_write_is_not_judged():
    inside_unknown = [
        {"name": "bloom1", "palette": "bloom"},
        {"name": "ext1", "type": "base", "family": "COMP", "external_tox": "parts/ext1.tox"},
        _op("clone1", "base", "COMP", clone="ext1"),
        geo("geo9"),                            # lists no children: TouchDesigner's own torus1
    ]
    users = [_op(f"sel{i}", "select", "TOP", top=f"{c['name']}/out1")
             for i, c in enumerate(inside_unknown)]
    assert warnings({"operators": inside_unknown + users}) == []


def test_what_a_parameter_fills_is_not_judged_though_something_is_listed_in_it():
    """Ticket 290: a component with "externaltox" among its parameters, or a clone, gets more
    than the design lists. One rule with the wires and the flags (``wires.filled_elsewhere``)."""
    shape = _op("n1", "noise", "TOP")
    for params in ({"externaltox": "made/comp.tox"}, {"Clone": "master"}):
        filled = {**_op("b", "base", "COMP", **params), "operators": [shape]}
        user = _op("sel1", "select", "TOP", top="b/out1")
        assert warnings({"operators": [filled, user]}) == [], params
        inside = {**_op("c", "base", "COMP"), "operators": [filled, user]}
        assert warnings({"operators": [inside]}) == [], params
    plain = {**_op("b", "base", "COMP"), "operators": [shape]}
    said, = warnings({"operators": [plain, _op("sel1", "select", "TOP", top="b/out1")]})
    assert "finds no operator" in said


@pytest.mark.parametrize("name", ["clone", "externaltox"])
@pytest.mark.parametrize("empty", ["", " ", {"value": ""}, {"value": "", "mode": "constant"},
                                   {"raw": ""}], ids=str)
def test_a_parameter_with_nothing_in_it_fills_nothing(empty, name):
    """However the empty value is written: the wires, the flags and the names ask one rule."""
    from core import design as reader, operator_flags, wires
    comp = {**_op("g", "geo", "COMP", **{name: empty}), "operators": [_op("box1", "box", "SOP")]}
    design = {"operators": [comp, _op("sel1", "select", "TOP", top="g/out1")]}
    assert not wires.filled_elsewhere(comp)
    said, = warnings(design)
    assert "'g/out1', which finds no operator" in said
    drawn, = operator_flags.draws_nothing(reader.read(design))
    assert "'g'" in drawn


# ---------------------------------------------------------------------------
# Ticket 290: the copies a Replicator COMP makes when the project runs
# ---------------------------------------------------------------------------
def _copies(top, toe=True, deep=False, **replicator):
    """What is said about a Select TOP that names ``top`` beside a Replicator COMP."""
    master = {**_op("m", "base", "COMP"), "operators": [_op("out1", "out", "TOP")]}
    ops = [_op("r", "replicator", "COMP", template="t", master="m", **replicator),
           {**_op("t", "table", "DAT"), "rows": [["a"], ["b"]]}, master,
           _op("s", "select", "TOP", top=top), _op("box", "base", "COMP")]
    ops[-1]["operators"] = [_op("n1", "noise", "TOP")]
    if deep:
        ops = [{**_op("c", "base", "COMP"), "operators": ops}]
    return warnings({"operators": ops}, toe=toe)


@pytest.mark.parametrize("deep", [False, True], ids=["at the top", "in a component"])
@pytest.mark.parametrize("toe", [True, False, None])
@pytest.mark.parametrize("top, replicator", [
    ("item1/out1", {}),
    ("item1", {}),
    ("cell1/out1", {"opprefix": "cell"}),
    ("a/out1", {"opprefix": ""}),                           # any name begins so
    ("whatever/out1", {"opprefix": {"expr": "me.name"}}),
    ("whatever/out1", {"namefromtable": {"expr": "me.name"}}),
    ("r/item1/out1", {"destination": "."}),                 # inside itself
    ("box/item1/out1", {"destination": "box"}),
    ("box/item1/out1", {"destination": "../box"}),          # by either way to read it
    ("box/item1/out1", {"destination": {"expr": "op('box')"}}),
    ("item1/out1", {"destination": {"expr": "op('box')"}}),
], ids=str)
def test_a_copy_of_a_replicator_is_not_judged(top, replicator, toe, deep):
    assert _copies(top, toe, deep, **replicator) == []


@pytest.mark.parametrize("deep", [False, True], ids=["at the top", "in a component"])
@pytest.mark.parametrize("top, replicator", [
    ("itme1/out1", {}),
    ("item1/out1", {"opprefix": "cell"}),
    ("item1/out1", {"destination": "box"}),
    ("box/item1/out1", {}),
    ("m/item1", {}),
], ids=str)
def test_another_name_beside_a_replicator_is_judged_as_before(top, replicator, deep):
    said, = _copies(top, True, deep, **replicator)
    assert f"\"top\" is '{top}', which finds no operator" in said


def test_a_helper_dat_the_build_docks_is_there():
    glsl = _op("g", "glsl", "TOP")
    linked = {**_op("g2", "glsl", "TOP", pixeldat="myshader"), "shader": "void main(){}"}
    users = [_op("sel1", "select", "TOP", top="g_pixel"),
             _op("sel2", "select", "TOP", top="myshader")]
    assert warnings({"operators": [glsl, linked, *users]}) == []


def test_a_shader_link_that_names_nothing_is_said():
    said, = warnings({"operators": [_op("g", "glsl", "TOP", pixeldat="mine")]})
    assert said == op_paths.not_found("g", "pixeldat", "mine")


def test_without_a_kb_nothing_is_said(monkeypatch):
    monkeypatch.setattr(op_paths, "kb_index", lambda: menu_index.MenuIndex({}))
    assert warnings({"operators": [geo(material="../mat1"), mat()]}) == []


def test_a_refused_design_has_its_refusal_and_no_warning():
    parts = design_parts.settle({"operators": [geo(material="../mat1"), mat(), mat()]})
    assert parts.problems and parts.warnings == []


# ---------------------------------------------------------------------------
# td_validate's converter and both builder classes say the same sentence (the builders
# write parameters by the KB's names, so their test needs the KB)
# ---------------------------------------------------------------------------
TICKET = {"meta": {"mode": "toe"}, "operators": [geo(material="../mat1"), mat()]}
NESTED = {"operators": [{"name": "box", "type": "container", "family": "COMP",
                         "operators": [geo(material="../mat1"), mat()]}]}
SAID = op_paths.not_found("geo1", "material", "../mat1", fix="mat1")
LEAVES = op_paths.leaves("geo1", "material", "../mat1", fix="mat1")
UNSAID = {"operators": [geo(material="../mat1"), mat()]}             # no meta.mode
SAID_NESTED = op_paths.not_found("box/geo1", "material", "../mat1", fix="mat1")


def test_the_converter_hands_the_warning_on():
    network = FormatConverter(registry=object()).from_builder(copy.deepcopy(TICKET))
    assert network.operator_name_findings == [SAID]
    nested = FormatConverter(registry=object()).from_builder(copy.deepcopy(NESTED))
    assert nested.operator_name_findings == [SAID_NESTED]
    for design in (UNSAID, dict(UNSAID, meta={"mode": "tox"})):
        network = FormatConverter(registry=object()).from_builder(copy.deepcopy(design))
        assert network.operator_name_findings == [LEAVES]


def test_the_td_rules_stage_gives_it_as_a_warning():
    from validation.td_rules_validator import TDRulesValidator
    network = FormatConverter(registry=object()).from_builder(copy.deepcopy(TICKET))
    report = TDRulesValidator(registry=object()).validate(network)
    assert report.status == "PASS"
    found = [w for w in report.warnings if w.code == "OPERATOR_NOT_FOUND"]
    assert [w.message for w in found] == [SAID]


def _class_build(folder, design, mode):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    design = copy.deepcopy(design)
    if mode == "tox":
        b = ToxBuilder(str(folder), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(design, "p")
    else:
        b = ToeBuilderBridge(str(folder), verbose=False)
        b._collapse = lambda name: None
        b.build_from_design(design, "p")
    return b


@pytest.mark.requires_kb            # the builder writes a parameter by the KB's names
@pytest.mark.parametrize("mode", ["toe", "tox"])
def test_both_builders_say_it_and_build(tmp_path, mode):
    built = _class_build(tmp_path / "n", NESTED, mode)
    assert built.build_warnings.count(SAID_NESTED) == 1
    top = _class_build(tmp_path / "t", TICKET, mode)
    assert top.build_warnings.count(SAID) == (1 if mode == "toe" else 0)
    assert top.build_warnings.count(LEAVES) == (0 if mode == "toe" else 1)


# ---------------------------------------------------------------------------
# Through both tools, with the KB
# ---------------------------------------------------------------------------

@contextlib.contextmanager
def _no_collapse():
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def placeholder(ext):
        def collapse(self, name):
            path = Path(self.output_dir) / f"{name}.{ext}"
            path.write_bytes(b"placeholder for a collapsed file " * 4)
            return path
        return collapse

    keep = ToxBuilder._collapse_tox, ToeBuilderBridge._collapse
    ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = placeholder("tox"), placeholder("toe")
    try:
        yield
    finally:
        ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = keep


@pytest.mark.requires_kb
def test_both_tools_say_it_once(server, tmp_path, monkeypatch):
    monkeypatch.undo()                                  # the installed KB, not the stand-in
    verdict = json.loads(asyncio.run(server.call_tool(
        "td_validate", {"network": copy.deepcopy(TICKET)}))[0].text)
    assert verdict["valid"] is True, verdict
    assert [w["message"] for w in verdict["warnings"]].count(SAID) == 1, verdict
    with _no_collapse():
        answer = json.loads(asyncio.run(server.call_tool("td_build_project", {
            "project_name": "p", "output_dir": str(tmp_path), "mode": "toe",
            "network_design": copy.deepcopy(TICKET)}))[0].text)
    assert answer["status"] == "SUCCESS", answer
    assert answer["warnings"].count(SAID) == 1, answer
    # the same design with no meta.mode, and the build's default kind of file (.tox)
    verdict = json.loads(asyncio.run(server.call_tool(
        "td_validate", {"network": copy.deepcopy(UNSAID)}))[0].text)
    assert [w["message"] for w in verdict["warnings"]].count(LEAVES) == 1, verdict
    with _no_collapse():
        answer = json.loads(asyncio.run(server.call_tool("td_build_project", {
            "project_name": "q", "output_dir": str(tmp_path),
            "network_design": copy.deepcopy(UNSAID)}))[0].text)
    assert answer["status"] == "SUCCESS", answer
    assert answer["warnings"].count(LEAVES) == 1, answer


@pytest.mark.requires_kb
@pytest.mark.parametrize("deep", [False, True], ids=["at the top", "in a component"])
@pytest.mark.parametrize("mode", ["toe", "tox"])
def test_neither_tool_names_what_only_touchdesigner_can_make(server, tmp_path, monkeypatch, mode,
                                                             deep):
    """Ticket 290, the four designs of the finding in one: the copies of two Replicator COMPs,
    named by a Select TOP and a Panel CHOP, and the inside of a component a .tox fills. The
    one name nobody makes is still said, by both tools."""
    monkeypatch.undo()                                  # the installed KB, not the stand-in
    ops = [_op("r", "replicator", "COMP", template="t", master="m"),
           _op("r2", "replicator", "COMP", template="t", master="m", opprefix="cell"),
           {**_op("t", "table", "DAT"), "rows": [["a"], ["b"]]},
           {**_op("m", "base", "COMP"), "operators": [_op("out1", "out", "TOP")]},
           {**_op("b", "base", "COMP", externaltox="made/comp.tox"),
            "operators": [_op("n1", "noise", "TOP")]},
           _op("s1", "select", "TOP", top="item1/out1"),
           _op("s2", "select", "TOP", top="cell1/out1"),
           _op("p1", "panel", "CHOP", component="item1"),
           _op("s3", "select", "TOP", top="b/out1"),
           _op("s4", "select", "TOP", top="itme1/out1")]
    design = {"operators": [{**_op("c", "base", "COMP"), "operators": ops}] if deep else ops}
    verdict = json.loads(asyncio.run(server.call_tool(
        "td_validate", {"network": copy.deepcopy(design)}))[0].text)
    with _no_collapse():
        answer = json.loads(asyncio.run(server.call_tool("td_build_project", {
            "project_name": "p", "output_dir": str(tmp_path), "mode": mode,
            "network_design": copy.deepcopy(design)}))[0].text)
    assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
    for warned in ([w["message"] for w in verdict["warnings"]], answer["warnings"]):
        said, = [w for w in warned if "finds no operator" in w]
        assert "'itme1/out1'" in said


# ---------------------------------------------------------------------------
# The guidance says the rule once, and its examples find what they say
# ---------------------------------------------------------------------------

def test_the_guidance_says_the_rule_and_its_examples_hold():
    yaml = pytest.importorskip("yaml")
    expertise = _REPO_ROOT / "Agents" / "expertise"
    said = yaml.safe_load((expertise / "td_parameters.yaml").read_text(encoding="utf-8"))
    rule = said["operator_paths"]
    assert "'mat1' finds the mat1 beside the operator, not '../mat1'" in rule
    geo1, mat1 = ("project1", "geo1"), ("project1", "mat1")
    assert op_paths.finds(geo1, "mat1") == mat1 != op_paths.finds(geo1, "../mat1")
    # td_python.yaml reached a child container with './', which is the operator itself
    python = (expertise / "td_python.yaml").read_text(encoding="utf-8")
    assert "op('./container1/noise1')" not in python and "op('container1/noise1')" in python
    dat = ("project1", "text1")
    assert op_paths.finds(dat, "container1/noise1") == ("project1", "container1", "noise1")
    assert op_paths.finds(dat, "./container1/noise1") == dat + ("container1", "noise1")
    # the designer expert's path line: one network up from inside a container
    build = (_REPO_ROOT / "Agents" / "experts" / "td_designer" / "build.md").read_text(
        encoding="utf-8")
    assert 'its bare name (`"mat1"`), never `"../mat1"`' in build
    select1 = ("project1", "a", "select1")
    assert op_paths.finds(select1, "../generator/out1") == ("project1", "generator", "out1")
