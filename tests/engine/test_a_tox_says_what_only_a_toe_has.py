"""Ticket 283: what a design says for a ``.toe`` and loses in a ``.tox`` is said.

A ``.toe`` puts the design into ``/project1``; a ``.tox`` holds one component of the
project's name, loaded wherever the user puts it. Three things of a design are right in the
one and lost in the other, and both tools were silent:

  - ``/project1/ctrl`` in a parameter, an expression or a script finds the design's ``ctrl``
    in a ``.toe`` only. It is a warning (``core/op_paths.right_in_a_toe_only``), with the
    name that finds the operator in both; what the design says is written unchanged.
  - ``"resolution"`` at the top is the size of a ``.toe``'s project. A ``.tox`` has no place
    for it: a warning. A wrong form of it was built 1 wide and 9 high, or ended the build in
    an internal error: both tools refuse it (``core/design.size_problem``).
  - ``files_needed`` named a component file without its place: beside the ``.toe``, or the one
    that loads the ``.tox``.
"""
import asyncio
import copy
import json
import posixpath
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import design as design_reader  # noqa: E402
from core import design_parts, menu_index, op_paths  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")

NOT_A_TOE = pytest.mark.parametrize("toe", [False, None], ids=["tox", "kind not known"])
BOTH = pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])

TAKE_AN_OPERATOR = {"TOP:select": ["top"], "TOP:render": ["geometry", "camera", "lights"],
                    "COMP:geo": ["material"]}


@pytest.fixture(autouse=True)
def stand_in_kb(monkeypatch):
    """A KB that says which parameters take an operator, so no test here needs the real one
    for the warning itself."""
    index = menu_index.MenuIndex({"operators": [
        {"name": token, "family": token.split(":")[0], "build_token": token,
         "parameters": [{"code": code, "type": "op"} for code in codes]}
        for token, codes in TAKE_AN_OPERATOR.items()]})
    monkeypatch.setattr(op_paths, "kb_index", lambda: index)


def _op(name, kind, family, **more):
    return {"name": name, "type": kind, "family": family, **more}


CTRL = _op("ctrl", "constant", "CHOP")
NOISE = _op("noise1", "noise", "TOP")
BOX = _op("box", "base", "COMP", children=[_op("deep", "noise", "TOP"),
                                           _op("src", "null", "TOP")])
PATH = "/project1/ctrl"


def warnings(design, toe=False):
    parts = design_parts.settle(copy.deepcopy(design), toe=toe)
    assert parts.problems == []
    return parts.warnings


def said(operator, where, *pairs):
    return op_paths.right_in_a_toe_only(operator, where, list(pairs))


# --------------------------------------------------------------------------------------
# /project1/... : the sentence
# --------------------------------------------------------------------------------------

def test_the_sentence_names_the_operator_the_path_and_what_finds_it_in_both():
    one = said("level1", 'the expression of "opacity"', (PATH, "op('ctrl')"))
    assert one == (
        "'level1': the expression of \"opacity\" names '/project1/ctrl', which is right in a "
        ".toe only. A .tox holds one component of the project's name, which stands wherever it "
        "is loaded, so there the path finds nothing, or an operator of the project that loads "
        "it. Write op('ctrl'), which finds the design's own in both; keep a path only where "
        "that project's operator is meant.")
    two = said("t", 'the script in "content"', (PATH, "op('ctrl')"),
               ("/project1/noise1", "op('noise1')"))
    assert "names '/project1/ctrl' and '/project1/noise1', which are right in a .toe only" in two
    assert ("Write op('ctrl') for '/project1/ctrl' and op('noise1') for '/project1/noise1', "
            "which find the design's own in both;") in two


def test_the_sentence_is_true_for_a_component_that_is_called_project1_too():
    # project_name "project1": the .tox holds a 'project1', and the path is wrong all the same
    assert "holds no" not in said("level1", '"top"', (PATH, "'ctrl'"))


def test_many_names_of_one_text_are_one_sentence_of_a_bounded_length():
    operators = [_op(f"n{i}", "noise", "TOP") for i in range(400)]
    script = "\n".join(f"op('/project1/n{i}').cook()" for i in range(400))
    design = {"operators": operators + [_op("text1", "text", "DAT", content=script)]}
    one, = warnings(design)
    assert len(one) < 1000 and "'/project1/n0'" in one and "395 more" in one


# --------------------------------------------------------------------------------------
# In a parameter
# --------------------------------------------------------------------------------------

@NOT_A_TOE
def test_a_parameter_that_names_an_operator_of_the_design_by_the_toes_path(toe):
    select = _op("select1", "select", "TOP", parameters={"top": "/project1/noise1"})
    assert warnings({"operators": [NOISE, select]}, toe) == [
        said("select1", '"top"', ("/project1/noise1", "'noise1'"))]


@NOT_A_TOE
def test_the_operator_at_the_path_is_the_one_meant_not_one_beside_of_the_same_name(toe):
    # both a noise1 beside select1 and one in box: the path says which
    box = _op("box", "base", "COMP", children=[NOISE])
    select = _op("select1", "select", "TOP", parameters={"top": "/project1/box/noise1"})
    assert warnings({"operators": [NOISE, box, select]}, toe) == [
        said("select1", '"top"', ("/project1/box/noise1", "'box/noise1'"))]


@NOT_A_TOE
def test_several_names_in_one_parameter(toe):
    render = _op("render1", "render", "TOP", parameters={
        "geometry": "/project1/geo1 /project1/geo2 geo3", "camera": "cam1"})
    operators = [_op(name, "geo", "COMP") for name in ("geo1", "geo2", "geo3")]
    assert warnings({"operators": operators + [render, _op("cam1", "camera", "COMP")]}, toe) == [
        said("render1", '"geometry"', ("/project1/geo1", "'geo1'"), ("/project1/geo2", "'geo2'"))]


@NOT_A_TOE
def test_a_list_of_names_is_judged_name_by_name(toe, monkeypatch):
    # ticket 251: a list is written as the names with a space between, and each is judged
    monkeypatch.setattr(menu_index.MenuIndex, "takes_several", lambda *_: True)
    render = _op("render1", "render", "TOP", parameters={
        "geometry": ["/project1/geo1", "nowhere", "geo2", "/project1/geo2"]})
    operators = [_op(name, "geo", "COMP") for name in ("geo1", "geo2")]
    assert warnings({"operators": operators + [render]}, toe) == [
        said("render1", '"geometry"', ("/project1/geo1", "'geo1'"), ("/project1/geo2", "'geo2'")),
        op_paths.not_found("render1", "geometry", "nowhere")]


@NOT_A_TOE
def test_from_inside_a_component_the_name_goes_up(toe):
    box = _op("box", "base", "COMP", children=[
        _op("select1", "select", "TOP", parameters={"top": "/project1/noise1"})])
    assert warnings({"operators": [NOISE, box]}, toe) == [
        said("box/select1", '"top"', ("/project1/noise1", "'../noise1'"))]


@NOT_A_TOE
def test_a_text_that_is_no_operators_name_is_no_path(toe):
    # an OSC address, a label: a parameter that takes no operator holds any text
    for value in (PATH, {"expr": repr(PATH)}, {"expr": f"{PATH!r} if me.digits else 'x'"}):
        text = _op("text1", "text", "TOP", parameters={"text": value, "fontsizex": 20})
        assert warnings({"operators": [CTRL, text]}, toe) == []


# base a > base c > one more: what an operator in c calls a, and what is above it
def _deep(*inside, **more):
    return _op("a", "base", "COMP", children=[
        _op("b", "null", "TOP"), _op("c", "base", "COMP", children=list(inside))], **more)


@pytest.mark.parametrize("path, text, script", [
    ("a/c/x", "'x'", "op('x')"),
    ("a/c", "'./..'", "parent()"),
    ("a", "'./../..'", "parent(2)"),
    ("a/b", "'../b'", "op('../b')"),
    ("ctrl", "'../../ctrl'", "op('../../ctrl')"),
])
def test_two_components_down(path, text, script):
    # ".." alone is read in two ways (the help page on OPs in Python): never advised
    whole = f"/project1/{path}"
    design = {"operators": [CTRL, _deep(
        _op("x", "null", "TOP"),
        _op("select1", "select", "TOP", parameters={"top": whole}),
        _op("level1", "level", "TOP", parameters={"opacity": {"expr": f"op({whole!r}).par.x"}}),
        _op("text1", "text", "DAT", content=f"op({whole!r}).cook()"))]}
    assert warnings(design) == [
        said("a/c/select1", '"top"', (whole, text)),
        said("a/c/level1", 'the expression of "opacity"', (whole, script)),
        said("a/c/text1", 'the script in "content"', (whole, script))]


def test_no_text_for_a_component_above_ends_in_two_dots_that_have_two_readings():
    at = ("project1", "a", "b", "c", "x")
    assert [op_paths.text_for(at, at[:k]) for k in (4, 3, 2, 1)] == [
        "./..", "./../..", "./../../..", "./../../../.."]
    assert all(op_paths.finds(at, op_paths.text_for(at, at[:k])) == at[:k] for k in range(5))


# --------------------------------------------------------------------------------------
# In an expression, whichever way the design gives it
# --------------------------------------------------------------------------------------
EXPR = "op('/project1/ctrl')['speed'] * 2"
LEVEL = ("level1", "level", "TOP")
EXPRESSIONS = {
    "expr": _op(*LEVEL, parameters={"opacity": {"expr": EXPR}}),
    "expression, under params": _op(*LEVEL, params={"opacity": {"expression": EXPR}}),
    "beside a value": _op(*LEVEL, parameters={"opacity": {"expr": EXPR, "value": 1}}),
    "as td_convert gives it": _op(*LEVEL, parameters={
        "opacity": {"value": EXPR, "mode": "expression"}}),
    "a text the build writes as one": _op(*LEVEL, parameters={"opacity": EXPR}),
    "its own expressions": _op(*LEVEL, expressions={"opacity": EXPR}),
    "double quotes": _op(*LEVEL, parameters={"opacity": {"expr": 'op("/project1/ctrl")[0]'}}),
    "asked of another operator": _op(*LEVEL, parameters={
        "opacity": {"expr": "parent().op('/project1/ctrl')[0]"}}),
}


@NOT_A_TOE
@pytest.mark.parametrize("level", EXPRESSIONS.values(), ids=EXPRESSIONS)
def test_an_expression(toe, level):
    assert warnings({"operators": [CTRL, level]}, toe) == [
        said("level1", 'the expression of "opacity"', (PATH, "op('ctrl')"))]


@NOT_A_TOE
def test_an_expression_listed_apart_from_its_operator(toe):
    design = {"operators": [CTRL, _op(*LEVEL)], "expressions": [
        {"operator": "/project1/level1", "param": "opacity", "expression": EXPR}]}
    assert warnings(design, toe) == [
        said("level1", 'the expression of "opacity"', (PATH, "op('ctrl')"))]


@NOT_A_TOE
def test_one_component_of_a_list(toe):
    transform = _op("transform1", "transform", "TOP", parameters={
        "t": [{"expr": EXPR}, 0]})
    assert warnings({"operators": [CTRL, transform]}, toe) == [
        said("transform1", 'the expression of "t"', (PATH, "op('ctrl')"))]


@NOT_A_TOE
@pytest.mark.parametrize("uniforms", [
    {"uSpeed": {"value": 0, "expr": EXPR}},
    [{"name": "uSpeed", "value": 0, "expr": EXPR}],
    [{"name": "uSpeed", "value": [0, 0], "expr": [EXPR, "0"]}],
    [{"name": "uSpeed", "value": [0, 0], "expr": {"x": EXPR}}],
], ids=["by name", "a list", "one for each component", "one component by its letter"])
def test_a_uniform(toe, uniforms):
    glsl = _op("glsl1", "glsl", "TOP", uniforms=uniforms)
    assert warnings({"operators": [CTRL, glsl]}, toe) == [
        said("glsl1", 'the expression of "uniforms"', (PATH, "op('ctrl')"))]


@NOT_A_TOE
def test_a_point_of_a_list(toe):
    line = _op("line1", "line", "POP", parameters={
        "pt0posx": {"expr": EXPR}, "pt1posx": 1})
    assert warnings({"operators": [CTRL, line]}, toe) == [
        said("line1", 'the expression of "pt0posx"', (PATH, "op('ctrl')"))]


CUSTOM = [{"name": "Speed", "type": "float"}, {"name": "Source", "type": "top"},
          {"name": "Note", "type": "str"}]


@NOT_A_TOE
def test_a_components_own_parameters(toe):
    base = _op("fx", "base", "COMP", customPars=CUSTOM, parameters={
        "Speed": {"expr": EXPR}, "Source": "/project1/noise1", "Note": "/project1/noise1"})
    assert warnings({"operators": [CTRL, NOISE, base]}, toe) == [
        said("fx", 'the expression of "Speed"', (PATH, "op('ctrl')")),
        said("fx", '"Source"', ("/project1/noise1", "'noise1'"))]


@NOT_A_TOE
def test_the_default_a_component_declares_counts_until_the_design_gives_a_value(toe):
    pars = [{"name": "Source", "type": "top", "default": "/project1/noise1"}]
    base = _op("fx", "base", "COMP", customPars=pars)
    assert warnings({"operators": [NOISE, base]}, toe) == [
        said("fx", 'the default of "Source"', ("/project1/noise1", "'noise1'"))]
    base["parameters"] = {"Source": "noise1"}
    assert warnings({"operators": [NOISE, base]}, toe) == []


@NOT_A_TOE
def test_a_text_of_a_components_own_parameter_is_no_expression(toe):
    base = _op("fx", "base", "COMP", customPars=CUSTOM, parameters={"Note": EXPR})
    assert warnings({"operators": [CTRL, base]}, toe) == []


@NOT_A_TOE
def test_what_a_palette_component_is_given_is_not_written(toe):
    bloom = {"name": "bloom1", "palette": "bloom", "parameters": {"Size": {"expr": EXPR}}}
    assert warnings({"operators": [CTRL, bloom]}, toe) == []


@NOT_A_TOE
def test_a_components_extension_is_python_in_a_text(toe):
    base = _op("fx", "base", "COMP", children=[
        _op("MyExt", "text", "DAT", content="class MyExt:\n    pass\n")],
        parameters={"ext0object": "op('/project1/fx/MyExt').module.MyExt(me)"})
    assert warnings({"operators": [base]}, toe) == [
        said("fx", 'the expression of "ext0object"', ("/project1/fx/MyExt", "op('./MyExt')"))]


# --------------------------------------------------------------------------------------
# In a script
# --------------------------------------------------------------------------------------
SCRIPT = "def go():\n    op('/project1/ctrl').par.value0 = 1\n"


@NOT_A_TOE
def test_the_text_of_a_dat(toe):
    text = _op("text1", "text", "DAT", content=SCRIPT)
    assert warnings({"operators": [CTRL, text]}, toe) == [
        said("text1", 'the script in "content"', (PATH, "op('ctrl')"))]


@NOT_A_TOE
def test_the_callbacks_of_an_operator_are_read_where_their_dat_stands(toe):
    box = _op("box", "base", "COMP", children=[
        _op("script1", "script", "CHOP", callbacks=SCRIPT)])
    assert warnings({"operators": [CTRL, box]}, toe) == [
        said("box/script1", 'the script in "callbacks"', (PATH, "op('../ctrl')"))]


@NOT_A_TOE
def test_an_extension_that_names_what_stands_beside_it(toe):
    code = ("class MyExt:\n    def __init__(self, ownerComp):\n"
            "        self.src = op('/project1/box/src')\n        self.me = op('/project1/box')\n")
    box = copy.deepcopy(BOX)
    box["children"].append(_op("MyExt", "text", "DAT", content=code))
    assert warnings({"operators": [box]}, toe) == [
        said("box/MyExt", 'the script in "content"', ("/project1/box/src", "op('src')"),
             ("/project1/box", "parent()"))]


@NOT_A_TOE
@pytest.mark.parametrize("line", [
    "opened = [op(p) for p in ['x']] or op('/project1/ctrl')",
    "op('/project1/ctrl' if me.digits else 'x').cook()",
    "op(['/project1/ctrl', 'x'][me.digits]).cook()",
    "me.parent().op('/project1/ctrl').cook()",
    "run(\"op('/project1/ctrl').par.value0 = 1\", delayFrames=1)",
    "me.run('''op(\"/project1/ctrl\").cook()''', delayFrames=1)",
    "value = f\"{op('/project1/ctrl')[0]:.2f}\"",
], ids=["alone in op", "one of two", "one of a list", "asked of another operator", "run later",
        "run later by me", "in a formatted text"])
def test_the_ways_a_script_writes_a_path(toe, line):
    text = _op("text1", "text", "DAT", content=line)
    assert warnings({"operators": [CTRL, text]}, toe) == [
        said("text1", 'the script in "content"', (PATH, "op('ctrl')"))]


# What replaces the path is what the text is used for: a call keeps its form, a text that is
# kept or compared stays a text.
USED_FOR = {
    "op": ("op('{}').cook()", "op('ctrl')", "parent()"),
    "opex": ("opex('{}').cook()", "opex('ctrl')", "parent()"),
    "ops": ("for o in ops('{}', 'x*'):\n    o.cook()", "ops('ctrl')", "ops(parent().path)"),
    "mod": ("mod('{}').go()", "mod('ctrl')", "mod(parent().path)"),
    "mod of an operator": ("me.mod('{}').go()", "mod('ctrl')", "mod(parent().path)"),
    "a name": ("TARGET = '{}'\nop(TARGET).cook()", "op('ctrl').path", "parent().path"),
    "a list": ("for p in ('{}', 'x'):\n    op(p).cook()", "op('ctrl').path", "parent().path"),
    "a list with a name": ("ALL = ['{}', 'x']\nopened = [op(p) for p in ALL]",
                           "op('ctrl').path", "parent().path"),
    "an object": ("AT = {{'a': '{}'}}\nop(AT['a']).cook()", "op('ctrl').path",
                  "parent().path"),
    "a name of a class": ("class Go:\n    def __init__(self):\n        self.at = '{}'\n"
                          "    def go(self):\n        op(self.at).cook()",
                          "op('ctrl').path", "parent().path"),
    "a name after a name": ("FIRST = '{}'\nat = FIRST\nmod(at).go()", "op('ctrl').path",
                            "parent().path"),
    "a name for a parameter": ("AT = '{}'\nop('x').par.top = AT", "op('ctrl').path",
                               "parent().path"),
    "a name that is compared": ("AT = '{}'\nok = me.path == AT", "op('ctrl').path",
                                "parent().path"),
    "a default": ("def go(at='{}'):\n    op(at).cook()", "op('ctrl').path", "parent().path"),
    "a parameter": ("op('x').par.top = '{}'", "op('ctrl').path", "parent().path"),
    "compared": ("if op('x').path == '{}':\n    pass", "op('ctrl').path", "parent().path"),
    "one of several compared": ("ok = me.path in ('x', '{}')", "op('ctrl').path",
                                "parent().path"),
}


@pytest.mark.parametrize("line, beside, above", USED_FOR.values(), ids=USED_FOR)
def test_the_advice_has_the_form_the_text_is_used_in(line, beside, above):
    text = _op("text1", "text", "DAT", content=line.format(PATH))
    assert warnings({"operators": [CTRL, text]}) == [
        said("text1", 'the script in "content"', (PATH, beside))]
    text = _op("text1", "text", "DAT", content=line.format("/project1/box"))
    assert warnings({"operators": [_op("box", "base", "COMP", children=[text])]}) == [
        said("box/text1", 'the script in "content"', ("/project1/box", above))]


FOLLOWED = {
    "a path to go on from": ("B = '/project1/a/'\nop(B + 'b').cook()", ["a/b"]),
    "in a formatted text": ("B = '/project1/a/'\nop(f'{B}b').cook()", ["a/b"]),
    "without the slash": ("A = '/project1/a'\nop(A + '/b').cook()", ["a/b"]),
    "a loop": ("for p in ['/project1/a/', '/project1/b/']:\n    op(p + 'b').cook()",
               ["a/b", "b/b"]),
    "alone": ("A = '/project1/a'\nop(A).cook()\nop('/project1/b').cook()", ["a", "b"]),
    "compared": ("if op('a').path == '/project1/a':\n    op('b').cook()", ["b"]),
}


@pytest.mark.parametrize("script, cooked", FOLLOWED.values(), ids=FOLLOWED)
def test_a_script_that_follows_the_advice_works_in_both_kinds_of_file(script, cooked):
    inside = [_op("b", "null", "TOP")]
    design = {"operators": [_op(n, "base", "COMP", children=inside) for n in ("a", "b")]
              + [_op("text1", "text", "DAT", content=script)]}
    one, = warnings(design)
    paths = re.findall(r"'(/project1/[^']*)'", one.split(", which ")[0])
    advice = re.search(r"Write (.*?), which find", one)[1]
    advised = [re.sub(r" for '/project1.*", "", part) for part in advice.split(" and ")]
    followed = script
    for path, instead in zip(paths, advised, strict=True):
        # a text that is looked up where it stands: the advice is the whole call
        followed = followed.replace(f"op({path!r})", instead).replace(repr(path), instead)
    assert "/project1" not in followed

    def cooks(source, root):
        log, there = [], {f"{root}/{n}" for n in ("a", "a/b", "b", "b/b")}

        class Op:
            def __init__(self, path):
                self.path = posixpath.normpath(posixpath.join(root, path))
                assert self.path in there, self.path

            def cook(self):
                log.append(self.path[len(root) + 1:])
        exec(source, {"op": Op})
        return log
    assert cooks(script, "/project1") == cooked          # the design's own, in a .toe
    assert cooks(followed, "/project1") == cooked
    assert cooks(followed, "/show/glow") == cooked       # a .tox, loaded somewhere


def test_a_long_chain_of_names_in_any_order_takes_no_time():
    import random
    from core import python_names
    lines = [f"n{i} = n{i + 1}" for i in range(6000)] + [f"n6000 = {PATH!r}"]
    random.Random(1).shuffle(lines)
    walked = []
    real = python_names.ast.walk
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(python_names.ast, "walk", lambda n: walked.append(1) or real(n))
        assert python_names.texts("\n".join(lines) + "\nop(n0)") == [(PATH, "kept")]
    assert len(walked) < 7000        # each value once, whatever the order


def test_one_path_used_in_two_ways_is_named_once_with_both():
    text = _op("text1", "text", "DAT", content=(
        "mod('/project1/ctrl').go()\nop('/project1/ctrl').cook()\nop('/project1/ctrl').cook()"))
    one, = warnings({"operators": [CTRL, text]})
    assert one == said("text1", 'the script in "content"', (PATH, "mod('ctrl') or op('ctrl')"))
    assert one.count(PATH) == 1


@NOT_A_TOE
def test_an_expression_that_is_a_text_for_a_parameter_that_takes_an_operator(toe):
    select = _op("select1", "select", "TOP", parameters={
        "top": {"expr": "'/project1/noise1' if me.digits else ''"}})
    module = _op(*LEVEL, parameters={"opacity": {"expr": "mod('/project1/ctrl').value()"}})
    assert warnings({"operators": [CTRL, NOISE, select, module]}, toe) == [
        said("select1", 'the expression of "top"', ("/project1/noise1", "op('noise1').path")),
        said("level1", 'the expression of "opacity"', (PATH, "mod('ctrl')"))]


def test_the_path_is_named_as_the_script_writes_it():
    text = _op("text1", "text", "DAT", content="op('/project1//ctrl/').cook()")
    assert warnings({"operators": [CTRL, text]}) == [
        said("text1", 'the script in "content"', ("/project1//ctrl/", "op('ctrl')"))]


@NOT_A_TOE
def test_what_a_loaded_component_holds_is_the_designs_too(toe):
    # nobody sees inside bloom1 here, and '/project1/bloom1' is the design's own all the same
    text = _op("text1", "text", "DAT", content="op('/project1/bloom1/out1').cook()")
    design = {"operators": [{"name": "bloom1", "palette": "bloom"}, text]}
    assert warnings(design, toe) == [
        said("text1", 'the script in "content"',
             ("/project1/bloom1/out1", "op('bloom1/out1')"))]


@NOT_A_TOE
def test_a_helper_dat_the_build_docks_is_the_designs_too(toe):
    glsl = _op("glsl1", "glsl", "TOP", pixel_shader="void main(){}")
    text = _op("text1", "text", "DAT", content="print(op('/project1/glsl1_pixel').text)")
    assert warnings({"operators": [glsl, text]}, toe) == [
        said("text1", 'the script in "content"',
             ("/project1/glsl1_pixel", "op('glsl1_pixel')"))]


# --------------------------------------------------------------------------------------
# What nothing is said about
# --------------------------------------------------------------------------------------
QUIET = {
    "a comment": "# op('/project1/ctrl') would be wrong here\nop('ctrl').cook()",
    "a docstring": '"""/project1/ctrl"""\ndef go():\n    "/project1/ctrl"\n    return 1',
    "an address": "op('oscout1').sendOSC('/project1/ctrl', [1])",
    "an address that came in": "def onReceiveOSC(dat, row, m, b, t, address, *x):\n"
                               "    if address == '/project1/ctrl':\n        pass",
    "an address with a name": "ADDRESS='/project1/ctrl'\nop('oscout1').sendOSC(ADDRESS,[1])",
    "addresses in a list": "for a in ('/project1/ctrl', '/x'):\n    op('o').sendOSC(a, [1])",
    "an address of a class": "class Out:\n    def __init__(self):\n"
                             "        self.address = '/project1/ctrl'\n"
                             "        self.out = op('oscout1')\n"
                             "    def go(self):\n        self.out.sendOSC(self.address, [1])",
    "an address as a default": "def go(address='/project1/ctrl'):\n"
                               "    op('oscout1').sendOSC(address, [1])",
    "a name nobody looks up here": "TARGET = '/project1/ctrl'",
    "an address in a list of what to do": "DO = {'/project1/ctrl': 1}\nDO['/project1/ctrl']()",
    "an argument of another call": "print('/project1/ctrl')\nself.go(at='/project1/ctrl')",
    "json": '{"path": "/project1/ctrl"}',
    "json, a list": '["/project1/ctrl", {"to": ["/project1/ctrl"]}]',
    "run from another operator": "run(\"op('/project1/ctrl').cook()\", fromOP=op('x'))",
    "a part of a text, in a list": "print('%s %s' % ('/project1/ctrl', 1))",
    "a sentence": "print('the path /project1/ctrl is the one of the project')",
    "a name made of parts": "op('/project1/ctrl' + str(i)).cook()",
    "a name made of parts, formatted": "op(f'/project1/ctrl{i}').cook()",
    "a name made of parts, with %": "op('/project1/ctrl%d' % i).cook()",
    "no operator of the design": "op('/project1/other').cook()",
    "a pattern": "ops('/project1/ctr*')",
    "the project itself": "op('/project1').cook()",
    "another project's name": "op('/show/ctrl').cook()",
    "no Python": "uniform float a; // op('/project1/ctrl')\nvoid main() { }",
    "a relative name": "op('ctrl').cook()",
}


@NOT_A_TOE
@pytest.mark.parametrize("script", QUIET.values(), ids=QUIET)
def test_nothing_is_said_where_the_design_cannot_tell(toe, script):
    text = _op("text1", "text", "DAT", content=script)
    assert warnings({"operators": [CTRL, text]}, toe) == []


def test_in_a_toe_the_path_is_right():
    design = {"operators": [CTRL, NOISE, EXPRESSIONS["expr"],
                            _op("select1", "select", "TOP", parameters={"top": "/project1/noise1"}),
                            _op("text1", "text", "DAT", content=SCRIPT)]}
    assert warnings(design, toe=True) == []
    assert len(warnings(design, toe=False)) == 3


def test_an_expression_needs_no_kb(monkeypatch):
    monkeypatch.setattr(op_paths, "kb_index", lambda: menu_index.MenuIndex({}))
    assert len(warnings({"operators": [CTRL, EXPRESSIONS["expr"]]})) == 1


def test_a_script_no_parser_can_take_is_no_reason_to_stop():
    deep = "x = " + "(" * 5000 + "'/project1/ctrl'" + ")" * 5000
    for script in (deep, "op('/project1/ctrl'", "op('/project1/ctrl')\0"):
        text = _op("text1", "text", "DAT", content=script)
        assert warnings({"operators": [CTRL, text]}) == []


# --------------------------------------------------------------------------------------
# td_validate and the builds say it in the same words, and nothing is rewritten
# --------------------------------------------------------------------------------------
SCRIPT_DESIGN = {"operators": [_op("table1", "table", "DAT"),
                               _op("text1", "text", "DAT",
                                   content="op('/project1/table1').clear()\n")]}
SCRIPT_SAID = said("text1", 'the script in "content"', ("/project1/table1", "op('table1')"))


def _build(folder, design, tox):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    b = (ToxBuilder if tox else ToeBuilderBridge)(str(folder), verbose=False)
    (b.build_tox if tox else b.build_from_design)(copy.deepcopy(design), "glow")
    root = Path(folder) / ("glow.tox.dir/glow" if tox else "glow.toe.dir/project1")
    return b, root


@BOTH
def test_the_build_says_it_and_writes_what_the_design_says(tmp_path, tox):
    b, root = _build(tmp_path, SCRIPT_DESIGN, tox)
    assert b.build_warnings.count(SCRIPT_SAID) == (1 if tox else 0), b.build_warnings
    assert "op('/project1/table1').clear()" in (root / "text1.text").read_text(encoding="utf-8")


def _findings(design, mode=None):
    if mode:
        design = dict(design, meta={"mode": mode})
    return FormatConverter(registry=object()).from_builder(copy.deepcopy(design))


@pytest.mark.parametrize("mode", [None, "tox", "toe"])
def test_td_validates_reader_says_it(mode):
    assert _findings(SCRIPT_DESIGN, mode).operator_name_findings == (
        [] if mode == "toe" else [SCRIPT_SAID])


# --------------------------------------------------------------------------------------
# "resolution" at the top of a design
# --------------------------------------------------------------------------------------
SIZED = {"resolution": [1280, 720], "operators": [_op("null1", "null", "TOP")]}

WRONG_SIZES = {
    "a text": ("1920x1080", "is '1920x1080'"),
    "a text of one word": ("4K", "is '4K'"),
    "null": (None, "is null"),
    "one number": (1920, "is 1920"),
    "an object": ({"w": 1920, "h": 1080}, "is an object"),
    "a list of one": ([1920], "is [1920]"),
    "an empty list": ([], "is []"),
    "three numbers, the first of them wrong": ([0, 1080, 60], "is [0, 1080, 60]"),
    "a word in the list": (["wide", 1080], "is ['wide', 1080]"),
    "null in the list": ([1920, None], "is [1920, None]"),
    "an expression in the list": ([{"expr": "me.time.frame"}, 1080], "is [{'expr'"),
    "zero": ([0, 1080], "is [0, 1080]"),
    "less than zero": ([1920, -1080], "is [1920, -1080]"),
    "true": ([True, 1080], "is [True, 1080]"),
    "no number": ([float("nan"), 1080], "is [nan, 1080]"),
    "without end": ([float("inf"), 1080], "is [inf, 1080]"),
}


@pytest.mark.parametrize("value, shown", WRONG_SIZES.values(), ids=WRONG_SIZES)
def test_a_size_no_build_can_use_is_refused_by_both_tools(tmp_path, value, shown):
    design = dict(SIZED, resolution=value)
    sentence = design_reader.size_problem(design)
    assert shown in sentence and '"resolution": [1920, 1080]' in sentence
    with pytest.raises(ValueError) as refused:
        _findings(design)
    assert sentence in str(refused.value)
    for tox in (False, True):
        with pytest.raises(ValueError) as refused:
            _build(tmp_path, design, tox)
        assert str(refused.value) == sentence
    assert not list(tmp_path.iterdir())          # refused before anything is written


def test_a_long_wrong_size_is_shown_by_its_beginning():
    assert len(design_reader.size_problem(dict(SIZED, resolution="x" * 40_000))) < 400


@pytest.mark.parametrize("value", [[1280, 720], ["1280", "720"], [1280.0, 720], (1280, 720)],
                         ids=["numbers", "numbers as texts", "a float", "a tuple"])
def test_a_toe_has_the_size_of_the_design(tmp_path, value):
    b, root = _build(tmp_path, dict(SIZED, resolution=value), tox=False)
    parm = (root.parent / "project1.parm").read_text(encoding="utf-8").splitlines()
    assert [float(line.split()[2]) for line in parm if line[:2] in ("w ", "h ")] == [1280, 720]
    assert not any("resolution" in w for w in b.build_warnings)


@pytest.mark.parametrize("value", [[1280, 720, 60], [1280, 720, None, "x"]], ids=str)
def test_what_is_left_over_of_a_size_is_named_and_the_size_is_built(tmp_path, value):
    # built as 1280 by 720 before ticket 283 too
    b, root = _build(tmp_path, dict(SIZED, resolution=value), tox=False)
    assert "\nw 0 1280\nh 0 720\n" in (root.parent / "project1.parm").read_text(encoding="utf-8")
    one, = b.build_warnings
    assert one == design_reader.size_notes({"resolution": value}, toe=True)[0]
    assert f"holds {len(value)} values" in one and "[1280, 720]" in one and "left out" in one


def test_each_kind_of_file_says_of_a_size_what_is_true_for_it():
    three = {"resolution": [1280, 720, 60]}
    left, = design_reader.size_notes(three, toe=True)
    assert design_reader.size_notes(three, toe=False) == [design_reader.SIZE_OF_A_TOE]
    assert design_reader.size_notes(three, toe=None) == [design_reader.SIZE_OF_A_TOE, left]
    assert design_reader.size_notes(SIZED, toe=True) == []
    assert design_reader.size_notes({"operators": []}, toe=False) == []
    network = _findings(dict(SIZED, **three), "toe")
    assert network.project_size_findings == [left]


def test_without_the_key_a_toe_is_full_hd_and_a_tox_says_nothing(tmp_path):
    plain = {"operators": SIZED["operators"]}
    _b, root = _build(tmp_path / "toe", plain, tox=False)
    parm = (root.parent / "project1.parm").read_text(encoding="utf-8")
    assert "\nw 0 1920\nh 0 1080\n" in parm
    b, _root = _build(tmp_path / "tox", plain, tox=True)
    assert b.build_warnings == []


def test_no_panel_file_is_written(tmp_path):
    # Read on TouchDesigner 2025.33550: it passes over the form this build wrote, without a
    # word, and a container without the file has the size its "w" and "h" say.
    _b, root = _build(tmp_path, dict(SIZED, operators=[_op("ui", "container", "COMP")]),
                      tox=False)
    assert (root / "ui.n").is_file() and not list(tmp_path.rglob("*.panel"))
    toc = (tmp_path / "glow.toe.toc").read_text(encoding="utf-8")
    assert "project1.parm" in toc and ".panel" not in toc
    assert "\nw 0 1280\nh 0 720\n" in (root.parent / "project1.parm").read_text(encoding="utf-8")


def test_a_tox_says_that_the_size_has_no_effect_and_what_does_it(tmp_path):
    b, root = _build(tmp_path, SIZED, tox=True)
    one, = b.build_warnings
    assert one == design_reader.SIZE_OF_A_TOE
    assert "has no effect in a .tox" in one and "Container COMP" in one
    assert '"w"' in one and '"h"' in one
    assert (root.parent / "glow.parm").read_text(encoding="utf-8") == "?\n?\n"


@pytest.mark.parametrize("mode", [None, "tox", "toe"])
def test_td_validate_says_it_as_a_warning(mode):
    from validation.td_rules_validator import TDRulesValidator
    report = TDRulesValidator(registry=object()).validate(_findings(SIZED, mode))
    found = [w for w in report.warnings if w.code == "SIZE_NO_EFFECT"]
    assert [w.message for w in found] == (
        [] if mode == "toe" else [design_reader.SIZE_OF_A_TOE])
    assert report.status == "PASS" and all(w.location == "resolution" for w in found)


@pytest.mark.requires_kb
def test_the_container_the_sentence_names_has_the_size(tmp_path):
    ui = _op("ui", "container", "COMP", parameters={"w": 1280, "h": 720})
    _b, root = _build(tmp_path, {"operators": [ui]}, tox=True)
    lines = (root / "ui.parm").read_text(encoding="utf-8").splitlines()
    assert "w 0 1280" in lines and "h 0 720" in lines


# --------------------------------------------------------------------------------------
# files_needed: where a component file lies
# --------------------------------------------------------------------------------------

def _loads(*paths):
    return {"operators": [_op(f"fx{i}", "base", "COMP", external_tox=path)
                          for i, path in enumerate(paths, 1)]}


@pytest.mark.parametrize("tox, place", [
    (False, "beside glow.toe"), (True, "beside the .toe that loads glow.tox")], ids=["toe", "tox"])
def test_a_build_says_where_its_component_files_lie(tmp_path, tox, place):
    # Read on TouchDesigner 2025.33550: inside a loaded .tox the file is looked for beside the
    # open project, and one that is not there is said nowhere. (Beside the .tox only where
    # that was loaded by "externaltox" and the component's "relpath" says so.)
    b, _root = _build(tmp_path, _loads("comps/fx.tox", "comps/b.tox"), tox)
    assert b.files_needed() == (f"the 2 component file(s) it loads by relative path, {place}: "
                                f"comps/b.tox, comps/fx.tox")


@BOTH
def test_a_component_file_with_a_whole_path_is_not_found_elsewhere(tmp_path, tox):
    b, _root = _build(tmp_path, _loads("C:/comps/fx.tox"), tox)
    assert b.files_needed() == (
        "the 1 component file(s) it loads by a path that is not relative, which a copy of the "
        "project on another machine does not find (copy them into the project folder and name "
        "them by relative path): C:/comps/fx.tox")


def test_both_kinds_of_path_are_named_apart(tmp_path):
    b, _root = _build(tmp_path, _loads("comps/fx.tox", "C:/comps/b.tox"), tox=False)
    near, far = b.files_needed().split("; ")
    assert near.endswith("beside glow.toe: comps/fx.tox") and far.endswith(": C:/comps/b.tox")


# --------------------------------------------------------------------------------------
# Through both tools
# --------------------------------------------------------------------------------------

@pytest.mark.requires_kb
def test_the_two_tools_answer_alike(server, tmp_path, monkeypatch):
    monkeypatch.undo()                                  # the installed KB, not the stand-in
    from meta_agentic.execution.tox_builder import ToxBuilder

    def placeholder(self, name):
        path = Path(self.output_dir) / f"{name}.tox"
        path.write_bytes(b"placeholder for a packed file " * 4)
        return path
    monkeypatch.setattr(ToxBuilder, "_collapse_tox", placeholder)

    def ask(tool, **arguments):
        return json.loads(asyncio.run(server.call_tool(tool, arguments))[0].text)

    design = {"resolution": [1280, 720], "operators": [
        CTRL, NOISE, EXPRESSIONS["expr"],
        _op("select1", "select", "TOP", parameters={"top": "/project1/noise1"}),
        _op("text1", "text", "DAT", content=SCRIPT)]}
    expected = {design_reader.SIZE_OF_A_TOE,
                said("level1", 'the expression of "opacity"', (PATH, "op('ctrl')")),
                said("select1", '"top"', ("/project1/noise1", "'noise1'")),
                said("text1", 'the script in "content"', (PATH, "op('ctrl')"))}
    verdict = ask("td_validate", network=copy.deepcopy(design))
    assert verdict["valid"] is True
    assert expected <= {w["message"] for w in verdict["warnings"]}, verdict
    answer = ask("td_build_project", project_name="glow", output_dir=str(tmp_path),
                 network_design=copy.deepcopy(design))
    assert answer["status"] == "SUCCESS" and expected <= set(answer["warnings"]), answer
    # nothing is rewritten
    root = tmp_path / "glow.tox.dir" / "glow"
    assert "top 0 /project1/noise1" in (root / "select1.parm").read_text(encoding="utf-8")
    assert "op('/project1/ctrl')" in (root / "level1.parm").read_text(encoding="utf-8")

    wrong = dict(design, resolution="1920x1080")
    sentence = design_reader.size_problem(wrong)
    verdict = ask("td_validate", network=copy.deepcopy(wrong))
    assert verdict["valid"] is False
    assert any(sentence in e["message"] for e in verdict["errors"]), verdict
    answer = ask("td_build_project", project_name="wrong", output_dir=str(tmp_path),
                 mode="toe", network_design=copy.deepcopy(wrong))
    assert answer["status"] == "ERROR" and sentence in answer["message"], answer
