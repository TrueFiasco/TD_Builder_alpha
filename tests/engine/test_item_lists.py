"""The points of a Line, Point or Primitive POP and the layers of a Layer Mix TOP.

TouchDesigner keeps the list's fields in a .cparm beside the operator. The builder never
wrote it, so every point of every such operator was lost and the build said SUCCESS
(found in TouchDesigner 2025.33070 on 16 December 2026). The expected lines below are what
TouchDesigner itself saved.
"""
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
import bootstrap  # noqa: E402
bootstrap.setup()

from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from core import item_lists  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402
from validation.td_rules_validator import TDRulesValidator  # noqa: E402

SAVED_BY_TD = '''?
pages 1 Points
202379544 pt Point Points 0
235942657 pt:pt0pos Position 2 0 "" "" 2 0 "" "" 2 0 "" "" Points 1
?
'''


def _line(**parameters):
    return {"name": "l1", "type": "line", "family": "POP", "parameters": parameters}


def _build(tmp_path, *ops, **design):
    b = ToxBuilder(str(tmp_path), verbose=False)
    b.build_tox({"operators": list(ops), **design}, "p")
    return b, tmp_path / "p.tox.dir" / "p"


def _values(root, name="l1"):
    lines = (root / f"{name}.parm").read_text(encoding="utf-8").splitlines()[1:-1]
    return {ln.split(" ", 1)[0]: ln.split(" ", 1)[1] for ln in lines}


@pytest.mark.requires_kb
def test_points_get_the_definition_touchdesigner_writes(tmp_path):
    b, root = _build(tmp_path, _line(pt0posx=1, pt0posy=2, pt1posx=5, divs=3))
    assert (root / "l1.cparm").read_text(encoding="utf-8") == SAVED_BY_TD
    v = _values(root)
    assert {k: v[k] for k in v if k.startswith("pt")} == {
        "pt0posx": "67108928 1", "pt0posy": "67108928 2", "pt0posz": "67108928 0",
        # TouchDesigner's own default for point 1 of a line is (1, 1, 0)
        "pt1posx": "67108928 5", "pt1posy": "67108928 1", "pt1posz": "67108928 0"}
    assert v["divs"] == "0 3" and b.build_warnings == []
    toc = (tmp_path / "p.tox.toc").read_text(encoding="utf-8").split()
    assert toc.index("p/l1.cparm") == toc.index("p/l1.parm") - 1     # the other way: all lost


@pytest.mark.requires_kb
@pytest.mark.parametrize("kind", ["line", "point", "primitive"])
def test_a_whole_point_as_a_list_and_an_expression(tmp_path, kind):
    _, root = _build(tmp_path, dict(_line(
        pt0pos=[1, 2, 3], pt2posx={"expr": "absTime.seconds"},
        pt1color=[1, 0, 0], attr0name="color"), type=kind))
    v = _values(root)
    assert [v[f"pt0pos{c}"] for c in "xyz"] == ["67108928 1", "67108928 2", "67108928 3"]
    assert v["pt2posx"] == "67108977 0 absTime.seconds"
    assert [v[f"pt1color{c}"].split()[1] for c in "rgba"] == ["1", "0", "0", "1"]
    assert "pt:pt0color Color" in (root / "l1.cparm").read_text(encoding="utf-8")


def test_the_number_of_points(tmp_path):
    _, root = _build(tmp_path, _line(pt=4))
    v = _values(root)
    assert v["pt3posz"] == "67108928 0" and "pt" not in v and "pt4posx" not in v
    assert [v[f"pt3pos{c}"].split()[1] for c in "xy"] == ["3", "3"]   # as TouchDesigner adds it


def test_a_line_keeps_its_second_point(tmp_path):
    _, root = _build(tmp_path, _line(pt0posx=4))
    v = _values(root)
    assert [v[f"pt1pos{c}"].split()[1] for c in "xyz"] == ["1", "1", "0"]


def test_expressions_listed_elsewhere_reach_a_point(tmp_path):
    _, root = _build(tmp_path, _line(pt1posx=2), expressions=[
        {"operator": "l1", "param": "pt1posy", "expression": "me.digits"}])
    assert _values(root)["pt1posy"] == "67108977 0 me.digits"


def test_layers_keep_the_name_of_their_operator(tmp_path):
    _, root = _build(tmp_path, {"name": "Noise1", "type": "noise", "family": "TOP"},
                     {"name": "m1", "type": "layermix", "family": "TOP",
                      "parameters": {"lay0top": "Noise1", "lay1bypass": True}})
    v = _values(root, "m1")
    assert v["lay0top"] == "67108928 Noise1" and v["lay1bypass"] == "67108928 on"
    assert "lay:lay0top" in (root / "m1.cparm").read_text(encoding="utf-8")


def _validate(*ops):
    network = FormatConverter().from_builder({"operators": list(ops)})
    report = TDRulesValidator(registry=object()).validate(network)
    return ([e.message for e in report.errors if e.code == "ITEM_LIST_INVALID"],
            [w.message for w in report.warnings if w.code == "ITEM_LIST_NO_EFFECT"])


@pytest.mark.requires_kb
@pytest.mark.parametrize("parameters, words", [
    ({"pt0pos": 5}, "'pt0pos' = 5 cannot be read. Write pt0posx / pt0posy / pt0posz"),
    ({"pt0pos": [1, 2, 3, 4]}, "cannot be read"),
    ({"pt0posx": [1, 2]}, "cannot be read"),
    ({"pt": 0}, "not a number of points"), ({"pt": -2}, "not a number of points"),
    ({"pt": True}, "not a number of points"), ({"pt": 2.9}, "not a number of points"),
    ({"pt": 200000}, "from 1 to 10000"), ({"pt99999posx": 1}, "at most 10000"),
    ({"attr0customname": "Posx", "pt0posx": 5}, "'pos' and 'posx'"),
    ({"pt0posx": 1, "PT0POSX": 2}, "given twice"), ({"pt1posx": 1, "pt01posx": 2}, "given twice"),
    # by the field's label: the build alone looked it up, and td_validate said valid
    ({"Position": 1}, "'pt0pos' = 1 cannot be read"),
    ({"Position": [1, 2, 3], "pt0pos": [4, 5, 6]}, "'Position' and 'pt0pos' are the same"),
])
def test_what_nobody_can_read_fails_validate_and_build_in_the_same_words(
        tmp_path, parameters, words):
    with pytest.raises(ValueError) as stopped:
        _build(tmp_path, _line(**parameters))
    errors, _ = _validate(_line(**parameters))
    assert len(errors) == 1 and words in errors[0] and errors[0] in str(stopped.value)


@pytest.mark.requires_kb
@pytest.mark.parametrize("parameters, words", [
    ({"pt1color": [1, 0, 0]}, 'attr0name "color"'),
    ({"pt1linebreak": True}, "multiplelinestrips"),
    ({"pt0tanin": [1, 2, 3]}, 'interpmethod to "cubicbeziertang"'),
    ({"pt0position": [1, 2]}, "has no such field; it has pt0posx"),
    ({"pt0pointrepeat": 2, "enablepointrepeat": True}, 'interpmethod "bspline"'),
    # (until ticket 107 with ``"attr0type": "matrix"``, which is no word of that menu and
    # now stops the build by the menu rule; five parts is a size the builder does not know)
    ({"pt0foo": 2, "attr0customname": "foo", "attr0numcomps": 5},
     "does not know how TouchDesigner stores"),
])
def test_a_field_the_operator_lacks_is_left_out_and_said(tmp_path, parameters, words):
    b, root = _build(tmp_path, _line(pt0posx=1, **parameters))
    # the switch of the repeats is itself switched off at this interpmethod, which is said beside
    # it (ticket 220)
    off = [w for w in b.build_warnings if "TouchDesigner has it switched off" in w]
    said, = [w for w in b.build_warnings if w not in off]
    assert words in said and len(off) == ("enablepointrepeat" in parameters)
    assert next(iter(parameters)) not in (root / "l1.parm").read_text(encoding="utf-8")
    assert _validate(_line(pt0posx=1, **parameters)) == ([], [said])


def _no_kb(**op):
    """td_validate's half alone, without the knowledge base."""
    return item_lists.design_item_list_findings(
        {"operators": [dict({"name": "l1"}, **op)]}, lambda node: "POP:line")


def test_a_setting_that_is_an_expression_keeps_its_field():
    on = {"expr": "op('ctl').par.On"}
    assert _no_kb(parameters={"multiplelinestrips": on, "pt0linebreak": True}) == []
    assert _no_kb(parameters={"pt0linebreak": True}, expressions={"multiplelinestrips": "1"}) == []
    assert _no_kb(parameters={"interpmethod": on, "pt0tanin": [1, 0, 0]}) == []
    # unused, it adds nothing to the file
    assert list(item_lists.point_fields("POP:line", {"multiplelinestrips": on})[0]) == ["pos"]
    [(severity, text)] = _no_kb(parameters={
        "attr0customname": "foo", "attr0numcomps": {"expr": "3"}, "pt0foo": [1, 2, 3]})
    assert severity == "warning" and "write it as a plain value" in text


def test_both_spellings_of_parameters_are_read_together():
    assert _no_kb(params={"attr0name": "color"}, parameters={"pt0color": [1, 0, 0]}) == []
    assert _no_kb(parameters={"attr0customname": "v", "attr0numcomps": 3.0, "pt0v3": 1}) == []


@pytest.mark.requires_kb
def test_td_validate_passes_the_items_of_a_design_written_with_params():
    from validation.pipeline import ValidationPipeline
    converter = FormatConverter()
    op = {"name": "l1", "type": "line", "family": "POP",
          "params": {"attr0name": "color", "pt0color": [1, 0, 0], "pt0posx": 2}}
    report = ValidationPipeline(converter.registry).validate(
        converter.from_builder({"operators": [op]}))
    assert [str(e) for stage in report.stages for e in stage.errors] == []


def test_the_fields_follow_the_settings_as_in_touchdesigner():
    """Definitions copied from operators TouchDesigner itself saved."""
    def lines(kind, **params):
        fields, _ = item_lists.point_fields(kind, params)
        return item_lists.cparm_text("pt", fields).splitlines()[3:-1]
    pos = 'pt:pt0pos Position 2 0 "" "" 2 0 "" "" 2 0 "" "" Points'
    assert lines("POP:line", interpmethod="cubicbeziertang", output="ctrlpoints") == [
        f"235942657 {pos} 1",
        '235933967 pt:pt0taninconstraint "In Tangent Constraint" 2 1 "" "" Points 4097 3 '
        'none None sym Symmetric aligned Aligned 2',
        '235942657 pt:pt0tanin "Tangent In" 2 -0.5 "" "" 2 0 "" "" 2 0 "" "" Points 3',
        '235942657 pt:pt0tanout "Tangent Out" 2 0.5 "" "" 2 0 "" "" 2 0 "" "" Points 4']
    assert lines("POP:line", enableweights="on", interpmethod="cardinal",
                 divmethod="defpersegment")[::2] == [
        '772804866 pt:pt0divs Divisions 1 3 1 1 1 1 10 2 1 "" "" Points 1',
        '772804865 pt:pt0weight Weight 1 3 0.0001 0.0001 1 1 10 2 1 "" "" Points 3']
    assert lines("POP:line", multiplelinestrips=True) == [
        '235933955 pt:pt0linebreak "Line Break" 2 0 "" "" Points 1', f"235942657 {pos} 2"]
    assert lines("POP:primitive", attr0name="color") == [
        f"235942657 {pos} 1",
        '235938817 pt:pt0color Color 2 1 "" "" 2 1 "" "" 2 1 "" "" 2 1 "" "" Points 2']
    assert lines("POP:point", createp="off", attr0customname="LSInfo", attr0type="uint",
                 attr0numcomps=2) == ['235934210 pt:pt0lsinfo Lsinfo 2 0 "" "" 2 0 "" "" Points 1']


def test_a_line_with_everything_on_is_what_touchdesigner_saved():
    """Saved by 2025.33070, but for the colour's default: that is 2025.33550's (ticket 163)."""
    fields, _ = item_lists.point_fields("POP:line", dict(
        multiplelinestrips=True, interpmethodpersegment=True, enableweights=True,
        enabletangent=True, enablepointrepeat=True, interpmethod="cubicbeziertang",
        divmethod="defpersegment", attr0name="color"))
    assert item_lists.cparm_text("pt", fields) == """?
pages 1 Points
202379544 pt Point Points 0
235933955 pt:pt0linebreak "Line Break" 2 0 "" "" Points 1
772804866 pt:pt0divs Divisions 1 3 1 1 1 1 10 2 1 "" "" Points 2
235942657 pt:pt0pos Position 2 0 "" "" 2 0 "" "" 2 0 "" "" Points 3
235933967 pt:pt0method Method 2 0 "" "" Points 4097 4 linear Linear cardinal \
"Cardinal (Interpolating)" bspline BSpline cubicbeziertang "Cubic Bezier With Tangents" 4
772804865 pt:pt0weight Weight 1 3 0.0001 0.0001 1 1 10 2 1 "" "" Points 5
235933967 pt:pt0taninconstraint "In Tangent Constraint" 2 1 "" "" Points 4097 3 \
none None sym Symmetric aligned Aligned 6
235942657 pt:pt0tanin "Tangent In" 2 -0.5 "" "" 2 0 "" "" 2 0 "" "" Points 7
235942657 pt:pt0tanout "Tangent Out" 2 0.5 "" "" 2 0 "" "" 2 0 "" "" Points 8
235938817 pt:pt0color Color 2 0 "" "" 2 0 "" "" 2 0 "" "" 2 1 "" "" Points 9
772804866 pt:pt0pointrepeat "Point Repeat" 1 3 1 1 1 1 10 2 1 "" "" Points 10
?
""".replace("\\\n", "")


@pytest.mark.parametrize("curve, fields", [
    ("linear", []), ("cardinal", ["weight"]), ("bspline", ["weight", "pointrepeat"]),
    ("cubicbeziertang", ["taninconstraint", "tanin", "tanout"]), ("cubicbezier", ["weight"]),
    ("quadraticbezier", ["weight"])])
def test_the_curve_type_decides_as_measured_in_touchdesigner(curve, fields):
    on = dict(interpmethod=curve, enableweights=1, enabletangent=1, enablepointrepeat=1)
    assert list(item_lists.point_fields("POP:line", on)[0]) == ["pos"] + fields
    assert list(item_lists.point_fields("POP:line", dict(on, interpmethodpersegment=1))[0]) == [
        "pos", "method", "weight", "taninconstraint", "tanin", "tanout", "pointrepeat"]
    assert list(item_lists.point_fields("POP:line", dict(
        interpmethod=curve, interpmethodpersegment=1))[0]) == ["pos", "method"]


@pytest.mark.parametrize("kind, size, code", [
    ("double", 3, 235934465), ("int", 3, 235934466), ("uint", 3, 235934466),
    ("dir", 3, 235934465), ("ddir", 3, 235934465), ("color", 4, 235934721),
    ("dcolor", 4, 235934721), ("quat", 4, 235934721), ("dquat", 4, 235934721)])
def test_the_type_of_an_attribute_decides_its_size(kind, size, code):
    fields, unknown = item_lists.point_fields("POP:point", dict(
        attr0customname="foo", attr0type=kind, attr0numcomps="3"))
    assert item_lists.cparm_text("pt", fields).splitlines()[4] == (
        f"{code} pt:pt0foo Foo " + " ".join(['2 0 "" ""'] * size) + " Points 2")
    assert unknown == []


@pytest.mark.parametrize("pop, left_out, definition", [
    ("POP:line", 0.4, "2 0.4"), ("POP:primitive", 0.4, "2 0"), ("POP:point", 0, "2 0")])
def test_a_point_left_out_takes_the_value_of_its_custom_attribute(pop, left_out, definition):
    cparm, _r, values, _e, _w = item_lists.take(
        pop, {"attr0customname": "foo", "attr0value0": 0.4, "pt1foo": 2, "addpts": 1}, "l1")
    assert dict(values)["pt0foo"] == left_out and dict(values)["pt1foo"] == 2
    assert f"pt:pt0foo Foo {definition} " in cparm


_SET = {"attr0value0": 0.2, "attr0value1": 0.3, "attr0value2": 0.4, "attr0value3": 0.5}
_NAMES = {"color": "rgba", "tex": "123", "n": "123", "pointscale": [""], "linewidth": [""]}


def _left_out(pop, name, **settings):
    """What a point holds that a design names by its position alone, and the definition."""
    cparm, _r, values, errors, warnings = item_lists.take(
        pop, {"attr0name": name, "addpts": 1, "pt2posx": 5, **settings}, "l1")
    assert errors == warnings == []
    points = [[dict(values)[f"pt{i}{name}{s}"] for s in _NAMES[name]] for i in range(3)]
    assert points[0] == points[1] == points[2]
    definition = next(ln for ln in cparm.splitlines() if f" pt:pt0{name} " in ln)
    return points[0], [float(x) for x in re.findall(r'2 (\S+) "" ""', definition)]


@pytest.mark.parametrize("name, untouched, when_set", [
    ("color", [0, 0, 0, 1], [0.1, 0.15, 0.2, 0.5]),     # the colour is multiplied by its alpha
    ("tex", [0, 0, 0], [0.2, 0.3, 0.4]), ("n", [0, 0, 0], [0.2, 0.3, 0.4]),
    ("pointscale", [0], [0.2]), ("linewidth", [0], [0.2])])
def test_a_line_point_takes_the_value_of_a_built_in_attribute_too(name, untouched, when_set):
    """Read from operators made in TouchDesigner 2025.33550, as value and as the default of the
    definition (ticket 163). Before that build a Line POP ignored attrNvalue for these names."""
    assert _left_out("POP:line", name) == (untouched, untouched)
    assert _left_out("POP:line", name, **_SET) == (when_set, when_set)


@pytest.mark.parametrize("pop", ["POP:point", "POP:primitive"])
@pytest.mark.parametrize("name, fixed", [
    ("color", [1, 1, 1, 1]), ("tex", [0, 0, 0]), ("n", [0, 0, 1]), ("pointscale", [1]),
    ("linewidth", [1])])
def test_the_other_two_pops_keep_the_defaults_of_a_built_in_attribute(pop, name, fixed):
    assert _left_out(pop, name) == (fixed, fixed)     # 2025.33550, ticket 163


@pytest.mark.parametrize("premultcolor, attribute, point", [
    (False, [0.8, 0.4, 0.2, 0.25], [0.2, 0.1, 0.05, 0.25]),
    (False, [1, 0.6, 0.4, 0.5], [0.5, 0.3, 0.2, 0.5]),
    (True, [0.2, 0.3, 0.4, 0.5], [0.1, 0.15, 0.2, 0.5])])
def test_the_colour_of_a_new_point_is_multiplied_by_its_alpha(premultcolor, attribute, point):
    """All three read in 2025.33550: premultcolor decides what the geometry gets, not this."""
    values = {f"attr0value{i}": v for i, v in enumerate(attribute)}
    assert _left_out("POP:line", "color", premultcolor=premultcolor, **values) == (point, point)


def test_the_rest_of_a_half_given_colour_is_the_attributes():
    _c, _r, values, _e, _w = item_lists.take("POP:line", {"attr0name": "color", "pt0colorr": 1}, "l1")
    assert [dict(values)[f"pt0color{c}"] for c in "rgba"] == [1, 0, 0, 1]


@pytest.mark.parametrize("pop, fourth", [("POP:line", 1), ("POP:primitive", 1), ("POP:point", 0)])
def test_the_fourth_component_of_an_attribute_starts_at_one(pop, fourth):
    """attrNvalue3 starts at 1 where the operator has it; a Point POP has no attrNvalue."""
    _c, _r, values, _e, _w = item_lists.take(pop, {
        "attr0customname": "foo", "attr0numcomps": "4", "attr0value0": 0.4, "pt0posx": 1,
        "addpts": 1}, "l1")
    first = 0 if pop == "POP:point" else 0.4
    assert [dict(values)[f"pt0foo{c}"] for c in "1234"] == [first, 0, 0, fourth]


@pytest.mark.requires_kb
@pytest.mark.parametrize("builder", [ToeBuilderBridge, ToxBuilder])
def test_a_colour_set_on_the_attribute_reaches_the_points_of_the_file(tmp_path, builder):
    """A red line whose points are named by their position alone was built white."""
    b = builder(tmp_path, verbose=False)
    design = {"operators": [_line(attr0name="color", attr0value0=1, pt0pos=[0, 0, 0],
                                  pt1pos=[1, 0, 0])]}
    (b.build_tox if builder is ToxBuilder else b.build_from_design)(design, "p")
    parm = next(tmp_path.rglob("l1.parm"))
    v = _values(parm.parent)
    assert [v[f"pt{i}color{c}"].split()[1] for i in (0, 1) for c in "rgba"] == ["1", "0", "0", "1"] * 2


@pytest.mark.parametrize("name, settings", [
    ("pointrepeat", {"enablepointrepeat": 1, "interpmethod": "bspline"}),
    ("weight", {"enableweights": 1, "interpmethod": "cardinal"}), ("pos", {})])
def test_an_attribute_named_like_a_setting_of_the_points_is_refused(name, settings):
    params = dict(settings, attr0customname=name, pt0posx=1)
    errors = item_lists.take("POP:line", params, "l1")[3]
    assert any(f"pt0{name}" in e and "rename the attribute" in e for e in errors)
    if settings:    # the setting is off: the name is free
        assert item_lists.take("POP:line", {"attr0customname": name, "pt0posx": 1}, "l1")[3] == []


def test_a_point_pop_is_not_told_to_use_line_settings():
    _c, _r, _v, _e, warnings = item_lists.take(
        "POP:point", {"pt0weight": 2, "pt0pointrepeat": 2, "pt0linebreak": 1, "pt0posx": 1}, "p1")
    assert len(warnings) == 3
    assert all("only the points of a Line POP have it" in w for w in warnings)


def test_divisions_follow_an_output_that_cannot_be_judged():
    def has(output, used=frozenset()):
        return "divs" in item_lists.point_fields(
            "POP:line", {"divmethod": "defpersegment", "output": output}, used)[0]
    assert has("subdivlines") and not has("ctrlpoints")
    assert not has({"expr": "me.name"}) and has({"expr": "me.name"}, frozenset({"divs"}))


@pytest.mark.requires_kb
def test_a_custom_attribute_reaches_its_points(tmp_path):
    b, root = _build(tmp_path, dict(_line(
        attr0name="custom", attr0customname="Rgb", attr0numcomps="3", pt0rgb=[1, 2, 3],
        pt1rgb2=7), type="point"))
    v = _values(root)
    assert [v[f"pt0rgb{n}"].split()[1] for n in "123"] == ["1", "2", "3"]
    assert v["pt1rgb2"] == "67108928 7" and b.build_warnings == []


def test_a_primitive_pop_says_what_its_points_need(tmp_path):
    b, _ = _build(tmp_path, dict(_line(pt0posx=1), type="primitive"))
    assert len(b.build_warnings) == 1 and "addpts" in b.build_warnings[0]


@pytest.mark.requires_kb
def test_a_field_given_by_its_label(tmp_path):
    _, root = _build(tmp_path, _line(Position=[1, 2, 3]))
    assert _values(root)["pt0posz"] == "67108928 3"
    with pytest.raises(ValueError, match="same parameter"):
        _build(tmp_path, _line(Position=[1, 2, 3], pt0pos=[4, 5, 6]))


@pytest.mark.requires_kb
def test_a_label_nobody_knows_is_left_out_and_said(tmp_path):
    b, root = _build(tmp_path, _line(**{"No Such Label": 1, "divs": 3}))
    assert list(_values(root)) == ["divs"]
    assert len(b.build_warnings) == 1 and "'No Such Label'" in b.build_warnings[0]


def test_the_design_is_never_written_to(tmp_path):
    op = _line(pt0pos=[1, 2, 3], pt=3)
    before = repr(op)
    _build(tmp_path, op)
    assert repr(op) == before


@pytest.mark.requires_kb
def test_no_definition_without_points_and_none_for_other_operators(tmp_path):
    _, root = _build(tmp_path, _line(divs=2), {"name": "s1", "type": "line", "family": "SOP",
                                               "parameters": {"pax": 1}})
    assert list(root.glob("*.cparm")) == []


def test_a_project_gets_them_too(tmp_path):
    b = ToeBuilderBridge(str(tmp_path), verbose=False)
    b.build_from_design({"operators": [_line(pt0posx=1)]}, "p")
    assert (tmp_path / "p.toe.dir/project1/l1.cparm").read_text(encoding="utf-8") == SAVED_BY_TD
