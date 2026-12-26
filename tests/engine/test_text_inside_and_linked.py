"""A built DAT holds its text and is linked to its file, both at once (ticket 336).

Owner ruling, 26 December 2026: the text is embedded as well as linked as a sync file. Until
then a default build embedded the text and linked nothing, and a linked build
(``"standalone": false``) left the shader, script and table DATs it makes itself empty inside.

What a build has to write was read in TouchDesigner 2025.33550: a file that is there wins over
the text inside, also an older or an empty one; one that is not there leaves the text inside in
place, with the warning "File not found for sync" on the DAT and no error. ``loadonstart`` beside
Sync changes nothing. A component looks for its files beside the project that loads it.
"""
import copy
import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
import bootstrap  # noqa: E402
bootstrap.setup()

from core import dat_files, design as dz, design_parts  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

KINDS = pytest.mark.parametrize("kind", ["toe", "tox"])
WAYS = pytest.mark.parametrize("way", [{}, {"standalone": None}, {"standalone": False}],
                               ids=["left out", "null", "false"])
SHADER = "// ü\nout vec4 fragColor;\nvoid main() { fragColor = vec4(1.0); }\n"
SCRIPT = "def onCook(scriptOp):\n    return\n"
KEYS = [["pos", "r"], ["0", "1"]]
GLSL = {"name": "glsl1", "type": "glsl", "family": "TOP", "shader": SHADER}
CHOP = {"name": "s1", "type": "script", "family": "CHOP", "callbacks": SCRIPT}
RAMP = {"name": "r1", "type": "ramp", "family": "TOP", "keys": KEYS}


def _dat(name="t", type="text", **more):
    return {"name": name, "type": type, "family": "DAT", **more}


def _build(folder, operators, kind="toe", name="p", files=(), **more):
    """The builder after a build into ``folder``, which holds ``files`` before it. Nothing is
    packed; the files a build links are put beside the built file."""
    for rel, data in dict(files).items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_bytes(data)
    b = (ToxBuilder if kind == "tox" else ToeBuilderBridge)(str(folder), verbose=False)

    def in_place_of_packing(_name):
        b._guard().commit(b._linked_files)
    design = {"operators": copy.deepcopy(operators), **more}
    if kind == "tox":
        b._collapse_tox = in_place_of_packing
        b.build_tox(design, name)
    else:
        b._collapse = in_place_of_packing
        b.build_from_design(design, name)
    return b


def _at(b, dat, end):
    return next(b.project_dir.rglob(f"{dat}.{end}"), None)


def _link(b, dat):
    """The lines about the file in the DAT's ``.parm``."""
    return [line for line in _at(b, dat, "parm").read_text(encoding="utf-8").split("\n")
            if re.match(r"file |syncfile |loadonstart |defaultreadencoding ", line)]


def _inside(b, dat):
    path = _at(b, dat, "text")
    if path is not None:
        return design_parts.read_text_file(path)
    path = _at(b, dat, "table")
    return path and design_parts.read_table_file(path)


def _beside(folder):
    """The files a build put beside the built one."""
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in Path(folder).rglob("*")
            if p.is_file() and ".dir" not in p.as_posix() and not p.name.endswith(".toc")
            and not p.name.startswith(".")}


def _warnings(design):
    """``td_validate``'s sentences about links left out (a test that asks needs the KB)."""
    from validation.td_rules_validator import TDRulesValidator
    network = FormatConverter().from_builder(copy.deepcopy(design))
    return [w.message for w in TDRulesValidator().validate(network).warnings
            if w.code == "FILE_NOT_LINKED"]


# ---- the default --------------------------------------------------------------------------

@KINDS
@WAYS
@pytest.mark.parametrize("operator, dat, file, inside, data", [
    (GLSL, "glsl1_pixel", "shaders/{}glsl1_pixel.glsl", SHADER, SHADER.encode("utf-8")),
    (CHOP, "s1_callbacks", "scripts/{}s1_callbacks.py", SCRIPT, SCRIPT.encode("utf-8")),
    (RAMP, "r1_keys", "tables/{}r1_keys.tsv", KEYS, b"pos\tr\n0\t1\n"),
    (_dat(text="a\nb", file="d/a.txt"), "t", "d/a.txt", "a\nb", b"a\nb"),
    (_dat(type="table", rows=KEYS, file="d/a.csv"), "t", "d/a.csv", KEYS, b"pos,r\n0,1\n"),
    (_dat(type="execute", text=SCRIPT, file="x.py"), "t", "x.py", SCRIPT, SCRIPT.encode("utf-8")),
], ids=["shader", "script", "table", "a text", "rows", "an Execute DAT"])
def test_the_text_is_inside_and_in_the_file(tmp_path, kind, way, operator, dat, file, inside, data):
    b = _build(tmp_path, [operator], kind, **way)
    file = file.format("p/" if kind == "tox" else "")
    assert _inside(b, dat) == inside
    assert _link(b, dat) == [f"file 0 {file}", "syncfile 0 on", "defaultreadencoding 0 utf8"]
    assert _beside(tmp_path) == {file: data}                    # UTF-8, no byte order mark
    assert b.build_warnings == []


@KINDS
@WAYS
@pytest.mark.parametrize("operator, dat, start", [
    ({"name": "g", "type": "glsl", "family": "TOP"}, "g_pixel", "// Example Pixel Shader"),
    (GLSL, "glsl1_compute", "// Example Compute Shader"),
    ({**CHOP, "callbacks": ""}, "s1_callbacks", "def "),
    ({"name": "r1", "type": "ramp", "family": "TOP"}, "r1_keys", "pos"),
], ids=["shader", "beside a shader", "script", "table"])
def test_a_helper_with_its_default_text_alone_gets_no_file(tmp_path, kind, way, operator, dat, start):
    """Owner, 26 December 2026: "I don't want a script folder with default scripts in them"."""
    b = _build(tmp_path, [operator], kind, **way)
    assert start in str(_inside(b, dat)) and _link(b, dat) == []
    assert not [rel for rel in _beside(tmp_path) if dat in rel]
    assert b.build_warnings == []
    if operator is not GLSL:
        assert _beside(tmp_path) == {}
        assert b.files_needed().startswith(f"none: p.{kind} is self-contained")


@KINDS
@pytest.mark.parametrize("way", [{}, {"standalone": False}], ids=["left out", "false"])
def test_a_dat_without_a_file_gets_none(tmp_path, kind, way):
    b = _build(tmp_path, [_dat(text="x")], kind, **way)
    assert (_inside(b, "t"), _link(b, "t"), _beside(tmp_path)) == ("x", [], {})
    assert b.files_needed().startswith("none: ")


@KINDS
def test_one_file_when_the_design_asks_for_it(tmp_path, kind):
    design = [GLSL, CHOP, RAMP, _dat(text="x", file="a.txt", sync=True)]
    b = _build(tmp_path, design, kind, standalone=True)
    for dat, inside in (("glsl1_pixel", SHADER), ("s1_callbacks", SCRIPT), ("r1_keys", KEYS),
                        ("t", "x")):
        assert (_inside(b, dat), _link(b, dat)) == (inside, [])
    assert _beside(tmp_path) == {}
    assert b.files_needed().startswith(f"none: p.{kind} is self-contained")


@pytest.mark.requires_kb                    # td_validate asks it
def test_the_default_stands_in_one_place(tmp_path, monkeypatch):
    """Turned there, both tools follow, and what a design says for itself stays."""
    design = [GLSL, _dat(text="x", file="a.txt")]
    monkeypatch.setattr(dz, "LINKED_BY_DEFAULT", frozenset(("named",)))
    b = _build(tmp_path / "named", design)
    assert set(_beside(tmp_path / "named")) == {"a.txt"}
    assert _link(b, "glsl1_pixel") == [] and _inside(b, "glsl1_pixel") == SHADER
    monkeypatch.setattr(dz, "LINKED_BY_DEFAULT", frozenset())
    b = _build(tmp_path / "none", design)
    assert _beside(tmp_path / "none") == {} and _inside(b, "glsl1_pixel") == SHADER
    assert b.build_warnings == _warnings({"operators": design}) != []
    _build(tmp_path / "asked", design, standalone=False)
    assert "a.txt" in _beside(tmp_path / "asked")
    assert "shaders/glsl1_pixel.glsl" in _beside(tmp_path / "asked")


# ---- what the design says of its link -----------------------------------------------------

@KINDS
@pytest.mark.parametrize("way", [{}, {"standalone": False}], ids=["left out", "false"])
@pytest.mark.parametrize("more, lines", [
    ({}, ["syncfile 0 on"]),
    ({"sync": True}, ["syncfile 0 on"]),
    ({"sync": None}, ["syncfile 0 on"]),
    ({"sync": False}, []),
    ({"parameters": {"syncfile": False}}, ["syncfile 0 off"]),
    ({"parameters": {"loadonstart": True}}, ["syncfile 0 on", "loadonstart 0 on"]),
    ({"parameters": {"syncfile": True, "loadonstart": False}},
     ["syncfile 0 on", "loadonstart 0 off"]),
])
def test_a_link_is_synced_unless_the_design_says_no(tmp_path, kind, way, more, lines):
    b = _build(tmp_path, [_dat(text="x", file="a.txt", **more)], kind, **way)
    assert _link(b, "t") == ["file 0 a.txt", *lines, "defaultreadencoding 0 utf8"]


NINE = ["text", "table", "execute", "chopexec", "datexec", "opexec", "panelexec", "parexec",
        "pargroupexec"]


@KINDS
@pytest.mark.parametrize("type", NINE)
def test_a_link_to_a_file_that_is_not_there_is_kept_and_said(tmp_path, kind, type):
    """The case of the build gate: a link, no text in the design, no file on disk."""
    link = {"file": "gate.txt", "syncfile": True, "loadonstart": True}
    b = _build(tmp_path, [_dat(type=type, parameters=link)], kind)
    assert _link(b, "t")[:3] == ["file 0 gate.txt", "syncfile 0 on", "loadonstart 0 on"]
    assert _beside(tmp_path) == {}                  # an empty file would win over any text
    word = "rows" if type == "table" else "text"
    assert b.build_warnings == [
        f"'t' is empty in p.{kind}: the design gives it no {word}, and there is no file "
        f"'gate.txt' in the output folder, where the build looks for it. Put the {word} in the "
        f"design, or that file in the output folder, and build again. The DAT is linked to "
        f"'gate.txt' all the same."]
    assert "came out empty: 'gate.txt' (t)" in b.files_needed()
    # both ways of the sentence work
    b = _build(tmp_path, [_dat(type=type, parameters=link)], kind, files={"gate.txt": b"# a\n"})
    assert _inside(b, "t") and b.build_warnings == []


@KINDS
def test_an_empty_text_is_none(tmp_path, kind):
    """TouchDesigner takes an empty file over the text inside: none is ever written."""
    b = _build(tmp_path, [_dat("a", text="", file="a.txt"),
                          _dat("b", "table", rows=[], file="b.csv")], kind)
    assert _beside(tmp_path) == {}
    assert [w.split(":")[0] for w in b.build_warnings] == [f"'{n}' is empty in p.{kind}"
                                                           for n in "ab"]


# ---- the file is there already --------------------------------------------------------------

@KINDS
@pytest.mark.parametrize("type, file, data, inside", [
    ("text", "a.txt", "ü\r\n".encode("utf-8"), "ü\r\n"),
    ("text", "a.txt", b"\xef\xbb\xbfx", "x"),
    ("table", "a.csv", b'a,"b, c"\n', [["a", "b, c"]]),
    ("table", "a.tsv", b"a\tb\n", [["a", "b"]]),
])
def test_a_text_left_to_its_file_is_inside_too(tmp_path, kind, type, file, data, inside):
    b = _build(tmp_path, [_dat(type=type, file=file)], kind, files={file: data})
    assert _inside(b, "t") == inside
    assert _link(b, "t")[:2] == [f"file 0 {file}", "syncfile 0 on"]
    assert _beside(tmp_path) == {file: data}        # left as it is
    assert b.build_warnings == []


@pytest.mark.parametrize("first", ["a", "b"])
def test_two_dats_of_one_file_hold_the_same(tmp_path, first):
    dats = [_dat("a", text="one", file="x.txt"), _dat("b", file="x.txt")]
    b = _build(tmp_path, dats if first == "a" else dats[::-1])
    assert _inside(b, "a") == _inside(b, "b") == "one"
    assert b.build_warnings == []


HELPERS = [(token, spec) for token, specs in
           json.loads((REPO / "KB/docked_dats.json").read_text(encoding="utf-8")).items()
           for spec in specs if spec.get("stub")]


@pytest.mark.requires_kb                    # some of these hosts are built from it
@pytest.mark.parametrize("token, spec", HELPERS, ids=[t + s["suffix"] for t, s in HELPERS])
def test_the_default_text_given_by_the_design_is_no_text_of_its_own(tmp_path, token, spec):
    """For each helper DAT there is: line ends and white space at the end of a line or of the
    text make it no other text. Anything else does, and then it has its file."""
    family, _, kind = token.partition(":")
    dat, stub = "h1" + spec["suffix"], spec["stub"]
    host = {"name": "h1", "type": kind, "family": family}
    field = design_parts.named_field(spec["role"])
    file = design_parts.linked_name(spec, dat)
    ends = [stub, stub.replace("\n", "\r\n"), stub.rstrip() + "\n\n",
            "\n".join(line + "  " for line in stub.split("\n")) + "\n \n"]
    if spec["dat"] == "table":
        ends.append([row.split("\t") for row in stub.split("\n")])
    for n, text in enumerate(ends):
        b = _build(tmp_path / f"default{n}", [{**host, field: text}])
        assert (_link(b, dat), _beside(tmp_path / f"default{n}"), b._linked_files) == ([], {}, [])
        assert b.files_needed().startswith("none: ")
    b = _build(tmp_path / "own", [{**host, field: "z" + stub}])
    assert _link(b, dat)[0] == f"file 0 {file}" and set(_beside(tmp_path / "own")) == {file}


def test_every_role_of_a_helper_is_asked():
    assert {spec["role"] for _token, spec in HELPERS} == {
        "callbacks", "pixel", "vertex", "compute", "ptCompute", "vertCompute", "primCompute",
        "keys", "coefficients", "filterdat", "grouptable", "list", "mappingtable",
        "routingtable", "rules"}


BARE = {k: v for k, v in GLSL.items() if k != "shader"}
PIXEL = "shaders/glsl1_pixel.glsl"
NO_LONGER = (f"{PIXEL} in the output folder, left by an earlier build of p.toe, is no longer used: "
             f"this one does not link it, so editing it changes nothing. Left in place, not "
             f"deleted.")


@pytest.mark.parametrize("now", [BARE, {**GLSL, "shader": "default"}], ids=["none", "the default"])
def test_a_helper_whose_text_the_design_dropped_leaves_its_file(tmp_path, now):
    default = _inside(_build(tmp_path / "other", [BARE]), "glsl1_pixel")
    now = {**now, **({"shader": default + "\n"} if "shader" in now else {})}
    _build(tmp_path, [GLSL])
    b = _build(tmp_path, [now])
    assert _inside(b, "glsl1_pixel").rstrip() == default.rstrip()
    assert _link(b, "glsl1_pixel") == [] and b.files_needed().startswith("none: ")
    assert _beside(tmp_path)[PIXEL] == SHADER.encode("utf-8")
    assert b.build_warnings == [NO_LONGER]


@pytest.mark.parametrize("way", [{}, {"standalone": False}, {"standalone": True}],
                         ids=["left out", "false", "true"])
@pytest.mark.parametrize("data", [b"// mine\n", b"\xfc", b""], ids=["a text", "no UTF-8", "empty"])
def test_a_file_the_design_says_nothing_of_is_not_taken(tmp_path, way, data):
    b = _build(tmp_path, [BARE], files={PIXEL: data}, **way)
    assert "// Example Pixel Shader" in _inside(b, "glsl1_pixel")
    assert _link(b, "glsl1_pixel") == [] and _beside(tmp_path) == {PIXEL: data}
    assert b.build_warnings == [
        f"'glsl1_pixel': found '{PIXEL}' in the output folder (hand-edited?) and did NOT use it: "
        f"the design gives 'glsl1_pixel' no text of its own, so it holds its default text. If "
        f"that file is meant for it, give its text as \"pixel_shader\" of 'glsl1'."]
    # what the sentence advises works
    if data == b"// mine\n":
        b = _build(tmp_path, [{**BARE, "pixel_shader": data.decode()}], **way)
        assert _inside(b, "glsl1_pixel") == "// mine\n" and _beside(tmp_path) == {PIXEL: data}


def test_a_file_that_is_no_utf8_is_linked_and_named(tmp_path):
    b = _build(tmp_path, [_dat(file="a.txt")], files={"a.txt": b"\xfc"})
    assert _inside(b, "t") is None and _beside(tmp_path)["a.txt"] == b"\xfc"
    assert len(b.build_warnings) == 1 and "is not UTF-8 (byte 0xfc" in b.build_warnings[0]
    assert "(not t, whose text is in the file alone)" in b.files_needed()


def test_a_file_edited_by_hand_is_kept_beside_the_new_one(tmp_path):
    design = [GLSL, _dat(text="x", file="a.txt")]
    _build(tmp_path, design)
    for file in ("shaders/glsl1_pixel.glsl", "a.txt"):
        (tmp_path / file).write_bytes(b"mine")
    b = _build(tmp_path, design)
    kept = [rel for rel, data in _beside(tmp_path).items() if data == b"mine"]
    assert sorted(kept) == ["Backup/a.before-rebuild-1.txt",
                            "Backup/shaders/glsl1_pixel.before-rebuild-1.glsl"]
    assert all(any(rel in w for w in b.build_warnings) for rel in kept)


# ---- a component's own folder -----------------------------------------------------------------

def test_two_components_with_one_operator_name_have_files_of_their_own(tmp_path):
    """TouchDesigner looks for them beside the project that loads them both."""
    red, blue = "// red\n", "// blue\n"
    for name, text in (("red", red), ("blue", blue)):
        b = _build(tmp_path / name, [{**GLSL, "shader": text}], "tox", name)
        assert _link(b, "glsl1_pixel")[0] == f"file 0 shaders/{name}/glsl1_pixel.glsl"
    assert not (_beside(tmp_path / "red").keys() & _beside(tmp_path / "blue").keys())


def test_a_component_inside_a_component_too(tmp_path):
    inner = [{"name": n, "type": "base", "family": "COMP", "operators": [{**GLSL, "shader": n}]}
             for n in "ab"]
    _build(tmp_path, inner, "tox", "my glow")
    assert _beside(tmp_path)["shaders/my_glow/glsl1_pixel.glsl"] == b"a"
    assert _beside(tmp_path)["shaders/my_glow/b/glsl1_pixel.glsl"] == b"b"


def test_the_short_named_files_of_an_older_component_are_said(tmp_path):
    record = {"version": 1, "builds": {"p.tox": {"shaders/glsl1_pixel.glsl": "0" * 64}},
              "links": {"p.tox": ["shaders/glsl1_pixel.glsl"]}}
    b = _build(tmp_path, [GLSL], "tox", files={
        ".td_builder_written.json": json.dumps(record).encode(),
        "shaders/glsl1_pixel.glsl": b"old"})
    assert b.build_warnings == [
        NO_LONGER.replace("p.toe", "p.tox")]
    assert _beside(tmp_path)["shaders/glsl1_pixel.glsl"] == b"old"


# ---- a table that a tab-separated file cannot hold --------------------------------------------

ODD = [["pos", "note"], ["0", "a\tb"], ["1", "two\nlines"]]


@KINDS
def test_a_helper_table_with_a_tab_in_a_cell_has_a_csv(tmp_path, kind):
    b = _build(tmp_path, [{**RAMP, "keys": ODD}], kind)
    file = f"tables/{'p/' if kind == 'tox' else ''}r1_keys.csv"
    assert _link(b, "r1_keys")[0] == f"file 0 {file}"
    assert _inside(b, "r1_keys") == ODD
    assert dat_files.rows_in(file, _beside(tmp_path)[file].decode("utf-8")) == ODD


@pytest.mark.parametrize("rows", [[["a\tb"]], [["a\tb"], ["c"]]])
def test_a_tab_in_the_only_column(tmp_path, rows):
    b = _build(tmp_path, [_dat(type="table", rows=rows, file="t.csv")])
    assert _inside(b, "t") == rows
    assert dat_files.rows_in("t.csv", _beside(tmp_path)["t.csv"].decode("utf-8")) == rows


@pytest.mark.parametrize("repaired", [{"file": "t.csv"}, {"standalone": True}])
def test_a_named_tsv_with_a_tab_in_a_cell_is_refused_and_the_advice_works(tmp_path, repaired):
    dat = _dat(type="table", rows=ODD, file="t.tsv")
    with pytest.raises(ValueError) as e:
        _build(tmp_path, [dat])
    said = str(e.value)
    assert said == ("A cell in the rows of 't' holds a tab or a line end, and the file that the "
                    "DAT is linked to is tab-separated and cannot hold it. Give that file the "
                    "ending .csv, or the design \"standalone\": true: the table is then in the "
                    "built file alone.")
    assert design_parts.settle({"operators": [dat]}).problems == [said]      # td_validate's
    file = {k: v for k, v in repaired.items() if k == "file"}
    more = {k: v for k, v in repaired.items() if k != "file"}
    assert _inside(_build(tmp_path, [{**dat, **file}], **more), "t") == ODD


# ---- what the tools say ------------------------------------------------------------------------

def test_the_answer_says_what_the_files_are_for(tmp_path):
    after = ("p.{0} opens without them too, on the text inside it, and such a DAT then shows the "
             "warning \"File not found for sync\"; a file that is there is followed, and wins over "
             "the text inside, also when it is older or empty")
    assert _build(tmp_path / "1", [CHOP]).files_needed() == (
        "'scripts/' beside p.toe, holding the 1 file(s) it links by relative path: "
        "scripts/s1_callbacks.py; " + after.format("toe"))
    assert _build(tmp_path / "2", [CHOP], "tox").files_needed() == (
        "'scripts/' beside the .toe that loads p.tox, holding the 1 file(s) it links by relative "
        "path: scripts/p/s1_callbacks.py (copy that from the output folder); "
        + after.format("tox"))


@pytest.mark.requires_kb
@KINDS
@pytest.mark.parametrize("dat", [_dat(text="x", file="a.txt"), _dat(file="a.txt", sync=True),
                                 _dat(parameters={"file": "a.txt", "syncfile": True})])
def test_a_link_left_out_is_said_in_one_sentence_by_both_tools(tmp_path, kind, dat):
    said = ("'t': the file 'a.txt' is not linked, since this build puts every text into the built "
            "file alone. Give the design \"standalone\": false to have it linked as well.")
    b = _build(tmp_path, [dat], kind, standalone=True)
    assert [w for w in b.build_warnings if "not linked" in w] == [said]
    assert _warnings({"operators": [dat], "standalone": True}) == [said]
    assert _warnings({"operators": [dat]}) == []
    b = _build(tmp_path, [dat], kind, standalone=False)
    assert _link(b, "t")[0] == "file 0 a.txt"
