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


def test_an_older_built_file_is_read_as_touchdesigner_reads_it():
    """Before this change a backslash was written as it is. One before any letter but a quote
    or a backslash stands for itself (read in TouchDesigner 2025.33550)."""
    assert parm_text.read("C:\\media\\new.mov") == "C:\\media\\new.mov"
    assert parm_text.read('op("lfo1")["chan1"]') == 'op("lfo1")["chan1"]'
    assert parm_text.read("'Hello\\nWorld'") == "'Hello\\nWorld'"


def test_any_text_comes_back_and_ends_where_it_ends():
    """2,000 lines of three fields each, from the letters that ever went wrong."""
    rng = random.Random(260)
    letters = ['"', "\\", "'", " ", "\t", "\n", "a", "n", "é", "日", "\u00a0", "#", "{", M]
    for _ in range(2000):
        texts = ["".join(rng.choice(letters) for _ in range(rng.randrange(8)))
                 for _ in range(3)]
        line = " ".join(parm_text.written(t) for t in texts)
        assert [f[0] for f in parm_text.fields(line)] == texts, line


# ---------------------------------------------------------------------------
# the built file
# ---------------------------------------------------------------------------
def _design():
    ops = [{"name": n, "type": "text", "family": "TOP", "parameters": {"text": t}}
           for n, t in TEXTS.items()]
    ops += [
        {"name": "m", "type": "moviefilein", "family": "TOP",
         "parameters": {"file": "assets/Größe 1.mov"}},
        {"name": "videos", "type": "folder", "family": "DAT",
         "parameters": {"rootfolder": "C:\\My Videos\\", "extensions": "mov mp4"}},
        {"name": "panel", "type": "base", "family": "COMP", "customPars": [
            {"name": "Title", "type": "str", "label": "Größe", "page": "Übersicht"},
            {"name": "Mode", "type": "menu", "label": "Mode", "page": "Übersicht",
             "menuNames": ["a", "b"], "menuLabels": ["Größe eins", "zwei"]}],
         "parameters": {"Title": "10 °C"}},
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
def test_custom_parameters_are_written_the_same_way(built):
    assert built("panel.cparm") == SAVED["own_letters.cparm"]
    assert f'\nTitle 64 {M}"10 °C"\n' in built("panel.parm")
