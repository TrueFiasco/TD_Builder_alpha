"""Ticket 213: four values that passed as something else. td_validate called the designs
valid, and a build wrote something they did not say or ended with an internal error:

  ``"expressions": {"period": null}``  wrote ``period 0``. ``null`` says that no expression
                                       is given, and so does an empty text: a value the
                                       design gives beside it stands, and with none the
                                       parameter is refused by name.
  ``"t": [5]``, ``"t": []``            wrote the list as text under the group's name.
                                       Refused with the number of values it needs.
  ``"operators": [null]``              ended a .toe build with an internal error, and inside
                                       a component both builds. Refused, one sentence.
  ``null`` in a cell of a table        wrote the text ``None``. It is an empty cell.
"""
import asyncio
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
from core.format_converter import DesignError, FormatConverter  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")
BOTH_MODES = pytest.mark.parametrize("mode", ["toe", "tox"])


def _op(name="n1", kind="noise", family="TOP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _box(**kw):
    return _op("c", "base", "COMP", **kw)


def _one(**kw):
    return {"operators": [_op(**kw)]}


def _listed(expression, **kw):
    return {"operators": [_op(**kw)], "expressions": [
        {"operator": "n1", "param": "period", "expression": expression}]}


# label -> a design that gives no expression, and no value either, for n1's period
NO_EXPRESSION = {
    "null": _one(expressions={"period": None}),
    "an empty text": _one(expressions={"period": ""}),
    "null inside a component": {"operators": [_box(operators=[
        _op(expressions={"period": None})])]},
    "null listed at design level": _listed(None),
    "null in the design's object": {"operators": [_op()], "expressions": {"n1/period": None}},
    "null in the operator's own list": _one(expressions=[{"param": "period",
                                                         "expression": None}]),
}
# label -> (a design that gives a value or an expression beside it, the line written)
STANDS = {
    "a value": (_one(parameters={"period": 3}, expressions={"period": None}), "period 0 3"),
    "a value, listed": (_listed(None, parameters={"period": 3}), "period 0 3"),
    "a value in an object": (_one(parameters={"period": {"value": 3, "mode": "constant"}},
                                  expressions={"period": ""}), "period 0 3"),
    "an expression": (_one(parameters={"period": {"expr": "me.digits"}},
                           expressions={"period": None}), "period 49 0 me.digits"),
    "an expression of its own, null listed": (
        _listed(None, expressions={"period": "me.digits"}), "period 49 0 me.digits"),
}
# label -> (parameters, the parameter named, what the sentence says is needed)
TOO_FEW = {
    "one value": ({"t": [5]}, "t", ("needs 3 values", "tx, ty, tz", '"tx": ')),
    "none": ({"t": []}, "t", ("needs 3 values", "tx, ty, tz")),
    "one expression": ({"t": [{"expr": "me.digits"}]}, "t", ("needs 3 values",)),
    "one value in an object": ({"r": {"value": [5]}}, "r", ("needs 3 values", "rx, ry, rz")),
    "a colour": ({"rgba": [1]}, "rgba", ("needs 4 values", "colora")),
    "two fields": ({"uv": [1]}, "uv", ("needs 2 values", "u, v")),
    "a name some operators have themselves": ({"size": [5]}, "size",
                                              ("needs 3 values", '{"size": 5}')),
    "a numbered list with none": ({"fromrange": []}, "fromrange",
                                  ("at least one value", "fromrange1, fromrange2")),
}
PLACES = {
    "parameters": lambda params: {"operators": [_op(parameters=params)]},
    "params": lambda params: {"operators": [_op(params=params)]},
    "inside a component": lambda params: {"operators": [_box(
        operators=[_op(parameters=params)])]},
}
# label -> (a design with an entry that is no object, the place of it)
NO_OBJECT = {
    "null alone": ({"operators": [None]}, "operators[0]"),
    "null beside an operator": ({"operators": [_op(), None]}, "operators[1]"),
    "a text": ({"operators": [_op(), "noise"]}, "operators[1]"),
    "a list": ({"operators": [[]]}, "operators[0]"),
    "a container": ({"operators": [_op()], "containers": [None]}, "containers[0]"),
    "in a component": ({"operators": [_box(operators=[_op(), None])]},
                       "operators[0].operators[1]"),
    "in a component, alone": ({"operators": [_box(operators=[None])]},
                              "operators[0].operators[0]"),
    "in children": ({"operators": [_box(children=[_op(), 5])]}, "operators[0].children[1]"),
    "in network": ({"operators": [_box(network={"operators": [_op(), None]})]},
                   "operators[0].network.operators[1]"),
    "in a container": ({"containers": [{"name": "c", "operators": [_op(), None]}]},
                       "containers[0].operators[1]"),
    "a container in a component": ({"operators": [_box(operators=[_op()], containers=[None])]},
                                   "operators[0].containers[0]"),
}


def _converted(design):
    return FormatConverter(registry=object()).from_builder(copy.deepcopy(design))


def _refused(design):
    with pytest.raises(DesignError) as stop:
        _converted(design)
    return list(stop.value.problems)


def _files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def _class_build(folder, design, mode):
    """The builder class itself, without the tool in front of it."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    if mode == "tox":
        ToxBuilder(str(folder), verbose=False).build_tox(copy.deepcopy(design), "p")
    else:
        ToeBuilderBridge(str(folder), verbose=False).build_from_design(copy.deepcopy(design), "p")
    return _files(folder)


def _refused_by_the_builder(folder, design, mode):
    with pytest.raises(ValueError) as stop:
        _class_build(folder, design, mode)
    assert _files(folder) == {}, "refused before a file is written"
    return str(stop.value)


# ---------------------------------------------------------------------------
# null as an expression
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("label", list(NO_EXPRESSION))
def test_an_expression_that_is_not_given_is_refused_by_name(label):
    problem, = _refused(NO_EXPRESSION[label])
    assert problem.startswith("'n1': parameter 'period' is ") and '{"expr": ' in problem


def test_it_has_the_sentence_the_same_value_has_as_an_object():
    assert _refused(NO_EXPRESSION["null"]) == _refused(_one(parameters={"period": {"expr": None}}))


@BOTH_MODES
@pytest.mark.parametrize("label", list(NO_EXPRESSION))
def test_no_builder_writes_a_zero_for_it(tmp_path, label, mode):
    assert _refused_by_the_builder(tmp_path, NO_EXPRESSION[label], mode) \
        == _refused(NO_EXPRESSION[label])[0]


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("label", list(STANDS))
def test_what_the_design_gives_beside_it_stands(tmp_path, label, mode):
    design, line = STANDS[label]
    assert len(_converted(design).operators) == 1
    written = _class_build(tmp_path, design, mode)
    parm = next(v for k, v in written.items() if k.endswith("n1.parm")).decode()
    assert line in parm.splitlines(), parm


# ---------------------------------------------------------------------------
# A list with too few values for a parameter of several fields
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("place", list(PLACES))
@pytest.mark.parametrize("label", list(TOO_FEW))
def test_a_list_with_too_few_values_is_refused(label, place):
    params, named, needs = TOO_FEW[label]
    problem, = _refused(PLACES[place](params))
    assert problem.startswith(f"'n1': parameter '{named}' is "), problem
    for part in needs:
        assert part in problem, problem


@BOTH_MODES
@pytest.mark.parametrize("label", list(TOO_FEW))
def test_no_builder_writes_the_list_as_text(tmp_path, label, mode):
    design = PLACES["parameters"](TOO_FEW[label][0])
    assert _refused_by_the_builder(tmp_path, design, mode) == _refused(design)[0]


@pytest.mark.parametrize("params", [{"t": [1, 2]}, {"color": [1, 0, 0]}, {"fromrange": [5]},
                                    {"t": 5}, {"period": [3]}])
def test_lists_that_are_read_as_before(params):
    """Two values are the whole of ``t`` on a Transform TOP, three those of a colour without
    alpha. A list for a parameter of one field is named by a warning of the build."""
    assert len(_converted(PLACES["parameters"](params)).operators) == 1


# ---------------------------------------------------------------------------
# An entry that is no object
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("label", list(NO_OBJECT))
def test_an_entry_that_is_no_object_is_named_by_its_place(label):
    design, place = NO_OBJECT[label]
    problem, = _refused(design)
    assert problem.startswith(f"{place} is not an object. Write each "), problem


@BOTH_MODES
@pytest.mark.parametrize("label", list(NO_OBJECT))
def test_both_builders_refuse_it_in_the_same_words(tmp_path, label, mode):
    design = NO_OBJECT[label][0]
    assert _refused_by_the_builder(tmp_path, design, mode) == _refused(design)[0]


# ---------------------------------------------------------------------------
# A cell that is null
# ---------------------------------------------------------------------------
WITH_NULL = [["a", None, "c"], [None, "b"], ["d", None]]
WITHOUT = [["a", "", "c"], ["", "b"], ["d", ""]]


def _table(where, rows):
    if where == "table_data":
        return {"operators": [_op("t", "table", "DAT")], "table_data": {"t": rows}}
    return {"operators": [_op("t", "table", "DAT", **{where: rows})]}


@BOTH_MODES
@pytest.mark.parametrize("where", ["rows", "content", "data", "tableData", "table_data"])
def test_a_null_cell_is_an_empty_cell(tmp_path, where, mode):
    null = _class_build(tmp_path / "null", _table(where, WITH_NULL), mode)
    empty = _class_build(tmp_path / "empty", _table(where, WITHOUT), mode)
    assert null == empty != {}
    assert not any(b"None" in data for name, data in null.items() if name.endswith(".table"))


@BOTH_MODES
def test_a_null_row_is_an_empty_row(tmp_path, mode):
    """td_validate called it valid and the build ended with an internal error."""
    null = _class_build(tmp_path / "null", _table("rows", [None, ["a"], None, ["b"]]), mode)
    empty = _class_build(tmp_path / "empty", _table("rows", [[], ["a"], [], ["b"]]), mode)
    assert null == empty != {}


@BOTH_MODES
@pytest.mark.parametrize("rows", [[[None]], [None], [[None, None], None]])
def test_a_table_of_nothing_but_null_is_built(tmp_path, rows, mode):
    written = _class_build(tmp_path, _table("rows", rows), mode)
    table = next(v for k, v in written.items() if k.endswith("t.table"))
    assert b"None" not in table


def test_a_linked_table_has_an_empty_cell_too():
    from meta_agentic.execution.toe_builder_bridge import _table_text
    assert _table_text([["a", None, "c"], None, [None, 1]]) == "a\t\tc\n\n\t1\n"


def test_a_null_cell_and_an_empty_one_are_the_same_rows():
    import design_build
    assert design_parts.same_text(WITH_NULL, WITHOUT)
    design, refusal = design_build.with_table_data(
        {"operators": [], "table_data": {"t": WITH_NULL}}, {"t": WITHOUT})
    assert refusal is None and design["table_data"]["t"] in (WITH_NULL, WITHOUT)


# ---------------------------------------------------------------------------
# Through both tools
# ---------------------------------------------------------------------------
def _through_the_tools(server, monkeypatch, folder, design, mode):
    """(td_validate's answer, the build's answer, the files written)"""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def packed(ending):
        def write(self, name):
            path = Path(self.output_dir) / f"{name}.{ending}"
            path.write_bytes(b"packed " * 60)
            return path
        return write

    monkeypatch.setattr(ToeBuilderBridge, "_collapse", packed("toe"))
    monkeypatch.setattr(ToxBuilder, "_collapse_tox", packed("tox"))
    ask = lambda tool, **arguments: json.loads(asyncio.run(  # noqa: E731
        server.call_tool(tool, copy.deepcopy(arguments)))[0].text)
    return (ask("td_validate", network=design),
            ask("td_build_project", design=design, project_name="p", output_dir=str(folder),
                mode=mode), _files(folder))


REFUSED_BY_BOTH = {
    **{f"expression, {k}": v for k, v in NO_EXPRESSION.items()},
    **{f"list, {k}": PLACES["parameters"](v[0]) for k, v in TOO_FEW.items()},
    **{f"entry, {k}": v[0] for k, v in NO_OBJECT.items()},
}


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("label", list(REFUSED_BY_BOTH))
def test_both_tools_refuse_in_one_sentence(server, tmp_path, monkeypatch, label, mode):
    verdict, answer, files = _through_the_tools(
        server, monkeypatch, tmp_path / "out", REFUSED_BY_BOTH[label], mode)
    assert verdict["valid"] is False
    said, = [e["message"] for e in verdict["errors"]]
    assert answer["status"] == "ERROR" and answer["message"] == said, answer
    assert files == {}


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("where", ["rows", "table_data"])
def test_both_tools_take_a_table_with_a_null_cell(server, tmp_path, monkeypatch, where, mode):
    verdict, answer, files = _through_the_tools(
        server, monkeypatch, tmp_path / "out", _table(where, [["a"], None, *WITH_NULL]), mode)
    assert verdict["valid"] is True, verdict
    assert answer["status"] == "SUCCESS", answer
    assert not any(b"None" in data for name, data in files.items() if name.endswith(".table"))


def test_the_guide_says_what_a_null_cell_is():
    """The designer's page on ``table_data``, and the tool's own argument."""
    page = (_REPO_ROOT / "Agents/experts/td_designer/build.md").read_text(encoding="utf-8")
    assert "`null` is an empty cell" in page
