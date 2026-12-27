"""Ticket 97: the rows of a table have one meaning, and what is built is those rows.

The code review of December 2026 (findings 29, 30, 32, 35 and 38) found that the places
which read a table's rows read them differently, and that the build's own check read the
file with the writer's code:

  a flat list (``"rows": ["a", "b", "c"]``)   one row for the writer, three for the check,
      so the build stopped and blamed the builder for a table it had written right.
  a table in a linked build                   written to ``tables/<name>.tsv`` and then
      not looked for there.
  Windows line ends                           left a carriage return in the last cell of
      every row; the check read the text with the same function and saw nothing.
  a cell of 256 bytes or more                 a Python error; a table of 256 rows or more
      was written with a row count TouchDesigner reads as another number, and SUCCESS.
  one table's rows given in two places        refused, though they were the same rows.

``design_parts.table_rows`` says what rows a value stands for, and every reader asks it.
These tests go through the two tools as a caller sees them and read the files with a
decoder of their own (``design_tools.cells``), written from tables TouchDesigner saved.
"""
import copy
from pathlib import Path

import pytest

from design_tools import BOTH, build, built, cells, refusal, refused, run, shown, tsv

from core import design_parts as parts  # design_tools has set the paths up

KEYS = [["pos", "r", "g", "b", "a"], ["0", "0", "0", "0", "1"], ["1", "1", "1", "1", "1"]]
GRID = [["name", "value"], ["a", "1"], ["b", "2"]]

# label: (what the design gives, the rows it stands for)
SHAPES = {
    "a flat list": (["a", "b", "c"], [["a", "b", "c"]]),
    "a flat list of one": (["a"], [["a"]]),
    "a flat list of numbers": ([1, 2.5, 3], [["1", "2.5", "3"]]),
    "a list of rows": ([["a", "b"], ["1", "2"]], [["a", "b"], ["1", "2"]]),
    "one row": ([["a", "b", "c"]], [["a", "b", "c"]]),
    "one column": ([["a"], ["b"], ["c"]], [["a"], ["b"], ["c"]]),
    "rows of unequal length": ([["a", "b", "c"], ["1"]], [["a", "b", "c"], ["1"]]),
    "a row, then a bare item": ([["a", "b"], "cd"], [["a", "b"], ["cd"]]),
    "a bare item, then a row": (["ab", ["c", "d"]], [["ab"], ["c", "d"]]),
    "text, one row a line": ("name\tvalue\na\t1\nb\t2", GRID),
    "text with Windows line ends": ("name\tvalue\r\na\t1\r\nb\t2\r\n", GRID),
    "text with old Mac line ends": ("name\tvalue\ra\t1\rb\t2\r", GRID),
    "text whose rows begin with an empty cell": ("\tx\n\ty\n", [["", "x"], ["", "y"]]),
    "an empty row first": ([[""], ["a", "b"]], [[""], ["a", "b"]]),
    "empty rows between and last": ([["a", "b"], [""], ["c", "d"], [""]],
                                    [["a", "b"], [""], ["c", "d"], [""]]),
    "null cells": ([["a", None], [None], ["b", "c"]], [["a", ""], [""], ["b", "c"]]),
    "a flat list with null": (["a", None, "c"], [["a", "", "c"]]),
    "a cell of 300 bytes": ([["k", "x" * 300], ["l", "y"]], [["k", "x" * 300], ["l", "y"]]),
    "a table of 300 rows": ([[i, "v"] for i in range(300)], [[str(i), "v"] for i in range(300)]),
    "a table of 300 columns": ([["c"] * 300, ["d"] * 300], [["c"] * 300, ["d"] * 300]),
}
# where a design gives them: (what goes on the operator, what goes beside the operators)
PLACES = {
    "text": lambda value: ({"text": value}, {}),
    "rows": lambda value: ({"rows": value}, {}),
    "content": lambda value: ({"content": value}, {}),
    "data": lambda value: ({"data": value}, {}),
    "tableData": lambda value: ({"tableData": value}, {}),
    "the design's table_data": lambda value: ({}, {"table_data": {"table1": value}}),
}


def _shapes(place):
    """{a shape the place takes: its number}: a text stands in the field of a text; the
    fields of rows, and ``table_data``, take a list."""
    return {shape: i for i, (shape, (value, _rows)) in enumerate(SHAPES.items())
            if place in ("text", "content") or not isinstance(value, str)}


# the two arguments a design comes in, one with each mode: they are one path in the tool
ROUTES = pytest.mark.parametrize("route, mode", [("network_design", "toe"), ("design", "tox")])


def _design(shape, place):
    on_the_operator, beside = PLACES[place](copy.deepcopy(SHAPES[shape][0]))
    return {"operators": [{"name": "table1", "type": "table", "family": "DAT",
                           **on_the_operator}], **beside}


def _padded(rows):
    """Rows as a ``.table`` file holds them: every row as long as the longest."""
    width = max(len(row) for row in rows)
    return [row + [""] * (width - len(row)) for row in rows]


# ---------------------------------------------------------------------------
# The one function
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("shape", list(SHAPES))
def test_the_rows_a_value_stands_for(shape):
    value, rows = SHAPES[shape]
    assert parts.table_rows(copy.deepcopy(value)) == rows


@pytest.mark.parametrize("value", [None, [], "", "  \n", {}, 7])
def test_nothing_is_no_rows(value):
    assert parts.table_rows(value) == []


def test_one_set_of_rows_in_two_shapes_is_the_same():
    assert parts.same_text(["a", "b", "c"], [["a", "b", "c"]])
    assert parts.same_text("a\tb\r\nc\td\r\n", [["a", "b"], ["c", "d"]])
    assert parts.same_text([["a", "b"], ["c"]], [["a", "b"], ["c", ""]])
    assert not parts.same_text(["a", "b", "c"], [["a"], ["b"], ["c"]])
    assert not parts.same_text("a\tb", [["a"], ["b"]])


# ---------------------------------------------------------------------------
# The builders, without the KB
# ---------------------------------------------------------------------------
# Every shape in one design, a table (or a ramp) a shape: one build for each place and mode.
def _every_shape(place):
    ops, beside = [], {}
    for shape, i in _shapes(place).items():
        on_the_operator, data = PLACES[place](copy.deepcopy(SHAPES[shape][0]))
        ops.append({"name": f"t{i}", "type": "table", "family": "DAT", **on_the_operator})
        if data:
            beside[f"t{i}"] = data["table_data"]["table1"]
    return {"operators": ops, **({"table_data": beside} if beside else {})}


def _ramps(shapes):
    """A Ramp TOP a shape: its keys land in the Table DAT the build docks to it."""
    return {"operators": [{"name": f"r{i}", "type": "ramp", "family": "TOP",
                           "keys": copy.deepcopy(SHAPES[shape][0])}
                          for i, shape in enumerate(shapes)]}


@BOTH
@pytest.mark.parametrize("place", list(PLACES))
def test_the_builder_writes_those_rows_and_its_check_passes(tmp_path, place, tox):
    top, _b = run(tmp_path, _every_shape(place), tox)
    for shape, i in _shapes(place).items():
        assert cells(top / f"t{i}.table") == _padded(SHAPES[shape][1]), shape


@BOTH
def test_a_helper_s_table_is_read_the_same(tmp_path, tox):
    top, _b = run(tmp_path, _ramps(SHAPES), tox)
    for i, shape in enumerate(SHAPES):
        assert cells(top / f"r{i}_keys.table") == _padded(SHAPES[shape][1]), shape


@BOTH
def test_a_linked_build_writes_a_helper_s_table_to_its_file(tmp_path, tox):
    """Finding 30: the rows are in ``tables/ramp1_keys.tsv`` too, a .tox's in the folder of
    its component, and the build's check looks for them there. As a list they ended in a Python error."""
    top, _b = run(tmp_path, {"standalone": False, **_ramps(SHAPES)}, tox)
    for i, shape in enumerate(SHAPES):
        assert tsv(tmp_path / "tables" / ("p" if tox else "") / f"r{i}_keys.tsv") == \
            SHAPES[shape][1], shape
        assert shown(top, f"r{i}_keys", tmp_path) == SHAPES[shape][1], shape


@BOTH
@pytest.mark.parametrize("place", list(PLACES))
def test_a_linked_table_s_file_holds_its_rows_wherever_they_are_given(tmp_path, place, tox):
    """A Table DAT that names a file. The rows of ``table_data`` never reached the file: it
    was written empty, and the build answered SUCCESS."""
    design = _design("a list of rows", place)
    design["operators"][0]["file"] = "tables/t.tsv"
    top, _b = run(tmp_path, {"standalone": False, **design}, tox)
    assert tsv(tmp_path / "tables" / "t.tsv") == [["a", "b"], ["1", "2"]]
    assert shown(top, "table1", tmp_path) == [["a", "b"], ["1", "2"]]


def test_the_check_reads_the_linked_file_and_not_the_writer_s_word_for_it(tmp_path, monkeypatch):
    """The build is stopped, and the table named, when the file does not hold the rows."""
    from meta_agentic.execution import output_guard
    real = output_guard.OutputGuard.plan

    def spoiled(self, rel, data):
        return real(self, rel, data.replace(b"0\t0\t0\t0\t1\n", b"") if "keys" in rel else data)
    monkeypatch.setattr(output_guard.OutputGuard, "plan", spoiled)
    with pytest.raises(ValueError, match="the rows of 'ramp1_keys'"):
        run(tmp_path, {"standalone": False, "operators": [
            {"name": "ramp1", "type": "ramp", "family": "TOP",
             "keys": KEYS + [["2", "0", "0", "0", "1"]]}]}, False)      # not the default rows


def test_the_check_does_not_share_the_splitter_s_fault(tmp_path, monkeypatch):
    """Finding 35: a carriage return the splitter leaves in a cell is a lost part, because
    the check does not read the design's text with the writer's splitter."""
    monkeypatch.setattr(parts, "tsv_rows",
                        lambda text: [line.split("\t") for line in text.strip("\n").split("\n")])
    with pytest.raises(ValueError, match="the rows of 'table1'"):
        run(tmp_path, _design("text with Windows line ends", "content"), False)


def test_a_stopped_linked_build_leaves_none_of_its_linked_files(tmp_path, monkeypatch):
    """Finding 30: "No file was made from it" stood over a folder with the linked files in
    it. They go there with the built file or not at all (ticket 208), so it is true."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    real = ToeBuilderBridge._write_binary_table
    monkeypatch.setattr(ToeBuilderBridge, "_write_binary_table",
                        lambda self, rel, rows: real(self, rel, [["spoiled"]]))
    with pytest.raises(ValueError) as stop:
        run(tmp_path, {"standalone": False, "operators": [
            {"name": "ramp1", "type": "ramp", "family": "TOP", "keys": KEYS},
            {"name": "table1", "type": "table", "family": "DAT", "rows": GRID}]}, False)
    assert "the rows of 'table1'" in str(stop.value)
    assert "No file was made from it. " in str(stop.value), str(stop.value)
    assert not any(tmp_path.iterdir())      # no "tables", and no working folder (ticket 271)


def test_the_scorer_of_the_model_trials_reads_those_files(tmp_path, monkeypatch):
    """``eval/agent_eval/score.py`` reads the tables of a built file with code of its own,
    which had the writer's narrow numbers."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "eval" / "agent_eval"))
    import score
    top, _b = run(tmp_path, _every_shape("content"), False)
    for i, shape in enumerate(SHAPES):
        want = "".join("\t".join(row) + "\n" for row in _padded(SHAPES[shape][1]))
        assert score._decode_dat_text(top / f"t{i}.table") == want, shape


# ---------------------------------------------------------------------------
# One table's rows in two places
# ---------------------------------------------------------------------------
TEXT = "name\tvalue\na\t1\nb\t2"
OTHER = [["x", "y"]]
# label: (what goes on the Table DAT, the design's table_data entry or None)
SAME_TWICE = {
    "text in content, rows in rows": ({"content": TEXT, "rows": GRID}, None),
    "text in content, rows in table_data": ({"content": TEXT}, GRID),
    "rows in rows, rows in table_data": ({"rows": GRID}, GRID),
    "text in content, the same text in rows": ({"content": TEXT, "rows": TEXT}, None),
    "Windows text in text, rows in data": ({"text": TEXT.replace("\n", "\r\n"), "data": GRID}, None),
    "a flat list and its one row": ({"rows": ["x", "y"]}, OTHER),
    "two fields and table_data": ({"content": TEXT, "rows": GRID}, GRID),
}
TWO_SETS = {
    "text in content, other rows in rows": (
        {"content": TEXT, "rows": OTHER}, None, ('"content"', '"rows"')),
    "text in content, other rows in table_data": (
        {"content": TEXT}, OTHER, ('"content"', '"table_data"')),
    "rows in rows, other rows in table_data": (
        {"rows": GRID}, OTHER, ('"rows"', '"table_data"')),
    "rows in rows, other rows in data": (
        {"rows": GRID, "data": OTHER}, None, ('"rows"', '"data"')),
    "a row and a column": ({"rows": ["a", "b"]}, [["a"], ["b"]], ('"rows"', '"table_data"')),
}


def _twice(given, rows):
    design = {"operators": [{"name": "table1", "type": "table", "family": "DAT",
                             **copy.deepcopy(given)}]}
    return design if rows is None else {**design, "table_data": {"table1": copy.deepcopy(rows)}}


@BOTH
@pytest.mark.parametrize("case", list(SAME_TWICE))
def test_the_same_rows_in_two_places_are_built_once(tmp_path, case, tox):
    given, rows = SAME_TWICE[case]
    top, _b = run(tmp_path, _twice(given, rows), tox)
    assert cells(top / "table1.table") == (OTHER if "flat list" in case else GRID)


@BOTH
@pytest.mark.parametrize("case", list(TWO_SETS))
def test_two_sets_of_rows_are_refused_and_both_places_named(tmp_path, case, tox):
    """Finding 38: the two sentences said that a Table DAT is no DAT, and that rows given
    in ``rows`` belong in ``rows``."""
    given, rows, named = TWO_SETS[case]
    said = refusal(tmp_path, _twice(given, rows), tox)
    assert "'table1' gets its rows twice" in said and "differ" in said, said
    assert all(place in said for place in named), said
    assert "not a DAT" not in said and "no build writes" not in said, said


@BOTH
@pytest.mark.parametrize("field", ["rows", "data", "tableData"])
@pytest.mark.parametrize("text", [TEXT, "name,value\na,1"], ids=["tabs", "commas"])
def test_a_text_in_a_field_of_rows_is_told_where_it_goes(tmp_path, field, text, tox):
    """A Table DAT reads a text by its tabs: commas there would be built as one column and
    called a success. ``table_data`` says the same (ticket 215)."""
    table = {"name": "table1", "type": "table", "family": "DAT"}
    said = refusal(tmp_path / "refused", {"operators": [{**table, field: text}]}, tox)
    assert f"'table1' gives \"{field}\" as text" in said, said
    assert 'a DAT goes in "content" as one string' in said and "list of rows" in said, said
    top, _b = run(tmp_path / "built", {"operators": [{**table, "content": text}]}, tox)
    assert cells(top / "table1.table") == [line.split("\t") for line in text.split("\n")]


def test_rows_for_a_table_the_build_docks_reach_it(tmp_path):
    """Finding 32: ``table_data`` under the name the build gives a helper DAT."""
    top, _b = run(tmp_path, {"operators": [{"name": "ramp1", "type": "ramp", "family": "TOP"}],
                             "table_data": {"ramp1_keys": KEYS}}, False)
    assert cells(top / "ramp1_keys.table") == KEYS
    assert "dat 0 ramp1_keys" in (top / "ramp1.parm").read_text(encoding="utf-8")


def test_and_other_rows_on_the_operator_are_two_sets(tmp_path):
    said = refusal(tmp_path, {"operators": [{"name": "ramp1", "type": "ramp", "family": "TOP",
                                             "keys": KEYS}],
                              "table_data": {"ramp1_keys": OTHER}}, False)
    assert "'ramp1_keys'" in said and '"keys"' in said and '"table_data"' in said, said


def test_rows_for_a_name_of_a_table_and_of_another_dat_are_the_table_s(tmp_path):
    """``table_data`` names no component. The Text DAT of that name got the rows too, in a
    file TouchDesigner does not read for it."""
    top, _b = run(tmp_path, {
        "operators": [{"name": name, "type": "base", "family": "COMP", "operators": [
            {"name": "cfg", "type": kind, "family": "DAT", **more}]} for name, kind, more in (
                ("a", "text", {"content": "x"}), ("b", "table", {}), ("c", "text", {}))],
        "table_data": {"cfg": GRID}}, False)
    assert cells(top / "b" / "cfg.table") == GRID
    assert not (top / "a" / "cfg.table").exists() and not (top / "c" / "cfg.table").exists()


def test_rows_for_a_name_the_design_does_not_have_are_refused_as_before(tmp_path):
    said = refusal(tmp_path, {"operators": [{"name": "ramp1", "type": "ramp", "family": "TOP"}],
                              "table_data": {"nobody": GRID}}, False)
    assert "'nobody'" in said and "the design has no operator of that name" in said, said


@BOTH
@pytest.mark.parametrize("place", list(PLACES))
def test_rows_given_as_objects_are_refused_with_the_form(tmp_path, place, tox):
    """Python's own text for the object was written into one cell."""
    on_the_operator, beside = PLACES[place]([{"name": "a", "value": 1}, {"name": "b", "value": 2}])
    said = refusal(tmp_path, {"operators": [{"name": "table1", "type": "table", "family": "DAT",
                                             **on_the_operator}], **beside}, tox)
    assert "'table1'" in said and "object" in said and '[["name", "value"]' in said, said


def test_a_cell_no_tsv_file_can_hold_is_refused_in_a_linked_build(tmp_path):
    """A build that links keeps the table in a tab-separated file too. A build of one file
    embeds it as it is."""
    design = {"operators": [{"name": "table1", "type": "table", "family": "DAT",
                             "file": "tables/t.tsv", "rows": [["a\tb", "c"], ["d", "e\nf"]]}]}
    top, _b = run(tmp_path / "embedded", {"standalone": True, **design}, False)
    assert cells(top / "table1.table") == [["a\tb", "c"], ["d", "e\nf"]]
    for given in ({}, {"standalone": False}):
        said = refusal(tmp_path / "linked", {**given, **design}, False)
        assert "'table1'" in said and "standalone" in said, said


# ---------------------------------------------------------------------------
# Through the two tools: a call reads the KB anew, so what can be is in one design
# ---------------------------------------------------------------------------
def _every_table():
    """({table: its rows}, the design with a table for every shape in every place)."""
    rows, ops, data = {}, [], {}
    for p, place in enumerate(PLACES):
        for shape, s in _shapes(place).items():
            value, stands_for = SHAPES[shape]
            name = f"t{p}_{s}"
            on_the_operator, beside = PLACES[place](copy.deepcopy(value))
            ops.append({"name": name, "type": "table", "family": "DAT", **on_the_operator})
            if beside:
                data[name] = beside["table_data"]["table1"]
            rows[name] = _padded(stands_for)
    return rows, {"operators": ops, "table_data": data}


@pytest.mark.requires_kb
def test_every_table_is_valid_and_built_with_its_rows(server, tmp_path):
    rows, design = _every_table()
    for i, shape in enumerate(SHAPES):                   # and the helper DAT of an operator
        design["operators"].append({"name": f"r{i}", "type": "ramp", "family": "TOP",
                                    "keys": copy.deepcopy(SHAPES[shape][0])})
        rows[f"r{i}_keys"] = _padded(SHAPES[shape][1])
    for mode, top in built(server, tmp_path, design).items():
        assert {name: cells(top / f"{name}.table") for name in rows} == rows, mode


@pytest.mark.requires_kb
def test_a_linked_build_of_the_tools_holds_every_table(server, tmp_path):
    rows, design = _every_table()
    for op in design["operators"]:
        op["file"] = f"tables/{op['name']}.tsv"
    design["operators"].append({"name": "ramp1", "type": "ramp", "family": "TOP", "keys": KEYS})
    for mode, top in built(server, tmp_path, {"standalone": False, **design}).items():
        assert {name: _padded(shown(top, name, tmp_path / mode)) for name in rows} == rows, mode
        assert shown(top, "ramp1_keys", tmp_path / mode) == KEYS


def _top(folder, mode):
    return folder / f"p.{mode}.dir" / ("p" if mode == "tox" else "project1")


@pytest.mark.requires_kb
@ROUTES
def test_the_rows_of_the_table_data_argument_are_built(server, tmp_path, route, mode):
    """The tool's own ``table_data``: every shape, a helper DAT's name, and rows the design
    gives too, which may be the same rows in another shape."""
    shapes = _shapes("table_data")
    design = {"operators": [{"name": f"t{i}", "type": "table", "family": "DAT"}
                            for i in shapes.values()]
              + [{"name": "ramp1", "type": "ramp", "family": "TOP"}]
              + [{"name": n, "type": "table", "family": "DAT"} for n in ("same1", "same2")],
              "table_data": {"same1": ["a", "b"], "same2": [GRID[0], ["a", 1], ["b", 2]]}}
    answer = build(server, tmp_path, design, mode, route, table_data={
        "ramp1_keys": KEYS, "same1": [["a", "b"]], "same2": GRID,
        **{f"t{i}": SHAPES[shape][0] for shape, i in shapes.items()}})
    assert answer["status"] == "SUCCESS", answer
    top = _top(tmp_path, mode)
    for shape, i in shapes.items():
        assert cells(top / f"t{i}.table") == _padded(SHAPES[shape][1]), shape
    assert cells(top / "ramp1_keys.table") == KEYS
    assert cells(top / "same1.table") == [["a", "b"]] and cells(top / "same2.table") == GRID


@pytest.mark.requires_kb
@ROUTES
def test_a_row_and_a_column_given_twice_are_two_sets_of_rows(server, tmp_path, route, mode):
    """One row of two cells is not two rows of one: the tool's merge read them as equal
    and built the argument's."""
    design = {"operators": [{"name": "table1", "type": "table", "family": "DAT"}],
              "table_data": {"table1": ["a", "b"]}}
    answer = build(server, tmp_path, design, mode, route, table_data={"table1": [["a"], ["b"]]})
    assert answer["status"] == "ERROR", answer
    assert "'table1' gets its rows twice" in answer["message"], answer
    assert not list(tmp_path.rglob("*.table"))


@pytest.mark.requires_kb
def test_td_validate_refuses_two_sets_in_the_build_s_words(server, tmp_path):
    design = {"operators": [], "table_data": {}}
    for i, (given, rows, _named) in enumerate(TWO_SETS.values()):
        design["operators"].append({"name": f"t{i}", "type": "table", "family": "DAT",
                                    **copy.deepcopy(given)})
        if rows is not None:
            design["table_data"][f"t{i}"] = copy.deepcopy(rows)
    said = refused(server, tmp_path, design)
    for i, (_given, _rows, named) in enumerate(TWO_SETS.values()):
        assert f"'t{i}' gets its rows twice, from {named[0]} and from {named[1]}" in said, said


@pytest.mark.requires_kb
def test_the_tool_s_own_text_says_what_rows_are(server):
    """Decided once, and written where a caller reads it."""
    import asyncio
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    said = tools["td_build_project"].inputSchema["properties"]["table_data"]["description"]
    assert "A flat list of cells is ONE row" in said, said
