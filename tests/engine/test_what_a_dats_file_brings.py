"""What a DAT's ``file`` brings along (ticket 265).

A Table DAT from a ``.csv`` came out with one column, a linked build wrote tabs into a
``.csv``, a byte order mark became the first letter of a text, ``loadonstart`` beside ``file``
did not come out as given, and a path given as ``{"value": ...}`` passed every check of a path.
"""
import copy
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
from core import dat_files, design_parts  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402
from validation.td_rules_validator import TDRulesValidator  # noqa: E402

KINDS = pytest.mark.parametrize("kind", ["toe", "tox"])
needs_kb = pytest.mark.requires_kb       # td_validate, and a build that writes a parameter
MARK = b"\xef\xbb\xbf"


def _dat(name="t", type="table", **more):
    return {"name": name, "type": type, "family": "DAT", **more}


def _design(*operators, **more):
    return {"operators": list(operators), **more}


def _build(folder, design, kind="toe", files=()):
    """The builder after a build into ``folder``, which holds ``files`` before it. Nothing is
    packed; the files a linked build puts beside the built file are put there."""
    for name, data in dict(files).items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
    b = (ToxBuilder if kind == "tox" else ToeBuilderBridge)(str(folder), verbose=False)

    def in_place_of_packing(_name):
        b._guard().commit(b._linked_files)
    if kind == "tox":
        b._collapse_tox = in_place_of_packing
        b.build_tox(copy.deepcopy(design), "p")
    else:
        b._collapse = in_place_of_packing
        b.build_from_design(copy.deepcopy(design), "p")
    return b


def _root(folder, kind="toe"):
    return folder / "p.tox.dir" / "p" if kind == "tox" else folder / "p.toe.dir" / "project1"


def _rows(folder, kind="toe", name="t"):
    return design_parts.read_table_file(_root(folder, kind) / f"{name}.table")


def _text(folder, kind="toe", name="t"):
    return design_parts.read_text_file(_root(folder, kind) / f"{name}.text")


def _lines(folder, kind="toe", name="t"):
    """The lines about the file in the DAT's ``.parm``."""
    parm = (_root(folder, kind) / f"{name}.parm").read_text(encoding="utf-8").split("\n")
    return [line for line in parm if re.match(r"file |syncfile |loadonstart ", line)]


def _refusal(folder, design, kind="toe"):
    folder.mkdir(exist_ok=True)
    try:
        _build(folder, design, kind)
    except ValueError as e:
        return str(e)
    return None


def _validate(design):
    """[the codes of td_validate's warnings], or its refusal."""
    try:
        network = FormatConverter().from_builder(copy.deepcopy(design))
    except DesignError as e:
        return list(e.problems)
    return [w.code for w in TDRulesValidator().validate(network).warnings
            if w.code in ("TEXT_LEFT_TO_A_FILE", "FILE_NOT_READ")]


# ---- a table out of its file ------------------------------------------------------------

CSV = {
    "plain": (b"name,value\nspeed,1\n", [["name", "value"], ["speed", "1"]]),
    "a comma and quotes in a cell": (b'a,b\n"x, y","say ""z"""\n',
                                     [["a", "b"], ["x, y", 'say "z"']]),
    "a line end in a cell": (b'a,b\n"one\ntwo",x\n', [["a", "b"], ["one\ntwo", "x"]]),
    "a tab in a cell": (b"a,b\n1\t2,3\n", [["a", "b"], ["1\t2", "3"]]),
    "windows line ends": (b"a,b\r\n1,2\r\n", [["a", "b"], ["1", "2"]]),
    "no line end": (b"a,b\n1,2", [["a", "b"], ["1", "2"]]),
    "a mark and windows line ends": (MARK + b"a,b\r\n1,2\r\n", [["a", "b"], ["1", "2"]]),
    "short rows and empty lines": (b"\na,b,c\n\n1\n,,3\n4,5,6,7\n\n", [
        ["a", "b", "c", ""], ["1", "", "", ""], ["", "", "3", ""], ["4", "5", "6", "7"]]),
    "blanks around a cell": (b" 1,2 , 3\n", [[" 1", "2 ", " 3"]]),
    "empty quotes": (b'a,b\n"",""\n', [["a", "b"], ["", ""]]),
    "tabs in place of commas": (b"a\tb\n1\t2, 3\n", [["a", "b"], ["1", "2, 3"]]),
    # TouchDesigner reads nothing of these two; a build that has the text loses none of it
    "a quote inside a cell": (b'a,b\nmid"dle,x\n', [["a", "b"], ['mid"dle', "x"]]),
    "a blank before the quote": (b'a,b\n1, "q r"\n', [["a", "b"], ["1", ' "q r"']]),
    "letters outside ascii": ("n,ü\n1,é\n".encode("utf-8"), [["n", "ü"], ["1", "é"]]),
}


@KINDS
@pytest.mark.parametrize("case", CSV)
@pytest.mark.parametrize("file", ["d/t.csv", "T.CSV"])
def test_a_csv_is_cut_at_its_commas(tmp_path, file, case, kind):
    data, rows = CSV[case]
    b = _build(tmp_path, _design(_dat(file=file)), kind, {file: data})
    assert _rows(tmp_path, kind) == rows
    assert not [w for w in b.build_warnings if "empty" in w]


@pytest.mark.parametrize("file", ["d/t.tsv", "t.txt", "t.dat", "t"])
@pytest.mark.parametrize("data, rows", [
    (b"a,b\tc\n1\t2\n", [["a,b", "c"], ["1", "2"]]),            # a comma cuts nothing here
    (b"a\tb\r\n1\t2\r\n", [["a", "b"], ["1", "2"]]),
    (MARK + b"a\tb\n", [["a", "b"]]),
    (b'"a"\tb\n', [['"a"', "b"]]),
])
def test_any_other_file_is_cut_at_its_tabs(tmp_path, file, data, rows):
    _build(tmp_path, _design(_dat(file=file)), files={file: data})
    assert _rows(tmp_path) == rows


def test_a_text_dat_keeps_a_csv_as_text(tmp_path):
    _build(tmp_path, _design(_dat(type="text", file="t.csv")), files={"t.csv": b"a,b\r\n1,2"})
    assert _text(tmp_path) == "a,b\r\n1,2"


@KINDS
@pytest.mark.parametrize("file", ["t.csv", "t.tsv"])
@pytest.mark.parametrize("data", [b"", MARK, b"\r\n", MARK + b"\n\n"])
def test_a_file_without_a_row_is_an_empty_table(tmp_path, data, file, kind):
    b = _build(tmp_path, _design(_dat(file=file)), kind, {file: data})
    assert len([w for w in b.build_warnings if "'t' is empty in" in w]) == 1
    assert not [w for w in b.build_warnings if "embedded" in w]


# ---- the mark at the start of a file ------------------------------------------------------

@KINDS
@pytest.mark.parametrize("type", ["text", "execute",
                                  pytest.param("parameterexecute", marks=needs_kb)])  # its name
def test_the_mark_at_the_start_of_a_file_is_no_letter_of_the_text(tmp_path, type, kind):
    _build(tmp_path, _design(_dat(type=type, file="a.py")), kind,
           {"a.py": MARK + "x = 'ü\ufeff'\r\n".encode("utf-8")})
    assert _text(tmp_path, kind) == "x = 'ü\ufeff'\r\n"          # only the first one, only there


@pytest.mark.parametrize("type", ["text", "table"])
@pytest.mark.parametrize("data", [
    b"\0\0\0\1\0\0\0\1\0\0\0\1\0\0\0\0\0\0\0\2\0\0\0\1a",       # TouchDesigner's own .dat
    "a,b".encode("utf-16-le"), "a,b".encode("utf-16")])
def test_a_file_that_is_no_utf_8_text_is_named(tmp_path, type, data):
    with pytest.raises(ValueError) as e:
        _build(tmp_path, _design(_dat(type=type, file="t.dat")), files={"t.dat": data})
    assert str(e.value).startswith("operator 't': the file 't.dat' in the output folder is not "
                                   "UTF-8 (byte 0x")
    assert str(e.value).endswith("Save it as UTF-8, or put its text in the design.")


# ---- what a linked build writes into a .csv ------------------------------------------------

TABLE = [["name", "text"], ["x, y", 'say "z"'], ["one\ntwo", "tab\there"], ["", ""],
         [" lead", "ü"], [None, 1.5]]
AS_TEXT = [["" if c is None else str(c) for c in row] for row in TABLE]


@KINDS
@pytest.mark.parametrize("place", ["rows", "content", "table_data"])
def test_a_linked_csv_holds_commas(tmp_path, place, kind):
    design = (_design(_dat(file="d/t.csv", sync=True), table_data={"t": TABLE}, standalone=False)
              if place == "table_data" else
              _design(_dat(file="d/t.csv", sync=True, **{place: TABLE}), standalone=False))
    _build(tmp_path, design, kind)
    assert (tmp_path / "d/t.csv").read_bytes().decode("utf-8") == (
        'name,text\n"x, y","say ""z"""\n"one\ntwo",tab\there\n,\n lead,ü\n,1.5\n')
    assert _rows(tmp_path, kind) == AS_TEXT


@pytest.mark.parametrize("rows, text", [
    ([["a", "b"], None, ["c"]], "a,b\n,\nc,\n"),     # an empty line is no row of a .csv
    ([["a"], [""], ["c"]], 'a\n""\nc\n'),
    (["a", "b"], "a,b\n"),
    ([], ""),
])
def test_an_empty_row_stays_a_row(rows, text):
    assert dat_files.linked_text("t.csv", rows) == text
    if rows:
        width = max(len(r or "") for r in rows) if isinstance(rows[0], list) else 2
        assert [len(r) for r in dat_files.rows_in("t.csv", text)] == [width] * text.count("\n")


def test_what_a_linked_build_wrote_comes_back_the_same(tmp_path):
    _build(tmp_path, _design(_dat(file="t.csv", rows=TABLE), standalone=False))
    _build(tmp_path, _design(_dat(file="t.csv")))
    assert _rows(tmp_path) == AS_TEXT


def test_a_linked_file_of_another_ending_holds_tabs(tmp_path):
    _build(tmp_path, _design(_dat(file="t.tsv", rows=[["a, b", 'x"y']]), standalone=False))
    assert (tmp_path / "t.tsv").read_bytes() == b'a, b\tx"y\n'


@KINDS
@pytest.mark.parametrize("standalone", [True, False])
@pytest.mark.parametrize("text, linked", [
    ("name,v\n\"a, b\",1", "name,v\n\"a, b\",1"),               # it stands in the file as given
    ("name\tv\na, b\t1", "name,v\n\"a, b\",1\n"),               # a table's text, cut by tabs
    ("\n\nname,v\n\"a, b\",1\n\n", "\n\nname,v\n\"a, b\",1\n\n"),
])
def test_a_text_beside_a_csv_is_cut_as_that_file_is(tmp_path, text, linked, standalone, kind):
    design = _design(_dat(file="t.csv", text=text), standalone=standalone)
    _build(tmp_path, design, kind)
    assert _rows(tmp_path, kind) == [["name", "v"], ["a, b", "1"]]
    if not standalone:
        assert (tmp_path / "t.csv").read_bytes().decode("utf-8") == linked


@pytest.mark.parametrize("text, linked", [
    ('n,v\nmid"dle,x', 'n,v\n"mid""dle",x\n'),
    ('n,v\n1, "q r"\n', 'n,v\n1," ""q r"""\n'),
])
def test_a_text_touchdesigner_would_not_read_is_written_so_that_it_does(tmp_path, text, linked):
    b = _build(tmp_path, _design(_dat(file="t.csv", text=text), standalone=False))
    assert (tmp_path / "t.csv").read_bytes().decode("utf-8") == linked
    assert _rows(tmp_path) == dat_files.rows_in("t.csv", linked)
    assert not [w for w in b.build_warnings if "quote" in w]


def test_a_text_with_commas_and_no_csv_stays_one_column(tmp_path):
    _build(tmp_path, _design(_dat(text="a,b\n1,2"), _dat("u", text="a,b", file="u.txt")))
    assert _rows(tmp_path) == [["a,b"], ["1,2"]]
    assert _rows(tmp_path, name="u") == [["a,b"]]


# ---- "loadonstart" and "syncfile" beside "file" ---------------------------------------------

@KINDS
@pytest.mark.parametrize("sync, under, lines", [
    (None, {}, []),
    (None, {"loadonstart": True}, ["loadonstart 0 on"]),
    (None, {"loadonstart": "on"}, ["loadonstart 0 on"]),
    (None, {"LoadOnStart": 1}, ["loadonstart 0 on"]),
    (None, {"syncfile": True}, ["syncfile 0 on", "loadonstart 0 on"]),
    (None, {"syncfile": True, "loadonstart": False}, ["syncfile 0 on", "loadonstart 0 off"]),
    (None, {"syncfile": False}, ["syncfile 0 off"]),
    (None, {"syncfile": False, "loadonstart": True}, ["syncfile 0 off", "loadonstart 0 on"]),
    (None, {"syncfile": {"value": False}}, ["syncfile 0 off"]),     # every object was on
    (None, {"syncfile": {"value": "off"}}, ["syncfile 0 off"]),
    (None, {"syncfile": {"raw": "off"}}, ["syncfile 0 off"]),
    (None, {"syncfile": True, "loadonstart": ""}, ["syncfile 0 on", "loadonstart 0 on"]),
    (None, {"syncfile": ""}, []),
    (True, {}, ["syncfile 0 on", "loadonstart 0 on"]),
    (True, {"loadonstart": False}, ["syncfile 0 on", "loadonstart 0 off"]),
    (True, {"syncfile": False}, ["syncfile 0 on", "loadonstart 0 on"]),
    (False, {"syncfile": True}, ["syncfile 0 on", "loadonstart 0 on"]),
])
def test_the_switches_beside_a_linked_file_are_written_as_given(tmp_path, sync, under, lines, kind):
    more = {} if sync is None else {"sync": sync}
    design = _design(_dat(type="text", text="x", parameters={"file": "a.txt", **under}, **more),
                     standalone=False)
    _build(tmp_path, design, kind)
    assert _lines(tmp_path, kind) == ["file 0 a.txt", *lines]


def test_a_switch_that_is_an_expression_stays_one(tmp_path):
    under = {"file": "a.txt", "syncfile": {"expr": "me.time.play"},
             "loadonstart": {"expr": "not me.time.play"}}
    _build(tmp_path, _design(_dat(type="text", text="x", parameters=under), standalone=False))
    assert _lines(tmp_path) == ["file 0 a.txt", "syncfile 49 0 me.time.play",
                                'loadonstart 49 0 "not me.time.play"']


# TouchDesigner fills a linked DAT from its file only with one of the two switches on: without
# both a Text, a Table and an Execute DAT are empty after loadTox (read on 2025.33550, ticket 287).

@KINDS
@pytest.mark.parametrize("there", [True, False])
@pytest.mark.parametrize("type, file", [("text", "a.txt"), ("table", "a.tsv"), ("table", "a.csv"),
                                        ("execute", "a.py"), ("chopexec", "a.py")])
def test_a_linked_dat_without_a_text_loads_its_file(tmp_path, type, file, there, kind):
    _build(tmp_path, _design(_dat(type=type, file=file), standalone=False), kind,
           {file: b"# a,b\n"} if there else {})
    assert _lines(tmp_path, kind) == [f"file 0 {file}", "loadonstart 0 on"]
    assert (tmp_path / file).read_bytes() == (b"# a,b\n" if there else b"")


@KINDS
@pytest.mark.parametrize("sync, under, lines", [
    (False, {}, ["loadonstart 0 on"]),
    (None, {"loadonstart": ""}, ["loadonstart 0 on"]),
    (None, {"syncfile": False}, ["syncfile 0 off", "loadonstart 0 on"]),
    (None, {"loadonstart": False}, ["loadonstart 0 off"]),
    (None, {"syncfile": False, "loadonstart": False}, ["syncfile 0 off", "loadonstart 0 off"]),
    (None, {"loadonstart": {"expr": "me.time.play"}}, ["loadonstart 49 0 me.time.play"]),
    (None, {"syncfile": True, "loadonstart": False}, ["syncfile 0 on", "loadonstart 0 off"]),
    (True, {}, ["syncfile 0 on", "loadonstart 0 on"]),
])
def test_what_the_design_says_of_the_switches_stays(tmp_path, sync, under, lines, kind):
    more = {} if sync is None else {"sync": sync}
    design = _design(_dat(type="text", parameters={"file": "a.txt", **under}, **more),
                     standalone=False)
    _build(tmp_path, design, kind, {"a.txt": b"there"})
    assert _lines(tmp_path, kind) == ["file 0 a.txt", *lines]


@KINDS
def test_only_the_dat_without_a_text_loads_the_file_two_share(tmp_path, kind):
    """The one with the text holds it already, and the other gets it from the file."""
    _build(tmp_path, _design(_dat("a", "text", file="a.txt", text="x"),
                             _dat("b", "text", file="a.txt"), standalone=False), kind)
    assert _lines(tmp_path, kind, "a") == ["file 0 a.txt"]
    assert _lines(tmp_path, kind, "b") == ["file 0 a.txt", "loadonstart 0 on"]


@pytest.mark.parametrize("under", [{"loadonstart": True}, {"syncfile": True}])
def test_a_build_that_links_nothing_writes_no_switch(tmp_path, under):
    _build(tmp_path, _design(_dat(type="text", text="x", parameters={"file": "a.txt", **under})))
    assert _lines(tmp_path) == []


# ---- a path as {"value": ...} ---------------------------------------------------------------

BESIDE = pytest.mark.parametrize("beside", [True, False])


def _with(file, beside, **more):
    return _dat(type="text", **({"file": file} if beside else {"parameters": {"file": file}}),
                **more)


@KINDS
@BESIDE
@pytest.mark.parametrize("path", ["https://a.b/c", "C:/x/a.txt", "/x/a.txt", "../a.txt", "a/"])
def test_a_path_in_an_object_is_refused_like_the_path(tmp_path, path, beside, kind):
    plain = _refusal(tmp_path / "1", _design(_with(path, beside, text="x")), kind)
    assert plain and "refused" in plain
    for form in ({"value": path}, {"value": path, "mode": "constant"}):
        design = _design(_with(form, beside, text="x"))
        assert _refusal(tmp_path / "2", design, kind) == plain
        problems = design_parts.settle(copy.deepcopy(design)).problems
        assert len(problems) == 1 and problems[0] in plain


@KINDS
@BESIDE
@pytest.mark.parametrize("standalone", [True, False])
@pytest.mark.parametrize("data", [None, b"there"])
def test_a_path_in_an_object_is_the_dats_file(tmp_path, beside, standalone, data, kind):
    answers = []
    for i, file in enumerate(("s/a.txt", {"value": "s/a.txt"})):
        folder = tmp_path / str(i)
        folder.mkdir()
        b = _build(folder, _design(_with(file, beside), standalone=standalone), kind,
                   {"s/a.txt": data} if data else ())
        answers.append((_lines(folder, kind), b.build_warnings, b.files_needed(),
                        (_root(folder, kind) / "t.text").is_file()))
    assert answers[0] == answers[1]
    assert bool([w for w in answers[1][1] if "'t' is empty" in w]) == (data is None)


@needs_kb
@BESIDE
@pytest.mark.parametrize("path", ["https://a.b/c", "C:/x/a.txt", "s/a.txt"])
def test_td_validate_reads_the_object_as_the_path(path, beside):
    assert _validate(_design(_with({"value": path}, beside))) == \
        _validate(_design(_with(path, beside))) != []


@needs_kb
@BESIDE
@pytest.mark.parametrize("form, line", [
    ({"expr": "app.name + '.txt'"}, 'file 49 0 "app.name + \'.txt\'"'),
    ({"value": "app.name", "mode": "expression"}, "file 49 0 app.name"),
    ({"raw": "https://a.b/c"}, "file 0 https://a.b/c"),
])
def test_what_is_no_plain_path_stays_the_parameter(tmp_path, form, line, beside):
    _build(tmp_path, _design(_with(form, beside, text="x")))
    assert _lines(tmp_path) == [line]


# ---- a file TouchDesigner does not read as a table --------------------------------------------

NO_ROW = ("'t': the file 'd/t.csv' has a quote mark in line {} where a .csv has none. "
          "TouchDesigner reads the whole table as empty then, or all that follows as one cell, "
          "and says so only in its log. Put that cell in quotes and double each quote mark "
          "inside it.")
ONE_COLUMN = ("'t': no comma in the first line of {}, but {}. TouchDesigner cuts a .csv at its "
              "commas only, so the table has one column. {}")
OWN_FORM = ("'t': TouchDesigner reads a table from a .dat file only in the form it writes itself, "
            "and nothing from the text in '{}'. Name the file .tsv or .csv.")


def _told(b):
    return [w for w in b.build_warnings if "TouchDesigner reads" in w or "TouchDesigner cuts" in w]


@KINDS
@pytest.mark.parametrize("data, line", [
    (b'a,b\nmid"dle,x\n', 2), (b'a"x,b\n', 1), (b'a,b\n1,2\n1, "q r"\n', 3),
    (b'a,b\n"q r" ,2\n', 2), (b'a,b\n"ab"c,2\n', 2), (b'a,b\n"ab,2\nc,d\n', 2),
    (MARK + b'a,b\r\n"one\r\ntwo",5"\r\n', 3),
])
def test_a_linked_csv_with_a_quote_out_of_place_is_said(tmp_path, data, line, kind):
    b = _build(tmp_path, _design(_dat(file="d/t.csv"), standalone=False), kind, {"d/t.csv": data})
    assert _told(b) == [NO_ROW.format(line)]
    assert (tmp_path / "d/t.csv").read_bytes() == data


@KINDS
@pytest.mark.parametrize("standalone", [True, False])
@pytest.mark.parametrize("case", CSV)
def test_a_good_csv_is_not_talked_about(tmp_path, case, standalone, kind):
    b = _build(tmp_path, _design(_dat(file="d/t.csv"), standalone=standalone), kind,
               {"d/t.csv": CSV[case][0]})
    if standalone or case not in ("a quote inside a cell", "a blank before the quote",
                                  "tabs in place of commas"):
        assert _told(b) == []


SAVE_IT = "Put commas between its cells."


@pytest.mark.parametrize("standalone", [True, False])
def test_a_csv_with_semicolons_is_said(tmp_path, standalone):
    b = _build(tmp_path, _design(_dat(file="t.csv"), standalone=standalone),
               files={"t.csv": b"name;value\nspeed;1,5\n"})
    assert _told(b) == [ONE_COLUMN.format("the file 't.csv'", "semicolons", SAVE_IT)]


def test_a_linked_csv_with_tabs_is_said(tmp_path):
    b = _build(tmp_path, _design(_dat(file="t.csv"), standalone=False),
               files={"t.csv": b"name\tvalue\nspeed\t1\n"})
    assert _told(b) == [ONE_COLUMN.format("the file 't.csv'", "tabs",
                                          "Put commas between its cells, or name it .tsv.")]


@KINDS
@pytest.mark.parametrize("given, files", [({"rows": [["a", "b"]]}, {}), ({"text": "a\tb"}, {}),
                                          ({}, {"d/t.dat": b"a\tb\n"})])
def test_a_linked_table_in_a_dat_file_is_said(tmp_path, given, files, kind):
    design = _design(_dat(file="d/t.dat", **given), standalone=False)
    assert _told(_build(tmp_path, design, kind, files)) == [OWN_FORM.format("d/t.dat")]


def test_a_dat_file_nothing_links_or_touchdesigner_wrote_is_not_said(tmp_path):
    design = _design(_dat(file="t.dat", rows=[["a", "b"]]),
                     _dat("x", "text", file="x.dat", text="x"))
    assert _told(_build(tmp_path, design)) == []
    (tmp_path / "2").mkdir()
    own = b"\0\0\0\1\0\0\0\1\0\0\0\1\0\0\0\0\0\0\0\2\0\0\0\1a"
    design = _design(_dat(file="t.dat"), standalone=False)
    assert _told(_build(tmp_path / "2", design, files={"t.dat": own})) == []


@needs_kb
def test_td_validate_says_what_the_design_shows():
    def said(design):
        network = FormatConverter().from_builder(copy.deepcopy(design))
        return [w.message for w in TDRulesValidator().validate(network).warnings
                if w.code == "TABLE_FILE"]
    assert said(_design(_dat(file="d/t.dat", rows=[["a"]]), standalone=False)) == [
        OWN_FORM.format("d/t.dat")]
    assert said(_design(_dat(file="d/t.dat", rows=[["a"]]))) == []
    assert said(_design(_dat(file="t.csv", text="a;b\n1;2"))) == [
        ONE_COLUMN.format("its text", "semicolons", SAVE_IT)]
    assert said(_design(_dat(file="t.csv", text="a,b;c\n1;2"), _dat("u", text="a;b"))) == []


def test_an_object_beside_another_path_is_named_as_the_one_used():
    design = _design(_dat(type="text", file={"value": "a.txt"}, parameters={"file": "b.txt"}))
    said = [s for _, s in dat_files.findings(design_parts.settle(design)) if "twice" in s]
    assert len(said) == 1 and '"a.txt" is used, "b.txt" is not read' in said[0]
    same = _design(_dat(type="text", file={"value": "a.txt"}, parameters={"file": "a.txt"}))
    assert not [s for _, s in dat_files.findings(design_parts.settle(same)) if "twice" in s]
