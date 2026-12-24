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
    "the language as the mode": ({"period": {"value": 3, "mode": "python"}}, "period",
                                 ("mode 'python'",)),
    "a key of its own": ({"period": {"value": 3, "unit": "seconds"}}, "period", ("'unit'",)),
    "two keys of its own": ({"period": {"expr": "me.digits", "min": 0, "max": 9}}, "period",
                            ("'min'", "'max'")),
    "a component of a list": ({"t": [1, {"value": 2, "mode": "bind", "bindExpr": BIND}, 0]},
                              "ty", ("'bindExpr'", "mode 'bind'")),
    "a list as the expression": ({"period": {"expr": ["me.digits", "2"]}}, "period",
                                 ("no text",)),
    "an object as the expression": ({"period": {"expression": {"expr": "me.digits"}}},
                                    "period", ("no text",)),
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


# ---------------------------------------------------------------------------
# A list for a parameter that takes one menu word or one text of operator names
# ---------------------------------------------------------------------------
_SMALL_KB = {"operators": [
    {"name": "Select CHOP", "build_token": "CHOP:select", "family": "CHOP",
     "parameters": [{"code": "chops", "type": "op"}]},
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
    "operator names": ("select", "CHOP", {"chops": ["a", "b"]}, "chops", '{"chops": "a b"}'),
    "one operator name": ("select", "CHOP", {"chops": ["a"]}, "chops", '{"chops": "a"}'),
    "a menu word": ("noise", "CHOP", {"type": ["random"]}, "type", '{"type": "random"}'),
}


@pytest.mark.parametrize("place", list(PLACES))
@pytest.mark.parametrize("label", list(LISTS))
def test_a_list_for_one_word_or_one_text_is_refused_with_its_form(small_kb, label, place):
    kind, family, params, named, form = LISTS[label]
    problem, = _refused(PLACES[place](kind, family, params))
    assert problem.startswith(f"'n1': parameter '{named}' is "), problem
    assert form in problem, problem
    assert "own name" not in problem, problem


@BOTH_MODES
@pytest.mark.parametrize("label", list(LISTS))
def test_no_builder_writes_the_list_as_python_text(small_kb, tmp_path, label, mode):
    kind, family, params, _named, _form = LISTS[label]
    design = PLACES["parameters"](kind, family, params)
    assert _refused_by_the_builder(tmp_path, design, mode) == _refused(design)[0]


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
    ("select", "CHOP", {"chops": ["a", "b"]}, '{"chops": "a b"}'),
    ("composite", "TOP", {"operand": ["over"]}, '{"operand": "over"}'),
    ("render", "TOP", {"geometry": ["geo1", "geo2"]}, '{"geometry": "geo1 geo2"}'),
])
def test_with_the_kb_the_lists_of_the_ticket_are_refused(kind, family, params, form):
    for place in PLACES:
        problem, = design_parts.settle(PLACES[place](kind, family, params)).problems
        assert form in problem, (place, problem)


def test_the_builders_menu_table_takes_a_list_without_an_internal_error():
    from meta_agentic.execution.param_name_resolver import resolve_menu_value
    assert resolve_menu_value("operand", ["over"]) == "['over']"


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
