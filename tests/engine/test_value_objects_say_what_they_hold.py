"""A value object says no more than a build reads (ticket 253).

A parameter's value may be an object: ``{"value": 3}``, ``{"expr": "absTime.seconds"}``,
``{"value": 3, "mode": "constant"}``, or what td_convert writes, which has ``language`` and
``td_mode`` beside them. The build read ``value`` and ``expr`` out of any object and passed
over every other key, and so did td_validate. What stood under such a key was lost without
a word:

  ``{"value": 3, "mode": "bind", "bindExpr": "op('ctl').par.Speed"}``
      written ``period 0 3``: the link is gone. With the text under ``expression`` the bind
      became an ordinary expression.
  ``"const0": {"name": "speed", "value": 0.5}``
      written ``const0 0 0.5``: a name that is no parameter, and ``speed`` is in no file.
  ``"chops": ["a", "b"]``
      written as the text ``['a', 'b']``, with advice that leads to parameters that do not
      exist. ``"operand": ["over"]`` ended the build in an internal error.
  an Examine DAT's ``"params": {"expression": "op('x')"}``
      td_validate ended in a Python error: the whole ``params`` was read as one value.

Now both tools refuse a key no build reads, a mode other than constant and expression and an
expression that is no text, in one sentence that names them (``param_values.object_problem``),
at any depth and under ``params`` and ``parameters`` alike. A block is named with its fields;
a list for a menu or an operator reference is refused with the form it takes.
"""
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

from core import design_parts, menu_index, param_names, param_values  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")
kb = pytest.mark.requires_kb
BOTH_MODES = pytest.mark.parametrize("mode", ["toe", "tox"])
BIND = "op('ctl').par.Speed"


def _op(name="n1", kind="noise", family="TOP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


# place -> (a design with n1 given these parameters, n1's .parm in a .toe build)
PLACES = {
    "parameters": lambda kind, family, params: {"operators": [_op(
        kind=kind, family=family, parameters=params)]},
    "params": lambda kind, family, params: {"operators": [_op(
        kind=kind, family=family, params=params)]},
    "inside a component": lambda kind, family, params: {"operators": [_op(
        "c", "base", "COMP", operators=[_op(kind=kind, family=family, parameters=params)])]},
    "params inside a component": lambda kind, family, params: {"operators": [_op(
        "c", "base", "COMP", operators=[_op(kind=kind, family=family, params=params)])]},
}
AT = {"parameters": "project1/n1.parm", "params": "project1/n1.parm",
      "inside a component": "project1/c/n1.parm",
      "params inside a component": "project1/c/n1.parm"}


def _converted(design):
    return FormatConverter(registry=object()).from_builder(copy.deepcopy(design))


def _refused(design):
    with pytest.raises(DesignError) as stop:
        _converted(design)
    return list(stop.value.problems)


def _files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def _class_build(folder, design, mode):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    if mode == "tox":
        ToxBuilder(str(folder), verbose=False).build_tox(copy.deepcopy(design), "p")
    else:
        ToeBuilderBridge(str(folder), verbose=False).build_from_design(copy.deepcopy(design), "p")
    return _files(folder)


def _refused_by_the_builder(folder, design, mode):
    with pytest.raises(ValueError) as stop:
        _class_build(folder, design, mode)
    assert _files(folder) == {}, "refused before a file is written"
    return str(stop.value)


def _parm(folder, design, at="project1/n1.parm"):
    written = _class_build(folder, design, "toe")
    text = next(v for k, v in written.items() if k.endswith(at)).decode()
    return [line for line in text.splitlines() if line != "?"]


# ---------------------------------------------------------------------------
# A key no build reads, a mode it does not write, an expression that is no text
# ---------------------------------------------------------------------------
# label -> (the parameters of a Noise TOP, the parameter named, what the sentence names)
NOT_READ = {
    "a bind": ({"period": {"value": 3, "mode": "bind", "bindExpr": BIND}}, "period",
               ("'bindExpr'", "mode 'bind'", '{"expr": "op(\'ctl\').par.Speed"}')),
    "a bind with its text as the expression": (
        {"period": {"value": 3, "mode": "bind", "expression": BIND}}, "period",
        ("mode 'bind'", "{\"expr\": ")),
    "a bind without a value": ({"period": {"mode": "bind", "bindExpr": BIND}}, "period",
                               ("'bindExpr'", "mode 'bind'")),
    "an export": ({"period": {"value": 3, "mode": "export", "exportOP": "/project1/lfo1"}},
                  "period", ("'exportOP'", "mode 'export'")),
    "a component of a list": ({"t": [1, {"value": 2, "mode": "bind", "bindExpr": BIND}, 0]},
                              "ty", ("'bindExpr'", "mode 'bind'")),
    "a list as the expression": ({"period": {"expr": ["me.digits", "2"]}}, "period",
                                 ("no text",)),
    "an object as the expression": ({"period": {"expression": {"expr": "me.digits"}}},
                                    "period", ("no text",)),
    "a bind alone": ({"period": {"bind": BIND}}, "period",
                     ("'bind'", "A design can neither bind nor export")),
    "a bind expression alone": ({"period": {"bindExpr": BIND}}, "period",
                                ("'bindExpr'", "A design can neither bind nor export")),
    "a value under another key": ({"period": {"val": 3}}, "period",
                                  ("'val'", '{"value": 3}')),
}


@pytest.mark.parametrize("place", list(PLACES))
@pytest.mark.parametrize("label", list(NOT_READ))
def test_what_no_build_reads_is_refused_by_name(label, place):
    params, named, names = NOT_READ[label]
    problem, = _refused(PLACES[place]("noise", "TOP", params))
    assert problem.startswith(f"'n1': parameter '{named}' "), problem
    for part in names:
        assert part in problem, problem


@pytest.mark.parametrize("label", list(NOT_READ))
def test_it_is_one_sentence_of_the_shared_reading(label):
    params, _named, _names = NOT_READ[label]
    design = PLACES["parameters"]("noise", "TOP", params)
    assert design_parts.settle(copy.deepcopy(design)).problems == _refused(design)


def test_an_expression_listed_apart_as_an_object_is_no_text():
    design = {"operators": [_op(expressions={"tx": {"expr": "me.digits"}})]}
    problem, = _refused(design)
    assert problem.startswith("'n1': parameter 'tx' ") and "no text" in problem, problem


@BOTH_MODES
@pytest.mark.parametrize("label", list(NOT_READ))
def test_no_builder_writes_it(tmp_path, label, mode):
    design = PLACES["parameters"]("noise", "TOP", NOT_READ[label][0])
    assert _refused_by_the_builder(tmp_path, design, mode) == _refused(design)[0]


@BOTH_MODES
def test_no_builder_writes_it_inside_a_component(tmp_path, mode):
    design = PLACES["inside a component"]("noise", "TOP", NOT_READ["a bind"][0])
    assert _refused_by_the_builder(tmp_path, design, mode) == _refused(design)[0]


# A value or an expression a build reads, beside keys or a mode no build reads: the build
# writes it as main did, and both tools warn of what is left out (ticket 253; main built
# these, so they are no refusal). label -> (the parameters of a Noise TOP, the name said,
# what the sentence names, the line written, the form the warning gives)
WARNED = {
    "a note": ({"period": {"value": 3, "note": "x"}}, "period", ("the key 'note'",),
               "period 0 3", '{"period": 3}'),
    "a unit": ({"period": {"value": 3, "unit": "seconds"}}, "period", ("'unit'",),
               "period 0 3", '{"period": 3}'),
    "a label, a default, a type, a token": (
        {"period": {"value": 3, "label": "P", "default": 1, "type": "float", "token": "p"}},
        "period", ("'label'", "'default'", "'type'", "'token'"), "period 0 3",
        '{"period": 3}'),
    "a mode of 0": ({"period": {"value": 3, "mode": 0}}, "period", ("mode '0'",),
                    "period 0 3", '{"period": 3}'),
    "the language as the mode": ({"period": {"value": 3, "mode": "python"}}, "period",
                                 ("mode 'python'",), "period 0 3", '{"period": 3}'),
    "an expression with a range": (
        {"period": {"expr": "me.digits", "min": 0, "max": 9}}, "period", ("'min'", "'max'"),
        "period 49 0 me.digits", '{"period": {"expr": "me.digits"}}'),
    "a constant with a note": ({"period": {"value": 3, "mode": "constant", "note": "x"}},
                               "period", ("'note'",), "period 0 3",
                               '{"period": {"value": 3, "mode": "constant"}}'),
    "a component of a list": ({"t": [{"value": 1, "note": "x"}, 0, 0]}, "tx", ("'note'",),
                              "tx 0 1", '{"tx": 1}'),
}


def _warned_once(design, named):
    said = [w for w in _warned(design) if w.startswith(f"'n1': parameter '{named}' is ")]
    assert len(said) == 1, _warned(design)
    return said[0]


@pytest.mark.parametrize("place", list(PLACES))
@pytest.mark.parametrize("label", list(WARNED))
def test_a_key_no_build_reads_beside_a_value_is_warned(label, place):
    params, named, names, _line, form = WARNED[label]
    design = PLACES[place]("noise", "TOP", params)
    said = _warned_once(design, named)
    for part in names:
        assert part in said, said
    assert said.endswith(f"Give {form}."), said
    assert said in _converted(design).left_over_findings


@kb
@BOTH_MODES
@pytest.mark.parametrize("label", list(WARNED))
def test_the_build_writes_the_value_and_says_the_same(tmp_path, label, mode):
    params, named, _names, line, _form = WARNED[label]
    design = PLACES["parameters"]("noise", "TOP", params)
    said = _warned_once(design, named)
    lines, warned = _built(tmp_path, design, mode)
    assert line in lines, lines
    assert said in warned, warned


@kb
@pytest.mark.parametrize("label", list(WARNED))
def test_the_form_of_the_key_warning_followed_writes_the_same_and_is_said_no_more(
        tmp_path, label):
    params, named, _names, line, form = WARNED[label]
    given = json.loads(form)
    followed = dict(params) if named in params else {}
    followed.update(given)
    if named not in params:                 # a component of a list: the others stay
        (listed, value), = params.items()
        followed = {listed: [given[named]] + list(value[1:])}
    design = PLACES["parameters"]("noise", "TOP", followed)
    assert _warned(design) == []
    lines, warned = _built(tmp_path, design, "toe")
    assert line in lines, lines


@kb
@pytest.mark.parametrize("kind, family, params, named", [
    ("noise", "TOP", {"resolution": [{"value": 256, "note": "x"}, 128]}, "resolutionw"),
    ("line", "POP", {"pt0posx": {"value": 0.5, "note": "x"}}, "pt0posx"),
])
def test_with_the_kb_a_key_beside_a_value_is_warned_elsewhere(tmp_path, kind, family,
                                                              params, named):
    design = PLACES["parameters"](kind, family, params)
    said = _warned_once(design, named)
    assert "the key 'note'" in said, said
    _lines, warned = _built(tmp_path, design, "toe")
    assert said in warned, warned


# The forms a build reads, td_convert's among them: (the value, the line written)
READ = [
    ({"value": 3}, "period 0 3"),
    ({"value": 3, "mode": "constant"}, "period 0 3"),
    ({"value": 3, "mode": "Constant"}, "period 0 3"),
    ({"expr": "me.digits"}, "period 49 0 me.digits"),
    ({"value": "me.digits", "mode": "expression"}, "period 49 0 me.digits"),
    ({"value": 7, "mode": "constant", "language": "python"}, "period 0 7"),
    # what td_convert writes for a constant and for an expression
    ({"value": "3", "mode": "constant", "language": "python", "td_mode": 0}, "period 0 3"),
    ({"value": "0", "expression": "me.digits", "language": "python", "mode": "expression",
      "td_mode": 49}, "period 49 0 me.digits"),
    # td_convert reads a bind (mode 515) as an expression with its mode kept; the build
    # writes the expression (the mode is not written: a loss of its own)
    ({"value": "3", "expression": BIND, "language": "python", "mode": "expression",
      "td_mode": 515}, f"period 49 3 {BIND}"),
]


@pytest.mark.parametrize("value, line", READ, ids=[str(v) for v, _l in READ])
def test_each_form_a_build_reads_is_not_refused(value, line):
    for place in PLACES:
        design = PLACES[place]("noise", "TOP", {"period": value})
        assert design_parts.settle(copy.deepcopy(design)).problems == [], place
        assert len(_converted(design).operators) == 1, place


@kb
@pytest.mark.parametrize("value, line", READ, ids=[str(v) for v, _l in READ])
def test_each_form_a_build_reads_is_written(tmp_path, value, line):
    design = PLACES["parameters"]("noise", "TOP", {"period": value})
    assert line in _parm(tmp_path, design)


@pytest.mark.parametrize("value", [v for v, _l in READ], ids=str)
def test_the_reading_names_no_key_of_what_it_reads(value):
    assert param_values.object_problem("n1", "period", value) is None


def test_the_sentence_of_a_value_object_that_holds_nothing_stays():
    """``{x, y, z}`` and the like keep the sentence of a value that holds nothing (ticket 166):
    it says how to write a vector."""
    problem, = _refused(PLACES["parameters"]("noise", "TOP", {"t": {"x": 1, "y": 2, "z": 3}}))
    assert "give each component of a vector its own parameter" in problem, problem


# ---------------------------------------------------------------------------
# A block given as an object
# ---------------------------------------------------------------------------
BLOCKS = {
    "a name and a value": ("constant", "CHOP", {"const0": {"name": "speed", "value": 0.5}},
                           "const0"),
    "a name and an expression": ("glsl", "TOP",
                                 {"vec0": {"name": "uTime", "expr": "absTime.seconds"}}, "vec0"),
    "a name and a field": ("glsl", "TOP", {"vec0": {"name": "uTime", "valuex": 1}}, "vec0"),
}


@pytest.mark.parametrize("place", list(PLACES))
@pytest.mark.parametrize("label", list(BLOCKS))
def test_a_block_given_as_an_object_is_refused_with_its_numbered_names(label, place):
    kind, family, params, block = BLOCKS[label]
    problem, = [p for p in _refused(PLACES[place](kind, family, params))
                if p.startswith(f"'n1': parameter '{block}' ")]
    assert f'"{block}name": ' in problem, problem
    assert "write a list" not in problem, problem


@kb
@pytest.mark.parametrize("label, fields, example", [
    ("a name and a value", ("const0name", "const0value"),
     '"const0name": "speed", "const0value": 0.5'),
    ("a name and an expression", ("vec0name", "vec0valuex", "vec0valuey"),
     '"vec0name": "uTime", "vec0valuex": {"expr": "absTime.seconds"}'),
])
def test_with_a_kb_it_names_every_field_of_the_block(label, fields, example):
    kind, family, params, block = BLOCKS[label]
    problem, = [p for p in design_parts.settle(PLACES["parameters"](kind, family, params)).problems
                if p.startswith(f"'n1': parameter '{block}' ")]
    for field in fields:
        assert field in problem, problem
    assert example in problem, problem


@BOTH_MODES
def test_no_builder_writes_a_block_under_its_number(tmp_path, mode):
    kind, family, params, _block = BLOCKS["a name and a value"]
    design = PLACES["parameters"](kind, family, params)
    assert _refused_by_the_builder(tmp_path, design, mode) == _refused(design)[0]


# The advice for a block, followed word by word: what it prints is valid, builds, and puts
# every value of the object in a field of its own.
FOLLOWED = {
    "a name and a value": ("constant", "CHOP", {"const0": {"name": "speed", "value": 0.5}},
                           ["const0name 0 speed", "const0value 0 0.5"]),
    "a name and an expression": ("glsl", "TOP",
                                 {"vec0": {"name": "uTime", "expr": "absTime.seconds"}},
                                 ["vec0name 0 uTime", "vec0valuex 49 0 absTime.seconds"]),
    "a name and a list": ("glsl", "TOP", {"vec0": {"name": "uTime", "value": [1, 2, 3]}},
                          ["vec0name 0 uTime", "vec0valuex 0 1", "vec0valuey 0 2",
                           "vec0valuez 0 3"]),
    "a name and its components": ("glsl", "TOP", {"vec0": {"name": "uTime", "x": 1, "y": 2}},
                                  ["vec0name 0 uTime", "vec0valuex 0 1", "vec0valuey 0 2"]),
    "a name and a field": ("glsl", "TOP", {"vec0": {"name": "uTime", "valuex": 1}},
                           ["vec0name 0 uTime", "vec0valuex 0 1"]),
    "a name and components by name": ("glsl", "TOP",
                                      {"vec0": {"name": "uTime", "value": {"x": 1, "y": 2}}},
                                      ["vec0name 0 uTime", "vec0valuex 0 1", "vec0valuey 0 2"]),
    # the KB lists block 0 only: a later block gets block 0's fields, renumbered
    "block 1, a name and a list": ("glsl", "TOP", {"vec1": {"name": "uTime", "value": [1, 2]}},
                                   ["vec1name 0 uTime", "vec1valuex 0 1", "vec1valuey 0 2"]),
    "block 5 of a Constant CHOP": ("constant", "CHOP",
                                   {"const5": {"name": "speed", "value": 0.5}},
                                   ["const5name 0 speed", "const5value 0 0.5"]),
}
_ADVICE = "give each field under its own name, "


def _followed(kind, family, params):
    """The design with the block's object replaced by the fields the refusal prints."""
    (block, _obj), = params.items()
    problem, = [p for p in design_parts.settle(PLACES["parameters"](kind, family, params)).problems
                if p.startswith(f"'n1': parameter '{block}' ")]
    assert problem.endswith("."), problem
    example = problem[problem.index(_ADVICE) + len(_ADVICE):-1]
    return PLACES["parameters"](kind, family, json.loads("{" + example + "}")), example


def _built(folder, design, mode):
    """-> (n1's .parm lines, the build's warnings)."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    if mode == "tox":
        b = ToxBuilder(str(folder), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(copy.deepcopy(design), "p")
        parm = folder / "p.tox.dir" / "p" / "n1.parm"
    else:
        b = ToeBuilderBridge(folder, verbose=False)
        b._collapse = lambda name: None
        b.build_from_design(copy.deepcopy(design), "p")
        parm = folder / "p.toe.dir" / "project1" / "n1.parm"
    return parm.read_text(encoding="utf-8").splitlines(), list(b.build_warnings)


@kb
@BOTH_MODES
@pytest.mark.parametrize("label", list(FOLLOWED))
def test_the_printed_example_followed_builds_every_value(tmp_path, label, mode):
    kind, family, params, lines = FOLLOWED[label]
    design, example = _followed(kind, family, params)
    assert design_parts.settle(copy.deepcopy(design)).problems == [], example
    _converted(design)                                     # td_validate's reading: no refusal
    written, warned = _built(tmp_path, design, mode)
    for line in lines:
        assert line in written, (example, line, written)
    assert not [w for w in warned if "written as the text" in w], (example, warned)


def test_a_block_with_no_value_a_field_takes_prints_no_broken_example():
    problem = param_values.object_problem(
        "n1", "vec0", {"note": "x"},
        ("vec0name", "vec0valuex", "vec0valuey", "vec0valuez", "vec0valuew"))
    assert "..." not in problem and "no field of it takes 'note'" in problem, problem
    assert problem.endswith("give each field you mean under its own name, with its value."), \
        problem


def test_a_key_no_field_of_the_block_takes_is_named_beside_the_example():
    problem = param_values.object_problem(
        "n1", "vec0", {"name": "uTime", "note": "x"},
        ("vec0name", "vec0valuex", "vec0valuey", "vec0valuez", "vec0valuew"))
    assert problem.endswith('give each field under its own name, "vec0name": "uTime".'), problem
    assert "no field of it takes 'note'" in problem, problem


# ---------------------------------------------------------------------------
# A list for a parameter that takes one menu word or one text of operator names
# ---------------------------------------------------------------------------
_SMALL_KB = {"operators": [
    {"name": "Select CHOP", "build_token": "CHOP:select", "family": "CHOP",
     "parameters": [{"code": "chops", "type": "op", "display_name": "CHOPs"}]},
    {"name": "Select TOP", "build_token": "TOP:select", "family": "TOP",
     "parameters": [{"code": "top", "type": "op", "display_name": "TOP",
                     "description": "The path of the TOP being referenced."}]},
    {"name": "Noise CHOP", "build_token": "CHOP:noise", "family": "CHOP",
     "parameters": [{"code": "type", "type": "menu", "menuNames": ["sparse", "random"]},
                    {"code": "period", "type": "float"}]},
]}


@pytest.fixture
def small_kb(monkeypatch):
    """The KB of two operators, for a process without one: the menu index and the codes."""
    index = menu_index.MenuIndex(_SMALL_KB)
    codes = {op["build_token"]: {p["code"]: (p["code"],) for p in op["parameters"]}
             for op in _SMALL_KB["operators"]}
    monkeypatch.setattr(menu_index, "installed", lambda: index)
    monkeypatch.setattr(param_names, "codes_of", lambda token: codes.get(token, {}))
    monkeypatch.setattr(param_names, "resolve_param_name", lambda _type, _family, name: name)


# label -> (type, family, the parameters, the parameter named, the form the sentence gives)
LISTS = {
    "operator names with a pattern": ("select", "CHOP", {"chops": ["geo*", "b"]}, "chops",
                                      '{"chops": "geo* b"}'),
    "a menu word": ("noise", "CHOP", {"type": ["random"]}, "type", '{"type": "random"}'),
    "names for one operator": ("select", "TOP", {"top": ["a", "b"]}, "top", '{"top": "a"}'),
}
# label -> (type, family, the parameters, the line written): names the build writes as one
# text, as TouchDesigner does (ticket 251), are right, and nothing is said of them.
JOINED = {
    "operator names": ("select", "CHOP", {"chops": ["a", "b"]}, 'chops 0 "a b"'),
    "one operator name": ("select", "CHOP", {"chops": ["a"]}, "chops 0 a"),
    "one name for one operator": ("select", "TOP", {"top": ["a"]}, "top 0 a"),
}


@pytest.mark.parametrize("label", list(JOINED))
def test_names_written_as_one_text_are_said_nothing_of(small_kb, tmp_path, label):
    kind, family, params, line = JOINED[label]
    design = PLACES["parameters"](kind, family, params)
    assert _warned(design) == []
    lines, warned = _built(tmp_path, design, "toe")
    assert line in lines, lines
    assert not [w for w in warned if "list" in w], warned


def _warned(design):
    """-> the warnings settle gives a design it does not refuse."""
    parts = design_parts.settle(copy.deepcopy(design))
    assert parts.problems == [], parts.problems
    return parts.left_over


# A list for one word or one text is no refusal: the owner ruled, 24 Dec, "Only warn". The
# build goes ahead, and both tools say what is written into the file and what to write.
@pytest.mark.parametrize("place", list(PLACES))
@pytest.mark.parametrize("label", list(LISTS))
def test_a_list_for_one_word_or_one_text_is_warned_with_its_form(small_kb, label, place):
    kind, family, params, named, form = LISTS[label]
    design = PLACES[place](kind, family, params)
    said, = _warned(design)
    assert said.startswith(f"'n1': parameter '{named}' is "), said
    assert f"It is written as the text {json.dumps(str(params[named]))}" in said, said
    assert form in said, said
    assert "own name" not in said, said
    assert said in _converted(design).left_over_findings


@BOTH_MODES
@pytest.mark.parametrize("label", list(LISTS))
def test_the_builder_writes_the_list_as_said_and_says_it_once(small_kb, tmp_path, label, mode):
    kind, family, params, named, _form = LISTS[label]
    design = PLACES["parameters"](kind, family, params)
    said, = _warned(design)
    lines, warned = _built(tmp_path, design, mode)
    assert [w for w in warned if f"'{named}'" in w] == [said], warned
    assert any(line.startswith(f"{named} 0 ") and str(params[named]) in line
               for line in lines), lines


@pytest.mark.parametrize("label", list(LISTS))
def test_the_form_of_the_warning_followed_is_said_no_more(small_kb, label):
    kind, family, params, _named, form = LISTS[label]
    assert _warned(PLACES["parameters"](kind, family, json.loads(form))) == []


# A list with null or an object in it is written by no build: refused, as on main, and the
# sentence gives the form the parameter takes, never what a file would hold.
HELD = {
    "an object for a menu": ("noise", "CHOP", {"type": [{"value": 1}, "random"]}, "type",
                             '{"type": "random"}'),
    "null for a menu": ("noise", "CHOP", {"type": [None, "random"]}, "type",
                        '{"type": "random"}'),
    "an object for one operator": ("select", "TOP", {"top": [{"expr": "me.digits"}, "a"]},
                                   "top", '{"top": "a"}'),
}


@pytest.mark.parametrize("label", list(HELD))
def test_a_list_with_null_or_an_object_stays_refused_with_the_form(small_kb, label):
    kind, family, params, named, form = HELD[label]
    problem, = _refused(PLACES["parameters"](kind, family, params))
    assert problem.startswith(f"'n1': parameter '{named}' is "), problem
    assert form in problem and "written as the text" not in problem, problem


@BOTH_MODES
@pytest.mark.parametrize("label", list(HELD))
def test_no_builder_writes_a_list_with_null_or_an_object(small_kb, tmp_path, label, mode):
    kind, family, params, _named, _form = HELD[label]
    design = PLACES["parameters"](kind, family, params)
    assert _refused_by_the_builder(tmp_path, design, mode) == _refused(design)[0]


def test_only_what_the_kb_says_of_several_operators_is_said(small_kb):
    """Several names in one text only where the KB says the parameter takes several (a
    label "CHOPs"); for "TOP", one operator, the name given first, as ticket 251 reads it."""
    one, = _warned(PLACES["parameters"]("select", "TOP", {"top": ["a", "b"]}))
    assert '"a b"' not in one, one
    assert "'top' takes one operator: give it one name" in one, one
    several, = _warned(PLACES["parameters"]("select", "CHOP", {"chops": ["geo*", "b"]}))
    assert "takes one operator" not in several and "several" in several, several


# Two expressions for one parameter, in one object or as the design's "expressions" beside
# it: the build writes the first, and both tools say what is left out. A warning: 22 of the
# review designs give it, and they built before.
TWO = {
    "in one object": {"operators": [_op(parameters={
        "period": {"expr": "absTime.seconds", "expression": "me.digits"}})]},
    "beside the expressions": {"operators": [_op(
        expressions={"period": "absTime.seconds"}, params={"period": {"expression": "me.digits"}})]},
}


@kb
@BOTH_MODES
@pytest.mark.parametrize("label", list(TWO))
def test_two_expressions_are_written_once_and_both_tools_say_so(tmp_path, label, mode):
    design = TWO[label]
    parts = design_parts.settle(copy.deepcopy(design))
    assert parts.problems == []
    said, = [w for w in parts.left_over if "two expressions" in w]
    assert said.startswith("'n1': parameter 'period' is given two expressions, "), said
    assert '"absTime.seconds"' in said and '"me.digits"' in said, said
    assert said in _converted(design).left_over_findings
    lines, warned = _built(tmp_path, design, mode)
    assert "period 49 0 absTime.seconds" in lines, lines
    assert said in warned, warned


def test_two_equal_expressions_are_one(small_kb):
    design = PLACES["parameters"]("noise", "TOP",
                                  {"period": {"expression": "me.digits", "expr": "me.digits"}})
    parts = design_parts.settle(copy.deepcopy(design))
    assert parts.problems == [] and parts.left_over == []


def test_a_node_no_lookup_can_read_hides_no_later_sentence(small_kb):
    """The lookup runs inside settle, whose every check stops on an error: a node of type
    ``null`` with a list (seen in a review's design) must not hide what follows it."""
    design = {"operators": [_op("a", None, "TOP", parameters={"chops": ["a", "b"]}),
                            _op(parameters={"period": None})]}
    assert any(p.startswith("'n1': parameter 'period' is null.")
               for p in design_parts.settle(copy.deepcopy(design)).problems)


def test_a_list_for_a_parameter_of_another_kind_is_left_to_the_build(small_kb):
    """A number's parameter given a list is written as text with a warning, as before."""
    design = PLACES["parameters"]("noise", "CHOP", {"period": [1, 2]})
    assert design_parts.settle(copy.deepcopy(design)).problems == []


@kb
@pytest.mark.parametrize("kind, family, params, form", [
    ("composite", "TOP", {"operand": ["over"]}, '{"operand": "over"}'),
    ("composite", "TOP", {"operand": ["over", "add"]}, '{"operand": "over"}'),
])
def test_with_the_kb_the_lists_of_the_ticket_are_warned(kind, family, params, form):
    for place in PLACES:
        parts = design_parts.settle(PLACES[place](kind, family, params))
        assert parts.problems == [], (place, parts.problems)
        said = [w for w in parts.left_over if form in w]
        assert len(said) == 1, (place, parts.left_over)


def test_the_builders_menu_step_takes_a_list_without_an_internal_error():
    """A list is no word of a menu: the menu step judges none (ticket 107, which took the
    builder's word table away) and writes its text."""
    from core import menu_values
    from meta_agentic.execution.tox_builder import ToxBuilder
    assert menu_values.is_judged(["over"]) is False
    assert ToxBuilder(".", verbose=False)._menu_word("n1", "operand", "operand",
                                                     ["over"]) == "['over']"


# ---------------------------------------------------------------------------
# The parameters of an operator are never one value
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("params", [
    {"expression": "op('x')"},
    {"expression": "op('x')", "mode": "constant"},
    {"value": "a", "language": "python"},
], ids=str)
def test_parameters_named_like_the_keys_of_a_value_object_are_parameters(params):
    network = _converted({"operators": [_op("e1", "examine", "DAT", params=params)]})
    got = network.operators[0].parameters
    assert isinstance(got, dict) and set(got) == set(params), got


@kb
def test_td_validate_checks_an_examine_dat_with_an_expression(tmp_path):
    from api.validate import build_validation_stack
    _registry, converter, validator = build_validation_stack()
    design = {"operators": [_op("e1", "examine", "DAT", params={"expression": "op('x')"})]}
    report = validator.validate(converter.from_builder(copy.deepcopy(design)), "p")
    assert [e.message for e in report.get_errors()] == []


def test_the_schema_offers_no_mode_a_build_does_not_write():
    schema = json.loads((_REPO_ROOT / "MCP" / "engine" / "schemas" /
                         "unified_v2.schema.json").read_text(encoding="utf-8"))
    modes = []

    def walk(node):
        if isinstance(node, dict):
            mode = node.get("properties", {}).get("mode") if isinstance(
                node.get("properties"), dict) else None
            if isinstance(mode, dict) and "constant" in (mode.get("enum") or ()):
                modes.append(mode["enum"])      # a value object's (the other is toe or tox)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(schema)
    assert modes and all(m == ["constant", "expression"] for m in modes), modes
