"""A DAT that comes out empty is said, and a DAT's own ``file`` is never lost (ticket 237).

A Text DAT with ``"file": "shaders/a.glsl"``, no text in the design and no such file in the
output folder was built empty, and the answer said "text embedded" and "self-contained".
And ``file`` beside ``name`` given as an object (``{"expr": ...}``, ``{"value": ...}``) was
dropped without a word, while ``parameters`` takes it.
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

from meta_agentic.execution.toe_builder_bridge import (  # noqa: E402
    ToeBuilderBridge, _table_text)
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from core import dat_files, design as design_reader, design_parts  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402
from validation.td_rules_validator import TDRulesValidator  # noqa: E402

KINDS = pytest.mark.parametrize("kind", ["toe", "tox"])
needs_kb = pytest.mark.requires_kb       # td_validate, and a build that writes a parameter
FILE = "shaders/a.glsl"


def _dat(name="f", type="text", **more):
    return {"name": name, "type": type, "family": "DAT", **more}


def _glsl(name="g", **more):
    return {"name": name, "type": "glsl", "family": "TOP", **more}


def _design(*operators, **more):
    return {"operators": list(operators), **more}


def _build(folder, design, kind="toe"):
    """The builder after a build into ``folder``. Nothing is packed; the files a linked
    build puts beside the built file are put there."""
    design = copy.deepcopy(design)
    b = (ToxBuilder if kind == "tox" else ToeBuilderBridge)(str(folder), verbose=False)

    def in_place_of_packing(_name):
        b._guard().commit(b._linked_files)
    if kind == "tox":
        b._collapse_tox = in_place_of_packing
        b.build_tox(design, "p")
    else:
        b._collapse = in_place_of_packing
        b.build_from_design(design, "p")
    return b


def _root(folder, kind):
    return folder / "p.tox.dir" / "p" if kind == "tox" else folder / "p.toe.dir" / "project1"


def _files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def _put(folder, name, text):
    (folder / name).parent.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(text.encode("utf-8"))


def _said(b):
    """The build's warnings about a DAT's text or its file."""
    return [w for w in b.build_warnings if re.search(r"\bfile\b|embedded|empty", w)]


def _by_the_rule(design):
    """What td_validate is given to say, read without a knowledge base: {code: [sentences]}."""
    found = {}
    for code, said in dat_files.findings(design_parts.settle(copy.deepcopy(design))):
        found.setdefault(code, []).append(said)
    return found


def _validate(design):
    """{code: [the sentences]} of td_validate's warnings, or its refusal."""
    try:
        network = FormatConverter().from_builder(copy.deepcopy(design))
    except DesignError as e:
        return list(e.problems)
    found = {}
    for w in TDRulesValidator().validate(network).warnings:
        found.setdefault(w.code, []).append(w.message)
    return found


# ---- no text in the design, no file in the output folder ------------------------------

EMPTY = {
    "a Text DAT": (_design(_dat(file=FILE)), "f", FILE, "text"),
    "its file under parameters": (_design(_dat(parameters={"file": FILE})), "f", FILE, "text"),
    "a Table DAT": (_design(_dat("t", "table", file="data/a.csv")), "t", "data/a.csv", "rows"),
    "an Execute DAT": (_design(_dat("e", "execute", file="scripts/e.py")), "e",
                       "scripts/e.py", "text"),
    "the shader DAT of a GLSL TOP": (
        _design(_dat(file=FILE), _glsl(parameters={"pixeldat": "f"})), "f", FILE, "text"),
    "the DAT with the name of its helper": (
        _design(_glsl(), _dat("g_pixel", file=FILE)), "g_pixel", FILE, "text"),
    "one inside a component": (
        _design({"name": "c", "type": "base", "family": "COMP", "operators": [_dat(file=FILE)]}),
        "c/f", FILE, "text"),
    "an empty text in the design": (_design(_dat(file=FILE, text="")), "f", FILE, "text"),
}


@KINDS
@pytest.mark.parametrize("case", [
    pytest.param(case, marks=[needs_kb] * ("GLSL TOP" in case)) for case in EMPTY])
def test_a_dat_that_comes_out_empty_is_said(tmp_path, case, kind):
    design, dat, file, word = EMPTY[case]
    b = _build(tmp_path, design, kind)
    assert not list(_root(tmp_path, kind).rglob(f"{dat.split('/')[-1]}.t*")), "it is empty"
    assert _said(b) == [
        f"'{dat}' is empty in p.{kind}: the design gives it no {word}, and there is no file "
        f"'{file}' in the output folder, where the build looks for it. Put the {word} in the "
        f"design, or that file in the output folder, and build again."]
    needed = b.files_needed()
    assert "self-contained" not in needed and not needed.startswith("none")
    assert needed == (f"the text of 1 DAT(s) that came out empty: '{file}' ({dat}), to be put "
                      f"in the output folder before the next build")


@pytest.mark.parametrize("case", EMPTY)
def test_the_text_that_is_left_to_a_file_is_named(case):
    design, dat, file, word = EMPTY[case]
    assert _by_the_rule(design)["TEXT_LEFT_TO_A_FILE"] == [
        f"'{dat}': the design gives it no {word}, only the file '{file}'. The build takes the "
        f"{word} from that file in the output folder, where td_validate does not look; "
        f"without the file '{dat}' comes out empty. Put the {word} in the design, or the file "
        f"in that folder before the build."]


@needs_kb
@pytest.mark.parametrize("case", EMPTY)
def test_td_validate_says_it_as_a_warning(case):
    design = EMPTY[case][0]
    assert _validate(design)["TEXT_LEFT_TO_A_FILE"] == _by_the_rule(design)["TEXT_LEFT_TO_A_FILE"]


@KINDS
def test_a_file_with_nothing_in_it_is_no_text(tmp_path, kind):
    _put(tmp_path, FILE, "")
    b = _build(tmp_path, _design(_dat(file=FILE)), kind)
    assert _said(b) == [
        f"'f' is empty in p.{kind}: the design gives it no text, and the file '{FILE}' in the "
        f"output folder is empty. Put the text in the design, or in that file, and build again."]
    assert "self-contained" not in b.files_needed()


@KINDS
def test_only_the_empty_one_of_two_is_named(tmp_path, kind):
    _put(tmp_path, "b.txt", "there")
    b = _build(tmp_path, _design(_dat("a", file="a.txt"), _dat("b", file="b.txt"),
                                 _dat("c", file="a.txt", text="given")), kind)
    said = _said(b)
    assert [w.split(" ")[0] for w in said if " is empty in " in w] == ["'a'"]
    assert sorted(w.split(":")[0] for w in said if "text embedded" in w) == ["'b'", "'c'"]
    assert b.files_needed() == ("the text of 1 DAT(s) that came out empty: 'a.txt' (a), to be "
                                "put in the output folder before the next build")


@needs_kb
@KINDS
def test_what_else_the_file_needs_is_still_listed(tmp_path, kind):
    b = _build(tmp_path, _design(_dat(file=FILE), _dat("i", "filein", file="media/a.txt")), kind)
    first, second = b.files_needed().split("; ")
    assert "'media/a.txt' (i file)" in first
    assert second.startswith("the text of 1 DAT(s) that came out empty")


# ---- a linked build ("standalone": false) ---------------------------------------------

@KINDS
def test_a_linked_build_says_that_it_makes_an_empty_file(tmp_path, kind):
    design = _design(_dat(file=FILE, sync=True), standalone=False)
    b = _build(tmp_path, design, kind)
    assert (tmp_path / FILE).read_bytes() == b""
    said = [w for w in b.build_warnings if " is empty" in w]
    assert said == [
        f"'f' is empty: the design gives it no text, and there was no file '{FILE}' in the "
        f"output folder, so the build puts an empty one there. Write the text in that file, or "
        f"put it in the design."]
    # built again, the file is there, and still holds nothing
    again = [w for w in _build(tmp_path, design, kind).build_warnings if " is empty" in w]
    assert again == [f"'f' is empty: the design gives it no text, and the file '{FILE}' it "
                     f"links is empty. Write the text in that file, or put it in the design."]


@KINDS
@pytest.mark.parametrize("order", [1, -1])
def test_a_linked_file_that_another_dat_gives_its_text_is_not_empty(tmp_path, kind, order):
    dats = [_dat("a", file="a.txt"), _dat("b", file="a.txt", text="given")][::order]
    b = _build(tmp_path, _design(*dats, standalone=False), kind)
    assert (tmp_path / "a.txt").read_bytes() == b"given"
    assert not [w for w in b.build_warnings if " is empty" in w]
    assert _by_the_rule(_design(*dats, standalone=False)) == {}


@pytest.mark.parametrize("other", [
    {"text": "given", "file": "./S\\A.txt"},      # another spelling of the same file
    {"type": "table", "rows": [["k"]]},
])
def test_td_validate_knows_the_file_another_dat_fills(other):
    dats = [_dat("a", file="s/a.txt"), _dat("b", **{"file": "s/a.txt", **other})]
    assert _by_the_rule(_design(*dats, standalone=False)) == {}
    # embedded, the text is in 'b' only; and a file 'b' does not name gets nothing from it
    assert "TEXT_LEFT_TO_A_FILE" in _by_the_rule(_design(*dats))
    dats[1]["file"] = "s/b.txt"
    assert "TEXT_LEFT_TO_A_FILE" in _by_the_rule(_design(*dats, standalone=False))


@KINDS
def test_two_linked_dats_that_both_have_no_text_are_both_named(tmp_path, kind):
    design = _design(_dat("a", file="a.txt"), _dat("b", file="a.txt"), standalone=False)
    said = [w for w in _build(tmp_path, design, kind).build_warnings if " is empty" in w]
    assert [w.split("'")[1] for w in said] == ["a", "b"]
    assert len(_by_the_rule(design)["TEXT_LEFT_TO_A_FILE"]) == 2


@KINDS
def test_a_linked_table_gets_the_rows_of_table_data(tmp_path, kind):
    """They were embedded, and the linked file was made empty: with sync on TouchDesigner
    loads the file."""
    b = _build(tmp_path, _design(_dat("t", "table", file="data/a.csv", sync=True),
                                 table_data={"t": [["k", "v"], ["a", 1]]}, standalone=False), kind)
    assert (tmp_path / "data/a.csv").read_bytes() == b"k\tv\na\t1\n"
    assert not [w for w in b.build_warnings if " is empty" in w]


def _table(where, rows, **more):
    if where == "table_data":
        return _design(_dat("t", "table", file="data/a.csv"), table_data={"t": rows}, **more)
    return _design(_dat("t", "table", file="data/a.csv", rows=rows), **more)


WHERE = pytest.mark.parametrize("where", ["table_data", "rows"])


@KINDS
@WHERE
def test_the_designs_rows_replace_a_file_that_is_there(tmp_path, where, kind):
    """The design wins, and what was in the file is kept in Backup/ and named."""
    _put(tmp_path, "data/a.csv", "mine\n")
    b = _build(tmp_path, _table(where, [["k", "v"]], standalone=False), kind)
    assert (tmp_path / "data/a.csv").read_bytes() == b"k\tv\n"
    kept = "Backup/data/a.before-rebuild-1.csv"
    assert (tmp_path / kept).read_bytes() == b"mine\n"
    assert len([w for w in b.build_warnings if "'data/a.csv'" in w and f"'{kept}'" in w]) == 1


@KINDS
@WHERE
@pytest.mark.parametrize("cell, text", [(1, "1"), ("key", "key"), (None, "")])
def test_a_list_with_no_row_in_it_is_one_row(tmp_path, cell, text, where, kind):
    """The linked file holds the row the table holds. A number ended the build with an
    internal error, a word was cut into letters."""
    b = _build(tmp_path / "linked", _table(where, [cell], standalone=False), kind)
    assert (tmp_path / "linked/data/a.csv").read_bytes() == f"{text}\n".encode()
    alone = _build(tmp_path / "alone", _table(where, [cell]), kind)
    assert [design_parts.read_table_file(_root(Path(x.output_dir), kind) / "t.table")
            for x in (b, alone)] == [[[text]]] * 2


def test_the_linked_file_holds_the_rows_as_the_table_does():
    assert _table_text(["key", "value"]) == "key\tvalue\n"
    assert _table_text([1, None, 2.5]) == "1\t\t2.5\n"
    assert _table_text([["a", None], None, [1]]) == "a\t\n\n1\n"
    assert _table_text([]) == ""


# ---- with a text, or the file, nothing is new -----------------------------------------

FULL = {
    "text": (_design(_dat(file=FILE, text="x")), {}),
    "rows": (_design(_dat("f", "table", file=FILE, rows=[["a"]])), {}),
    "rows in table_data": (_design(_dat("f", "table", file=FILE), table_data={"f": [["a"]]}), {}),
    "the text of the operator that links it": (
        _design(_dat(file=FILE), _glsl(shader="void main(){}", parameters={"pixeldat": "f"})), {}),
    "the file is there": (_design(_dat(file=FILE)), {FILE: "x"}),
}


@KINDS
@pytest.mark.parametrize("case", [
    pytest.param(case, marks=[needs_kb] * ("links" in case)) for case in FULL])
def test_a_dat_with_a_text_is_answered_as_before(tmp_path, case, kind):
    design, there = FULL[case]
    for name, text in there.items():
        _put(tmp_path, name, text)
    b = _build(tmp_path, design, kind)
    assert _said(b) == [f"'f': text embedded in p.{kind} (standalone build); file '{FILE}' is not "
                        f"linked. Pass \"standalone\": false to link it by relative path."]
    assert b.files_needed() == (f"none: p.{kind} is self-contained (shader, script and table "
                                f"text embedded, no file linked)")
    assert list(_root(tmp_path, kind).glob("f.t*"))
    if not there:
        assert _by_the_rule(design) == {}


@KINDS
def test_a_dat_without_a_file_may_be_empty(tmp_path, kind):
    b = _build(tmp_path, _design(_dat()), kind)
    assert _said(b) == [] and b.files_needed().startswith("none: ")
    assert _by_the_rule(_design(_dat())) == {}


# ---- "file" beside "name", as an object -----------------------------------------------

FORMS = {"an expression": {"expr": "app.name + '.txt'"}, "a value": {"value": "a.txt"},
         "both": {"expr": "app.name", "value": "a.txt"}, "raw": {"raw": "a.txt"},
         "an operator that is not there": {"expr": "op('nosuch').text"},
         "a number": 5, "a list": ["a.txt"], "an empty object": {}, "no value": {"foo": 1}}


def _whole_answer(folder, design, kind):
    folder.mkdir()
    try:
        b = _build(folder, design, kind)
    except ValueError as e:
        return str(e)
    return _files(folder), b.build_warnings, b.adjusted(), b.files_needed()


@pytest.mark.parametrize("form", FORMS)
def test_it_is_the_dats_parameter(form):
    value = FORMS[form]
    read = design_reader.merged_params
    assert read(_dat(file=value, params={"x": 1})) == {"x": 1, "file": value}
    assert read(_dat(type="filein", file=value, expressions={"x": "y"}))["file"] == value
    # one given under "parameters" stays, and an operator that is no DAT has no such field
    assert read(_dat(file=value, parameters={"File": "b.txt"})) == {"File": "b.txt"}
    assert read(_glsl(file=value)) == {}


@needs_kb
@KINDS
@pytest.mark.parametrize("type", ["text", "table", "filein", "null"])
@pytest.mark.parametrize("form", FORMS)
def test_an_object_is_taken_as_under_parameters(tmp_path, form, type, kind):
    beside = _design(_dat("d1", type, file=FORMS[form]))
    under = _design(_dat("d1", type, parameters={"file": FORMS[form]}))
    want = _whole_answer(tmp_path / "under", under, kind)
    assert _whole_answer(tmp_path / "beside", beside, kind) == want
    assert _validate(beside) == _validate(under)
    if form == "an expression":
        parm = (_root(tmp_path / "beside", kind) / "d1.parm").read_text(encoding="utf-8")
        assert "file 49 " in parm


@pytest.mark.parametrize("nothing", [None, "", False])
def test_a_file_that_is_left_out_stays_left_out(tmp_path, nothing):
    b = _build(tmp_path, _design(_dat(file=nothing), _dat("i", "filein", file=nothing)))
    root = _root(tmp_path, "toe")
    assert "file" not in (root / "f.parm").read_text() + (root / "i.parm").read_text()
    assert _said(b) == []


# ---- "file" beside "name" that no build reads -----------------------------------------

NOT_READ = {
    "a Movie File In TOP": (
        {"name": "m", "type": "moviefilein", "family": "TOP", "file": "media/a.mov"},
        "'m' (TOP:moviefilein)"),
    "a component": ({"name": "c", "type": "base", "family": "COMP", "file": {"value": "a"}},
                    "'c' (COMP:base)"),
}


@KINDS
@pytest.mark.parametrize("case", NOT_READ)
def test_a_file_on_an_operator_that_is_no_dat_is_named(tmp_path, case, kind):
    op, who = NOT_READ[case]
    said = [f"{who}: \"file\" beside \"name\" is read on a DAT only, so it has no effect here. "
            f"If it is the value of a parameter, give it under \"parameters\"."]
    b = _build(tmp_path, _design(op), kind)
    assert _said(b) == said
    assert _by_the_rule(_design(op)) == {"FILE_NOT_READ": said}


@needs_kb
@pytest.mark.parametrize("case", NOT_READ)
def test_td_validate_names_it_too(case):
    design = _design(NOT_READ[case][0])
    assert _validate(design)["FILE_NOT_READ"] == _by_the_rule(design)["FILE_NOT_READ"]


@KINDS
@pytest.mark.parametrize("type, beside, under, used, lost", [
    ("text", "a.txt", "b.txt", '"a.txt"', '"b.txt"'),        # the DAT's own link goes first
    ("text", {"expr": "app.name"}, "b.txt", '"b.txt"', '{"expr": "app.name"}'),
    pytest.param("filein", "a.txt", "b.txt", '"b.txt"', '"a.txt"', marks=needs_kb),
])
def test_a_file_given_twice_is_named(tmp_path, type, beside, under, used, lost, kind):
    design = _design(_dat("d1", type, file=beside, text="x" if type == "text" else None,
                          parameters={"file": under}))
    said = (f"'d1' gives \"file\" twice, beside \"name\" and under \"parameters\": {used} is "
            f"used, {lost} is not read. Give it once.")
    b = _build(tmp_path, design, kind)
    assert [w for w in b.build_warnings if "twice" in w] == [said]
    assert _by_the_rule(design)["FILE_NOT_READ"] == [said]
    if type == "text":
        assert [w for w in b.build_warnings if f"file {used[1:-1]!r} is not linked" in w]
    else:
        assert "file 0 b.txt" in (_root(tmp_path, kind) / "d1.parm").read_text()


def test_the_same_file_in_both_places_is_no_fault(tmp_path):
    design = _design(_dat(file="a.txt", text="x", parameters={"file": "a.txt"}))
    assert not [w for w in _build(tmp_path, design).build_warnings if "twice" in w]
    assert _by_the_rule(design) == {}
