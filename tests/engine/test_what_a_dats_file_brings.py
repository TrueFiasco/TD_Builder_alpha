"""What a DAT's ``file`` brings along (ticket 265).

A Table DAT from a ``.csv`` came out with one column, a linked build wrote tabs into a
``.csv``, a byte order mark became the first letter of a text, ``loadonstart`` beside ``file``
did not come out as given, and a path given as ``{"value": ...}`` passed every check of a path.
"""
import copy
import csv
import io
import random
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
    # TouchDesigner reads nothing of these; a build that has the text loses none of it
    "a quote inside a cell": (b'a,b\nmid"dle,x\n', [["a", "b"], ['mid"dle', "x"]]),
    "a quote at the end of a cell": (b'a,b\n5",x\n', [["a", "b"], ['5"', "x"]]),
    "a blank before the quote": (b'a,b\n1, "q r"\n', [["a", "b"], ["1", ' "q r"']]),
    "a blank after the quote": (b'a,b\n"q, ""r" ,2\n', [["a", "b"], ['"q, ""r" ', "2"]]),
    "letters after the quote": (b'a,b\n"ab"c,2\n', [["a", "b"], ['"ab"c', "2"]]),
    # and this one it reads so: all that follows is one cell
    "a quote never closed": (b'a,b\n"ab,2\nc,""d\n', [["a", "b"], ['ab,2\nc,"d\n', ""]]),
    "letters outside ascii": ("n,ü\n1,é\n".encode("utf-8"), [["n", "ü"], ["1", "é"]]),
}
OUT_OF_PLACE = {"a quote inside a cell", "a quote at the end of a cell", "a blank before the quote",
                "a blank after the quote", "letters after the quote", "a quote never closed"}


@KINDS
@pytest.mark.parametrize("case", CSV)
@pytest.mark.parametrize("file", ["d/t.csv", "T.CSV"])
def test_a_csv_is_cut_at_its_commas(tmp_path, file, case, kind):
    data, rows = CSV[case]
    b = _build(tmp_path, _design(_dat(file=file)), kind, {file: data})
    assert _rows(tmp_path, kind) == rows
    assert not [w for w in b.build_warnings if "is empty in" in w]
    # linked as well, TouchDesigner reads the file again: it has a stricter eye for quotes
    assert len([w for w in b.build_warnings if "reads the whole table as empty" in w]) == (
        case in OUT_OF_PLACE)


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
        _build(tmp_path, _design(_dat(type=type, file="t.dat"), standalone=True),
               files={"t.dat": data})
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


def test_a_csv_is_read_as_pythons_own_reader_reads_it():
    """Any file with its quotes in place: the reader here differs only where one is not."""
    rng = random.Random(265)
    for _ in range(300):
        wide = rng.randint(2, 4)
        rows = [["".join(rng.choices('ab ",;\n\r\tü', k=rng.randint(0, 5))) for _ in range(wide)]
                for _ in range(rng.randint(1, 5))]
        text = io.StringIO(newline="")
        if rng.random() < .5:
            csv.writer(text).writerows(rows)
        else:
            csv.writer(text, lineterminator="\n", quoting=csv.QUOTE_ALL).writerows(rows)
        assert dat_files.rows_in("t.csv", "a,b\n" + text.getvalue()) == [["a", "b"], *rows]
        assert dat_files.rows_in("t.csv", dat_files.linked_text("t.csv", rows)) == rows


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


@KINDS
@pytest.mark.parametrize("standalone", [True, False])
@pytest.mark.parametrize("text, rows", [
    ("a,b\n1\t2,3\n", [["a", "b"], ["1\t2", "3"]]),
    ('a,b\n"1\t2","3, 4"\n', [["a", "b"], ["1\t2", "3, 4"]]),
    ('"a\tb",c\n1,2\n', [["a\tb", "c"], ["1", "2"]]),
    ("a\tb,c\n1\t2,3\n", [["a\tb", "c"], ["1\t2", "3"]]),
])
def test_a_tab_in_a_cell_of_a_csv_text_parts_nothing(tmp_path, text, rows, standalone, kind):
    """It is that file's text, and a linked build writes it as it is."""
    _build(tmp_path, _design(_dat(file="t.csv", text=text), standalone=standalone), kind)
    assert _rows(tmp_path, kind) == rows == dat_files.rows_in("t.csv", text)
    if not standalone:
        assert (tmp_path / "t.csv").read_bytes().decode("utf-8") == text


@pytest.mark.parametrize("standalone", [True, False])
@pytest.mark.parametrize("text, rows, linked", [
    ("name, first\tage\nAnn\t3", [["name, first", "age"], ["Ann", "3"]],
     '"name, first",age\nAnn,3\n'),
    ('n\tv\n5"\tx, y\n', [["n", "v"], ['5"', "x, y"]], 'n,v\n"5""","x, y"\n'),
])
def test_a_tables_text_with_commas_in_its_cells_is_cut_at_its_tabs(tmp_path, text, rows, linked,
                                                                   standalone):
    """As many tabs in every line, and not as many commas."""
    b = _build(tmp_path, _design(_dat(file="t.csv", text=text), standalone=standalone))
    assert _rows(tmp_path) == rows
    assert _told(b) == [EITHER_WAY.format("tabs", "commas")] * ("," in text.split("\n")[0])
    if not standalone:
        assert (tmp_path / "t.csv").read_bytes().decode("utf-8") == linked


@pytest.mark.parametrize("standalone", [True, False])
def test_a_text_that_may_be_cut_either_way_is_said(tmp_path, standalone):
    b = _build(tmp_path, _design(_dat(file="t.csv", text="a\tb,c\n1\t2,3\n"),
                                 standalone=standalone))
    assert _told(b) == [EITHER_WAY.format("commas", "tabs")]


@pytest.mark.parametrize("text, linked", [
    ('n,v\nmid"dle,x', 'n,v\n"mid""dle",x\n'),
    ('n,v\n"ab"c,2\n', 'n,v\n"""ab""c",2\n'),
    ('n,v\n"q r" ,2\n', 'n,v\n"""q r"" ",2\n'),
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
# Ticket 336: a linked DAT is synced unless the design says no, and "loadonstart" gets no line
# beside the sync unless the design gives it one.

@KINDS
@pytest.mark.parametrize("sync, under, lines", [
    (None, {}, ["syncfile 0 on"]),
    (None, {"loadonstart": True}, ["syncfile 0 on", "loadonstart 0 on"]),
    (None, {"loadonstart": "on"}, ["syncfile 0 on", "loadonstart 0 on"]),
    (None, {"LoadOnStart": 1}, ["syncfile 0 on", "loadonstart 0 on"]),
    (None, {"syncfile": True}, ["syncfile 0 on"]),
    (None, {"syncfile": True, "loadonstart": False}, ["syncfile 0 on", "loadonstart 0 off"]),
    (None, {"syncfile": False}, ["syncfile 0 off"]),
    (None, {"syncfile": False, "loadonstart": True}, ["syncfile 0 off", "loadonstart 0 on"]),
    (None, {"syncfile": {"value": False}}, ["syncfile 0 off"]),     # every object was on
    (None, {"syncfile": {"value": "off"}}, ["syncfile 0 off"]),
    (None, {"syncfile": {"raw": "off"}}, ["syncfile 0 off"]),
    (None, {"syncfile": True, "loadonstart": ""}, ["syncfile 0 on"]),
    (None, {"syncfile": ""}, ["syncfile 0 on"]),
    (True, {}, ["syncfile 0 on"]),
    (True, {"loadonstart": False}, ["syncfile 0 on", "loadonstart 0 off"]),
    (True, {"syncfile": False}, ["syncfile 0 on"]),
    (False, {}, []),
    (False, {"syncfile": True}, ["syncfile 0 on"]),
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
@pytest.mark.parametrize("more, switch", [({}, "syncfile"), ({"sync": False}, "loadonstart")])
def test_a_linked_dat_without_a_text_loads_its_file(tmp_path, type, file, there, more, switch, kind):
    _build(tmp_path, _design(_dat(type=type, file=file, **more), standalone=False), kind,
           {file: b"# a,b\n"} if there else {})
    assert _lines(tmp_path, kind) == [f"file 0 {file}", f"{switch} 0 on"]
    assert (tmp_path / file).read_bytes() == b"# a,b\n" if there else not (tmp_path / file).exists()


@KINDS
@pytest.mark.parametrize("sync, under, lines", [
    (False, {}, ["loadonstart 0 on"]),
    (None, {"loadonstart": ""}, ["syncfile 0 on"]),
    (None, {"syncfile": False}, ["syncfile 0 off", "loadonstart 0 on"]),
    (None, {"loadonstart": False}, ["syncfile 0 on", "loadonstart 0 off"]),
    (None, {"syncfile": False, "loadonstart": False}, ["syncfile 0 off", "loadonstart 0 off"]),
    (None, {"loadonstart": {"expr": "me.time.play"}},
     ["syncfile 0 on", "loadonstart 49 0 me.time.play"]),
    (None, {"syncfile": True, "loadonstart": False}, ["syncfile 0 on", "loadonstart 0 off"]),
    (True, {}, ["syncfile 0 on"]),
])
def test_what_the_design_says_of_the_switches_stays(tmp_path, sync, under, lines, kind):
    more = {} if sync is None else {"sync": sync}
    design = _design(_dat(type="text", parameters={"file": "a.txt", **under}, **more),
                     standalone=False)
    _build(tmp_path, design, kind, {"a.txt": b"there"})
    assert _lines(tmp_path, kind) == ["file 0 a.txt", *lines]


@KINDS
def test_only_the_dat_without_a_text_loads_the_file_two_share(tmp_path, kind):
    """Not synced: the one with the text holds it already, and the other gets it from the file."""
    _build(tmp_path, _design(_dat("a", "text", file="a.txt", text="x", sync=False),
                             _dat("b", "text", file="a.txt", sync=False), standalone=False), kind)
    assert _lines(tmp_path, kind, "a") == ["file 0 a.txt"]
    assert _lines(tmp_path, kind, "b") == ["file 0 a.txt", "loadonstart 0 on"]


@pytest.mark.parametrize("under", [{"loadonstart": True}, {"syncfile": True}])
def test_a_build_that_links_nothing_writes_no_switch(tmp_path, under):
    _build(tmp_path, _design(_dat(type="text", text="x", parameters={"file": "a.txt", **under}),
                             standalone=True))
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
NO_COMMA = ("'t': no comma in the first line of {}, but {}. TouchDesigner cuts a .csv at its "
            "commas only, not at its {}. {}")
EITHER_WAY = ("'t': the first line of its text has tabs and commas. The text is cut at its {}. If the "
              "{} part the cells, give them as \"rows\".")
OWN_FORM = ("'t': TouchDesigner reads a table from a .dat file only in the form it writes itself, "
            "and nothing from the text in '{}'. Name the file .tsv or .csv.")


def _told(b):
    return [w for w in b.build_warnings
            if "TouchDesigner reads" in w or "TouchDesigner cuts" in w or "is cut at" in w]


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
    if case != "tabs in place of commas" and (standalone or " quote" not in case):
        assert _told(b) == []


SAVE_IT = "Put commas between its cells."
OR_TSV = "Put commas between its cells, or name it .tsv."


@pytest.mark.parametrize("standalone", [True, False])
def test_a_csv_with_semicolons_is_said(tmp_path, standalone):
    """TouchDesigner has two columns here, cut at the comma of 1,5, and so has the build."""
    b = _build(tmp_path, _design(_dat(file="t.csv"), standalone=standalone),
               files={"t.csv": b"name;value\nspeed;1,5\n"})
    assert _told(b) == [NO_COMMA.format("the file 't.csv'", "semicolons", "semicolons", SAVE_IT)]
    if standalone:
        assert _rows(tmp_path) == [["name;value", ""], ["speed;1", "5"]]


@pytest.mark.parametrize("standalone, where", [(False, "tabs"), (True, "tabs as this build did")])
def test_a_csv_with_tabs_is_said(tmp_path, standalone, where):
    b = _build(tmp_path, _design(_dat(file="t.csv"), standalone=standalone),
               files={"t.csv": b"name\tvalue\nspeed\t1,5\n"})
    assert _told(b) == [NO_COMMA.format("the file 't.csv'", "tabs", where, OR_TSV)]
    if standalone:
        assert _rows(tmp_path) == [["name", "value"], ["speed", "1,5"]]


@KINDS
@pytest.mark.parametrize("given, files", [({"rows": [["a", "b"]]}, {}), ({"text": "a\tb"}, {}),
                                          ({}, {"d/t.dat": b"a\tb\n"})])
def test_a_linked_table_in_a_dat_file_is_said(tmp_path, given, files, kind):
    design = _design(_dat(file="d/t.dat", **given), standalone=False)
    assert _told(_build(tmp_path, design, kind, files)) == [OWN_FORM.format("d/t.dat")]


def test_a_dat_file_nothing_links_or_touchdesigner_wrote_is_not_said(tmp_path):
    design = _design(_dat(file="t.dat", rows=[["a", "b"]]),
                     _dat("x", "text", file="x.dat", text="x"), standalone=True)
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
    assert said(_design(_dat(file="d/t.dat", rows=[["a"]]))) == [OWN_FORM.format("d/t.dat")]
    assert said(_design(_dat(file="d/t.dat", rows=[["a"]]), standalone=True)) == []
    assert said(_design(_dat(file="t.csv", text="a;b\n1;2"))) == [
        NO_COMMA.format("its text", "semicolons", "semicolons", SAVE_IT)]
    assert said(_design(_dat(file="t.csv", text="a\tb,c\n1\t2,3"))) == [
        EITHER_WAY.format("commas", "tabs")]
    assert said(_design(_dat(file="t.csv", text="a\tb\n1\t2, 3"))) == []
    assert said(_design(_dat(file="t.csv", text="a,b;c\n1;2"), _dat("u", text="a;b"))) == []


def test_an_object_beside_another_path_is_named_as_the_one_used():
    design = _design(_dat(type="text", file={"value": "a.txt"}, parameters={"file": "b.txt"}))
    said = [s for _, s in dat_files.findings(design_parts.settle(design)) if "twice" in s]
    assert len(said) == 1 and '"a.txt" is used, "b.txt" is not read' in said[0]
    same = _design(_dat(type="text", file={"value": "a.txt"}, parameters={"file": "a.txt"}))
    assert not [s for _, s in dat_files.findings(design_parts.settle(same)) if "twice" in s]


# ---- a file whose name only TouchDesigner can work out -----------------------------------------

EMPTY_BY_EXPRESSION = ("'t': its \"file\" is an expression, and a build reads no file through one. "
                       "The design gives it no {0}, so 't' comes out of the build empty.{1}")
BY_EXPRESSION = EMPTY_BY_EXPRESSION + (
    " Put the {0} in the design, give the path as plain text, or switch on \"loadonstart\" in its "
    "parameters: TouchDesigner loads the file then.")
FILLED_LATER = EMPTY_BY_EXPRESSION + (
    " TouchDesigner fills it when it loads the built file, if the file is there.")
EXPRESSION = {"expr": "me.name + '.csv'"}


@needs_kb
@KINDS
@BESIDE
@pytest.mark.parametrize("standalone", [True, False])
@pytest.mark.parametrize("type, word", [("table", "rows"), ("text", "text"), ("execute", "text")])
def test_a_file_named_by_an_expression_is_not_read_and_said(tmp_path, type, word, beside,
                                                            standalone, kind):
    file = {"file": EXPRESSION} if beside else {"parameters": {"file": EXPRESSION}}
    b = _build(tmp_path, _design(_dat(type=type, **file), standalone=standalone), kind,
               {"t.csv": b"a,b\n"})
    assert [w for w in b.build_warnings if "expression" in w] == [BY_EXPRESSION.format(word, "")]
    assert _lines(tmp_path, kind) == ["file 49 0 \"me.name + '.csv'\""]


@needs_kb
@pytest.mark.parametrize("switches, filled", [
    ({"loadonstart": True}, True), ({"syncfile": "on"}, True),
    ({"LoadOnStart": {"value": 1}}, True),
    ({"loadonstart": False}, False), ({"syncfile": {"value": False}}, False)])
def test_a_switch_beside_an_expression_fills_the_dat_later(tmp_path, switches, filled):
    """Read on 2025.33550: either switch loads the file an expression names."""
    b = _build(tmp_path, _design(_dat(parameters={"file": EXPRESSION, **switches})))
    assert [w for w in b.build_warnings if "expression" in w] == [
        (FILLED_LATER if filled else BY_EXPRESSION).format("rows", "")]


@needs_kb
def test_sync_beside_an_expression_is_said_to_be_left_out(tmp_path):
    b = _build(tmp_path, _design(_dat(type="text", file=EXPRESSION, sync=True)))
    assert [w for w in b.build_warnings if "expression" in w] == [
        BY_EXPRESSION.format("text", " \"sync\" is not read either.")]


@needs_kb
@pytest.mark.parametrize("given", [{"rows": [["a"]]}, {"text": "a\tb"}])
def test_a_dat_with_a_text_may_name_its_file_by_an_expression(tmp_path, given):
    b = _build(tmp_path, _design(_dat(file=EXPRESSION, **given)))
    assert not [w for w in b.build_warnings if "expression" in w]


@needs_kb
def test_td_validate_says_it_of_an_expression_too():
    network = FormatConverter().from_builder(_design(_dat(file=EXPRESSION)))
    assert [w.message for w in TDRulesValidator().validate(network).warnings
            if w.code == "FILE_BY_EXPRESSION"] == [BY_EXPRESSION.format("rows", "")]


# ---- what the output folder shows, before anything is written ----------------------------------

@KINDS
@pytest.mark.parametrize("data, why", [
    ("n,ü\n".encode("cp1252"), "is not UTF-8 (byte 0xfc at position 2)"),
    ("n,a\n".encode("utf-16"), "is not UTF-8 (byte 0xff at position 0)"),
    (None, "there is a folder of that name")])
def test_a_file_no_build_can_take_is_refused_before_anything_is_written(tmp_path, data, why, kind):
    if data is None:
        (tmp_path / "d.csv").mkdir()
    else:
        (tmp_path / "d.csv").write_bytes(data)
    said = _refusal(tmp_path, _design(_dat("first", rows=[["a"]]), _dat(file="d.csv"),
                                      standalone=True), kind)
    assert said and why in said and "'t'" in said
    assert [p.name for p in tmp_path.iterdir()] == ["d.csv"]


@KINDS
@pytest.mark.parametrize("type", ["table", "text"])
@pytest.mark.parametrize("encoding, at", [("cp1252", "byte 0xfc at position 2"),
                                          ("utf-16-le", "byte 0xfc at position 4")])
def test_a_linked_file_that_is_not_utf_8_is_said(tmp_path, encoding, at, type, kind):
    """The build leaves the file alone, and tells TouchDesigner to read it as UTF-8. What becomes
    of it was read for cp1252 only (2025.33550)."""
    data = "n,ü\n".encode(encoding)
    b = _build(tmp_path, _design(_dat(type=type, file="t.csv"), standalone=False), kind,
               {"t.csv": data})
    told = (f"'t': the file 't.csv' is not UTF-8 ({at}), and TouchDesigner is told to read it as "
            f"UTF-8")
    empty = "the DAT" if type == "text" else "each cell with such a letter"
    assert [w for w in b.build_warnings if "UTF-8" in w] == [told + (
        f": it leaves {empty} empty, without a word. Save it as UTF-8, or set the parameter "
        f"\"defaultreadencoding\" to \"autodetect\"." if encoding == "cp1252" else
        ". Save it as UTF-8, or name its encoding in the parameter \"defaultreadencoding\".")]
    assert (tmp_path / "t.csv").read_bytes() == data


@pytest.mark.parametrize("type", ["table", "text"])
def test_a_linked_utf_16_file_with_its_mark_is_read_and_not_said(tmp_path, type):
    b = _build(tmp_path, _design(_dat(type=type, file="t.csv"), standalone=False),
               files={"t.csv": b"\xff\xfe" + "n;ü\n".encode("utf-16-le")})
    assert not [w for w in b.build_warnings if "UTF-8" in w or "is empty" in w]
    assert len(_told(b)) == (type == "table")       # its semicolons are


@KINDS
@pytest.mark.parametrize("standalone", [True, False])
@pytest.mark.parametrize("data, line", [(b"a\tb\r1\t2\r", 1), (b"a\tb\n1\t2\r3\t4\n", 2),
                                        (b"a\tb\r\n1\t2\r3\t4", 2)])
def test_a_lone_carriage_return_in_a_file_cut_at_tabs_is_said(tmp_path, data, line, standalone,
                                                              kind):
    """TouchDesigner drops it: a, b1, 2 in one row (2025.33550). In a .csv it ends the line."""
    b = _build(tmp_path, _design(_dat(file="t.tsv"), standalone=standalone), kind, {"t.tsv": data})
    assert [w for w in b.build_warnings if "carriage return" in w] == [
        f"'t': line {line} of the file 't.tsv' ends with a carriage return alone. TouchDesigner "
        f"drops it and runs the two cells beside it together"
        + (", where this build ended the line" if standalone else "")
        + ". Save the file with the line ends of Windows or Unix."]
    if standalone:
        assert _rows(tmp_path, kind)[line - 1:line + 1] in ([["a", "b"], ["1", "2"]],
                                                            [["1", "2"], ["3", "4"]])


@pytest.mark.parametrize("name, data", [("t.csv", b"a,b\r1,2\r"), ("t.tsv", b"a\tb\r\n1\t2\r\n"),
                                        ("t.tsv", b"a\tb\n1\t2\r")])
def test_a_carriage_return_that_joins_no_cells_is_not_said(tmp_path, name, data):
    for standalone in (True, False):
        b = _build(tmp_path, _design(_dat(file=name), standalone=standalone), files={name: data})
        assert not [w for w in b.build_warnings if "carriage return" in w]


@needs_kb
def test_a_linked_file_whose_encoding_the_design_names_is_not_said(tmp_path):
    design = _design(_dat(file="t.csv", parameters={"defaultreadencoding": "cp1252"}),
                     standalone=False)
    b = _build(tmp_path, design, files={"t.csv": "n,ü\n".encode("cp1252")})
    assert not [w for w in b.build_warnings if "UTF-8" in w]


BIG = [[str(n), "ü" * (300 if n == 7 else 2)] for n in range(700)]


@KINDS
@pytest.mark.parametrize("standalone", [True, False])
@pytest.mark.parametrize("rows", [BIG, [["a\tb", "c\nd"], ['"', ","]]], ids=["big", "odd"])
def test_a_csv_holds_every_cell_ticket_97_writes(tmp_path, rows, standalone, kind):
    """A .csv keeps a tab and a line end in a cell, which a linked .tsv is refused for, and a
    table of more than 255 rows, from the design and from the file."""
    b = _build(tmp_path, _design(_dat(file="t.csv", rows=rows), standalone=standalone), kind)
    assert _rows(tmp_path, kind) == rows
    text = dat_files.linked_text("t.csv", rows)
    if standalone:
        (tmp_path / "from").mkdir()
        _build(tmp_path / "from", _design(_dat(file="t.csv")), kind, {"t.csv": text.encode()})
        assert _rows(tmp_path / "from", kind) == rows
    else:
        assert (tmp_path / "t.csv").read_bytes() == text.encode()
        assert not [w for w in b.build_warnings if w.startswith("'t'")]


def test_two_dats_share_a_csv_if_their_cells_are_the_same(tmp_path):
    def design(text):
        return _design(_dat("a", file="s.csv", text=text),
                       _dat("b", file="s.csv", rows=[["a", "b"], ["1", "2"]]), standalone=False)
    _build(tmp_path, design('"a",b\n1,2\n'))
    assert dat_files.rows_in("s.csv", (tmp_path / "s.csv").read_text()) == [["a", "b"], ["1", "2"]]
    with pytest.raises(ValueError, match="both name the file 's.csv'"):
        _build(tmp_path, design("a,b\n1,3\n"))
