"""Which plain texts are expressions (ticket 259).

A design may give an expression as plain text, ``"period": "absTime.seconds"``, and the build
writes it as one. Which texts it took for expressions was decided by eleven words anywhere in
the text (``op(``, ``me.``, ``absTime.`` ...), and nothing else:

  ``"text": "Trust me. It works"``
      written ``text 49 0 "Trust me. It works"``: Python, an error and a black picture.
  ``"file": "assets/for me.mov"``
      an expression as well, and the answer said that no file is linked.
  ``"period": "1/op('lfo1')['chan1']"``, ``"opacity": "math.pi"``, ``"1/20"``
      a text on a number: the parameter reads 0, and neither tool said a word.
  ``"brightness1": "=op('lfo1')['chan1']"``
      an expression with the ``=`` kept, which is no Python.
  ``"resolution": ["parent().width", "parent().height"]``
      two texts, where the same texts in a ``t`` list are expressions.
  ``"t": ["op.Config.par.Tz", 0, 0]``
      ``tx 0 op.config.par.tz``: a text of a list was written in small letters.

Now a plain text is an expression when Python can read all of it as one
(``param_values.text_kind``), and on a parameter the knowledge base calls a number also when it
is no number but Python that uses a name TouchDesigner gives an expression, or numbers and
operators alone. A text that is no number there, or that
holds one of the eleven words but is no Python, is written as the text it is, and both tools
say so in one sentence. A list or an object given as the expression is refused by ticket 253.
"""
import asyncio
import copy
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402

bootstrap.setup()

from core import design as design_reader  # noqa: E402
from core import menu_index, menu_values, param_names, param_values  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")
BOTH_MODES = pytest.mark.parametrize("mode", ["toe", "tox"])
LFO = {"name": "lfo1", "type": "lfo", "family": "CHOP"}


def _op(name="n1", kind="noise", family="TOP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


# place -> a design with n1 (and an LFO CHOP beside it) given these parameters
PLACES = {
    "parameters": lambda kind, family, params: {"operators": [dict(LFO), _op(
        kind=kind, family=family, parameters=params)]},
    "params": lambda kind, family, params: {"operators": [dict(LFO), _op(
        kind=kind, family=family, params=params)]},
    "inside a component": lambda kind, family, params: {"operators": [_op(
        "c", "base", "COMP", operators=[dict(LFO), _op(kind=kind, family=family,
                                                       parameters=params)])]},
    "params inside a component": lambda kind, family, params: {"operators": [_op(
        "c", "base", "COMP", operators=[dict(LFO), _op(kind=kind, family=family,
                                                       params=params)])]},
}
AT = {"parameters": "project1", "params": "project1",
      "inside a component": "project1/c", "params inside a component": "project1/c"}


def _build(folder, design, mode):
    """-> (the folder of the design's files, the builder)."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    if mode == "tox":
        b = ToxBuilder(str(folder), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(copy.deepcopy(design), "p")
        return folder / "p.tox.dir" / "p", b
    b = ToeBuilderBridge(folder, verbose=False)
    b._collapse = lambda name: None
    b.build_from_design(copy.deepcopy(design), "p")
    return folder / "p.toe.dir" / "project1", b


def _lines(folder, design, mode, place, codes):
    """The lines of n1's .parm for these codes, and the build's warnings."""
    root, b = _build(folder, design, mode)
    at = root if place in ("parameters", "params") else root / "c"
    text = (at / "n1.parm").read_text(encoding="utf-8")
    lines = [ln for ln in text.splitlines() if ln.split(" ", 1)[0] in codes]
    return lines, list(b.build_warnings)


def _said(design):
    """What td_validate says of the plain texts of a design (it asks the same function)."""
    from core import design_parts
    return menu_values.text_findings(design_parts.settle(copy.deepcopy(design)))


def _text_said(messages):
    return [m for m in messages if "Python" in m or "takes a number" in m]


# ---------------------------------------------------------------------------
# The rule, which reads no KB
# ---------------------------------------------------------------------------
EXPRESSIONS = [
    "absTime.seconds", "me.time.frame", "op('lfo1')['chan1']", "2*op('lfo1')['chan1']",
    "parent().width", "op('ctl').par.Speed", "me.par.tx + 1", "  absTime.frame  ",
    "ipar.Settings.Speed", "tdu.rand(me.digits)", "mod.utils.f(1)", "iop.ctl.par.Gain",
    "1 if me.time.frame > 10 else 0", "op('t1')[0, 0]", "me.mov", "op (2)",
]
TEXTS_BEFORE = [      # the old words stand in them, and Python cannot read them
    "Trust me. It works", "assets/for me.mov", "It is up to me. Then", "parent.* child.*",
    "op('lfo1'['chan1']", "call me.  later",
]
TEXTS = ["Trust him. It works", "assets/for him.mov", "theme.tox", "C:/components/text.tox",
         "textures/me.jpg", "fast", "1/20", "math.pi", "", "Hello (world)"]


@pytest.mark.parametrize("text", EXPRESSIONS)
def test_a_text_python_reads_whole_with_one_of_the_words_is_an_expression(text):
    assert param_values.text_kind(text) == param_values.EXPRESSION
    assert param_values.is_expression(text, "period")


@pytest.mark.parametrize("text", TEXTS_BEFORE)
def test_a_text_with_one_of_the_words_that_python_cannot_read_is_a_text(text):
    assert param_values.text_kind(text) == param_values.NOT_PYTHON
    assert not param_values.is_expression(text, "text")


@pytest.mark.parametrize("text", TEXTS)
def test_without_a_number_parameter_any_other_text_stays_a_text(text):
    assert param_values.text_kind(text) == param_values.TEXT
    assert not param_values.is_expression(text, "text")


# On a number an expression uses a name TouchDesigner gives it (its td module's members and
# the standard modules it imports, read in its help on 2025.33550), or is numbers and
# operators alone.
NUMBER_EXPRESSIONS = ["1/op('lfo1')['chan1']", "op.Config.par.Opacity", "math.pi",
                      "project.cookRate/60", "app.launchTime", "root.time.seconds", "1/20",
                      "mod('utils').f(1)", "-math.pi", "math.sin(absTime.seconds)", "0x10",
                      "2**8", "(1 + 2) * 3", "me.par.tx * speed", "sys.float_info.epsilon"]
NO_NUMBERS = ["fast", "Fast", "'fast'", "1,5", "10px", "50%", "(1, 2)", "op('lfo1'['chan1']",
              "True", "None", "image.jpg", "fast-slow", "not fast", "a + b", "chf('x')", "me",
              "'a' + 'b'", "1j", "max(1, 2)"]
NUMBERS = ["3", " 0.5 ", "-2", "1e3", "inf"]


@pytest.mark.parametrize("text", NUMBER_EXPRESSIONS)
def test_on_a_number_python_with_a_td_name_or_numbers_alone_is_an_expression(text):
    assert param_values.text_kind(text, number=True) == param_values.EXPRESSION
    assert param_values.is_expression(text, "period", number=True)


@pytest.mark.parametrize("text", NO_NUMBERS)
def test_on_a_number_any_other_text_is_no_number(text):
    kind = param_values.text_kind(text, number=True)
    assert kind in (param_values.NO_NUMBER, param_values.NOT_PYTHON), kind
    assert not param_values.is_expression(text, "period", number=True)


@pytest.mark.parametrize("text", NUMBERS + ["", "  "])
def test_on_a_number_a_number_or_nothing_is_a_text_and_nothing_is_said(text):
    assert param_values.text_kind(text, number=True) == param_values.TEXT


@pytest.mark.parametrize("text, written", [
    ("=op('lfo1')['chan1']", "op('lfo1')['chan1']"),
    ("= absTime.seconds", "absTime.seconds"),
    ("=me.time.frame*2", "me.time.frame*2"),
])
def test_an_equals_sign_in_front_of_an_expression_is_left_out(text, written):
    assert param_values.text_kind(text) == param_values.EQUALS
    assert param_values.is_expression(text, "brightness1")
    assert param_values.without_equals(text) == written


@pytest.mark.parametrize("text", ["=Hello", "==me.time", "=", "= me. Then it works"])
def test_an_equals_sign_in_front_of_a_text_is_kept(text):
    assert param_values.text_kind(text) != param_values.EQUALS
    assert not param_values.is_expression(text, "text")


@pytest.mark.parametrize("given", [{"expr": "=op('lfo1')['chan1']"},
                                   {"expression": "= op('lfo1')['chan1']"},
                                   {"value": "=op('lfo1')['chan1']", "mode": "expression"}])
def test_an_expression_given_with_an_equals_sign_is_written_without_it(given):
    _v, expr, _promote = param_values.value_and_expr("n1", "brightness1", given)
    assert expr == "op('lfo1')['chan1']"


def test_an_expression_with_an_equals_sign_and_no_python_behind_it_is_kept():
    _v, expr, _promote = param_values.value_and_expr("n1", "text", {"expr": "=me. Then it"})
    assert expr == "=me. Then it"      # left to TouchDesigner, which names the error


def test_python_reads_a_space_after_a_dot():
    """``me. then`` is ``me.then`` to Python: such a text stays an expression."""
    assert param_values.text_kind("me. then") == param_values.EXPRESSION


@pytest.mark.parametrize("name", ["externaltox", "EXTERNALTOX"])
def test_a_file_path_parameter_is_never_an_expression(name):
    assert not param_values.is_expression("me.tox", name)
    assert not param_values.is_expression("op('a').par.file", name, number=True)


def test_a_text_too_long_or_too_deep_for_python_is_a_text_and_nothing_raises():
    deep = "op(" * 2000 + ")" * 2000
    assert param_values.text_kind(deep) in (param_values.EXPRESSION, param_values.NOT_PYTHON)
    assert param_values.text_kind("me.\x00x") == param_values.NOT_PYTHON


# ---------------------------------------------------------------------------
# What the build writes, and what both tools say: rows the number rule does not decide.
# The builder reads parameter names from a KB: these run with the small one below, and
# with the KB in use in test_td_validate_says_what_the_build_says.
# ---------------------------------------------------------------------------
# label -> (type, family, the parameters, the lines of n1, a sentence is said)
ROWS = {
    "a sentence": ("text", "TOP", {"text": "Trust me. It works"},
                   ['text 0 "Trust me. It works"'], True),
    "a file name": ("moviefilein", "TOP", {"file": "assets/for me.mov"},
                    ['file 0 "assets/for me.mov"'], True),
    "a missing bracket": ("text", "TOP", {"text": "op('lfo1'['chan1']"},
                          ["text 0 op('lfo1'['chan1']"], True),
    "an equals sign": ("level", "TOP", {"brightness1": "=op('lfo1')['chan1']"},
                       ["brightness1 49 0 op('lfo1')['chan1']"], True),
    "an equals sign in an expression": ("level", "TOP",
                                        {"brightness1": {"expr": "=op('lfo1')['chan1']"}},
                                        ["brightness1 49 0 op('lfo1')['chan1']"], True),
    "a resolution of expressions": ("noise", "TOP", {"outputresolution": "custom", "resolution": [
        "parent().width", "parent().height"]}, ["outputresolution 0 custom",
                                                "resolutionw 49 0 parent().width",
                                                "resolutionh 49 0 parent().height"], False),
    # controls
    "a text as a constant": ("text", "TOP", {"text": {"value": "Trust me. It works",
                                                       "mode": "constant"}},
                             ['text 0 "Trust me. It works"'], False),
    "another sentence": ("text", "TOP", {"text": "Trust him. It works"},
                         ['text 0 "Trust him. It works"'], False),
    "an expression": ("noise", "TOP", {"period": "2*op('lfo1')['chan1']"},
                      ["period 49 0 2*op('lfo1')['chan1']"], False),
    "an expression object": ("noise", "TOP", {"period": {"expr": "absTime.seconds"}},
                             ["period 49 0 absTime.seconds"], False),
    "a file that is Python": ("moviefilein", "TOP", {"file": "me.jpg"},
                              ["file 49 0 me.jpg"], False),
    "a vector of numbers": ("geometry", "COMP", {"t": [1, 2, 3]},
                            ["tx 0 1", "ty 0 2", "tz 0 3"], False),
    "a vector of expressions": ("geometry", "COMP", {"t": ["me.time.frame", 0, 0]},
                                ["tx 49 0 me.time.frame", "ty 0 0", "tz 0 0"], False),
}
CODES = ("text", "file", "brightness1", "period", "outputresolution", "resolutionw",
         "resolutionh", "tx", "ty", "tz", "opacity", "channames")


@BOTH_MODES
@pytest.mark.parametrize("place", list(PLACES))
@pytest.mark.parametrize("label", list(ROWS))
def test_each_row_is_written_as_it_reads(small_kb, tmp_path, label, place, mode):
    kind, family, params, lines, said = ROWS[label]
    design = PLACES[place](kind, family, params)
    written, warnings = _lines(tmp_path, design, mode, place, CODES)
    assert written == lines
    assert len(_text_said(warnings)) == (1 if said else 0), warnings


@pytest.mark.parametrize("place", list(PLACES))
@pytest.mark.parametrize("label", list(ROWS))
def test_both_tools_say_it_in_the_same_words(small_kb, tmp_path, label, place):
    kind, family, params, _lines_, said = ROWS[label]
    design = PLACES[place](kind, family, params)
    told = _said(design)
    assert len(told) == (1 if said else 0), told
    _root, b = _build(tmp_path, design, "toe")
    assert _text_said(b.build_warnings) == told


def test_the_sentence_names_the_operator_the_parameter_and_the_way_out(small_kb):
    told, = _said(PLACES["parameters"]("text", "TOP", {"text": "Trust me. It works"}))
    assert told.startswith("'n1': parameter 'text' is \"Trust me. It works\""), told
    assert "me." in told and "written as that text" in told, told
    assert '{"value": "Trust me. It works", "mode": "constant"}' in told, told
    told, = _said(PLACES["parameters"]("level", "TOP", {"brightness1": "=op('lfo1')['chan1']"}))
    assert "op('lfo1')['chan1']" in told and "'='" in told, told


def test_a_file_name_that_is_no_expression_is_a_file_the_project_needs(small_kb, tmp_path):
    design = PLACES["parameters"]("moviefilein", "TOP", {"file": "assets/for me.mov"})
    _root, b = _build(tmp_path, design, "toe")
    assert "assets/for me.mov" in b.files_needed(), b.files_needed()


def test_an_extension_and_an_external_component_are_still_never_said(small_kb, tmp_path):
    """A name whose text is never an expression (externaltox) is no text that is said."""
    design = {"operators": [_op("c", "base", "COMP", parameters={
        "externaltox": "lib/for me.tox"})]}
    assert _said(design) == []


# ---------------------------------------------------------------------------
# A parameter the KB calls a number
# ---------------------------------------------------------------------------
_SMALL_KB = {"operators": [
    {"name": "Level TOP", "build_token": "TOP:level", "family": "TOP",
     "parameters": [{"code": "opacity", "type": "float"},
                    {"code": "brightness1", "type": "float"}]},
    {"name": "Noise TOP", "build_token": "TOP:noise", "family": "TOP",
     "parameters": [{"code": "period", "type": "float"}, {"code": "resolutionw", "type": "int"},
                    {"code": "resolutionh", "type": "int"},
                    {"code": "outputresolution", "type": "menu",
                     "menuNames": ["useinput", "custom"]},
                    {"code": "harmon"}]},
    {"name": "Geometry COMP", "build_token": "COMP:geo", "family": "COMP",
     "parameters": [{"code": c, "type": "float"} for c in ("tx", "ty", "tz")]},
    {"name": "Text TOP", "build_token": "TOP:text", "family": "TOP",
     "parameters": [{"code": "text", "type": "string"}]},
    {"name": "Movie File In TOP", "build_token": "TOP:moviefilein", "family": "TOP",
     "parameters": [{"code": "file", "type": "string"}]},
]}


@pytest.fixture
def small_kb(monkeypatch):
    """The KB of five operators, for a process without one: the menu index and the codes."""
    index = menu_index.MenuIndex(_SMALL_KB)
    codes = {op["build_token"]: {p["code"]: (p["code"],) for p in op["parameters"]}
             for op in _SMALL_KB["operators"]}
    monkeypatch.setattr(menu_index, "installed", lambda: index)
    monkeypatch.setattr(param_names, "codes_of", lambda token: codes.get(token, {}))
    monkeypatch.setattr(param_names, "resolve_param_name", lambda _type, _family, name: name)


NUMBER_ROWS = {
    "a division": ("noise", "TOP", {"period": "1/op('lfo1')['chan1']"},
                   ["period 49 0 1/op('lfo1')['chan1']"], False),
    "op.": ("level", "TOP", {"opacity": "op.Config.par.Opacity"},
            ["opacity 49 0 op.Config.par.Opacity"], False),
    "math": ("level", "TOP", {"opacity": "math.pi"}, ["opacity 49 0 math.pi"], False),
    "project": ("level", "TOP", {"opacity": "project.cookRate/60"},
                ["opacity 49 0 project.cookRate/60"], False),
    "app": ("level", "TOP", {"opacity": "app.launchTime"}, ["opacity 49 0 app.launchTime"], False),
    "root": ("level", "TOP", {"opacity": "root.time.seconds"},
             ["opacity 49 0 root.time.seconds"], False),
    "a fraction": ("level", "TOP", {"opacity": "1/20"}, ["opacity 49 0 1/20"], False),
    "a word": ("noise", "TOP", {"period": "fast"}, ["period 0 fast"], True),
    "a number as text": ("noise", "TOP", {"period": "3"}, ["period 0 3"], False),
    "a vector with op.": ("geometry", "COMP", {"t": ["op.Config.par.Tz", 0, 0]},
                          ["tx 49 0 op.Config.par.Tz", "ty 0 0", "tz 0 0"], False),
    "a vector with a word": ("geometry", "COMP", {"t": ["Fast", 0, 0]},
                             ["tx 0 Fast", "ty 0 0", "tz 0 0"], True),
    "a resolution with a division": ("noise", "TOP", {"outputresolution": "custom",
                                                      "resolution": ["1920/2", 540]},
                                     ["outputresolution 0 custom", "resolutionw 49 0 1920/2",
                                      "resolutionh 0 540"], False),
    "a text parameter": ("text", "TOP", {"text": "1/20"}, ["text 0 1/20"], False),
}


@BOTH_MODES
@pytest.mark.parametrize("place", list(PLACES))
@pytest.mark.parametrize("label", list(NUMBER_ROWS))
def test_on_a_number_each_row_is_written_as_it_reads(small_kb, tmp_path, label, place, mode):
    kind, family, params, lines, said = NUMBER_ROWS[label]
    design = PLACES[place](kind, family, params)
    written, warnings = _lines(tmp_path, design, mode, place, CODES)
    assert written == lines
    assert len(_text_said(warnings)) == (1 if said else 0), warnings


@pytest.mark.parametrize("label", list(NUMBER_ROWS))
def test_on_a_number_both_tools_say_it_in_the_same_words(small_kb, tmp_path, label):
    kind, family, params, _lines_, said = NUMBER_ROWS[label]
    design = PLACES["params inside a component"](kind, family, params)
    told = _said(design)
    assert len(told) == (1 if said else 0), told
    _root, b = _build(tmp_path, design, "toe")
    assert _text_said(b.build_warnings) == told


def test_no_number_is_said_with_the_form_that_works(small_kb):
    told, = _said(PLACES["parameters"]("noise", "TOP", {"period": "fast"}))
    assert told.startswith("'n1': parameter 'period' takes a number, and \"fast\" is "), told
    assert '{"expr": ' in told, told


@pytest.mark.parametrize("text", ["fast", "True", "None", "a + b", "image.jpg"])
def test_the_number_sentence_says_only_what_is_true(text):
    """Python reads every one of these: the sentence does not say that it cannot."""
    told = param_values.text_sentence("n1", "period", text, param_values.NO_NUMBER)
    assert "Python" not in told, told
    assert "a name TouchDesigner gives" in told, told


LONG = "Trust me. " * 12          # 120 characters, one of the words, no Python


def test_a_long_text_is_never_printed_cut_as_the_value_to_write():
    told = param_values.text_sentence("n1", "text", LONG.strip(), param_values.NOT_PYTHON)
    assert '{"value": <the same text>, "mode": "constant"}' in told, told
    assert '..."' not in told.split("write", 1)[1], told


def test_a_short_text_is_printed_whole_as_the_value_to_write():
    told = param_values.text_sentence("n1", "text", "Trust me. It works", param_values.NOT_PYTHON)
    assert '{"value": "Trust me. It works", "mode": "constant"}' in told, told


def test_a_parameter_the_kb_gives_no_type_is_never_said_nor_refused(small_kb, tmp_path):
    design = PLACES["parameters"]("noise", "TOP", {"harmon": "fast"})
    assert _said(design) == []
    written, warnings = _lines(tmp_path, design, "toe", "parameters", ("harmon",))
    # this rule's sentences only: the last look at the lines (#361, ticket 247) reads the
    # installed KB, which the stand-in here does not replace, and says its own
    assert written == ["harmon 0 fast"]
    assert [w for w in _text_said(warnings) if "': parameter '" in w] == []


def test_without_a_kb_a_number_parameter_is_not_known_and_nothing_is_said(monkeypatch):
    monkeypatch.setattr(menu_index, "installed", lambda: menu_index.MenuIndex({}))
    assert menu_values.takes_number("TOP:noise", "period") is False
    assert _said(PLACES["parameters"]("noise", "TOP", {"period": "fast"})) == []


def test_a_node_no_lookup_can_read_hides_no_sentence(small_kb):
    design = {"operators": [{"name": "x", "type": None, "parameters": {"text": "Trust me. ok"}},
                            _op(kind="text", parameters={"text": "Trust me. It works"})]}
    told = _said(design)
    assert any(t.startswith("'n1': ") for t in told), told


# ---------------------------------------------------------------------------
# Where else a text is written: a group's parts (ticket 248), the items of a list operator
# and a component's own parameters. The same rule, and the same sentence from both tools.
# ---------------------------------------------------------------------------
_GROUPS_KB = {"operators": _SMALL_KB["operators"] + [
    {"name": "Sphere SOP", "build_token": "SOP:sphere", "family": "SOP", "parameters": [
        {"code": "rad", "display_name": "Radius", "tuple_group": True,
         "tuple_components": ["radx", "rady", "radz"]},
        *({"code": c, "display_name": "Radius", "type": "float", "default": 1.0}
          for c in ("radx", "rady", "radz"))]},
    {"name": "Line POP", "build_token": "POP:line", "family": "POP", "parameters": [
        {"code": c, "type": "float"} for c in ("pt0posx", "pt0posy", "pt0posz", "pt1posx",
                                               "pt1posy", "pt1posz")]},
    # sequences: the KB lists block 0 only
    {"name": "GLSL TOP", "build_token": "TOP:glsl", "family": "TOP", "parameters": [
        {"code": "vec", "display_name": "Vector", "type": "int",
         "description": "Sequence of Vector"},
        {"code": "vec0name", "display_name": "Name", "type": "string"},
        {"code": "vec0value", "display_name": "Value", "tuple_group": True,
         "tuple_components": ["vec0valuex", "vec0valuey", "vec0valuez", "vec0valuew"]},
        *({"code": f"vec0value{c}", "display_name": "Value", "type": "float"} for c in "xyzw")]},
    {"name": "Constant CHOP", "build_token": "CHOP:constant", "family": "CHOP", "parameters": [
        {"code": "const", "display_name": "Constant", "type": "int",
         "description": "Sequence of Constant"},
        {"code": "const0name", "display_name": "Name", "type": "string"},
        {"code": "const0value", "display_name": "Value", "type": "float"}]},
    {"name": "Math CHOP", "build_token": "CHOP:math", "family": "CHOP", "parameters": [
        {"code": "fromrange", "display_name": "From Range", "tuple_group": True,
         "tuple_components": ["fromrange1", "fromrange2"]},
        {"code": "fromrange1", "display_name": "From Range", "type": "float"},
        {"code": "fromrange2", "display_name": "From Range", "type": "float"}]},
]}


@pytest.fixture
def groups_kb(monkeypatch):
    """``small_kb``'s operators with a group (a Sphere SOP's radius, "radius" by its label) and
    a list operator (a Line POP), read by the name step and ticket 248's rule as well."""
    from paths import kb_operators_path
    from meta_agentic.execution import param_name_resolver as resolver
    index = menu_index.MenuIndex(_GROUPS_KB)
    monkeypatch.setattr(menu_index, "installed", lambda: index)
    monkeypatch.setattr(param_names, "_kb_cache", {str(kb_operators_path()): _GROUPS_KB})
    monkeypatch.setattr(param_names, "_param_cache", {})
    monkeypatch.setattr(resolver, "_kb_cache", None)


RADIUS = ("radx", "rady", "radz")
ELSEWHERE = {
    "a group, no Python": ("sphere", "SOP", {"radius": "me. x y"},
                           [f'{c} 0 "me. x y"' for c in RADIUS], True),
    "a group, an equals sign": ("sphere", "SOP", {"radius": "=me.digits"},
                                [f"{c} 49 0 me.digits" for c in RADIUS], True),
    "a group, a fraction": ("sphere", "SOP", {"radius": "1/2"},
                            [f"{c} 49 0 1/2" for c in RADIUS], False),
    "a group, a word": ("sphere", "SOP", {"radius": "fast"},
                        [f"{c} 0 fast" for c in RADIUS], True),
    "a part, a fraction": ("sphere", "SOP", {"radx": "1/2"}, ["radx 49 0 1/2"], False),
    "an item, no Python": ("line", "POP", {"pt0posx": "op('a'['b']"},
                           ["pt0posx 67108928 op('a'['b']"], True),
    "an item, an equals sign": ("line", "POP", {"pt0posy": "=me.digits"},
                                ["pt0posy 67108977 0 me.digits"], True),
    "an item, math": ("line", "POP", {"pt1posx": "math.pi"}, ["pt1posx 67108977 0 math.pi"],
                      False),
    "an item the KB does not list, math": ("line", "POP", {"pt3posx": "math.pi"},
                                           ["pt3posx 67108977 0 math.pi"], False),
    "an item, a word": ("line", "POP", {"pt0posx": "fast"}, ["pt0posx 67108928 fast"], True),
    "an item, a fraction": ("line", "POP", {"pt0posx": "1/2"}, ["pt0posx 67108977 0 1/2"],
                            False),
    # a later block of a sequence is asked as block 0
    "block 1, math": ("glsl", "TOP", {"vec1valuex": "math.pi"}, ["vec1valuex 49 0 math.pi"],
                      False),
    "block 1, a word": ("glsl", "TOP", {"vec1valuex": "fast"}, ["vec1valuex 0 fast"], True),
    "block 1's group, a fraction": ("glsl", "TOP", {"vec1value": "1/20"},
                                    ["vec1valuex 49 0 1/20"], False),
    "block 5 of a Constant CHOP": ("constant", "CHOP", {"const5value": "1/20"},
                                   ["const5value 49 0 1/20"], False),
    "block 0 of a Constant CHOP, control": ("constant", "CHOP", {"const0value": "1/20"},
                                            ["const0value 49 0 1/20"], False),
    # a numbered list keeps the letter case it was given, as it is said
    "a numbered list, a word": ("math", "CHOP", {"fromrange": ["Fast", 1]},
                                ["fromrange1 0 Fast", "fromrange2 0 1"], True),
}
_ELSEWHERE_CODES = RADIUS + ("pt0posx", "pt0posy", "pt1posx", "pt3posx", "vec1valuex",
                             "const5value", "const0value", "fromrange1", "fromrange2")


@BOTH_MODES
@pytest.mark.parametrize("place", list(PLACES))
@pytest.mark.parametrize("label", list(ELSEWHERE))
def test_a_text_elsewhere_is_written_by_the_same_rule(groups_kb, tmp_path, label, place, mode):
    kind, family, params, lines, said = ELSEWHERE[label]
    design = PLACES[place](kind, family, params)
    written, warnings = _lines(tmp_path, design, mode, place, _ELSEWHERE_CODES)
    given = [ln for ln in written if ln.split(" ", 1)[0] in {x.split(" ", 1)[0] for x in lines}]
    assert given == lines
    assert len(_text_said(warnings)) == (1 if said else 0), warnings


@pytest.mark.parametrize("place", list(PLACES))
@pytest.mark.parametrize("label", list(ELSEWHERE))
def test_a_text_elsewhere_is_said_by_both_tools_in_the_same_words(groups_kb, tmp_path, label,
                                                                 place):
    kind, family, params, _lines_, said = ELSEWHERE[label]
    design = PLACES[place](kind, family, params)
    told = _said(design)
    assert len(told) == (1 if said else 0), told
    _root, b = _build(tmp_path, design, "toe")
    assert _text_said(b.build_warnings) == told


def test_a_group_is_said_once_under_the_name_given(groups_kb):
    told, = _said(PLACES["parameters"]("sphere", "SOP", {"radius": "fast"}))
    assert told.startswith("'n1': parameter 'radius' takes a number"), told


RATE = [{"name": "Rate", "type": "Float"}]


@BOTH_MODES
@pytest.mark.parametrize("given", [{"expr": "=me.digits"}, {"expression": "=me.digits"}])
def test_a_components_own_parameter_leaves_out_the_equals_sign_and_says_so(
        small_kb, tmp_path, mode, given):
    design = {"operators": [_op("n1", "base", "COMP", customPars=copy.deepcopy(RATE),
                                parameters={"Rate": dict(given)})]}
    written, warnings = _lines(tmp_path, design, mode, "parameters", ("Rate",))
    assert written == ["Rate 113 0 me.digits"], written
    said = _text_said(warnings)
    assert len(said) == 1 and "'='" in said[0], warnings
    assert _said(design) == said


def test_a_components_own_text_is_never_said(small_kb):
    """Its plain text is never an expression (both tools refuse a text on its number), and
    nothing of it is said here."""
    design = {"operators": [_op("n1", "base", "COMP", customPars=copy.deepcopy(RATE),
                                parameters={"Rate": {"expr": "me.digits"}})]}
    assert _said(design) == []


# ---------------------------------------------------------------------------
# The two tools, with the knowledge base in use
# ---------------------------------------------------------------------------
def _ask(server, tool, **arguments):
    return json.loads(asyncio.run(server.call_tool(tool, arguments))[0].text)


@pytest.mark.requires_kb
@pytest.mark.parametrize("label", list(ROWS) + list(NUMBER_ROWS))
def test_td_validate_says_what_the_build_says(server, tmp_path, label):
    kind, family, params, lines, said = {**ROWS, **NUMBER_ROWS}[label]
    design = PLACES["parameters"](kind, family, params)
    answer = _ask(server, "td_validate", network=design)
    assert answer["valid"] is True, answer
    told = _text_said(w["message"] for w in answer["warnings"])
    written, warnings = _lines(tmp_path, design, "toe", "parameters", CODES)
    assert written == lines
    assert told == _text_said(warnings) and len(told) == (1 if said else 0), (told, warnings)


# ---------------------------------------------------------------------------
# The designer's page
# ---------------------------------------------------------------------------
def test_the_designers_page_shows_no_mode_key_beside_an_expression():
    page = (_REPO_ROOT / "Agents" / "experts" / "td_designer" / "build.md").read_text(
        encoding="utf-8")
    assert "mode: expression}" not in page
    assert '{"expr": "op(\'name\')[\'channel\']"}' in page
