"""Ticket 78: a design never loses a part in a build without the answer saying so.

Three things a build left out while it answered SUCCESS and td_validate answered valid,
and the check under all of them.

  a component described twice                       ``core/design.py`` ``joined``
      An operator and a ``containers`` entry of the same name at the same level are one
      component: the operator's type and parameters, the entry's operators inside it.
      A pair that cannot be one node is refused, both places named.
  text beside a link parameter                      ``core/design_parts.py`` ``settle``
      An operator that carries a shader and also sets the link parameter of the DAT the
      shader goes in: the text lands in the DAT the link names. The build makes that DAT
      when the design has none of the name; a DAT of the design that has no text takes
      it; a DAT with another text is a refusal that names both.
  a part no build writes                            ``core/design_parts.py`` ``settle``
      An operator listed where no build reads it, two nodes of one name, a text field
      with no DAT to hold it, rows for a table that is not there: refused, by td_validate
      and by both builds, in the same sentence.
  the build's own check                             ``core/design_parts.py`` ``missing``
      Before a build answers it reads back what it wrote: every operator of the design
      with its type, every text. A part that is not there fails the build and is named.

KB-free but for the tests marked ``requires_kb``: a build that writes a parameter reads
the KB's parameter lists, and so does td_validate.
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
from core import design_parts as parts  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402

SHADER = "out vec4 fragColor;\nvoid main() { fragColor = vec4(1.0); }\n"
OTHER = "// another shader\n" + SHADER
COMPUTE = "void main() {\n\tconst uint id = TDIndex();\n\tP[id] = TDIn_P();\n}\n"


def _top(name, **kw):
    return {"name": name, "type": "null", "family": "TOP", **kw}


def _geo(**kw):
    return {"name": "geo1", "type": "geometry", "family": "COMP", **kw}


def _sphere(name="sphere1", **kw):
    return {"name": name, "type": "sphere", "family": "SOP", **kw}


def _glsl(name="g", **kw):
    return {"name": name, "type": "glsl", "family": "TOP", **kw}


def _text_dat(name, **kw):
    return {"name": name, "type": "text", "family": "DAT", **kw}


TWICE = {"operators": [_top("a"), _geo(position=[400, 0])],
         "containers": [{"name": "geo1", "operators": [_sphere()], "connections": []}]}


def _builder(tmp_path, tox):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    if tox:
        b = ToxBuilder(str(tmp_path), verbose=False)
        b._collapse_tox = lambda name: None
    else:
        b = ToeBuilderBridge(str(tmp_path), verbose=False)
        b._collapse = lambda name: None
    return b


def _run(b, design, tox):
    design = copy.deepcopy(design)
    return b.build_tox(design, "p") if tox else b.build_from_design(design, "p")


def _build(tmp_path, design, tox=False):
    """Build ``design`` up to the collapse step: (the builder, the root its top level is
    written in)."""
    b = _builder(tmp_path, tox)
    _run(b, design, tox)
    return b, ("p" if tox else "project1")


def _refusal(tmp_path, design, tox=False) -> str:
    with pytest.raises(ValueError) as stop:
        _build(tmp_path, design, tox)
    return str(stop.value)


def _first_line(b, rel) -> str:
    return (b.project_dir / rel).read_text(encoding="utf-8").split("\n")[0]


def _text(b, rel) -> str:
    return parts.read_text_file(b.project_dir / rel)


def _parm(b, rel) -> list:
    return (b.project_dir / rel).read_text(encoding="utf-8").split("\n")


def _problems(design, as_tox=False) -> list:
    return parts.settle(design, as_tox=as_tox).problems


def _td_validate(design):
    """(valid, the sentences td_validate refuses the design with)."""
    from api.validate import build_validation_stack
    _registry, converter, pipeline = build_validation_stack()
    try:
        network = converter.from_builder(copy.deepcopy(design))
    except DesignError as refused:
        return False, list(refused.problems)
    report = pipeline.validate(network, "t")
    return report.valid, [e.message for stage in report.stages for e in stage.errors]


BOTH = pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])


# ---------------------------------------------------------------------------
# A component described twice
# ---------------------------------------------------------------------------
@BOTH
def test_a_component_described_twice_is_one_component(tmp_path, tox):
    """The stored A/B designs: ``geo1`` among the operators as a Geometry COMP, and among
    the containers, with no type, for what is inside it. The .tox build wrote a plain
    Container over the Geometry COMP."""
    b, root = _build(tmp_path, TWICE, tox)
    assert _first_line(b, f"{root}/geo1.n") == "COMP:geo"
    assert _first_line(b, f"{root}/geo1/sphere1.n") == "SOP:sphere"
    assert (b.project_dir / f"{root}/geo1.n").read_text(encoding="utf-8").split("\n")[1] \
        .startswith("tile 400 0 ")                       # the operator's position
    assert sum(e == f"{root}/geo1.n" for e in b.toc_entries) == 1


def test_the_reading_has_one_node_for_it():
    tree = reader.read(TWICE)
    nodes = {n.rel_path: n for n in tree.walk()}
    assert sorted(nodes) == ["a", "geo1", "geo1/sphere1"]
    assert nodes["geo1"].token == "COMP:geo" and nodes["geo1"].is_container
    assert len(list(tree.walk())) == 3 and tree.described_twice == []


def test_reading_and_building_leave_the_design_as_it_was(tmp_path):
    design = copy.deepcopy(TWICE)
    reader.read(design)
    parts.settle(design)
    assert design == TWICE
    b = _builder(tmp_path, True)
    b.build_tox(design, "p")
    assert design == TWICE


def test_a_design_with_no_such_pair_is_read_as_it_is():
    design = {"operators": [_top("a"), _geo(operators=[_sphere()])],
              "containers": [{"name": "box", "operators": [_top("b")]}]}
    assert reader.joined(design)[0] is design
    assert reader.read(design).network is design


@BOTH
@pytest.mark.parametrize("holder", [
    lambda pair: {"containers": [{"name": "outer", **pair}]},
    lambda pair: {"containers": [{"name": "outer", "network": pair}]},
    lambda pair: {"operators": [{"name": "outer", "type": "base", "family": "COMP", **pair}]},
], ids=["in a container", "under network", "in a component operator"])
def test_a_pair_below_the_top_level_is_one_component_too(tmp_path, tox, holder):
    design = holder({"operators": [_geo()],
                     "containers": [{"name": "geo1", "operators": [_sphere()]}]})
    b, root = _build(tmp_path, design, tox)
    assert _first_line(b, f"{root}/outer/geo1.n") == "COMP:geo"
    assert _first_line(b, f"{root}/outer/geo1/sphere1.n") == "SOP:sphere"


@BOTH
def test_the_entry_s_wires_are_written_inside_it(tmp_path, tox):
    design = {"operators": [_geo()], "containers": [{
        "name": "geo1", "operators": [_sphere(), {"name": "null1", "type": "null", "family": "SOP"}],
        "connections": [{"from": "sphere1", "to": "null1"}]}]}
    b, root = _build(tmp_path, design, tox)
    assert "sphere1" in (b.project_dir / f"{root}/geo1/null1.n").read_text(encoding="utf-8")
    assert b.wires_written == 1


@BOTH
@pytest.mark.parametrize("entry_type", [{"type": "geo", "family": "COMP"}, {"type": "COMP:geo"},
                                        {"type": "geometryCOMP"}, {"family": "COMP"}],
                         ids=["geo", "COMP:geo", "geometryCOMP", "family alone"])
def test_the_same_type_in_another_spelling_is_no_disagreement(tmp_path, tox, entry_type):
    design = {"operators": [_geo()],
              "containers": [{"name": "geo1", **entry_type, "operators": [_sphere()]}]}
    b, root = _build(tmp_path, design, tox)
    assert _first_line(b, f"{root}/geo1.n") == "COMP:geo"
    assert (b.project_dir / f"{root}/geo1/sphere1.n").is_file()


def test_parameters_of_both_descriptions_are_merged():
    design = {"operators": [_geo(parameters={"instancing": True, "tx": 1})],
              "containers": [{"name": "geo1", "parameters": {"ty": 2, "tx": 1},
                              "operators": [_sphere()]}]}
    node = next(n for n in reader.read(design).walk() if n.name == "geo1")
    assert node.params == {"instancing": True, "tx": 1, "ty": 2}


CANNOT_BE_JOINED = {
    "two types": (
        {"operators": [_top("a"), _geo()],
         "containers": [{"name": "geo1", "type": "base", "family": "COMP",
                         "operators": [_sphere()]}]},
        ["'geo1'", "operators[1]", "COMP:geo", "containers[0]", "COMP:base"]),
    "the operator is no component": (
        {"operators": [_top("x")], "containers": [{"name": "x", "operators": [_top("b")]}]},
        ["'x'", "operators[0]", "TOP:null", "containers[0]"]),
    "the operator loads its inside from a file": (
        {"operators": [{"name": "x", "external_tox": "a.tox"}],
         "containers": [{"name": "x", "operators": [_top("b")]}]},
        ["'x'", "operators[0]", "a.tox", "containers[0]"]),
    "both list what is inside": (
        {"operators": [_geo(operators=[_sphere("s1")])],
         "containers": [{"name": "geo1", "operators": [_sphere("s2")]}]},
        ["'geo1'", "operators[0]", "containers[0]", "inside"]),
    "two positions": (
        {"operators": [_geo(position=[400, 0])],
         "containers": [{"name": "geo1", "position": [0, 0], "operators": [_sphere()]}]},
        ["'geo1'", '"position"', "operators[0]", "[400, 0]", "containers[0]", "[0, 0]"]),
    "one parameter, two values": (
        {"operators": [_geo(parameters={"tx": 1})],
         "containers": [{"name": "geo1", "parameters": {"tx": 2}, "operators": [_sphere()]}]},
        ["'geo1'", "'tx'", "operators[0]", "containers[0]"]),
    "below the top level": (
        {"containers": [{"name": "outer", "operators": [_top("x")],
                         "containers": [{"name": "x", "operators": [_top("b")]}]}]},
        ["'x'", "containers[0].operators[0]", "containers[0].containers[0]"]),
}


@pytest.mark.parametrize("case", list(CANNOT_BE_JOINED))
def test_a_pair_that_cannot_be_one_node_is_refused_and_both_places_are_named(tmp_path, case):
    design, named = CANNOT_BE_JOINED[case]
    problems = _problems(design)
    assert len(problems) == 1, problems
    for word in named:
        assert word in problems[0], (word, problems[0])
    # both builds stop on the same sentence, before a file is written
    for tox in (False, True):
        out = tmp_path / ("tox" if tox else "toe")
        assert problems[0] in _refusal(out, design, tox)
        assert not list(out.rglob("*.n"))


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", list(CANNOT_BE_JOINED))
def test_td_validate_refuses_such_a_pair_in_the_same_sentence(case):
    design, _named = CANNOT_BE_JOINED[case]
    valid, said = _td_validate(design)
    assert not valid and _problems(design)[0] in said


@pytest.mark.requires_kb
def test_td_validate_passes_a_component_described_twice():
    design = copy.deepcopy(TWICE)
    design["operators"][1]["parameters"] = {"instancing": True}
    assert _td_validate(design) == (True, [])


@pytest.mark.requires_kb
@BOTH
def test_the_parameters_of_the_operator_are_in_the_file(tmp_path, tox):
    design = copy.deepcopy(TWICE)
    design["operators"][1]["parameters"] = {"instancing": True, "instanceop": "a"}
    b, root = _build(tmp_path, design, tox)
    parm = _parm(b, f"{root}/geo1.parm")
    assert "instancing 0 on" in parm and "instanceop 0 a" in parm


# ---------------------------------------------------------------------------
# Two nodes of one name; nodes listed where no build reads them
# ---------------------------------------------------------------------------
NOT_BUILT = {
    "two operators of one name": (
        {"operators": [_top("a"), _top("a", type="noise")]}, ["'a'", "2 nodes"]),
    "two containers of one name": (
        {"containers": [{"name": "c", "operators": [_top("a")]},
                        {"name": "c", "operators": [_top("b")]}]}, ["'c'", "2 nodes"]),
    "two operators of one name inside a container": (
        {"containers": [{"name": "c", "operators": [_top("a"), _top("a")]}]},
        ["'a'", "inside 'c'"]),
    "two child lists on one node": (
        {"operators": [{"name": "c", "type": "base", "family": "COMP",
                        "operators": [_top("a")], "children": [_top("b")]}]},
        ["'c'", '"operators"', '"children"', "'b'"]),
    "children under network and under operators": (
        {"containers": [{"name": "c", "operators": [_top("a")],
                         "network": {"operators": [_top("b")]}}]},
        ["'c'", '"operators"', '"network.operators"', "'b'"]),
    "children on an operator that is no component": (
        {"operators": [_top("x", operators=[_top("b")])]}, ["'x'", "TOP:null", "'b'"]),
    "children on a component that loads a file": (
        {"operators": [{"name": "e", "external_tox": "a.tox", "operators": [_top("b")]}]},
        ["'e'", "a.tox", "'b'"]),
    "children on a palette component": (
        {"operators": [{"name": "e", "palette": "bloom", "operators": [_top("b")]}]},
        ["'e'", "bloom", "'b'"]),
}


@pytest.mark.parametrize("case", list(NOT_BUILT))
def test_a_node_no_build_writes_is_refused_and_named(tmp_path, case):
    design, named = NOT_BUILT[case]
    problems = _problems(design)
    assert len(problems) == 1, problems
    for word in named:
        assert word in problems[0], (word, problems[0])
    for tox in (False, True):
        assert problems[0] in _refusal(tmp_path / ("tox" if tox else "toe"), design, tox)


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", list(NOT_BUILT))
def test_td_validate_refuses_it_in_the_same_sentence(case):
    design, _named = NOT_BUILT[case]
    valid, said = _td_validate(design)
    assert not valid and _problems(design)[0] in said


@pytest.mark.parametrize("key", ["children", "operators"])
def test_a_child_key_given_as_an_object_is_refused(tmp_path, key):
    """A stored A/B design: ``"children": {"operators": [...]}`` on a ``containers``
    entry. td_validate called it valid and the build stopped on a Python error."""
    design = {"operators": [_top("a")], "containers": [
        {"name": "geo1", key: {"operators": [_sphere()]}}]}
    got = _problems(design)
    assert len(got) == 1 and "'geo1'" in got[0] and f'"{key}"' in got[0], got
    for tox in (False, True):
        assert got[0] in _refusal(tmp_path / str(tox), design, tox)


@pytest.mark.requires_kb
@pytest.mark.parametrize("key", ["children", "operators"])
def test_td_validate_refuses_a_child_key_given_as_an_object(key):
    design = {"operators": [_top("a")], "containers": [
        {"name": "geo1", key: {"operators": [_sphere()]}}]}
    valid, said = _td_validate(design)
    assert not valid and _problems(design)[0] in said


@BOTH
def test_the_parent_form_beside_a_list_of_its_own_is_one_component(tmp_path, tox):
    """What the component lists and what names it as "parent" are both its inside, in both
    modes (ticket 97, ``test_parent_form_has_one_reading.py``). A .tox build dropped the
    one, so it was refused; a .toe build left the other at the top level."""
    design = {"operators": [_geo(operators=[_sphere("own")]), _sphere("s", parent="geo1")]}
    assert _problems(design, as_tox=tox) == []
    b, root = _build(tmp_path, design, tox)
    assert sorted(p.name for p in (b.project_dir / root / "geo1").glob("*.n")) == ["own.n", "s.n"]
    assert not (b.project_dir / root / "s.n").exists()


# ---------------------------------------------------------------------------
# Text beside a link parameter
# ---------------------------------------------------------------------------
def _linked(link="g_pixel", **more):
    return {"operators": [_top("in1"), _glsl(pixel_shader=SHADER,
                                             parameters={"pixeldat": link}), *more.get("ops", [])],
            "connections": [{"from": "in1", "to": "g"}]}


def test_the_plan_puts_the_text_in_the_dat_the_link_names():
    settled = parts.settle(_linked())
    assert settled.problems == []
    assert [(t.dat, t.field, t.value) for t in settled.texts] == [
        ("project1/g_pixel", "pixel_shader", SHADER)]
    host = settled.design.network["operators"][1]
    assert settled.docked_as == {(id(host), "_pixel"): "g_pixel"}


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("link", ["g_pixel", "my_shader"])
def test_the_build_makes_the_dat_the_link_names_and_puts_the_text_in_it(tmp_path, tox, link):
    """The stored A/B designs (``pixeldat`` beside ``pixel_shader``): no DAT was made
    and the text was thrown away."""
    b, root = _build(tmp_path, _linked(link), tox)
    assert _first_line(b, f"{root}/{link}.n") == "DAT:text"
    assert "dock g" in (b.project_dir / f"{root}/{link}.n").read_text(encoding="utf-8")
    assert _text(b, f"{root}/{link}.text") == SHADER
    assert sum(line.startswith("pixeldat ") for line in _parm(b, f"{root}/g.parm")) == 1
    assert f"pixeldat 0 {link}" in _parm(b, f"{root}/g.parm")
    if link != "g_pixel":
        assert not (b.project_dir / f"{root}/g_pixel.n").exists()


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("field", ["compute_shader", "shader"])
def test_a_glsl_pop_s_compute_shader_beside_computedat(tmp_path, tox, field):
    design = {"operators": [{"name": "g", "type": "glsl", "family": "POP", field: COMPUTE,
                             "parameters": {"computedat": "g_compute"}}]}
    b, root = _build(tmp_path, design, tox)
    assert _text(b, f"{root}/g_compute.text") == COMPUTE


@pytest.mark.requires_kb
@BOTH
def test_a_dat_of_the_design_with_no_text_takes_it(tmp_path, tox):
    design = _linked("sh", ops=[_text_dat("sh")])
    assert _problems(design) == []
    b, root = _build(tmp_path, design, tox)
    assert _text(b, f"{root}/sh.text") == SHADER
    assert not (b.project_dir / f"{root}/g_pixel.n").exists()


@pytest.mark.requires_kb
@BOTH
def test_a_dat_of_the_design_with_the_same_text_is_left_alone(tmp_path, tox):
    design = _linked("sh", ops=[_text_dat("sh", content=SHADER)])
    assert _problems(design) == []
    b, root = _build(tmp_path, design, tox)
    assert _text(b, f"{root}/sh.text") == SHADER
    assert not (b.project_dir / f"{root}/g_pixel.n").exists()


def _beside_its_dat(named, dat_first, standalone=True):
    """A GLSL TOP that carries its shader, beside a Text DAT of the design with no text:
    under the name a link gives, or under the helper's own name with no link."""
    host = _glsl(pixel_shader=SHADER,
                 **({} if named == "g_pixel" else {"parameters": {"pixeldat": named}}))
    ops = [host, _text_dat(named)]
    return {"operators": ops[::-1] if dat_first else ops, "standalone": standalone}


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("dat_first", [False, True], ids=["operator first", "DAT first"])
@pytest.mark.parametrize("standalone", [True, False], ids=["embedded", "linked build"])
@pytest.mark.parametrize("named", ["sh", "g_pixel"])
def test_the_design_s_own_dat_takes_the_text_whichever_is_listed_first(
        tmp_path, tox, named, standalone, dat_first):
    """It holds the text and the operator is linked to it, and no helper is written over
    it or beside it. (Listed first, the DAT stayed empty and unlinked; in a linked
    build the text went to a shader file that nothing loaded.)"""
    design = _beside_its_dat(named, dat_first, standalone)
    assert _problems(design) == []
    b, root = _build(tmp_path, design, tox)
    assert _first_line(b, f"{root}/{named}.n") == "DAT:text"
    assert "dock " not in (b.project_dir / f"{root}/{named}.n").read_text(encoding="utf-8")
    assert _text(b, f"{root}/{named}.text") == SHADER
    assert _parm(b, f"{root}/g.parm").count(f"pixeldat 0 {named}") == 1
    assert sum(line.startswith("pixeldat ") for line in _parm(b, f"{root}/g.parm")) == 1
    assert not [f for f in b._linked_files if Path(f).stem == named]


PLANNED = {
    "the link names a DAT the build makes": lambda: _linked("my_shader"),
    "the link names the helper's own name": lambda: _linked("g_pixel"),
    "the link names a DAT of the design": lambda: _linked("sh", ops=[_text_dat("sh")]),
    "a DAT of the link's name, listed first": lambda: _beside_its_dat("sh", True),
    "a DAT of the helper's name, listed after": lambda: _beside_its_dat("g_pixel", False),
    "a DAT of the helper's name, listed first": lambda: _beside_its_dat("g_pixel", True),
}


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("case", list(PLANNED))
def test_the_layout_plan_is_what_the_build_places(tmp_path, tox, case):
    """td_validate's overlap advisory reads the plan: it has the helper the build docks
    under the linked name, and none where the design's own DAT takes the text."""
    from core import node_layout
    design = PLANNED[case]()
    b, _root = _build(tmp_path, design, tox)
    assert {s: list(t.items()) for s, t in node_layout.design_layout(
        design, as_tox=tox).items()} == {s: list(t.items()) for s, t in b._placed.items()}


def test_a_list_given_as_shader_text_is_refused():
    """It reached the writer and stopped the build with a Python error."""
    got = _problems({"operators": [_glsl(shader=[["a", "b"]])]})
    assert len(got) == 1 and "'g'" in got[0] and '"shader"' in got[0] and "list" in got[0]


@pytest.mark.parametrize("field, value", [("rows", "a\tb"), ("script", ["a", "b"])])
def test_a_dat_s_text_in_a_form_no_build_writes_is_refused(field, value):
    got = _problems({"operators": [dict(_text_dat("t"), **{field: value})]})
    assert len(got) == 1 and "'t'" in got[0] and f'"{field}"' in got[0], got


TEXT_REFUSED = {
    "the DAT the link names has another text": (
        _linked("sh", ops=[_text_dat("sh", content=OTHER)]),
        ["'g'", '"pixel_shader"', '"pixeldat"', "'sh'", '"content"']),
    "the link names an operator that is no DAT": (
        _linked("in1"), ["'g'", '"pixel_shader"', '"pixeldat"', "'in1'", "TOP:null"]),
    "the link is a path": (
        _linked("../sh"), ["'g'", '"pixel_shader"', '"pixeldat"', "'../sh'"]),
    "the link is an expression": (
        _linked({"expr": "op('sh')"}), ["'g'", '"pixel_shader"', '"pixeldat"']),
    "a DAT of the helper's own name has another text": (
        {"operators": [_glsl(pixel_shader=SHADER), _text_dat("g_pixel", content=OTHER)]},
        ["'g'", '"pixel_shader"', "'g_pixel'", '"content"']),
    "one text in two fields": (
        {"operators": [_glsl(shader=SHADER, pixel_shader=OTHER)]},
        ["'g'", '"shader"', '"pixel_shader"']),
    "text on an operator with no DAT for it": (
        {"operators": [{"name": "c", "type": "noise", "family": "CHOP", "content": "hello"}]},
        ["'c'", '"content"', "CHOP:noise"]),
    "text on a component that is written with children": (
        {"operators": [{"name": "c", "type": "base", "family": "COMP", "script": "x = 1",
                        "operators": [_top("a")]}]}, ["'c'", '"script"']),
    "a DAT's text in two fields": (
        {"operators": [_text_dat("t", script="a = 1", content="b = 2")]},
        ["'t'", '"script"', '"content"']),
    "rows for a table that is not there": (
        {"operators": [_top("a")], "table_data": {"nope": [["x", "y"]]}},
        ['"table_data"', "'nope'"]),
    "rows for an operator that is no DAT": (
        {"operators": [_top("a")], "table_data": {"a": [["x", "y"]]}},
        ['"table_data"', "'a'", "TOP:null"]),
    "rows in the table and other rows in table_data": (
        {"operators": [{"name": "t", "type": "table", "family": "DAT", "rows": [["a"]]}],
         "table_data": {"t": [["b"]]}}, ["'t'", '"rows"', '"table_data"']),
}


@pytest.mark.parametrize("case", list(TEXT_REFUSED))
def test_a_text_no_build_writes_is_refused_and_named(tmp_path, case):
    design, named = TEXT_REFUSED[case]
    problems = _problems(design)
    assert len(problems) == 1, problems
    for word in named:
        assert word in problems[0], (word, problems[0])
    for tox in (False, True):
        assert problems[0] in _refusal(tmp_path / ("tox" if tox else "toe"), design, tox)


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", list(TEXT_REFUSED))
def test_td_validate_refuses_such_a_text_in_the_same_sentence(case):
    design, _named = TEXT_REFUSED[case]
    valid, said = _td_validate(design)
    assert not valid and _problems(design)[0] in said


KEYS = [["pos", "r", "g", "b", "a"], ["0", "0", "0", "0", "1"], ["1", "1", "1", "1", "1"]]
KEYS_TEXT = "\n".join("\t".join(row) for row in KEYS)


def _ramp(keys):
    """The Table DAT with a Ramp TOP's keys is a helper the build docks to it."""
    return {"name": "ramp1", "type": "ramp", "family": "TOP", "keys": keys}


TEXT_KEPT = {
    "a shader and no link": {"operators": [_glsl(pixel_shader=SHADER)]},
    "the same text in two fields": {"operators": [_glsl(shader=SHADER, pixel_shader=SHADER)]},
    "a DAT of the helper's own name with no text": {
        "operators": [_text_dat("g_pixel"), _glsl(pixel_shader=SHADER)]},
    "a text DAT": {"operators": [_text_dat("t", content=SHADER)]},
    "a table's rows": {"operators": [{"name": "t", "type": "table", "family": "DAT",
                                      "rows": [["a", "b"], ["1", "2"]]}]},
    "rows in table_data": {"operators": [{"name": "t", "type": "table", "family": "DAT"}],
                           "table_data": {"t": [["a", "b"], ["1", "2"]]}},
    "rows in table_data for a table in a container": {
        "containers": [{"name": "c", "operators": [{"name": "t", "type": "table",
                                                     "family": "DAT"}]}],
        "table_data": {"t": [["a", "b"]]}},
    "a table as tab-separated text": {"operators": [
        {"name": "t", "type": "table", "family": "DAT", "content": "a\tb\n1\t2\n"}]},
    "a shader in a linked build": {"standalone": False, "operators": [_glsl(shader=SHADER)]},
    "a ramp's keys as rows": {"operators": [_ramp(KEYS)]},
    "a ramp's keys as text": {"operators": [_ramp(KEYS_TEXT)]},
    "a ramp's keys as rows, linked": {"standalone": False, "operators": [_ramp(KEYS)]},
    "a ramp's keys as text, linked": {"standalone": False, "operators": [_ramp(KEYS_TEXT)]},
    "a table's rows, linked": {"standalone": False, "operators": [
        {"name": "t", "type": "table", "family": "DAT", "rows": KEYS, "file": "tables/t.tsv"}]},
    "a table as text, linked": {"standalone": False, "operators": [
        {"name": "t", "type": "table", "family": "DAT", "content": KEYS_TEXT,
         "file": "tables/t.tsv"}]},
    "a script CHOP's callbacks": {"operators": [
        {"name": "s", "type": "script", "family": "CHOP", "callbacks": "def onCook(op):\n\treturn\n"}]},
}


@BOTH
@pytest.mark.parametrize("case", list(TEXT_KEPT))
def test_every_text_the_design_carries_is_in_the_files(tmp_path, tox, case):
    """No refusal, and the build's own check finds each text where the plan puts it."""
    design = TEXT_KEPT[case]
    settled = parts.settle(design, as_tox=tox, root="p" if tox else "project1")
    assert settled.problems == [] and settled.texts
    b, _root = _build(tmp_path, design, tox)
    assert parts.missing(b._parts, b.project_dir, b._guard().planned()) == []


def test_a_link_with_no_text_is_left_to_the_design():
    """The design points the operator at a DAT and carries no shader: nothing to place."""
    settled = parts.settle({"operators": [_glsl(parameters={"pixeldat": "sh"}),
                                          _text_dat("sh", content=SHADER)]})
    assert settled.problems == [] and settled.docked_as == {} and settled.given == {}


# ---------------------------------------------------------------------------
# The build's own check
# ---------------------------------------------------------------------------
NET = {"operators": [_top("a"), _top("b"), _geo(operators=[_sphere()]),
                     _glsl(shader=SHADER),
                     {"name": "t", "type": "table", "family": "DAT", "rows": [["a", "b"]]}],
       "connections": [{"from": "a", "to": "b"}]}


def _skipping(b, method, skip):
    """Make the builder lose a part after it has read the design: ``method`` is not
    carried out for the calls ``skip`` picks."""
    real = getattr(b, method)

    def lossy(*args, **kw):
        if skip(*args, **kw):
            return None
        return real(*args, **kw)
    setattr(b, method, lossy)


LOSSES = {
    "an operator is not written": (
        "_write_operator", lambda op, path, idx: op.get("name") == "b",
        ["'b'", "TOP:null"]),
    "an operator inside a component is not written": (
        "_write_operator", lambda op, path, idx: op.get("name") == "sphere1",
        ["'geo1/sphere1'", "SOP:sphere"]),
    "a shader is not written": (
        "_write_binary_text", lambda rel, content: rel.endswith("g_pixel.text"),
        ["'g_pixel'", '"shader"', "'g'"]),
    "a table's rows are not written": (
        "_write_binary_table", lambda rel, rows: rel.endswith("t.table"),
        ["'t'", '"rows"']),
}


@BOTH
@pytest.mark.parametrize("case", list(LOSSES))
def test_a_part_lost_after_the_design_is_read_fails_the_build_and_is_named(
        tmp_path, tox, case):
    method, skip, named = LOSSES[case]
    b = _builder(tmp_path, tox)
    collapsed = []
    setattr(b, "_collapse_tox" if tox else "_collapse", lambda name: collapsed.append(name))
    _skipping(b, method, skip)
    with pytest.raises(ValueError) as stop:
        _run(b, NET, tox)
    said = str(stop.value)
    assert said.startswith("Build stopped: ")
    for word in named:
        assert word in said, (word, said)
    assert collapsed == []          # no file is made from what was written


@BOTH
def test_an_operator_written_with_another_type_fails_the_build(tmp_path, tox):
    b = _builder(tmp_path, tox)
    real = b._map_op_type
    b._map_op_type = lambda kind, *a, **kw: ("COMP:container" if kind == "geometry"
                                             else real(kind, *a, **kw))
    with pytest.raises(ValueError) as stop:
        _run(b, NET, tox)
    assert "'geo1'" in str(stop.value) and "COMP:geo" in str(stop.value) \
        and "COMP:container" in str(stop.value)


@BOTH
def test_a_build_that_lost_nothing_passes_its_own_check(tmp_path, tox):
    b, _root = _build(tmp_path, NET, tox)
    assert parts.missing(b._parts, b.project_dir, b._guard().planned()) == []
    (b.project_dir / b._parts.texts[0].dat).with_suffix(".text").unlink()
    lost = parts.missing(b._parts, b.project_dir, b._guard().planned())
    assert len(lost) == 1 and "'g_pixel'" in lost[0]


@BOTH
def test_the_check_looks_where_the_builder_writes_an_unusual_name(tmp_path, tox):
    """A name TouchDesigner takes is written as it is, and the check finds the text there.
    (An empty name, once ``.n`` and ``.text``, is refused since ticket 153, and a name with
    a space since ticket 209.)"""
    design = {"operators": [_top("a"), dict(_text_dat("1_Text"), content="hello")]}
    b, root = _build(tmp_path, design, tox)
    assert _text(b, f"{root}/1_Text.text") == "hello"
    assert parts.missing(b._parts, b.project_dir, b._guard().planned()) == []


def test_the_tool_answers_error_and_names_the_part(server, tmp_path, monkeypatch):
    """Through the build tool's own route: never SUCCESS."""
    import asyncio
    from meta_agentic.execution.tox_builder import ToxBuilder
    real = ToxBuilder._write_operator
    monkeypatch.setattr(ToxBuilder, "_write_operator",
                        lambda self, op, path, idx: None if op.get("name") == "b"
                        else real(self, op, path, idx))
    answer = asyncio.run(server._run_build(copy.deepcopy(NET), None, {}, "p",
                                           str(tmp_path), "tox"))
    assert answer["status"] == "ERROR" and "'b'" in answer["message"], answer


@pytest.mark.parametrize("route", ["network_design", "design"])
def test_the_tool_refuses_a_pair_that_cannot_be_joined(server, tmp_path, route):
    import asyncio
    design, _named = CANNOT_BE_JOINED["two types"]
    args = (copy.deepcopy(design), None) if route == "network_design" \
        else (None, copy.deepcopy(design))
    answer = asyncio.run(server._run_build(*args, {}, "p", str(tmp_path), "tox"))
    assert answer["status"] == "ERROR" and _problems(design)[0] in answer["message"], answer


def test_rows_given_twice_as_argument_and_in_the_design_are_refused(server, tmp_path):
    """``table_data`` is an argument of the tool and may also stand in the design: the
    same rows twice are one, two different sets are a refusal."""
    import asyncio

    import design_tools
    table = {"name": "t", "type": "table", "family": "DAT"}
    design = {"operators": [table], "table_data": {"t": [["a"]]}}
    same = design_tools.build(server, tmp_path / "same", design, "tox", table_data={"t": [["a"]]})
    assert same["status"] == "SUCCESS", same
    assert design_tools.cells(tmp_path / "same" / "p.tox.dir" / "p" / "t.table") == [["a"]]
    other = asyncio.run(server._run_build(copy.deepcopy(design), None, {"t": [["b"]]}, "p",
                                          str(tmp_path / "other"), "tox"))
    assert other["status"] == "ERROR" and "'t'" in other["message"] \
        and "table_data" in other["message"], other
