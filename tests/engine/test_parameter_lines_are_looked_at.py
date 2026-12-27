"""Ticket 247: the build looks once more at the parameter lines it has written.

The other checks at the end of a build ask whether every part of the design is in the file.
None asked whether a line's name is a parameter: ``fontcolor`` on a Text TOP is the row of
fontcolorr, fontcolorg and fontcolorb, ``expr`` on an Expression CHOP the number of its
expressions, ``bloomstrength`` on a Bloom TOP a name the builder made. The answer was SUCCESS
and named nothing. The same for a value no switch and no number can hold, and for a path
that ends in a backslash, after which TouchDesigner reads on into the next files.

What TouchDesigner makes of each was read in 2025.33550 on 24 December 2026.

What is said of a line is tried on files written here, beside a design that is not built:
those tests stay true when a step of the writer learns to write the line right, or to say it
first. Of a whole build one thing is asked: no such line without a word.

KB-free but for the tests marked ``requires_kb``. These use the real KB: a made-up one would
hide what the real one lacks.
"""
import copy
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

from core import (design_parts, kb_operators, loaded_component, menu_values, param_names,  # noqa: E402
                  parm_lines)
from core.parm_lines import (COUNTER, NUMBER, QUOTE, ROW, SLASH, SLASH_INSIDE,  # noqa: E402
                             SWITCH, UNKNOWN, Line, judge, read)
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge, _parm_line  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")
BOTH = pytest.mark.parametrize("kind", ["toe", "tox"])


# --------------------------------------------------------------------------------------
# Reading a .parm file
# --------------------------------------------------------------------------------------

def _file(*lines) -> str:
    return "\n".join(["?", *lines, "?"]) + "\n"


VALUES = ["", "1", "-0.5", "on", "plain", "two words", "line one\nline two", '12"x8"',
          'say "hi" twice', "'single'", "C:\\Videos\\clip.mov", "C:\\My Videos\\clip.mov",
          "C:\\My Videos\\a \"b\"\\c.mov", "x\ty", "ends with a quote\"", "\n", "a\n\nb",
          "\u00b0 \u65e5\u672c", "?", "? 0 1", "n 0 1\nm 0 2"]
EXPRESSIONS = ["me.time.seconds", "op('lfo1')['chan1']", 'op("lfo1")["chan1"]', '"a" + "b"',
               "'abc'.upper()", "[3, 2, 7][me.chanIndex]", "op('a')\nif 1 else 0"]


def test_what_the_builder_writes_is_read_back():
    lines = [(f"p{i}", 0, v, None) for i, v in enumerate(VALUES)]
    lines += [(f"e{i}", 49, 0, e) for i, e in enumerate(EXPRESSIONS)]
    got = read(_file(*(_parm_line(*line) for line in lines)))
    assert got == [Line(n, m, str(v), e) for n, m, v, e in lines]


def test_any_mix_of_values_is_read_back():
    """300 files of values put together at random (one seed) from the characters that count:
    blank, line end, both quotes, backslash. Left out is what ``_parm_line`` does not write in
    TouchDesigner's form: a backslash before another one, before a quote or at the end, and a
    quote mark in front."""
    some = random.Random(247)
    for _ in range(300):
        lines = []
        for i in range(some.randint(1, 6)):
            value = "".join(some.choice("ab1? \n\"'\\") for _ in range(some.randint(0, 12)))
            if not value.endswith("\\") and not value.startswith('"') and \
                    '\\"' not in value and "\\\\" not in value:
                lines.append((f"p{i}", 0, value, None))
        text = _file(*(_parm_line(*line) for line in lines))
        assert read(text) == [Line(*line) for line in lines], repr(text)


def test_touchdesigners_own_form_is_read():
    """The lines of a component TouchDesigner 2025.33550 saved itself. It puts a mark (EF BB
    BF) before each text with a letter outside ASCII, outside the quotes, and a backslash
    before each quote and each backslash of a text."""
    own = [
        ("text 0 \ufeffGr\u00f6\u00dfe", "Gr\u00f6\u00dfe"),
        ("text 0 \ufeff\"10 \u00b0C, Gr\u00f6\u00dfe, \u65e5\u672c\"", "10 \u00b0C, Gr\u00f6\u00dfe, \u65e5\u672c"),
        (r'text 0 "C:\\My Videos\\"', "C:\\My Videos\\"),
        (r'text 0 "say \"hi\" to me"', 'say "hi" to me'),
        (r'text 0 "\"Hello World\""', '"Hello World"'),
        (r'extension1 0 op(\"./PickExt\").module.PickExt(me)', 'op("./PickExt").module.PickExt(me)'),
        ('text 0 \ufeff"10 \u00b0C\nzwei"', "10 \u00b0C\nzwei"),
        ("resmult 0 off", "off"),
        ('Title 67108928 \ufeff"10 \u00b0C"', "10 \u00b0C"),
        ('text 17 derivative \ufeff"\'10 \u00b0C \' + me.name"', "'10 \u00b0C ' + me.name"),
        ("file 16 \ufeff\"assets/Gr\u00f6\u00dfe 1.mov\" app.samplesFolder+'/Map/Banana.tif'",
         "app.samplesFolder+'/Map/Banana.tif'")]
    got = read(_file(*(line for line, _text in own)))
    assert [line.expression or line.value for line in got] == [text for _line, text in own]
    assert all(line.ends for line in got)


def _without_an_end(name, mode, text) -> str:
    """The line as the builder writes such a text on 24 December 2026: a backslash before a
    quote mark and none before a backslash, and one that begins with a quote mark taken for
    one in quotes. Written here, so that the tests hold when the writer has learned better
    (ticket 260)."""
    if text[0] != '"':
        text = '"' + text.replace('"', '\\"') + '"'
    return f"{name} {mode} {text}" if mode == 0 else f'{name} {mode} "" {text}'


@pytest.mark.parametrize("value, why", [
    ("C:\\My Videos\\", SLASH), ("two\nlines of \"text\"\\", SLASH), ("\\ \\", SLASH),
    ('Open "C:\\media\\" first', SLASH_INSIDE), ('In "C:\\media\\"\nare the clips', SLASH_INSIDE),
    ('"Doors', QUOTE), ('"clip"+str(7)', QUOTE)])
@pytest.mark.parametrize("mode", [0, 49])
@pytest.mark.parametrize("behind", [["b 0 two", 'c 49 0 "me.x + 1"'], ['b 0 " two"', 'c 0 ""'],
                                    ['b 0 "\ntwo"', "c 0 1"]])
def test_a_value_that_does_not_end(value, why, mode, behind):
    """To TouchDesigner the text ends somewhere else than where the builder ended it. The
    lines after it are read, also when their quotes would fit."""
    first, broken, *after = read(_file("a 0 1", _without_an_end("text", mode, value), *behind))
    assert first == Line("a", 0, "1")
    assert (broken.name, broken.mode, broken.ends) == ("text", mode, False)
    assert parm_lines._why_it_does_not_end(broken.value) == why
    assert after == read(_file(*behind)) and len(after) == 2


def test_a_name_that_is_none_hides_no_other_line():
    """The builder writes what the design gives, an empty name too."""
    assert read(_file("a 0 1", " 0 5", "b 0 2")) == [Line("a", 0, "1"), Line("b", 0, "2")]


def test_a_line_of_a_broken_text_is_no_parameter():
    """"Hall 2 opens" has the form of one: a name, a number and a value."""
    value = "Program\nHall 2 opens\nC:\\My Videos\\"
    broken, size = read(_file(_without_an_end("text", 0, value), "size 0 20"),
                        known={"text", "size"}.__contains__)
    assert broken == Line("text", 0, f'"{value}"', None, False) and size == Line("size", 0, "20")


def test_a_path_without_a_blank_may_end_in_a_backslash():
    """It stands without quotes, and ends where the line ends."""
    assert read(_file("folder 0 C:\\Videos\\", "a 0 1")) == [
        Line("folder", 0, "C:\\Videos\\"), Line("a", 0, "1")]


# --------------------------------------------------------------------------------------
# Judging one line, on an operator made up for it
# --------------------------------------------------------------------------------------

def _p(code, kind, **more):
    return {"code": code, "type": kind, **more}


def _row(code, *names):
    return {"code": code, "tuple_group": True, "tuple_components": list(names)}


def _made_up(*parameters):
    return parm_lines.Operator([(p["code"], p) for p in parameters], "TOP:madeup")


MADE_UP = _made_up(
    _p("gain", "float"), _p("count", "int"), _p("cycle", "toggle"),
    _p("title", "string"), _p("mode", "menu"),
    _row("tint", "tintr", "tintg", "tintb"),
    _p("tintr", "float"), _p("tintg", "float"), _p("tintb", "float"),
    _p("vec", "int"), _p("vec0name", "string"), _row("vec0value", "vec0valuex", "vec0valuey"),
    _p("vec0valuex", "float"), _p("vec0valuey", "float"),
    _p("speed", "float", former_names=["rate"]),
    _row("amp", "amp0"), _p("amp0", "float"),
    _p("pre", "int"), _row("pre0snap", "pre0snap0"), _p("pre0snap0", "toggle"),
    _p("value0", "toggle"), _p("input0op", "op"), _p("input1op", "op"))


@pytest.mark.parametrize("line, expected", [
    # the name
    (Line("tint", 0, "1"), ROW), (Line("tint", 49, "0", "me.x"), ROW),
    (Line("tintr", 0, "1"), None), (Line("vec0value", 0, "2"), ROW),
    (Line("vec7value", 0, "2"), ROW), (Line("vec7valuex", 0, "2"), None),
    (Line("vec12name", 0, "uTime"), None), (Line("vec7valuez", 0, "2"), UNKNOWN),
    (Line("nosuch", 0, "1"), UNKNOWN), (Line("gain1", 0, "1"), UNKNOWN),
    (Line("rate", 0, "1"), None),               # a former name: TouchDesigner still reads it
    # a number in a name alone makes no further block: the sequence has to be there
    (Line("value1", 0, "on"), UNKNOWN), (Line("input2op", 0, "a"), UNKNOWN),
    # a row of one parameter is another name of it, and is judged as it is
    (Line("amp", 0, "2"), None), (Line("amp", 49, "0", "me.x"), None),
    (Line("amp", 0, "loud"), NUMBER), (Line("pre3snap", 0, "on"), None),
    (Line("pre3snap", 0, "0.3"), SWITCH),
    # the number of blocks of a sequence: TouchDesigner makes no block from it
    *[(Line("vec", 0, v), COUNTER) for v in ("geo1/box1", "2.5", "1e999", "", "4")],
    *[(Line("vec", 49, "0", e), COUNTER) for e in ("me.inputVal*2", "op('table1').numRows")],
    *[(Line("vec", 0, v), None) for v in ("1", "0")],       # the block a new operator has
    # a switch
    *[(Line("cycle", 0, v), None) for v in ("on", "off", "0", "1", "true", "False", "1.0")],
    *[(Line("cycle", 0, v), SWITCH) for v in ("0.3", "2", "loud", "", "-1")],
    (Line("cycle", 49, "0", "me.x > 1"), None),
    # what stands beside an expression is not used
    (Line("cycle", 49, "2", "me.x > 1"), None), (Line("gain", 49, "loud", "me.x"), None),
    # a number
    *[(Line("gain", 0, v), None) for v in ("0", "-1.5", ".5", "2.", "1e-3", "+4", "1E5")],
    *[(Line("gain", 0, v), NUMBER) for v in ("loud", "on", "", "1,5", "50%", "0x10", "1 2", "nan")],
    (Line("gain", 0, "1" * 9000 + "x"), NUMBER), (Line("gain", 0, "\x1f1"), None),
    (Line("count", 0, "many"), NUMBER), (Line("gain", 49, "0", "loud"), None),
    # any text goes with the others
    (Line("title", 0, "loud"), None), (Line("mode", 0, "loud"), None),
])
def test_one_line_is_judged(line, expected):
    assert judge(MADE_UP, line) == expected


@pytest.mark.parametrize("number, last, expected", [
    ("3", 2, None), ("3", 1, COUNTER), ("2", 5, None), ("2.5", 5, COUNTER)])
def test_a_number_of_blocks_that_are_there(number, last, expected):
    """A block is there when one of its parameters has a line."""
    line = Line("vec", 0, number)
    assert judge(MADE_UP, line, [line, Line(f"vec{last}name", 0, "uTime")]) == expected


@pytest.mark.parametrize("name, names", [
    ("tint", ("tintr", "tintg", "tintb")), ("vec0value", ("vec0valuex", "vec0valuey")),
    ("vec12value", ("vec12valuex", "vec12valuey")), ("tintr", ()), ("nosuch", ())])
def test_a_row_names_its_parameters_in_the_same_block(name, names):
    assert MADE_UP.row(name) == names


# --------------------------------------------------------------------------------------
# What is said of a line
# --------------------------------------------------------------------------------------

def _op(kind, parameters=None, name="op1", **more):
    return {"name": name, "type": kind, "parameters": parameters or {}, **more}


def _look(tmp_path, design, lines, names=None, **more):
    """What is said of ``lines``, {operator: its line or its lines}, for a ``design`` or a
    list of its operators. ``names``, {as the design gives it: as the builder writes it},
    stands in for the KB's own names."""
    design = {"operators": design} if isinstance(design, list) else design
    parts = design_parts.settle(copy.deepcopy(design), as_tox=True, root="p")
    for path, written in lines.items():
        file = tmp_path / "p" / f"{path}.parm"
        file.parent.mkdir(parents=True, exist_ok=True)
        written = [written] if isinstance(written, str) else written
        file.write_bytes(_file(*written).encode("utf-8"))
    return parm_lines.findings(
        parts, tmp_path, resolve=lambda _type, _family, name: (names or {}).get(name, name),
        **more)


# {what is wrong: (the operator, its line, what the sentence says)}
SAID = {
    "a row": (
        _op("TOP:text"), "fontcolor 0 1",
        ("(TOP:text): 'fontcolor' stands for fontcolorr, fontcolorg and fontcolorb together "
         "and is no parameter", "Give each of them its own value.")),
    "a row of a further block": (
        _op("TOP:glsl"), "vec2value 0 2",
        ("(TOP:glsl): 'vec2value' stands for vec2valuex, vec2valuey, vec2valuez and "
         "vec2valuew together",)),
    "an expression on the number of blocks": (
        _op("CHOP:express"), "expr 49 0 me.inputVal*2",
        ("(CHOP:express): 'expr' is the number of blocks of a sequence, and TouchDesigner "
         "makes no block from it when it loads a file: 'me.inputVal*2' adds none (read on an "
         "Expression CHOP and an Object Merge SOP).", "block 0 has expr0expr.")),
    "a text on the number of blocks": (
        _op("SOP:objectmerge"), "merge 0 geo1/box1",
        ("(SOP:objectmerge): 'merge' is the number of blocks of a sequence, and TouchDesigner "
         "makes no block from it when it loads a file: 'geo1/box1' adds none (read on an "
         "Expression CHOP and an Object Merge SOP).", "block 0 has merge0sop.")),
    "a name the build sets itself": (
        _op("POP:glsladv"), "outputattrs 0 P",
        ("(POP:glsladv): the build wrote 'outputattrs', a parameter the knowledge base does "
         "not list for this operator: TouchDesigner may not use the value. It lists "
         "ptoutputattrs, primoutputattrs, vertoutputattrs and initoutputattrs.",)),
    "a number on a switch": (
        _op("CHOP:trigger"), "threshold 0 0.3",
        ("(CHOP:trigger): 'threshold' is a switch, and '0.3' is neither on nor off: "
         "TouchDesigner switches it off. Write true or false.",)),
    "a word for a number": (
        _op("CHOP:math"), "gain 0 loud",
        ("(CHOP:math): 'gain' is a number, and 'loud' is none: TouchDesigner reads 0.",)),
    "true for a number, which the builder writes as on": (
        _op("CHOP:math", {"gain": True}), "gain 0 on",
        ("(CHOP:math): 'gain' is a number, and 'true' is none: TouchDesigner reads 0.",)),
    # a value that does not end is shown as the design gives it
    "a backslash at the end": (
        _op("DAT:folder", {"rootfolder": "C:\\My Videos\\"}), 'rootfolder 0 "C:\\My Videos\\"',
        ("(DAT:folder): the value of 'rootfolder' ends in a backslash: 'C:\\My Videos\\'.",
         "Write forward slashes, or leave the last one out.")),
    "a long path with a backslash at the end": (
        _op("DAT:folder", {"rootfolder": "C:\\My Videos\\" + "takes\\" * 20}),
        'rootfolder 0 "C:\\My Videos\\' + "takes\\" * 20 + '"',
        ("'rootfolder' ends in a backslash: 'C:\\My Videos\\takes", "...", "takes\\'. ")),
    "a backslash before a quote mark": (
        _op("TOP:text", {"text": 'In "C:\\media\\"\nare the clips'}),
        'text 0 "In \\"C:\\media\\\\"\nare the clips"',
        ("(TOP:text): the value of 'text' has a backslash before a quote mark: 'In \"C:\\media\\\" "
         "are the clips'. TouchDesigner ends the text there",)),
    "an expression that begins with a quote mark": (
        _op("TOP:text", {"text": {"expr": '"clip"+str(7)'}}), 'text 49 0 "clip"+str(7)',
        ("(TOP:text): the value of 'text' begins with a quote mark: '\"clip\"+str(7)'.",
         "Write single quotes.")),
    "a quote mark that nothing closes": (
        _op("TOP:text"), 'text 0 "Hello',
        ("(TOP:text): the value of 'text' begins with a quote mark: '\"Hello'.",)),
}


@pytest.mark.requires_kb
@pytest.mark.parametrize("what", list(SAID))
def test_what_is_said_of_a_line(tmp_path, what):
    """At the top level and one level down, in one sentence."""
    op, line, words = SAID[what]
    operators = [op, {"name": "box", "type": "COMP:base", "operators": [op]}]
    [said] = _look(tmp_path, operators, {"op1": line, "box/op1": line})
    assert said.startswith("'op1' and 'box/op1' (")
    for word in words:
        assert word in said, said


@pytest.mark.requires_kb
@pytest.mark.parametrize("line, does", [
    # each as TouchDesigner 2025.33550 read it from a file
    ("dither 0 2", "TouchDesigner switches it on."),
    *[(f"mono 0 {v}", "TouchDesigner switches it off.") for v in ("-1", "0.2", "0.5", "0.9", '""')],
    *[(f"mono 0 {v}", "TouchDesigner leaves it as on a new operator.") for v in ("yes", "no", "nosuch")],
    ('mono 0 "[1, 2]"', "is neither on nor off. Write true or false."),     # nobody has read it
    ('period 0 "60 frames"', "TouchDesigner reads 60."),
    *[(f"period 0 {v}", "TouchDesigner reads 0.")
      for v in ("loud", "on", "true", "1,5", "50%", "0x10", '"about 3"', '""')],
])
def test_what_touchdesigner_does_with_a_wrong_value(tmp_path, line, does):
    [said] = _look(tmp_path, [_op("TOP:noise")], {"op1": line})
    assert does in said, said


@pytest.mark.requires_kb
def test_the_sentence_and_the_loaded_component_have_one_rule_for_off(tmp_path, monkeypatch):
    """Which text switches off is asked of core/loaded_component.py, not written down twice."""
    monkeypatch.setattr(loaded_component, "reads_as_off", lambda text: text == "2")
    for text, does in (("2", "off"), ("0.5", "on")):
        [said] = _look(tmp_path, [_op("TOP:noise")], {"op1": f"mono 0 {text}"})
        assert f"TouchDesigner switches it {does}." in said, said


@pytest.mark.requires_kb
def test_a_name_the_builder_made_is_said_with_the_designs_own(tmp_path):
    [said] = _look(tmp_path, [_op("SOP:sphere", {"radius": 0.5})], {"op1": "rad 0 0.5"},
                   {"radius": "rad"})
    assert "(SOP:sphere): 'radius' (written as 'rad') stands for radx, rady and radz" in said
    [said] = _look(tmp_path, [_op("TOP:circle", {"radius": 0.5})], {"op1": "radius1 0 0.5"},
                   {"radius": "radius1"})
    assert "(TOP:circle): the build wrote 'radius' as 'radius1', a parameter the" in said
    assert "It lists radiusx and radiusy." in said


@pytest.mark.requires_kb
def test_one_value_written_to_several_parameters_is_said_once(tmp_path):
    """The build gives it to each of them (ticket 248); ``{"raw": X}`` stays unchecked there."""
    lines = {"op1": [f"rad{axis} 0 loud" for axis in "xyz"]}
    [said] = _look(tmp_path, [_op("SOP:sphere", {"rad": "loud"})], lines)
    assert "'rad' (written as 'radx', 'rady' and 'radz') is a number, and 'loud' is none" in said
    assert _look(tmp_path, [_op("SOP:sphere", {"rad": {"raw": "loud"}})], lines) == []


def _split(monkeypatch, given, values, *names):
    """The writer splits the list ``given`` of the design into ``names``, as it did on 24
    December 2026; the lines it writes for them."""
    entry = menu_values.Entry(menu_values.VECTOR, given, "", values, None, names)
    monkeypatch.setattr(menu_values, "entries", lambda *_a, **_k: [entry])
    return {"op1": [f"{name} 0 {value}" for name, value in zip(names, values)]}


# (the operator, the list and its values, the names written, those named, the ones to use)
LISTS = {
    "none of its names": (
        "SOP:rectangle", "center", [1, 2, 3], ("centerx", "centery", "centerz"),
        "'centerx', 'centery' and 'centerz', parameters", "It lists tx, ty and tz."),
    "a colour that is black": (                         # a Text TOP writes in white
        "TOP:text", "color", [0, 0, 0], ("colorr", "colorg", "colorb"),
        "'colorr', 'colorg' and 'colorb', parameters",
        "It lists fontcolorr, fontcolorg, fontcolorb, bgcolorr, bgcolorg and bgcolorb."),
    "nothing like it": (
        "TOP:level", "color", [1, 0, 0], ("colorr", "colorg", "colorb"),
        "'colorr', 'colorg' and 'colorb', parameters", "get_operator_info names its parameters."),
    "the number of blocks of a sequence": (
        "CHOP:constant", "const", [1, 2], ("const1", "const2"),
        "'const1' and 'const2', parameters", "It lists const0name and const0value."),
    "one name TouchDesigner reads": (
        "TOP:transform", "rotate", [0, 0, 45], ("rx", "ry", "rz"),
        "'rx' and 'ry', parameters", "It lists rotate."),
}


@pytest.mark.requires_kb
@pytest.mark.parametrize("what", list(LISTS))
def test_a_list_written_under_names_nobody_knows(tmp_path, monkeypatch, what):
    kind, given, values, names, named, use = LISTS[what]
    lines = _split(monkeypatch, given, values, *names)
    [said] = _look(tmp_path, [_op(kind, {given: values})], lines)
    assert said.endswith(f"the build wrote '{given}' as {named} the knowledge base does not list "
                         f"for this operator: TouchDesigner may not use the value. {use}")


@pytest.mark.requires_kb
@pytest.mark.parametrize("kind, parameters, lines, begins", [
    # a list whose names are one name with a number behind it (``menu_values.INDEXED``)
    ("CHOP:math", {"fromrange": [0, "loud"]}, ["fromrange1 0 0", "fromrange2 0 loud"],
     "'op1' (CHOP:math): 'fromrange' (written as 'fromrange2') is a number, and 'loud' is none"),
    # beside a value the build leaves out, because it is one for several (ticket 248)
    ("COMP:geo", {"t": 0.5, "scale": "loud"}, "scale 0 loud",
     "'op1' (COMP:geo): 'scale' is a number, and 'loud' is none")])
def test_a_line_is_led_back_to_what_the_design_gives(tmp_path, kind, parameters, lines, begins):
    [said] = _look(tmp_path, [_op(kind, parameters)], {"op1": lines})
    assert said.startswith(begins)


HAS = _made_up(
    {**_row("c", "cr", "cg", "cb"), "display_name": "Light Color"},
    {**_row("bgcolor", "bgcolorr", "bgcolorg", "bgcolorb"), "display_name": "Background Color"},
    {**_row("t", "tx", "ty"), "display_name": "Center"},
    {**_row("resize", "resizel", "resizer"), "display_name": "Resize"},
    *[_p(name, "float") for name in ("cr", "cg", "cb", "bgcolorr", "bgcolorg", "bgcolorb",
                                     "tx", "ty", "resizel", "resizer")],
    _p("colormap", "op", display_name="Color Map"), _p("rate", "float", display_name="Rate"),
    _p("colormap", "op", display_name="Color Map"),     # KB 0.2.2 lists 17 parameters twice
    _p("bloomthreshold", "float", display_name="Threshold of the Bloom"),
    _p("ptoutputattrs", "string", display_name="Point Attributes"),
    _p("numchan", "int", display_name="Channels"),
    _p("shift", "float", display_name="Period"), _p("period", "float", display_name="Length"))


@pytest.mark.parametrize("name, several, names", [
    ("T", True, ("tx", "ty")), ("rate", False, ("rate",)), ("rate", True, ("rate",)),
    ("period", False, ("period",)),                                         # not the label
    # its label, for one value and for a list
    ("center", True, ("tx", "ty")), ("center", False, ("tx", "ty")),
    ("lightcolor", True, ("cr", "cg", "cb")), ("Color Map", False, ("colormap",)),
    # a word of the label: for a list the rows, for one value the others
    ("color", True, ("cr", "cg", "cb", "bgcolorr", "bgcolorg", "bgcolorb")),
    ("color", False, ("colormap",)), ("threshold", False, ("bloomthreshold",)),
    ("outputattrs", False, ("ptoutputattrs",)), ("numchans", False, ("numchan",)),
    # like it by its letters alone
    ("rotate", False, ()), ("size", True, ()), ("s", True, ()), ("nosuch", False, ())])
def test_the_names_to_use_instead(name, several, names):
    assert HAS.like(name, several) == names


def test_another_kb_is_read_afresh(monkeypatch):
    """One built anew, or a test's own, lists other parameters for the same operator."""
    for code in ("gain", "loudness"):
        listed = [(code, _p(code, "float"))]
        monkeypatch.setattr(param_names, "records_of", lambda _token, _listed=listed: _listed)
        assert parm_lines.operator("CHOP:madeup").types == {code: "float"}


@pytest.mark.requires_kb
def test_one_fault_on_many_operators_is_one_sentence(tmp_path):
    lights = [f"light{i}" for i in range(1, 8)]
    [said] = _look(tmp_path, [_op("COMP:light", name=name) for name in lights],
                   dict.fromkeys(lights, "c 0 1"))
    assert said.startswith("'light1', 'light2', 'light3', 'light4', 'light5' and 2 more "
                           "(COMP:light): 'c' ")
    assert "cr, cg and cb" in said


@pytest.mark.requires_kb
def test_the_sentences_have_an_end(tmp_path):
    """The first ones in full, then how many are left, and which."""
    def said(count):
        names = [f"math{i}" for i in range(count)]
        return _look(tmp_path, [_op("CHOP:math", name=name) for name in names],
                     {name: f"gain 0 {name}" for name in names})
    most = parm_lines.MOST
    assert ["is a number" in one for one in said(most + 1)] == [True] * (most + 1)
    *first, last = said(most + 3)
    assert len(first) == most and first == said(most)
    assert last == ("3 more parameters have a line like these: "
                    f"math{most}.gain, math{most + 1}.gain and math{most + 2}.gain.")


@pytest.mark.requires_kb
def test_a_value_that_does_not_end_is_said_first(tmp_path):
    """It takes other parameters and operators with it, so it is never one of those counted."""
    names = [f"math{i}" for i in range(parm_lines.MOST + 5)]
    lines = {name: f"gain 0 {name}" for name in names}
    said = _look(tmp_path, [*(_op("CHOP:math", name=name) for name in names), _op("DAT:folder")],
                 {**lines, "op1": 'rootfolder 0 "C:\\My Videos\\"'})
    assert said[0].startswith("'op1' (DAT:folder): the value of 'rootfolder' ends in a backslash")


@pytest.mark.requires_kb
@pytest.mark.parametrize("whose, name", [
    ("the KB lists it", "opshortcut"), ("the component declares it", "Takes"),
    ("it stands so in the design", "nosuchname"), ("the builder made it of a list", "offsetx")])
def test_the_line_behind_such_a_value_is_known_by_its_name(tmp_path, monkeypatch, whose, name):
    """Nothing else says where the text before it was meant to end. This one has no end
    either, so it has to be said as well."""
    if name == "offsetx":
        _split(monkeypatch, "offset", ["C:\\My Takes\\", 0], "offsetx", "offsety")
    op = _op("COMP:base", {"nosuchname": "C:\\My Takes\\", "offset": ["C:\\My Takes\\", 0]},
             customPars=[{"name": "Takes", "style": "Folder"}])
    first, second = _look(tmp_path, [op], {"op1": ['parentshortcut 0 "C:\\My Videos\\"',
                                                   f'{name} 0 "C:\\My Takes\\"']})
    assert "'parentshortcut' ends in a backslash" in first
    assert f"'{name}'" in second and "ends in a backslash" in second


# --------------------------------------------------------------------------------------
# What it does not say
# --------------------------------------------------------------------------------------

@pytest.mark.requires_kb
def test_a_list_the_builder_cannot_split_is_not_said_again(tmp_path):
    ops, line = [_op("TOP:noise", {"period": [1, 2]})], {"op1": 'period 0 "[1, 2]"'}
    of_the_list = "'op1': 'period' was given a list, which the builder cannot split."
    assert _look(tmp_path, ops, line, said_already=[of_the_list]) == []
    assert len(_look(tmp_path, ops, line)) == 1
    of_another = of_the_list.replace("op1", "op2")
    assert len(_look(tmp_path, ops, line, said_already=[of_another])) == 1


@pytest.mark.requires_kb
def test_a_value_left_over_in_a_list_is_not_said_again(tmp_path):
    """Both tools name it (ticket 242). That sentence hides no other value of the list."""
    for values, more in (([1, 2, 3], 0), ([1, "loud", 3], 1)):
        b, _top = _build(tmp_path, {"operators": [_op("TOP:transform", {"t": values})]})
        [left_over] = [w for w in b.build_warnings if "Left over" in w]
        assert "'t' has 2 fields, tx, ty" in left_over and "Left over: 3." in left_over
        others = [w for w in b.build_warnings if w != left_over]
        assert len(others) == more and all("'ty'" in w and "loud" in w for w in others), others


@pytest.mark.requires_kb
def test_a_value_another_warning_shows_is_not_said_again(tmp_path):
    """One that names the parameter and the value, as the writer has it (ticket 259)."""
    word = "'op1': parameter '{}' takes a number, and \"loud\" is none. Write a number."
    for given, name, line in ((_op("CHOP:math", {"gain": "loud"}), "gain", "gain 0 loud"),
                              (_op("COMP:geo", {"t": [0, "loud", 0]}), "ty", "ty 0 loud")):
        assert _look(tmp_path, [given], {"op1": line}, said_already=[word.format(name)]) == []
        for other in (word.format("preoff"), word.format(name).replace("loud", "quiet"),
                      word.format(name).replace("op1", "op2")):
            assert len(_look(tmp_path, [given], {"op1": line}, said_already=[other])) == 1
    # by the name the design gives it
    assert _look(tmp_path, [_op("CHOP:math", {"Gain": "loud"})], {"op1": "gain 0 loud"},
                 names={"Gain": "gain"}, said_already=[word.format("Gain")]) == []


@pytest.mark.requires_kb
def test_a_line_another_warning_calls_no_parameter_is_not_said_again(tmp_path):
    """A DAT's "file" that nothing reads, as ticket 237 says it."""
    word = "'op1' (DAT:script) has no parameter \"{}\", so it has no effect here."
    given, line = _op("DAT:script", file="look.py"), {"op1": "file 0 look.py"}
    assert _look(tmp_path, [given], line, said_already=[word.format("file")]) == []
    for other in (word.format("sync"), word.format("file").replace("op1", "op2")):
        assert len(_look(tmp_path, [given], line, said_already=[other])) == 1


@pytest.mark.requires_kb
def test_a_warning_about_a_list_hides_no_other_loss(tmp_path):
    """The list is split and given together with one of its parts. The sentence on that says
    nothing of the value that is no number."""
    twice = """'op1': parameter "tx" is given more than once, in "t": [1, "loud", 3] and "tx"."""
    [said] = _look(tmp_path, [_op("COMP:geo", {"t": [1, "loud", 3], "tx": 5})],
                   {"op1": ["ty 0 loud", "tz 0 3", "tx 0 5"]}, said_already=[twice])
    assert "'t' (written as 'ty') is a number, and 'loud' is none" in said


@pytest.mark.requires_kb
def test_a_value_written_unchecked_is_not_judged(tmp_path):
    """The owner's ruling S4: {"raw": X} goes past every check of names and values. One that
    does not end takes the next lines with it, and is said."""
    ops = [_op("CHOP:math", {"gain": {"raw": "loud"}}), _op("TOP:text", {"text": {"raw": "a"}}, "op2")]
    assert _look(tmp_path, ops, {"op1": "gain 0 loud", "op2": "text 0 a"}) == []
    [said] = _look(tmp_path, ops, {"op2": 'text 0 "a \\"'})
    assert "'text' ends in a backslash" in said
    # one value of a list: the others are judged
    [said] = _look(tmp_path, [_op("COMP:geo", {"t": [{"raw": "loud"}, "loud", 0]})],
                   {"op1": ["tx 0 loud", "ty 0 loud", "tz 0 0"]})
    assert "'t' (written as 'ty') is a number" in said


@pytest.mark.requires_kb
def test_a_component_that_brings_its_own_parameters(tmp_path):
    """A palette component, and one loaded from a file: their names are their own. A value
    that does not end is said there too."""
    ops = [{"name": "bloom1", "palette": "bloom"},
           _op("COMP:base", name="loaded", external_tox="comp/x.tox")]
    lines = ["Threshold 0 0.9", "bgcolor 0 1", "opacity 0 loud"]
    assert _look(tmp_path, ops, {"bloom1": lines, "loaded": lines}) == []
    [said] = _look(tmp_path, ops, {"loaded": [*lines, 'Folder 0 "C:\\My Videos\\"', "externaltox 0 x.tox"]})
    assert said.startswith("'loaded' (COMP:base): the value of 'Folder' ends in a backslash: ")


@pytest.mark.requires_kb
def test_an_operator_the_kb_does_not_list(tmp_path):
    assert _look(tmp_path, [_op("CHOP:nosuch")], {"op1": ["gain 0 loud", "expr 0 x"]}) == []


def test_without_a_kb_only_the_end_of_a_value_is_asked(tmp_path, monkeypatch):
    def none():
        raise FileNotFoundError("KB/operators.json")
    monkeypatch.setattr(param_names, "load_kb", none)
    [said] = _look(tmp_path, [_op("CHOP:math"), _op("DAT:folder", name="op2")],
                   {"op1": "gain 0 loud", "op2": 'rootfolder 0 "C:\\My Videos\\"'})
    assert said.startswith("'op2' (DAT:folder): the value of 'rootfolder' ends in a backslash")


def test_a_file_that_is_not_there(tmp_path):
    """The build's own check names a node without files; this one passes over it."""
    assert _look(tmp_path, [_op("CHOP:math")], {}) == []
    assert parm_lines.findings(None, tmp_path) == []


# --------------------------------------------------------------------------------------
# Whole builds
# --------------------------------------------------------------------------------------

def _build(tmp_path, design, kind="tox"):
    """(the builder, the folder its top level is written in)"""
    if kind == "tox":
        b = ToxBuilder(str(tmp_path), verbose=False)
        b.build_tox(copy.deepcopy(design), "p")
        return b, tmp_path / "p.tox.dir" / "p"
    b = ToeBuilderBridge(str(tmp_path), verbose=False)
    b.build_from_design(copy.deepcopy(design), "p")
    return b, tmp_path / "p.toe.dir" / "project1"


@BOTH
def test_both_builders_ask_last(tmp_path, monkeypatch, kind):
    """After the last file, with what the build has said so far."""
    seen = {}

    def findings(parts, folder, *, said_already, resolve):
        seen["files"] = sorted(p.name for p in Path(folder).rglob("n1.*"))
        seen["parts"], seen["said"] = parts, list(said_already)
        return ["the last look"]
    monkeypatch.setattr(bridge._PARM_LINES, "findings", findings)
    b, _top = _build(tmp_path, {"operators": [{"name": "n1", "type": "TOP:null"}]}, kind)
    assert seen["files"] == ["n1.n", "n1.parm"] and seen["parts"] is b._parts
    assert b.build_warnings == [*seen["said"], "the last look"]


@BOTH
def test_a_look_that_fails_stops_no_build(tmp_path, monkeypatch, caplog, kind):
    """It is advice: the file is built all the same, and the log says why there is none."""
    def findings(*_a, **_k):
        raise RuntimeError("a line nobody thought of")
    design = {"operators": [{"name": "n1", "type": "TOP:null"}]}
    monkeypatch.setattr(bridge._PARM_LINES, "findings", findings)
    b, top = _build(tmp_path / "with", design, kind)
    assert (top / "n1.parm").is_file() and "a line nobody thought of" in caplog.text
    monkeypatch.setattr(ToeBuilderBridge, "_say_which_lines_are_lost", lambda self: None)
    assert b.build_warnings == _build(tmp_path / "without", design, kind)[0].build_warnings


# On 24 December 2026 each of these wrote a line TouchDesigner cannot use, and the answer was
# SUCCESS without a word. A step that learns to write the value right leaves nothing to say.
LOST = {
    "a row": _op("TOP:text", {"fontcolor": 1}),
    "a row, given by its label": _op("SOP:sphere", {"radius": 0.5}),
    "a row of a further block": _op("TOP:glsl", {"vec2name": "uTint", "vec2value": 2}),
    "an expression on the number of blocks": _op("CHOP:express", {"expr": "me.inputVal*2"}),
    "a text on the number of blocks": _op("SOP:objectmerge", {"merge": "geo1/box1"}),
    "a name the builder made": _op("TOP:circle", {"radius": 0.5}),
    "a number on a switch": _op("CHOP:trigger", {"threshold": 0.3}),
    "a word for a number": _op("CHOP:math", {"gain": "loud"}),
    "a backslash at the end": _op("DAT:folder", {"rootfolder": "C:\\My Videos\\"}),
    "a backslash before a quote mark": _op("TOP:text", {"text": 'In "C:\\media\\" are clips'}),
    "a quote mark in front": _op("TOP:text", {"text": {"expr": '"clip"+str(7)'}}),
    "a number of blocks that are not there": _op("CHOP:constant", {"const": 3, "const0value": 1}),
    "a list for a row": _op("TOP:text", {"fontcolor": [1, 0, 0]}),
    "a list with an alpha": _op("TOP:constant", {"color": [1, 0, 0, 0.5]}),
    "... and one of its parts again": _op("TOP:constant", {"color": [1, 0, 0, 0.5], "colorr": 0.2}),
    "a list with a value left over": _op("TOP:transform", {"t": [1, 2, 3]}),
    "a list with other names": _op("SOP:sphere", {"center": [1, 2, 3]}),
    "a colour that is black": _op("TOP:text", {"color": [0, 0, 0]}),
    "a turn around three axes": _op("TOP:transform", {"rotate": [0, 0, 45]}),
    "a list for a sequence": _op("CHOP:constant", {"const": [5, 6]}),
}


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("what", list(LOST))
def test_no_such_line_without_a_word(tmp_path, what, kind):
    op = LOST[what]
    inside = {"name": "box", "type": "COMP:base", "operators": [dict(op, name="op2")]}
    b, top = _build(tmp_path, {"operators": [op, inside]}, kind)
    for name, file in (("op1", top / "op1.parm"), ("op2", top / "box" / "op2.parm")):
        for line in read(file.read_bytes().decode("utf-8")):
            if not line.ends or judge(parm_lines.operator(op["type"]), line):
                assert [w for w in b.build_warnings if f"{name}'" in w and "more than once" not in w
                        and any(f"'{given}'" in w for given in op["parameters"])], line


@pytest.mark.requires_kb
def test_the_files_stay_as_they_are(tmp_path, monkeypatch):
    """It reads and says; it writes nothing."""
    design = {"operators": [dict(op, name=f"op{i}") for i, op in enumerate(LOST.values())]}

    def files(folder):
        return {p.relative_to(folder).as_posix(): p.read_bytes()
                for p in sorted(folder.rglob("*")) if p.is_file()}

    _b, with_it = _build(tmp_path / "with", design)
    monkeypatch.setattr(ToeBuilderBridge, "_say_which_lines_are_lost", lambda self: None)
    _b, without = _build(tmp_path / "without", design)
    assert files(with_it) == files(without) != {}


_LOUD = {"name": "box", "parameters": {"opacity": "loud"}}
_INSIDE = _op("TOP:null", name="in1", parent="box")
BOXES = {
    "listed": {"containers": [_LOUD]},
    "listed, with a file": {"containers": [{**_LOUD, "external_tox": "two.tox"}]},
    "listed, from the palette": {"containers": [{**_LOUD, "palette": "bloom"}]},
    "with a file": {"operators": [{**_LOUD, "type": "COMP:container", "external_tox": "two.tox"}]},
    "with a file and an operator": {"operators": [
        {**_LOUD, "type": "COMP:container", "external_tox": "two.tox"}, _INSIDE]},
    "from the palette and with an operator": {"operators": [
        {**_LOUD, "type": "COMP:container", "palette": "bloom"}, _INSIDE]},
}


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("what", list(BOXES))
def test_a_component_is_asked_unless_it_is_loaded(tmp_path, what, kind):
    """One the build writes as an ordinary component is asked, whatever else it names; one
    from the palette is not. One loaded from a file is asked by the type it is written
    with: ``"type": "COMP:container"`` is kept (ticket 281) and has ``opacity``, the Base
    COMP of an entry that gives no type has none. Ticket 97 refuses the last two."""
    try:
        b, top = _build(tmp_path, BOXES[what], kind)
    except ValueError as refused:
        assert what in list(BOXES)[-2:] and "loads its inside from" in str(refused)
        return
    lines = {line.name for line in read((top / "box.parm").read_text(encoding="utf-8"))}
    said = [w for w in b.build_warnings if w.startswith("'box'") and "'opacity'" in w and "a number" in w]
    assert len(said) == (1 if what in ("listed", "with a file") else 0)
    assert "externaltox" in lines or "opacity" in lines


QUIET = {
    "a name nobody knows that stands so in the design": _op("TOP:noise", {"nosuchname": 1}),
    "... in another letter case": _op("TOP:noise", {"NoSuchName": 1}),
    "the parameters a component declares": _op(
        "COMP:base", {"Speed": 5, "Tint": [1, 0, 0]},
        customPars=[{"name": "Speed", "style": "Float"}, {"name": "Tint", "style": "RGB"}]),
    "further blocks of a sequence": _op(
        "CHOP:constant", {"const0name": "a", "const0value": 1, "const5name": "f", "const5value": 2}),
    "the number of blocks that are there": _op(
        "CHOP:constant", {"const": 2, "const0value": 1, "const1value": 2}),
    "uniforms": _op("TOP:glsl", {}, uniforms={"uTime": 1.0, "uTint": [1, 0, 0]},
                    shader="out vec4 c; void main(){c=vec4(1);}"),
    "expressions": _op("CHOP:math", {"gain": {"expr": "me.time.seconds"},
                                     "integer": {"expr": "me.time.frame % 2"}}),
    "numbers as text": _op("CHOP:math", {"gain": "0.5", "preoff": "-2", "postoff": "1e-3"}),
    "true and false": _op("CHOP:trigger", {"threshold": True, "triggerpulse": 0}),
    "on and off": _op("CHOP:lag", {"lagsame": "off", "clamp": "on", "aclamp": "0"}),
    "a row as a list the builder splits": _op("COMP:geo", {"t": [1, 2, 3], "s": [1, 1, 1]}),
    "a list with an alpha as on a new operator": _op("TOP:constant", {"color": [1, 0, 0, 1]}),
    "a list with a value left over, which has a warning": _op("TOP:transform", {"t": [0.1, 0, 0]}),
    "a row of one parameter, which takes the value": _op("POP:noise", {"amp": 2, "exp": {"expr": "me.time.seconds"}}),
    "a former name the KB lists": _op("CHOP:select", {"chop": "../out1"}),
    "a former name it does not list": _op("TOP:transform", {"rotatez": 45}),
    "a parameter whose name is a row's elsewhere": _op("TOP:blur", {"size": 5}),
    "points, one more than the KB lists": _op(
        "POP:line", {"pt0pos": [0, 0, 0], "pt1pos": [1, 0, 0], "pt2pos": [1, 1, 0]}),
    "layers": _op("TOP:layermix", {"lay0top": "movie1", "lay1top": "movie2"}),
    "a name TouchDesigner has and the KB not yet": _op("POP:pointfilein", {"t": [0, 1, 0]}),
    "a page the KB's record of a light lacks": _op(
        "COMP:environment", {"r": [0, 90, 0], "s": [1, 1, 1], "bgcolor": [1, 1, 1]}),
    "a page its record of a component lacks": _op("COMP:constraint", {"t": [0, 1, 0]}),
    "two names it lacks on a third one": _op("COMP:select", {"offset": [10, 20]}),
    "former names a list is split into": _op("POP:rectangle", {"size": [2, 1]}),
    "a menu the KB takes for a number": _op("CHOP:blobtrack", {"searchmode": "consecutive"}),
    "what the build sets, given by its right name": _op("POP:glsladv", {"ptoutputattrs": "P"}),
    "text over two lines": _op("TOP:text", {"text": "Doors\nIt opens at 8"}),
    "a path with blanks": _op("DAT:folder", {"rootfolder": "C:/My Videos/"}),
    "a file nothing reads, which ticket 237 names": _op("DAT:script", file="scripts/look.py"),
}


def _said_of(b):
    """What the last look says of a built design, behind the warnings of the other steps."""
    def look(**more):
        return parm_lines.findings(b._parts, b.project_dir, resolve=bridge.resolve_param_name,
                                   **more)
    alone = look()
    return look(said_already=[w for w in b.build_warnings if w not in alone])


@pytest.mark.requires_kb
@pytest.mark.parametrize("what", list(QUIET))
def test_nothing_is_said_of(tmp_path, what):
    b, top = _build(tmp_path, {"operators": [QUIET[what]]})
    assert parm_lines.operator(QUIET[what]["type"])                 # the KB lists it, and
    assert read((top / "op1.parm").read_text(encoding="utf-8"))     # there was a line to look at
    assert _said_of(b) == []


@pytest.mark.requires_kb
def test_no_line_the_build_sets_itself_is_at_fault(tmp_path):
    """One operator of every type the KB lists, with no parameter in the design. Ticket 280:
    a GLSL Advanced POP gets ``outputattrs``, where its parameter is ``ptoutputattrs``."""
    tokens = sorted({op.build_token for op in kb_operators.entries() if op.build_token})
    assert len(tokens) > 600
    b, _top = _build(tmp_path, {"operators": [
        {"name": f"n{i}", "type": token} for i, token in enumerate(tokens)]})
    said = _said_of(b)
    assert all("(POP:glsladv): the build wrote 'outputattrs'" in w for w in said), said


@pytest.mark.requires_kb
def test_what_touchdesigner_33550_has_and_the_kb_not_yet():
    """The names and types measured on 2025.33550, which wait for the next KB
    (kb_build/corrections_data): no name the builder makes out of a list is one nobody knows,
    and no type is judged that TouchDesigner has changed."""
    corrections = json.loads((_REPO_ROOT / "kb_build" / "corrections_data" / "kb_2025_33550.json")
                             .read_text(encoding="utf-8"))["operators"]
    made = {name for names in menu_values.VECTOR_PARAMS.values() for name in names}
    looked_at = 0
    for record in kb_operators.entries():
        new = corrections.get(record.name, {})
        op = parm_lines.operator(record.build_token or "")
        for added in new.get("add", []) if op else []:
            assert added["code"] not in made or op.knows(added["code"]), (record.name, added)
        for code, field in new.get("update", {}).items() if op else []:
            if "type" in field:
                looked_at += 1
                assert op.types[code] == field["type"], (record.name, code)
    assert looked_at
