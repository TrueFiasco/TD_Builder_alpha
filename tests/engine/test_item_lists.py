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
        "pt1posx": "67108928 5", "pt1posy": "67108928 0", "pt1posz": "67108928 0"}
    assert v["divs"] == "0 3" and b.build_warnings == []
    toc = (tmp_path / "p.tox.toc").read_text(encoding="utf-8").split()
    assert toc.index("p/l1.cparm") == toc.index("p/l1.parm") - 1     # the other way: all lost


@pytest.mark.parametrize("kind", ["line", "point", "primitive"])
def test_a_whole_point_as_a_list_and_an_expression(tmp_path, kind):
    _, root = _build(tmp_path, dict(_line(
        pt0pos=[1, 2, 3], pt2posx={"expr": "absTime.seconds"},
        pt1color=[1, 0, 0]), type=kind))
    v = _values(root)
    assert [v[f"pt0pos{c}"] for c in "xyz"] == ["67108928 1", "67108928 2", "67108928 3"]
    assert v["pt2posx"] == "67108977 0 absTime.seconds"
    assert [v[f"pt1color{c}"].split()[1] for c in "rgba"] == ["1", "0", "0", "1"]
    assert "pt:pt0color Color" in (root / "l1.cparm").read_text(encoding="utf-8")


def test_the_number_of_points(tmp_path):
    _, root = _build(tmp_path, _line(pt=4))
    assert _values(root)["pt3posz"] == "67108928 0" and "pt" not in _values(root)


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


def test_a_point_nobody_can_read_fails_in_words(tmp_path):
    with pytest.raises(ValueError, match="'l1': 'pt0pos' = 5 cannot be read"):
        _build(tmp_path, _line(pt0pos=5))


@pytest.mark.requires_kb
def test_no_definition_without_points_and_none_for_other_operators(tmp_path):
    _, root = _build(tmp_path, _line(divs=2), {"name": "s1", "type": "line", "family": "SOP",
                                               "parameters": {"pax": 1}})
    assert list(root.glob("*.cparm")) == []


def test_a_project_gets_them_too(tmp_path):
    b = ToeBuilderBridge(str(tmp_path), verbose=False)
    b.build_from_design({"operators": [_line(pt0posx=1)]}, "p")
    assert (tmp_path / "p.toe.dir/project1/l1.cparm").read_text(encoding="utf-8") == SAVED_BY_TD
