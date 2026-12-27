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

from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from core import (  # noqa: E402
    dat_files, design as design_reader, design_parts, file_parameters, node_layout)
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


def _not_linked(dat, file):
    return (f"'{dat}': the file '{file}' is not linked, since this build puts every text into the "
            f"built file alone. Give the design \"standalone\": false to have it linked as well.")


def _linked_all_the_same(file, alone):
    """The end of the sentence in a build that links (ticket 336)."""
    return "" if alone else f" The DAT is linked to '{file}' all the same."


ALONE = pytest.mark.parametrize("alone", [True, False], ids=["one file", "default"])


@KINDS
@ALONE
@pytest.mark.parametrize("case", [
    pytest.param(case, marks=[needs_kb] * ("GLSL TOP" in case)) for case in EMPTY])
def test_a_dat_that_comes_out_empty_is_said(tmp_path, case, alone, kind):
    design, dat, file, word = EMPTY[case]
    b = _build(tmp_path, {**design, **({"standalone": True} if alone else {})}, kind)
    assert not list(_root(tmp_path, kind).rglob(f"{dat.split('/')[-1]}.t*")), "it is empty"
    assert _said(b) == [
        f"'{dat}' is empty in p.{kind}: the design gives it no {word}, and there is no file "
        f"'{file}' in the output folder, where the build looks for it. Put the {word} in the "
        f"design, or that file in the output folder, and build again."
        + _linked_all_the_same(file, alone)] + [_not_linked(dat, file)] * alone
    assert not (tmp_path / file).exists(), "an empty file would empty the DAT"
    needed = b.files_needed()
    assert "self-contained" not in needed and not needed.startswith("none")
    if not alone and ("GLSL TOP" in case or "helper" in case):
        # the files of the other helper DATs are named before that
        needed = needed.split("; ")[-1]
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
@ALONE
def test_a_file_with_nothing_in_it_is_no_text(tmp_path, alone, kind):
    _put(tmp_path, FILE, "")
    b = _build(tmp_path, _design(_dat(file=FILE), **({"standalone": True} if alone else {})), kind)
    assert _said(b) == [
        f"'f' is empty in p.{kind}: the design gives it no text, and the file '{FILE}' in the "
        f"output folder is empty. Put the text in the design, or in that file, and build again."
        + _linked_all_the_same(FILE, alone)] + [_not_linked("f", FILE)] * alone
    assert "self-contained" not in b.files_needed()


@KINDS
def test_only_the_empty_one_of_two_is_named(tmp_path, kind):
    _put(tmp_path, "b.txt", "there")
    b = _build(tmp_path, _design(_dat("a", file="a.txt"), _dat("b", file="b.txt"),
                                 _dat("c", file="a.txt", text="given"), standalone=True), kind)
    said = _said(b)
    assert [w.split(" ")[0] for w in said if " is empty in " in w] == ["'a'"]
    assert sorted(w.split(":")[0] for w in said if "not linked" in w) == [
        "'a'", "'b'", "'c'"]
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
def test_a_linked_build_makes_no_empty_file(tmp_path, kind):
    """TouchDesigner empties a DAT whose file is there and empty (ticket 336)."""
    design = _design(_dat(file=FILE, sync=True), standalone=False)
    said = (f"'f' is empty in p.{kind}: the design gives it no text, and there is no file "
            f"'{FILE}' in the output folder, where the build looks for it. Put the text in the "
            f"design, or that file in the output folder, and build again. The DAT is linked to "
            f"'{FILE}' all the same.")
    for _ in range(2):
        b = _build(tmp_path, design, kind)
        assert not (tmp_path / FILE).exists()
        assert [w for w in b.build_warnings if " is empty" in w] == [said]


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
    assert _by_the_rule(_design(*dats)) == {}
    # embedded, the text is in 'b' only; and a file 'b' does not name gets nothing from it
    assert "TEXT_LEFT_TO_A_FILE" in _by_the_rule(_design(*dats, standalone=True))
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
    b = _build(tmp_path, _design(_dat("t", "table", file="data/a.tsv", sync=True),
                                 table_data={"t": [["k", "v"], ["a", 1]]}, standalone=False), kind)
    assert (tmp_path / "data/a.tsv").read_bytes() == b"k\tv\na\t1\n"
    assert not [w for w in b.build_warnings if " is empty" in w]


def _table(where, rows, **more):
    if where == "table_data":
        return _design(_dat("t", "table", file="data/a.tsv"), table_data={"t": rows}, **more)
    return _design(_dat("t", "table", file="data/a.tsv", rows=rows), **more)


WHERE = pytest.mark.parametrize("where", ["table_data", "rows"])


@KINDS
@WHERE
def test_the_designs_rows_replace_a_file_that_is_there(tmp_path, where, kind):
    """The design wins, and what was in the file is kept in Backup/ and named."""
    _put(tmp_path, "data/a.tsv", "mine\n")
    b = _build(tmp_path, _table(where, [["k", "v"]], standalone=False), kind)
    assert (tmp_path / "data/a.tsv").read_bytes() == b"k\tv\n"
    kept = "Backup/data/a.before-rebuild-1.tsv"
    assert (tmp_path / kept).read_bytes() == b"mine\n"
    assert len([w for w in b.build_warnings if "'data/a.tsv'" in w and f"'{kept}'" in w]) == 1


@KINDS
@WHERE
@pytest.mark.parametrize("cell, text", [(1, "1"), ("key", "key"), (None, "")])
def test_a_list_with_no_row_in_it_is_one_row(tmp_path, cell, text, where, kind):
    """The linked file holds the row the table holds. A number ended the build with an
    internal error, a word was cut into letters."""
    b = _build(tmp_path / "linked", _table(where, [cell], standalone=False), kind)
    assert (tmp_path / "linked/data/a.tsv").read_bytes() == f"{text}\n".encode()
    alone = _build(tmp_path / "alone", _table(where, [cell], standalone=True), kind)
    assert [design_parts.read_table_file(_root(Path(x.output_dir), kind) / "t.table")
            for x in (b, alone)] == [[[text]]] * 2


def test_the_linked_file_holds_the_rows_as_the_table_does():
    assert dat_files.linked_text("t.tsv", ["key", "value"]) == "key\tvalue\n"
    assert dat_files.linked_text("t.tsv", [1, None, 2.5]) == "1\t\t2.5\n"
    assert dat_files.linked_text("t.tsv", [["a", None], None, [1]]) == "a\t\n\n1\n"
    assert dat_files.linked_text("t.tsv", []) == ""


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
def test_a_dat_with_a_text_in_a_build_of_one_file(tmp_path, case, kind):
    design, there = FULL[case]
    for name, text in there.items():
        _put(tmp_path, name, text)
    b = _build(tmp_path, {**design, "standalone": True}, kind)
    taken = [f"'f': the design gives it no text, so it has the text of the file '{FILE}', which "
             f"was in the output folder."] if there else []
    assert _said(b) == [*taken, _not_linked("f", FILE)]
    assert b.files_needed() == (f"none: p.{kind} is self-contained as far as its plain values "
                                f"say (shader, script and table text embedded, no file linked)")
    assert list(_root(tmp_path, kind).glob("f.t*"))
    if not there:
        assert _by_the_rule(design) == {}


@KINDS
def test_a_dat_without_a_file_may_be_empty(tmp_path, kind):
    b = _build(tmp_path, _design(_dat()), kind)
    assert _said(b) == [] and b.files_needed().startswith("none: ")
    assert _by_the_rule(_design(_dat())) == {}


# ---- a "file" that names no file -------------------------------------------------------

def _refused(file, why, name="f"):
    return (f"operator '{name}': file path '{file}' refused ({why}). Give a path relative to the "
            f"output folder with forward slashes, e.g. 'shaders/{name}.glsl'.")


NO_FILE = {
    "https://example.com/a.glsl": "it is an address, not a path",
    "file:///C:/a.glsl": "it is an address, not a path",
    "shaders/": "it names a folder",
    "shaders\\": "it names a folder",
    "shaders/.": "it names a folder",
    ".": "it names a folder",
    " ": "it names a folder",
    "C:/a.py": "it names a drive",
    "C:a.py": "it names a drive",
    "a:b.py": "it names a drive",
    "C:/x/": "it names a drive",
    "/abs/a.py": "it is absolute",
    "//server/share/a.py": "it is absolute",
    "\\\\server\\share\\a.py": "it is absolute",
    "..": "it contains '..'",
    "../a.py": "it contains '..'",
    "a/../b.py": "it contains '..'",
    "a?.py": "it contains '?', which Windows takes in no file name",
    "a/b|c*.txt": "it contains '|' or '*', which Windows takes in no file name",
    "a/b:c.txt": "it contains ':', which Windows takes in no file name",
}


@pytest.mark.parametrize("more", [{}, {"text": "x"}, {"type": "table", "rows": [["a"]]}])
@pytest.mark.parametrize("standalone", [True, False])
@pytest.mark.parametrize("file", NO_FILE)
def test_a_path_no_build_can_use_is_refused_by_both_tools(tmp_path, file, standalone, more):
    """td_validate called "C:/a.py" valid and advised to put the file there, and the build
    refused it. A linked build ended with "WinError 123" on an address and on "a?.py", and
    said of a folder that it puts an empty file there."""
    said = [_refused(file, NO_FILE[file])]
    for op in (_dat(**{"file": file, **more}), _dat(**{"parameters": {"file": file}, **more})):
        design = _design(op, standalone=standalone)
        assert design_parts.settle(copy.deepcopy(design)).problems == said
        for kind in ("toe", "tox"):
            with pytest.raises(ValueError) as refusal:
                _build(tmp_path, design, kind)
            assert said[0] in str(refusal.value)
        assert _files(tmp_path) == {}, "refused before anything is written"


@needs_kb
@pytest.mark.parametrize("file", NO_FILE)
def test_td_validate_refuses_it_in_the_same_words(file):
    assert _validate(_design(_dat(file=file))) == [_refused(file, NO_FILE[file])]


@KINDS
@pytest.mark.parametrize("standalone", [True, False])
@pytest.mark.parametrize("more", [{}, {"text": "x"}])
def test_a_folder_that_is_there_is_no_file(tmp_path, more, standalone, kind):
    """Only the build can see it. With a text in the design too, as for every other path."""
    _put(tmp_path, "shaders/mine.glsl", "mine")
    with pytest.raises(ValueError) as refusal:
        _build(tmp_path, _design(_dat(file="shaders", **more), standalone=standalone), kind)
    assert str(refusal.value) == _refused("shaders", "there is a folder of that name")
    assert {k: v for k, v in _files(tmp_path).items() if ".dir/" not in k} == {
        "shaders/mine.glsl": b"mine"}


@KINDS
def test_a_file_that_is_not_utf_8_is_named(tmp_path, kind):
    """The answer was "'utf-8' codec can't decode byte 0xe9 in position 3"."""
    (tmp_path / "a.txt").write_bytes("caf\xe9".encode("cp1252"))
    with pytest.raises(ValueError) as stopped:
        _build(tmp_path, _design(_dat(file="a.txt"), standalone=True), kind)
    assert str(stopped.value) == (
        "operator 'f': the file 'a.txt' in the output folder is not UTF-8 (byte 0xe9 at "
        "position 3). Save it as UTF-8, or put its text in the design.")


@KINDS
@pytest.mark.parametrize("standalone", [True, False])
def test_a_file_that_cannot_be_read_or_written_is_named_as_the_design_does(
        tmp_path, monkeypatch, standalone, kind):
    """The answer held Windows' own sentence, with the whole path on this computer."""
    _put(tmp_path, FILE, "mine")

    def locked(path, *_):
        raise PermissionError(13, "Permission denied", str(path))
    design = _design(_dat(file=FILE, **{"text": "x"} if not standalone else {}),
                     standalone=standalone)
    for name in ("read_bytes", "write_bytes"):
        real = getattr(Path, name)
        monkeypatch.setattr(Path, name, lambda self, *a, real=real: (
            locked if self.name == "a.glsl" else real)(self, *a))
    with pytest.raises((ValueError, RuntimeError)) as stopped:
        _build(tmp_path, design, kind)
    said = str(stopped.value)
    assert f"'{FILE}'" in said and "Permission denied" in said
    assert tmp_path.name not in said


@pytest.mark.parametrize("file", ["https/a.glsl", "http.txt", "a.b/c", "notes//a.txt", "./a.txt"])
def test_a_path_that_only_looks_like_one_is_taken(tmp_path, file):
    _put(tmp_path, file, "x")
    assert (_build(tmp_path, _design(_dat(file=file))) and
            (_root(tmp_path, "toe") / "f.text").read_bytes().endswith(b"x"))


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
    want, found = _whole_answer(tmp_path / "under", under, kind), _validate(under)
    if type == "null" and not isinstance(want, str):    # beside the name it is said as well
        said = f"'d1' (DAT:null) {NO_PARAMETER}"
        want[1].append(said)
        found["FILE_NOT_READ"] = [said]
    assert _whole_answer(tmp_path / "beside", beside, kind) == want
    assert _validate(beside) == found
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

NO_PARAMETER = "has no parameter \"file\", so \"file\" beside \"name\" has no effect here."
UNDER = ("\"file\" beside \"name\" is read on a DAT only, so it has no effect here. Give it "
         "under \"parameters\".")


def _component(**more):
    return {"name": "c", "type": "base", "family": "COMP", **more}


NOT_READ = {
    "a Movie File In TOP": (
        {"name": "m", "type": "moviefilein", "family": "TOP", "file": "media/a.mov"},
        f"'m' (TOP:moviefilein): {UNDER}"),
    "one that writes its file": (
        {"name": "m", "type": "moviefileout", "family": "TOP", "file": "media/a.mov"},
        f"'m' (TOP:moviefileout): {UNDER}"),
    "a GLSL TOP": (_glsl(file=FILE), (
        f"'g' (TOP:glsl) {NO_PARAMETER} Give its text as \"shader\" or \"compute\", or the "
        f"file to a Text DAT named 'g_pixel' or 'g_compute' beside it.")),
    "a GLSL TOP given an address": (_glsl(file="https://example.com/a.glsl"), (
        f"'g' (TOP:glsl) {NO_PARAMETER} Give its text as \"shader\" or \"compute\".")),
    "a Script CHOP given a path no DAT can link": (
        {"name": "s", "type": "script", "family": "CHOP", "file": "../a.py"},
        f"'s' (CHOP:script) {NO_PARAMETER} Give its text as \"callbacks\"."),
    "a GLSL TOP that names its DAT": (_glsl(file=FILE, parameters={"pixeldat": "sim"}), (
        f"'g' (TOP:glsl) {NO_PARAMETER} Give its text as \"shader\" or \"compute\", or the "
        f"file to a Text DAT named 'sim' or 'g_compute' beside it.")),
    "a Script CHOP": (
        {"name": "s", "type": "script", "family": "CHOP", "file": "scripts/s.py"},
        f"'s' (CHOP:script) {NO_PARAMETER} Give its text as \"callbacks\", or the file to a "
        f"Text DAT named 's_callbacks' beside it."),
    "a Script DAT": (_dat("s", "script", file="scripts/s.py"), (
        f"'s' (DAT:script) {NO_PARAMETER} Give its text as \"callbacks\", or the file to a "
        f"Text DAT named 's_callbacks' beside it.")),
    "a Ramp TOP": (
        {"name": "r", "type": "ramp", "family": "TOP", "file": "data/keys.tsv"},
        f"'r' (TOP:ramp) {NO_PARAMETER} Give its rows as \"keys\", or the file to a Table DAT "
        f"named 'r_keys' beside it."),
    "a component from a .tox": (
        {"name": "c", "type": "base", "family": "COMP", "file": "parts/a.TOX"},
        f"'c' (COMP:base) {NO_PARAMETER} To load the component from that file give it as "
        f"\"external_tox\"."),
    "a component from a .tox that lists its inside": (
        _component(file="parts/a.tox", operators=[_dat("n", "null")]),
        f"'c' (COMP:base) {NO_PARAMETER} To load the component from that file give it as "
        f"\"external_tox\" and take out what the design lists inside it."),
    "a component": ({"name": "c", "type": "base", "family": "COMP", "file": {"value": "a"}},
                    f"'c' (COMP:base) {NO_PARAMETER}"),
    "one with no file and no text": (_dat("n", "null", file="a.txt"),
                                     f"'n' (DAT:null) {NO_PARAMETER}"),
}


@pytest.mark.parametrize("case", NOT_READ)
def test_a_file_that_is_not_read_is_named_with_what_works(case):
    op, said = NOT_READ[case]
    assert _by_the_rule(_design(op)) == {"FILE_NOT_READ": [said]}


@needs_kb
@KINDS
@pytest.mark.parametrize("case", NOT_READ)
def test_the_build_says_it_too(tmp_path, case, kind):
    op, said = NOT_READ[case]
    assert [w for w in _build(tmp_path, _design(op), kind).build_warnings
            if "beside \"name\"" in w] == [said]


HELPERS = [(token, spec) for token, specs in node_layout.load_docked_specs().items()
           for spec in specs if spec["dat"] in ("text", "table")]


@needs_kb
@pytest.mark.parametrize("token, spec", HELPERS, ids=[t + s["suffix"] for t, s in HELPERS])
def test_the_advice_works_for_every_operator_with_a_helper(tmp_path, token, spec):
    """Followed to the letter, the text of the file is in the DAT the operator reads."""
    family, type_ = token.split(":")
    host = {"name": "h", "type": type_, "family": family}
    said = _by_the_rule(_design(dict(host, file="a.txt")))["FILE_NOT_READ"][0]
    if "under \"parameters\"" in said:
        return                              # it has a parameter "file" of its own
    table = spec["dat"] == "table"
    fields = re.findall(r'"(\w+)"', said.split("Give its ")[1].split(", or the file")[0])
    dats = re.findall(r"'(\w+)'", said.split("named ")[1])
    name = f"h{spec['suffix']}"
    field = fields[dats.index(name)]
    given = [["mine", "x"]] if table else "mine\tx"
    _put(tmp_path / "file", "a.txt", "mine\tx")
    designs = {"field": _design(dict(host, **{field: given})),
               "file": _design(host, _dat(name, spec["dat"], file="a.txt"))}
    for way, design in designs.items():
        _build(tmp_path / way, design)
        held = _root(tmp_path / way, "toe") / name
        if table:
            assert design_parts.read_table_file(f"{held}.table") == [["mine", "x"]], way
        else:
            assert design_parts.read_text_file(f"{held}.text") == "mine\tx", way
        if spec.get("host_param"):
            assert f"{spec['host_param']} 0 {name}" in (held.parent / "h.parm").read_text(), way


@needs_kb
@pytest.mark.parametrize("case", NOT_READ)
def test_td_validate_names_it_too(case):
    design = _design(NOT_READ[case][0])
    assert _validate(design)["FILE_NOT_READ"] == _by_the_rule(design)["FILE_NOT_READ"]


# ---- ... on an operator that reads a DAT of the design already ------------------------

def _script(name="s", **more):
    return {"name": name, "type": "script", "family": "CHOP", "file": "s/a.py", **more}


def _inside(*operators, **more):
    return {"name": "c", "type": "base", "family": "COMP", "operators": list(operators), **more}


def _to(link, par="callbacks"):
    return {"parameters": {par: link}}


OUT = ("take that parameter out and give its text as \"callbacks\", or the file to a Text DAT "
       "named 's_callbacks' beside it.")
AN_EXPRESSION = ("Its parameter \"callbacks\" is an expression, and no build can tell which DAT "
                 f"it names: give the file to that DAT in place of its text, or {OUT}")
OLD = _dat("cb", text="OLD")
# (the operators, what is said after "has no effect here.")
READS_ANOTHER = {
    "a path to a DAT with a text": (
        [OLD, _inside(_script(**_to("../cb")))],
        "Give the file to 'cb', the DAT its \"callbacks\" names, in place of the text there."),
    "a path to a DAT without one": (
        [_dat("cb"), _inside(_script(**_to("../cb")))],
        "Give the file to 'cb', the DAT its \"callbacks\" names."),
    "a path down": (
        [_script(**_to("c/cb")), _inside(OLD)],
        "Give the file to 'c/cb', the DAT its \"callbacks\" names, in place of the text there."),
    "a path to a table": (
        [_dat("cb", "table", rows=[["a"]]), _inside(
            {"name": "s", "type": "ramp", "family": "TOP", "file": "k.tsv",
             **_to("../cb", "dat")})],
        "Give the file to 'cb', the DAT its \"dat\" names, in place of the rows there."),
    "a name of a DAT with a text": (
        [OLD, _script(**_to("cb"))],
        "Give the file to 'cb', the DAT its \"callbacks\" names, in place of the text there."),
    "a name of a DAT without one": (
        [_dat("cb"), _script(**_to("cb"))],
        "Give its text as \"callbacks\", or the file to a Text DAT named 'cb' beside it."),
    "a name as an object": (
        [_dat("cb"), _script(**_to({"value": "cb"}))],
        "Give the file to 'cb', the DAT its \"callbacks\" names."),
    "an expression": ([OLD, _script(**_to({"expr": "op('cb')"}))], AN_EXPRESSION),
    "an expression as a text": ([OLD, _script(**_to("op('cb')"))], AN_EXPRESSION),
    "a path to nothing": (
        [_inside(_script(**_to("../cb")))], f"Its parameter \"callbacks\" is \"../cb\": {OUT}"),
    "a path out of the project": (
        [_script(**_to("../../cb"))], f"Its parameter \"callbacks\" is \"../../cb\": {OUT}"),
    "a path from the root": (
        [OLD, _script(**_to("/project1/cb"))],
        f"Its parameter \"callbacks\" is \"/project1/cb\": {OUT}"),
    "a path to no DAT": (
        [{"name": "cb", "type": "null", "family": "CHOP"}, _inside(_script(**_to("../cb")))],
        f"Its parameter \"callbacks\" is \"../cb\": {OUT}"),
    "a DAT that keeps no text": (
        [_dat("cb", "null"), _script(**_to("cb"))],
        f"Its parameter \"callbacks\" is \"cb\": {OUT}"),
    "nothing, as asked": (
        [_script(**_to({"raw": ""}))], f"Its parameter \"callbacks\" is \"\": {OUT}"),
    "its own helper's name, with a text": (
        [_dat("s_callbacks", text="OLD"), _script()],
        "Give the file to 's_callbacks', the DAT beside it that it reads, in place of the text "
        "there."),
    "its own helper's name, no DAT": (
        [{"name": "s_callbacks", "type": "null", "family": "CHOP"}, _script()], ""),
    "an expression, and a helper's name with a text": (
        [_dat("s_callbacks", text="OLD"), _script(**_to({"expr": "op('cb')"}))],
        AN_EXPRESSION.split("take that")[0] + "take that parameter out and give the file to "
        "'s_callbacks', the DAT beside it that it reads, in place of the text there."),
    "a text of its own": ([_script(callbacks="NEW")], "Its text is the one in \"callbacks\"."),
    "a path, and a file no DAT can link": (
        [OLD, _inside(_script(**{**_to("../cb"), "file": "C:/a.py"}))],
        "Give the text to 'cb', the DAT its \"callbacks\" names, in place of the text there."),
    "an expression, and a file no DAT can link": (
        [_script(**{**_to({"expr": "op('cb')"}), "file": "C:/a.py"})],
        "Its parameter \"callbacks\" is an expression, and no build can tell which DAT it "
        "names: give the text to that DAT in place of its text, or take that parameter out and "
        "give its text as \"callbacks\"."),
    "a GLSL TOP, a path": (
        [_dat("sim", text="OLD"), _inside(_glsl("s", file=FILE, **_to("../sim", "pixeldat")))],
        "Give the file to 'sim', the DAT its \"pixeldat\" names, in place of the text there."),
    "a GLSL TOP, an expression": (
        [_dat("sim"), _glsl("s", file=FILE, **_to({"expr": "op('sim')"}, "pixeldat"))],
        AN_EXPRESSION.replace("parameter \"callbacks\"", "parameter \"pixeldat\"").replace(
            "as \"callbacks\"", "as \"shader\"").replace("s_callbacks", "s_pixel")),
    "a GLSL TOP, a path of its compute shader": (
        [_dat("sim"), _inside(_glsl("s", file=FILE, **_to("../sim", "computedat")))],
        "Give its text as \"shader\", or the file to a Text DAT named 's_pixel' beside it."),
    "a GLSL TOP with its pixel shader": (
        [_glsl("s", file=FILE, shader="x")], "Its text is the one in \"shader\"."),
    "a GLSL TOP with its compute shader": (
        [_glsl("s", file=FILE, compute="x")],
        "Give its text as \"shader\", or the file to a Text DAT named 's_pixel' beside it."),
}


def _advice(design):
    said, = _by_the_rule(design)["FILE_NOT_READ"]
    return said.split(NO_PARAMETER)[1].strip()


@pytest.mark.parametrize("case", READS_ANOTHER)
def test_the_dat_it_reads_is_named(case):
    """The advice was a DAT with the helper's name also when the operator read another one:
    followed, it was valid and SUCCESS, and the file was read by nobody."""
    operators, said = READS_ANOTHER[case]
    assert _advice(_design(*operators)) == said


@needs_kb
@KINDS
@pytest.mark.parametrize("case", READS_ANOTHER)
def test_both_tools_name_the_dat_it_reads(tmp_path, case, kind):
    operators, said = READS_ANOTHER[case]
    design = _design(*operators)
    want = _by_the_rule(design)["FILE_NOT_READ"]
    assert want[0].endswith(f"effect here.{' ' * bool(said)}{said}")
    assert _validate(design)["FILE_NOT_READ"] == want
    assert [w for w in _build(tmp_path, design, kind).build_warnings
            if NO_PARAMETER in w] == want


OF_THEIR_OWN = [(token, spec) for token, spec in HELPERS
                if not file_parameters.has(token, "file") and spec.get("host_param")]


@needs_kb
@pytest.mark.parametrize("link", ["path", "expression"])
@pytest.mark.parametrize("token, spec", OF_THEIR_OWN,
                         ids=[t + s["suffix"] for t, s in OF_THEIR_OWN])
def test_the_advice_works_for_every_operator_that_links_its_dat(tmp_path, token, spec, link):
    """Followed to the letter, the file's text is in the DAT the operator's parameter names."""
    family, type_ = token.split(":")
    par, table = spec["host_param"], spec["dat"] == "table"
    params = {par: "../old" if link == "path" else {"expr": "op('../old')"}}
    host = {"name": "h", "type": type_, "family": family}
    old = _dat("old", spec["dat"], **({"rows": [["OLD"]]} if table else {"text": "OLD"}))
    said = _advice(_design(old, _inside(dict(host, file="a.txt", parameters=params))))
    mine, given = {"file": "a.txt"}, [["mine", "x"]] if table else "mine\tx"
    if len([1 for t, _ in OF_THEIR_OWN if t == token]) > 1 and spec["role"] != "pixel":
        # it advises the operator's other helpers, which are open, and not this one
        assert said.startswith("Give its ") and f"h{spec['suffix']}'" not in said
        return
    followed = {}
    if link == "path":
        assert said.startswith(f"Give the file to 'old', the DAT its \"{par}\" names, in place")
        followed["old"] = [_dat("old", spec["dat"], **mine),
                           _inside(dict(host, parameters=params))]
    else:
        assert said.startswith(f'Its parameter "{par}" is an expression')
        field = re.search(r'give its \w+ as "(\w+)"', said)[1]
        name = re.search(r"named '(\w+)' beside", said)[1]
        followed[name] = [old, _inside(dict(host, **{field: given}))]
        followed[f"{name} "] = [old, _inside(host, _dat(name, spec["dat"], **mine))]
    for name, operators in followed.items():
        out = tmp_path / str(len(name))
        _put(out, "a.txt", "mine\tx")
        assert not _by_the_rule(_design(*operators)).get("FILE_NOT_READ")
        _build(out, _design(*operators))
        root, name = _root(out, "toe"), name.strip()
        held = root / name if name == "old" else root / "c" / name
        if table:
            assert design_parts.read_table_file(f"{held}.table") == [["mine", "x"]]
        else:
            assert design_parts.read_text_file(f"{held}.text") == "mine\tx"
        reads = "../old" if name == "old" else name
        assert f"{par} 0 {reads}\n" in (root / "c" / "h.parm").read_text()


@KINDS
@pytest.mark.parametrize("type, beside, under, used, lost", [
    ("text", "a.txt", "b.txt", '"a.txt"', '"b.txt"'),        # the DAT's own link goes first
    ("text", {"expr": "app.name"}, "b.txt", '"b.txt"', '{"expr": "app.name"}'),
    pytest.param("filein", "a.txt", "b.txt", '"b.txt"', '"a.txt"', marks=needs_kb),
])
def test_a_file_given_twice_is_named(tmp_path, type, beside, under, used, lost, kind):
    design = _design(_dat("d1", type, file=beside, text="x" if type == "text" else None,
                          parameters={"file": under}), standalone=True)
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
