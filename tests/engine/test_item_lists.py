"""The points of a Line, Point or Primitive POP and the layers of a Layer Mix TOP.

TouchDesigner keeps the list's fields in a .cparm beside the operator. The builder never
wrote it, so every point of every such operator was lost and the build said SUCCESS
(found in TouchDesigner 2025.33070 on 16 December 2026). The expected lines below are what
TouchDesigner itself saved.
"""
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
    ({"pt0pointscale": 2, "attr0name": "pointscale"}, "does not know how TouchDesigner stores"),
])
def test_a_field_the_operator_lacks_is_left_out_and_said(tmp_path, parameters, words):
    b, root = _build(tmp_path, _line(pt0posx=1, **parameters))
    assert len(b.build_warnings) == 1 and words in b.build_warnings[0]
    assert next(iter(parameters)) not in (root / "l1.parm").read_text(encoding="utf-8")
    assert _validate(_line(pt0posx=1, **parameters)) == ([], b.build_warnings)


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
    assert lines("POP:line", enableweights="on", divmethod="defpersegment")[::2] == [
        '772804866 pt:pt0divs Divisions 1 3 1 1 1 1 10 2 1 "" "" Points 1',
        '772804865 pt:pt0weight Weight 1 3 0.0001 0.0001 1 1 10 2 1 "" "" Points 3']
    assert lines("POP:line", multiplelinestrips=True, attr0name="color") == [
        '235933955 pt:pt0linebreak "Line Break" 2 0 "" "" Points 1', f"235942657 {pos} 2",
        '235938817 pt:pt0color Color 2 1 "" "" 2 1 "" "" 2 1 "" "" 2 1 "" "" Points 3']
    assert lines("POP:point", createp="off", attr0customname="LSInfo", attr0type="uint",
                 attr0numcomps=2) == ['235934210 pt:pt0lsinfo Lsinfo 2 0 "" "" 2 0 "" "" Points 1']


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
