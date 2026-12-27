"""A text comes out of a built file as the design gave it, whatever letters it holds
(ticket 260).

Read in TouchDesigner 2025.33550 from files the builder wrote before this change: a folder
that ends in a backslash ran on into the texts of the next operators; a title in quotes lost
them; "10 °C, Größe" came out garbled.

The yardstick is not a guess: SAVED is a component TouchDesigner 2025.33550 itself saved
with such texts (24 December 2026, unpacked with toeexpand). It writes a backslash and a
double quote with a backslash before them, puts quotes around a field that is empty or holds
white space, and puts the mark "\\ufeff" before a field that holds a letter outside ASCII.
"""
import asyncio
import json
import random
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import parm_text  # noqa: E402

M = "\ufeff"

SAVED = {
    "own_letters.cparm":
        f"?\npages 1 {M}Übersicht\n"
        f'772804868 Title {M}Größe 1 1 0 0 1 1 1 2 0 "" "" {M}Übersicht 0\n'
        f'772804879 Mode Mode 1 1 0 0 1 1 1 2 0 "" "" {M}Übersicht 4097 2 '
        f'a {M}"Größe eins" b zwei 1\n?\n',
    "own_letters.parm": f'?\nenableexternaltox 0 off\nTitle 67108928 {M}"10 °C"\n?\n',
    "own_letters/a.parm": f"?\ntext 0 {M}Größe\nresmult 0 off\n?\n",
    "own_letters/b.parm": f'?\ntext 0 {M}"10 °C, Größe, 日本"\nresmult 0 off\n?\n',
    "own_letters/c.parm": '?\ntext 0 "C:\\\\My Videos\\\\"\nresmult 0 off\n?\n',
    "own_letters/d.parm": '?\ntext 0 "say \\"hi\\" to me"\nresmult 0 off\n?\n',
    "own_letters/e.parm": f'?\ntext 0 {M}"10 °C\nzwei"\nresmult 0 off\n?\n',
    "own_letters/f.parm": '?\ntext 0 "\\"Hello World\\""\nresmult 0 off\n?\n',
    "own_letters/g.parm":
        f"?\ntext 17 derivative {M}\"'10 °C ' + me.name\"\nresmult 0 off\n?\n",
    "own_letters/m.parm":
        f"?\nfile 16 {M}\"assets/Größe 1.mov\" app.samplesFolder+'/Map/Banana.tif'\n?\n",
}

# What each of those files was made with: operator -> (parameter, the text or the design's
# {"value", "expr"}).
TEXTS = {
    "a": "Größe",
    "b": "10 °C, Größe, 日本",
    "c": "C:\\My Videos\\",
    "d": 'say "hi" to me',
    "e": "10 °C\nzwei",
    "f": '"Hello World"',
    "g": {"value": "derivative", "expr": "'10 °C ' + me.name"},
}


def _field(line: str) -> str:
    """What stands after the name and the mode number of a .parm line."""
    return line.split(" ", 2)[2]


def _entry(name: str, code: str) -> str:
    """The saved entry of a parameter; one text goes on over a line end."""
    body = SAVED[name]
    at = body.index(f"\n{code} ") + 1
    return body[at:body.index("\n", body.index('zwei"') if name.endswith("e.parm") else at)]


# ---------------------------------------------------------------------------
# the rule itself
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("op", [k for k in TEXTS if k != "g"])
def test_a_text_is_written_as_touchdesigner_saves_it(op):
    saved = _field(_entry(f"own_letters/{op}.parm", "text"))
    assert parm_text.written(TEXTS[op]) == saved
    assert parm_text.read(saved) == TEXTS[op]


def test_quotes_and_backslashes_without_white_space_need_no_quotes_around_them():
    """As in TouchDesigner's own palette: op(\\"./text\\").par.font."""
    assert parm_text.written('op("lfo1")["chan1"]') == r'op(\"lfo1\")[\"chan1\"]'
    assert parm_text.written("C:\\media\\new.mov") == r"C:\\media\\new.mov"
    assert parm_text.written("") == '""'
    assert parm_text.written("plain") == "plain"


def test_a_text_that_begins_with_a_double_quote_stands_in_quotes():
    """TouchDesigner ends a field that begins with a double quote at the next one: from an
    older build's "clip"+str(7) it took clip and lost the parameter behind it. In quotes, its
    own escaped, it read each of these whole. (2025.33550.)"""
    assert parm_text.written('"clip"+str(7)') == r'"\"clip\"+str(7)"'
    assert parm_text.written('"Hello"') == r'"\"Hello\""'
    assert parm_text.written('"Größe"') == M + r'"\"Größe\""'


@pytest.mark.parametrize("line, text", [
    (r'text 49 0 \"clip\"+str(7)', '"clip"+str(7)'),
    (r'text 0 \"Hello\"', '"Hello"'),
    (r'T1 67108928 \"\"', '""'),
    (r'T2 67108928 \"', '"'),
    (M.join(["T3 67108928 ", r'\"Größe\"']), '"Größe"'),
    (M.join(["T4 67108928 ", "a\u00a0b"]), "a\u00a0b"),
    (M.join(["T5 67108928 ", "a\u3000b"]), "a\u3000b"),
])
def test_a_field_touchdesigner_saves_without_quotes_is_the_same_text(line, text):
    """The lines TouchDesigner wrote when it saved a component of this builder again. It
    leaves the quotes out where this builder puts them; both are read as one text."""
    assert parm_text.fields(line)[-1][0] == text
    assert parm_text.read(parm_text.written(text)) == text


def test_an_older_built_file_is_read_as_touchdesigner_reads_it():
    """Before this change a backslash was written as it is. One before any letter but a quote
    or a backslash stands for itself (read in TouchDesigner 2025.33550)."""
    assert parm_text.read("C:\\media\\new.mov") == "C:\\media\\new.mov"
    assert parm_text.read('op("lfo1")["chan1"]') == 'op("lfo1")["chan1"]'
    assert parm_text.read("'Hello\\nWorld'") == "'Hello\\nWorld'"


def test_a_single_quote_opens_nothing():
    """The reader went on from one single quote to the next: these two lines came back as one,
    and b was no parameter any more."""
    from core.component_manifest import parameter_line
    lines = parm_text.lines("a 0 'open\nb 0 x' \nc 0 40\n")
    assert [parameter_line(line)[:3] for line in lines] == \
        [("a", 0, "'open"), ("b", 0, "x'"), ("c", 0, "40")]


def test_any_text_comes_back_and_ends_where_it_ends():
    """2,000 lines of three fields each, from the letters that ever went wrong; then all of
    them as one file."""
    rng = random.Random(260)
    letters = ['"', "\\", "'", " ", "\t", "\n", "a", "n", "é", "日", "\u00a0", "#", "{", M]
    file = []
    for _ in range(2000):
        texts = ["".join(rng.choice(letters) for _ in range(rng.randrange(8)))
                 for _ in range(3)]
        line = " ".join(parm_text.written(t) for t in texts)
        assert [f[0] for f in parm_text.fields(line)] == texts, line
        file.append(line)
    assert parm_text.lines("\n".join(file) + "\n") == file


# ---------------------------------------------------------------------------
# a file TouchDesigner saved, read back
# ---------------------------------------------------------------------------
@pytest.fixture
def saved(tmp_path):
    """SAVED as toeexpand unpacks it."""
    folder = tmp_path / "own_letters.tox.dir"
    kinds = {"own_letters": "COMP:base", "own_letters/m": "TOP:moviefilein"}
    files = {}
    for name, body in SAVED.items():
        op = name.rpartition(".")[0]
        files.setdefault(f"{op}.n", f"{kinds.get(op, 'TOP:text')}\ntile 0 0 130 90\nend\n")
        files[name] = body
    for name, body in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(body.encode("utf-8"))
    (tmp_path / "own_letters.tox.toc").write_text(
        "# 4 0 0 0 1\n" + "\n".join(files) + "\n", encoding="utf-8", newline="\n")
    return folder


def _answer(folder) -> dict:
    """expand_toe_file's summary: {operator: {parameter: (value, mode)}}."""
    import mcp_server as srv
    out = json.loads(asyncio.run(srv.call_tool("expand_toe_file", {"toe_path": str(folder)}))[0].text)
    assert out["ok"] is True, out
    return {op["path"].rpartition("/")[2]: {p["name"]: (p["value"], p["mode"])
                                            for p in op["params"]}
            for op in out["data"]["operators"]}


def test_the_answer_shows_the_texts_without_the_letters_of_the_file(saved):
    shown = _answer(saved)
    for op, text in TEXTS.items():
        assert shown[op]["text"] == ((text["expr"], "expression") if op == "g"
                                     else (text, "constant")), op
    assert shown["m"]["file"] == ("assets/Größe 1.mov", "constant")
    assert shown["own_letters"]["Title"] == ("10 °C", "constant")


def test_a_registered_component_has_the_texts_too(saved):
    from core.component_manifest import manifest_from_tox
    from kb_build import user_components
    record, warnings = user_components.custom_parameters_from_skeleton(manifest_from_tox(saved))
    title, mode = record
    assert not warnings
    assert (title["name"], title["label"], title["page"], title["default"]) == \
        ("Title", "Größe", "Übersicht", "10 °C")
    assert mode["menu"] == [{"token": "a", "label": "Größe eins"}, {"token": "b", "label": "zwei"}]


def test_the_lossless_builder_writes_the_same_lines_again(saved):
    """Its own .parm writer, for a file whose raw text is missing."""
    from builders.toe_builder import TOEBuilder
    from parsers.lossless_parser import parse_toe_lossless
    network = parse_toe_lossless(saved, registry=None, verbose=False)
    builder = TOEBuilder(network, verbose=False)
    for op in network.operators:
        assert builder._generate_parm_content(op.parameters) == SAVED[f"{op.path[1:]}.parm"]


# ---------------------------------------------------------------------------
# the built file
# ---------------------------------------------------------------------------
DAT_TEXT = 'Größe "x"\nC:\\a\\\n'


def _design():
    ops = [{"name": n, "type": "text", "family": "TOP", "parameters": {"text": t}}
           for n, t in TEXTS.items()]
    ops += [
        {"name": "m", "type": "moviefilein", "family": "TOP",
         "parameters": {"file": "assets/Größe 1.mov"}},
        {"name": "videos", "type": "folder", "family": "DAT",
         "parameters": {"rootfolder": "C:\\My Videos\\", "extensions": "mov mp4"}},
        {"name": "clip", "type": "text", "family": "TOP",
         "parameters": {"text": {"expr": '"clip"+str(7)'}, "fontsizex": 20}},
        {"name": "panel", "type": "base", "family": "COMP", "customPars": [
            {"name": "Title", "type": "str", "label": "Größe", "page": "Übersicht"},
            {"name": "Mode", "type": "menu", "label": "Mode", "page": "Übersicht",
             "menuNames": ["a", "b"], "menuLabels": ["Größe eins", "zwei"]}],
         "parameters": {"Title": "10 °C"}},
        {"name": "words", "type": "text", "family": "DAT", "text": DAT_TEXT},
        {"name": "cells", "type": "table", "family": "DAT", "rows": [["10 °C", "Größe"]]},
    ]
    return {"operators": ops}


@pytest.fixture
def built(tmp_path, no_packing):
    from meta_agentic.execution.tox_builder import ToxBuilder
    ToxBuilder(str(tmp_path), verbose=False).build_tox(_design(), "letters")
    folder = tmp_path / "letters.tox.dir" / "letters"
    return lambda name: (folder / name).read_bytes().decode("utf-8")


@pytest.mark.requires_kb
def test_a_built_file_holds_the_lines_touchdesigner_saves(built):
    for op in [k for k in TEXTS if k != "g"]:
        assert f'\n{_entry(f"own_letters/{op}.parm", "text")}\n' in built(f"{op}.parm"), op
    # the builder's mode number for an expression is its own; the texts are TouchDesigner's
    assert f"\ntext 49 {_field(_entry('own_letters/g.parm', 'text'))}\n" in built("g.parm")
    assert f'\nfile 0 {M}"assets/Größe 1.mov"\n' in built("m.parm")


@pytest.mark.requires_kb
def test_a_folder_that_ends_in_a_backslash_keeps_the_parameters_behind_it(built):
    lines = built("videos.parm").splitlines()
    assert r'rootfolder 0 "C:\\My Videos\\"' in lines
    assert 'extensions 0 "mov mp4"' in lines


@pytest.mark.requires_kb
def test_an_expression_that_begins_with_a_double_quote_is_written_whole(built):
    lines = built("clip.parm").splitlines()
    assert r'text 49 0 "\"clip\"+str(7)"' in lines
    assert "fontsizex 0 20" in lines


@pytest.mark.requires_kb
def test_a_dats_own_text_stands_as_it_is(built):
    """It has a file of its own. The one of TouchDesigner's palette with letters outside ASCII
    is plain UTF-8: no mark, no quotes, no letter escaped."""
    assert built("words.text").endswith(DAT_TEXT) and M not in built("words.text")
    assert "10 °C" in built("cells.table") and M not in built("cells.table")


@pytest.mark.parametrize("file", ["a.csv", "my files/a.csv", "Größe.csv", "10 °C/Größe 1.csv",
                                  "sub\\a.csv", "sub two\\a.csv", 'a"b.csv'])
def test_the_builds_own_check_finds_a_linked_file_by_its_name(tmp_path, file):
    """The build looks whether a DAT's text is in the file its .parm names (design_parts.missing).
    By a rule of its own for that line it found none whose name has such a letter or a
    backslash, and said nothing about what is in it."""
    from core.design_parts import _linked_file
    parm = tmp_path / "d.parm"
    parm.write_bytes(f"?\nfile 0 {parm_text.written(file)}\nsyncfile 0 on\n?\n".encode("utf-8"))
    assert _linked_file(parm) == file
    parm.write_bytes(b"?\nfile 49 a.csv me.name\n?\n")            # an expression names none
    assert _linked_file(parm) is None


def test_a_warning_shows_the_texts_and_not_the_form_of_the_file():
    from meta_agentic.execution.toe_builder_bridge import _twice_warning
    dropped = ["0 " + parm_text.written('op("lfo1")[0] + 1'), parm_text.written("C:\\a b\\")]
    assert _twice_warning("g1", "vec0name", dropped, "uTime") == (
        "'g1': the parameter vec0name is given more than once "
        "(0 op(\"lfo1\")[0] + 1, C:\\a b\\, uTime); only the last, uTime, was written.")
    assert _twice_warning("g1", "vec0name", ["a"], '""').endswith('the last, "", was written.')


@pytest.mark.requires_kb
def test_custom_parameters_are_written_the_same_way(built):
    # the builder writes a menu's first entry as its default; TouchDesigner left it empty
    assert built("panel.cparm").replace(' 2 0 a "" ', ' 2 0 "" "" ') == SAVED["own_letters.cparm"]
    assert f'\nTitle 64 {M}"10 °C"\n' in built("panel.parm")
